"""Color ramps and ring dimensions shared by resource, quota and device indicators."""
import math


# Each theme uses a readable low-intensity tone and a stronger tone of the same hue.
COLOR_RAMPS = {
    'green': ((0x26764f, 0x075a37), (0xa0e9be, 0x50cb8a)),
    'yellow': ((0x886305, 0x6c4600), (0xffe4a1, 0xf5bd47)),
    'lemon': ((0x697006, 0x515600), (0xe9f36b, 0xd4dd37)),
    'orange': ((0xa65019, 0x863305), (0xffca9d, 0xf58d49)),
    'red': ((0xb43a50, 0x8f1229), (0xffa1ac, 0xff6b7c)),
    'cyan': ((0x206b88, 0x135578), (0xa4e7f9, 0x57bee2)),
    'blue': ((0x3066a5, 0x1c4385), (0xb2cbff, 0x7d9ff7)),
    'purple': ((0x80539d, 0x65328c), (0xe2c5ff, 0xb990ed)),
    'maroon': ((0x96435f, 0x6f2046), (0xf2abc3, 0xe17da3)),
}
BATTERY_WARNING_LEVEL = 15
TRAY_RING_SIZES = (16, 20, 24, 32, 48, 64)


def connection_labels(connection):
    if isinstance(connection, tuple):
        adapter,network=connection
        return adapter or '网卡', network or '网络名称未知'
    return '网卡', '—' if connection is None else connection or '未连接'


def ring_dimensions(diameter, count=1):
    pitch = diameter / (2 * max(1, count) + 1)
    stroke = max(1., pitch * .64)
    radius = (diameter - stroke) / 2 - .6
    return radius, stroke, pitch


def today_ring_ink(dark):
    return '#d6d8da' if dark else '#a1a6aa'


def draw_tray_rings(painter, rect, readings, dark=False, *, used_today=(), compact=False):
    """Draw clockwise progress from twelve o'clock with a muted track."""
    from PyQt5.QtCore import QRectF, Qt
    from PyQt5.QtGui import QColor, QPainter, QPen

    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(Qt.NoBrush)
    center = rect.center()
    radius, width, pitch = ring_dimensions(min(rect.width(), rect.height()), len(readings))
    if compact:
        width=max(1.25,min(2.25,rect.height()*.12))
        radius=(min(rect.width(),rect.height())-width)/2-.45
    for index, (value, ink, stale) in enumerate(readings or [(None, '#8795a1', False)]):
        r = max(.55, radius - index * pitch)
        circle = QRectF(center.x() - r, center.y() - r, 2 * r, 2 * r)
        track = QColor(ink if value == 0 else '#aab3bc' if dark else '#657581')
        track.setAlpha(210 if value == 0 else 105)
        portion=used_today[index] if index<len(used_today) else None
        if portion and value is not None:
            portion=max(0.,min(portion,100-value))
            track=QColor('#aab3bc' if dark else '#657581');track.setAlpha(52)
        painter.setPen(QPen(track, width, Qt.DotLine if value is None or stale else Qt.SolidLine, Qt.RoundCap))
        painter.drawEllipse(circle)
        if value is not None and value > 0:
            painter.setPen(QPen(QColor(ink), width, Qt.SolidLine, Qt.FlatCap if portion else Qt.RoundCap))
            painter.drawArc(circle, 90 * 16, -round(value * 360 * 16 / 100))
        if portion and value is not None:
            start=round(value*57.6);end=round((value+portion)*57.6)
            painter.setPen(QPen(QColor(today_ring_ink(dark)),width,Qt.SolidLine,Qt.FlatCap))
            painter.drawArc(circle,90*16-start,start-end)
    painter.restore()


def band_ink(value, soft_at, strong_at, hue, light):
    """Interpolate within a band, including bands that strengthen as the value falls."""
    amount = min(1., max(0., (value - soft_at) / (strong_at - soft_at)))
    soft, strong = COLOR_RAMPS[hue][0 if light else 1]
    color = 0
    for shift in (16, 8, 0):
        first = (soft >> shift) & 255
        last = (strong >> shift) & 255
        color = (color << 8) | round(first + (last - first) * amount)
    return f'#{color:06x}'


