"""Shared glass tint, wallpaper refraction and reflections for app surfaces."""
from functools import lru_cache

from PyQt5.QtCore import Qt, QPointF, QRectF
from PyQt5.QtGui import (QBrush, QColor, QGradient, QImage, QLinearGradient,
                         QPen, QRadialGradient, QTransform)
from appearance_presets import FLOWING_TINT, LIQUID_TINT, THEME_GRADIENTS, THEME_INKS, VIVID_BLUE
from liquid_lens import draw_backdrop, draw_reflections, pointer_glint


# Frosted and paper finishes spread the reflection and bend less of the wallpaper.
GLASS_OPTICS = {
    'liquid': (1., .10, 1.), 'gloss': (.8, .24, 1.10), 'crystal': (.43, .15, .78),
    'flowing': (.74, .30, .90), 'acrylic': (.38, .48, .74),
    'mica': (0., .65, .56), 'paper_glass': (.22, .66, .66),
}
GLASS_MATERIALS = GLASS_OPTICS.keys()

SURFACE_FINISHES = {
    'obsidian': dict(border=('#dfa47a','#dfa47a',220), border_w=1.2, corner=.23, spec=15, spec_wide=.92,
                     grad=((0,28),(.38,4),(1,10)), hl=((0,30),(.12,4),(1,0))),
    'celadon': dict(border=('#497f6e','#93cbb5',146), border_w=1., corner=.41, spec=33, spec_wide=1.6,
                    grad=((0,88),(.28,40),(.72,0),(1,24)), hl=((0,49),(.5,12),(1,0))),
    'velvet': dict(border=('#98535c','#da928b',146), border_w=.9, corner=.32, spec=7, spec_wide=1.8,
                   grad=((0,12),(.48,4),(1,2)), hl=((0,15),(.6,6),(1,0))),
}


def base_theme_colors(theme, system_light):
    """按当前模式返回整套配色与外观参数。

    公共字段：
      tint / tint_scale / tint_floor  玻璃底色和它的浓度曲线
      grad / hl                       竖向渐变与顶部高光（会被合成为一条）
      border / border_w               描边颜色与粗细
      corner                          圆角半径占条高的比例
      tile / tile_*                   图标是否带圆角底板（iOS 那种）
    """
    t = str(theme)
    if t in ("gloss", "fog"):
        # ── 光感模式：玻璃上有一道明显的光照（上方光源 + 顶边亮线 + 斜向光斑） ──
        #     不做白色图标底板，图标保持原样，整体是"湿润的玻璃"质感
        return dict(
            light=True,
            gloss=True,
            tint=QColor(238, 243, 252),
            tint_scale=0.62,          # 比浅色模式透一点，光才透得出来
            tint_floor=36,
            fg=QColor(40, 46, 62),
            # 上亮 → 中暗 → 下亮的经典光泽曲线
            grad=[(0.00, 150), (0.18, 96), (0.52, 40), (0.80, 30), (1.00, 74)],
            hl=[(0.00, 118), (0.42, 34), (1.00, 0)],
            border=QColor(255, 255, 255, 178),
            border_w=1.2,
            corner=0.44,
            spec=150,                          # 跟随鼠标的高光更强（就是"光照"）
            spec_wide=1.9,                     # 光斑更宽更柔
            shadow=QColor(255, 255, 255, 190),
            label_bg=QColor(250, 251, 255, 234),
            label_border=QColor(255, 255, 255, 176),
            label_fg=QColor(34, 40, 56, 246),
            tile=False,
        )
    if t == 'light' or (t == 'auto' and system_light):
        return dict(
            light=True,
            tint=QColor(247, 247, 251),        # 玻璃底色（偏白）
            tint_scale=0.70,
            tint_floor=45,
            fg=QColor(34, 34, 44),             # 小圆点/提示文字
            grad=[(0.00, 88), (0.30, 48), (0.72, 26), (1.00, 60)],
            hl=[(0.00, 150), (0.55, 48), (1.00, 0)],
            border=QColor(88, 88, 104, 46),
            border_w=1.0,
            corner=0.40,
            spec=86,
            shadow=QColor(255, 255, 255, 150),
            label_bg=QColor(250, 250, 253, 238),
            label_border=QColor(80, 80, 96, 42),
            label_fg=QColor(28, 28, 38, 244),
            tile=False,
        )
    return dict(
        light=False,
        tint=QColor(16, 16, 20),
        tint_scale=1.0,
        tint_floor=0,
        fg=QColor(255, 255, 255),
        grad=[(0.00, 30), (0.28, 12), (0.70, 6), (1.00, 18)],
        hl=[(0.00, 76), (0.55, 20), (1.00, 0)],
        border=QColor(255, 255, 255, 78),
        border_w=1.0,
        corner=0.40,
        spec=70,
        shadow=QColor(0, 0, 0, 130),
        label_bg=QColor(16, 16, 20, 228),
        label_border=QColor(255, 255, 255, 62),
        label_fg=QColor(255, 255, 255, 242),
        tile=False,
    )


