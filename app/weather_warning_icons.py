"""Weather pictograms for small badges. The feed determines which alerts are shown."""
from functools import lru_cache
import re
import struct

# More specific compound hazards come first, e.g. sea fog versus inland fog.
SYMBOLS = (
    (('海上大风','海区大风','海面大风','海上雷雨大风'), 'sea_wind'),
    (('海雾','海上大雾','海区大雾','海面大雾'), 'sea_fog'),
    (('风暴潮','海浪','巨浪','海啸','大潮'), 'wave'),
    (('台风','热带风暴','热带气旋','飓风'), 'cyclone'),
    (('龙卷','尘卷'), 'tornado'),
    (('沙尘','扬沙','浮尘','沙暴'), 'dust'),
    (('霾','空气污染','重污染','臭氧'), 'haze'),
    (('雷','强对流','飑线'), 'storm'),
    (('大风','狂风','阵风','焚风','干热风'), 'wind'),
    (('冰雹','冰粒','雹'), 'hail'),
    (('道路结冰','道路冰冻','路面结冰','道路冰雪','道路积冰'), 'icy_road'),
    (('冻雨','雨凇','电线积冰'), 'freezing_rain'),
    (('积雪','暴雪','风雪','雪灾','降雪','雪'), 'snow'),
    (('霜冻','冰冻','结冰'), 'frost'),
    (('寒潮','低温','降温','倒春寒','寒冷','冷害'), 'cold'),
    (('高温','炎热','热浪','中暑'), 'heat'),
    (('森林火','草原火','火险','火灾'), 'fire'),
    (('山洪','洪水','洪涝','内涝','积涝','积水','渍涝'), 'flood'),
    (('地质灾害','滑坡','崩塌','泥石流','雪崩'), 'landslide'),
    (('干旱','旱灾','缺水'), 'drought'),
    (('暴雨','强降水','短时强降雨','雨'), 'rain'),
    (('大雾','浓雾','雾','低能见度'), 'fog'),
    (('雷达回波','气压'), 'pressure'),
)

