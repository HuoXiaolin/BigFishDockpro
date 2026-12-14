"""Light card compositions inspired by Uiverse, colored by this app's accent."""
from PyQt5.QtCore import Qt,QPointF,QRectF
from PyQt5.QtGui import QBrush,QColor,QGradient,QLinearGradient,QPen,QPainterPath
from appearance_presets import THEME_GRADIENTS
from liquid_glass import GLASS_MATERIALS
DESIGNS=[('液态玻璃','aurora'),('浅色渐变','gradient'),('经典纸张','paper'),('极简纯色','minimal'),('清透水晶','crystal'),('柔光流彩','flowing'),('活力原色','vivid'),('浅色纸玻璃','paper_glass'),('曜石铜边','obsidian'),('青瓷釉面','celadon'),('亚克力','acrylic')]

# Card surfaces, in light and dark order.
SOFT_SURFACES={
    'sky':('#dbe9f3','#32465a'),
    'lavender':('#e7e8f8','#31364f'),
    'mint':('#dceee5','#233e36'),
    'peach':('#f9e7dc','#443631'),
    'rose':('#eac9dd','#503249'),
}

# Each card family keeps its own hue when the surrounding capsule changes color.
CAPSULE_TONES={
    'sky':('#a9d5e5','#365b6d'), 'lavender':('#c2c9e6','#515374'),
    'mint':('#b5dbca','#375e51'), 'peach':('#eacbaa','#6a5040'),
    'rose':('#e5bdcf','#6a485c'), 'ice':('#acd9d9','#355e62'),
    'amethyst':('#c8b8e0','#574969'), 'paper':('#dfd5be','#534d40'),
}

# Left reading area, middle tone and trailing reflection in light/dark glass.
PAGE_TONES={
    'load':      (('#e0f8ff','#9bdeff','#9893ff'),('#102948','#064779','#49369e')),
    'sky':       (('#e2f5ff','#9ed7ff','#69adff'),('#112e50','#0b5088','#175bc3')),
    'lavender':  (('#f1eeff','#c8beff','#b295ff'),('#262354','#393378','#603ea5')),
    'mint':      (('#e5fff5','#8af1d9','#4bd5c5'),('#0b333e','#095653','#00705e')),
    'peach':     (('#fff4d7','#ffd397','#ff9c79'),('#382438','#683928','#904331')),
    'rose':      (('#fff0e4','#ffbeb2','#ff93a4'),('#3e2135','#732741','#96315d')),
    'ice':       (('#daffff','#82e6f0','#69baff'),('#0e3346','#055a72','#115aa6')),
    'amethyst':  (('#f1e9ff','#c8b5ff','#ff93d9'),('#23194d','#4a2c91','#923385')),
    'paper':     (('#edfaff','#badeff','#a4b8ff'),('#112846','#1a426d','#373788')),
}

# Hue strength and opacity for the surface laid over the parent material.
SURFACE_MATERIALS={
    'clear':(.72,239),
    'solid':(.88,255),
    'plain':(.84,255),
    'paper':(.77,255),
    'paper_glass':(.77,249),
    'mica':(.76,248),
    'acrylic':(.82,243),
    'crystal':(.82,240),
    'flowing':(.84,242),
    'obsidian':(.60,249),
    'celadon':(.69,247),
}


def accent_color(cfg):return QColor(cfg.get('theme_color') or cfg.get('panel_color') or '#b8d9ef')


def blend(left,right,amount):
    return QColor(*(round(a*(1-amount)+b*amount) for a,b in zip(left.getRgb()[:3],right.getRgb()[:3])))


def soft_surface(tone,light,appearance):
    material=appearance.get('material','liquid')
    strength,opacity=SURFACE_MATERIALS.get(material,(.86,241))
    base=QColor('#f5f7fa' if light else '#282d34')
    accent=QColor(appearance.get('color') or '')
    if accent.isValid():
        base=blend(base,accent,.23 if material in ('solid','plain','paper','paper_glass') else .14)
    color=blend(base,QColor(SOFT_SURFACES[tone][0 if light else 1]),strength)
    if opacity<255:opacity=min(253,opacity+round(appearance.get('opacity',0)*.05))
    color.setAlpha(opacity)
    return color