def dock_theme_colors(cfg, system_light):
    base = base_theme_colors(cfg.get('theme', 'auto'), system_light)
    colors = material_palette(tint_palette(base, cfg.get('theme_color', '')), cfg.get('dock_material', 'liquid'))
    strength = cfg.get('dock_highlight', 45) / 45
    for key in ('grad', 'hl'):
        colors[key] = [(position, min(255, round(alpha * strength))) for position, alpha in colors[key]]
    colors['border'].setAlpha(min(255, round(colors['border'].alpha() * strength)))
    colors['spec'] = min(255, round(colors['spec'] * strength))
    return colors


def dock_tint_layers(colors, transparency):
    transparency = max(0, min(100, int(transparency)))
    base_alpha = 235 * (100 - transparency) / 100
    tint = round(min(255, base_alpha * colors['tint_scale'] + colors['tint_floor']))
    layer_opacity = 1 - max(0, transparency - 40) / 60 * .58
    return tint, layer_opacity


def dock_text_tint(colors, cfg, has_wallpaper):
    if cfg.get('clear_background') or cfg['dock_material']=='clear':
        return 0.
    tint, opacity = dock_tint_layers(colors, cfg['transparency'])
    return surface_alpha(tint, cfg['dock_material'], wallpaper=has_wallpaper) * opacity / 255


