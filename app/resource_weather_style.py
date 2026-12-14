"""Small vector weather scenes; no image cache, animation timer or downloads."""
import math
from datetime import timedelta
from PyQt5.QtCore import Qt,QRectF,QPointF
from PyQt5.QtGui import QColor,QLinearGradient,QPainterPath,QPen
from card_design import blend
from resource_status import band_ink


# The prior blend with white lost most of the scene hue on translucent glass.
# Stops run from the reading area to the upper right, with one shared alpha.
FORECAST_SURFACES=(('#f4efff','#dfd7ff','#c2adff'),('#252547','#3a3471','#603ba0'))
AIR_SURFACES=(('#e3fff8','#9ef4e2','#4edcca'),('#0b343d','#095659','#007564'))
AIR_BANDS=(50,100,150,200,300,500)
AIR_HUES=('green','yellow','orange','red','purple','maroon')
AIR_SPECTRUM=('#02b97b','#f6bb17','#ff882d','#ed4058','#9253de','#9a285d')
SUN_TONES={
    'dawn':(('#ffb690','#913515'),('#8f3547','#ffdaa1')),
    'day':(('#ffda70','#873b0d'),('#795030','#ffe298')),
    'dusk':(('#ff929b','#912943'),('#86346a','#ffc6d7')),
    'night':(('#a49aff','#36278a'),('#32286b','#c9c2ff')),
}
SKY_TONES={
    'sun':(('#fff6d5','#ffdf85','#ffb731'),('#423734','#68472c','#8b570f')),
    'cloud':(('#e4faff','#9de3ff','#49b0ff'),('#122f51','#0a4978','#126eb1')),
    'overcast':(('#e8f3ff','#bad5f9','#84abdf'),('#1c3049','#304766','#3f608c')),
    'rain':(('#dff7ff','#95ceff','#658efa'),('#112746','#163c75','#284fb4')),
    'snow':(('#edfaff','#acf0ff','#75c4f2'),('#173651','#155678','#267999')),
    'fog':(('#e8fbfb','#b3dfdf','#72c5cf'),('#193743','#245460','#296a77')),
    'storm':(('#f5eeff','#c2bfff','#9a83f1'),('#221f46','#382c76','#53349f')),
}


def solar_tone(now,sunrise,sunset,light):
    """Interpolate from the horizon's colors over the minutes around each event."""
    theme=0 if light else 1
    night=SUN_TONES['night'][theme]
    if now is None or sunrise is None or sunset is None or sunset<=sunrise:
        return '',*night
    edge=min(timedelta(minutes=50),(sunset-sunrise)/3)
    stages=((sunrise-edge,sunrise,'night','dawn','清晨'),
            (sunrise,sunrise+edge,'dawn','day','清晨'),
            (sunrise+edge,sunset-edge,'day','day','白天'),
            (sunset-edge,sunset,'day','dusk','黄昏'),
            (sunset,sunset+edge,'dusk','night','黄昏'))
    for start,end,first,last,label in stages:
        if start<=now<end:
            amount=(now-start)/(end-start)
            surface,ink=(blend(QColor(a),QColor(b),amount) for a,b in zip(SUN_TONES[first][theme],SUN_TONES[last][theme]))
            return label,surface,ink
    return '夜间',*night


def paint_card(p,rect,surface,opacity):
    gradient=QLinearGradient(rect.bottomLeft(),rect.topRight())
    for stop,rgb in zip((0,.56,1),surface):
        tint=QColor(rgb)
        tint.setAlpha(opacity)
        gradient.setColorAt(stop,tint)
    p.setPen(Qt.NoPen);p.setBrush(gradient);p.drawRoundedRect(rect,11,11)


def weather_kind(row):
    code=row.get('code')
    if code in (95,96,97,99):return 'storm'
    if code in (71,73,75,77,85,86):return 'snow'
    if code in (51,53,55,56,57,61,63,65,66,67,80,81,82):return 'rain'
    if code in (45,48):return 'fog'
    if code==0:return 'sun'
    if code in (1,2):return 'cloud'
    if code==3:return 'overcast'
    return {'晴':'sun','多云':'cloud','阴':'overcast','雨':'rain','毛毛雨':'rain','雪':'snow','雾':'fog','雷雨':'storm'}.get(row.get('condition'),'unknown')


