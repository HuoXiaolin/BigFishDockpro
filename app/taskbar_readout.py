"""An independently enabled, two-line resource display in a verified taskbar gap."""
from ctypes import wintypes
from functools import lru_cache
from PyQt5.QtCore import Qt,QRect,QRectF,QPointF,QEvent,QTimer
from PyQt5.QtGui import QColor,QCursor,QFont,QFontMetrics,QPainter
from PyQt5.QtWidgets import QWidget,QApplication
from resource_taskbar import Placement
from ui_style import AlignedMenu
from resource_labels import readout_label
from resource_rate_text import draw_rate_line, fitted_text, rate_inks, rate_parts, ReadoutWidths
from resource_options import FAN_METRICS,SENSOR_UNITS,METRICS,MONITOR_DEVICES,TASK_COLUMN_NAMES,TASKBAR_LAYERS
from background_contrast import content_light, contrast
from taskbar_text import system_mode

HORIZONTAL_PARAMETER_WIDTH = 500
HORIZONTAL_PARAMETER_COLUMNS = 6


def parameter_pages(widths, span, gap, max_columns=HORIZONTAL_PARAMETER_COLUMNS):
    """Return (start, stop, used width) for each page of whole parameter columns."""
    pages=[]
    first=0
    used=0
    for index,width in enumerate(widths):
        if index>first and (index-first>=max_columns or used+gap+width>span):
            pages.append((first,index,used))
            first,used=index,0
        used+=min(width,span)+(gap if index>first else 0)
    if first<len(widths):pages.append((first,len(widths),used))
    return pages


@lru_cache(maxsize=256)
def readable_accent(shade, surface, light):
    if contrast(surface,shade)>=4.5:return shade
    hue,saturation,start,_=QColor(shade).getHslF()
    end=0. if light else 1.
    best='#000000' if light else '#ffffff'
    for _ in range(9):
        mid=(start+end)/2
        candidate=QColor.fromHslF(hue,saturation,mid).name()
        if contrast(surface,candidate)>=4.5:
            best,end=candidate,mid
        else:start=mid
    return best


@lru_cache(maxsize=512)
def light_readout_accent(shade, surface=(172,184,196)):
    """Pick a visible threshold hue for bare, translucent taskbar text."""
    hue, saturation, brightness, alpha = QColor(shade).getHsvF()
    if hue < 0:
        return readable_accent(shade,surface,True)
    saturation = min(1., saturation * 1.30 + .12)
    peak = QColor.fromHsvF(hue,saturation,1.).name()
    limit = QColor(readable_accent(peak,surface,True))
    direct = QColor.fromHsvF(hue,saturation,limit.valueF()*(.84+.16*brightness),alpha)
    if contrast(surface,'#000000')>=13 or direct.valueF()*direct.hsvSaturationF()>=.46:
        return direct.name()
    # A medium-blue wallpaper can force every dark ink almost to black. Keep
    # chroma in both alternatives, then compare them on the sampled wallpaper.
    blue_surface = surface[2] > surface[1] > surface[0] and surface[2]-surface[0]>72
    dark_hue = hue+.025 if blue_surface and .55<hue<.63 else hue
    dark_value = .53+.22*brightness if blue_surface and 0<hue<.085 else .43+.26*brightness
    dark = QColor.fromHsvF(dark_hue,saturation,dark_value,alpha).name()
    # Amber tends toward gold. On cyan, push mint toward leaf green so it
    # remains distinguishable from the blue in the taskbar itself.
    bright_hue = hue+.035 if .085 < hue < .16 else hue
    if blue_surface and .36<hue<.48:
        bright_hue -= .065
    bright = QColor.fromHsvF(bright_hue,saturation*(.94-.23*brightness),1.,alpha).name()
    return bright if contrast(surface,bright)>=.86*contrast(surface,dark) else dark


def transfer(value):
    if value>=2**20:return f'{value/2**20:.1f}M/s'
    if value>=1024:return f'{value/1024:.0f}K/s'
    return f'{value:.0f}B/s'


def field_gaps(cfg, metrics):
    from taskbar_media import spacing
    return spacing(cfg,2) + max(1,metrics.horizontalAdvance(' ')), 1


