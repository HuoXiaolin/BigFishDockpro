"""Layout of live upload/download readings on desktop widgets and the taskbar."""
from functools import lru_cache
from typing import NamedTuple
from PyQt5.QtCore import QPointF, Qt
from PyQt5.QtGui import QColor, QFontMetrics, QFontMetricsF
from resource_labels import readout_label
from resource_status import band_ink, value_shade


@lru_cache(maxsize=256)
def rate_parts(formatted):
    for suffix, unit in (('MB/s','MB/s'),('KB/s','KB/s'),('B/s','B/s'),('M/s','MB/s'),('K/s','KB/s')):
        if formatted.endswith(suffix):
            return formatted[:-len(suffix)].rstrip(), unit
    return formatted, ''


def rate(value):
    if value < 1024:
        return f'{value:.0f} B/s'
    if value < 2**20:
        return f'{value/1024:.1f} KB/s'
    return f'{value/2**20:.1f} MB/s'


def fitted_text(metrics, text, width):
    if metrics.horizontalAdvance(text) <= width:
        return text
    return metrics.elidedText(text, Qt.ElideRight, max(0, int(width)))


class ReadoutWidths(NamedTuple):
    label: int
    number: int
    unit: int

    def total(self,label_gap,unit_gap):
        return self.label + label_gap + self.number + (unit_gap+self.unit if self.unit else 0) + 1

    def offsets(self,width,label_gap,unit_gap):
        value_space = self.number + (unit_gap+self.unit if self.unit else 0)
        name_width = min(self.label,max(0,width-value_space-label_gap-1))
        value_x = name_width+label_gap
        return value_x, value_x+self.number+unit_gap


def rate_inks(service, key, number, light, ink, muted, use_thresholds, adapt=None):
    if number is None:return muted, muted, ink
    base = band_ink(0,0,1,'orange' if key=='net_up' else 'blue',light)
    shade = value_shade(service,key,number,light) if use_thresholds else base
    accent = adapt(shade) if adapt else shade
    arrow = (adapt(base) if adapt else base) if number>0 else muted
    return arrow, accent, ink


def draw_rate_line(painter, x, baseline, width, label, formatted, inks, widths, label_gap, unit_gap):
    metrics = painter.fontMetrics()
    number, unit = rate_parts(formatted)
    value_x, unit_x = widths.offsets(width,label_gap,unit_gap)
    shown = fitted_text(metrics,label,value_x-label_gap)
    number = fitted_text(metrics,number,min(width-value_x,widths.number))
    for text, left, color in ((shown,x,inks[0]),(number,x+value_x,inks[1]),(unit,x+unit_x,inks[2])):
        if text:
            painter.setPen(QColor(color))
            painter.drawText(QPointF(left,baseline),text)


def network_rows(service, *, compact):
    values = service.latest.get('network')
    rows=[]
    for key,index in (('net_up',1),('net_down',0)):
        number = values[index] if values else None
        formatted = rate(number) if number is not None else '—'
        label=readout_label(service.cfg,key) if compact else ('↑' if key=='net_up' else '↓')
        rows.append((key,label,formatted,number))
    return rows


def network_fields(font, rows):
    fm=QFontMetrics(font)
    widths=ReadoutWidths(max(fm.horizontalAdvance(label) for _,label,_,_ in rows),
                         max(fm.horizontalAdvance(rate_parts(value)[0]) for _,_,value,_ in rows),
                         fm.horizontalAdvance('MB/s'))
    return widths,max(1,fm.horizontalAdvance(' '))


def draw_network_pair(painter, rect, service, colors, font, adapt=None, *, compact=False):
    painter.save()
    painter.setClipRect(rect, Qt.IntersectClip)
    painter.setFont(font)
    glyph = QFontMetricsF(font).tightBoundingRect('↑↓0123456789.MB/s')
    rows=network_rows(service,compact=compact)
    widths,gap=network_fields(font,rows)
    for row,(key,label,formatted,number) in enumerate(rows):
        center = rect.top()+(row+.5)*rect.height()/2
        inks = rate_inks(service,key,number,colors['light'],colors['ink'],colors['muted'],
                         service.cfg.get('resource_threshold',True),adapt)
        draw_rate_line(painter,rect.left(),center-glyph.center().y(),rect.width(),label,formatted,inks,widths,gap,gap)
    painter.restore()
    return min(rect.width(), widths.total(gap,gap))