def material_palette(colors, material):
    colors = dict(colors)
    strength = {'gloss':1.55, 'acrylic':.22, 'mica':.08, 'clear':.12, 'solid':0}.get(material, 1)
    colors['material'] = material
    tint=colors.get('theme_color','')
    family='vivid' if material=='liquid' and tint==VIVID_BLUE else material
    if family in THEME_INKS:
        colors['fg']=QColor(THEME_INKS[family] if colors.get('light',True) else '#ffffff')
    if material == 'liquid':
        colors['tint_floor'] = round(colors['tint_floor'] * .42)
    if material!='clear' and (material!='liquid' or tint in ('',LIQUID_TINT,'#b8d9ef',VIVID_BLUE)):
        colors['wash']=THEME_GRADIENTS.get(family)
    if material=='flowing' and tint not in ('',FLOWING_TINT,'#ffe0e9'):
        tone=QColor(tint)
        colors['wash']=(tone.lighter(117).name(),tone.darker(112).name())
    if material in SURFACE_FINISHES:
        light=colors.get('light',True)
        pigment=QColor(tint)
        if pigment.isValid() and (pigment.lightness()>=128)==light:
            colors['tint']=pigment
        colors.update(SURFACE_FINISHES[material],tint_scale=1.,tint_floor=0,gloss=False)
        light_edge,dark_edge,alpha=colors['border']
        colors['border']=QColor(light_edge if light else dark_edge)
        colors['border'].setAlpha(alpha)
        return colors
    if material in ('crystal','flowing','paper_glass'):
        light=colors.get('light',True)
        if material=='crystal':
            colors['tint_floor']*=.5
            colors['border']=QColor(238,253,255,163) if light else QColor(220,243,255,105)
        elif material=='flowing':
            colors['border']=QColor(232,213,250,96) if light else QColor(221,201,245,67)
        else:
            colors['border']=QColor(101,135,150,48) if light else QColor(225,240,250,58)
        colors['border_w']=.8
        colors['gloss']=False
        colors['spec']= {'crystal':58,'flowing':40,'paper_glass':12}[material]
        colors['spec_wide']=1.4
        colors['grad']=[(0,62),(0.28,28),(0.72,12),(1,26)] if material!='paper_glass' else [(0,24),(.5,10),(1,14)]
        colors['hl']=[(0,54),(.55,10),(1,0)] if material=='crystal' else [(0,24),(.65,7),(1,0)]
        return colors
    if material=='mica':
        tint = QColor(colors['tint'])
        colors['tint'] = tint.darker(106) if colors.get('light',True) else tint.lighter(110)
    if material in ('acrylic','mica','clear'):
        border = QColor(colors['border'])
        border.setAlpha({'acrylic':55,'mica':30,'clear':45}[material])
        colors['border'] = border
    colors['gloss'] = material == 'gloss'
    for key in ('grad','hl'):
        colors[key] = [(pos,min(255,round(alpha*strength))) for pos,alpha in colors[key]]
    colors['spec'] = min(255,round(colors['spec']*({'mica':0,'acrylic':.12,'clear':.15}.get(material,strength))))
    return colors


def _stop_alpha(stops, t):
    """在一条渐变的色标里插值取值。"""
    if t <= stops[0][0]:
        return float(stops[0][1])
    for i in range(1, len(stops)):
        p0, a0 = stops[i - 1]
        p1, a1 = stops[i]
        if t <= p1:
            if p1 <= p0:
                return float(a1)
            return a0 + (a1 - a0) * (t - p0) / (p1 - p0)
    return float(stops[-1][1])

def merged_grad_stops(c):
    """把"竖向渐变"和"顶部高光"合并成一条渐变。

    两者都是白色的竖向渐变，合成一条之后每段只要裁切一次、填充一次，
    能省掉一次昂贵的路径裁切光栅化（性能关键）。
    """
    hl_span = 0.42
    out = []
    for f in (0.0, 0.10, 0.20, 0.28, 0.42, 0.70, 1.0):
        a1 = _stop_alpha(c["grad"], f)
        a2 = _stop_alpha(c["hl"], f / hl_span) if f <= hl_span else 0.0
        m = 1.0 - (1.0 - a1 / 255.0) * (1.0 - a2 / 255.0)
        out.append((f, int(round(m * 255))))
    return out

def material_alpha(alpha, material):
    if material == 'clear': return min(alpha, 30)
    if material == 'liquid': return max(alpha, 16)
    if material == 'gloss': return max(alpha, 22)
    if material == 'acrylic': return max(alpha, 130)
    if material == 'mica': return max(alpha, 232)
    if material == 'solid': return 255
    if material == 'crystal': return max(alpha,20)
    if material == 'flowing': return max(alpha,76)
    if material == 'paper_glass': return max(alpha,205)
    return alpha


def surface_alpha(alpha, material, *, wallpaper=False, dynamic=False):
    alpha = int(material_alpha(alpha, material))
    if wallpaper or material in ('clear', 'solid'):
        return alpha
    if dynamic:
        # A nonzero alpha keeps the body clickable on Qt's layered HWND.
        return max(2, alpha)
    if material == 'liquid':
        return max(20, alpha)
    if material == 'gloss':
        return max(26, alpha)
    return min(255, alpha + (10 if material == 'crystal' else 20))


