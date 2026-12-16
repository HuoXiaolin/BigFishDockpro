"""Optical feedback for Dock icons. All coordinates are logical pixels."""
import math
from functools import lru_cache

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient


def smoothstep(amount):
    amount = max(0., min(1., amount))
    return amount * amount * (3. - 2. * amount)


class IconFeedback:
    def __init__(self):
        self.hover = self.press = self.release = 0.

    def advance(self, dt, hovered, pressed, animate):
        hover = float(hovered and animate)
        pressure = float(pressed and animate)
        if self.hover == hover and self.press == pressure and self.release == 0.:
            return False
        def approach(value, target, duration):
            delta = value-target
            return target if abs(delta)<.008 or not animate else target+delta*math.exp(-dt/duration)
        self.hover = approach(self.hover,hover,.060)
        self.press = approach(self.press,pressure,.033)
        self.release = max(0.,self.release-dt/.23) if animate else 0.
        return True

    def rect(self, cx, width, height, anchor, down):
        if not self.hover and not self.press and not self.release:
            return QRectF(cx-width/2, anchor if down else anchor-height, width, height)
        # Release starts at the held pose, with one small overshoot.
        pulse = math.sin(math.pi*self.release) * self.release
        lift = min(4., height*.067) * (self.hover*(1.-self.press) + .75*pulse)
        width *= 1. + .025*self.press + .028*pulse
        height *= 1. - .075*self.press + .065*pulse
        top = anchor+lift if down else anchor-lift-height
        return QRectF(cx-width/2,top,width,height)


@lru_cache(maxsize=8)
def _pool(rgb):
    # The gradient is the same at every step, only its extent and opacity
    # change. Keep eight premultiplied 96 x 24 light patches at most (72 KiB).
    image = QImage(96, 24, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.translate(48., 12.)
    p.scale(48., 12.)
    pool = QRadialGradient(QPointF(), 1.)
    fill = QColor.fromRgb(rgb)
    for stop, strength in ((0., .48), (.48, .27), (1., 0.)):
        fill.setAlpha(round(190 * strength))
        pool.setColorAt(stop, fill)
    p.fillRect(QRectF(-1,-1,2,2), pool)
    p.end()
    return image


def paint_contact(painter, rect, anchor, down, colors, feedback, selected):
    pressure, release = feedback.press, feedback.release
    amount = max(feedback.hover, release, .55 if selected else 0.)
    if amount < .012:
        return
    accent = QColor(colors.get('theme_color') or ('#2b849e' if colors['light'] else '#91d9ea'))
    if colors['light'] and accent.lightnessF() > .6:
        accent = accent.darker(145)
    cx = rect.center().x()
    sign = -1 if down else 1
    y = anchor + sign * 1.5
    width = rect.width() * (.53 + .15 * release + .10 * pressure)
    height = max(3.5, min(8., rect.height() * .15))
    opacity = painter.opacity()
    painter.setOpacity(opacity * amount)
    painter.drawImage(QRectF(cx-width/2, y-height/2, width, height), _pool(accent.rgb()))
    painter.setOpacity(opacity)
    if not selected and release <= .01:
        return
    # A short, tapered caustic below the icon. The process indicator has its
    # own slot further from the anchor, so launch feedback cannot obscure it.
    half = rect.width() * (.22 + .12 * math.sin(math.pi * release))
    arc = QPainterPath(QPointF(cx-half, y))
    arc.quadTo(cx, y+sign*height*.48, cx+half, y)
    light = QLinearGradient(cx-half,y,cx+half,y)
    center = accent.darker(158) if colors['light'] else accent.lighter(150)
    for stop, strength in ((0., 0.), (.26,.68), (.55,1.), (.84,.42), (1.,0.)):
        center.setAlpha(round((155+75*release)*strength))
        light.setColorAt(stop,center)
    painter.save()
    painter.setPen(QPen(light, min(2., 1.25 + .65*release), Qt.SolidLine, Qt.RoundCap))
    painter.setBrush(Qt.NoBrush)
    painter.drawPath(arc)
    painter.restore()