# A 24-unit viewbox keeps a consistent silhouette at 10–24 logical pixels.
PATHS = {
    'wind':'M2 8h11c4 0 4-6 .7-6-1.5 0-2.4 1-2.4 2.2 M2 12h16c5 0 5-7 1-7 M5 16h9c4 0 4 6 .8 6-1.5 0-2.4-1-2.4-2',
    'sea_wind':'M2 7h11c4 0 4-5 .7-5 M4 11h14c4 0 4-5 .7-5 M2 17q2.5 3 5 0t5 0 5 0 5 0 M2 21q2.5 2.5 5 0t5 0 5 0 5 0',
    'sea_fog':'M4 4h13 M7 8h14 M2 12h13 M2 18q2.5 3 5 0t5 0 5 0 5 0',
    'wave':'M2 16c4.5 0 5-9 12-11 3-.8 5 .1 6 2.4-4-1.5-6 2.6-3.6 5.6 1.6 2 4 2.4 5.6 2.1 M2 20q2.5 2.4 5 0t5 0 5 0 5 0',
    'cyclone':'M2 13C3 5 9 2 16 3 M22 11c-1 8-7 11-14 10 M18 12a6 6 0 1 1-12 0 6 6 0 1 1 12 0 M13.5 12a1.5 1.5 0 1 1-3 0 1.5 1.5 0 1 1 3 0',
    'tornado':'M2 4q10-2 20 0 M4 8h15 M7 12h10 M10 16h5 M11 20l-3 2',
    'dust':'M2 8c4-2 6 1 9 0 3-1 3-5 .4-5 M3 13c4-2 6 2 10 0s5-1 8 0 M5 18h.4 M10 21h.4 M15 17h.4 M20 20h.4',
    'haze':'M5 10a6.5 6.5 0 0 1 13 0 M3 11h11 M8 15h13 M2 19h13 M18 19h3',
    'fog':'M4 5h14 M2 10h12 M9 15h13 M3 20h13',
    'storm':'M4 12a4 4 0 0 1 .2-8 6 6 0 0 1 11.2 1 3.8 3.8 0 1 1 2.4 7 M13 9l-5 7h5l-2 6 7-10h-5z',
    'rain':'M3 12a4 4 0 0 1 1.5-7.7A6 6 0 0 1 16 5a3.7 3.7 0 1 1 2 7z M6 16l-2 4 M12 16l-2 5 M18 16l-2 4',
    'snow':'M12 2v20 M3.4 7l17.2 10 M3.4 17 20.6 7 M9 4l3 3 3-3 M9 20l3-3 3 3 M4 10l4-1-1-4 M17 19l-1-4 4-1 M4 14l4 1-1 4 M17 5l-1 4 4 1',
    'hail':'M4 11a4 4 0 0 1 1-7 6 6 0 0 1 11 1 3.5 3.5 0 1 1 2.5 6z M4 17l2-2 2 2-2 2z M10 20l2-2 2 2-2 2z M16 16l2-2 2 2-2 2z',
    'icy_road':'M6 3 2 21 M17 3l5 18 M11 4v2 M11 9v2 M10 19c7-1-1-3 5-5 M14 22c7-2-.5-4 5-6',
    'freezing_rain':'M8 2S2.8 8.2 3 11.7a5 5 0 0 0 9.7 1.8 M15 8l-2-3 M16 13v9 M12 15l8 5 M12 20l8-5',
    'frost':'M2 19h20 M12 3v12 M8 5l4 3 4-3 M5 10l7 4 7-4 M5 14v-4l4-1 M19 14v-4l-4-1',
    'cold':'M6 14V5a2 2 0 0 1 4 0v9a4 4 0 1 1-4 0z M8 10v7 M17 4v12 M14 13l3 3 3-3',
    'heat':'M5 14V4a2 2 0 0 1 4 0v10a4 4 0 1 1-4 0z M7 7v10 M20 9a3 3 0 1 1-6 0 3 3 0 1 1 6 0 M17 2v1 M17 15v1 M22 5l-1 1 M22 13l-1-1',
    'fire':'M12 2c1 6 6 7 6 10 1-1 1.5-2 1.5-3 5 8-.5 13-7.5 13S2 16 5.5 10c1 2 2 2.5 3 2 .5-4 1-6 3.5-10z M11 20c-1.5-2 .2-4 2-6 0 2 3 3 1.5 6',
    'flood':'M2 10l7-6 7 6 M5 9v5 M13 9v5 M2 16q2.5 3 5 0t5 0 5 0 5 0 M2 20q2.5 3 5 0t5 0 5 0 5 0',
    'landslide':'M2 20l7-15 4 8 M8 9l2 3 M15 6l2 1-1 3-2-1z M15 14l3-1 2 3-4 1z M4 21h18',
    'drought':'M4 10a4 4 0 0 1 8 0 M8 2v1 M15 4l-1 1 M2 13h20 M14 13l-3 4 3 3-1 2 M11 17l-5 1',
    'pressure':'M3 18a10 10 0 1 1 18 0 M12 14l5-6 M6 12h1 M12 5v2 M17 15h2',
    'warning':'M10.6 3.6q1.4-2.5 2.8 0l8.2 14.7q1.2 2.2-1.3 2.2H3.7q-2.5 0-1.3-2.2z M12 8v5 M12 17h.01',
}


def symbol_for(label):
    return next((symbol for words,symbol in SYMBOLS if any(w in label for w in words)),'warning')


# Fill, ink on a light surface, ink on a dark surface.
TONES = {
    'blue': ('#368df0','#144e93','#abd6ff'), 'yellow': ('#f4c527','#735600','#ffe58d'),
    'orange': ('#ef8a32','#913c08','#ffc18e'), 'red': ('#ea4b57','#99213a','#ffafba'),
    'teal': ('#42ae91','#205e4b','#a6efd5'), 'marine': ('#30a5bc','#165b70','#9fe7f5'),
    'sand': ('#c28d41','#785021','#efce93'), 'smoke': ('#a08ba6','#69526b','#dfc4df'),
    'mist': ('#90a7b8','#445d6d','#d1e1ec'), 'ice': ('#75becf','#306777','#c7f1ff'),
    'violet': ('#9b7dda','#604486','#ddc3ff'), 'earth': ('#ad7964','#744936','#ecc7ae'),
    'slate': ('#879aab','#495d6b','#d7e2ea'),
}
HAZARD_TONES = {
    'wind':'teal', 'sea_wind':'marine', 'wave':'marine', 'sea_fog':'mist',
    'cyclone':'violet', 'tornado':'violet', 'storm':'violet', 'dust':'sand', 'haze':'smoke',
    'rain':'blue', 'snow':'ice', 'fog':'mist', 'hail':'ice', 'icy_road':'ice',
    'freezing_rain':'ice', 'frost':'ice', 'cold':'blue', 'heat':'orange', 'fire':'red',
    'flood':'blue', 'landslide':'earth', 'drought':'sand', 'pressure':'slate', 'warning':'slate',
}
LEVEL_TONES = {1:'blue', 2:'yellow', 3:'orange', 4:'red'}