def weather_accent(row,light):
    kind=weather_kind(row)
    if kind=='sun':return QColor('#996315' if light else '#ffcf83')
    if kind=='storm':return QColor('#6554a4' if light else '#c7b4ff')
    if kind=='fog':return QColor('#39796d' if light else '#a0d9c5')
    return QColor('#216d98' if light else '#a1d8f4')


def compact_temperature_ink(temperature,light,thresholds):
    blue,green,yellow,red=thresholds
    if temperature>red:
        return band_ink(temperature,red,red+15,'red',light)
    if temperature>yellow:
        return band_ink(temperature,yellow,red,'yellow',light)
    if temperature>=green:
        return band_ink(temperature,green,yellow,'green',light)
    if temperature>=blue:
        return band_ink(temperature,green,blue,'cyan',light)
    return band_ink(temperature,blue,blue-20,'blue',light)


def air_quality_style(aqi,light):
    value=round(aqi)
    index=next((i for i,limit in enumerate(AIR_BANDS) if value<=limit),len(AIR_BANDS)-1)
    start=AIR_BANDS[index-1] if index else 0
    return index,band_ink(aqi,start,AIR_BANDS[index],AIR_HUES[index],light)


def paint_weather_icon(p,rect,row,light,*,color_override=None,colorful=False):
    kind=weather_kind(row)
    if colorful and color_override is None and kind!='unknown':
        return sky_symbol(p,rect,row,light)
    color={
        'sun':('#be8007','#ffc868'), 'cloud':('#5682a1','#aacde5'),
        'overcast':('#657991','#bac8d7'), 'rain':('#227eaf','#83d1ff'),
        'snow':('#4a64ab','#bad0ff'), 'fog':('#378376','#a0dac9'),
        'storm':('#6e4db4','#cab3ff'), 'unknown':('#647683','#afbfcc'),
    }[kind][0 if light else 1]
    p.save()
    p.translate(rect.topLeft());p.scale(rect.width()/16,rect.height()/16)
    ink=QColor(color if color_override is None else color_override)
    if kind in ('sun','cloud'):
        center=QPointF(8,8) if kind=='sun' else QPointF(10,5)
        sun=QColor('#c58912' if light else '#ffd275') if color_override is None else ink
        p.setBrush(sun);p.setPen(Qt.NoPen);p.drawEllipse(center,3.5,3.5)
        p.setPen(QPen(sun,1.1,Qt.SolidLine,Qt.RoundCap))
        for i in range(8):
            angle=i*math.pi/4
            direction=QPointF(math.cos(angle),math.sin(angle))
            p.drawLine(center+direction*5.0,center+direction*6.4)
    if kind in ('cloud','overcast','rain','snow','storm'):
        top=7 if kind=='cloud' else 5
        cloud=QPainterPath();cloud.setFillRule(Qt.WindingFill)
        cloud.addRoundedRect(QRectF(1.5,top+2,13,5),2.5,2.5)
        cloud.addEllipse(QPointF(6.2,top+2.1),3.2,3.2)
        cloud.addEllipse(QPointF(10.8,top+3.1),2.4,2.4)
        p.setPen(Qt.NoPen);p.setBrush(ink);p.drawPath(cloud)
    p.setPen(QPen(ink,1.2,Qt.SolidLine,Qt.RoundCap))
    if kind=='rain':
        for x in (4,8,12):p.drawLine(QPointF(x,13),QPointF(x-1,15))
    elif kind=='snow':
        for x in (5,10):
            p.drawLine(QPointF(x,13),QPointF(x,15));p.drawLine(QPointF(x-1,14),QPointF(x+1,14))
    elif kind=='storm':
        lightning=QColor('#b0780c' if light else '#ffcf77') if color_override is None else ink
        p.setPen(QPen(lightning,1.5,Qt.SolidLine,Qt.RoundCap))
        p.drawLine(QPointF(9,10),QPointF(6.5,13));p.drawLine(QPointF(6.5,13),QPointF(8.8,13))
        p.drawLine(QPointF(8.8,13),QPointF(7.5,15))
    elif kind=='fog':
        for x,y,w in ((3,4,10),(1.5,8,11),(5,12,9)):
            p.drawLine(QPointF(x,y),QPointF(x+w,y))
    elif kind=='unknown':
        p.drawLine(QPointF(5,8),QPointF(11,8))
    p.restore()


