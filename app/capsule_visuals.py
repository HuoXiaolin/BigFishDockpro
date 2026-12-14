"""Typography and plot primitives for the expanded capsule pages."""
from functools import lru_cache
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QFont, QFontDatabase, QLinearGradient, QPainter, QPainterPath, QPen


def accent(light):
    return '#175fc4' if light else '#8ac2ff'


@lru_cache(maxsize=1)
def ui_family():
    # Some Windows installations omit the optional simplified Chinese fonts.
    return 'Noto Sans SC' if 'Noto Sans SC' in QFontDatabase().families() else 'Microsoft YaHei UI'


@lru_cache(maxsize=96)
def ui_font(size, weight=QFont.Normal, numeric=False):
    # Segoe's numerals stay aligned. Use the UI cut rather than a bitmap CJK fallback.
    font = QFont('Segoe UI' if numeric else ui_family())
    font.setStyleStrategy(QFont.PreferAntialias | QFont.PreferOutline | QFont.NoSubpixelAntialias)
    font.setHintingPreference(QFont.PreferNoHinting)
    font.setPixelSize(size)
    font.setWeight(weight)
    return font


def text(painter, rect, value, color, size=11, bold=False, align=Qt.AlignLeft):
    if rect.isEmpty() or not value:
        return
    painter.setRenderHint(QPainter.TextAntialiasing)
    painter.setFont(ui_font(size, QFont.DemiBold if bold else QFont.Normal, value.isascii()))
    painter.setPen(QColor(color))
    label = painter.fontMetrics().elidedText(value, Qt.ElideRight, int(rect.width()))
    painter.drawText(rect, Qt.AlignVCenter | Qt.TextSingleLine | align, label)


def curve(points):
    """Interpolate samples without introducing peaks, including on uneven time steps."""
    path = QPainterPath(points[0])
    slopes = []
    for a, b in zip(points, points[1:]):
        dx = b.x() - a.x()
        slopes.append((b.y() - a.y()) / dx if dx > 0 else 0.)
    if not slopes:
        return path
    tangents = [slopes[0]]
    for before, after in zip(slopes, slopes[1:]):
        # Limit both handles to one third of the segment height. A flat or
        # reversing slope has a horizontal tangent at the actual sample.
        tangents.append(min((before, after), key=abs) if before * after > 0 else 0.)
    tangents.append(slopes[-1])
    for i, (a, b) in enumerate(zip(points, points[1:])):
        dx = (b.x() - a.x()) / 3
        path.cubicTo(a.x() + dx, a.y() + tangents[i] * dx,
                     b.x() - dx, b.y() - tangents[i + 1] * dx, b.x(), b.y())
    return path


def plot_line(painter, points, ink, baseline, *, markers=False):
    """Paint one run. Callers split runs across missing readings."""
    if not points:
        return
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    color = QColor(ink)
    if len(points) > 1:
        line = curve(points)
        top = min(point.y() for point in points)
        if baseline > top + 1:
            area = QPainterPath(line)
            area.lineTo(points[-1].x(), baseline)
            area.lineTo(points[0].x(), baseline)
            area.closeSubpath()
            wash = QLinearGradient(0, top, 0, baseline)
            tint = QColor(color)
            tint.setAlpha(57)
            wash.setColorAt(0, tint)
            tint.setAlpha(2)
            wash.setColorAt(1, tint)
            painter.fillPath(area, wash)
        painter.strokePath(line, QPen(color, 1.65, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setPen(Qt.NoPen)
    painter.setBrush(color)
    radius = 1.85 if markers else 1.7
    for point in points if markers else points[-1:]:
        painter.drawEllipse(point, radius, radius)
    painter.restore()


def bar_brush(rect, ink):
    color = QColor(ink)
    brush = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    brush.setColorAt(0, color)
    color.setAlpha(round(color.alpha() * .67))
    brush.setColorAt(1, color)
    return brush