def material_blur(value, material):
    value = max(0,min(40,int(value)))
    if value == 0: return 0
    if material=='liquid':
        # Keep the default liquid setting sharp, with blur available above it.
        return max(1, round((value - 6) * value / 34)) if value > 6 else 0
    if material=='acrylic': return max(16,min(40,value*2))
    if material=='mica': return max(24,min(40,value*3))
    if material=='gloss': return max(2,value//2)
    if material=='crystal': return min(18,value)
    if material=='flowing': return max(6,min(24,value))
    if material=='paper_glass': return max(12,min(30,value))
    return value


@lru_cache(maxsize=4)
def grain_tile(material):
    tile = QImage(64,64,QImage.Format_ARGB32_Premultiplied)
    tile.fill(Qt.transparent)
    for y in range(64):
        for x in range(64):
            value = ((x+1)*73856093)^((y+1)*19349663)
            value ^= value>>13; value *= 1540483477; value ^= value>>15
            channel = 255 if value & 4 else 0
            alpha=(value&3) if material=='acrylic' else (value&1)
            if material=='obsidian':
                # Elongated, low-contrast fibres keep the graphite finish matte.
                channel=225 if (y*17+x//12)%7<3 else 18
                alpha=3+(value&3)
            elif material=='velvet':
                alpha=2+(value&7)
            tile.setPixelColor(x,y,QColor(channel,channel,channel,alpha))
    return tile


def tint_palette(palette, color):
    palette = dict(palette)
    accent = QColor(color)
    if not color or not accent.isValid(): return palette
    palette['theme_color']=accent.name()
    for key, ratio in [('tint', .38), ('border', .30)]:
        original = palette[key]
        palette[key] = QColor(round(original.red()*(1-ratio)+accent.red()*ratio),
                              round(original.green()*(1-ratio)+accent.green()*ratio),
                              round(original.blue()*(1-ratio)+accent.blue()*ratio), original.alpha())
    return palette



def _material_wash(painter, rect, material, colors):
    wash=colors.get('wash')
    if not wash:
        return
    gradient=QLinearGradient(rect.topLeft(),rect.bottomRight())
    if material=='obsidian':
        stops=((0,'#b18d79',24),(.35,'#464f60',18),(.62,'#252c38',8),(1,'#100f16',52))
        dark_strength=1.
    elif material=='celadon':
        stops=((0,'#ffffec',90),(.34,'#d4efd5',86),(.60,'#77b694',108),(1,'#447c64',116))
        dark_strength=.42
    elif material=='velvet':
        # A broad pool of side light leaves the right edge in plum shadow.
        center=QPointF(rect.left()+rect.width()*.12,rect.top()+rect.height()*.2)
        gradient=QRadialGradient(center,max(rect.width()*.92,rect.height(),1.))
        stops=((0,'#ffad83',105),(.35,'#ef8879',66),(.67,'#843854',42),(1,'#372039',122))
        dark_strength=1.
    elif material=='flowing':
        stops=((0,wash[0],68),(1,wash[1],54))
        dark_strength=.76
    else:
        first,last={'liquid':(6,4),'crystal':(13,9),'paper_glass':(45,34)}.get(material,(13,10))
        stops=((0,wash[0],first),(.56,colors['tint'].name(),3),(1,wash[1],last))
        dark_strength=.38
    for position,value,alpha in stops:
        if material=='crystal':alpha=round(alpha*min(1,max(0,colors.get('spec',58)/58)))
        color=QColor(value);color.setAlpha(alpha if colors.get('light',True) else round(alpha*dark_strength));gradient.setColorAt(position,color)
    painter.fillRect(rect,gradient)


def _interaction_light(painter, rect, material, colors):
    # One finite animation is attached to the actual widget. Analysis images and
    # previews have no controller, and never create animation work while painting.
    controller=getattr(painter.device(),'_interaction_motion',None)
    progress=getattr(controller,'progress',None)
    if progress is None or material not in ('crystal','flowing','paper_glass'):
        return
    import math
    amount=math.sin(math.pi*progress)
    if amount<=.01:return
    width=max(rect.height()*.9,rect.width()*.26)
    x=rect.left()-width+(rect.width()+width*2)*progress
    sheen=QLinearGradient(QPointF(x,rect.top()),QPointF(x+width,rect.bottom()))
    tint = _reflection_tint(colors)
    for position,alpha in ((0,0),(.42,18),(.58,25),(1,0)):
        tint.setAlpha(round(alpha * amount))
        sheen.setColorAt(position, tint)
    box=QRectF(x,rect.top(),width,rect.height()).intersected(rect)
    if not box.isEmpty():painter.fillRect(box,sheen)


def _inset_transform(rect, inset):
    sx = 1 - 2 * inset / rect.width()
    sy = 1 - 2 * inset / rect.height()
    return QTransform(sx, 0, 0, sy, rect.left() * (1 - sx) + inset,
                      rect.top() * (1 - sy) + inset)


def _reflection_tint(colors):
    accent = QColor(colors.get('edge_tint') or colors.get('theme_color') or '#72aeca')
    hue, saturation, lightness, _ = accent.getHsl()
    return QColor.fromHsl(hue if hue >= 0 else 200, max(75, min(saturation, 154)),
                          max(128, min(lightness, 183)))


def glass_light(colors, stops, material):
    strength = GLASS_OPTICS[material][2]
    top = stops[0][1] if stops else 0
    return _reflection_tint(colors), min(215, (colors['border'].alpha() * .42 + top * .97) * strength)


def _paint_glass_reflection(painter, rect, colors, stops, strength):
    """Tint two small areas inside the lens with feathered reflections."""
    top_light = stops[0][1] if stops else 0
    alpha = min(66, round((colors['border'].alpha() * .30 + top_light * .06) * strength))
    if alpha <= 0:
        return
    width = min(154., rect.width() * .56)
    height = min(12., rect.height() * .30, rect.width() * .36)
    inset = min(2.2, height * .25)
    left = rect.left() + rect.width() * .12
    right = rect.right() - rect.width() * .11 - width
    color = _reflection_tint(colors)
    for x, y, opacity in ((left, rect.top() + inset, alpha),
                          (right, rect.bottom() - height - inset, round(alpha * .46))):
        reflection = QRadialGradient(.5, .5, .5)
        reflection.setCoordinateMode(QGradient.ObjectBoundingMode)
        for position, weight in ((0., 1.), (.48, .50), (1., 0.)):
            color.setAlpha(round(opacity * weight))
            reflection.setColorAt(position, color)
        painter.fillRect(QRectF(x, y, width, height), reflection)


def _paint_clear_connector(painter, path, rect, colors, connector):
    # The transparent tether has no body tint. Its coloured refraction marks
    # the narrow moving water surface while leaving the centre fully clear.
    end = rect.topRight() if connector in ('top', 'bottom') else rect.bottomLeft()
    reflection = QLinearGradient(rect.topLeft(), end)
    tint = _reflection_tint(colors).lighter(109)
    shade = tint.darker(268)
    tint.setAlpha(182)
    shade.setAlpha(156)
    reflection.setColorAt(0., tint)
    reflection.setColorAt(.48, tint)
    reflection.setColorAt(.57, shade)
    reflection.setColorAt(1., shade)
    painter.save()
    painter.setClipPath(path, Qt.IntersectClip)
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(QBrush(reflection), 1.3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    inset = min(.7, min(rect.width(), rect.height()) * .18)
    painter.drawPath(_inset_transform(rect, inset).map(path))
    painter.restore()


def paint_liquid_glass(surface, p, path, path_rect, bar, c, tint_a, stops, *, backing_opacity=1., connector=None,
                       dock_rim=False, cache_frame=True, sample_rect=None, paint_glint=True):
    """Paint one glass surface, including individual Dock segments and the capsule bridge."""
    if surface.cfg.get('clear_background', False) or path_rect.isEmpty():
        return
    material = surface.cfg.get('dock_material', c.get('material', 'liquid'))
    if material == 'clear' and connector:
        _paint_clear_connector(p, path, path_rect, c, connector)
        return
    refract, sheen, reflection_strength = GLASS_OPTICS.get(material, (0., 1., 1.))
    glass_finish = material in GLASS_MATERIALS
    from glass_feedback import for_painter
    state = for_painter(p, surface) if glass_finish or surface.cfg['glass'] else None
    feedback = state if glass_finish else None
    if feedback:
        path = feedback.shell_path(path)
        path_rect = path.boundingRect()
    texture = surface.backdrop if surface.cfg['glass'] else None
    has_wallpaper = texture is not None and not texture.isNull()
    tint_a = surface_alpha(tint_a, material, wallpaper=has_wallpaper,
                           dynamic=surface.cfg.get('live_backdrop', False))
    p.save()
    frame_opacity = p.opacity()
    body_opacity = frame_opacity * backing_opacity
    p.setOpacity(body_opacity)
    p.setClipPath(path, Qt.IntersectClip)
    if has_wallpaper:
        # Target coordinates are logical, but Qt's source rectangle is physical.
        ratio = texture.devicePixelRatio()
        source = QRectF(path_rect.x() * ratio, path_rect.y() * ratio,
                        path_rect.width() * ratio, path_rect.height() * ratio)
        if glass_finish and refract > 0 and tint_a < 255:
            draw_backdrop(p, path, path_rect, texture, refract, dock_rim=dock_rim, cache_frame=cache_frame,
                          sample_rect=sample_rect)
        else:
            p.drawPixmap(path_rect, texture, source)
    if tint_a:
        tint = QColor(c['tint'])
        tint.setAlpha(tint_a)
        p.fillRect(path_rect, tint)
    if material in ('acrylic', 'mica', 'obsidian', 'velvet'):
        p.fillRect(path_rect, QBrush(grain_tile(material)))

    _material_wash(p, path_rect, material, c)
    if material != 'crystal' or c.get('spec', 0) > 0:
        _interaction_light(p, path_rect, material, c)

    if not glass_finish and surface.spec_alpha > .01:
        radius = bar.height() * c.get('spec_wide', 1.2)
        box = QRectF(surface.spec_x - radius, path_rect.top(), 2 * radius,
                     path_rect.height()).intersected(path_rect)
        if not box.isEmpty():
            reflection = QRadialGradient(QPointF(surface.spec_x, bar.center().y()), radius)
            alpha = round(c['spec'] * surface.spec_alpha * sheen)
            tint = _reflection_tint(c)
            for position, weight in ((0., 1.), (.55, .35), (1., 0.)):
                tint.setAlpha(round(alpha * weight))
                reflection.setColorAt(position, tint)
            p.fillRect(box, reflection)
    if glass_finish:
        # Even perfectly clear glass catches light at the tangent. Highlight
        # strength sets that light; fading the whole widget still fades it all.
        p.setOpacity(frame_opacity)
        accent, intensity = glass_light(c, stops, material)
        draw_reflections(p, path, path_rect, accent, intensity, dock_rim=dock_rim)
        if paint_glint and feedback and feedback.hover and feedback.cfg.get('motion_enabled', True):
            pointer_glint(p, path, path_rect, accent, intensity, feedback.pointer, feedback.hover, dock_rim=dock_rim)
    elif material not in ('solid', 'clear'):
        _paint_glass_reflection(p, path_rect, c, stops, reflection_strength)
    p.restore()

    if material not in GLASS_MATERIALS and not connector and material != 'clear':
        p.save()
        p.setOpacity(p.opacity() * backing_opacity)
        p.setPen(QPen(c['border'], float(c.get('border_w', 1.))))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.restore()

