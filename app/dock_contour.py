"""The Dock's free-edge profile, shared by the live bar and its settings preview."""
import math
from functools import lru_cache

from PyQt5.QtCore import QRectF
from PyQt5.QtGui import QPainterPath


BUMP_LEVELS = [('low', '低（轻微）', .48), ('mid', '中（默认）', 1.), ('high', '高（明显）', 1.62)]
BUMP_SCALE = {key: scale for key, _, scale in BUMP_LEVELS}


def bump_height(icon_size, level):
    return icon_size * .31 * BUMP_SCALE.get(level, 1.)


@lru_cache(maxsize=4)
def _corners(exponent):
    power = 2. / max(2.01, exponent)
    result = []
    for quarter in range(-1, 3):
        points = []
        for index in range(1, 17):
            angle = (quarter + index/16.) * math.pi/2
            dx, dy = math.cos(angle), math.sin(angle)
            points.append((math.copysign(abs(dx)**power, dx), math.copysign(abs(dy)**power, dy)))
        result.append(points)
    return result


def segment_path(rect, radius, center, icon_width, icon_size, height, down, exponent=4.):
    clearance = min(center-rect.left(), rect.right()-center)
    peak = height * max(0., min(1., clearance / max(1., icon_size*.55)))
    if peak <= .25:
        # Keep unbent groups independent of pointer position. A copy shares
        # Qt's path data until a caller actually edits it.
        return QPainterPath(_flat_path(rect.getRect(), radius, exponent))
    return _path(rect, radius, center, icon_width, peak, down, exponent)


@lru_cache(maxsize=48)
def _flat_path(bounds, radius, exponent):
    return _path(QRectF(*bounds), radius, 0., 0., 0., False, exponent)


def _path(rect, radius, center, icon_width, peak, down, exponent):
    left, right, top, bottom = rect.left(), rect.right(), rect.top(), rect.bottom()
    r = min(radius, rect.width() / 2. - .5, rect.height() / 2.)
    reach = icon_width * 1.44
    free = bottom if down else top

    def edge_y(x, y):
        if peak <= .25 or abs(x-center) >= reach or abs(y-free) >= r:
            return y
        depth = abs(y-free)/r
        weight = 1. - depth*depth*(3.-2.*depth)
        lift = peak * .5 * (1. + math.cos(math.pi*(x-center)/reach))
        return y + weight * (lift if down else -lift)

    # Anchor the crest exactly over the icon even at small sizes. The cosine
    # meets each shoulder horizontally and spans the magnified icon width.
    def edge(path, start, end, y):
        lo, hi = max(min(start,end), center-reach), min(max(start,end), center+reach)
        if peak > .25 and hi > lo:
            count = max(4, math.ceil((hi-lo) / 4.5))
            xs = [lo + (hi-lo)*i/count for i in range(count+1)]
            if lo < center < hi:
                xs[min(count-1,max(1,round(count*(center-lo)/(hi-lo))))] = center
            for x in xs if start <= end else reversed(xs):
                path.lineTo(x, edge_y(x, y))
        path.lineTo(end, edge_y(end,y))

    path = QPainterPath()
    path.moveTo(left+r, edge_y(left+r,top))
    def corner(cx, cy, points):
        for dx, dy in points:
            x, y = cx+dx*r, cy+dy*r
            path.lineTo(x, edge_y(x,y))
    tr, br, bl, tl = _corners(exponent)
    if down:
        path.lineTo(right-r, top)
    else:
        edge(path, left+r, right-r, top)
    corner(right-r, top+r, tr)
    path.lineTo(right, bottom-r)
    corner(right-r, bottom-r, br)
    if down:
        edge(path, right-r, left+r, bottom)
    else:
        path.lineTo(left+r, bottom)
    corner(left+r, bottom-r, bl)
    path.lineTo(left, top+r)
    corner(left+r, top+r, tl)
    path.closeSubpath()
    return path
