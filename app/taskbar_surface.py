"""Read a few composed shell colors, without keeping a desktop image."""
import ctypes
import struct
from ctypes import wintypes
from functools import lru_cache
from statistics import median


@lru_cache(maxsize=1)
def _bindings():
    user = ctypes.WinDLL('user32')
    gdi = ctypes.WinDLL('gdi32')
    user.GetDC.argtypes = [wintypes.HWND]
    user.GetDC.restype = wintypes.HDC
    user.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    user.MonitorFromPoint.restype = wintypes.HANDLE
    gdi.GetPixel.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi.GetPixel.restype = wintypes.DWORD
    gdi.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi.CreateCompatibleDC.restype = wintypes.HDC
    gdi.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p),
                                     wintypes.HANDLE, wintypes.DWORD]
    gdi.CreateDIBSection.restype = wintypes.HBITMAP
    gdi.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi.SelectObject.restype = wintypes.HGDIOBJ
    gdi.ExtCreateRegion.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p]
    gdi.ExtCreateRegion.restype = wintypes.HRGN
    gdi.SelectClipRgn.argtypes = [wintypes.HDC, wintypes.HRGN]
    gdi.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                           wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
    gdi.DeleteDC.argtypes = [wintypes.HDC]
    gdi.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    return user, gdi


def _sample_screen_dc(gdi, dc, points):
    left, top = map(min, zip(*points))
    right, bottom = map(max, zip(*points))
    width, height = right - left + 1, bottom - top + 1
    # A desktop-sized watermark or a mixed foreground can span millions of
    # pixels but only needs a handful of sample rows. Pack those scanlines in
    # the destination DIB, leaving the source locations and sampling grid exact.
    rows = sorted({y for x, y in points})
    packed = width * height > 65536 and len(rows) <= 32 and len(rows) * 4 < height
    if packed:
        height = len(rows)
        row_index = {y: index for index, y in enumerate(rows)}
    if width * height > 4_194_304:
        return [gdi.GetPixel(dc, x, y) for x, y in points]

    # Clip every blit to the sampling dots; read COLORREFs from memory.
    dots = [(x - left, row_index[y] if packed else y - top) for x, y in points]
    distinct = sorted(set(dots), key=lambda point: (point[1], point[0]))
    rects = b''.join(struct.pack('<4i', x, y, x + 1, y + 1) for x, y in distinct)
    region_data = struct.pack('<8I', 32, 1, len(distinct), len(rects), 0, 0, width, height) + rects
    bitmap_info = struct.pack('<IiiHHIIiiII', 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
    bits = ctypes.c_void_p()
    memory = gdi.CreateCompatibleDC(dc)
    bitmap = region = previous = None
    try:
        if memory:
            bitmap = gdi.CreateDIBSection(dc, bitmap_info, 0, ctypes.byref(bits), None, 0)
            region = gdi.ExtCreateRegion(None, len(region_data), region_data)
        if bitmap and region:
            previous = gdi.SelectObject(memory, bitmap)
            if previous and gdi.SelectClipRgn(memory, region) > 0:
                if packed:
                    copied = all(gdi.BitBlt(memory, 0, index, width, 1, dc, left, y, 0x00CC0020)
                                 for index, y in enumerate(rows))
                else:
                    copied = gdi.BitBlt(memory, 0, 0, width, height, dc, left, top, 0x00CC0020)
                if copied:
                    return [gdi.GetPixel(memory, x, y) for x, y in dots]
    finally:
        if previous:
            gdi.SelectObject(memory, previous)
        if region:
            gdi.DeleteObject(region)
        if bitmap:
            gdi.DeleteObject(bitmap)
        if memory:
            gdi.DeleteDC(memory)
    return [gdi.GetPixel(dc, x, y) for x, y in points]


def composed_samples(points):
    user, gdi = _bindings()
    points = [(x, y) for x, y in points if user.MonitorFromPoint(wintypes.POINT(x, y), 0)]
    if len(points) < 5:
        return None
    dc = user.GetDC(None)
    if not dc:
        return None
    try:
        colors = _sample_screen_dc(gdi, dc, points)
    finally:
        user.ReleaseDC(None, dc)
    colors = [value for value in colors if value != 0xffffffff]
    if len(colors) < 5:
        return None
    return tuple(tuple((value >> shift) & 255 for shift in (0, 8, 16)) for value in colors)


def composed_color(points):
    colors = composed_samples(points)
    return tuple(map(median, zip(*colors))) if colors else None


def readout_surface(widget, bar):
    """Sample the clear margins of this strip on its own taskbar, in native pixels."""
    from background_contrast import majority_surface, wallpaper_color
    from window_layers import client_frame, native
    hwnd = int(widget.winId())
    frame, shell = client_frame(hwnd), client_frame(bar['hwnd'])
    if not frame or not shell:
        return None
    cfg = widget.service.cfg
    if not cfg.get('adaptive_text_material', True) and cfg.get('taskbar_mode','system') != 'system':
        rgb = wallpaper_color(widget, widget.rect(), allow_fallback=True)
        if rgb is not None:
            return tuple(round(v) for v in rgb)
    x,y,w,h = frame
    bx,by,bw,bh = shell
    horizontal = bw >= bh
    along,span = (x,w) if horizontal else (y,h)
    across,size = (y,h) if horizontal else (x,w)
    start,length = (by,bh) if horizontal else (bx,bw)
    if across+size <= start or across >= start+length:
        return None
    rails = (max(start,across-1), min(start+length-1,across+size))
    user = native()
    points = []
    for i in range(9):
        pos = along + min(span-1, (2*i+1)*span//18)
        for edge in rails:
            point = (pos,edge) if horizontal else (edge,pos)
            hit = user.WindowFromPoint(wintypes.POINT(*point))
            if hit and user.GetAncestor(hit,2) in (hwnd,bar['hwnd']):
                points.append(point)
    return majority_surface(composed_samples(points) or ()) if len(points)>=5 else None