def capsule_card_brush(tone,light,appearance,*,alpha,base=None,active=False):
    strength,_=SURFACE_MATERIALS.get(appearance['material'],(.86,241))
    ground=QColor(base or ('#fafbfd' if light else '#22272c'))
    tint=QColor(CAPSULE_TONES[tone][0 if light else 1])
    if active:ground=blend(ground,tint,.46)
    if tone in ('paper','peach'):
        gradient=QLinearGradient(0,0,0,1)
        stops=((0,.34),(1,.95))
    elif tone in ('amethyst','lavender','rose'):
        gradient=QLinearGradient(0,.2,1,.75)
        stops=((0,.30),(.58,.60),(1,1.0))
    else:
        gradient=QLinearGradient(0,0,1,1)
        stops=((0,.38),(.32,.28),(1,.98))
    gradient.setCoordinateMode(QGradient.ObjectBoundingMode)
    for position,weight in stops:
        color=blend(ground,tint,strength*weight)
        color.setAlpha(alpha)
        gradient.setColorAt(position,color)
    return QBrush(gradient)


def page_brush(tone,light,appearance,alpha,base,active):
    glass=appearance['material'] in GLASS_MATERIALS
    palette=PAGE_TONES[tone][0 if light else 1]
    ground=QColor(base or ('#ffffff' if light else '#151d2c'))
    # Use one gradient with constant alpha: no stacked translucent fills or
    # secondary blur. The user's transparency controls the entire card.
    strength=(1. if glass else .84) if base is None else (.77 if glass else .63)
    if active:strength=min(1,strength+.22)
    gradient=QLinearGradient(.02,.84,1,.05)
    gradient.setCoordinateMode(QGradient.ObjectBoundingMode)
    for position,rgb in zip((0,.60 if tone!='load' else .43,1),palette):
        color=blend(ground,QColor(rgb),strength)
        if active:color=blend(color,QColor(palette[-1]),.25)
        color.setAlpha(alpha)
        gradient.setColorAt(position,color)
    return QBrush(gradient)


def paint_capsule_card(painter,rect,colors,tone,appearance,*,radius=None,base=None,active=False,focused=False):
    light=colors['light']
    alpha=colors['card_alpha']
    page=colors.get('capsule_page',False) or tone=='load'
    if radius is None:radius=11 if page else 8
    if page:
        surface=page_brush(tone,light,appearance,alpha,base,active)
        edge=QLinearGradient(rect.topLeft(),rect.bottomRight())
        for stop,amount in ((0,.92),(.52,.15),(1,.5)):
            glint=QColor('#ffffff')
            glint.setAlpha(round(alpha*amount*(.91 if light else .32)))
            edge.setColorAt(stop,glint)
        pen=QPen(QBrush(edge),1)
    else:
        surface=capsule_card_brush(tone,light,appearance,alpha=alpha,base=base,active=active)
        edge=QColor(colors['ink']);edge.setAlpha(19 if light else 39)
        pen=QPen(edge,1)
    painter.setPen(QPen(QColor(colors['muted']),1) if focused else pen)
    painter.setBrush(surface)
    painter.drawRoundedRect(rect.adjusted(.5,.5,-.5,-.5),radius,radius)


