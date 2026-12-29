"""Movable monitor panel. Compact and expanded states share one header-centre anchor."""
from datetime import date
from html import escape
from math import ceil
import time
from PyQt5.QtCore import Qt,QDateTime,QTime,QEvent,QRect,QRectF,QPoint,QPointF,QSize,QTimer
from PyQt5.QtGui import QColor,QPainter,QPainterPath,QLinearGradient,QPen,QFont,QFontMetrics,QCursor,QPixmap,QPalette,QRegion
from PyQt5.QtWidgets import (QWidget,QLabel,QToolButton,QFrame,QScrollArea,
    QVBoxLayout,QHBoxLayout,QGridLayout,QFormLayout,QLayout,QApplication,QSizePolicy,QToolTip)
from ui_style import AlignedMenu
from screen_layout import screen_records,valid_record,capture,project
from resource_options import (COMPACT_STATUS,DESKTOP_COMPONENTS,FAN_METRICS,HALO_SPEEDS,METRICS,MONITOR_DEVICES,OPEN_PAGES,RUNNER_SLOT,SENSOR_UNITS,
                              background,ball_diameter,component_available,component_location,page_columns)
from flash_view import palette_for,icon
from resource_labels import readout_label


from resource_charts import DashboardCard,MetricDisplay,SensorColumns,rate,metric_colors,sync_card_controls
from capsule_glass import CapsuleGlass
from liquid_glass import GLASS_MATERIALS
from capsule_visuals import accent, ui_family, ui_font
from capsule_scale import content_scale, content_size, window_rect
from compact_text import CompactOverlays, marquee_frame
from capsule_order import PageTurns, ZONES, automatic_step
from resource_options import RESOURCE_READINGS, ZONE_ROTATION_KEYS, almanac_categories
from desktop_edge_reveal import popup_blocks_folding
from fold_transition import Foldable
from window_backdrop import component_backdrop, uses_wallpaper


COMPACT_PAGES={**dict.fromkeys(COMPACT_STATUS,'resources'),'weather':'weather','music':'music','ai':'ai','mail':'mail'}
COMPACT_FRAME_MS = 16
COMPACT_SCROLL_SECONDS = .24


class CompactReadoutTimer(QTimer):
    """Count time spent on screen across separate visits to a narrow capsule page."""
    def __init__(self, parent):
        super().__init__(parent)
        self.period = 0
        self.remaining = 0
        self.timeout.connect(self.restore_period)

    def sync(self, period, visible):
        if self.period != period:
            self.stop()
            self.period = self.remaining = period
        if visible and not self.isActive():
            self.start(self.remaining)
        elif not visible and self.isActive():
            self.remaining = max(1,self.remainingTime())
            self.stop()

    def restore_period(self):
        self.remaining = self.period
        if self.isActive() and self.interval()!=self.period:
            self.start(self.period)


def display_values(service,compact=None):
    cfg=service.cfg;data=service.latest;rows=[]
    compact=service.compact if compact is None else compact
    from resource_fans import channels
    fan_keys=[k for k in FAN_METRICS if cfg['resource_'+k] and (not compact or k in cfg['resource_compact_metrics'])]
    fans=channels(service.sensors.values if service.sensors else {},fan_keys,cfg.get('resource_fan_channel','all'),cfg if compact else None)
    for key in ('cpu','memory','network','gpu','disk_activity','disk_read','disk_write','fps',*SENSOR_UNITS):
        if not cfg['resource_'+key]:continue
        if compact and key not in cfg['resource_compact_metrics']:continue
        label=METRICS[key]
        if compact:label='NET' if key=='network' else readout_label(cfg,key)
        value=data.get(key);tip='';display='—'
        if key in ('cpu','gpu','disk_activity') and value is not None:display=f'{value:.0f}%'
        elif key in ('disk_read','disk_write') and value is not None:display=rate(value)
        elif key=='memory' and value:
            from resource_status import memory_capacity,memory_text
            display=memory_text(value,cfg)
            tip=f'{value[1]/2**30:.1f} / {memory_capacity(value[2])}'
        elif key=='network' and value:
            up,down=(readout_label(cfg,'net_up'),readout_label(cfg,'net_down')) if compact else ('上传','下载')
            display=f'{up} {rate(value[1])}   {down} {rate(value[0])}'
        elif key=='fps' and service.fps:
            display='—' if service.fps.value is None else f'{service.fps.value:.0f}';tip=service.fps.name
        elif key in SENSOR_UNITS:
            if key in FAN_METRICS:
                rows.extend((k,name,f'{rpm:g} RPM',detail) for k,_,name,rpm,detail in fans if k==key)
                continue
            reading=service.sensors.values.get(key) if service.sensors else None
            if reading:
                if key=='cpu_temp' and reading['label']=='系统温区':label=readout_label(cfg,'thermal_zone') if compact else '系统温区'
                from resource_status import sensor_text
                display,source=sensor_text(key,reading,cfg)
                if display=='—' and cfg['resource_hide_unavailable']:continue
                tip=' · '.join(dict.fromkeys((reading['label'],source)))
            else:
                if key in FAN_METRICS or cfg['resource_hide_unavailable']:continue
                tip='当前传感器未提供读数'
        if key in MONITOR_DEVICES:tip=service.monitor_scope(key)
        rows.append((key,label,display,tip))
    return rows


class BatteryRows(QWidget):
    name_x=46
    gap=7

    def __init__(self,window):
        super().__init__()
        self.owner_window=window
        self.legend=[]
        self.status=''
        self.setFixedHeight(17)

    def refresh(self,rows,status):
        if rows==self.legend and status==self.status:return
        self.legend=rows;self.status=status
        height=17*max(1,len(self.legend))
        if self.height()!=height:self.setFixedHeight(height)
        summary='\n'.join(f"{self.source_name(row)} · {row['name']} · {row['display_value']}" for row in rows) or status
        self.setToolTip('<qt>'+escape(summary).replace('\n','<br>')+'</qt>')
        self.setAccessibleName(summary);self.update()

    @staticmethod
    def source_name(row):
        return '2.4G' if row['source']=='2.4g' else '蓝牙'

    def paintEvent(self,event):
        from bluetooth_gauge import draw_peripheral_rings,ring_ink
        from resource_status import BATTERY_WARNING_LEVEL
        p=QPainter(self);p.setRenderHints(QPainter.Antialiasing|QPainter.TextAntialiasing)
        c=self.owner_window.colors
        font=ui_font(11);p.setFont(font)
        if not self.legend:
            p.setPen(QColor(c['muted']));width=max(1,self.width())
            p.drawText(QRect(0,0,width,17),Qt.AlignVCenter,p.fontMetrics().elidedText(self.status,Qt.ElideRight,width))
            return
        metrics=p.fontMetrics();value_font=QFont(font);value_font.setWeight(QFont.DemiBold)
        name_x=self.name_x;gap=self.gap
        numbers=QFontMetrics(value_font)
        readings=[row['display_value'] for row in self.legend]
        available=max(2,self.width()-name_x-gap-2)
        value_width=min(max(numbers.horizontalAdvance(value) for value in readings)+2,max(1,available-20))
        name_width=max(1,min(112,available-value_width,
                             max(metrics.horizontalAdvance(row['name']) for row in self.legend)))
        value_x=name_x+name_width+gap
        for i,(row,value) in enumerate(zip(self.legend,readings)):
            y=17*i
            p.setPen(QColor(c['muted']));p.setFont(font)
            p.drawText(QRect(0,y,27,17),Qt.AlignVCenter,self.source_name(row))
            draw_peripheral_rings(p,QRectF(28,y+1,14,14),[row],not c['light'])
            p.setPen(QColor(c['ink']));p.setFont(font)
            p.drawText(QRect(name_x,y,name_width+1,17),Qt.AlignVCenter,metrics.elidedText(row['name'],Qt.ElideRight,name_width+1))
            low=row['level'] is not None and row['level']<BATTERY_WARNING_LEVEL
            tinted=low or row.get('state')=='charging' or row.get('stale')
            p.setPen(QColor(ring_ink(row,c['light']) if tinted else c['ink']))
            p.setFont(value_font);p.drawText(QRect(value_x,y,value_width,17),Qt.AlignRight|Qt.AlignVCenter,numbers.elidedText(value,Qt.ElideRight,value_width))


class CapsuleTab(QToolButton):
    def __init__(self,owner,key,title,parent):
        super().__init__(parent)
        self.owner=owner
        self.key=key
        self.drag_start=None
        self.dragging=False
        self.setText(title)
        self.setAccessibleName(title)
        self.setToolTip(title+' · 拖动排序，拖出胶囊后独立显示')
        self.setCursor(Qt.PointingHandCursor)
        self.setCheckable(True)
        self.setFocusPolicy(Qt.StrongFocus)

    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton:
            self.drag_start=event.globalPos()
        super().mousePressEvent(event)

    def mouseMoveEvent(self,event):
        if self.drag_start is not None and not (event.buttons() & Qt.LeftButton):
            self.cancel_drag()
            return
        if self.drag_start is not None and (self.dragging or (event.globalPos()-self.drag_start).manhattanLength()>=QApplication.startDragDistance()):
            if not self.dragging:
                self.dragging=True
                self.setDown(False)
                self.setCursor(Qt.ClosedHandCursor)
            self.owner.preview_tab_drop(self.key,event.globalPos())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self,event):
        if event.button()==Qt.LeftButton and self.drag_start is not None:
            moved=self.dragging or (event.globalPos()-self.drag_start).manhattanLength()>=QApplication.startDragDistance()
            if moved:
                self.cancel_drag()
                self.owner.finish_tab_drop(self.key,event.globalPos())
                event.accept()
                return
            self.drag_start=None
        super().mouseReleaseEvent(event)

    def cancel_drag(self):
        self.drag_start=None
        self.setDown(False)
        if self.dragging:
            self.dragging=False
            self.setCursor(Qt.PointingHandCursor)
            self.owner.clear_tab_drop()

    def event(self,event):
        if event.type() in (QEvent.Hide,QEvent.UngrabMouse) and getattr(self,'drag_start',None) is not None:
            self.cancel_drag()
        return super().event(event)

    def keyPressEvent(self,event):
        if event.key()==Qt.Key_Escape and self.dragging:
            self.cancel_drag()
            event.accept()
        else:super().keyPressEvent(event)

    def paintEvent(self,event):
        colors=self.owner.colors
        if not colors:return
        from compact_colors import widget_colors
        colors=widget_colors(self.owner,self)
        painter=QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing|QPainter.TextAntialiasing)
        selected=self.isChecked()
        scale=content_scale(self.owner)
        area=QRectF(self.rect())
        ink=QColor(colors['ink'])
        if not selected and not self.hasFocus():ink.setAlpha(255 if self.underMouse() else 211)
        painter.setFont(ui_font(round(12*scale),QFont.DemiBold if selected else QFont.Normal))
        painter.setPen(ink)
        painter.drawText(area.adjusted(0,0,0,-scale),Qt.AlignCenter,self.text())
        if selected or self.hasFocus() or self.underMouse():
            # Leave the glass continuous across the header, even when tabs scroll.
            half=(7 if selected else 5)*scale
            if not selected:ink.setAlpha(174 if self.hasFocus() else 88)
            y=area.bottom()-1.5*scale
            painter.setPen(QPen(ink,1.8*scale if selected else 1.3*scale,Qt.SolidLine,Qt.RoundCap))
            painter.drawLine(QPointF(area.center().x()-half,y),QPointF(area.center().x()+half,y))