def columns(service,variants=None,turn=0):
    enabled=set(service.cfg['resource_task_metrics'])
    data=service.latest
    sensors=service.sensors.values if service.sensors else {}
    if variants is None:
        from taskbar_devices import alternatives
        variants=alternatives(service,transfer)
    def device_cell(key):
        rows=variants[key]
        return rows[turn%len(rows)]
    def cell(key):
        if key not in enabled:return None
        if key in variants:return device_cell(key)
        value='—';tip='';number=None
        label=readout_label(service.cfg,key)
        if key in SENSOR_UNITS:
            reading=sensors.get(key)
            if reading:
                tip=reading['source']
                if key=='cpu_temp' and reading['label']=='系统温区':
                    label=readout_label(service.cfg,'thermal_zone')
                    tip='系统温区 · '+tip
                from resource_status import sensor_text
                number=reading['value']
                value,source=sensor_text(key,reading,service.cfg,compact=True)
                if key=='gpu_memory':tip=source
                if value=='—' and service.cfg['resource_hide_unavailable']:return None
            elif key in FAN_METRICS or service.cfg['resource_hide_unavailable']:return None
        elif key=='fps':
            if service.fps:
                number=service.fps.value;tip=service.fps.name
                if number is not None:value=f'{number:.0f}'
        elif key=='memory':
            from resource_status import memory_text
            entry=data.get(key)
            value=memory_text(entry,service.cfg,percent_digits=1)
            if entry:number=entry[0]
        else:
            entry=data.get(key)
            if key in MONITOR_DEVICES:tip=service.monitor_scope(key)
            if entry is not None:
                number=entry
                value=f'{number:.0f}%'
        return (label,value,key,number,tip)
    groups = {
        'cpu_temp': [(cell('cpu_temp'),cell('cpu_power'))],
        'gpu_temp': [(cell('gpu_temp'),cell('gpu_power'))],
        'memory': [(cell('memory'),cell('fps'))],
        'network': [],'disk_io':[],
        'cpu': [(cell('cpu'),cell('gpu'))],
        'traffic': [],
        'sensors': [],
    }
    if 'network' in enabled:
        download, upload = data.get('network') or (None, None)
        scope = ' · ' + service.monitor_scope('network') if service.cfg['resource_network_device'] else ''
        groups['network'].append((
            device_cell('net_up') if 'net_up' in variants else (readout_label(service.cfg,'net_up'), transfer(upload) if upload is not None else '—', 'net_up', upload, '上传' + scope),
            device_cell('net_down') if 'net_down' in variants else (readout_label(service.cfg,'net_down'), transfer(download) if download is not None else '—', 'net_down', download, '下载' + scope),
        ))
    if enabled & {'disk_read','disk_write'}:
        cells=[]
        for key in ('disk_read','disk_write'):
            number=data.get(key)
            item=None
            if key in enabled:
                item=device_cell(key) if key in variants else (readout_label(service.cfg,key),transfer(number) if number is not None else '—',key,number,service.monitor_scope(key))
            cells.append(item)
        groups['disk_io'].append(tuple(cells))
    if 'traffic' in enabled:
        from resource_traffic import amount
        traffic=data.get('traffic',{})
        for period,label in [('day','日'),('month','月'),('year','年')]:
            v=traffic.get(period)
            groups['traffic'].append(tuple((readout_label(service.cfg,period)+arrow,amount(v[i]).replace(' ','') if v is not None else '—',
                                            'traffic',None,label+'流量'+('下载' if i==0 else '上传')) for i,arrow in ((1,'↑'),(0,'↓'))))
    from resource_fans import channels
    fans=channels(sensors,enabled,service.cfg.get('resource_fan_channel','all'),service.cfg)
    extras=[]
    for k in SENSOR_UNITS:
        if k in FAN_METRICS:
            if k in variants:extras.append(device_cell(k))
            else:extras.extend((name,f'{rpm:g}RPM',key,rpm,detail) for key,_,name,rpm,detail in fans if key==k)
        elif k not in ('cpu_temp','gpu_temp','cpu_power','gpu_power'):
            item=cell(k)
            if item:extras.append(item)
    if 'disk_activity' in enabled:extras.append(cell('disk_activity'))
    for i in range(0,len(extras),2):groups['sensors'].append(tuple((extras[i:i+2]+[None])[:2]))
    order = service.cfg.get('resource_task_order', TASK_COLUMN_NAMES)
    return [pair for key in order for pair in groups[key] if any(pair)]