def warning_tones(alert):
    from weather_alerts import LEVELS
    label = alert.get('label','')
    level = alert.get('rank') or next((rank for name,rank in LEVELS.items() if name in label), 0)
    tone = LEVEL_TONES.get(level) or HAZARD_TONES[symbol_for(alert.get('hazard') or label)]
    return TONES[tone]


def warning_ink(alert,light):
    return warning_tones(alert)[1 if light else 2]


def warning_fill(alert,colors):
    from compact_colors import badge_fill
    color = badge_fill(warning_tones(alert)[0], colors)
    # Keep the signal hue recognizable over saturated wallpaper, including at mid strength.
    alpha = color.alphaF()
    color.setAlphaF(1-(1-alpha)**2)
    return color


def symbol_code(raw):
    name=str(raw.get('type') or str(raw.get('pic') or '').rsplit('/',1)[-1].removesuffix('.png'))
    return name if re.fullmatch(r'p[0-9]{5,12}|[0-9]{2}[A-Z][0-9]{2}_[A-Za-z0-9-]{1,12}',name) else ''


@lru_cache(maxsize=32)
def official_png(code,source):
    from urllib.request import Request,urlopen
    from weather_alerts import CMA
    host='https://weather.cma.cn' if source==CMA else 'https://image.nmc.cn'
    request=Request(host+'/assets/img/alarm/'+code+'.png',headers={'User-Agent':'BigFishDockpro/1.6 (weather alerts)'})
    with urlopen(request,timeout=4) as response:raw=response.read(96*1024+1)
    if not (24<=len(raw)<=96*1024 and raw[:8]==b'\x89PNG\r\n\x1a\n' and raw[12:16]==b'IHDR'
            and all(0<n<=512 for n in struct.unpack('>II',raw[16:24]))):
        raise ValueError('无效预警图标')
    return raw


@lru_cache(maxsize=72)
def vector_image(symbol,color):
    from PyQt5.QtCore import QByteArray,Qt
    from PyQt5.QtGui import QImage,QPainter
    from PyQt5.QtSvg import QSvgRenderer
    svg=(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="none" '
         f'stroke="{color}" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" '
         f'd="{PATHS[symbol]}"/></svg>')
    image=QImage(48,48,QImage.Format_ARGB32_Premultiplied);image.fill(Qt.transparent)
    painter=QPainter(image)
    QSvgRenderer(QByteArray(svg.encode('ascii'))).render(painter)
    painter.end()
    return image


@lru_cache(maxsize=20)
def official_image(data):
    from PyQt5.QtCore import Qt
    from PyQt5.QtGui import QImage
    return QImage.fromData(data,'PNG').scaled(48,48,Qt.KeepAspectRatio,Qt.SmoothTransformation)


def paint_warning(p,rect,alert,ink):
    if alert.get('forecast'):
        from resource_weather_style import paint_weather_icon
        paint_weather_icon(p,rect,alert,True,color_override=ink)
        return
    from PyQt5.QtCore import QRectF,Qt
    from PyQt5.QtGui import QColor,QPainter
    raw=alert.get('icon_png')
    image=official_image(raw) if raw else None
    if image is None or image.isNull():
        image=vector_image(symbol_for(alert['label']),QColor(ink).name())
    size=image.size();size.scale(rect.size().toSize(),Qt.KeepAspectRatio)
    target=QRectF(0,0,size.width(),size.height());target.moveCenter(rect.center())
    p.save();p.setRenderHint(QPainter.SmoothPixmapTransform);p.drawImage(target,image);p.restore()
