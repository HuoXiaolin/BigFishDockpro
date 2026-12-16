"""Contrast from the composed clock surface, with a bounded low-resolution map."""
from collections import OrderedDict
from PyQt5.QtCore import Qt,QRectF
from PyQt5.QtGui import QColor,QImage,QPainter
from appearance_presets import LIGHT_GLASS_INK

_surfaces=OrderedDict()

def luminance(color):
    def linear(v):return v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4
    return sum(w*linear(v) for w,v in zip((.2126,.7152,.0722),(color.redF(),color.greenF(),color.blueF())))

def contrast(left,right):
    a,b=sorted((luminance(left),luminance(right)));return (b+.05)/(a+.05)

def blend(left,right,amount):
    return QColor(*(round(a*(1-amount)+b*amount) for a,b in zip(left.getRgb()[:3],right.getRgb()[:3])))

def surface_map(key,width,height,backdrop,fallback,paint):
    """At most four 96x64 analysis images; no wallpaper or window is retained."""
    if key in _surfaces:
        _surfaces.move_to_end(key);return _surfaces[key]
    image=QImage(min(96,max(1,round(width))),min(64,max(1,round(height))),QImage.Format_RGB32)
    image.fill(fallback)
    p=QPainter(image);p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.scale(image.width()/max(1,width),image.height()/max(1,height))
    if backdrop is not None and not backdrop.isNull():
        p.drawPixmap(QRectF(0,0,width,height),backdrop,QRectF(0,0,backdrop.width(),backdrop.height()))
    if paint is not None:paint(p)
    p.end();_surfaces[key]=image
    while len(_surfaces)>4:_surfaces.popitem(last=False)
    return image

def background_at(image,box,width,height):
    return [image.pixelColor(x,y) for x,y in _samples(image,box,width,height)]

def _samples(image,box,width,height):
    right,bottom=image.width()-1,image.height()-1
    width,height=max(1,width),max(1,height)
    left,top,w,h=box.getRect()
    xs=[max(0,min(right,round((left+w*x)/width*right))) for x in (.12,.31,.50,.69,.88)]
    for y in (.22,.50,.78):
        py=max(0,min(bottom,round((top+h*y)/height*bottom)))
        for px in xs:yield px,py

def needs_shadow(image,box,width,height,color):
    # Same 15 samples as background_at. A single low-contrast point is enough.
    ink=luminance(color)+.05
    for x,y in _samples(image,box,width,height):
        bg=luminance(image.pixelColor(x,y))+.05
        if ink/4 < bg < ink*4:return True
    return False

def monochrome(backgrounds):
    """Pick solid white or black from the composed wallpaper/material surface."""
    if not backgrounds:return QColor('#000000')
    def score(ink):
        values=sorted(contrast(ink,bg) for bg in backgrounds)
        return values[len(values)//5]
    return max((QColor('#000000'),QColor('#ffffff')),key=score)


def neutral_text(backgrounds):
    """Use white on dark glass and cool slate on light glass."""
    levels=[luminance(bg)+.05 for bg in backgrounds]
    def score(color):
        ink=luminance(color)+.05
        values=sorted(ink/bg if ink>bg else bg/ink for bg in levels)
        return values[len(values)//5] if values else 4.5
    dark,light=QColor(LIGHT_GLASS_INK),QColor('#ffffff')
    primary=max((dark,light),key=score)
    if score(primary)<4.5:primary=max((QColor('#0d1723'),light),key=score)
    secondary=QColor('#d8e3ed' if primary.lightness()>150 else '#506378')
    for amount in (0,.35,.65,1):
        muted=blend(secondary,primary,amount)
        if score(muted)>=4.5:return primary,muted
    return primary,QColor(primary)


def readable(color,backgrounds,minimum=4.5,opacity=1.0,polarity=None):
    """Preserve the chosen hue when readable; otherwise choose a clear ink tone."""
    color=QColor(color)
    levels=[luminance(bg) for bg in backgrounds]
    def score(candidate):
        if opacity>=.999:
            value=luminance(candidate)
            values=sorted((max(value,bg)+.05)/(min(value,bg)+.05) for bg in levels)
        else:values=sorted(contrast(blend(bg,candidate,opacity),bg) for bg in backgrounds)
        return values[max(0,len(values)//5)]
    if not backgrounds:return color
    same_polarity=polarity is None or (color.lightness()>150)==polarity
    if same_polarity and score(color)>=minimum:return color
    goals=(QColor('#000000'),QColor('#ffffff')) if polarity is None else (QColor('#ffffff' if polarity else '#000000'),)
    goal=max(goals,key=score)
    # Changing lightness alone keeps a warm accent from turning muddy on glass.
    hue,saturation,lightness,alpha=color.getHslF()
    end=goal.lightnessF()
    for amount in (.18,.36,.58,.78):
        candidate=QColor.fromHslF(hue,saturation,lightness+(end-lightness)*amount,alpha)
        if (polarity is None or (candidate.lightness()>150)==polarity) and score(candidate)>=minimum:return candidate
    return goal

def clear_cache():_surfaces.clear()