class TaskbarReadout(QWidget):
    def __init__(self,service):
        super().__init__(None,Qt.Tool|Qt.FramelessWindowHint|Qt.NoDropShadowWindowHint|Qt.WindowDoesNotAcceptFocus)
        self.setProperty('clickThroughKey','taskbar')
        self.service=service;self.placement=Placement(self);self.press=None;self.page=0;self.page_count=1;self.cells=[]
        self.device_turn=0
        self.device_variants={}
        self.system_mode=system_mode()
        self.rotation=QTimer(self)
        self.rotation.timeout.connect(self.advance_readout)
        self.surface_rgb=None
        self.surface_bar=None
        self.palette_config=None
        self.placement.shell_timer.timeout.connect(self.refresh_surface)
        self.media_actions={};self.media_bounds=[];self.text_bounds=[];self.wanted=288;self.press_media=None
        self.native_layer = None
        self.readout_popup = None
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_TranslucentBackground);self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle('任务栏监控 · 大肥鱼Dock');self.setAccessibleName('任务栏监控')

    def reposition(self):
        slot=self.placement.visible_slot()
        if slot is None:self.hide();return
        moved=self.geometry()!=slot
        if moved:self.setGeometry(slot)
        was_visible = self.isVisible()
        self.show()
        if not was_visible:self.sync_rotation()
        policy=self.service.runtime.click_policy
        if self.service.runtime.dock.preview:
            policy.apply(self)
            return
        hwnd=self.placement.target['hwnd']
        win = int(self.winId())
        layer = self.service.cfg['resource_taskbar_layer']
        state = (win, hwnd, layer)
        if not was_visible or self.native_layer != state:
            from taskbar_input import place_layer
            from platform_services import fullscreen_window
            if place_layer(win, hwnd, layer, cover=fullscreen_window() if layer=='top' else None):
                self.native_layer = state
        else:
            self.restore_input_layer()
        policy.apply(self)
        if moved or not was_visible:self.refresh_surface()

    def restore_input_layer(self, cover=None):
        if (not self.isVisible() or self.placement.visible_slot() is None
                or self.service.runtime.dock.preview):
            return
        from taskbar_input import place_layer, restore_input_layer
        win, hwnd = int(self.winId()), self.placement.target['hwnd']
        if self.service.cfg['resource_taskbar_layer'] == 'bottom':
            place_layer(win, hwnd, 'bottom')
        else:
            from platform_services import fullscreen_window
            restore_input_layer(win, hwnd, cover=fullscreen_window() if cover is None else cover,
                                transparent=self.testAttribute(Qt.WA_TransparentForMouseEvents))

    def placement_changed(self):
        self.reposition();self.service.sync()

    def monitoring(self):
        return self.isVisible() or self.placement.has_verified_slot()

    def music_requested(self):
        cfg=self.service.cfg
        # Demand must survive a size transition; layout decides what fits.
        # Otherwise enlarging a tiny strip clears the track before it can grow.
        return cfg['resource_task_music'] and bool(cfg['resource_task_media_parts']) and self.monitoring() and not self.vertical()
    def vertical(self):
        rect=self.placement.target['rect'] if self.placement.target else self.rect()
        return rect.height()>rect.width()

    def edge_padding(self):
        from taskbar_media import spacing
        return spacing(self.service.cfg, 4 if self.vertical() else 2)

    def preferred_width(self,cells=None):
        import math
        from taskbar_media import natural_width,scale,spacing
        bridge=self.service.deck;cfg=self.service.cfg
        font,single=self.readout_font();fm=QFontMetrics(font)
        if cells is None:cells=columns(self.service,self.device_variants,self.device_turn)
        pairs=[(item,None) for pair in cells for item in pair if item] if single else cells
        label_gap,unit_gap=field_gaps(cfg,fm)
        widths=[fields.total(label_gap,unit_gap) for fields in self.column_widths(pairs,fm)]
        column_gap=spacing(cfg,4)
        if self.vertical():
            metrics=min(420,sum(widths)+column_gap*max(0,len(widths)-1))
        else:
            pages=parameter_pages(widths,HORIZONTAL_PARAMETER_WIDTH,column_gap)
            metrics=max((used for _,_,used in pages),default=0)
        music=natural_width(cfg['resource_task_media_parts'],scale(cfg)) if cfg['resource_task_music'] and bridge and bridge.media.get('track') else 0
        minimum=round((136 if cfg['resource_task_music'] and cfg['resource_task_media_parts'] and cells else 32)*scale(cfg))
        return max(minimum,math.ceil((2*self.edge_padding()+metrics+music+(spacing(cfg,6) if metrics and music else 0))/2)*2)
    def readout_font(self):
        font=QFont(self.font());font.setWeight(QFont.DemiBold);font.setPixelSize(self.service.cfg.get('resource_task_font',11))
        while font.pixelSize()>2 and QFontMetrics(font).height()>(self.height()//4 if self.vertical() else self.height()):font.setPixelSize(font.pixelSize()-1)
        return font,not self.vertical() and 2*QFontMetrics(font).height()>self.height()-4
    def column_widths(self,pairs,fm):
        from taskbar_media import spacing
        # A small per-column high-water mark avoids movement on every numeric tick.
        signature=(tuple(self.service.cfg['resource_task_metrics']),fm.fontDpi(),fm.height(),self.service.cfg['resource_task_font'],
                   tuple(self.service.cfg.get('resource_readout_labels',{}).items()),
                   self.service.cfg.get('resource_memory_format','percent'),self.service.cfg.get('resource_gpu_memory_format','used'))
        if signature!=getattr(self,'width_signature',None):self.width_signature=signature;self.widths={}
        result=[]
        for pair in pairs:
            key=tuple(item[2] if len(self.device_variants.get(item[2],()))>1 else item[0] for item in pair if item)
            name_width,number_width,unit_width=self.widths.get(key,(0,0,0))
            for item in pair:
                if not item:continue
                for label,value,metric,_,_ in self.device_variants.get(item[2],(item,)):
                    if metric in ('net_up','net_down'):
                        value=rate_parts(value)[0];unit_width=fm.horizontalAdvance('MB/s')
                    name_width=max(name_width,fm.horizontalAdvance(label))
                    number_width=max(number_width,fm.horizontalAdvance(value))
            self.widths[key]=ReadoutWidths(name_width,number_width,unit_width)
            result.append(self.widths[key])
        return result
    def shows_wave(self):
        from taskbar_media import layout
        return any(key=='wave' for key,_ in layout(self)['items'])

    def refresh(self):
        if not self.isVisible():return
        cfg=self.service.cfg
        palette=tuple(cfg.get(key) for key in ('resource_task_content_mode','adaptive_text_material','taskbar_mode','taskbar_color','taskbar_opacity'))
        if palette!=self.palette_config:
            self.palette_config=palette
            self.surface_bar=None
            self.refresh_surface()
        from taskbar_devices import alternatives
        self.device_variants=alternatives(self.service,transfer)
        self.cells=columns(self.service,self.device_variants,self.device_turn)
        self.sync_rotation()
        self.update_description()
        wanted=self.preferred_width(self.cells)
        if wanted!=self.wanted:self.wanted=wanted;self.placement.schedule_check()
        if self.service.deck:self.service.deck.configure()
        self.update()

    def update_description(self):
        lines=[]
        for pair in self.cells:
            for item in pair:
                if item:
                    label,value,key,_,tip=item
                    if key in ('net_up','net_down'):
                        value=' '.join(part for part in rate_parts(value) if part)
                    lines.append(f'{label}  {value}'+(' · '+tip if tip else ''))
        info='\n'.join(lines)
        self.setAccessibleDescription(info)
        if self.toolTip()!=info:
            self.setToolTip(info)
            if self.readout_popup and self.readout_popup.isVisible():self.show_readout()

    def sync_rotation(self):
        cfg=self.service.cfg
        rotating=self.isVisible() and any(len(rows)>1 for rows in self.device_variants.values())
        period=cfg.get('resource_task_rotate_interval',6)*1000
        if rotating:
            if not self.rotation.isActive() or self.rotation.interval()!=period:self.rotation.start(period)
        else:self.rotation.stop()

    def advance_readout(self):
        if self.placement.fullscreen or self.underMouse() or self.press is not None or not self.rotation.isActive():return
        self.device_turn+=1
        self.cells=columns(self.service,self.device_variants,self.device_turn)
        self.update_description()
        self.update()

    def show_readout(self):
        point=QCursor.pos()
        if (self.isVisible() and self.toolTip() and self.rect().contains(self.mapFromGlobal(point))
                and not self.testAttribute(Qt.WA_TransparentForMouseEvents) and not QApplication.activePopupWidget()):
            if self.readout_popup is None:
                from tray_readout import ReadoutPopup
                self.readout_popup=ReadoutPopup(self)
            self.readout_popup.present(self.toolTip(),point)
        elif self.readout_popup:
            self.readout_popup.hide()

    def event(self,event):
        if event.type()==QEvent.Hide and hasattr(self,'rotation'):self.rotation.stop()
        if event.type()==QEvent.ToolTip:
            self.show_readout()
            return True
        if event.type() in (QEvent.Leave,QEvent.Hide,QEvent.MouseButtonPress,QEvent.Move,QEvent.ContextMenu):
            popup=getattr(self,'readout_popup',None)
            if popup:popup.hide()
        return super().event(event)

    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHints(QPainter.TextAntialiasing|QPainter.Antialiasing)
        p.fillRect(self.rect(),QColor(0,0,0,1))
        vertical=self.vertical()
        font,single=self.readout_font()
        p.setFont(font);fm=QFontMetrics(font)
        self.effective_font=font.pixelSize();self.single_line=single
        cfg=self.service.cfg
        mode=cfg.get('resource_task_content_mode','auto')
        surface=self.surface_rgb if mode=='auto' else None
        dock=self.service.runtime.dock
        app_light=dock.base_theme_colors(dock.cfg.get('theme','auto'))['light'] if mode=='app' else False
        light=content_light(mode,surface,app_light,self.system_mode!=0,dark_ink='#000000')
        ink=QColor('#000000' if light else '#ffffff')
        self.foreground_ink=ink.name()
        from resource_status import transfer_inks,value_shade
        colored=cfg.get('resource_task_threshold',False)
        from taskbar_media import layout,paint,spacing
        pad=self.edge_padding();gap=spacing(cfg,4);media_gap=spacing(cfg,6)
        media=layout(self);media_width=media['width'];self.media_actions={};self.media_bounds=[];self.text_bounds=[];self.media_parts_shown=[]
        if media['active']:paint(self,p,QRectF(pad,3,media_width,self.height()-4),ink,media);p.setFont(font)
        area=QRectF(pad+media_width+(media_gap if media_width else 0),0,max(1,self.width()-media_width-2*pad-(media_gap if media_width else 0)),self.height())
        if not self.cells:
            if not media['active']:p.setPen(ink);p.drawText(self.rect(),Qt.AlignCenter,'—')
            self.page_count=1;return
        pairs=[(item,None) for pair in self.cells for item in pair if item] if single else self.cells
        widths=self.column_widths(pairs,fm)
        span=area.width() if vertical else min(area.width(),HORIZONTAL_PARAMETER_WIDTH)
        label_gap,unit_gap=field_gaps(cfg,fm)
        sizes=[fields.total(label_gap,unit_gap) for fields in widths]
        pages=parameter_pages(sizes,span,gap,1 if vertical else HORIZONTAL_PARAMETER_COLUMNS)
        self.page_count=len(pages);self.page%=self.page_count
        start,stop,_=pages[self.page]
        page=[(pairs[i],min(sizes[i],span),widths[i]) for i in range(start,stop)]
        x=area.left();line=fm.height()
        # Center visible glyphs, rather than the font's leading/descent padding.
        glyphs=[fm.tightBoundingRect(item[0]+' '+item[1]) for pair,_,_ in page for item in pair if item]
        glyph_top=min(r.top() for r in glyphs);glyph_bottom=max(r.bottom() for r in glyphs)
        rows=[row for pair,_,_ in page for row,item in enumerate(pair) if item]
        block_height=glyph_bottom-glyph_top+1+(max(rows)-min(rows))*line
        baseline=(self.height()-block_height)/2-glyph_top-min(rows)*line
        if not vertical and block_height + 2 <= self.height():
            baseline += 1
        muted=QColor(ink);muted.setAlpha(166)
        adapt=light_readout_accent if light else None
        if surface is not None:
            from clock_legibility import blend
            muted=QColor(readable_accent(blend(QColor(*surface),ink,.65).name(),surface,light))
            if light:
                adapt=lambda shade:light_readout_accent(shade,surface)
            else:
                adapt=lambda shade:readable_accent(shade,surface,False)
        for pair,w,fields in page:
            if fields.unit:
                # Recover one digit of old peak width while keeping this column and both units aligned.
                live_width=max(fm.horizontalAdvance(rate_parts(item[1])[0]) for item in pair if item)
                fields=fields._replace(number=max(live_width,fields.number-fm.horizontalAdvance('0')))
            value_x,_=fields.offsets(w,label_gap,unit_gap)
            for row,item in enumerate(pair):
                if not item:continue
                label,value,key,number,_=item
                if key in ('net_up','net_down'):
                    inks=rate_inks(self.service,key,number,light,ink,muted,colored,adapt)
                    if vertical:
                        h=max(1,self.height()//2);y=row*h
                        number_text,unit=rate_parts(value)
                        for i,(part,part_ink) in enumerate(zip((label,number_text,unit),inks)):
                            p.setPen(QColor(part_ink));p.drawText(QRect(pad,y+i*h//3,self.width()-pad,h//3),
                                Qt.AlignLeft|Qt.AlignVCenter,fm.elidedText(part,Qt.ElideRight,self.width()-pad))
                    else:
                        y=baseline+row*line
                        p.save();p.setClipRect(QRectF(x,0,w,self.height()))
                        draw_rate_line(p,x,y,w,label,value,inks,fields,label_gap,unit_gap);p.restore()
                        self.text_bounds.append(QRectF(x,y+glyph_top,w,glyph_bottom-glyph_top+1))
                    continue
                color=ink
                if colored:
                    if key in ('fps','traffic') and value!='—':
                        shade=transfer_inks(self.service,'net_down',0,light,use_thresholds=False)[0]
                    else:
                        shade=value_shade(self.service,key,number,light)
                    if shade:color=QColor(adapt(shade) if adapt else shade)
                if vertical:
                    h=max(1,self.height()//2);y=row*h
                    text_align=Qt.AlignLeft|Qt.AlignVCenter
                    p.setPen(ink);p.drawText(QRect(pad,y,self.width()-pad,h//2),text_align,fm.elidedText(label,Qt.ElideRight,self.width()-pad))
                    p.setPen(color);p.drawText(QRect(pad,y+h//2,self.width()-pad,h//2),text_align,fm.elidedText(value,Qt.ElideRight,self.width()-pad))
                else:
                    y=baseline+row*line
                    p.save();p.setClipRect(QRectF(x,0,w,self.height()))
                    p.setPen(ink);p.drawText(QPointF(x,y),fitted_text(fm,label,value_x-label_gap))
                    p.setPen(color);p.drawText(QPointF(x+value_x,y),fitted_text(fm,value,w-value_x));p.restore()
                    self.text_bounds.append(QRectF(x,y+glyph_top,w,glyph_bottom-glyph_top+1))
            x+=w+gap

    def sync_style(self):
        self.system_mode=system_mode()
        self.palette_config=None
        self.refresh()

    def refresh_surface(self):
        bar=self.placement.slot_bar
        if (self.service.cfg.get('resource_task_content_mode','auto')!='auto'
                or not self.isVisible() or not bar or self.service.runtime.dock.preview):
            return
        from taskbar_surface import readout_surface
        try:
            sample=readout_surface(self,bar)
        except (OSError,ValueError,RuntimeError):
            sample=None
        slot=(bar['hwnd'],self.geometry().getRect())
        if (sample is not None or self.surface_bar!=slot) and sample!=self.surface_rgb:
            self.surface_rgb=sample
            self.update()
        self.surface_bar=slot

    def nativeEvent(self,event_type,message):
        if event_type in (b'windows_generic_MSG',b'windows_dispatcher_MSG'):
            msg=wintypes.MSG.from_address(int(message))
            if msg.message==0x0021:return True,3  # MA_NOACTIVATE: preserve the first click.
            if msg.message==0x0084:return True,-1 if self.testAttribute(Qt.WA_TransparentForMouseEvents) else 1
            if msg.message in (0x001a,0x031a,0x0320):self.sync_style()
        return super().nativeEvent(event_type,message)

    def wheelEvent(self,event):
        if not event.angleDelta().y():event.ignore();return
        self.page=(self.page+(-1 if event.angleDelta().y()>0 else 1))%max(1,self.page_count);self.update();event.accept()
    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton:
            self.press=event.globalPos();self.press_media=None
            bridge=self.service.deck;track=(bridge.media.get('track') or {}) if bridge else {}
            for op,rect in self.media_actions.items():
                if rect.contains(event.pos()):self.press_media=(op,QRectF(rect),track.get('id'));break
            event.accept()
    def mouseMoveEvent(self,event):
        self.setCursor(Qt.PointingHandCursor if any(rect.contains(event.pos()) for rect in self.media_actions.values()) else Qt.ArrowCursor)
        event.accept()
    def mouseReleaseEvent(self,event):
        if event.button()!=Qt.LeftButton or self.press is None:return
        distance=(event.globalPos()-self.press).manhattanLength();self.press=None;pressed,self.press_media=self.press_media,None
        try:
            if pressed:
                op,rect,identity=pressed
                if rect.contains(event.pos()) and self.service.deck:
                    args=dict(op=op)
                    if identity:args['id']=identity
                    if op=='seek':args['fraction']=max(0,min(1,(event.x()-rect.left())/max(1,rect.width())))
                    self.service.deck.send(**args)
            elif distance<QApplication.startDragDistance():self.page=(self.page+1)%max(1,self.page_count);self.update()
        finally:self.placement.resume()
        event.accept()
    def contextMenuEvent(self,event):
        from ui_style import menu_group,menu_heading
        menu=AlignedMenu(self);menu_heading(menu,'任务栏监控');menu.addAction('监控设置…',lambda:self.service.settings(page=1))
        from settings_menu import add_quick_menu, change
        add_quick_menu(menu, self.service.runtime, 'taskbar')
        menu.addSeparator()
        window=menu_group(menu,'位置与交互','position')
        alignment=window.addMenu('任务栏位置')
        for key,title in [('left','靠左'),('center','居中'),('right','靠右')]:
            action=alignment.addAction(title);action.setCheckable(True);action.setChecked(self.service.cfg['resource_taskbar_position']==key)
            action.triggered.connect(lambda checked,key=key:self.service.set_options(resource_taskbar_position=key))
        layers=window.addMenu('显示层级')
        for key,title in TASKBAR_LAYERS.items():
            action=layers.addAction(title);action.setCheckable(True);action.setChecked(self.service.cfg['resource_taskbar_layer']==key)
            action.triggered.connect(lambda checked,key=key:self.service.set_options(resource_taskbar_layer=key))
        from component_passthrough import component_actions
        component_actions(window.addMenu('鼠标穿透'),self.service.runtime,'taskbar')
        colors=menu.addAction('文字阈值变色');colors.setCheckable(True);colors.setChecked(self.service.cfg.get('resource_task_threshold',False))
        colors.triggered.connect(lambda on:change(self.service.runtime, 'resource_task_threshold', on))
        media=menu_group(menu,'音乐显示','wave')
        music=media.addAction('显示任务栏音乐');music.setCheckable(True);music.setChecked(self.service.cfg['resource_task_music'])
        music.triggered.connect(lambda on:change(self.service.runtime, 'resource_task_music', on))
        colorful=media.addAction('音乐多彩样式');colorful.setCheckable(True);colorful.setChecked(self.service.cfg.get('resource_task_music_colorful',False))
        colorful.triggered.connect(lambda on:self.service.set_options(resource_task_music_colorful=on))
        from resource_options import TASK_MEDIA_PARTS
        parts=media.addMenu('音乐组件')
        for key,title in TASK_MEDIA_PARTS.items():
            action=parts.addAction(title);action.setCheckable(True);action.setChecked(key in self.service.cfg['resource_task_media_parts'])
            action.triggered.connect(lambda on,key=key:self.set_media_part(key,on))
        menu.addSeparator()
        menu.addAction('移到桌面',lambda:self.service.return_from_taskbar(None))
        menu.addAction('关闭任务栏监控',lambda:change(self.service.runtime, 'resource_taskbar', False))
        try:menu.exec_(event.globalPos())
        finally:menu.deleteLater()
    def set_media_part(self,key,on):
        from resource_options import TASK_MEDIA_PARTS
        selected=set(self.service.cfg['resource_task_media_parts'])
        if on:selected.add(key)
        else:selected.discard(key)
        self.service.set_options(resource_task_media_parts=[part for part in TASK_MEDIA_PARTS if part in selected])
    def dispose(self):
        self.placement.close();self.hide();self.deleteLater()
