"""Retain the stationary part of a Dock segment in wallpaper coordinates."""
from collections import OrderedDict, deque
from math import ceil, floor

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QPainter, QPixmap

from dock_contour import segment_path
from glass_feedback import for_painter
from liquid_glass import GLASS_MATERIALS, dock_tint_layers, glass_light, paint_liquid_glass
from liquid_lens import pointer_glint


class _ShelfCache:
    limit = 2*1024*1024

    def __init__(self, identity):
        self.identity = identity
        self.frames = OrderedDict()
        self.candidates = deque(maxlen=24)
        self.bytes = 0

    def trim(self, budget):
        self.candidates.clear()
        while self.frames and self.bytes > budget:
            self.bytes -= self.frames.popitem(last=False)[1][2]

    def flat(self, key, dock, bar, bounds, colors, tint, opacity, stops):
        frame = self.frames.get(key)
        if frame is not None:
            self.frames.move_to_end(key)
            return frame
        if key not in self.candidates:
            self.candidates.append(key)
            return None
        rect, radius, exponent, ratio, _ = key
        flat = QRectF(*rect)
        crop = QRectF(flat.x()*ratio, flat.y()*ratio, flat.width()*ratio, flat.height()*ratio).toAlignedRect()
        size = crop.width()*crop.height()*4
        if size > self.limit or crop.isEmpty():
            return None
        while self.bytes+size > self.limit:
            self.bytes -= self.frames.popitem(last=False)[1][2]
        pixmap = QPixmap(crop.size())
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(Qt.transparent)
        origin = QPointF(crop.x()/ratio, crop.y()/ratio)
        painter = QPainter(pixmap)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        painter.translate(-origin)
        path = segment_path(flat, radius, 0., 0., 1., 0., False, exponent)
        paint_liquid_glass(dock, painter, path, bounds, bar, colors, tint, stops,
                           backing_opacity=opacity, dock_rim=True, cache_frame=False)
        painter.end()
        frame = self.frames[key] = (origin, pixmap, size)
        self.bytes += size
        return frame


def paint_segments(dock, painter, damage, bar, colors):
    cfg = dock.cfg
    if cfg.get('clear_background'):
        return
    material = cfg.get('dock_material', 'liquid')
    if material not in GLASS_MATERIALS or getattr(getattr(dock, '_interaction_motion', None), 'progress', None) is not None:
        dock.paint_dock_surface(dock, painter, dock.shape_paths(bar, damage), bar, colors)
        return
    state = for_painter(painter, dock)
    ratio = dock.devicePixelRatioF()
    tint, opacity = dock_tint_layers(colors, cfg.get('transparency', 40))
    stops = dock.merged_grad_stops(colors)
    accent, intensity = glass_light(colors, stops, material)
    texture = dock.backdrop if cfg['glass'] else None
    identity = (texture.cacheKey() if texture is not None else None, material, cfg.get('theme'),
                cfg.get('theme_color'), cfg.get('dock_highlight'), cfg.get('live_backdrop'),
                dock._sys_light, tint, opacity, ratio)
    cache = getattr(dock, '_shelf_cache', None)
    if cache is None or cache.identity != identity:
        cache = dock._shelf_cache = _ShelfCache(identity)
    radius = dock.corner_radius()
    for left, right in dock.shape_segments(bar):
        column = QRectF(left-2, 0, right-left+4, dock.height()).toAlignedRect()
        if not damage.intersects(column):
            continue
        path = dock._one_shape(left, right, bar.top(), bar.bottom())
        bounds = path.boundingRect()
        dirty = QRectF(damage.intersected(column).boundingRect())
        if not dirty.intersects(bounds.adjusted(-2,-4,2,4)):
            continue
        flat = QRectF(left, bar.top(), right-left, bar.height())
        bending = bounds.height() > flat.height()+.001
        pressed = state and abs(state.press) >= .002 and left <= state.contact.x() <= right and cfg.get('motion_enabled', True)
        # A bent shoulder samples several pixels along its inward normal. Both
        # blits meet on a physical pixel boundary beyond that shoulder.
        reach = dock.wave_width*1.44+12.
        x1 = max(left, floor((dock.mouse_smooth-reach)*ratio)/ratio)
        x2 = min(right, ceil((dock.mouse_smooth+reach)*ratio)/ratio)
        patch = QRectF(x1, 0, max(0., x2-x1), dock.height())
        frame = None
        if not pressed and (not bending or patch.width() < .85*flat.width()):
            # Bounding height controls the diagonal wash, optics and gradient
            # origin even on the straight portion of a bent segment.
            key = (flat.getRect(), radius, dock.corner_n, ratio, bounds.getRect())
            frame = cache.flat(key, dock, bar, bounds, colors, tint, opacity, stops)
        if frame is None:
            paint_liquid_glass(dock, painter, path, bounds, bar, colors, tint, stops,
                               backing_opacity=opacity, dock_rim=True, sample_rect=dirty)
            continue
        origin, pixmap, _ = frame
        if not bending:
            painter.drawPixmap(origin, pixmap)
        else:
            for first, last in ((left-2, x1), (x2, right+2)):
                strip = QRectF(first, 0, last-first, dock.height())
                if strip.width() > 0 and dirty.intersects(strip):
                    painter.save()
                    painter.setClipRect(strip, Qt.IntersectClip)
                    painter.drawPixmap(origin, pixmap)
                    painter.restore()
            if dirty.intersects(patch):
                painter.save()
                painter.setClipRect(patch, Qt.IntersectClip)
                paint_liquid_glass(dock, painter, path, bounds, bar, colors, tint, stops,
                                   backing_opacity=opacity, dock_rim=True, sample_rect=dirty.intersected(patch),
                                   paint_glint=False)
                painter.restore()
        if state and state.hover and cfg.get('motion_enabled', True):
            painter.save()
            painter.setClipPath(path, Qt.IntersectClip)
            pointer_glint(painter, path, bounds, accent, intensity, state.pointer, state.hover, dock_rim=True)
            painter.restore()