def sky_symbol(p,rect,row,light):
    """Filled vector forecast glyph. Leave the small monochrome alert icons independent."""
    kind=weather_kind(row)
    if kind=='unknown':return
    p.save()
    p.translate(rect.topLeft())
    p.scale(rect.width()/24,rect.height()/24)
    mini=rect.width()<20
    if kind in ('sun','cloud'):
        center=QPointF(12,12) if kind=='sun' else QPointF(15,8)
        radius=6.4 if kind=='sun' else 5
        p.setPen(QPen(QColor('#ff9615' if light else '#ffce52'),1.8 if mini else 1.15,Qt.SolidLine,Qt.RoundCap))
        for i in range(8):
            direction=QPointF(math.cos(i*math.pi/4),math.sin(i*math.pi/4))
            p.drawLine(center+direction*(radius+2),center+direction*(radius+4))
        sun=QLinearGradient(center-QPointF(1,radius),center+QPointF(1,radius))
        sun.setColorAt(0,QColor('#ffe85a'));sun.setColorAt(1,QColor('#ff880c'))
        p.setPen(Qt.NoPen);p.setBrush(sun);p.drawEllipse(center,radius,radius)
    if kind in ('cloud','overcast','rain','snow','storm'):
        cloud=QPainterPath()
        cloud.moveTo(6.4,17)
        cloud.cubicTo(.4,17,.4,8.5,6.2,8.2)
        cloud.cubicTo(8.8,1.6,17.8,3.4,18,10.2)
        cloud.cubicTo(23.3,10.3,23.4,17,18,17)
        cloud.closeSubpath()
        cloud.translate(0,3 if kind=='cloud' else 1 if kind=='overcast' else -2)
        gradient=QLinearGradient(0,6,0,20)
        gradient.setColorAt(0,QColor('#ffffff'))
        gradient.setColorAt(1,QColor('#c0e3ff' if kind=='cloud' else '#7499dc'))
        if mini and light:
            gradient.setColorAt(0,QColor('#6a9bea'))
            gradient.setColorAt(1,QColor('#355cb9'))
        p.setPen(Qt.NoPen);p.setBrush(gradient);p.drawPath(cloud)
    if kind in ('rain','snow','fog'):
        ink=QColor('#1366cc' if light else '#66dcff')
        p.setPen(QPen(ink,2.2 if mini else 1.25,Qt.SolidLine,Qt.RoundCap))
        if kind=='fog':
            for x,y,w in ((5,7,15),(2,12,16),(7,17,15)):
                p.drawLine(QPointF(x,y),QPointF(x+w,y))
        elif kind=='rain':
            for x,y in ((7,17),(12,18),(17,17)):
                p.drawLine(QPointF(x,y),QPointF(x-1.5,y+3.1))
        else:
            for x,y in ((6,18),(12,20),(18,18)):
                for i in range(3):
                    d=QPointF(math.cos(i*math.pi/3),math.sin(i*math.pi/3))*1.4
                    p.drawLine(QPointF(x,y)-d,QPointF(x,y)+d)
    elif kind=='storm':
        bolt=QPainterPath();bolt.moveTo(11,11);bolt.lineTo(8,17);bolt.lineTo(12,17)
        bolt.lineTo(10,23);bolt.lineTo(17,14);bolt.lineTo(13,14);bolt.lineTo(15,11)
        p.setPen(Qt.NoPen);p.setBrush(QColor('#ffba0c'));p.drawPath(bolt)
    p.restore()


def paint_weather(p,rect,row,light,fallback,opacity=255):
    colors=SKY_TONES.get(weather_kind(row))
    paint_card(p,rect,colors[0 if light else 1] if colors else (fallback,)*3,opacity)
    size=min(50,max(28,rect.width()-172),rect.height()*.47)
    sky_symbol(p,QRectF(rect.right()-size-5,rect.top()+3,size,size),row,light)
