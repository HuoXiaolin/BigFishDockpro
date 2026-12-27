"""Content-sized compact rows and an inexpensive perimeter-following halo."""
from functools import lru_cache
from datetime import datetime
from math import atan2, ceil, degrees, sqrt, tau
import time
from PyQt5.QtCore import Qt,QRectF,QPointF,QSizeF
from PyQt5.QtGui import QColor,QFont,QFontMetrics,QFontMetricsF,QImage,QPainter,QPainterPath,QPainterPathStroker,QPen,QPixmap,QConicalGradient,QLinearGradient,QBrush,QRegion,QTransform
from resource_status import connection_labels,metric_ink,metric_number
from resource_traffic import amount
from resource_labels import readout_label
from resource_rate_text import draw_network_pair,network_fields,network_rows
from resource_quota import capsule_reading, codex_speed, quota_display_rows, ring_ink
from resource_options import COMPACT_GAP as GAP
from resource_options import COMPACT_CLOCK_FORMATS,COMPACT_ROUTINES,INFO_REMINDERS,RESOURCE_READINGS,RUNNER_SLOT,SENSOR_UNITS,almanac_categories,compact_text_height,compact_tile_height,component_location
from capsule_order import clock_turn, has_component_order
from capsule_scale import content_scale, content_size, window_rect
from compact_clock import capsule_clock_width, capsule_headers, draw_clock, headers, lines_at
from compact_text import CompactOverlays, draw_stacked_text, readout_fonts
from compact_colors import content_colors, tile_fill, paint_tile, on_badge, text_ink, reading_caption
from capsule_visuals import ui_font
from spectrum_palettes import SPECTRUM_PALETTES


MAIL_STEP = 20
AI_ICON_SIZE = 16
AI_RING_SIZE = 18
AI_TEXT_SIZE = 11
CONTENT_PADDING = 2
ICON_GAP = 2
CONTENT_TEXT_LEFT = CONTENT_PADDING + 14 + ICON_GAP
REMINDER_TEXT_LEFT = CONTENT_PADDING + 13 + ICON_GAP
REMINDER_PADDING = REMINDER_TEXT_LEFT + CONTENT_PADDING
REMINDER_MIN_WIDTH = REMINDER_PADDING + 14
REMINDER_STEP = 22 + GAP
CONTENT_MIN_TEXT = 16
STACKED_MIN_WIDTH = CONTENT_TEXT_LEFT + CONTENT_MIN_TEXT + CONTENT_PADDING
STACKED_MAX_WIDTH = 82
MUSIC_MAX_WIDTH = 96
MUSIC_WAVE_BARS = 15
MUSIC_WAVE_STEP = 3
READING_SAMPLES = {'traffic':'1023.99 GB','disk_activity':'100%','disk_read':'9999.9 MB/s','disk_write':'9999.9 MB/s', '°C':'199.9 °C','W':'999.99 W',
                   'V':'9.99 V','MHz':'9999 MHz','RPM':'19999 RPM','%':'100%'}


def text(p,rect,value,color,size=11,bold=False,align=Qt.AlignLeft,*,font=None,stacked=False,overlays=None,kind=None):
    if rect.isEmpty():return
    if font is None:
        font=QFont(p.font());font.setPixelSize(size);font.setWeight(QFont.DemiBold if bold else QFont.Normal)
    p.setFont(font);p.setPen(QColor(color))
    metrics=p.fontMetrics()
    # Use the same rounded advance as the layout. Qt's fractional elision
    # would otherwise drop two CJK glyphs for a fraction of a pixel.
    live=overlays is not None and overlays.motion
    label=value if live or metrics.horizontalAdvance(value)<=rect.width() else metrics.elidedText(value,Qt.ElideRight,int(rect.width()))
    if not stacked:
        if live and overlays.marquee(kind,rect,label,color,font):return
        p.drawText(rect,Qt.AlignVCenter|align,label)
        return
    # Align visible strokes rather than the CJK/Latin line box. Keep the two
    # baselines separate, with no excess leading when a tile is only 16 px high.
    glyphs=QFontMetricsF(font).tightBoundingRect(label)
    scale=min(1.,(rect.height()-.5)/max(1.,glyphs.height()))
    baseline=rect.center().y()-scale*glyphs.center().y()
    if live and overlays.marquee(kind,rect,label,color,font,baseline=baseline,scale=scale):return
    p.save();p.setClipRect(rect,Qt.IntersectClip)
    p.translate(rect.left(),baseline)
    p.scale(scale,scale);p.drawText(QPointF(),label);p.restore()


def ring(p,rect,value,color,track,letter='',stroke=2.5):
    p.setBrush(Qt.NoBrush)
    if track is not None:
        p.setPen(QPen(QColor(track),stroke));p.drawEllipse(rect)
    if value is not None:
        p.setPen(QPen(QColor(color),stroke,Qt.SolidLine,Qt.RoundCap));p.drawArc(rect,90*16,-round(min(100,max(0,value))*3.6*16))
    if letter:text(p,rect,letter,color,10,True,Qt.AlignCenter,font=ui_font(10,QFont.Bold,True))


HALO_RAINBOW = tuple(QColor.fromHsvF(i / 6, .64, .98) for i in range(6))


def halo_default_color(cfg, light):
    return cfg.get('theme_color') or ('#297bc9' if light else '#78c9ff')


HALO_STROKES = ((7, 30), (4, 65), (1.5, 230))


@lru_cache(maxsize=len(SPECTRUM_PALETTES) + 1)
def halo_brushes(mode='rainbow'):
    preset = SPECTRUM_PALETTES.get(mode)
    colors = tuple(map(QColor, preset[1])) if preset else HALO_RAINBOW
    layers = []
    for width, alpha in HALO_STROKES:
        gradient = QConicalGradient(QPointF(0, 0), 0)
        for i, color in enumerate((*colors, colors[0])):
            ink = QColor(color)
            ink.setAlpha(alpha)
            gradient.setColorAt(i / len(colors), ink)
        layers.append((width, QBrush(gradient)))
    return tuple(layers)


@lru_cache(maxsize=len(SPECTRUM_PALETTES) + 1)
def _halo_palette(mode):
    gradient = QLinearGradient(0,0,256,0)
    for pos, color in halo_brushes(mode)[0][1].gradient().stops():
        color.setAlpha(255)
        gradient.setColorAt(pos, color)
    strip = QImage(256,1,QImage.Format_RGB32)
    painter = QPainter(strip)
    painter.fillRect(strip.rect(),gradient)
    painter.end()
    return [strip.pixel(x,0) for x in range(256)]