def low_battery_ink(level, light):
    return band_ink(level, BATTERY_WARNING_LEVEL, 0, 'red', light)


def threshold(value,maximum=100,light=False):
    if (not isinstance(value, (int, float)) or not math.isfinite(value)
            or not isinstance(maximum, (int, float)) or not math.isfinite(maximum) or maximum <= 0):
        return None
    ratio = value / maximum
    if ratio >= .8:
        return band_ink(ratio, .8, 1, 'red', light)
    if ratio >= .6:
        return band_ink(ratio, .6, .8, 'yellow', light)
    return band_ink(ratio, 0, .6, 'green', light)


def memory_capacity(byte_count):
    return f'{byte_count / 2**30:.1f} GB'


def memory_text(record,cfg,*,percent_digits=0):
    if not record:
        return '—'
    if cfg.get('resource_memory_format','percent')=='used':
        return memory_capacity(record[1])
    return f'{record[0]:.{percent_digits}f}%'


def metric_number(service,key):
    if key in ('net_down','net_up'):
        pair=service.latest.get('network')
        return None if pair is None else pair[int(key=='net_up')]
    value=service.latest.get(key)
    if key=='memory':return value[0] if value is not None else None
    from resource_options import SENSOR_UNITS
    if key in SENSOR_UNITS:
        reading=service.sensors.values.get(key) if service.sensors else None
        return reading.get('value') if reading else None
    return value if isinstance(value,(int,float)) else None


def sensor_text(key,reading,cfg,*,compact=False):
    from resource_options import SENSOR_UNITS
    value=reading.get('value')
    source=reading['source']
    space='' if compact else ' '
    if key=='gpu_memory':
        used,total=reading.get('used_bytes'),reading.get('total_bytes')
        def capacity(size):
            if size<2**30:return f'{size/2**20:.0f} MB'
            return f'{size/2**30:.2f} GB'
        if used is not None:
            shown=capacity(used)
            source+=' · '+shown+((' / '+capacity(total)) if total else '')
            if value is not None:source+=f' · {value:g}%'
            if cfg.get('resource_gpu_memory_format','used')=='used' or value is None:
                if value is None:source+=' · 未提供显存总量'
                return (shown.replace(' ','') if compact else shown),source
        elif cfg.get('resource_gpu_memory_format','used')=='used':
            source+=' · 此来源仅提供占用率'
    if value is None:
        return '—',source
    return f"{value:g}{space}{reading.get('unit',SENSOR_UNITS[key])}",source


def transfer_inks(service, key, number, light, use_thresholds=True):
    """Direction and value inks for a transfer rate in bytes per second."""
    from resource_options import RATE_BANDS
    if type(number) not in (int,float) or not math.isfinite(number) or number<0:
        return None, None
    hue = {'net_up':'orange', 'net_down':'blue'}.get(key,'green')
    direction = band_ink(0,0,1,hue,light)
    if not use_thresholds:
        return direction, direction
    warn, high = service.cfg.get('resource_rate_bands',{}).get(key,RATE_BANDS[key])
    speed = number/2**20
    if speed >= high:
        return direction, band_ink(speed,high,2*high,'red',light)
    if speed >= warn:
        if key=='net_up':
            lemon = band_ink(speed,warn,high,'lemon',light)
            return lemon, lemon
        return direction, band_ink(speed,warn,high,'yellow',light)
    return direction, band_ink(speed,0,warn,hue,light)


def value_shade(service,key,number,light):
    from resource_options import RATE_BANDS
    if key in RATE_BANDS:
        return transfer_inks(service,key,number,light)[1]
    from hardware_calibration import effective_limit
    return threshold(number,effective_limit(service,key),light)


def metric_ink(service,key,light,fallback,displayed=None):
    if not service.cfg.get('resource_threshold',True):return fallback
    if displayed is not None and key in ('cpu_fan','gpu_fan','board_fan'):
        try:number=float(displayed.removesuffix(' RPM'))
        except ValueError:return fallback
    else:number=metric_number(service,key)
    return value_shade(service,key,number,light) or fallback


def default_limit(key):
    return 100 if key in ('cpu','gpu','memory','gpu_memory','disk_activity') or key.endswith('_temp') else 0
