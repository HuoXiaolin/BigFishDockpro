"""Sample a glass surface's optical rim directly into a cropped Qt image."""
import ctypes
import sys
from functools import lru_cache
from pathlib import Path

from PyQt5.QtGui import QImage, QPixmap, QTransform


@lru_cache(maxsize=1)
def renderer():
    root = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1]/'artifacts'))
    try:
        return ctypes.CDLL(str(root/'dock-render'/'DockRefraction.dll'))
    except OSError:
        return None


@lru_cache(maxsize=1)
def rasterizer():
    try:
        kernel = renderer().dock_refract
    except (OSError, AttributeError):
        return None
    ptr, integer = ctypes.c_void_p, ctypes.c_int
    kernel.argtypes = [ptr,integer,integer,integer,ptr,integer,integer,integer,integer,integer,
                       ptr,integer,ctypes.c_double,ctypes.c_double]
    kernel.restype = integer
    return kernel


def refracted_crop(texture, crop, path, depth, strength):
    kernel = rasterizer()
    if not kernel:
        return None
    ratio = texture.devicePixelRatioF()
    outlines = path.toSubpathPolygons(QTransform.fromScale(ratio, ratio))
    if len(outlines) != 1 or outlines[0].size() < 3:
        return None
    polygon = outlines[0]
    source = texture.toImage()
    if source.format() not in (QImage.Format_RGB32, QImage.Format_ARGB32_Premultiplied):
        source = source.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    frame = source.copy(crop)
    if frame.isNull():
        return None
    # Windows Qt 5 stores its QVector<QPointF> as contiguous pairs of doubles.
    # All three Qt buffers stay alive until the synchronous raster call returns.
    ok = kernel(int(source.constBits()), source.width(), source.height(), source.bytesPerLine()//4,
                int(frame.bits()), crop.x(), crop.y(), crop.width(), crop.height(), frame.bytesPerLine()//4,
                int(polygon.data()), polygon.size(), depth*ratio, strength)
    return QPixmap.fromImage(frame) if ok else None