def _halo_tiles(target, dpr, transform):
    bounds = target.rect()
    compact = target.service.compact
    w, h = ceil(bounds.width()*dpr), ceil(bounds.height()*dpr)
    tiles = [(0, 0, w, h)]
    # Expanded windows have a large, fully transparent middle. Split on
    # physical pixel boundaries so adjacent strips never overlap at 125% DPI.
    if not compact:
        band = ceil(24*dpr)
        middle = bounds.adjusted(23,23,-23,-23)
        if min(w,h)>2*band and not target.halo_region.intersects(middle):
            tiles = [(0,0,w,band), (0,h-band,w,band),
                     (0,band,band,h-2*band), (w-band,band,band,h-2*band)]
    if sum(width*height for _,_,width,height in tiles)> (128 if compact else 192)*1024:
        return None
    gradient = QConicalGradient(QPointF(),0)
    gradient.setColorAt(0,Qt.black)
    gradient.setColorAt(1,Qt.white)
    brush = QBrush(gradient)
    brush.setTransform(transform)
    result = []
    for x, y, width, height in tiles:
        origin = QPointF(x/dpr, y/dpr)
        mask = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
        angles = QImage(width, height, QImage.Format_Grayscale8)
        if mask.isNull() or angles.isNull():return None
        mask.setDevicePixelRatio(dpr)
        mask.fill(Qt.transparent)
        stroke = QPainter(mask)
        try:
            stroke.translate(-origin)
            stroke.setRenderHint(QPainter.Antialiasing)
            if not compact:
                stroke.setOpacity(.55)
            for size, alpha in HALO_STROKES:
                stroke.setPen(QPen(QColor(255,255,255,alpha),size,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
                stroke.drawPath(target.halo_path)
        finally:
            stroke.end()
        angles.setDevicePixelRatio(dpr)
        angles.fill(0)
        field = QPainter(angles)
        field.translate(-origin)
        field.fillRect(bounds,brush)
        field.end()
        if not angles.reinterpretAsFormat(QImage.Format_Indexed8):return None
        result.append((origin,mask,angles))
    return result


def _compact_halo(target, painter, mode, transform):
    # The three strokes share the same colour field. Cache their alpha and
    # angular position at native DPI. Rotate only the 256-entry palette.
    dpr = painter.device().devicePixelRatioF()
    compact = target.service.compact
    cached = getattr(target, '_halo_mask', None)
    if cached is None or cached[:2] != (dpr,compact):
        tiles = _halo_tiles(target,dpr,transform)
        target._halo_mask = cached = (dpr,compact,tiles) if tiles else None
        if cached is None:return False
    palette = _halo_palette(mode)
    offset = round(target.halo_phase * 256) % 256
    table = palette[-offset:] + palette[:-offset]
    for origin, mask, angles in cached[2]:
        angles.setColorTable(table)
        frame = angles.convertToFormat(QImage.Format_ARGB32_Premultiplied)
        if frame.isNull():return False
        field = QPainter(frame)
        try:
            field.setCompositionMode(QPainter.CompositionMode_DestinationIn)
            field.drawImage(QPointF(),mask)
        finally:
            field.end()
        painter.drawImage(origin, frame)
    target._halo_painted_offset=offset
    return True


@lru_cache(maxsize=24)
def mono_halo_inks(value, light):
    from clock_legibility import blend, contrast
    color = QColor(value)
    surface = QColor('#eaf0f4' if light else '#24313b')
    low_contrast = contrast(color, surface) < 2.8
    relief = blend(color, QColor('black' if light else 'white'), .58) if low_contrast else color
    tip = blend(color, QColor('white'), .24)

    def opacity(ink, alpha):
        ink = QColor(ink)
        ink.setAlpha(alpha)
        return ink

    track = QPen(opacity(relief, 80), 1.25, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    layers = []
    strengths = (0., .36, 1., .97, .72, .39, .13, 0., 0.)
    for width, ink, highlight, alpha in ((7., relief, relief, 48), (3.8, relief, relief, 168 if low_contrast else 96),
                                          (1.8, color, tip, 248)):
        colors = tuple(opacity(blend(ink, highlight, strength**3), round(alpha * strength)) for strength in strengths)
        layers.append((width, colors))
    return track, tuple(layers)


def paint_mono_halo(path, length, phase, painter, rect, transform, color, light):
    if length <= 0 or rect.isEmpty():return
    track, layers = mono_halo_inks(color, light)
    painter.setPen(track)
    painter.drawPath(path)
    # Locate the head and falloff by distance along the actual rounded outline.
    # Map those points into one continuous gradient, including across the seam.
    lead, tail = min(7., length*.025), min(170., length*.32)
    head = (phase % 1.) * length
    center = rect.center()
    angles = []
    for offset in (lead, lead*.45, 0., -tail*.08, -tail*.23, -tail*.45, -tail*.72, -tail):
        point = path.pointAtPercent(path.percentAtLength((head + offset) % length))
        angles.append(atan2((center.y()-point.y())/rect.height(), (point.x()-center.x())/rect.width()))
    start = angles[0]
    positions = [0., *((angle-start) % tau / tau for angle in angles[1:]), 1.]
    for width, colors in layers:
        gradient = QConicalGradient(QPointF(0,0), degrees(start) % 360.)
        gradient.setStops(list(zip(positions, colors)))
        brush = QBrush(gradient)
        brush.setTransform(transform)
        painter.setPen(QPen(brush, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(path)


def paint_halo(window,p,damage=None,fold=None,*,ball_widget=None):
    cfg = window.service.cfg
    if not cfg['resource_halo']:return
    target=ball_widget if ball_widget is not None else window
    r=QRectF(target.rect()).adjusted(4.5,4.5,-4.5,-4.5)
    if r.isEmpty():return
    radius=(12 if (fold or cfg['resource_fold'])=='bar' else r.height()/2) if window.service.compact else 17
    # Transform the colour field with the capsule's aspect ratio. Three path
    # strokes produce the full luminous ring, without hundreds of draw calls.
    corners=(r.height()/2,)*4 if ball_widget is not None else window.liquid.radii(radius)
    key=(r.width(),r.height(),radius,corners)
    if getattr(target,'halo_key',None)!=key:
        if ball_widget is not None:
            from resource_liquid_shape import body_path
            target.halo_path=body_path(r,corners)
        else:target.halo_path=window.liquid.shape(r,radius)
        target.halo_length=target.halo_path.length()
        target.halo_key=key
        target._halo_mask=None
        stroke=QPainterPathStroker();stroke.setWidth(10);stroke.setJoinStyle(Qt.RoundJoin)
        target.halo_region=QRegion(stroke.createStroke(target.halo_path).toFillPolygon().toPolygon())
    if damage is not None and not damage.intersects(target.halo_region):return
    p.setBrush(Qt.NoBrush)
    transform = QTransform.fromTranslate(r.center().x(), r.center().y())
    transform.scale(r.width() / 2, r.height() / 2)
    mode = cfg.get('resource_halo_color_mode', 'rainbow')
    if mode == 'mono':
        light = window.colors['light']
        color = cfg.get('resource_halo_mono_color') or halo_default_color(cfg, light)
        paint_mono_halo(target.halo_path,target.halo_length,window.halo_phase,p,r,transform,color,light)
        return
    if target is window and _compact_halo(target,p,mode,transform):
        return
    transform.rotate(-window.halo_phase * 360)
    p.save()
    if not window.service.compact and ball_widget is None:
        p.setOpacity(p.opacity() * .55)
    for width, base in halo_brushes(mode):
        brush = QBrush(base)
        brush.setTransform(transform)
        p.setPen(QPen(brush, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(target.halo_path)
    p.restore()


def halo_damage(window):
    """The animated stroke never needs to invalidate the cards inside it."""
    # animate() unions the current frame's text and page damage in place.
    # Never let these temporary rectangles accumulate in the cached stroke.
    region = getattr(window, 'halo_region', None)
    return QRegion(region if region is not None else window.rect())


def status_values(service):
    cfg=service.cfg
    if component_location(cfg,'resources')!='capsule':return []
    selected=cfg['resource_compact_metrics']
    latest=service.latest
    status=latest.get('system_status') or {}
    level,state=latest.get('battery',status.get('battery',(None,'unknown')))
    volume=latest.get('volume',status.get('volume'))
    connection=latest.get('connection',status.get('connection'))
    reading=service.sensors.values.get('brightness',{}) if service.sensors else {}
    brightness=reading.get('value')
    rows=(
        ('battery','充电中' if state=='charging' else '电池',f'{level}%' if level is not None else 'AC' if state=='ac' else '—',(level,state)),
        ('connection',*connection_labels(connection),connection),
        ('volume','音量','—' if volume is None else '静音' if volume[1] else f'{volume[0]}%',volume),
        ('brightness','亮度','—' if brightness is None else f'{brightness:.0f}%',brightness),
    )
    values=[row for row in rows if row[0] in selected and (row[2]!='—' or not cfg['resource_hide_unavailable'])] if cfg['resource_system_status'] else []
    if 'bluetooth' in selected and (cfg['resource_bluetooth'] or cfg.get('resource_peripheral_profiles')):
        from bluetooth_gauge import GROUP
        rows=service.battery_rows()
        label=' · '.join(f"{row['name']} {row['display_value']}" for row in rows)
        values.append(('bluetooth','外设电量',label or service.battery_status(),rows[:GROUP]))
    return values


def almanac_badge_lines(cfg,now=None):
    categories = almanac_categories(cfg)
    if not categories:
        return {}
    from datetime import datetime
    from calendar_almanac import almanac
    from calendar_markers import upcoming_countdowns
    now=now or datetime.now()
    day=almanac(now.date())
    rows=dict(day.badge_lines(categories)) if day else {}
    if 'countdown' in categories:
        for title,left in upcoming_countdowns(cfg,now.date(),now):
            value=f'{left}天' if left else '今天'
            rows[title+value if left else title]=(title,value)
        return dict(sorted(rows.items(),key=lambda item:item[1][1]!='今天'))
    return rows


def compact_badges(service, almanac_page=0):
    cfg=service.cfg
    active=service.reminders()
    badges=list(active)
    focus_kinds={'focus','rest','focus_done','rest_done','paused'}
    seen={'pomodoro' if kind in focus_kinds else kind for kind,_ in active}
    selected=cfg['resource_compact_metrics']
    routine={}
    model=service.pomodoro
    if model and cfg['resource_pomodoro'] and component_location(cfg,'pomodoro')=='capsule':
        from resource_pomodoro import duration_text,water_amount
        if 'pomodoro' in selected and 'pomodoro' not in seen:
            phase,status,left,_=model.focus()
            kind=phase+'_done' if status=='done' else 'paused' if status=='paused' else phase
            routine['pomodoro']=(kind,'完成' if status=='done' else duration_text(left))
        if 'water' in selected and 'water' not in seen:
            _,ml,_,_,_=model.water()
            routine['water']=('water',water_amount(ml))
    if 'agenda' in selected and 'agenda' not in seen and cfg['resource_agenda'] and component_location(cfg,'agenda')=='capsule':
        agenda=service.agenda
        now=agenda.clock() if agenda else 0
        event=agenda.next_event(now) if agenda else None
        if event:
            from datetime import datetime
            starts=datetime.fromtimestamp(event['start'])
            stamp=starts.strftime('%H:%M' if starts.date()==datetime.fromtimestamp(now).date() else '%m/%d')
            when='进行中' if event['start']<=now else stamp
            routine['agenda']=('agenda',f"{event['title']} · {when}")
        else:routine['agenda']=('agenda','暂无日程')
    order=dict.fromkeys([*cfg['resource_compact_order'],*COMPACT_ROUTINES])
    badges.extend(routine[key] for key in order if key in routine)
    if cfg['resource_alert_almanac']:
        labels = tuple(almanac_badge_lines(cfg))
        if labels:
            badge = ('almanac', labels[almanac_page % len(labels)])
            if 'almanac' in seen:
                badges = [badge if kind == 'almanac' else (kind, label) for kind, label in badges]
            else:
                badges.append(badge)
    return badges,len(active)


def compact_values(window):
    cfg=window.service.cfg;bridge=window.service.deck
    resources=component_location(cfg,'resources')=='capsule'
    selected=cfg['resource_compact_metrics']
    values=list(getattr(window,'values',[])) if resources else []
    if cfg['resource_traffic'] and component_location(cfg,'traffic')=='capsule' and 'traffic' in selected:
        data=window.service.latest.get('traffic') or {}
        for key in ('day','month','year'):
            label=readout_label(cfg,key)
            v=data.get(key);values.append(('traffic',label,amount(sum(v)) if v is not None else '—',''))
    if bridge and cfg['resource_ai'] and cfg['resource_compact_ai'] and component_location(cfg,'ai')=='capsule':
        for row in quota_display_rows(bridge, cfg):
            reading=capsule_reading(row)
            value=(reading.amount or f'{reading.remaining:.0f}%') if reading else '—'
            if cfg.get('resource_compact_codex_speed') and row['id']=='Codex':
                value=(codex_speed(row) or '—')+' t/s'
            values.append(('ai',row['name'],value,dict(provider=row,reading=reading)))
    track=(bridge.media.get('track') or {}) if bridge and cfg['resource_music'] and cfg['resource_compact_music'] and component_location(cfg,'music')=='capsule' else {}
    if track:values.append(('music','音乐',track.get('lyric') or track.get('title','') if cfg['resource_music_text']=='lyrics' else track.get('title',''),track))
    extra=window.service.extras
    if extra and cfg['resource_weather'] and cfg['resource_weather_compact'] and component_location(cfg,'weather')=='capsule':
        from resource_weather import compact_place_name
        for row in extra.weather:
            if 'temperature' in row:values.append(('weather',compact_place_name(row),f"{row['temperature']:.0f}℃",row))
    return values


def grouped_values(window):
    groups = {}
    for row in compact_values(window):
        key = 'resources' if row[0] in RESOURCE_READINGS else row[0]
        groups.setdefault(key, []).append(row)
    return groups


def visible_component_count(layout, key):
    if not layout:
        return 0
    if 'positions' in layout:
        placed = layout['positions'].get(key)
        if not placed or placed.width < (STACKED_MIN_WIDTH if key=='alert_almanac' else 26):
            return 0
    return layout['component_counts'].get(key,0)


@lru_cache(maxsize=256)
def reading_width(key,label,dense,panel_height,side,load_sample='100%'):
    caption, value = readout_fonts(panel_height,dense)
    names, numbers = QFontMetrics(caption), QFontMetrics(value)
    if key in ('cpu','gpu','memory'):
        ring_room=side+2 if side and not dense else 0
        return max(26,ring_room+max(numbers.horizontalAdvance(load_sample),names.horizontalAdvance(label))+2)
    sample = READING_SAMPLES.get(SENSOR_UNITS.get(key,key),'999')
    return max(26,min(names.horizontalAdvance(label),caption.pixelSize()*9)+2,numbers.horizontalAdvance(sample)+2)


@lru_cache(maxsize=256)
def stacked_badge_width(title,value):
    caption,primary=badge_fonts()
    text_width=max(CONTENT_MIN_TEXT,QFontMetrics(caption).horizontalAdvance(title),
                   QFontMetrics(primary).horizontalAdvance(value))
    return min(STACKED_MAX_WIDTH,CONTENT_TEXT_LEFT+text_width+1+CONTENT_PADDING)


@lru_cache(maxsize=128)
def music_badge_width(value):
    # None reserves the fixed wave viewport.
    if value is None:
        return CONTENT_TEXT_LEFT+MUSIC_WAVE_BARS*MUSIC_WAVE_STEP+CONTENT_PADDING
    font=label_font(value)
    text_width=max(CONTENT_MIN_TEXT,QFontMetrics(font).horizontalAdvance(value))
    return min(MUSIC_MAX_WIDTH,CONTENT_TEXT_LEFT+text_width+1+CONTENT_PADDING)


def content_badge_width(row,cfg):
    key,place,value,meta=row
    if key=='ai':
        value_width = QFontMetrics(ai_value_font()).horizontalAdvance(value)
        reading=meta['reading']
        icon_size=AI_RING_SIZE if reading and reading.remaining is not None else AI_ICON_SIZE
        return max(40, icon_size + CONTENT_PADDING * 2 + ICON_GAP + value_width + 1)
    if key=='music':return music_badge_width(None if cfg['resource_music_text']=='wave' else value)
    return stacked_badge_width(place,value)


def cell_width(row,dense,window,tile_height=None):
    key=row[0]
    if key in ('ai','weather','music'):return content_badge_width(row,window.service.cfg)
    if key=='network':
        _,primary=readout_fonts(window.height(),dense)
        fields,gap=network_fields(primary,network_rows(window.service,compact=True))
        return max(26,fields.total(gap,gap))
    side=badge_height(window) if tile_height is None else tile_height
    cfg=window.service.cfg
    load_sample='100%'
    if key=='memory' and cfg.get('resource_memory_format')=='used':
        from resource_status import memory_capacity
        record=window.service.latest.get('memory')
        if record:load_sample=memory_capacity(record[2])
    width=reading_width(key,row[1],dense,window.height(),side if cfg['resource_compact_rings'] else 0,load_sample)
    if key not in ('cpu','gpu','memory','network'):
        actual=QFontMetrics(readout_fonts(window.height(),dense)[1]).horizontalAdvance(row[2])
        width=max(width,actual+2)
    return width


HALO_INNER_EDGE = 4.5 + 1.5 / 2


def compact_margin(cfg, scale):
    # The halo is drawn in window coordinates, before content scaling. Its
    # inner stroke ends at 4.5 + 1.5 / 2. Keep the first and last tiles inside.
    return max(3, ceil(HALO_INNER_EDGE / scale)) if cfg['resource_halo'] else 3


def readout_frame(window, height, scale=None):
    """Fit the full two-line band between the curved ends in content coordinates."""
    cfg=window.service.cfg
    if scale is None:scale=content_scale(window)
    edge=HALO_INNER_EDGE if cfg['resource_halo'] else .8
    center=window.height()/2
    inner=max(1.,center-edge)
    half=min(height*scale/2,max(.5,inner-1))
    radius=min(inner,12.) if cfg['resource_fold']=='bar' else inner
    # Intersect the top/bottom of the band with the corner circle. The
    # ordinary compact margin only protects content at the vertical center.
    dy=max(0.,radius-(inner-half))
    inset=edge+radius-sqrt(max(0.,radius*radius-dy*dy))+.5
    return QRectF(inset/scale,(center-half)/scale,(window.width()-2*inset)/scale,2*half/scale)


def cell_gap(dense):
    return .75 if dense else GAP


def compact_face_width(cfg,height,zoom=None):
    from widget_face import folded_face_slot
    if zoom is None:zoom=cfg.get('resource_content_scale',100)/100
    return folded_face_slot(height,cfg['resource_face_scale'],zoom)


def packed(values,available,dense,window,tile_height):
    pages=[];row=[];used=0;gap=cell_gap(dense)
    for value in values:
        width=min(cell_width(value,dense,window,tile_height),available)
        size=width+(gap if row else 0)
        if row and used+size>available:pages.append(row);row=[];used=0;size=width
        row.append(value);used+=size
    if row:pages.append(row)
    return pages


def plan(window,limit=None):
    from datetime import date
    scale=content_scale(window)
    key=(limit,window.width(),window.height(),scale,window.page_turns,window.service.cfg['resource_runner_enabled'],window.service.cfg['resource_halo'],window.service.cfg['resource_fold'],badge_height(window),
         date.today() if window.service.cfg['resource_alert_almanac'] or window.service.cfg['resource_clock'] else None)
    cached=getattr(window,'_compact_cache',None)
    if cached and cached[0]==key:return cached[1]
    available=limit if limit is not None else window.service.cfg['resource_compact_width']
    result=_make_plan(window,max(1,int(available/scale)),content_size(window).height(),scale=scale,preserve_overflow=scale!=1.)
    window._compact_cache=(key,result)
    return result


def readouts_changed(layout, previous, current):
    if 'positions' in layout:
        from capsule_order_layout import positions
        return layout['positions'] != positions(layout,current)
    pages = layout['pages']
    return (pages[previous.left % len(pages)] != pages[current.left % len(pages)]
            or any(group[previous.left % len(group)] != group[current.left % len(group)] for group in layout['pinned_groups']))


def info_width(cfg,kind,label,*,rotating_weather=False):
    """None for a short status, zero for an adaptive title, otherwise a logical-pixel cap."""
    if kind not in INFO_REMINDERS:return None
    if kind=='weather_notice' and not rotating_weather:
        from resource_weather import RAIN_NOTICES
        if label.partition(' · ')[0] in (*RAIN_NOTICES,'雪','雾'):return None
    if cfg.get('resource_info_auto_'+kind,False):return 0
    return cfg.get('resource_info_width_'+kind,INFO_REMINDERS[kind][1])


def label_font(label,room=None):
    weight=QFont.Bold if label.isascii() else QFont.DemiBold
    font=ui_font(10,weight,label.isascii())
    # A short alert often misses the last character by only a few pixels.
    # Only step down if it fits completely. Keep longer titles at full size.
    if room is not None and QFontMetrics(font).horizontalAdvance(label)>room:
        small=ui_font(9,weight,label.isascii())
        if QFontMetrics(small).horizontalAdvance(label)<=room:return small
    return font


def badge_slots(window,items,capacity,limit,priority=False,*,reserve_auto=False):
    slots=[]
    for index,(kind,label) in enumerate(items):
        if capacity<REMINDER_STEP:break
        if kind=='almanac':
            rows=almanac_badge_lines(window.service.cfg)
            natural=max((stacked_badge_width(*row) for row in rows.values()),default=stacked_badge_width(label,'今天'))
            text_width=natural-CONTENT_TEXT_LEFT-CONTENT_PADDING
        else:
            text_width=QFontMetrics(label_font(label)).horizontalAdvance(label)
            weather=(window.service.weather_rotation_labels() if kind=='weather_notice' else ())
            if len(weather)>1:
                text_width=max(QFontMetrics(label_font(candidate)).horizontalAdvance(candidate) for candidate in weather)
            cap=info_width(window.service.cfg,kind,label,rotating_weather=len(weather)>1)
            if cap is None:cap=144 if kind=='quota_notice' else 110 if kind=='weather_notice' else 72
            elif cap==0:cap=44 if reserve_auto else limit
            natural=min(cap,max(40,text_width+REMINDER_PADDING+1))
        budget=capacity-GAP
        if priority:
            others=(len(items)-index-1)*REMINDER_STEP
            budget=max(22,budget-others)
        width=min(budget,natural)
        slots.append((kind,label,width,text_width))
        capacity-=width+GAP
    return slots,capacity


def _make_plan(window,limit,height,*,scale=1.,preserve_overflow=False):
    cfg=window.service.cfg;max_width=limit or cfg['resource_compact_width']
    side=compact_tile_height(cfg,height)
    if has_component_order(cfg) or cfg.get('resource_compact_readout_mode')=='multi':
        from capsule_order_layout import make_plan
        return make_plan(window,max_width,height,scale=scale)
    margin=compact_margin(cfg,scale)
    inner=max(1,max_width-2*margin)
    badges,active_count=compact_badges(window.service,window.component_pages['alert_almanac'])
    values=grouped_values(window)
    hardware=values.get('resources', [])
    pinned_keys = list(dict.fromkeys('resources' if k in RESOURCE_READINGS else k for k in cfg['resource_compact_pinned']))
    if hardware and 'resources' not in pinned_keys:
        pinned_keys.append('resources')
    if 'traffic' in values and 'traffic' not in pinned_keys:
        pinned_keys.append('traffic')
    order = cfg.get('resource_compact_order', [])
    if order:
        priority = {key:i for i,key in enumerate(dict.fromkeys('resources' if k in RESOURCE_READINGS else k for k in order))}
        pinned_keys = sorted(pinned_keys, key=lambda key: priority.get(key, len(priority)))
    groups=[values[key] for key in pinned_keys if key in values]
    extras=[row for key,rows in values.items() if key not in pinned_keys for row in rows]
    dense=cfg['resource_compact_density']=='dense' or max_width<420 or window.height()<38
    if not dense:
        wanted=sum(max(cell_width(row,False,window,side) for row in group) for group in groups)
        wanted+=cell_gap(False)*max(0,len(groups)-1)
        if wanted+(60 if extras else 0)>inner:dense=True
    gap=cell_gap(dense)
    clock=COMPACT_CLOCK_FORMATS[cfg['resource_clock_format']][1] if cfg['resource_clock'] else ()
    clock_width=capsule_clock_width(cfg,clock,height) if clock else 0
    # Keep one readable supplemental slot even when a large bold date has to
    # share the minimum capsule width with a pinned reading.
    clock_room=inner
    if values:clock_room-=26+(4+GAP if cfg['resource_face'] else 0)
    if clock_room<20:clock=();clock_width=0
    else:clock_width=min(clock_width,clock_room)
    room=max(0,inner-clock_width)
    value_floor=26 if values and room>=26 else 0
    runner_width=RUNNER_SLOT if cfg['resource_runner_enabled'] and room-value_floor>=RUNNER_SLOT else 0
    room-=runner_width
    mail_width=MAIL_STEP if cfg['resource_mail'] and cfg['resource_mail_icon'] and room-value_floor>=MAIL_STEP else 0
    room-=mail_width
    face=min(compact_face_width(cfg,window.height(),scale),max(0,room-value_floor-GAP)) if cfg['resource_face'] else 0
    face_gap=GAP if face else 0
    capacity=room-face-face_gap
    available=capacity+clock_width
    indicators=getattr(window.service,'indicators',None)
    # Changed devices get first use of spare space; leave room for a due reminder.
    budget=max(0,capacity-min(active_count*44,capacity//2))
    devices=indicators.cells(budget,height) if indicators else []
    capacity-=sum(width+GAP for _,_,width,_ in devices)
    active,capacity=badge_slots(window,badges[:active_count],capacity,max_width,priority=True,reserve_auto=True)
    ordinary_floor=26 if values and not active else 0
    battery_alert=any(kind=='battery' for kind,_,_,_ in active)
    device_keys={key for key,_,_,_ in devices}
    status=[row for row in status_values(window.service) if row[0] not in device_keys and (row[0]!='battery' or not battery_alert)]
    status_width=side+GAP
    status_count=len(status)
    status=status[:max(0,capacity-ordinary_floor)//status_width]
    capacity-=len(status)*status_width
    routine,spare=badge_slots(window,badges[active_count:],max(0,capacity-ordinary_floor),max_width,reserve_auto=True)
    if preserve_overflow and (len(status)<status_count or len(active)+len(routine)<len(badges)
            or indicators and len(devices)<len(indicators.cells(4096,height))
            or cfg['resource_runner_enabled'] and not runner_width
            or cfg['resource_mail'] and cfg['resource_mail_icon'] and not mail_width
            or cfg['resource_clock'] and not clock
            or cfg['resource_face'] and face<compact_face_width(cfg,window.height(),scale)):
        from capsule_order_layout import make_plan
        return make_plan(window,max_width,height,scale=scale)
    if any(key=='almanac' for key,_ in badges) and not any(key=='almanac' and width>=STACKED_MIN_WIDTH for key,_,width,_ in (*active,*routine)):
        from capsule_order_layout import make_plan
        return make_plan(window,max_width,height,scale=scale)
    capacity=min(capacity,spare+ordinary_floor)
    tail=available-capacity
    pinned_groups=[];pinned_widths=[];used=0
    # Leave one reachable supplemental slot. Never demote the entire core.
    for index,group in enumerate(groups):
        width=max(cell_width(row,dense,window,side) for row in group);cost=width+(gap if pinned_groups else 0)
        remainder=groups[index+1:]
        reserve=40+gap if extras or remainder else 0
        if used+cost+reserve<=capacity:
            if group is hardware:
                group = [hardware[window.component_pages['resources'] % len(hardware)]]
            pinned_groups.append(group);pinned_widths.append(width);used+=cost
        elif group is hardware or group[0][0]=='traffic':
            # Use the component overflow layout so a narrow row can still reach
            # this card without putting its individual readings into other slots.
            from capsule_order_layout import make_plan
            return make_plan(window,max_width,height,scale=scale)
        else:extras.extend(group)
    room=capacity-used-(gap if used and extras else 0)
    pages=[('values',rows) for rows in packed(extras,room,dense,window,side)] if extras and room>=26 else [('values',[])]
    # Each slot gets to show every city, provider or calendar line before repeating.
    from math import lcm
    component_counts = {'resources':len(hardware)}
    if any(kind == 'almanac' and width >= STACKED_MIN_WIDTH for kind, _, width, _ in (*active, *routine)):
        component_counts['alert_almanac'] = len(almanac_badge_lines(cfg))
    if any(kind=='weather_notice' and width>=REMINDER_MIN_WIDTH for kind,_,width,_ in active):
        component_counts['alert_weather'] = len(window.service.weather_rotation_labels())
    periods = {'left':lcm(len(pages),*(len(g) for g in pinned_groups)), 'right':len(capsule_headers(cfg,clock)) if clock else 1}
    count=lcm(*periods.values())
    pages=(pages*((count+len(pages)-1)//len(pages)))[:count]
    pinned=[g[window.page_turns.left%len(g)] for g in pinned_groups]
    prefix=max((sum(min(cell_width(r,dense,window,side),room) for r in rows)+gap*max(0,len(rows)-1) for _,rows in pages),default=0)
    natural=2*margin+face+face_gap+tail+runner_width+mail_width+used+(gap if used and prefix else 0)+min(prefix,room)
    needs={kind:max(0,text_width+REMINDER_PADDING+1-width) for kind,label,width,text_width in (*active,*routine)
           if info_width(cfg,kind,label,rotating_weather=component_counts.get('alert_weather',0)>1)==0}
    if needs:
        from capsule_order_layout import share_space
        # Reserve the widest values page, even when the visible one is shorter.
        growth=share_space(needs,max_width-natural)
        active=[(k,v,w+growth.get(k,0),tw) for k,v,w,tw in active]
        routine=[(k,v,w+growth.get(k,0),tw) for k,v,w,tw in routine]
        natural+=min(sum(needs.values()),max(0,max_width-natural))
    left_margin=margin
    if not face and pinned and (pinned[0][0] in RESOURCE_READINGS or pinned[0][0]=='traffic'):
        edge=ceil(readout_frame(window,compact_text_height(cfg,height),scale).left())
        left_margin+=max(0,min(edge-margin,int(max_width-natural)))
        natural+=left_margin-margin
    return dict(width=min(max_width,max(96,ceil(natural))),margin=margin,left_margin=left_margin,pinned=pinned,pinned_groups=pinned_groups,
                pinned_widths=pinned_widths,pages=pages,clock=clock,clock_width=clock_width,
                bands=(('left','right'),),zone_periods=periods,component_counts=component_counts,
                face=face,face_gap=face_gap,core=used,dense=dense,gap=gap,overflow=len(pinned_groups)<len(groups),
                active_badges=active,routine_badges=routine,status=status,status_width=status_width,devices=devices,runner_width=runner_width,mail_width=mail_width)


def natural_width(window,limit):
    if not window.service.cfg['resource_compact_auto_width']:
        return min(limit,window.service.cfg['resource_compact_width'])
    # Auto width describes the outside frame. Measure it at the original scale,
    # then paginate the content independently inside that frame.
    if content_scale(window)==1.:
        return plan(window,limit)['width']
    return _make_plan(window,limit,window.height())['width']


def notice_font(window):
    return ui_font(12,QFont.DemiBold)


def notice_width(window,notice,limit,height):
    cap=info_width(window.service.cfg,*notice)
    if cap is not None:
        scale=content_scale(window)
        side=compact_tile_height(window.service.cfg,height/scale)
        natural=28+side+QFontMetrics(notice_font(window)).horizontalAdvance(notice[1])
        return min(limit,round((min(cap,natural) if cap else natural)*scale))
    if notice[0]=='almanac':
        rows=almanac_badge_lines(window.service.cfg).get(notice[1],(notice[1],'今天'))
        text_width=stacked_badge_width(*rows)-CONTENT_TEXT_LEFT-CONTENT_PADDING
    else:
        text_width=QFontMetrics(notice_font(window)).horizontalAdvance(notice[1])
    side = compact_tile_height(window.service.cfg,height)
    return min(limit,280,max(76,28+side+text_width))


def reminder_weather(window,kind,label):
    if kind!='weather_notice':return None
    title=label.partition(' · ')[0].split(' +')[0]
    extra=window.service.extras
    forecasts=getattr(extra,'forecast_reminders',{})
    forecast=next(iter(forecasts.values()),None)
    if forecast and label==f"{forecast['text']} · {forecast['compact_name']}":
        return forecast
    alert=extra.leading_warning() if extra else None
    return alert if alert and alert['label']==title else {'label':title}


def paint_notice(window,p,notice,overlays=None):
    from resource_pomodoro_view import reminder_icon,reminder_ink
    kind,label=notice
    side=badge_height(window)
    bounds=QRectF(QPointF(),QSizeF(content_size(window)))
    tile=QRectF(8,(bounds.height()-side)/2,side,side)
    colors=content_colors(window,tile,window.colors)
    level=window.service.low_battery() if kind=='battery' else None
    weather=reminder_weather(window,kind,label)
    ink=reminder_ink(kind,colors['light'],level,weather)
    fill=reminder_fill(ink,colors,weather)
    chip(p,tile,ink,colors,fill)
    icon=QRectF(0,0,min(15,side),min(15,side));icon.moveCenter(tile.center())
    local=on_badge(colors,fill)
    reminder_icon(p,icon,kind,text_ink(reminder_ink(kind,local['light'],level,weather),local),weather)
    area=bounds.adjusted(tile.right()+6,0,-9,0)
    colors=content_colors(window,area,window.colors)
    if kind=='almanac':
        rows=almanac_badge_lines(window.service.cfg).get(label,(label,'今天'))
        ink=text_ink(reminder_ink(kind,colors['light']),colors)
        paint_badge_lines(p,QRectF(area.x(),tile.y(),area.width(),side),*rows,colors['muted'],ink,overlays,kind)
    else:
        paint_reminder_text(p,area,kind,label,colors['ink'],overlays,notice_font(window))
    window.reminder_kinds=[kind];window.reminder_bounds=[QRectF(window.rect())]
    window.status_bounds={};window.compact_ai_hits=[];window.compact_bounds=[];window.compact_shown=[]


def reminder_fill(ink,colors,weather):
    if weather:
        from weather_warning_icons import warning_fill
        return warning_fill(weather,colors)
    return tile_fill(ink,colors)


def chip(p,rect,ink,colors,fill=None):
    paint_tile(p,rect,fill if fill is not None else tile_fill(ink,colors),7)


def content_tile(p,rect,tone,colors):
    from card_design import PAGE_TONES
    tint=PAGE_TONES[tone][0 if colors['light'] else 1][1]
    fill=tile_fill(tint,colors)
    chip(p,rect,tint,colors,fill)
    return on_badge(colors,fill)


def badge_height(window):
    return compact_tile_height(window.service.cfg,content_size(window).height())


def ai_value_font():
    return QFont(ui_font(AI_TEXT_SIZE,QFont.Bold,True))


@lru_cache(maxsize=128)
def fitted_ai_font(value,room):
    if room<=0 or not value:return None
    font=ai_value_font()
    width=QFontMetrics(font).horizontalAdvance(value)
    if width>room:
        font.setPixelSize(max(8,int(AI_TEXT_SIZE*room/width)))
        if QFontMetrics(font).horizontalAdvance(value)>room:return None
    return font


def paint_quota_ring(p,rect,reading,colors):
    from resource_status import draw_tray_rings
    light=colors['light']
    ink=text_ink(ring_ink(reading.remaining,reading.stale,light),colors)
    portions=(reading.daily.in_window,) if reading.daily else ()
    draw_tray_rings(p,rect,[(reading.remaining,ink,reading.stale)],dark=not light,used_today=portions,compact=True)
    return ink


def paint_ai_quota(p, rect, value, meta, colors):
    from resource_provider_icons import paint_provider_mark

    colors=content_tile(p,rect,'lavender',colors)
    reading=meta['reading']
    has_ring=reading is not None and reading.remaining is not None
    icon_size = min(AI_RING_SIZE if has_ring else AI_ICON_SIZE,rect.width(),rect.height()-2)
    area = rect.adjusted(CONTENT_PADDING + icon_size + ICON_GAP, 0, -CONTENT_PADDING, 0)
    font = fitted_ai_font(value,area.width())
    x = rect.x() + CONTENT_PADDING if font is not None else rect.center().x() - icon_size / 2
    icon = QRectF(x, rect.center().y() - icon_size / 2, icon_size, icon_size)
    ink=colors['ink']
    if has_ring:
        ink=paint_quota_ring(p,icon,reading,colors)
        inset=icon_size*.175
        icon=icon.adjusted(inset,inset,-inset,-inset)
    paint_provider_mark(p, icon, meta['provider'], colors['ink'])
    if font is not None:
        text(p,area,value,ink,font.pixelSize(),True,font=font)


def music_pen(area,colors,ink,playing):
    if not playing:return QPen(QColor(ink),1.8,Qt.SolidLine,Qt.RoundCap)
    wave=QLinearGradient(area.topLeft(),area.topRight())
    light=colors['light']
    wave.setColorAt(0,QColor(text_ink('#1854c5' if light else '#63e7ff',colors)))
    wave.setColorAt(.52,QColor(ink))
    wave.setColorAt(1,QColor(text_ink('#b41166' if light else '#ffb4e5',colors)))
    return QPen(QBrush(wave),1.8,Qt.SolidLine,Qt.RoundCap)


def paint_music_wave(window,p,area,pen,playing):
    levels=window.service.deck.levels if playing and window.service.deck else ()
    count=min(MUSIC_WAVE_BARS,max(0,int(area.width()/MUSIC_WAVE_STEP)))
    p.setPen(pen)
    for i in range(count):
        level=levels[i*len(levels)//count] if levels else 0
        height=1+max(0,min(1,level))*5
        x=area.x()+1+i*MUSIC_WAVE_STEP;mid=area.center().y()
        p.drawLine(QPointF(x,mid-height),QPointF(x,mid+height))


def content_badge_rect(slot,row,cfg):
    # The slot reserves the longest page; only paint and activate the current badge.
    key=row[0]
    natural=content_badge_width(row,cfg)
    width=min(slot.width(),natural)
    height=slot.height()
    if key=='ai':
        reading=row[3]['reading']
        icon_size=min(AI_RING_SIZE if reading and reading.remaining is not None else AI_ICON_SIZE,height-2)
        show_text=width>=natural or fitted_ai_font(row[2],width-icon_size-2*CONTENT_PADDING-ICON_GAP) is not None
    else:
        show_text=width>=CONTENT_TEXT_LEFT+CONTENT_MIN_TEXT+CONTENT_PADDING
    if not show_text:
        width=height=min(width,height)
    zone=cfg.get('resource_compact_zones',{}).get(key,'left')
    spare=slot.width()-width
    offset=spare if zone=='right' else spare/2 if zone=='center' else 0
    return QRectF(slot.x()+offset,slot.center().y()-height/2,width,height)


def badge_fonts():
    return ui_font(9,QFont.DemiBold),ui_font(10,QFont.Bold)


def paint_badge_lines(p,area,title,value,muted,ink,overlays=None,kind=None):
    if area.width()<CONTENT_MIN_TEXT:return
    caption,primary=badge_fonts()
    half=area.height()/2
    text(p,area.adjusted(0,0,0,-half),title,muted,font=caption,stacked=True,overlays=overlays,kind=kind)
    text(p,area.adjusted(0,half,0,0),value,ink,primary.pixelSize(),True,font=primary,stacked=True)


def paint_content(window,p,rect,key,label,value,meta,overlays=None):
    c=content_colors(window,rect,window.colors);cfg=window.service.cfg;mid=rect.center().y()
    if key=='ai':
        paint_ai_quota(p,rect,value,meta,c)
        return
    if key=='weather':
        from resource_weather_style import compact_temperature_ink,paint_weather_icon
        area=rect.adjusted(CONTENT_TEXT_LEFT,0,-CONTENT_PADDING,0)
        size=min(14,rect.width(),rect.height())
        mark=QRectF(rect.x()+CONTENT_PADDING,mid-size/2,size,size)
        if area.width()<CONTENT_MIN_TEXT:
            mark.moveCenter(rect.center())
        c=content_tile(p,rect,'sky',c)
        ink=compact_temperature_ink(meta['temperature'],c['light'],cfg['resource_weather_thresholds'])
        alerts=window.service.extras.warnings(meta) if cfg['resource_alert_weather'] and meta.get('warnings') and window.service.extras else ()
        if alerts:
            from weather_warning_icons import paint_warning,warning_ink
            paint_warning(p,mark,alerts[0],text_ink(warning_ink(alerts[0],c['light']),c))
        else:paint_weather_icon(p,mark,meta,c['light'],colorful=True)
        paint_badge_lines(p,area,label,value,c['muted'],text_ink(ink,c),overlays,key)
    else:
        area=rect.adjusted(CONTENT_TEXT_LEFT,0,-CONTENT_PADDING,0)
        c=content_tile(p,rect,'rose',c)
        ink=text_ink('#8120a7' if c['light'] else '#efbdff',c)
        playing=meta.get('state')=='Playing'
        x=rect.x()+CONTENT_TEXT_LEFT/2 if area.width()>=CONTENT_MIN_TEXT else rect.center().x()
        p.setPen(Qt.NoPen);p.setBrush(QColor(ink))
        if playing:
            for offset in (-3,1):p.drawRoundedRect(QRectF(x+offset,mid-4,2,8),.7,.7)
        else:
            symbol=QPainterPath(QPointF(x-3,mid-4));symbol.lineTo(x+4,mid);symbol.lineTo(x-3,mid+4);symbol.closeSubpath()
            p.drawPath(symbol)
        if area.width()<CONTENT_MIN_TEXT:return
        if cfg['resource_music_text']=='wave':
            pen=music_pen(area,c,ink,playing)
            if overlays is None:paint_music_wave(window,p,area,pen,playing)
            else:overlays.layers.append(('wave',area,pen,playing))
        else:
            text(p,area,value,c['ink'],font=label_font(value,area.width()),overlays=overlays,kind=key)


def paint_readout(window,p,row,hit,frame,fonts,side,dense,overlays=None):
    key,label,value,_=row
    caption,primary=fonts
    c=content_colors(window,hit,window.colors)
    left=max(hit.left(),frame.left())
    room=min(hit.right(),frame.right())-left
    if room<=0:return
    narrowed=room<hit.width()-1e-6
    mid=hit.center().y()
    p.save()
    try:
        # Keep the clipping band fixed while pages slide through it.
        p.setClipRect(frame,Qt.IntersectClip)
        zoom=frame.height()/hit.height()
        if zoom<1:
            p.translate(0,mid);p.scale(1,zoom);p.translate(0,-mid)
        if key=='network':
            if narrowed:
                fields,gap=network_fields(primary,network_rows(window.service,compact=True))
                needed=min(hit.width(),fields.total(gap,gap))
                p.translate(left,0);p.scale(min(1.,room/needed),1);p.translate(-hit.left(),0)
            draw_network_pair(p,hit,window.service,c,primary,lambda shade:text_ink(shade,c),compact=True)
            return
        title=reading_caption(window.service,key,c)
        ink=c['ink'] if key=='traffic' else text_ink(metric_ink(window.service,key,c['light'],c['ink'],value),c)
        if (key in ('cpu','gpu','memory') and not dense and window.service.cfg['resource_compact_rings']
                and room>=side+2+QFontMetrics(primary).horizontalAdvance(value)):
            letter={'cpu':'C','memory':'M','gpu':'G'}[key]
            p.save()
            p.translate(left+side/2,mid);p.scale(side/20,side/20)
            ring(p,QRectF(-8,-8,16,16),metric_number(window.service,key),ink,c['hover'],letter)
            p.restore()
            left+=side+2
            room-=side+2
        caption_area=QRectF(left,frame.top(),room,frame.height()/2)
        # Use spare space in the slot first. Only compress text if the
        # remaining width would otherwise truncate a number or its unit.
        if narrowed:
            needed=min(hit.width(),max(QFontMetricsF(primary).horizontalAdvance(value),
                                       QFontMetricsF(caption).horizontalAdvance(label))+1)
            if needed>room:
                p.translate(left,0);p.scale(room/needed,1);p.translate(-left,0)
                room=needed
        area=QRectF(left,hit.top(),room,hit.height())
        style='resource' if key in RESOURCE_READINGS else 'reading'
        draw_stacked_text(p,area,(label,value),(title,ink),style,fonts,overlays=overlays,caption_area=caption_area)
    finally:p.restore()


def paint_values(window,p,rows,x,mid,available,dense=False,widths=None,clip=None,overlays=None):
    cfg=window.service.cfg;bounds=[];gap=cell_gap(dense)
    side=badge_height(window)
    height=compact_text_height(cfg,content_size(window).height())
    fonts=readout_fonts(window.height(),dense)
    frame=None
    for index,row in enumerate(rows):
        key,label,value,meta=row
        width=min(widths[index] if widths else cell_width(row,dense,window),max(0,available))
        if width<26:break
        hit=QRectF(x,mid-height/2,width,height)
        if key in ('ai','music','weather'):
            hit=content_badge_rect(QRectF(x,mid-side/2,width,side),row,cfg)
            paint_content(window,p,hit,key,label,value,meta,overlays)
        else:
            if frame is None:frame=readout_frame(window,height)
            paint_readout(window,p,row,hit,frame,fonts,side,dense,overlays)
        if clip is not None:
            hit = hit.intersected(clip)
        if not hit.isEmpty():
            hit=window_rect(window,hit)
            bounds.append(hit)
            window.compact_shown.append(key)
            if key=='ai':
                window.compact_providers.append(meta['provider']['id'])
                if meta['reading'] is not None:window.compact_ai_hits.append((hit,meta['reading']))
            elif key=='music':
                window.compact_media=True
        x+=width+gap;available-=width+gap
    return bounds


def paint_status(window,p,row,x,width,mid):
    side=badge_height(window)
    rect=QRectF(x,mid-side/2,width,side)
    hit=window_rect(window,rect).intersected(QRectF(window.rect()))
    if hit.isEmpty():return
    scale=min(width,side)/20
    p.save()
    p.translate(rect.center())
    p.scale(scale,scale)
    draw_status_icon(p,row,content_colors(window,rect,window.colors))
    p.restore()
    window.status_bounds[row[0]]=hit


def draw_status_icon(p,row,colors):
    key,_,_,value=row
    center=QPointF()
    circle=QRectF(-10,-10,20,20)
    if key=='bluetooth':
        from bluetooth_gauge import draw_peripheral_rings
        draw_peripheral_rings(p,circle,value,not colors['light'],adapt=lambda ink:text_ink(ink,colors))
        return
    if key=='battery':
        from resource_system_view import battery_icon,battery_ink
        level,state=value
        ink=text_ink(battery_ink(level,state,colors['light'],colors['muted']),colors)
        track=ink if level==0 else None
        ring(p,circle.adjusted(1,1,-1,-1),level,ink,track,stroke=1.65)
        battery_icon(p,center,state,ink)
        return
    light=colors['light']
    if key=='connection':
        ink=('#006753' if light else '#70f3cc') if value else colors['muted']
        level=None
    elif key=='volume':
        ink=('#154cb1' if light else '#93d2ff') if value and not value[1] else colors['muted']
        level=value[0] if value and not value[1] else None
    else:
        ink=('#8c4909' if light else '#ffd26c') if value is not None else colors['muted']
        level=value
    ink=text_ink(ink,colors)
    ring(p,circle.adjusted(1,1,-1,-1),level,ink,colors['hover'],stroke=1.8)
    p.save();p.translate(center)
    p.setPen(QPen(QColor(ink),1.5,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    if key=='connection':
        p.drawArc(QRectF(-5.5,-4,11,8),43*16,94*16)
        p.drawArc(QRectF(-3.5,-1.5,7,5.5),43*16,94*16)
        p.drawPoint(QPointF(0,3))
        if value=='':p.drawLine(QPointF(-4,4),QPointF(4,-4))
    elif key=='volume':
        from capsule_indicators import draw_volume_speaker
        draw_volume_speaker(p,value,2.4)
    else:
        from capsule_indicators import draw_brightness_sun
        draw_brightness_sun(p,level,2.4)
    p.restore()


def paint_reminder_text(p,area,kind,label,ink,overlays,notice_font=None):
    # Test the visible title, not the width reserved for the longest weather
    # page. Codes, progress values, timers and percentages stay still.
    title=kind in INFO_REMINDERS or kind in ('quota_notice','focus_done','rest_done') or (kind=='water' and label=='喝水')
    align=Qt.AlignLeft if notice_font or kind=='agenda' else Qt.AlignCenter
    room=None if title and overlays is not None and overlays.motion else area.width()
    text(p,area,label,ink,align=align,font=notice_font or label_font(label,room),overlays=overlays if title else None,kind=kind)


def paint_badges(window,p,slots,right,mid,overlays=None):
    from resource_pomodoro_view import reminder_icon,reminder_ink
    c=window.colors;height=badge_height(window)
    for kind,label,width,_ in slots:
        rect=QRectF(right-width,mid-height/2,width,height)
        show_text=width>=(STACKED_MIN_WIDTH if kind=='almanac' else REMINDER_MIN_WIDTH)
        if not show_text:
            side=min(width,height)
            rect=QRectF(rect.center().x()-side/2,mid-side/2,side,side)
        level=window.service.low_battery() if kind=='battery' else None
        c=content_colors(window,rect,window.colors)
        weather=reminder_weather(window,kind,label)
        ink=reminder_ink(kind,c['light'],level,weather)
        fill=reminder_fill(ink,c,weather)
        chip(p,rect,ink,c,fill)
        c=on_badge(c,fill)
        ink=text_ink(reminder_ink(kind,c['light'],level,weather),c)
        if kind=='almanac' and show_text:
            size=min(14,rect.height())
            reminder_icon(p,QRectF(rect.x()+CONTENT_PADDING,mid-size/2,size,size),kind,ink)
            rows=almanac_badge_lines(window.service.cfg).get(label,(label,'今天'))
            paint_badge_lines(p,rect.adjusted(CONTENT_TEXT_LEFT,0,-CONTENT_PADDING,0),*rows,c['muted'],ink,overlays,kind)
        elif show_text:
            reminder_icon(p,QRectF(rect.left()+CONTENT_PADDING,mid-6.5,13,13),kind,ink,weather)
            area=rect.adjusted(REMINDER_TEXT_LEFT,1,-CONTENT_PADDING,-1)
            paint_reminder_text(p,area,kind,label,ink,overlays)
        else:
            size=min(13,rect.width())
            reminder_icon(p,QRectF(rect.center().x()-size/2,mid-size/2,size,size),kind,ink,weather)
        window.reminder_bounds.append(window_rect(window,rect));window.reminder_kinds.append(kind)
        right-=width+GAP
    return right


def paint_rolling_values(window,p,layout,rows,left,right,mid,scroll,overlays=None):
    previous, progress, direction = scroll
    previous = previous.left
    clip = QRectF(left,2,max(0,right-left),content_size(window).height()-4)
    distance = clip.height() * direction
    eased = progress * progress * (3 - 2 * progress)
    outgoing, incoming = mid - distance * eased, mid + distance * (1 - eased)
    dense = layout['dense']

    def draw(current, before, x, space, widths=None):
        if before == current:
            window.compact_bounds.extend(paint_values(window,p,current,x,mid,space,dense,widths,overlays=overlays))
        else:
            window.compact_bounds.extend(paint_values(window,p,before,x,outgoing,space,dense,widths,clip))
            window.compact_bounds.extend(paint_values(window,p,current,x,incoming,space,dense,widths,clip))

    p.save()
    p.setClipRect(clip,Qt.IntersectClip)
    try:
        for group, row, width in zip(layout['pinned_groups'], layout['pinned'], layout['pinned_widths']):
            draw((row,), (group[previous % len(group)],), left, width, (width,))
            left += width + layout['gap']
        pages = layout['pages']
        draw(rows, pages[previous % len(pages)][1], left, max(0,right-left))
    finally:
        p.restore()


def paint_compact_body(window,p,layout,scroll=None,overlays=None):
    size=content_size(window)
    cfg=window.service.cfg;c=window.colors;bridge=window.service.deck;mid=size.height()/2
    pages=layout['pages'];window.compact_pages=len(pages)
    window.compact_shown=[];window.compact_providers=[];window.compact_ai_hits=[];window.compact_media=False
    window.compact_bounds=[];window.reminder_bounds=[];window.reminder_kinds=[];window.status_bounds={}
    if bridge and bridge.alert_until>time.monotonic() and cfg['resource_quota_alert']:
        window.setAccessibleName(window.accessibleName().split('\n额度提示：')[0]+'\n额度提示：'+bridge.alert)
    if 'positions' in layout:
        from capsule_order_layout import paint_page
        paint_page(window,p,layout,scroll,overlays)
        return
    _,rows=pages[window.page_turns.left%len(pages)]
    right=size.width()-layout['margin'];left=layout['left_margin']+layout['face']+layout['face_gap']
    clock=layout['clock'];width=layout['clock_width']
    if clock:
        right-=width
        paint_clock(window,p,clock,right,width,mid,window.page_turns.right)
    right-=layout['runner_width']
    if layout['active_badges']:right=paint_badges(window,p,layout['active_badges'],right,mid,overlays)
    if layout['devices']:
        right-=sum(width+GAP for _,_,width,_ in layout['devices'])
        window.service.indicators.paint(p,layout['devices'],right,mid,c,overlays)
    if layout['mail_width']:
        right-=layout['mail_width']
        paint_mail_status(window,p,QRectF(right,0,layout['mail_width'],size.height()))
    for row in reversed(layout['status']):
        right-=layout['status_width']
        paint_status(window,p,row,right,layout['status_width'],mid)
    if layout['routine_badges']:right=paint_badges(window,p,layout['routine_badges'],right,mid,overlays)
    if scroll:
        if overlays is None:paint_rolling_values(window,p,layout,rows,left,right,mid,scroll)
        else:overlays.layers.append(('scroll',QRectF(left,2,max(0,right-left),size.height()-4),rows))
    else:
        core=layout['core'];window.compact_bounds+=paint_values(window,p,layout['pinned'],left,mid,core,layout['dense'],layout['pinned_widths'],overlays=overlays)
        left+=core+(layout['gap'] if core and rows else 0)
        window.compact_bounds+=paint_values(window,p,rows,left,mid,max(0,right-left),layout['dense'],overlays=overlays)


def paint_clock(window,p,clock,x,width,mid,turn=None):
    height = compact_text_height(window.service.cfg,content_size(window).height())
    rect=QRectF(x,mid-height/2,width,height)
    colors=content_colors(window,rect,window.colors)
    date_ink=text_ink('#274c91' if colors['light'] else '#b3e3ff',colors)
    draw_clock(p,rect,clock_rows(window,clock,turn),date_ink,colors['ink'])


def clock_rows(window, clock, turn=None):
    now = datetime.now()
    if turn is None:turn=clock_turn(plan(window,window.width()),window.page_turns)
    return lines_at(now,headers(window.service.cfg,'resource_clock_',clock,now.date()),clock[1],turn)


def draw_compact_layer(p,image):
    # Below one physical pixel per layout unit, nearest-neighbour sampling can
    # drop entire strokes. Only filter the stationary content, never the face.
    if image.devicePixelRatioF() > p.deviceTransform().m11()+1e-6:
        p.save()
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawPixmap(QPointF(),image)
        p.restore()
    else:
        p.drawPixmap(QPointF(),image)


def paint_compact(window,p,scroll=None,damage=None):
    """Keep one bounded layer of stationary labels, with live motion above it."""
    cached=getattr(window,'_compact_surface',None)
    plan_cache=getattr(window,'_compact_cache',None)
    if (cached and plan_cache and cached[0] is plan_cache[1] and not scroll and damage is not None
            and cached[0]['runner_width'] and window.service.runners.get('capsule')):
        from resource_runner import capsule_rect
        if capsule_rect(window).contains(damage.boundingRect()):
            # The runner has its own slot. Restore its background without advancing other animations.
            draw_compact_layer(p,cached[2])
            return
    layout=plan(window,window.width())
    scale=content_scale(window)
    size=content_size(window)
    dpr=window.devicePixelRatioF()
    # Qt 5 ignores raster device transforms below 1. For those small sizes
    # use two samples per output pixel with an exact 2:1 reduction.
    cache_dpr=dpr*scale
    if cache_dpr<1.:cache_dpr*=2
    stamp=clock_rows(window,layout['clock'],clock_turn(layout,window.page_turns)) if layout['clock'] else ()
    motion=window.service.cfg.get('motion_enabled',True)
    key=(window.size(),dpr,scale,window.font().key(),tuple(window.colors.items()),
         badge_height(window),stamp,motion,scroll[0] if scroll else None)
    if not cached or cached[0] is not layout or cached[1]!=key:
        overlays=CompactOverlays(motion)
        # A huge user-resized/DPI-scaled capsule should not retain a huge bitmap.
        if size.width()*size.height()*cache_dpr*cache_dpr>512*1024:
            window._compact_surface=None
            paint_compact_body(window,p,layout,scroll,overlays)
        else:
            image=QPixmap(ceil(size.width()*cache_dpr),ceil(size.height()*cache_dpr))
            image.setDevicePixelRatio(cache_dpr);image.fill(Qt.transparent)
            painter=QPainter(image);painter.setRenderHints(p.renderHints());painter.setFont(window.font())
            try:paint_compact_body(window,painter,layout,scroll,overlays)
            finally:painter.end()
            window._compact_surface=cached=(layout,key,image,overlays)
    else:overlays=cached[3]
    if window._compact_surface:
        draw_compact_layer(p,cached[2])
    if overlays.page_turn:
        overlays.page_turn.paint(window,p,layout['dense'],scroll)
    lines=overlays.lines
    for kind,area,*args in overlays.layers:
        if kind=='wave':paint_music_wave(window,p,area,*args)
        elif kind=='scroll':
            window.compact_bounds=[];window.compact_shown=[];window.compact_providers=[];window.compact_ai_hits=[];window.compact_media=False
            fixed=CompactOverlays(motion)
            paint_rolling_values(window,p,layout,args[0],area.left(),area.right(),size.height()/2,scroll,fixed)
            for _,wave,*params in fixed.layers:paint_music_wave(window,p,wave,*params)
            lines={**lines,**fixed.lines}
    window.paint_marquees(p,lines)
    if layout['face']:
        x = layout['positions']['face'].x if 'positions' in layout else layout['margin']
        window.liquid.paint_face(p,QPointF(x+layout['face']/2,size.height()/2),layout['face'])


def ball_details(window,limit,height=None,*,scale=None):
    height=content_size(window).height() if height is None else height
    scale=content_scale(window) if scale is None else scale
    from resource_options import ball_diameter
    diameter=min(height,round(ball_diameter(window.service.cfg)/scale))
    room=max(0,limit-diameter-(RUNNER_SLOT if window.service.cfg['resource_runner_enabled'] else 0))
    timers=[item for item in window.service.reminders() if item[0] in ('stopwatch','stopwatch_paused','alarm','alarm_due')]
    badges,left=badge_slots(window,timers,room,limit,priority=True)
    indicators=getattr(window.service,'indicators',None)
    cells=indicators.cells(left,height) if indicators else []
    return cells,badges,room-left+sum(width+GAP for _,_,width,_ in cells)


def paint_ball_meter(window,p,rect):
    """Three small bars in the dashboard palette when the face is disabled."""
    from resource_charts import metric_colors
    colors=content_colors(window,rect,window.colors)
    palette=metric_colors(window.service,colors['light'])
    center=rect.center()
    scale=min(1.,rect.width()/20,rect.height()/20)
    for x,key,height in ((-5,'cpu',7),(0,'gpu',14),(5,'memory',10)):
        ink=text_ink(palette[key],colors)
        p.setPen(QPen(QColor(ink),2.4*scale,Qt.SolidLine,Qt.RoundCap))
        start=center+QPointF(x,6)*scale
        p.drawLine(start,start-QPointF(0,height)*scale)


def paint_ball_quota(window,p,rect,reading):
    paint_quota_ring(p,rect,reading,content_colors(window,rect,window.colors))


def paint_ball_reminder(window,p,rect):
    badges=window.service.reminders()
    if not badges:return
    from resource_pomodoro_view import reminder_icon,reminder_ink
    kind,label=badges[0]
    level=window.service.low_battery() if kind=='battery' else None
    weather=reminder_weather(window,kind,label)
    colors=content_colors(window,rect,window.colors)
    ink=QColor(text_ink(reminder_ink(kind,colors['light'],level,weather),colors))
    p.setBrush(Qt.NoBrush);p.setPen(QPen(ink,2,Qt.SolidLine,Qt.RoundCap))
    p.drawArc(rect.adjusted(3.5,3.5,-3.5,-3.5),-9*16,77*16)
    if rect.width()>=36 or kind in ('mail_code','weather_notice'):
        if kind in ('mail_code','weather_notice'):
            size=min(13,max(8,rect.width()*.36))
            mark=QRectF(rect.right()-size-3,rect.top()+3,size,size)
        else:
            mark=QRectF(rect.center().x()+4,rect.top()+3,13,13)
        icon_bg=QColor('#eef6ff' if colors['light'] else '#152747')
        p.setPen(Qt.NoPen);p.setBrush(icon_bg);p.drawEllipse(mark)
        icon_ink=reminder_ink(kind,colors['light'],level,weather)
        reminder_icon(p,mark.adjusted(1.5,1.5,-1.5,-1.5),kind,icon_ink,weather)
        window.reminder_bounds.append(window_rect(window,mark));window.reminder_kinds.append(kind)


def paint_mail_status(window,p,rect):
    from resource_pomodoro_view import reminder_icon
    has_mail=bool(window.service.mail and window.service.mail.unseen)
    size=min(16,rect.width()-2,rect.height()-2)
    if size<=0:return
    center=rect.center()
    colors=content_colors(window,rect,window.colors)
    ink=text_ink('#1454c5' if colors['light'] else '#95d8ff',colors) if has_mail else colors['muted']
    reminder_icon(p,QRectF(center.x()-size/2,center.y()-size/2,size,size),'mail_new' if has_mail else 'mail',ink)
    window.status_bounds['mail']=window_rect(window,rect)
