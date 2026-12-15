"""Text layout and live text layers for the folded capsule."""
from dataclasses import dataclass
from functools import lru_cache

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QFont, QFontMetrics, QFontMetricsF, QStaticText


MARQUEE_SPEED = 32
MARQUEE_GAP = 20
MARQUEE_START_PAUSE = .65
MARQUEE_LOOP_PAUSE = 5


def marquee_frame(elapsed, span):
    """Return the fractional position and the time until motion resumes."""
    elapsed -= MARQUEE_START_PAUSE
    if elapsed < 0:
        return 0., -elapsed
    travel = span / MARQUEE_SPEED
    cycle = travel + MARQUEE_LOOP_PAUSE
    phase = elapsed % cycle
    if phase >= travel:
        return 0., cycle - phase
    return phase * MARQUEE_SPEED, 0.


@dataclass
class MarqueeLine:
    area: QRectF
    font: QFont
    label: str
    ink: QColor
    baseline: float
    scale: float
    span: float
    since: float = 0.
    shift: float = 0.

    def __post_init__(self):
        # Keep the shaped glyphs with this visible line only. Scrolling changes
        # the translation, not the font, text or glyph positions.
        self.glyphs = QStaticText(self.label)
        self.glyphs.setTextFormat(Qt.PlainText)
        self.top = -QFontMetricsF(self.font).ascent()

    def paint(self, painter, now):
        self.shift = marquee_frame(now-self.since, self.span)[0]
        painter.save()
        painter.setClipRect(self.area, Qt.IntersectClip)
        painter.setFont(self.font)
        painter.setPen(self.ink)
        painter.translate(self.area.left()-self.shift, self.baseline)
        painter.scale(self.scale, self.scale)
        painter.drawStaticText(QPointF(0,self.top), self.glyphs)
        if self.span-self.shift < self.area.width():
            painter.drawStaticText(QPointF(self.span/self.scale,self.top), self.glyphs)
        painter.restore()


class CompactOverlays:
    """Collect only overflowing lines as the real, visible slots are painted."""
    def __init__(self, motion):
        self.motion = motion
        self.layers = []
        self.lines = {}
        self.page_turn = None

    def marquee(self, kind, area, label, ink, font, *, baseline=None, scale=1., advance=None):
        if not self.motion or area.isEmpty() or scale <= 0:
            return False
        if advance is None:
            advance = QFontMetrics(font).horizontalAdvance(label)
        if advance*scale <= area.width():
            return False
        if baseline is None:
            metrics = QFontMetrics(font)
            baseline = area.center().y() + (metrics.ascent()-metrics.descent())/2
        # Width and position may change when adjacent badges refresh.
        key = (kind, label)
        if key in self.lines:
            index = 1
            while (key, index) in self.lines:
                index += 1
            key = key, index
        self.lines[key] = MarqueeLine(area, font, label, QColor(ink), baseline, scale, advance*scale+MARQUEE_GAP)
        return True


def line_heights(height, style):
    gap = 1 if height < 26 else 2
    available = max(0, height-gap)
    upper = round(available * (.5 if style == 'rates' else .44))
    return upper, available-upper


@lru_cache(maxsize=64)
def readout_fonts(panel_height, dense):
    # Use the original widget type sizes. Only the clock sizes its glyphs to the tile.
    caption_size = 8 if panel_height < 38 else 9
    value_size = 10 if dense else 11
    if panel_height < 30:
        line_room = max(5, (panel_height-8)//2)
        caption_size = min(caption_size, line_room)
        value_size = min(value_size, line_room)
    caption = QFont()
    # Avoid bitmap CJK strikes and LCD colour fringes on translucent surfaces.
    caption.setStyleStrategy(QFont.PreferAntialias | QFont.PreferOutline | QFont.NoSubpixelAntialias)
    caption.setHintingPreference(QFont.PreferNoHinting)
    caption.setWeight(QFont.Normal)
    value = QFont(caption)
    caption.setPixelSize(caption_size)
    value.setPixelSize(value_size)
    return caption, value


def draw_stacked_text(painter, rect, rows, colors, style, fonts, *, overlays=None, caption_area=None):
    if rect.isEmpty():
        return
    height = round(rect.height())
    heights = line_heights(height, style)
    lines = []
    for value, color, font, room in zip(rows, colors, fonts, heights):
        metrics = QFontMetricsF(font)
        advance = metrics.horizontalAdvance(value)
        if style != 'clock' and advance > rect.width():
            value = metrics.elidedText(value, Qt.ElideRight, rect.width())
        lines.append((value, color, font, room, advance, metrics.tightBoundingRect(value)))
    inset = .5
    if style == 'resource' and len(lines) == 2 and all(line[0] for line in lines):
        # Move each line inward by half of 30% of the visible blank gap.
        blank = rect.height() - 2*inset - sum(line[-1].height() for line in lines)
        inset += .15 * max(0., blank)
    painter.save()
    painter.setClipRect(rect, Qt.IntersectClip)
    for index, (value, color, font, room, advance, glyphs) in enumerate(lines):
        # Only the name can move. Keep the value, units and their original
        # baseline even for a long custom name near a rounded end.
        if index == 0 and caption_area is not None and overlays is not None and advance > rect.width():
            if overlays.marquee('reading', caption_area, rows[0], color, font, advance=advance):
                continue
        if not value or room <= 0:
            continue
        x = rect.left()
        scale = horizontal = 1.
        if style == 'clock':
            scale = min(1., room / (glyphs.height()+1))
            horizontal = min(scale, rect.width()/max(1.,advance))
            scale = min(scale,horizontal/.80)
            x = rect.center().x()-horizontal*advance/2
        # Anchor the ink, including Chinese fallback glyphs and descenders, at
        # the two outer edges. Font line spacing would leave unequal blank space.
        baseline = (rect.top()+inset-scale*glyphs.top() if index == 0 else
                    rect.bottom()-inset-scale*glyphs.bottom())
        painter.save()
        painter.setFont(font)
        painter.setPen(QColor(color))
        painter.translate(x, baseline)
        painter.scale(horizontal, scale)
        painter.drawText(QPointF(), value)
        painter.restore()
    painter.restore()
