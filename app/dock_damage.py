"""Visible changes between two animation ticks of the horizontal Dock."""
import math

from PyQt5.QtCore import QRect, QRectF
from PyQt5.QtGui import QFont, QFontMetrics, QRegion

from liquid_glass import GLASS_MATERIALS


def _box(left, top, right, bottom, pad=2):
    x, y = math.floor(left)-pad, math.floor(top)-pad
    return QRect(x, y, math.ceil(right)+pad-x, math.ceil(bottom)+pad-y)


def motion_parts(dock):
    bar = dock.bar_rect_f()
    top, bottom = bar.top(), bar.bottom()
    parts = {}
    glass = dock.cfg.get('dock_material', 'liquid') in GLASS_MATERIALS
    state = getattr(dock, '_glass_feedback', None)
    down = dock.bump_down()
    height = dock.bump_max()*dock.stretch if dock.cfg.get('motion_enabled', True) else 0.
    center = dock.mouse_smooth
    if not dock.cfg.get('clear_background'):
        for i, (left, right) in enumerate(dock.shape_segments(bar)):
            peak = height * max(0., min(1., min(center-left, right-center)/max(1., dock.icon_size*.55)))
            if peak <= .25:
                peak = 0.
            press = state.press if glass and state and left <= state.contact.x() <= right else 0.
            shell = _box(left, top-(0. if down else peak), right, bottom+(peak if down else 0.), 5)
            # These values affect the gradient across the entire segment. A
            # crest travelling at the same height changes only its own shoulder.
            parts['shell', i] = (shell, left, right, top, bottom, peak, press)
            if peak:
                reach = 1.44*dock.wave_width + 12.
                parts['crest', i] = (_box(max(left, center-reach), shell.top(),
                                          min(right, center+reach), shell.bottom()), center, dock.wave_width)
        if glass and state and state.hover and dock.cfg.get('motion_enabled', True):
            point = state.pointer
            # The optical brush is clamped to 84 logical pixels.
            parts['glint'] = (_box(point.x()-85, point.y()-85, point.x()+85, point.y()+85),
                              point.x(), point.y(), state.hover)
        elif not glass and dock.spec_alpha > .01:
            # All finishes use a specular brush no wider than 1.9 bar heights.
            reach = 2*bar.height()
            parts['spec'] = (_box(dock.spec_x-reach, top-height, dock.spec_x+reach, bottom+height),
                             dock.spec_x, dock.spec_alpha)

    previous = dock._motion_parts or {}
    reflect = dock.cfg.get('dock_reflections', True)
    for i, (cx, w, h, anchor, separator) in enumerate(dock.rects):
        if separator:
            parts['divider', i] = (_box(cx-3, top, cx+3, bottom), cx, anchor)
            continue
        item = dock.items[i]
        feedback = dock.icon_feedback[i]
        reflection = item.get('_reflection_ratio', 0.) if reflect else 0.
        key = 'icon', i
        old = previous.get(key)
        layout = (cx, w, h, anchor, down)
        style = (feedback.hover, feedback.press, feedback.release,
                 dock.selected_item == ('entry', item['path']), reflection, dock.icon_size)
        # Icons in adjacent groups often stay still throughout a sweep.
        if old and old[2] == layout and old[3] == style:
            parts[key] = old
            continue
        rect = feedback.rect(cx, w, h, anchor, down)
        dot_bottom = anchor + (dock.icon_size+12 if down else dock.icon_size*.10+9)
        bounds = _box(rect.left(), min(rect.top(), anchor-9), rect.right(),
                      max(rect.top()+rect.height()*(1+reflection), dot_bottom), 6)
        # QRectF uses Qt's fuzzy coordinate comparison. Accumulating a row of
        # fractional widths can otherwise dirty a stationary icon at 1e-12 px.
        parts[key] = old if old and old[0]==bounds and old[1]==rect and old[3]==style else (bounds,rect,layout,style)
    for key, rect in dock.extras.rects().items():
        bounds = rect.adjusted(-6,-10,6,10).toAlignedRect()
        feedback = dock.icon_feedback.get(key)
        parts['utility', key] = (bounds, rect.getRect(),
                                 (feedback.hover, feedback.press, feedback.release,
                                  dock.extras.hover == key, dock.selected_item == ('utility', key)) if feedback else ())

    index = dock.label_index
    if dock.cfg.get('show_name', True) and dock.label_alpha > .02 and 0 <= index < len(dock.rects):
        name = dock.items[index]['name']
        metrics = QFontMetrics(QFont('Microsoft YaHei UI', dock.font_pt))
        width = metrics.horizontalAdvance(name) + 24
        x = min(max(dock.rects[index][0]-width/2, 4.), max(4., dock.width()-width-4.))
        label = QRectF(x, dock.label_top_y(bar), width, dock.label_height())
        parts['label'] = (label.adjusted(-2,-2,2,2).toAlignedRect(), label.getRect(), name, dock.label_alpha)
    return parts


def update_motion(dock):
    current = motion_parts(dock)
    previous, dock._motion_parts = dock._motion_parts, current
    if previous is None:
        dock.update()
        return
    damage = QRegion()
    for key, part in current.items():
        old = previous.get(key)
        if old is not part and old != part:
            damage += part[0]
            if old and old[0] != part[0]:
                damage += old[0]
    for key in previous.keys() - current.keys():
        damage += previous[key][0]
    if not damage.isEmpty():
        # Only the display timer calls update_motion. Delaying this paint to a
        # low-priority UpdateRequest can merge several different icon poses.
        # Input handlers still only queue movement, never paint synchronously.
        if dock.timer.isActive():
            dock.repaint(damage)
        else:
            dock.update(damage)