def paint_design(painter,rect,cfg,design=None,clear=False,body_top=None,body_inset=4,corner_radius=None,header_separator=True,*,material=None):
    if clear:return
    design=design if design and design!='follow' else cfg.get('card_design','aurora')
    shared_edge = material in GLASS_MATERIALS
    if shared_edge and design == 'aurora':
        return
    accent=accent_color(cfg);white=QColor('#ffffff');painter.save();painter.setRenderHint(painter.Antialiasing)
    radius=min(20,rect.height()*.12) if corner_radius is None else corner_radius
    path=QPainterPath();path.addRoundedRect(rect,radius,radius)
    painter.save();painter.setClipPath(path,Qt.IntersectClip)
    if design in ('obsidian','celadon'):
        boundary=body_top if body_top is not None else rect.top()+min(40,rect.height()*.22)
        if header_separator and rect.top()+8<boundary<rect.bottom()-8:
            left=QPointF(rect.left()+12,boundary);right=QPointF(rect.right()-12,boundary)
            rule=QLinearGradient(left,right)
            edge=QColor({'obsidian':'#c19474','celadon':'#467f71'}[design])
            edge.setAlpha(118);rule.setColorAt(0,edge);edge.setAlpha(14);rule.setColorAt(1,edge)
            painter.setPen(QPen(QBrush(rule),1));painter.drawLine(left,right)
        painter.restore();painter.restore();return
    if design in ('crystal','flowing','paper_glass','acrylic'):
        # The shared material already owns the edge and wallpaper surface. Keep
        # content still; only the header receives a small readable tone step.
        boundary = body_top if body_top is not None else rect.top()+min(40,rect.height()*.22)
        if header_separator and boundary < rect.bottom()-2:
            header=QColor(accent);header.setAlpha(13 if design!='paper_glass' else 24)
            painter.fillRect(QRectF(rect.left(),rect.top(),rect.width(),max(0,boundary-rect.top())),header)
        painter.restore();painter.restore();return
    if design=='vivid':
        wash=QLinearGradient(rect.topLeft(),rect.topRight())
        for stop,rgb in enumerate(THEME_GRADIENTS['vivid']):
            tone=QColor(rgb);tone.setAlpha(26);wash.setColorAt(stop,tone)
        end=body_top if body_top is not None else rect.top()+min(38,rect.height()*.25)
        painter.fillRect(QRectF(rect.left(),rect.top(),rect.width(),max(0,end-rect.top())),wash)
    elif design=='aurora':
        wash=QLinearGradient(rect.topLeft(),rect.bottomRight());a=QColor(accent);a.setAlpha(28);b=QColor('#ffffff');b.setAlpha(8)
        wash.setColorAt(0,a);wash.setColorAt(.55,b);wash.setColorAt(1,a);painter.fillPath(path,wash)
    elif design=='gradient':
        fill=QLinearGradient(rect.topLeft(),rect.bottomRight());fill.setColorAt(0,blend(white,accent,.62));fill.setColorAt(.45,blend(white,accent,.22));fill.setColorAt(1,blend(white,accent,.55));painter.fillPath(path,fill)
        # Collection headers vary with tab visibility, font size and screen scale.
        # A supplied boundary is in widget coordinates, matching rect coordinates.
        if body_top is None:body_top=rect.top()+min(43,rect.height()*.23)
        if body_top<rect.bottom()-body_inset:
            inset=QRectF(rect.left()+body_inset,body_top,rect.width()-2*body_inset,rect.bottom()-body_inset-body_top)
            inside=QPainterPath();inside.addRoundedRect(inset,max(4,radius-3),max(4,radius-3));painter.fillPath(inside,blend(white,accent,.07))
    elif design=='paper':
        cream=QColor('#fff8eb');fill=QLinearGradient(rect.topLeft(),rect.bottomRight());fill.setColorAt(0,cream);fill.setColorAt(1,blend(cream,accent,.08));painter.fillPath(path,fill)
        if header_separator:
            stroke=QColor(accent);stroke.setAlpha(105);painter.setPen(QPen(stroke,1));painter.drawLine(QPointF(rect.left()+14,rect.top()+38),QPointF(rect.right()-14,rect.top()+38))
    else:
        color=blend(white,accent,.035);color.setAlpha(242);painter.fillPath(path,color)
    painter.restore()  # Stroke outside the fill clip, preserving antialiased edge coverage.
    if not shared_edge:
        edge=QLinearGradient(rect.topLeft(),rect.bottomRight());edge.setColorAt(0,blend(white,accent,.55));edge.setColorAt(.48,blend(white,accent,.18));edge.setColorAt(1,blend(white,accent,.65))
        painter.setBrush(Qt.NoBrush);painter.setPen(QPen(edge,1.4 if design=='aurora' else 1));painter.drawPath(path)
    painter.restore()