class ResourceContentHost(QWidget):
    """Shared page surface and hardware dashboard for the capsule and desktop cards."""
    battery_page_size=3

    def __init__(self,service,hardware=True):
        super().__init__(None,Qt.Tool|Qt.FramelessWindowHint|Qt.NoDropShadowWindowHint)
        self.service=service
        self.rank_by='cpu'
        self.rank_labels=[]
        self.rank_icons={}
        self.dashboard=None
        self.battery_page=0
        self.colors={}
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.detail=QWidget(self)
        self.detail.setFont(ui_font(12))
        layout=QVBoxLayout(self.detail)
        layout.setContentsMargins(12,0,12,10)
        layout.setSpacing(2)
        if hardware:
            from resource_pages import CapsuleScrollArea
            self.scroll=CapsuleScrollArea()
            layout.addWidget(self.scroll)
        self.glass=CapsuleGlass()
        self.init_style()

    def hideEvent(self,event):
        self.glass.clear()
        super().hideEvent(event)

    def sync_palette(self):
        previous=getattr(self,'background',None)
        self.background=background(self.service.cfg)
        if self.dashboard is not None and previous!=self.background:self.dashboard.update()
        colors=palette_for(self.service,self.background,widget=self,component='resource',refresh=self.refresh_contrast)
        if colors['light']:
            colors.update(ink='#14243c', muted='#293f61', field='#ffffff', hover='#dfebfa')
        else:
            colors.update(ink='#f3f7ff', muted='#d1e5ff', field='#1d293c', hover='#314058')
        colors['capsule_page']=True
        colors['card_alpha']=round(255*(100-self.service.cfg['resource_card_transparency'])/100)
        colors['badge_strength']=self.service.cfg['resource_badge_strength']
        if colors==self.colors:
            return False
        style_changed = self.colors.get('light') != colors['light']
        self.colors=colors
        palette=self.palette()
        for role,key in ((QPalette.WindowText,'ink'),(QPalette.Text,'ink'),(QPalette.ButtonText,'ink'),
                         (QPalette.Base,'field'),(QPalette.Button,'hover'),(QPalette.Mid,'muted'),
                         (QPalette.Highlight,'hover'),(QPalette.HighlightedText,'ink')):
            palette.setColor(role,QColor(colors[key]))
        self.setPalette(palette)
        if style_changed:self.init_style()
        if getattr(self,'scaled_detail',None):
            if style_changed:self.detail.setStyleSheet(self.styleSheet())
            self.detail.setPalette(palette)
        if self.dashboard is not None:sync_card_controls(self.dashboard,colors)
        return True

    def refresh_contrast(self):
        changed=self.sync_palette()
        if hasattr(self,'fold_button'):
            self._compact_cache=self._compact_surface=None
            self.update_header_inks()
            if changed and not self.service.compact and self.page_key in DESKTOP_COMPONENTS:
                self.service.runtime.sync_hosted_component(self.page_key)
        elif changed and hasattr(self,'header'):
            self.settings_button.setIcon(icon('settings',self.colors['ink'],15))
            self.header.setStyleSheet('color:%s;font-size:11px;font-weight:600;'%self.colors['ink'])
        if changed:self.refresh()
        self.update()

    def init_style(self):
        from resource_pages import SCROLL_STYLE
        # Keep the host on the application font used to measure the collapsed strip.
        # Only expanded controls and explicitly painted dashboard text use the page face.
        style = """
            QWidget{background:transparent;color:palette(window-text)}
            QLabel,QAbstractButton,QAbstractItemView,QComboBox,QLineEdit,QAbstractSpinBox,QHeaderView{font-family:"@family","Microsoft YaHei UI"}
            QLabel{font-size:12px}
            QLabel#RankTitle{font-size:13px;font-weight:600}
            QLabel#RankMemory,QLabel#Subtle{color:palette(mid);font-size:11px}
            QToolButton{border:1px solid transparent;border-radius:7px;padding:2px 5px;color:palette(mid);background:transparent;font-size:11px}
            QToolButton:hover{background:rgba(90,137,205,32);color:palette(window-text)}
            QToolButton:checked{background:rgba(65,133,235,38);color:palette(link);font-weight:600}
            QToolButton:pressed{background:rgba(65,133,235,58)}
            QToolButton:focus{border:1px solid palette(link)}
            QToolButton:disabled{color:rgba(116,137,158,170)}
            QToolButton#RankSort{font-size:11px;padding:1px 6px}
            QScrollArea{border:0}
            QTableWidget{background:transparent;border:0;selection-background-color:palette(button);font-size:12px}
            QHeaderView::section{background:transparent;color:palette(mid);border:0;border-bottom:1px solid palette(button);padding:4px;font-size:11px}
            QTableCornerButton::section{background:palette(button);border:0}
            QDateEdit{background:palette(button);color:palette(window-text);border:0;border-radius:5px;padding:4px}
            QSlider::groove:horizontal{background:palette(button);height:4px;border:0;border-radius:2px}
            QSlider::sub-page:horizontal{background:palette(link);border-radius:2px}
            QSlider::handle:horizontal{background:palette(link);width:12px;margin:-4px 0;border-radius:6px}
        """
        # A stylesheet referencing palette roles can retain a child widget's
        # previous theme after reparenting into the scaled graphics view.
        for role,key in (('window-text','ink'),('mid','muted'),('button','hover')):
            if self.colors:style=style.replace('palette('+role+')',self.colors[key])
        style=style.replace('palette(link)',accent(self.colors.get('light',True)))
        self.setStyleSheet(style.replace('@family',ui_family()) + SCROLL_STYLE)

    def build_dashboard(self):
        page=QWidget();self.scroll.setWidget(page);body=QVBoxLayout(page);body.setContentsMargins(2,2,4,1);body.setSpacing(7);body.setSizeConstraint(QLayout.SetMinAndMaxSize);self.body=body;self.page=page
        self.dashboard=QWidget(page)
        self.columns=QGridLayout(self.dashboard)
        self.columns.setContentsMargins(0,0,0,0)
        self.columns.setHorizontalSpacing(8);self.columns.setVerticalSpacing(8)
        self.columns.setColumnStretch(0,11);self.columns.setColumnStretch(1,9)
        self.dashboard_layout_key = None
        self.graph=MetricDisplay(self)
        self.graph.setParent(self.dashboard)
        self.rank_section=DashboardCard(self,'lavender',self.dashboard)
        rank_body=QVBoxLayout(self.rank_section)
        rank_body.setContentsMargins(10,7,10,8);rank_body.setSpacing(4)
        self.rank_head=QWidget();head=QHBoxLayout(self.rank_head)
        head.setContentsMargins(0,0,0,0);head.setSpacing(3)
        title=QLabel('进程排行');title.setObjectName('RankTitle');head.addWidget(title,1)
        self.rank_buttons={}
        for key,heading in [('cpu','CPU'),('memory','内存')]:
            control=QToolButton();control.setText(heading);control.setCheckable(True)
            control.setAccessibleName('按'+heading+'排序');control.setToolTip('按'+heading+'占用排序')
            control.clicked.connect(lambda checked=False,key=key:self.select_sort(key))
            control.setObjectName('RankSort');head.addWidget(control);self.rank_buttons[key]=control
        rank_body.addWidget(self.rank_head)
        self.rank_widget=QWidget()
        self.rank_widget.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Maximum)
        grid=QGridLayout(self.rank_widget);grid.setContentsMargins(0,0,0,0)
        grid.setHorizontalSpacing(7);grid.setVerticalSpacing(4);grid.setColumnStretch(1,1)
        self.rank_labels=[];self.rank_icons={};self.rank_frame=None;self.rank_style=None
        for i in range(5):
            mark=QLabel();mark.setFixedSize(15,15);mark.setAlignment(Qt.AlignCenter)
            name=QLabel();name.setTextFormat(Qt.PlainText);name.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
            cpu=QLabel();ram=QLabel();ram.setObjectName('RankMemory')
            for field in (cpu,ram):field.setAlignment(Qt.AlignRight|Qt.AlignVCenter)
            for col,field in enumerate((mark,name,cpu,ram)):grid.addWidget(field,i,col)
            self.rank_labels.append((mark,name,cpu,ram))
        rank_body.addWidget(self.rank_widget);rank_body.addStretch(1)
        body.addWidget(self.dashboard)
        self.sensor_columns=SensorColumns(self);self.sensor_columns.setParent(self.dashboard)
        self.no_readings=QLabel('在「设置」中选择要显示的读数。');self.no_readings.setWordWrap(True);body.addWidget(self.no_readings)
        self.battery_actions=QWidget();row=QHBoxLayout(self.battery_actions);row.setContentsMargins(0,0,0,0)
        row.setSpacing(4)
        self.battery_next=QToolButton();self.battery_next.setAccessibleName('下一组外设电量')
        self.battery_next.clicked.connect(self.next_devices);row.addWidget(self.battery_next)
        self.battery_refresh=QToolButton();self.battery_refresh.setAccessibleName('刷新外设电量')
        self.battery_refresh.setToolTip('刷新外设电量');self.battery_refresh.clicked.connect(self.service.refresh_batteries);row.addWidget(self.battery_refresh)
        self.battery_section=DashboardCard(self,'mint',self.dashboard);battery_layout=QVBoxLayout(self.battery_section)
        battery_layout.setContentsMargins(10,7,10,8);battery_layout.setSpacing(3)
        top=QHBoxLayout();top.setSpacing(4)
        self.battery_title=QLabel('电脑状态');self.battery_title.setObjectName('RankTitle');top.addWidget(self.battery_title,1)
        top.addWidget(self.battery_actions);battery_layout.addLayout(top)
        from resource_system_view import SystemReadout
        self.system_readout=SystemReadout(self);battery_layout.addWidget(self.system_readout)
        self.rings=BatteryRows(self);battery_layout.addWidget(self.rings)
        battery_layout.addStretch(1)
        body.addStretch()
        sync_card_controls(self.dashboard,self.colors)

    def layout_dashboard(self):
        groups = ((self.graph, self.rank_section), (self.sensor_columns, self.battery_section))
        visible = tuple(tuple(panel for panel in group if not panel.isHidden()) for group in groups)
        wide = page_columns(self) == 2
        key = (wide, visible)
        if key == self.dashboard_layout_key:
            return
        self.dashboard_layout_key = key
        for group in groups:
            for panel in group:
                self.columns.removeWidget(panel)
        rows = visible if wide else [(panel,) for group in visible for panel in group]
        for row, panels in enumerate(group for group in rows if group):
            span = 2 if len(panels) == 1 else 1
            for column, panel in enumerate(panels):
                self.columns.addWidget(panel, row, column, 1, span)
        self.dashboard.setVisible(any(visible))

    def release_dashboard(self):
        if self.dashboard is None:
            return
        page = self.scroll.takeWidget()
        self.dashboard = None
        self.rank_labels = []
        self.rank_icons.clear()
        for name in ('columns','graph','rank_section','rank_head','rank_buttons','rank_widget',
                     'dashboard_layout_key','sensor_columns','no_readings','battery_actions','battery_next',
                     'battery_refresh','battery_section','battery_title','system_readout','rings','body','page'):
            self.__dict__.pop(name, None)
        if page is not None:
            page.deleteLater()

    def select_sort(self,key):
        self.rank_by=key
        self.refresh()

    def show_ranking(self):
        frame=self.service.latest.get('rank');style=(self.rank_by,self.devicePixelRatioF(),self.colors['ink'],self.colors['hover'])
        if self.rank_style==style and self.rank_frame is frame:return
        self.rank_frame=frame;self.rank_style=style
        for key,btn in self.rank_buttons.items():btn.setChecked(key==self.rank_by)
        data=frame or {}
        ranked=data.get(self.rank_by,[])
        paths=data.get('paths',{})
        icons={}
        for i,(mark,name,cpu,ram) in enumerate(self.rank_labels):
            for field in (mark,name,cpu,ram):field.setVisible(i<len(ranked))
            if i>=len(ranked):
                mark.clear()
                if not ranked and i==0:name.show();name.setText('等待读数…');name.setToolTip('')
                continue
            app,pid,percent,memory=ranked[i]
            name.setText(app)
            detail=data.get('members',{}).get(pid,())
            description='\\n'.join(f'{n} · PID {p} · {mem/2**20:.1f} MB' for n,p,_,mem in detail)
            name.setToolTip(description or f'{app} · PID {pid}')
            ram.setToolTip('专用工作集'+('\\n'+description if description else ''))
            cpu.setText('—' if percent is None else f'{percent:.1f}%')
            ram.setText('—' if memory is None else f'{memory/2**30:.1f} GB' if memory>=2**30 else f'{memory/2**20:.1f} MB')
            path=paths.get(pid,'')
            # Shell icons are resolved only for local, visible entries and kept only for this ranking.
            if len(path)>2 and path[1]==':' and path.lower().endswith('.exe'):
                cache_key=(path,mark.devicePixelRatioF())
                pixmap=self.rank_icons.get(cache_key)
                if pixmap is None:
                    api=self.service.runtime.api;size=max(15,round(15*cache_key[1]))
                    handle=api.extract_hicon(path,size)
                    image=api.hicon_to_qimage(handle) if handle else None
                    pixmap=QPixmap.fromImage(image) if image is not None else QPixmap()
                    pixmap.setDevicePixelRatio(cache_key[1])
                icons[cache_key]=pixmap
                if not pixmap.isNull():
                    mark.setStyleSheet('');mark.setPixmap(pixmap);continue
            mark.setText(app[:1].upper())
            mark.setStyleSheet('border-radius:4px;font-weight:600;font-size:10px;color:%s;background:%s;'%(self.colors['ink'],self.colors['hover']))
        self.rank_icons=icons

    def next_devices(self):
        self.refresh_battery_rows(1)

    def refresh_battery_rows(self,step=0):
        if self.dashboard is None:return
        cfg=self.service.cfg
        enabled=bool(cfg['resource_bluetooth'] or cfg.get('resource_peripheral_profiles'))
        self.battery_actions.setVisible(enabled)
        self.rings.setVisible(enabled)
        if not enabled:
            self.battery_page=0
            self.rings.refresh([],'')
            return
        rows=self.service.battery_rows()
        size=self.battery_page_size
        pages=max(1,(len(rows)+size-1)//size)
        self.battery_page=(min(self.battery_page,pages-1)+step)%pages
        self.battery_next.setVisible(pages>1)
        self.battery_next.setText(f'{self.battery_page+1}/{pages} ›')
        ink=self.colors['muted']
        if self.battery_refresh.property('iconInk')!=ink:
            self.battery_refresh.setProperty('iconInk',ink)
            self.battery_refresh.setIcon(icon('refresh',ink,13));self.battery_refresh.setIconSize(QSize(13,13))
        start=self.battery_page*size
        self.rings.refresh(rows[start:start+size],'' if rows else self.service.battery_status())

    def refresh_dashboard(self):
        cfg=self.service.cfg
        if self.dashboard is None:
            self.build_dashboard()
        basics=[row for row in self.values if row[0] in ('cpu','gpu','memory','network','disk_activity','disk_read','disk_write')]
        self.graph.refresh(basics);self.sensor_columns.refresh([row for row in self.values if row not in basics])
        peripherals=bool(cfg.get('resource_peripheral_profiles'))
        self.no_readings.setVisible(not self.values and not (cfg['resource_rank'] or cfg['resource_bluetooth'] or cfg['resource_system_status'] or peripherals))
        self.rank_section.setVisible(cfg['resource_rank'])
        self.battery_section.setVisible(cfg['resource_bluetooth'] or cfg['resource_system_status'] or peripherals)
        self.battery_title.setText('电脑状态' if cfg['resource_system_status'] else '外设电量')
        self.system_readout.setVisible(cfg['resource_system_status'])
        if cfg['resource_system_status']:self.system_readout.refresh()
        self.layout_dashboard()
        if cfg['resource_rank']:self.show_ranking()
        self.refresh_battery_rows()
        self.body.activate()
        wanted=self.body.minimumSize().height()
        if self.page.minimumHeight()!=wanted:self.page.setMinimumHeight(wanted)


class ResourceWindow(Foldable,ResourceContentHost):
    def __init__(self,service):
        super().__init__(service)
        self.scaled_detail=None
        from capsule_diagnostics import CapsuleDiagnostics
        self.capsule_diagnostics=CapsuleDiagnostics()
        self.setProperty('clickThroughKey','resource')
        self.runner_hovered=False
        self.setMouseTracking(True)
        self.press=None;self.press_locked=False;self.origin=QPoint();self.moved=False
        self.page_turns=PageTurns();self.last_layer=None
        self.component_pages = {'resources':0, 'alert_almanac':0, 'alert_weather':0}
        self.taskbar_placement=None
        self.taskbar_size=None
        self.page_key='resources';self._displayed_compact=None;self.halo_phase=0.;self.compact_pages=1
        self._opening_page=None
        self.halo_updated_at = None
        self.compact_scroll = None
        self.compact_scroll_pending = 0
        self.setWindowTitle('灵动胶囊 · 大肥鱼Dock');self.setAccessibleName('系统资源监控')
        self._ai_view=self._music_view=None
        self._traffic_view=self._weather_view=None
        self._news_view=self._pomodoro_view=self._agenda_view=self._mail_view=None
        self._reminder_key=();self.reminder_bounds=();self.reminder_kinds=()
        self.compact_notice = None
        self.notice_timer = QTimer(self)
        self.notice_timer.setSingleShot(True)
        self.notice_timer.setTimerType(Qt.PreciseTimer)
        self.notice_timer.timeout.connect(lambda: self.present_notice(None))
        self.status_bounds={};self.marquees={}
        for key in DESKTOP_COMPONENTS:setattr(self,'_'+key+'_view',None)
        self.empty_page=QLabel('把桌面组件拖回胶囊，或在「组件布局」中选择栏目。')
        self.empty_page.setObjectName('Subtle');self.empty_page.setWordWrap(True)
        self.detail.layout().addWidget(self.empty_page);self.empty_page.hide()
        from page_footer import PagePager
        self.page_pager = PagePager(self.detail, self.shift_expanded_page)
        self.page_pager.hide()
        self._saved_view_state = {}
        self.view_release_timer = QTimer(self)
        self.view_release_timer.setSingleShot(True)
        self.view_release_timer.setInterval(1250)
        self.view_release_timer.timeout.connect(self.release_when_idle)
        self.nav=QScrollArea(self);self.nav.setFrameShape(QFrame.NoFrame)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff);self.nav.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.nav_content=QWidget();self.nav.setWidget(self.nav_content)
        self.tab_drag=None
        self.tab_drop_mark=None
        self.tab_scroll_direction=0
        self.tab_scroll=QTimer(self)
        self.tab_scroll.setInterval(90)
        self.tab_scroll.timeout.connect(self.scroll_tab_drag)
        self.nav_arrows=[]
        for title,direction in [('‹',-1),('›',1)]:
            button=QToolButton(self);button.setText(title);button.setAccessibleName('向左切换栏目' if direction<0 else '向右切换栏目')
            button.clicked.connect(lambda checked=False,d=direction:self.nav.horizontalScrollBar().setValue(self.nav.horizontalScrollBar().value()+d*100));self.nav_arrows.append(button)
        self.page_buttons={}
        for key,title in tuple(OPEN_PAGES.items())[1:]:
            btn=CapsuleTab(self,key,title,self.nav_content)
            btn.clicked.connect(lambda checked=False,key=key:self.select_page(key));self.page_buttons[key]=btn
        self.settings_button=QToolButton(self);self.settings_button.setAccessibleName('灵动胶囊设置');self.settings_button.setToolTip('灵动胶囊设置');self.settings_button.clicked.connect(service.settings)
        self.fold_button=QToolButton(self);self.fold_button.setAccessibleName('收起胶囊');self.fold_button.setToolTip('收起胶囊');self.fold_button.clicked.connect(lambda:service.fold(True))
        self.outside_since = None
        self.auto_fold_timer = QTimer(self)
        self.auto_fold_timer.setInterval(250)
        self.auto_fold_timer.timeout.connect(self.fold_idle)
        self.enter_timer=QTimer(self);self.enter_timer.setSingleShot(True);self.enter_timer.setInterval(230);self.enter_timer.timeout.connect(self.expand_hover)
        from frame_clock import FrameTimer
        self.animation=FrameTimer(self, COMPACT_FRAME_MS)
        self.animation.timeout.connect(self.animate)
        self.clock_day = date.today()
        self.clock_tick=QTimer(self);self.clock_tick.setTimerType(Qt.PreciseTimer);self.clock_tick.timeout.connect(self.tick_clock)
        self.rotate=QTimer(self);self.rotate.timeout.connect(self.next_page)
        self.component_timers = {}
        for key in self.component_pages:
            timer = CompactReadoutTimer(self)
            timer.timeout.connect(lambda key=key:self.step_component(key, 1, automatic=True))
            self.component_timers[key] = timer
        self._wallpaper_key = None
        self.wallpaper_timer = QTimer(self)
        self.wallpaper_timer.setInterval(5000)
        self.wallpaper_timer.timeout.connect(self.refresh_wallpaper)
        from resource_resize import ResizeEdges
        self.resize_edges=ResizeEdges(self)
        from resource_liquid import CapsuleMotion
        self.liquid=CapsuleMotion(self)





    def reset_page_scroll(self):
        if self.page_key=='resources':scroll=self.scroll
        elif self.page_key=='ai':scroll=self.ai_view.statistics.scroll
        else:scroll=self.view(self.page_key)
        scroll.verticalScrollBar().setValue(0)
        self.view_release_timer.start(1250)

    def select_page(self,key):
        before=self.service.needs()
        previous=self.page_key
        self.page_key='ai' if key=='stats' else key
        self.refresh();self.reposition()
        if self.page_key and self.page_key!=previous and not self.service.compact:
            self.reset_page_scroll()
        if self.page_key:self.nav.ensureWidgetVisible(self.page_buttons[self.page_key],0,0)
        if before!=self.service.needs():self.service.sync_presentation(page_only=True)
        else:
            if self.service.deck:self.service.deck.configure()
            if self.service.pomodoro:self.service.pomodoro.sync()
    def page_enabled(self,key):
        cfg=self.service.cfg
        return key in self.page_buttons and component_location(cfg,key)=='capsule' and component_available(cfg,key)

    def first_page(self):
        return next((key for key in self.service.cfg['resource_component_order'] if self.page_enabled(key)),None)

    def shift_expanded_page(self, step):
        if self.service.compact:
            return
        pages = self.enabled_pages()
        if len(pages) > 1 and self.page_key in pages:
            target = pages[(pages.index(self.page_key) + step) % len(pages)]
            if target != self.page_key:
                self.select_page(target)

    def enabled_pages(self):
        return [key for key in self.service.cfg['resource_component_order'] if self.page_enabled(key)]

    def sync_pager(self):
        key = self.page_key
        visible = bool(key and not self.service.compact)
        self.page_pager.setVisible(visible)
        if visible:
            self.page_pager.set_page(OPEN_PAGES[key], len(self.enabled_pages()) > 1)

    def tab_drop_slot(self,key,point):
        local=self.mapFromGlobal(point)
        nav=self.nav.geometry()
        if self.service.compact or not (nav.top()<=local.y()<=nav.bottom() and nav.left()<=local.x()<self.nav_end):
            return None
        x=min(local.x(),nav.right())-nav.left()+self.nav.horizontalScrollBar().value()
        buttons=[(name,self.page_buttons[name]) for name in self.service.cfg['resource_component_order']
                 if name!=key and self.page_enabled(name)]
        if not buttons:
            return None
        before, marker=None,buttons[-1][1].geometry().right()+1
        for name,button in buttons:
            if x<=button.geometry().center().x():
                before,marker=name,button.x()
                break
        marker=max(nav.left()+1,min(nav.right()-1,nav.left()+marker-self.nav.horizontalScrollBar().value()))
        return before, QRect(marker,nav.top()+2,2,nav.height()-4)

    def preview_tab_drop(self,key,point,*,incoming=False):
        if incoming and not self.geometry().contains(point):
            self.clear_tab_drop()
            return
        self.tab_drag=(key,point,incoming)
        self.update_tab_drop()

    def update_tab_drop(self):
        key,point,incoming=self.tab_drag
        slot=self.tab_drop_slot(key,point)
        nav=self.nav.geometry()
        x=self.mapFromGlobal(point).x()
        bar=self.nav.horizontalScrollBar()
        direction=0
        if slot is not None:
            if x-nav.left()<14 and bar.value()>bar.minimum():direction=-1
            if nav.right()-x<14 and bar.value()<bar.maximum():direction=1
        self.tab_scroll_direction=direction
        if direction and not self.tab_scroll.isActive():self.tab_scroll.start()
        elif not direction:self.tab_scroll.stop()
        if slot is None and not incoming:
            if self.tab_drop_mark:self.tab_drop_mark.hide()
            return
        if self.tab_drop_mark is None:
            self.tab_drop_mark=QFrame(self)
            self.tab_drop_mark.setAttribute(Qt.WA_TransparentForMouseEvents)
        marker=self.tab_drop_mark
        ink=self.palette().color(QPalette.Link).name()
        style=f'background:{ink};border:0;' if slot else f'background:transparent;border:2px solid {ink};border-radius:9px;'
        if marker.styleSheet()!=style:marker.setStyleSheet(style)
        marker.setGeometry(slot[1] if slot else self.rect().adjusted(2,2,-2,-2))
        marker.show()
        marker.raise_()

    def scroll_tab_drag(self):
        if self.tab_drag:
            bar=self.nav.horizontalScrollBar()
            bar.setValue(bar.value()+32*self.tab_scroll_direction)
            self.update_tab_drop()

    def clear_tab_drop(self):
        self.tab_drag=None
        self.tab_scroll.stop()
        if self.tab_drop_mark:self.tab_drop_mark.hide()

    def finish_tab_drop(self,key,point):
        self.clear_tab_drop()
        slot=self.tab_drop_slot(key,point)
        if slot is not None:
            self.service.set_options(resource_component_order=self.service.component_order_at(key,slot[0]))
        elif not self.geometry().contains(point) and QApplication.screenAt(point) is not None:
            self.service.detach_component_at(key,point)

    def view(self,key):
        view=getattr(self,'_'+key+'_view')
        if view is None:
            from resource_pages import AiView,MusicView,InfoPage
            if key in DESKTOP_COMPONENTS:
                from capsule_components import CapsuleComponentView
                view=CapsuleComponentView(self,key)
            else:view=AiView(self, notes_in_content=True) if key=='ai' else MusicView(self) if key=='music' else InfoPage(self,key)
            setattr(self,'_'+key+'_view',view);view.hide()
            self.detail.layout().addWidget(view, 1)
            state = self._saved_view_state.pop(key, None)
            if state and key == 'ai':
                period, metric, provider, dates, notes = state
                view.statistics.period = period
                view.statistics.metric = metric
                view.statistics.refresh()
                view.statistics.provider.setCurrentIndex(max(0, view.statistics.provider.findData(provider)))
                view.detail_dates = dates
                view.statistics.notes_button.setChecked(notes)
            elif state and key == 'weather':
                city, remarks = state
                view.content.refresh()
                view.content.city.setCurrentIndex(max(0, view.content.city.findText(city)))
                view.content.remarks_button.setChecked(remarks)
            elif state and key == 'traffic':
                view.content.remarks.setChecked(True)
            elif state and key == 'agenda':
                view.content.calendar.setSelectedDate(state)
            elif state and key == 'pomodoro':
                tab, alarm_time, daily, saved_time, saved_daily = state
                content = view.content
                content.tools.setCurrentIndex(tab)
                content.tab_buttons[tab].setChecked(True)
                if content.model.state['alarm_time'] == saved_time:
                    content.alarm_time.setTime(alarm_time)
                if content.model.state['alarm_daily'] == saved_daily:
                    content.repeat.setChecked(daily)
            elif state and key == 'custom':
                view.selected = state
        return view

    def release_when_idle(self):
        # Reparenting a scaled view repolishes its widget tree. Let input
        # on other desktop components finish before tearing it down.
        from glass_feedback import pointer_busy
        if self.isVisible() and pointer_busy():
            self.view_release_timer.start(500)
            return
        self.release_inactive_views()

    def release_inactive_views(self):
        if self.service.compact and self.scaled_detail is not None:
            self.scaled_detail.release(self)
            self.scaled_detail=None
            self.detail.hide()
        if not self.scroll.isVisible():
            self.release_dashboard()
        for key in tuple(self.page_buttons)[1:]:
            name = '_' + key + '_view'
            view = getattr(self, name)
            if view is None or view.isVisible():
                continue
            modal = QApplication.activeModalWidget() or QApplication.activePopupWidget()
            if modal is not None and view.isAncestorOf(modal):
                continue
            if key == 'ai':
                if view._detail_dialog is not None and view._detail_dialog.isVisible():
                    continue
                statistics = view.statistics
                dates = (view.start.date(), view.end.date()) if view._detail_dialog is not None else view.detail_dates
                self._saved_view_state[key] = (statistics.period, statistics.metric, statistics.provider.currentData(), dates,
                                               statistics.notes_button.isChecked())
            elif key == 'weather':
                self._saved_view_state[key] = (view.content.city.currentText(), view.content.remarks_button.isChecked())
            elif key == 'traffic':
                self._saved_view_state[key] = view.content.remarks.isChecked()
            elif key == 'agenda':
                self._saved_view_state[key] = view.content.calendar.selectedDate()
            elif key == 'pomodoro':
                content = view.content
                self._saved_view_state[key] = (content.tools.currentIndex(), content.alarm_time.time(),
                    content.repeat.isChecked(), content.model.state['alarm_time'], content.model.state['alarm_daily'])
            elif key == 'custom':
                self._saved_view_state[key] = view.selected
            # A hidden parent can be shown again before deleteLater runs.
            # Keep the retired page out of both painting and hit testing.
            view.hide()
            self.detail.layout().removeWidget(view)
            setattr(self, name, None)
            view.deleteLater()
    @property
    def ai_view(self):return self.view('ai')
    @property
    def music_view(self):return self.view('music')
    @property
    def stats_view(self):return self.ai_view.statistics
    @property
    def traffic(self):return self.view('traffic').content
    @property
    def weather_view(self):return self.view('weather').content
    def present_notice(self, notice):
        if notice != self.compact_notice:
            with self.service.fold_transition(content_change=True):
                self.compact_notice = notice
                self.enter_timer.stop()
                self._compact_cache = None
                self.reposition()
                self.refresh_reminders()
                if self.taskbar_slot() is not None and self.service.cfg['resource_fold']=='ball':
                    self.taskbar_placement.schedule_check()
        if notice:
            self.notice_timer.start(5000)
        else:
            self.notice_timer.stop()

    def clear_notice(self):
        self.notice_timer.stop()
        self.compact_notice = None

    def ball_notice(self):
        if self.service.cfg['resource_fold']!='ball':return None
        edge=getattr(self,'edge_reveal',None)
        notice=edge.notice if edge and edge.as_pill and edge.notice else self.compact_notice
        if notice and notice[0] not in ('mail_new','quota_notice'):
            return next((row for row in self.service.reminders() if row[0]==notice[0]),None)
        return notice

    def refresh_reminders(self):
        if not self.isVisible():return
        if self.service.compact:
            from resource_compact import compact_badges
            badges,_=compact_badges(self.service)
            key=tuple((kind,len(value) if kind=='mail_code' else value if kind in ('agenda','water','almanac','weather_notice') else '') for kind,value in badges)
            self._compact_cache=None
            if key!=self._reminder_key:
                self._reminder_key=key;self.reposition()
            self.sync_animation();self.update()
        elif self.page_key in ('pomodoro','agenda'):
            view=getattr(self,'_'+self.page_key+'_view')
            if view:view.refresh()

    def animate(self):
        cfg=self.service.cfg;now=time.monotonic()
        finishing_scroll=bool(self.compact_scroll and now-self.compact_scroll[1]>=COMPACT_SCROLL_SECONDS)
        halo_changed=cfg['resource_halo']
        if halo_changed:
            _, period = HALO_SPEEDS[cfg['resource_halo_speed']]
            if self.halo_updated_at is not None:
                self.halo_phase = (self.halo_phase + (now - self.halo_updated_at) / period) % 1
            self.halo_updated_at = now
            edge = getattr(self,'edge_reveal',None)
            if edge and edge.visible_ball is not None:
                edge.visible_ball.update()
                if edge.fraction==0.:return
            if self.service.compact and getattr(self,'_halo_mask',None) and cfg.get('resource_halo_color_mode')!='mono':
                halo_changed=round(self.halo_phase*256)%256!=getattr(self,'_halo_painted_offset',None)
        if self.compact_scroll and now - self.compact_scroll[1] >= COMPACT_SCROLL_SECONDS:
            pending = self.compact_scroll_pending
            self.compact_scroll = None
            self.compact_scroll_pending = 0
            if pending:
                self.shift_compact_page(pending)
            self.sync_animation()
        elif self.marquees and not cfg['resource_halo']:
            interval = self.animation_interval(now)
            if self.animation.interval() != interval:
                self.animation.setInterval(interval)
        if finishing_scroll:
            self.update()
            return
        from resource_compact import halo_damage
        damage=halo_damage(self) if halo_changed else QRegion()
        surface=getattr(self,'_compact_surface',None)
        if self.service.compact and surface:
            if surface[3].page_turn:
                damage|=surface[3].page_turn.damage
            for kind,area,*_ in surface[3].layers:
                if kind=='scroll':
                    damage|=QRegion(window_rect(self,area).toAlignedRect().adjusted(-1,-1,1,1))
            for line in self.marquees.values():
                if marquee_frame(now-line.since,line.span)[0]!=line.shift:
                    damage|=QRegion(window_rect(self,line.area).toAlignedRect().adjusted(-1,-1,1,1))
        elif self.service.compact:
            damage=QRegion(self.rect())
        if not damage.isEmpty():self.update(damage)

    def update_music_levels(self):
        if not self.isVisible():return
        if self.service.compact and getattr(self,'compact_media',False) and self.service.cfg['resource_music_text']=='wave':
            surface=getattr(self,'_compact_surface',None)
            if not surface or self.compact_scroll:
                self.update()
            else:
                for kind,area,*_ in surface[3].layers:
                    if kind=='wave':self.update(window_rect(self,area).toAlignedRect())
        elif not self.service.compact:
            view=getattr(self,'_music_view',None)
            if view and view.isVisible():view.meter.update()

    def animation_interval(self, now):
        if not self.service.compact:
            return 33
        if self.compact_scroll:
            return COMPACT_FRAME_MS
        if self.marquees and not self.service.cfg['resource_halo']:
            pause = min(marquee_frame(now-line.since,line.span)[1] for line in self.marquees.values())
            return max(COMPACT_FRAME_MS, ceil(pause * 1000))
        return COMPACT_FRAME_MS

    def paint_marquees(self, painter, lines):
        # Adopt the visible lines only when a layout is rebuilt. A fresh sensor
        # sample or a change to another slot must not restart a running title.
        if not lines and not self.marquees:return
        now=time.monotonic()
        if lines is not self.marquees:
            for key,line in lines.items():
                previous=self.marquees.get(key)
                line.since=previous.since if previous else now
            self.marquees=lines
            self.sync_motion_timer(now)
        for line in lines.values():
            line.paint(painter,now)

    def tick_clock(self):
        today = date.today()
        minute=int(time.time()//60)
        check_countdowns=minute!=getattr(self,'_countdown_minute',None) and 'countdown' in almanac_categories(self.service.cfg)
        self._countdown_minute=minute
        if self.clock_day != today or check_countdowns:
            self.clock_day = today
            self._compact_cache = None
            self.reposition()
            self.sync_rotation()
        if self.clock_tick.isSingleShot():
            self.sync_animation()
        self.update()

    def next_page(self):
        if self.press is None and not self.underMouse() and not self.compact_scroll:
            self.shift_compact_page(1,automatic=True)

    @property
    def offset(self):
        return self.page_turns.shared

    @offset.setter
    def offset(self, page):
        self.page_turns = PageTurns(page,page,page,page)

    def rotating_zones(self):
        cfg = self.service.cfg
        return {zone for zone,key in ZONE_ROTATION_KEYS.items() if cfg[key]}

    def readout_layout(self):
        edge = getattr(self, 'edge_reveal', None)
        if (not self.service.compact or not self.isVisible() or self.width()<70
                or self.service.cfg['resource_fold']=='ball' or edge and edge.fraction==0):
            return None
        from resource_compact import plan
        return plan(self,self.width())

    def visible_rotation_count(self, layout, key):
        from resource_compact import visible_component_count
        if key=='alert_weather' and layout is None and self.service.compact and self.isVisible():
            edge=getattr(self,'edge_reveal',None)
            if self.fold_shape()=='ball' and (edge is None or edge.fraction>0) and not self.ball_notice():
                return len(self.service.weather_rotation_labels())
        return visible_component_count(layout,key)

    def sync_rotation(self):
        zones = self.rotating_zones()
        layout = self.readout_layout()
        cfg = self.service.cfg
        counts = layout['component_counts'] if layout else {}
        for key,timer in self.component_timers.items():
            interval = cfg['resource_almanac_interval' if key=='alert_almanac' else 'resource_compact_rotate_interval']*1000
            visible=self.visible_rotation_count(layout,key)
            timer.sync(interval if max(visible,counts.get(key,0))>1 else 0, visible>1)
        if layout and automatic_step(layout,self.page_turns,zones):
            interval = self.service.cfg['resource_compact_rotate_interval']*1000
            if not self.rotate.isActive() or self.rotate.interval()!=interval:self.rotate.start(interval)
        elif self.rotate.isActive():
            self.rotate.stop()

    def component_at(self, point):
        for key,rect in zip(self.reminder_kinds, self.reminder_bounds):
            if key=='almanac' and rect.contains(QPointF(point)):
                return 'alert_almanac'
            if key=='weather_notice' and rect.contains(QPointF(point)):
                return 'alert_weather'
        for key,rect in zip(getattr(self,'compact_shown',()), getattr(self,'compact_bounds',())):
            if key in RESOURCE_READINGS and rect.contains(QPointF(point)):
                return 'resources'
        return None

    def step_component(self, key, step, *, automatic=False):
        count = self.visible_rotation_count(self.readout_layout(),key)
        if count <= 1:
            return False
        if automatic and (self.press is not None or (self.underMouse() and self.component_at(self.mapFromGlobal(QCursor.pos())) == key)):
            return False
        self.component_pages[key] = (self.component_pages[key]+step) % count
        self._compact_cache = None
        self.update()
        return True

    def shift_compact_page(self, step, *, automatic=False):
        layout = self.readout_layout()
        count = len(layout['pages']) if layout else 0
        if count <= 1:
            return False
        zones = self.rotating_zones() if automatic else ZONES
        if automatic:
            step = automatic_step(layout,self.page_turns,zones)
            if not step:return False
        if self.compact_scroll:
            self.compact_scroll_pending += step
            return True
        previous = self.page_turns
        self.page_turns = previous.advance(step,zones)
        from resource_compact import readouts_changed
        if (self.service.cfg.get('motion_enabled',True) and step % count
                and readouts_changed(layout,previous,self.page_turns)):
            self.compact_scroll = (previous, time.monotonic(), 1 if step > 0 else -1)
            if not self.animation.isActive() or self.animation.interval() != COMPACT_FRAME_MS:
                self.animation.start(COMPACT_FRAME_MS)
        self.update()
        self.sync_rotation()
        return True

    def settle_compact_scroll(self):
        self.page_turns = self.page_turns.advance(self.compact_scroll_pending,ZONES)
        self.compact_scroll_pending = 0
        self.compact_scroll = None

    def sync_motion_timer(self, now):
        cfg=self.service.cfg
        motion=self.isVisible() and cfg.get('motion_enabled',True)
        if not motion or not self.service.compact:
            self.marquees={}
        if motion and cfg['resource_halo']:
            if not self.animation.isActive() or self.halo_updated_at is None:
                self.halo_updated_at = now
        else:
            self.halo_updated_at = None
        if motion and (cfg['resource_halo'] or self.marquees or self.compact_scroll):
            interval = self.animation_interval(now)
            if not self.animation.isActive() or self.animation.interval() != interval:
                self.animation.start(interval)
        else:
            self.animation.stop()

    def sync_animation(self):
        cfg=self.service.cfg;visible=self.isVisible()
        scrollable = (visible and cfg.get('motion_enabled',True) and self.service.compact
                      and cfg['resource_fold']!='ball' and self.width()>=70)
        if self.compact_scroll and not scrollable:
            self.settle_compact_scroll()
        self.sync_motion_timer(time.monotonic())
        calendar_kinds=almanac_categories(cfg) if visible and self.service.compact else ()
        if visible and self.service.compact and (cfg['resource_clock'] or calendar_kinds):
            cadence='second' if cfg['resource_clock'] else 'minute' if 'countdown' in calendar_kinds else 'day'
            if not self.clock_tick.isActive() or getattr(self,'_clock_tick_cadence',None)!=cadence:
                self._clock_tick_cadence=cadence
                self.clock_tick.setSingleShot(cadence!='second')
                interval = 1000
                if cadence!='second':
                    now = QDateTime.currentDateTime()
                    interval=(60000-now.time().second()*1000-now.time().msec() if cadence=='minute'
                              else now.msecsTo(QDateTime(now.date().addDays(1),QTime(0,0))))+1
                self.clock_tick.start(interval)
        elif self.clock_tick.isActive():self.clock_tick.stop()
        self.sync_rotation()

    def sync_auto_fold(self):
        if self.isVisible() and not self.service.compact and self.service.cfg['resource_auto_hide']:
            if not self.auto_fold_timer.isActive():
                self.auto_fold_timer.start()
        else:
            self.auto_fold_timer.stop()
            self.outside_since = None

    def sync_wallpaper(self):
        if (not self.isVisible() or self.service.runtime.dock.preview
                or not uses_wallpaper(component_backdrop(self.service.cfg,'resource'),self.background)):
            self.wallpaper_timer.stop()
        elif not self.wallpaper_timer.isActive():
            self.refresh_wallpaper()
            self.wallpaper_timer.start()

    def refresh_wallpaper(self):
        if self.press is not None or self.liquid.landing:
            return
        # Some wallpaper changes arrive without the native setting notification.
        from wallpaper_source import wallpaper_key
        screen = QApplication.screenAt(self.geometry().center()) or QApplication.primaryScreen()
        if screen is None:
            return
        try:
            key = wallpaper_key(self, screen)
        except (OSError, ValueError, RuntimeError, AttributeError):
            return
        if key != self._wallpaper_key:
            self._wallpaper_key = key
            self.glass.clear()
            edge=getattr(self,'edge_reveal',None)
            if edge and edge.light is not None and edge.light.glass is not None:
                edge.light.glass.clear()
                edge.light.update()
            self.update()

    def sync_window(self, *, defer_refresh=False):
        self.liquid.prepare()
        self._compact_cache=None
        cfg=self.service.cfg
        if cfg['resource_geometry_locked'] and self.press is not None and not self.press_locked:
            self.cancel_pointer_gesture()
        previous=getattr(self,'background',None)
        palette_changed=self.sync_palette()
        compact = self.service.compact
        if not compact:self.clear_notice()
        if not compact or cfg['resource_fold']=='ball':
            self._compact_surface=None
        opening = not compact and self._displayed_compact is not False
        if compact and self._displayed_compact is False:
            # Reuse the scaled view on quick reopen. Hidden windows and tab
            # changes still release promptly, and idle reclamation can run sooner.
            self.view_release_timer.start(8000)
        elif opening and self.view_release_timer.interval()!=1250:
            self.view_release_timer.start(1250)
        self._displayed_compact = compact
        preferred = self._opening_page or cfg['resource_open_page']
        if opening and preferred != 'last':
            self.page_key = preferred if self.page_enabled(preferred) else self.first_page()
        # A scaled page embeds the whole widget tree. Size the visible host
        # before laying that tree out, so it never opens at the folded height.
        position_first = opening and self.isVisible()
        old_size=self.size()
        if position_first:
            self.sync_taskbar()
            self.reposition()
        # A visible resize already laid out the scaled page synchronously.
        if not position_first or self.size()==old_size:
            self.layout_content()
        for child in (self.detail, self.scaled_detail, self.settings_button, self.fold_button):
            if child is not None and child.isHidden()!=compact:child.setVisible(not compact)
        if compact or not cfg['resource_rank']:
            self.rank_icons.clear();self.rank_frame=self.rank_style=None
            for mark,*_ in self.rank_labels:mark.clear()
        if cfg['resource_expand_mode']!='hover' or self.testAttribute(Qt.WA_TransparentForMouseEvents):self.enter_timer.stop()
        if not position_first:
            self.sync_taskbar()
            self.reposition()
        if not defer_refresh:self.refresh()
        self.sync_animation()
        if (palette_changed or previous!=self.background) and not compact and self.page_key in DESKTOP_COMPONENTS:
            self.service.runtime.sync_hosted_component(self.page_key)
        self.sync_auto_fold()
        self.sync_wallpaper()
        if opening and self.page_key:
            self.nav.ensureWidgetVisible(self.page_buttons[self.page_key], 0, 0)
        self.resize_edges.sync()
        self.liquid.sync()

    def desktop_rect(self, screens=None, projected=None):
        screens=screen_records() if screens is None else screens
        if not screens:return QRect(0,0,560,330)
        rect=projected if projected is not None else self.projected_layout(screens)
        cfg=self.service.cfg
        target=QRect(*rect) if rect else QRect(*screens[0]['area'])
        screen=QApplication.screenAt(target.center()) or QApplication.primaryScreen();area=screen.availableGeometry()
        width=min(area.width(),cfg['resource_expanded_width']);height=min(area.height(),cfg['resource_expanded_height'])
        if (width,height)==(560,300) and not any(cfg['resource_'+k] for k in METRICS if k!='bluetooth') and not (cfg['resource_ai'] or cfg['resource_music'] or cfg['resource_ai_tray'] or cfg['resource_weather']):width=min(width,280);height=min(height,150)
        x=max(area.left(),min(round(target.x()+(target.width()-width)/2),area.right()-width+1))
        y=max(area.top(),min(target.top() if rect else area.top()+18,area.bottom()-height+1))
        return QRect(x,y,width,height)

    def projected_layout(self, screens):
        record = valid_record(self.service.cfg['resource_layout'])
        return project(record, screens, minimum=(1,1)) if record else None

    def reposition(self):
        if self.press is not None or self.liquid.landing:return
        rect=self.target_rect(self.service.compact)
        if rect.isEmpty():
            self.hide();return
        if self.geometry()!=rect:self.setGeometry(rect)
        if not self.isVisible():self.show()
        self.layer()
        if hasattr(self.service.runtime,'idle_fade'):self.service.runtime.idle_fade.sync_window(self)
        self.service.runtime.click_policy.apply(self)

    def target_rect(self,compact):
        slot=self.taskbar_slot()
        if slot is None:return self.floating_rect(compact)
        if self.taskbar_placement.suppressed():return QRect()
        return self.taskbar_rect(slot,compact)

    def floating_rect(self,compact):
        cfg=self.service.cfg
        screens = screen_records()
        projected = self.projected_layout(screens)
        rect = QRect(*projected) if compact and projected else self.desktop_rect(screens, projected)
        if compact:
            kind=self.fold_shape()
            if kind=='ball':
                area=(QApplication.screenAt(rect.center()) or QApplication.primaryScreen()).availableGeometry()
                side=min(ball_diameter(cfg),area.width(),area.height())
                rect=QRect(rect.x()+round((rect.width()-side)/2),rect.y(),side,side)
                rect.setWidth(min(area.width(),side+self.ball_extra(min(area.width(),cfg['resource_compact_width']),side)))
            else:
                center=rect.x()+rect.width()/2;screen=QApplication.screenAt(rect.center()) or QApplication.primaryScreen();area=screen.availableGeometry()
                from resource_compact import natural_width,notice_width
                limit=min(cfg['resource_compact_width'],area.width())
                notice=self.ball_notice()
                rect.setWidth(notice_width(self,notice,limit,cfg['resource_compact_height']) if notice else natural_width(self,limit))
                rect.setHeight(cfg['resource_compact_height'])
                rect.moveLeft(max(area.left(),min(round(center-rect.width()/2),area.right()-rect.width()+1)))
        from resource_liquid import attached
        area=(QApplication.screenAt(rect.center()) or QApplication.primaryScreen()).availableGeometry()
        edge = cfg['resource_edge'] if self.liquid.edge_snap else 'free'
        reveal=getattr(self,'edge_reveal',None)
        side=getattr(reveal,'ball_host_size',0)
        if compact and side:
            center=rect.center()
            rect.setSize(QSize(max(rect.width(),side),max(rect.height(),side)))
            rect.moveCenter(center)
        return attached(rect,area,edge)

    def fold_shape(self):
        edge=getattr(self,'edge_reveal',None)
        if edge and edge.as_pill:return 'pill'
        if self.compact_notice and self.service.cfg['resource_fold']=='ball' and self.taskbar_slot() is None:return 'pill'
        return self.service.cfg['resource_fold']

    def ball_extra(self,limit,height):
        from capsule_order import has_component_order
        if has_component_order(self.service.cfg):
            from capsule_order_layout import ball_layout
            return max(0,ball_layout(self,limit,height,scale=1.)[1]-min(height,limit))
        from resource_compact import ball_details
        return ball_details(self,limit,height,scale=1.)[2]+(RUNNER_SLOT if self.service.cfg['resource_runner_enabled'] else 0)

    def sync_taskbar(self):
        cfg=self.service.cfg
        if not cfg['resource_capsule_taskbar']:
            if self.taskbar_placement and (not self.taskbar_placement.proposal or self.taskbar_size is not None):
                placement,self.taskbar_placement=self.taskbar_placement,None
                placement.close();self.taskbar_size=None
            return
        placement=self.ensure_taskbar_placement()
        placement.restore()
        size=(cfg['resource_fold'],cfg['resource_compact_width'],cfg['resource_compact_height'],ball_diameter(cfg),cfg['resource_runner_enabled'])
        if self.taskbar_size is not None and self.taskbar_size!=size:placement.schedule_check()
        self.taskbar_size=size

    def ensure_taskbar_placement(self):
        if self.taskbar_placement is None:
            from resource_taskbar import Placement
            self.taskbar_placement=Placement(self,capsule=True)
        return self.taskbar_placement

    def taskbar_slot(self):
        placement=self.taskbar_placement
        if placement and (placement.proposal or placement.slot_bar==placement.target):return placement.slot
        return None

    def taskbar_width(self,bar):
        cfg=self.service.cfg;rect=bar['rect']
        vertical=rect.height()>rect.width()
        if cfg['resource_fold']=='ball' or vertical:
            thickness=rect.width() if vertical else rect.height()
            diameter=max(1,min(thickness-4,ball_diameter(cfg) if cfg['resource_fold']=='ball' else cfg['resource_compact_height']))
            notice=self.ball_notice()
            if notice and not vertical:
                from resource_compact import notice_width
                return notice_width(self,notice,cfg['resource_compact_width'],diameter)
            return diameter if vertical else diameter+self.ball_extra(cfg['resource_compact_width'],diameter)
        return cfg['resource_compact_width']

    def taskbar_rect(self,slot,compact):
        cfg=self.service.cfg;bar=self.taskbar_placement.slot_bar['rect']
        vertical=bar.height()>bar.width()
        if compact:
            if vertical or cfg['resource_fold']=='ball':
                width=min(slot.width(),self.taskbar_width(self.taskbar_placement.slot_bar))
                height=min(width,slot.height(),ball_diameter(cfg) if cfg['resource_fold']=='ball' else cfg['resource_compact_height'],max(1,(bar.width() if vertical else bar.height())-4))
                if vertical:width=height
            else:
                from resource_compact import natural_width
                width=natural_width(self,min(slot.width(),cfg['resource_compact_width']))
                height=min(slot.height(),cfg['resource_compact_height'])
            return QRect(slot.x()+(slot.width()-width)//2,slot.y()+(slot.height()-height)//2,width,height)
        screen=QApplication.screenAt(slot.center()) or QApplication.primaryScreen()
        area=screen.availableGeometry();center=slot.center()
        width=min(area.width(),cfg['resource_expanded_width']);height=min(area.height(),cfg['resource_expanded_height'])
        x=center.x()-width//2;y=center.y()-height//2
        if vertical:
            x=bar.right()+1 if bar.center().x()<screen.geometry().center().x() else bar.left()-width
        else:
            y=bar.bottom()+1 if bar.center().y()<screen.geometry().center().y() else bar.top()-height
        return QRect(max(area.left(),min(x,area.right()-width+1)),max(area.top(),min(y,area.bottom()-height+1)),width,height)

    def placement_changed(self):
        if not self.service.cfg['resource_capsule_taskbar']:self.sync_taskbar()
        self.reposition();self.resize_edges.sync();self.update()

    def taskbar_at(self,point):
        if self.service.runtime.dock.preview:return None
        from resource_taskbar import taskbars
        return next((bar for bar in taskbars() if bar['rect'].contains(point)),None)

    def layer(self):
        if self.service.runtime.dock.preview:return
        from window_layers import desktop_layer, effective_top, is_topmost, shell_owner, owner_of
        hwnd=int(self.winId());top=self.service.cfg['resource_layer']=='top'
        if self.taskbar_slot() is not None:
            from window_layers import set_owner
            from taskbar_input import place_layer
            from platform_services import fullscreen_window
            placement=self.taskbar_placement;bar=placement.slot_bar['hwnd']
            state=(hwnd,'taskbar',bar,placement.layer)
            if self.last_layer!=state or owner_of(hwnd):
                if set_owner(hwnd,0) and place_layer(hwnd,bar,placement.layer,cover=fullscreen_window() if top else None):self.last_layer=state
            return
        top=effective_top(self.service.cfg,top)
        owner=0 if top else shell_owner()
        state=(hwnd,top,owner)
        if self.last_layer!=state or is_topmost(hwnd)!=top or owner_of(hwnd)!=owner:
            if desktop_layer(hwnd,top,owner):self.last_layer=state
    def raise_if_top(self):
        if self.taskbar_slot() is not None:
            self.restore_input_layer();return
        from window_layers import effective_top
        if effective_top(self.service.cfg,self.service.cfg['resource_layer']=='top') and not self.service.runtime.dock.preview:
            from window_layers import restack
            restack(int(self.winId()),-1)

    def restore_input_layer(self,cover=None):
        if (self.press is not None or not self.isVisible() or self.taskbar_slot() is None
                or self.service.runtime.dock.preview):return
        from taskbar_input import place_layer,restore_input_layer
        placement=self.taskbar_placement;hwnd=int(self.winId());bar=placement.slot_bar['hwnd']
        if placement.layer=='bottom':place_layer(hwnd,bar,'bottom')
        else:
            from platform_services import fullscreen_window
            restore_input_layer(hwnd,bar,cover=fullscreen_window() if cover is None else cover,
                                transparent=self.testAttribute(Qt.WA_TransparentForMouseEvents))

    def refresh(self):
        self._compact_cache=None
        cfg=self.service.cfg;self.values=display_values(self.service)
        tips=[label+'  '+value+(' · '+tip if tip else '') for _,label,value,tip in self.values]
        if self.service.deck:
            from resource_quota import amount_label, quota_text
            for row in self.service.deck.providers:
                quotas = [amount_label(q).replace(' · 已用', '')+' '+quota_text(q) for q in row.get('quotas', [])]
                tips.append(row['name']+' · '+('; '.join(quotas) or row.get('status','未连接')))
            track=self.service.deck.media.get('track') or {}
            if track:tips.append(track.get('title','')+' · '+track.get('artist',''))
        if cfg['resource_traffic']:
            from resource_traffic import amount
            data=self.service.latest.get('traffic') or {}
            for key,name in [('day','今日'),('month','本月'),('year','本年')]:
                if key in data:tips.append(name+'流量：↓ '+amount(data[key][0])+'  ↑ '+amount(data[key][1])+'  合计 '+amount(sum(data[key])))
        reminder_labels={'agenda':'日程提醒','battery':'电量低','water':'喝水提醒','focus':'专注','almanac':'节气与节日',
                         'rest':'休息','focus_done':'专注','rest_done':'休息','paused':'已暂停','weather_notice':'天气提醒',
                         'stopwatch':'正计时','stopwatch_paused':'正计时暂停','alarm':'闹钟','alarm_due':'闹钟响铃',
                         'mail_new':'新邮件','quota_notice':'额度提醒'}
        tips.extend('邮箱验证码，点击复制' if kind=='mail_code' else reminder_labels[kind]+' '+value
                    for kind,value in self.service.reminders())
        if self.service.compact:
            from resource_compact import status_values
            if self.service.indicators:
                from capsule_indicators import description
                tips.extend(description(key,value) for key,value in self.service.indicators.values.items())
            tips.extend(label+' '+value for _,label,value,_ in status_values(self.service))
        if not self.service.compact:
            if not self.page_enabled(self.page_key):self.page_key=self.first_page()
            self.scroll.setVisible(self.page_key=='resources')
            self.empty_page.setVisible(self.page_key is None)
            if self.page_key and self.page_key != 'resources':
                view = self.view(self.page_key)
                view.show()
                view.refresh()
            for key in tuple(self.page_buttons)[1:]:
                view=getattr(self,'_'+key+'_view')
                if view and key!=self.page_key:view.hide()
        if not self.service.compact and self.page_key=='resources':self.refresh_dashboard()
        self.sync_pager()
        if self.scaled_detail and not self.service.compact:self.layout_content()
        for key,btn in self.page_buttons.items():
            enabled=self.page_enabled(key)
            visible=not self.service.compact and enabled
            if btn.isHidden()==visible:btn.setVisible(visible)
            btn.setChecked(key==self.page_key)
        self.layout_page_buttons()
        if self.service.compact:
            self.reposition();self.sync_animation()
            layout = self.readout_layout()
            tips.append('滚轮翻页，点击展开' if layout and len(layout['pages'])>1 else '点击展开')
        self.setToolTip('');self.setAccessibleName('\n'.join(tips) or '灵动胶囊 · 点击展开')
        self.update()

    def layout_content(self):
        from idle_fade_options import enabled as idle_fade_enabled
        scale=content_scale(self)
        h=min(round(34*scale),self.height())
        bounds=QRect(0,h,self.width(),max(1,self.height()-h))
        # While faded, Qt renders the complete translucent window for even a
        # narrow rim update. Keep the live page independent at 100% as well.
        cfg=self.service.cfg
        isolate=cfg.get('desktop_idle_fade_amount') and idle_fade_enabled(cfg,'resource')
        if scale==1. and not isolate:
            if self.scaled_detail:
                self.scaled_detail.release(self)
                self.scaled_detail=None
                self.detail.setVisible(not self.service.compact)
            self.detail.setGeometry(bounds)
        elif not self.service.compact:
            if self.scaled_detail is None:
                from capsule_scale import ScaledDetailView
                self.scaled_detail=ScaledDetailView(self)
                self.scaled_detail.show()
            self.scaled_detail.fit_content(bounds,scale)
        if self.dashboard is not None:
            self.layout_dashboard()
        for button,right in ((self.fold_button,35),(self.settings_button,64)):
            button.setGeometry(self.width()-round(right*scale),round(5*scale),round(26*scale),round(26*scale))

    def resizeEvent(self,event):
        self.layout_content()
        self.layout_page_buttons()
        if hasattr(self,'resize_edges'):self.resize_edges.sync()
        super().resizeEvent(event)
        if self.colors:self.sync_rotation()
    def layout_page_buttons(self):
        scale=content_scale(self)
        x=0
        for key in self.service.cfg['resource_component_order']:
            btn=self.page_buttons[key]
            if not self.page_enabled(key):continue
            width=round(max(44,len(btn.text())*12+10)*scale)
            btn.setGeometry(x,0,width,round(24*scale));x+=width+round(2*scale)
        cfg=self.service.cfg;self.header_face_width=round(30*cfg['resource_face_scale']/100) if cfg['resource_face'] else 0
        left=round((13+self.header_face_width if self.header_face_width else 35)*scale)
        total=max(1,x-round(2*scale));available=max(1,self.width()-left-round(69*scale));overflow=total>available
        arrow=round(18*scale)
        width=min(total,max(1,available-(2*arrow if overflow else 0)))
        self.nav_content.setFixedSize(total,round(24*scale));self.nav.setGeometry(left,round(5*scale),width,round(24*scale))
        visible=not self.service.compact;self.nav.setVisible(visible)
        for index,button in enumerate(self.nav_arrows):
            button.setGeometry(left+width+arrow*index,round(5*scale),arrow,round(24*scale));button.setVisible(visible and overflow)
        self.nav_end=left+width+(2*arrow if overflow else 0)
        if visible and self.colors:self.update_header_inks()

    def update_header_inks(self):
        if self.service.compact:return
        from compact_colors import widget_colors
        scale=content_scale(self)
        for control,symbol in ((self.settings_button,'settings'),(self.fold_button,'collapse')):
            ink=widget_colors(self,control)['ink']
            side=round(15*scale)
            if control.property('iconInk')!=ink or control.iconSize().width()!=side:
                control.setProperty('iconInk',ink)
                control.setIcon(icon(symbol,ink,side));control.setIconSize(QSize(side,side))
        for button in self.page_buttons.values():button.update()
        for button in self.nav_arrows:
            ink=widget_colors(self,button)['muted']
            style=f'color:{ink};'
            if scale!=1.:style+=f'font-size:{round(10*scale)}px;padding:0;'
            if button.styleSheet()!=style:button.setStyleSheet(style)
        self.page_pager.sync_appearance(widget_colors(self,self.page_pager)['ink'])

    def glass_shape(self):
        cfg=self.service.cfg
        radius=max(0,(self.height()-2)/2)
        if not self.service.compact:radius=min(17,radius)
        elif self.fold_shape()=='bar':radius=min(12,radius)
        return radius,4 if cfg['resource_halo'] else 0,self.liquid.radii(radius)

    def paintEvent(self,event):
        if not self.colors:return
        edge=getattr(self,'edge_reveal',None)
        marker=edge.visible_ball if edge else None
        if marker is not None and edge.fraction==0.:return
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing);p.setRenderHint(QPainter.TextAntialiasing)
        if marker is not None:
            p.setClipRegion(QRegion(self.rect()).subtracted(QRegion(marker.geometry(),QRegion.Ellipse)))
        cfg=self.service.cfg;c=self.colors;compact=self.service.compact
        radius,inset,corners=self.glass_shape()
        self.glass.paint(p,self,self.service.runtime.dock,radius,self.press is not None,self.background,inset,
                         corners,backdrop_mode=component_backdrop(cfg,'resource'))
        if not compact and self.background['material'] in GLASS_MATERIALS and self.glass.path is not None:
            # One feathered reflection across the whole header, with no tab-strip boundary.
            sheen=QLinearGradient(0,0,0,min(self.height(),96*content_scale(self)))
            tint=QColor('#f6fbff' if c['light'] else '#0b1a2d')
            power=min(1.,self.background['opacity']/30)
            for pos,alpha in ((0,94),(.47,59),(1,0)):
                tint.setAlpha(round(alpha*power))
                sheen.setColorAt(pos,tint)
            p.fillPath(self.glass.path,sheen)
        from resource_compact import paint_halo,paint_compact,paint_ball_reminder
        paint_halo(self,p,event.region(),self.fold_shape())
        scale=content_scale(self)
        size=content_size(self)
        p.scale(scale,scale)
        inset=1/scale
        rect=QRectF(0,0,size.width(),size.height()).adjusted(inset,inset,-inset,-inset)
        notice=self.ball_notice() if compact else None
        if notice and (self.width()>=70 or self.width()>self.height()):
            from resource_compact import paint_notice
            self._compact_surface=None
            overlays=CompactOverlays(cfg.get('motion_enabled',True))
            paint_notice(self,p,notice,overlays)
            self.paint_marquees(p,overlays.lines)
            return
        if compact and (self.width()<70 or self.fold_shape()=='ball'):
            self._compact_surface=None
            overlays=CompactOverlays(cfg.get('motion_enabled',True))
            self.reminder_bounds=[];self.reminder_kinds=[];self.status_bounds={};self.compact_ai_hits=[]
            from capsule_order import has_component_order
            if self.fold_shape()=='ball' and has_component_order(cfg):
                from capsule_order_layout import paint_ball
                paint_ball(self,p,overlays)
                self.paint_marquees(p,overlays.lines)
                return
            runner=self.service.runners.get('capsule')
            if runner:
                from resource_runner import animal_slot
                rect.setRight(animal_slot(self).left()-1)
            diameter=min(round(ball_diameter(cfg)/scale),size.height())
            if self.fold_shape()=='ball' and rect.width()>diameter:
                from resource_compact import ball_details,paint_badges
                cells,badges,_=ball_details(self,size.width())
                if cells:self.service.indicators.paint(p,cells,diameter,size.height()/2,c,overlays)
                if badges:paint_badges(self,p,badges,rect.right(),size.height()/2,overlays)
                rect.setWidth(min(diameter-2,rect.width()))
            reading=getattr(self.service.deck,'ball_quota',None)
            if reading and cfg['resource_ai'] and cfg['resource_compact_ai'] and component_location(cfg,'ai')=='capsule':
                from resource_compact import paint_ball_quota
                side=min(34,min(rect.width(),rect.height())-2/scale)
                ring_rect=QRectF(0,0,side,side);ring_rect.moveCenter(rect.center())
                paint_ball_quota(self,p,ring_rect,reading)
                self.compact_ai_hits=[(window_rect(self,ring_rect),reading)]
            if cfg['resource_face']:
                from resource_compact import compact_face_width
                self.liquid.paint_face(p,rect.center(),compact_face_width(cfg,min(self.height(),self.width())))
            else:
                from resource_compact import paint_ball_meter
                paint_ball_meter(self,p,rect)
            paint_ball_reminder(self,p,rect)
            if cfg['resource_mail'] and cfg['resource_mail_icon']:
                from resource_compact import paint_mail_status
                side=min(15,rect.width()/2,rect.height()/2)
                paint_mail_status(self,p,QRectF(rect.left()+2,rect.bottom()-side-2,side,side))
            self.paint_marquees(p,overlays.lines)
            if runner:runner.paint(p,self)
            return
        if not compact:
            if cfg['resource_face']:
                self.liquid.paint_face(p,QPointF(7+self.header_face_width/2,17),self.header_face_width)
            else:
                p.setPen(QPen(QColor(metric_colors(self.service)['cpu']),2,Qt.SolidLine,Qt.RoundCap))
                for n,h in enumerate((6,13,9)):p.drawLine(16+n*4,24,16+n*4,24-h)
            font=QFont(self.font());font.setWeight(QFont.DemiBold);font.setPixelSize(15);p.setFont(font);p.setPen(QColor(c['ink']))
            bridge=self.service.deck
            header_left=round(self.nav_end/scale)+4;header_width=max(0,size.width()-68-header_left)
            if bridge and bridge.alert_until>time.monotonic() and cfg['resource_quota_alert'] and header_width>=80:
                from resource_compact import text
                text(p,QRectF(header_left,5,header_width,24),bridge.alert,c['ink'],9)
            elif size.width()>=620 and header_width>=52 and self.service.history:
                stamp=self.service.history[-1]['time']
                sampled_at=time.time()-max(0,time.monotonic()-stamp)
                font.setPixelSize(11);font.setWeight(QFont.Normal);p.setFont(font);p.setPen(QColor(c['muted']))
                p.drawText(QRect(header_left,0,header_width,34),Qt.AlignRight|Qt.AlignVCenter,time.strftime('%H:%M',time.localtime(sampled_at)))
            return
        scroll = None
        if self.compact_scroll:
            previous, since, direction = self.compact_scroll
            progress = (time.monotonic() - since) / COMPACT_SCROLL_SECONDS
            if progress < 1:
                scroll = previous, max(0., progress), direction
        paint_compact(self,p,scroll,event.region())
        runner = self.service.runners.get('capsule')
        if runner:runner.paint(p,self)
        return

    def wheelEvent(self,event):
        delta = event.angleDelta().y() or event.pixelDelta().y()
        step = 1 if delta<0 else -1
        key = self.component_at(event.pos()) if delta and self.service.compact else None
        if key and self.step_component(key,step):
            timer=self.component_timers[key]
            if timer.isActive():timer.start(timer.period)
            event.accept()
        elif delta and self.shift_compact_page(step):
            if self.rotate.isActive():self.rotate.start()
            event.accept()
        else:event.ignore()
    def enterEvent(self,event):
        edge=getattr(self,'edge_reveal',None)
        if edge and edge.over_app and not edge.visible_at_cursor():
            super().enterEvent(event)
            return
        self.outside_since = None
        if self.service.cfg['resource_expand_mode']=='hover' and not self.testAttribute(Qt.WA_TransparentForMouseEvents) and self.service.compact:self.enter_timer.start()
        super().enterEvent(event)
    def expand_hover(self):
        edge=getattr(self,'edge_reveal',None)
        if self.compact_notice or edge and (edge.wait_for_hover_leave or edge.peek_until or edge.fraction<1.
                                             or edge.over_app and not edge.visible_at_cursor()):return
        cursor=QCursor.pos()
        if self.service.cfg['resource_expand_mode']=='hover' and not self.testAttribute(Qt.WA_TransparentForMouseEvents) and self.press is None and not self.liquid.landing and self.isVisible() and self.geometry().contains(cursor):
            self.expand_from(self.mapFromGlobal(cursor),automatic=True)

    def runner_at(self,point):
        if self.service.compact and self.width()>=70 and self.ball_notice():return None
        runner=self.service.runners.get('capsule') if self.service.compact else None
        if runner:
            from resource_runner import capsule_rect
            if capsule_rect(self).contains(point):return runner
        return None

    def event(self,event):
        if event.type()==QEvent.UngrabMouse and getattr(self,'press',None) is not None:
            self.cancel_pointer_gesture()
        elif event.type()==QEvent.ToolTip:
            runner=self.runner_at(event.pos())
            if runner:
                runner.show_reading(event.globalPos())
                event.accept()
                return True
            if self.service.compact:
                point=QPointF(event.pos())
                if any(kind=='mail_code' and area.contains(point) for kind,area in zip(self.reminder_kinds,self.reminder_bounds)):
                    QToolTip.showText(event.globalPos(),'点击复制验证码',self)
                    return True
                forecasts=getattr(self.service.extras,'forecast_reminders',{})
                if forecasts and self.component_at(event.pos())=='alert_weather' and (weather:=self.service.weather_alert(compact=True)):
                    from resource_compact import reminder_weather
                    forecast=reminder_weather(self,'weather_notice',f'{weather[1]} · {weather[0]}')
                    if forecast.get('forecast'):
                        QToolTip.showText(event.globalPos(),f"{forecast['name']}\n{forecast['text']}",self)
                        return True
                rect=self.status_bounds.get('mail')
                if rect is not None and rect.contains(point):
                    QToolTip.showText(event.globalPos(),'有新邮件 · 点击查看' if self.service.mail and self.service.mail.unseen else '邮箱 · 点击查看',self)
                    return True
                for rect,reading in getattr(self,'compact_ai_hits',()):
                    if rect.contains(point):
                        from resource_ai_tray import tooltip_line
                        QToolTip.showText(event.globalPos(),tooltip_line(reading),self,rect.toAlignedRect())
                        return True
        return super().event(event)

    def expand_from(self,point,automatic=False):
        runner=self.runner_at(point)
        if runner:
            runner.show_reading(self.mapToGlobal(point))
            return
        badges=self.service.reminders()
        icon_only=self.width()<70 or self.fold_shape()=='ball'
        mail_rect=self.status_bounds.get('mail')
        if mail_rect is not None and mail_rect.contains(QPointF(point)):
            if not automatic:self.service.open_component('mail')
            return
        kind=next((kind for kind,rect in zip(self.reminder_kinds,self.reminder_bounds) if rect.contains(QPointF(point))),None)
        from capsule_order import has_component_order
        ordered_ball = self.fold_shape()=='ball' and has_component_order(self.service.cfg)
        if not kind and badges and icon_only and not ordered_ball and badges[0][0]!='mail_code':
            kind=badges[0][0]
        if kind=='mail_code':
            if not automatic and self.service.mail and self.service.mail.copy_code():
                QToolTip.showText(self.mapToGlobal(point),'验证码已复制',self,self.rect(),1200)
            return
        if kind:
            target={'agenda':'agenda','battery':'resources','almanac':None,'weather_notice':'weather',
                    'mail_new':'mail','quota_notice':'ai'}.get(kind,'pomodoro')
        else:
            row=next((key for key,rect in zip(getattr(self,'compact_shown',()),getattr(self,'compact_bounds',()))
                      if rect.contains(QPointF(point))),None) if not icon_only else None
            if row is None and not icon_only:
                row=next((key for key,rect in self.status_bounds.items() if rect.contains(QPointF(point))),None)
            if ordered_ball and any(rect.contains(QPointF(point)) for rect,_ in self.compact_ai_hits):row='ai'
            target=COMPACT_PAGES.get(row)
        weather=self.service.weather_alert() if kind=='weather_notice' else None
        card=self.service.detached(target) if target else None
        if card:
            if not automatic:
                self.service.open_component(target)
                if weather:card.content.content.select_city(weather[0])
                if target=='pomodoro' and kind:card.content.content.show_timer(kind)
            return
        was_compact = self.service.compact
        with self.service.fold_transition():
            # Resolve a compact hit before sync builds the page and starts its
            # collectors. Never build the default page just to replace it.
            previous=self.page_key
            if was_compact and target and self.page_enabled(target):
                self._opening_page=target
            try:
                opened=self.service.fold(False,automatic=automatic)
            finally:
                self._opening_page=None
            if opened and not self.service.compact:
                if was_compact and not automatic:
                    from usage_stats import record
                    record(self.service.runtime, 'resource_open')
                if target and self.page_enabled(target):
                    if not was_compact or self.page_key!=target:
                        self.select_page(target)
                    elif previous!=target:
                        self.reset_page_scroll()
                    if weather:self.weather_view.select_city(weather[0])
                    if target=='pomodoro' and kind:self.view('pomodoro').content.show_timer(kind)
    def leaveEvent(self,event):
        self.runner_hovered=False
        self.enter_timer.stop()
        if self.rotate.isActive():self.rotate.start()
        super().leaveEvent(event)
    def fold_idle(self):
        # Native leave events can be lost when a popup or mouse grab takes over.
        cursor=QCursor.pos();slot=self.taskbar_slot()
        edge=getattr(self,'edge_reveal',None)
        hovering=edge.visible_at_cursor() if edge and edge.over_app else self.geometry().contains(cursor)
        if (self.press is not None or self.tab_drag is not None or self.liquid.landing or hovering
                or (slot is not None and slot.contains(cursor))
                or popup_blocks_folding(self.service.options_dialog)):
            self.outside_since = None
            return
        now = time.monotonic()
        if self.outside_since is None:
            self.outside_since = now
        elif now - self.outside_since >= self.service.cfg['resource_delay']:
            self.service.fold(True, automatic=True)
    def mousePressEvent(self,event):
        if (event.button()==Qt.LeftButton and (event.y()<38 or self.service.compact)
                and not self.testAttribute(Qt.WA_TransparentForMouseEvents)):
            self.enter_timer.stop();self.outside_since=None;self.press=event.globalPos();self.origin=self.pos()
            self.moved=False;event.accept()
            self.press_locked=self.service.cfg['resource_geometry_locked']
            if self.press_locked:self.liquid.press(True,event.pos())
            else:self.liquid.begin(event.pos())
        else:super().mousePressEvent(event)
    def mouseMoveEvent(self,event):
        if self.press is not None and not (event.buttons() & Qt.LeftButton):
            self.cancel_pointer_gesture()
            return
        if self.press is None:
            runner=self.runner_at(event.pos())
            if bool(runner)!=self.runner_hovered:
                self.runner_hovered=bool(runner)
                if runner:
                    self.enter_timer.stop()
                    runner.show_reading(event.globalPos())
                elif self.service.compact and self.service.cfg['resource_expand_mode']=='hover' and not self.testAttribute(Qt.WA_TransparentForMouseEvents):
                    self.enter_timer.start()
            return
        if self.resize_edges.active_handle() is None:
            self.move_pressed(event.globalPos())
            if self.moved and not self.press_locked:event.accept()

    def move_pressed(self,point):
        delta=point-self.press
        if delta.manhattanLength()>=QApplication.startDragDistance():self.moved=True
        if self.moved and not self.press_locked:
            target=self.origin+delta
            if self.pos()!=target:self.move(target);self.liquid.moved()

    def cancel_pointer_gesture(self):
        for tab in getattr(self,'page_buttons',{}).values():
            if tab.drag_start is not None:tab.cancel_drag()
        if self.press is None:return
        handle=self.resize_edges.active_handle()
        self.press=None
        self.liquid.released()
        if handle:
            handle.cancel()
        elif self.moved and not self.press_locked:
            self.move(self.origin)
        self.moved=False
        if self.isVisible() and self.taskbar_placement:self.taskbar_placement.resume()
        self.update()

    def mouseReleaseEvent(self,event):
        if event.button()!=Qt.LeftButton or self.press is None:return
        if self.resize_edges.active_handle() is not None or self.testAttribute(Qt.WA_TransparentForMouseEvents):
            self.cancel_pointer_gesture()
            return
        if self.moved:
            self.move_pressed(event.globalPos())
        elif (event.globalPos()-self.press).manhattanLength()>=QApplication.startDragDistance():
            self.cancel_pointer_gesture()
            return
        self.press=None
        self.liquid.released(None if self.moved else event.pos())
        try:self.finish_move(event)
        finally:
            if self.taskbar_placement:self.taskbar_placement.resume()
            if self.moved:self.update()

    def finish_move(self,event):
        if not self.moved:
            if self.service.compact:self.expand_from(event.pos())
            return
        if self.press_locked:return
        bar=self.taskbar_at(event.globalPos())
        if bar:
            center=self.geometry().center()
            self.reposition()
            self.ensure_taskbar_placement().offer(bar,center)
            return
        if self.taskbar_slot() is not None:
            self.reposition();return
        if self.liquid.drop(event.globalPos()):return
        rect=QRect(self.geometry())
        screen=QApplication.screenAt(event.globalPos()) or QApplication.primaryScreen();area=screen.availableGeometry()
        rect.moveLeft(max(area.left(),min(rect.x(),area.right()-rect.width()+1)))
        rect.moveTop(max(area.top(),min(rect.y(),area.bottom()-rect.height()+1)))
        if self.pos()!=rect.topLeft():self.move(rect.topLeft())
        if not self.service.set_options(resource_edge='free',resource_layout=capture(list(rect.getRect()),screen_records())):self.reposition()
    def contextMenuEvent(self,event):
        self.enter_timer.stop();self.outside_since=None;menu=AlignedMenu(self);cfg=self.service.cfg
        from ui_style import menu_group,menu_heading
        menu_heading(menu,'灵动胶囊')
        menu.addAction('展开详情' if self.service.compact else '收起胶囊',lambda:self.service.fold(not self.service.compact))
        from settings_menu import add_quick_menu
        add_quick_menu(menu, self.service.runtime, 'capsule')
        menu.addAction('资源显示设置…',self.service.settings)
        from capsule_diagnostics import add_export_action
        add_export_action(menu,self.service)
        menu.addSeparator()
        behavior=menu_group(menu,'展开与吸附','corner')
        opening=behavior.addMenu('展开后默认页面')
        for key,label in OPEN_PAGES.items():
            item=opening.addAction(label);item.setCheckable(True);item.setChecked(cfg['resource_open_page']==key)
            item.setEnabled(key=='last' or self.page_enabled(key))
            item.triggered.connect(lambda checked,key=key:self.service.set_options(resource_open_page=key))
        window=menu_group(menu,'窗口与交互','position')
        from resource_resize import add_geometry_lock
        add_geometry_lock(window,self.service)
        for name,layer in [('置顶显示','top'),('置于底层','bottom')]:
            item=window.addAction(name);item.setCheckable(True);item.setChecked(cfg['resource_layer']==layer)
            item.triggered.connect(lambda checked,layer=layer:self.service.set_options(resource_layer=layer))
        from component_passthrough import component_actions
        component_actions(window.addMenu('鼠标穿透'),self.service.runtime,'resource')
        from desktop_idle_fade import add_action
        add_action(window,self.service.runtime,'resource')
        taskbar=menu_group(menu,'任务栏与监控','monitor')
        pin=taskbar.addAction('固定胶囊到任务栏');pin.setCheckable(True);pin.setChecked(cfg['resource_capsule_taskbar'])
        pin.triggered.connect(lambda on:self.service.set_options(resource_capsule_taskbar=on,
                                                               resource_collapsed=on or cfg['resource_collapsed']))
        bar=taskbar.addAction('任务栏监控');bar.setCheckable(True);bar.setChecked(cfg['resource_taskbar'])
        bar.triggered.connect(lambda enabled:self.service.set_options(resource_taskbar=enabled))
        auto=behavior.addAction('鼠标离开自动收起');auto.setCheckable(True);auto.setChecked(cfg['resource_auto_hide'])
        auto.triggered.connect(lambda on:self.service.set_options(resource_auto_hide=on))
        edge=behavior.addAction('屏幕边缘吸附');edge.setCheckable(True);edge.setChecked(cfg['resource_edge_snap'])
        edge.setEnabled(cfg['card_snap']);edge.triggered.connect(lambda on:self.service.set_options(resource_edge_snap=on))
        menu.addSeparator()
        menu.addAction('关闭灵动胶囊',lambda:self.service.set_options(resource_enabled=False))
        try:menu.exec_(event.globalPos())
        finally:menu.deleteLater()
    def closeEvent(self,event):
        event.ignore();self.service.set_options(resource_enabled=False)
    def hideEvent(self,event):
        self.cancel_pointer_gesture()
        self.view_release_timer.start(1250)
        self.clear_notice()
        self._halo_mask=None
        self._compact_surface=None
        self.marquees={}
        self.clear_tab_drop()
        self.settle_compact_scroll()
        self.animation.stop();self.clock_tick.stop();self.rotate.stop()
        for timer in self.component_timers.values():timer.sync(0,False)
        self.wallpaper_timer.stop()
        self.service.runner_visibility_changed(self)
        self.enter_timer.stop();self.auto_fold_timer.stop();self.outside_since=None
        if hasattr(self,'liquid'):self.liquid.hide()
        if self.service.extras and not self.service.detached('weather'):self.service.extras.pause()
        super().hideEvent(event)
    def showEvent(self,event):
        super().showEvent(event)
        self.service.runner_visibility_changed(self)
        self.last_layer=None
        self.sync_auto_fold()
        if self.colors:
            self.sync_animation();self.liquid.sync();self.sync_wallpaper()
        if self.service.extras:self.service.extras.sync()
    def dispose(self):
        if self.taskbar_placement:
            placement,self.taskbar_placement=self.taskbar_placement,None;placement.close()
        self.liquid.close()
        self.animation.stop();self.clock_tick.stop();self.rotate.stop()
        for timer in self.component_timers.values():timer.stop()
        self.enter_timer.stop();self.auto_fold_timer.stop();self.glass.clear();self.hide();self.deleteLater()
