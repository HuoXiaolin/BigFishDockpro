"""Local foregrounds and translucent variants of the original capsule badge hues."""
from functools import lru_cache

from PyQt5.QtGui import QColor, QLinearGradient, QPen

from background_contrast import blend, contrast, foreground, light_surface
from clock_legibility import readable
from resource_options import DEFAULT_BADGE_STRENGTH


@lru_cache(maxsize=1024)
def _legible(accent, background, light):
    return readable(accent,[QColor(*background)],polarity=not light).name()


def area_colors(window, rect, colors):
    state=getattr(window,'_content_contrast',None)
    background=state.background_at(rect) if state is not None else None
    if background is None:return colors
    light=light_surface(background)
    return dict(colors,light=light,background_rgb=background,
                ink=_legible('#101b25' if light else '#ffffff',background,light),
                muted=_legible('#34485a' if light else '#e1ebf3',background,light),
                hover='#e4ebf0' if light else '#39414a')


def text_ink(accent,colors):
    background=colors.get('background_rgb')
    return _legible(QColor(accent).name(),background,colors['light']) if background is not None else accent


# Caption hues identify the source. The numeric foreground remains available
# for the user's threshold rules, including temperatures and network rates.
_READOUT_COLORS = {
    'disk': ('#8e4510','#ffcd86'),
    'traffic': ('#005e91','#86e1ff'), 'fps': ('#174ebb','#adceff'),
    'sensor': ('#125d6c','#9beae8'),
}


def reading_caption(service,key,colors):
    family=key.partition('_')[0]
    if family in ('cpu','gpu','memory'):
        from resource_charts import metric_colors
        shade=metric_colors(service,colors['light'])[family]
    else:
        shades=_READOUT_COLORS.get(family,_READOUT_COLORS['sensor'])
        shade=shades[0 if colors['light'] else 1]
    return text_ink(shade,colors)


def content_colors(window,rect,colors):
    if getattr(window,'_content_contrast',None) is None:return colors
    from capsule_scale import window_rect
    return area_colors(window,window_rect(window,rect),colors)


def widget_colors(owner,child,rect=None):
    from capsule_scale import widget_rect
    area=widget_rect(owner,child,child.rect() if rect is None else rect)
    return area_colors(owner,area,owner.colors)


@lru_cache(maxsize=256)
def _wash(accent,light,active,strength):
    hue,saturation,_,_=QColor(accent).getHslF()
    # Preserve the original function hue in both modes. Off states keep a quieter tint.
    if hue < 0:
        hue, saturation = .59, .16
    saturation = min(.96, saturation*1.18 + .12) * (1 if active else .48)
    level=.79 if light else .28
    if not light:
        # Bright green and yellow can cross the contrast boundary at full
        # strength. Keep even the highlight on the dark side of that boundary.
        while level>.16 and contrast(QColor.fromHslF(hue,saturation,level+.06).getRgb()[:3],'#ffffff')<5:
            level-=.02
    tint=QColor.fromHslF(hue,saturation,level)
    peak=(205 if light else 235) if active else (131 if light else 150)
    tint.setAlpha(round(peak*strength/100))
    return tint.rgba()


def badge_fill(accent,colors,active=True):
    return QColor.fromRgba(_wash(QColor(accent).name(),colors['light'],active,colors.get('badge_strength',DEFAULT_BADGE_STRENGTH)))


def tile_fill(accent,colors,active=True):
    # One composited tint stands in for two thin layers, including weather alerts.
    tint=badge_fill(accent,colors,active)
    tint.setAlphaF(1-(1-tint.alphaF())**2)
    return tint


def _tile_edge(fill,top):
    h,s,l,a=fill.getHslF()
    return QColor.fromHslF(h,s,max(0.,min(1.,l+(.06 if top else -.035))),a)


def on_badge(colors,fill):
    """Resolve small text against the same translucent paint used by the tile."""
    if not fill.alpha():return colors
    background=colors.get('background_rgb')
    light=colors['light']
    if background is None:
        # Fixed themes have no wallpaper sample. Respect their requested polarity.
        background=(239,246,255) if light else (19,32,56)
    # Check the least contrasting end of the gradient, including the wallpaper
    # even at high strength. Both lines must work on the same tile.
    edge=_tile_edge(fill,not light)
    rgb=tuple(round(v) for v in blend(edge.getRgb()[:3],background,edge.alphaF()))
    if colors.get('background_rgb') is not None:
        light=foreground(rgb)=='#000000'
    return dict(colors,light=light,background_rgb=rgb,
                ink=_legible('#10213e' if light else '#ffffff',rgb,light),
                muted=_legible('#263e60' if light else '#d8e8ff',rgb,light))


def paint_tile(p,rect,fill,radius):
    """A soft top light within the hit box. Zero strength leaves no border."""
    if not fill.alpha() or rect.isEmpty():return
    surface=QLinearGradient(rect.topLeft(),rect.bottomLeft())
    surface.setColorAt(0,_tile_edge(fill,True))
    surface.setColorAt(1,_tile_edge(fill,False))
    rim=QColor(255,255,255,round(86*fill.alphaF()))
    p.save()
    p.setPen(QPen(rim,.8))
    p.setBrush(surface)
    p.drawRoundedRect(rect.adjusted(.4,.4,-.4,-.4),radius,radius)
    p.restore()
