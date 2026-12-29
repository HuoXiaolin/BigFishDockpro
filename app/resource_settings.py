"""Preferences shared by the desktop monitor and the independent taskbar readout."""
from weakref import proxy
from component_settings import section
from PyQt5.QtCore import Qt, QRectF, QSignalBlocker, QTime, QUrl
from PyQt5.QtGui import QColor, QDesktopServices, QPainter
from PyQt5.QtWidgets import (QWidget,QDialog,QStackedWidget,QFrame,QLabel,QPushButton,QLineEdit,QColorDialog,QScrollArea,QDoubleSpinBox,
                             QVBoxLayout,QHBoxLayout,QGridLayout,QFormLayout,QListWidget,QListWidgetItem,
                             QAbstractItemView,QSizePolicy,QTimeEdit)
from appearance_presets import BACKDROP_MODES,COLOR_MODES,CONTENT_MODES,material_choices
from window_backdrop import BACKDROP_HINT
from component_passthrough import CHOICES,LEGACY,individual,selection_changes
from content_sources import MAX_NEWS_FEEDS, NEWS_FEED_PRESETS, clean_feeds, web_url
from resource_options import METRICS,TINTS,TASK_METRICS,PINNABLE,AI_PROVIDERS,AI_PROVIDER_NAMES,SENSOR_UNITS,TASK_MEDIA_PARTS,TASK_COLUMN_NAMES,OPEN_PAGES,background,clean_background
from resource_options import (CAPSULE_PAGES,CAPSULE_TASKBAR_POSITIONS,COMPACT_BADGE_HEIGHT_RANGE,COMPACT_CLOCK_FORMATS,COMPACT_CONTENT,COMPACT_ITEMS,COMPACT_ROUTINES,COMPACT_STATUS,
                              DESKTOP_COMPONENTS,FACE_SWITCH_RANGE,PLACED_COMPONENTS,REMINDER_OPTIONS,clean_weather_thresholds,component_location)
from resource_quota import TRAY_PERIODS, provider_plan_name, tray_label, tray_metric_options
from resource_device_picker import DevicePicker
from resource_options import DEVICE_ALERTS, DEVICE_PALETTES, DEVICE_SOURCES, INFO_REMINDERS, INFO_WIDTH_RANGE, HALO_COLOR_MODES, HALO_SPEEDS, MAIL_INTERVAL_RANGE, MONITOR_DEVICES, RUNNER_ANIMALS, RUNNER_METRICS, RUNNER_SPEEDS, clean_halo_color
from settings_design import NumericControl,SettingsNavigation
from resource_options import ALMANAC_CATEGORIES, CAPSULE_CONTENT_SCALE_RANGE, COMPACT_ROTATE_INTERVAL_RANGE, COMPACT_ZONES, ZONE_ROTATION_KEYS
from ui_style import AlignedMenu,SettingsHeader,ModernComboBox,ModernSpinBox,ModernCheckBox,ColorSwatch,THEME_COLORS,button
from panel_preferences import FOLD_SIZE_RANGE


from settings_sections import CAPSULE_SECTIONS, FACE, SIZE, STATUS, MUSIC, MAIL, NEWS, CALIBRATION, READOUT_NAMES
from resource_options import HOST_FAN_ROLES, RATE_BANDS, RESOURCE_GROUPS

PAGE_NAMES = tuple(row[1] for row in sorted(row for _, rows in CAPSULE_SECTIONS for row in rows))


class BallDiameterField(QWidget):
    def __init__(self, height, value):
        super().__init__()
        self.height_field = height
        self.amount = ModernSpinBox()
        self.amount.setRange(*FOLD_SIZE_RANGE)
        self.amount.setSuffix(' px')
        self.amount.setAccessibleName('圆球直径')
        self.follow = ModernCheckBox('跟随胶囊高度')
        row = QHBoxLayout(self)
        row.setContentsMargins(0,0,0,0)
        row.addWidget(self.amount,1)
        row.addWidget(self.follow)
        self.follow.toggled.connect(self.sync_height)
        height.valueChanged.connect(self.sync_height)
        self.setValue(value)

    def value(self):
        return 0 if self.follow.isChecked() else self.amount.value()

    def setValue(self, value):
        self.follow.setChecked(value == 0)
        self.amount.setValue(value or self.height_field.value())
        self.sync_height()

    def sync_height(self, *_):
        linked = self.follow.isChecked()
        self.amount.setEnabled(not linked)
        if linked:
            self.amount.setValue(self.height_field.value())


COMPACT_GROUPS = (
    *RESOURCE_GROUPS[:4],
    ('电脑状态', COMPACT_STATUS),
    ('专注与日程', tuple(COMPACT_ROUTINES)),
    ('内容', tuple(COMPACT_CONTENT)),
)
PLACEMENT_GROUPS = (
    ('监控与媒体', ('resources','ai','music','traffic')),
    ('日常内容', ('weather','pomodoro','agenda','news','mail')),
    ('桌面组件', tuple(DESKTOP_COMPONENTS)),
)


class FanPicker(ModernComboBox):
    def __init__(self,service,selected,role=None):
        super().__init__()
        self.service=service
        self.role=role
        self.fill(selected)

    def fill(self,selected):
        from resource_fans import choices
        sensors=self.service.sensors
        with QSignalBlocker(self):
            self.clear()
            if self.role:
                board=self.role=='board_temp'
                inventory=getattr(sensors,'board_temperatures' if board else 'fan_inventory',[])
                options=[('自动识别','')]
                for item in sorted(inventory,key=lambda c:(c['value']<=0,c['id'])):
                    if not board and item.get('role')=='gpu_fan':continue
                    unit='°C' if board else 'RPM'
                    name=item['name']+(f" [{item['controller']}]" if item.get('controller') else '')
                    options.append((f"{name} · {item['value']:g} {unit} · {item['id']}",item['id']))
                if selected and selected not in dict((key,label) for label,key in options):
                    options.append(('已选通道（当前未读到） · '+selected,selected))
            else:options=choices(sensors.values if sensors else {},selected)
            for label,key in options:
                self.addItem(label,key)
            self.setCurrentIndex(max(0,self.findData(selected)))

    def showPopup(self):
        self.fill(self.currentData())
        super().showPopup()


class BadgeFillPreview(QWidget):
    def __init__(self, field, palette='classic', devices=False):
        super().__init__()
        self.field=field
        self.scheme=palette
        self.devices=devices
        self.setFixedHeight(38)
        self.setAccessibleName('浅色和深色背景下的徽标与小方块预览')
        if isinstance(field,ModernSpinBox):field.valueChanged.connect(lambda _:self.update())
        if isinstance(palette,ModernComboBox):palette.currentIndexChanged.connect(lambda _:self.update())

    def paintEvent(self,event):
        from capsule_indicators import device_ink, draw_symbol
        from compact_colors import tile_fill, paint_tile, on_badge, text_ink
        from resource_compact import paint_badge_lines, text
        from resource_pomodoro_view import reminder_icon, reminder_ink
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        scale=min(self.height()/38,self.width()/(276 if self.devices else 240))
        if scale<=0:return
        p.scale(scale,scale)
        width=(self.width()/scale-6)/2
        height=self.height()/scale
        for i,(label,base,ink) in enumerate((('浅色','#eaf0f6','#243544'),('深色','#323547','#eff3f8'))):
            bounds=QRectF(i*(width+6),1,width,height-2)
            p.setPen(Qt.NoPen);p.setBrush(QColor(base));p.drawRoundedRect(bounds,7,7)
            left=bounds.left()+max(2,(width-(132 if self.devices else 115))/2)
            text(p,QRectF(left,1,28,bounds.height()),label,ink,10)
            badge=QRectF(left+30,(height-24)/2,54,24)
            box=QRectF(badge.right()+4,badge.top(),24,24)
            colors=dict(light=i==0,ink=ink,muted=ink,background_rgb=QColor(base).getRgb()[:3],
                        badge_strength=self.field.value() if isinstance(self.field,ModernSpinBox) else self.field)
            palette=self.scheme.currentData() if isinstance(self.scheme,ModernComboBox) else self.scheme
            if self.devices:
                tiles=[(QRectF(left+29+j*25,box.top(),22,24),kind,value) for j,(kind,value) in enumerate(
                    (('bluetooth_link',True),('network_link',True),('microphone',True),('brightness',75)))]
            else:
                tiles=[(badge,'almanac',None),(box,'bluetooth_link',True)]
            for rect,kind,value in tiles:
                accent=reminder_ink(kind,i==0) if kind=='almanac' else device_ink(kind,palette,i==0)
                radius=7 if kind=='almanac' else 5
                fill=tile_fill(accent,colors)
                local=on_badge(colors,fill)
                color=text_ink(accent,local)
                paint_tile(p,rect,fill,radius)
                if kind=='almanac':
                    reminder_icon(p,rect.adjusted(4,5,-37,-5),'almanac',color)
                    paint_badge_lines(p,rect.adjusted(20,0,-2,0),'大雪','10天',local['muted'],color)
                else:
                    p.setBrush(Qt.NoBrush)
                    draw_symbol(p,rect,kind,value,QColor(color))
        p.end()


class OptionFields(dict):
    def __init__(self,owner):super().__init__();self.owner=proxy(owner)
    def __missing__(self,key):
        for index,keys in enumerate(self.owner.field_pages):
            if key in keys:self.owner.ensure_page(index);break
        if dict.__contains__(self,key):return dict.__getitem__(self,key)
        raise KeyError(key)


class PageFields(dict):
    def __init__(self,owner,page):super().__init__();self.owner=proxy(owner);self.page=page
    def __getitem__(self,key):self.owner.ensure_page(self.page);return super().__getitem__(key)
    def items(self):self.owner.ensure_page(self.page);return super().items()
    def __iter__(self):self.owner.ensure_page(self.page);return super().__iter__()


class ResourceOptions(QDialog):
    page_stores = {
        1: ('task_fields', 'task_media_fields'),
        2: ('compact_fields',),
        3: ('ai_fields',),
        4: ('custom_fields',),
        CALIBRATION: ('limit_fields','rate_fields'),
        READOUT_NAMES: ('readout_names',),
        7: ('weather_threshold_fields',),
        8: ('location_fields', 'location_fades'),
    }
    field_pages=[
        {'resource_enabled','resource_auto_hide','resource_layer','resource_fold','resource_delay','resource_open_page','resource_click_through','resource_expand_mode',
         'resource_capsule_taskbar','resource_capsule_taskbar_position','resource_idle_fade'},
        {'resource_taskbar','resource_task_threshold','resource_task_music','resource_task_music_colorful','resource_taskbar_position','resource_taskbar_layer','resource_task_content_mode','resource_task_font','resource_taskbar_click_through','resource_task_readout_mode','resource_task_rotate_interval'},
        {'resource_clock','resource_clock_format','resource_clock_weekday','resource_clock_lunar','resource_clock_festival',
         'resource_weather_compact','resource_compact_ai','resource_compact_music','resource_compact_readout_mode',
         *('resource_info_'+option+'_'+kind for kind in INFO_REMINDERS for option in ('auto','width'))},
        {'resource_ai','resource_ai_tray','resource_ai_price_auto','resource_compact_codex_speed','resource_ai_tray_mode','resource_ai_tray_provider','resource_ai_tray_metric','resource_quota_alert'},
        {'resource_halo','resource_halo_speed','resource_halo_color_mode','resource_halo_mono_color','resource_background','resource_backdrop_mode','resource_content_mode','resource_palette','resource_card_transparency','resource_badge_strength'},
        {'resource_'+key for key in METRICS}|{'resource_interval','resource_memory_format','resource_gpu_memory_format','resource_bt_tray','resource_hide_unavailable','resource_fan_channel','resource_app_traffic_auto_start', *MONITOR_DEVICES.values(),
                                              *('resource_'+role+'_sensor' for role in (*HOST_FAN_ROLES,'board_temp'))},
        {'resource_geometry_locked','resource_edge_snap','resource_edge_hide','resource_app_fold','resource_peer_snap','resource_liquid'},
        {'resource_weather','resource_weather_days','resource_weather_warning_hours','resource_air_source','resource_weather_location','resource_weather_alert_sound'},
        set(),
        {'resource_pomodoro','resource_agenda','resource_alert_agenda','resource_alert_focus','resource_alert_water','resource_alert_almanac','resource_reminder_sound',
         'resource_alert_stopwatch','resource_alert_alarm','resource_almanac_interval',*('resource_almanac_'+k for k in ALMANAC_CATEGORIES)},
        {'resource_face','resource_face_interactive','resource_face_mood','resource_face_role','resource_face_grok_color','resource_face_grok_mood','resource_face_scale','resource_face_auto_switch','resource_face_switch_minutes',
         'resource_runner_enabled','resource_runner_animal','resource_runner_speed','resource_runner_metric','resource_runner_device'},
        {'resource_compact_auto_width','resource_compact_width','resource_compact_height','resource_ball_diameter','resource_compact_badge_height','resource_content_scale','resource_expanded_width','resource_expanded_height',
         'resource_compact_density','resource_compact_rings','resource_compact_rotate_interval',*ZONE_ROTATION_KEYS.values()},
        {'resource_alert_battery','resource_alert_weather','resource_weather_tomorrow_alert','resource_weather_tomorrow_time',
         'resource_device_palette', *('resource_alert_'+key for key in DEVICE_ALERTS)},
        {'resource_music','resource_lyrics','resource_music_text','resource_equalizer'},
        {'resource_mail','resource_mail_notifications','resource_alert_mail_code','resource_mail_interval','resource_mail_icon'},
        {'resource_news'},
        {'resource_threshold','resource_auto_calibrate'},
        set(),
    ]

    def ensure_page(self,index):
        if index in self.loaded:return
        self.loaded.add(index)
        previous = self._previous_page.pop(index, None)
        if previous is not None:
            for name, widgets in previous.items():
                getattr(self, name).update(widgets)
            return
        self.builders[index]()
        draft = self.drafts.get(index)
        if draft:
            if index == FACE:
                fields = draft['stores']['fields']
                self.fields['resource_runner_device'].set_metric(fields['resource_runner_metric'], fields['resource_runner_device'])
            for name, values in draft['stores'].items():
                store = getattr(self, name)
                for key, value in values.items():
                    widget = store[key]
                    blocked = widget.blockSignals(True)
                    if key == 'resource_face_role':
                        widget.select(value)
                    elif isinstance(widget, DevicePicker):
                        widget.select_device(value)
                    elif isinstance(widget, FanPicker):
                        widget.fill(value)
                    elif isinstance(widget, ModernComboBox):
                        widget.setCurrentIndex(max(0, widget.findData(value)))
                    elif isinstance(widget, QLineEdit):
                        widget.setText(value)
                    elif isinstance(widget, QTimeEdit):
                        widget.setTime(QTime.fromString(value, 'HH:mm'))
                    elif isinstance(widget,(QDoubleSpinBox,BallDiameterField)):
                        widget.setValue(value)
                    elif isinstance(widget, ModernSpinBox):
                        widget.setValue(value)
                        widget.sync_steps()
                        control=widget.parentWidget()
                        if isinstance(control,NumericControl):control.slider.setValue(value)
                    else:
                        widget.setChecked(value)
                    widget.blockSignals(blocked)
            if index == SIZE:
                self.fields['resource_ball_diameter'].sync_height()
            elif index == 4:
                self.color.setText(draft['text'])
                self.custom_box.setVisible(self.fields['resource_background'].currentData()=='custom')
                self.sync_halo_fields()
            elif index == CALIBRATION:
                self.sync_limit_labels(self.fields['resource_auto_calibrate'].isChecked())
            elif index == 1:
                from resource_options import TASK_DEVICE_TYPES
                self.task_device_button.setEnabled(any(self.task_fields[k].isChecked() for k in TASK_DEVICE_TYPES))
            elif index == 2:
                for field in ('format','weekday','lunar','festival'):
                    self.fields['resource_clock_'+field].setEnabled(self.fields['resource_clock'].isChecked())
                for kind in INFO_REMINDERS:
                    self.fields['resource_info_width_'+kind].setDisabled(self.fields['resource_info_auto_'+kind].isChecked())
            elif index == FACE:
                self.sync_runner_fields()
                self.fields['resource_face_switch_minutes'].setEnabled(self.fields['resource_face_auto_switch'].isChecked())
            elif index == 7:
                self.weather_cities.setText(draft['text'])
            elif index == STATUS:
                self.sync_weather_reminder_fields()
            elif index == NEWS:
                self.news_feeds.setPlainText(draft['feeds'])
        root = self.tabs.widget(index)
        scroll = root.layout().itemAt(0).widget()
        for form in scroll.findChildren(QFormLayout):
            form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        if self.property('densityApplied'):
            from settings_layout import apply_density, capture_density
            from ui_style import compact_widget_tree
            compact_widget_tree(scroll)
            apply_density(capture_density(scroll), float(self.property('interfaceScale') or .7))
        if index == NEWS:
            self.refresh_news_sources()
        elif index == 3:
            self.sync_ai_tray_fields()
        elif index == 9:
            self.sync_almanac_fields()
        scroll.setVisible(True)
        if draft:
            scroll.verticalScrollBar().setValue(draft['scroll'])

    @staticmethod
    def value(widget):
        if isinstance(widget, ModernComboBox):
            return widget.currentData()
        if isinstance(widget, (ModernSpinBox,QDoubleSpinBox,BallDiameterField)):
            return widget.value()
        if isinstance(widget, QLineEdit):
            return widget.text().strip()
        if isinstance(widget, QTimeEdit):
            return widget.time().toString('HH:mm')
        return widget.isChecked()

    def sync_weather_reminder_fields(self, *_):
        tomorrow = self.fields['resource_weather_tomorrow_alert']
        self.fields['resource_weather_tomorrow_time'].setEnabled(tomorrow.isChecked())

    def sync_limit_labels(self,enabled):
        from hardware_calibration import REFERENCE_MAX
        for key in REFERENCE_MAX:
            field=self.limit_fields[key]
            field.setSpecialValueText(field.property('automaticLimitText') if enabled else '未设置')

    def snapshot_page(self, index):
        stores = {'fields': {key: self.value(self.fields[key]) for key in self.field_pages[index] if key in self.fields}}
        for name in self.page_stores.get(index, ()):
            stores[name] = {key: self.value(widget) for key, widget in dict.items(getattr(self, name))}
        text = self.color.text() if index == 4 else self.weather_cities.text() if index == 7 else ''
        scroll = self.tabs.widget(index).layout().itemAt(0).widget().verticalScrollBar().value()
        self.drafts[index] = dict(stores=stores, text=text, scroll=scroll)
        if index == NEWS:
            self.drafts[index]['feeds'] = self.news_feeds.toPlainText()

    def show_page(self, index):
        if index >= 0 and self.nav.currentItem() is not self.nav_items[index]:
            self.nav.setCurrentItem(self.nav_items[index])
        for previous in tuple(self.loaded):
            if previous == index:
                continue
            self.snapshot_page(previous)
            fields = {key: self.fields.pop(key) for key in self.field_pages[previous] if key in self.fields}
            widgets = {'fields': fields}
            for name in self.page_stores.get(previous, ()):
                store = getattr(self, name)
                widgets[name] = dict.copy(store)
                store.clear()
            self.loaded.remove(previous)
            # Keep one form for backtracking, outside the active stores.
            # Data-dependent choices and cross-page previews must be rebuilt.
            if previous not in (3, 4, 5, 7, FACE, STATUS, NEWS):
                self._previous_page[previous] = widgets
                continue
            if previous == 4:
                self.color = None
                self.swatches = {}
            elif previous == 7:
                self.weather_cities = None
            elif previous == NEWS:
                self.news_feeds = None
                self.news_source_list = None
            self.discard_page(previous)
        if index >= 0:
            self.ensure_page(index)
        while len(self._previous_page) > 1:
            self.discard_page(next(iter(self._previous_page)))

    def discard_page(self, index):
        self._previous_page.pop(index, None)
        scroll = self.tabs.widget(index).layout().takeAt(0).widget()
        scroll.hide()
        scroll.deleteLater()

    def __init__(self,service,initial_page=0):
        budget=getattr(service.runtime,'memory_budget',None)
        if budget:budget.prepare_settings()
        super().__init__(None,Qt.Window|Qt.FramelessWindowHint|Qt.WindowMinimizeButtonHint)
        self.setProperty('simpleForms', True)
        self.service=service;cfg=service.cfg
        self.setWindowTitle('灵动胶囊设置 · 大肥鱼Dock');self.resize(740,568)
        self.loaded=set();self.fields=OptionFields(self);self.tints=dict(cfg['resource_tints'])
        self.drafts = {}
        self._previous_page = {}
        self.orders = {}
        self.news_disabled_feeds=set(cfg['resource_news_disabled_feeds'])
        for index, stores in self.page_stores.items():
            for name in stores:
                setattr(self,name,PageFields(self,index))
        from copy import deepcopy
        self.baseline = {key: deepcopy(value) if key.startswith('resource_') else value for key, value in cfg.items()
                         if key.startswith(('resource_', 'panel_'))}
        self.baseline['component_idle_fade'] = dict(cfg['component_idle_fade'])
        box=QVBoxLayout(self);box.addWidget(SettingsHeader(self,'灵动胶囊设置'))
        content = QHBoxLayout()
        content.setSpacing(16)
        box.addLayout(content,1)
        self.nav = SettingsNavigation()
        self.nav.setAccessibleName('灵动胶囊设置分类')
        rail=QVBoxLayout()
        from PyQt5.QtWidgets import QShortcut
        from PyQt5.QtGui import QKeySequence
        from settings_quick import resource_options
        self.quick_fields = resource_options()
        self.category_query=QLineEdit()
        self.category_query.setPlaceholderText('查找设置   Ctrl+F')
        for shortcut in ('Ctrl+K', 'Ctrl+F'):
            QShortcut(QKeySequence(shortcut), self, activated=self.focus_search)
        QShortcut(QKeySequence('Ctrl+S'), self, activated=self.commit)
        self.category_query.setAccessibleName('查找胶囊设置分类')
        self.category_query.setClearButtonEnabled(True)
        self.category_query.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        rail.addWidget(self.category_query)
        self.empty_categories=QLabel('没有匹配的分类')
        self.empty_categories.setProperty('role','muted')
        self.empty_categories.hide()
        rail.addWidget(self.empty_categories)
        rail.addWidget(self.nav,1)
        content.addLayout(rail)
        self.tabs = QStackedWidget()
        content.addWidget(self.tabs,1)
        for _ in PAGE_NAMES:
            self.tabs.addWidget(QWidget())
        self.nav_items = {}
        for group, rows in CAPSULE_SECTIONS:
            self.nav.add_group(group)
            for index,title,icon,words in rows:
                item=self.nav_items[index]=self.nav.add_page(title,icon,index)
                extra = ' '.join(opt.title+' '+opt.keywords for opt in self.quick_fields.values()
                                 if opt.target == f'@editor/resource/{index}')
                item.setData(Qt.UserRole+2,group+' '+title+' '+words+' '+extra)
        self.category_query.textChanged.connect(self.filter_categories)
        self.category_query.returnPressed.connect(self.open_first_match)

        def page(index):
            scroll=QScrollArea(self.tabs.widget(index))
            scroll.hide()
            scroll.setFrameShape(QFrame.NoFrame);scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            part=QWidget();layout=QVBoxLayout(part);scroll.setWidget(part)
            layout.setContentsMargins(2,2,9,5)
            layout.setSpacing(13)
            root = self.tabs.widget(index)
            outer = root.layout()
            if outer is None:
                outer = QVBoxLayout(root)
                outer.setContentsMargins(0, 0, 0, 0)
            outer.addWidget(scroll)
            heading=QLabel(PAGE_NAMES[index])
            heading.setProperty('role','group-title')
            layout.addWidget(heading)
            return layout
        def combo(form,key,title,options,value,store,companion=None):
            field=ModernComboBox(form.parentWidget())
            for label,data in options:field.addItem(label,data)
            field.setCurrentIndex(max(0,field.findData(value)));field.setAccessibleName(title)
            if companion is None:
                form.addRow(title,field)
            else:
                row=QHBoxLayout();row.addWidget(field,1);row.addWidget(companion);form.addRow(title,row)
            store[key]=field;return field
        def spin(form,key,title,low,high,value,store):
            field=ModernSpinBox(form.parentWidget());field.setRange(low,high);field.setValue(value);field.setAccessibleName(title)
            form.addRow(title,field);store[key]=field;return field
        def hardware_picker(form, key, title, metric):
            field = DevicePicker(self.service, metric, cfg[key])
            field.setAccessibleName(title)
            form.addRow(title, field)
            self.fields[key] = field
        def check(title,on):
            field=ModernCheckBox(title);field.setChecked(on);return field

        def metric_groups(layout,enabled,store,prefix=''):
            for title,keys in RESOURCE_GROUPS:
                items=[k for k in keys if k in enabled]
                if not items:continue
                heading=QLabel(title);heading.setProperty('role','group-title');layout.addWidget(heading)
                grid=QGridLayout();layout.addLayout(grid)
                for i,key in enumerate(items):
                    field=check(METRICS[key],enabled[key])
                    store[prefix+key]=field;grid.addWidget(field,i//3,i%3)
                for col in range(3):grid.setColumnStretch(col,1)

        def build_0():
            layout=page(0)
            desktop=section(layout,'显示与层级')
            self.fields['resource_enabled']=check('显示灵动胶囊',cfg['resource_enabled']);desktop.addWidget(self.fields['resource_enabled'])
            self.fields['resource_idle_fade']=check('在桌面空闲 6 秒后淡化',cfg['resource_idle_fade'])
            desktop.addWidget(self.fields['resource_idle_fade'])
            form=QFormLayout();desktop.addLayout(form)
            combo(form,'resource_open_page','展开后默认页面',[(label,key) for key,label in OPEN_PAGES.items()],cfg['resource_open_page'],self.fields)
            combo(form,'resource_layer','桌面层级',[('置顶','top'),('置底','bottom')],cfg['resource_layer'],self.fields)
            combo(form,'resource_click_through','鼠标穿透',CHOICES,individual(cfg,'resource'),self.fields)
            combo(form,'resource_fold','收起形态',[('胶囊','pill'),('圆球','ball'),('方条','bar')],cfg['resource_fold'],self.fields)
            taskbar=section(layout,'任务栏固定')
            pinned=check('收起时固定到任务栏',cfg['resource_capsule_taskbar'])
            self.fields['resource_capsule_taskbar']=pinned;taskbar.addWidget(pinned)
            form=QFormLayout();taskbar.addLayout(form)
            position=combo(form,'resource_capsule_taskbar_position','固定位置',[(label,key) for key,label in CAPSULE_TASKBAR_POSITIONS.items()],
                           cfg['resource_capsule_taskbar_position'],self.fields)
            position.setEnabled(pinned.isChecked());pinned.toggled.connect(position.setEnabled)
            hint=QLabel('拖动胶囊可调整固定位置。任务栏空位不足时，胶囊暂留桌面。')
            hint.setObjectName('Subtle');hint.setWordWrap(True);taskbar.addWidget(hint)
            behavior=section(layout,'展开与收起')
            form=QFormLayout();behavior.addLayout(form)
            combo(form,'resource_expand_mode','展开方式',[('鼠标移入展开','hover'),('仅点击展开','click')],cfg['resource_expand_mode'],self.fields)
            spin(form,'resource_delay','收起延迟（秒）',1,30,cfg['resource_delay'],self.fields)
            self.fields['resource_auto_hide']=check('鼠标离开后收起',cfg['resource_auto_hide'])
            behavior.addWidget(self.fields['resource_auto_hide'])
            layout.addStretch()

        def build_1():
            layout=page(1)
            bar=section(layout,'位置与文字')
            self.fields['resource_taskbar']=check('显示任务栏监控',cfg['resource_taskbar']);bar.addWidget(self.fields['resource_taskbar'])
            placement_form=QFormLayout();bar.addLayout(placement_form)
            combo(placement_form,'resource_taskbar_position','任务栏位置',[('靠左','left'),('居中','center'),('靠右','right')],cfg['resource_taskbar_position'],self.fields)
            from resource_options import TASKBAR_LAYERS
            combo(placement_form,'resource_taskbar_layer','显示层级',[(title,key) for key,title in TASKBAR_LAYERS.items()],cfg['resource_taskbar_layer'],self.fields)
            combo(placement_form,'resource_taskbar_click_through','鼠标穿透',CHOICES,individual(cfg,'taskbar'),self.fields)
            combo(placement_form,'resource_task_content_mode','文字与方块',CONTENT_MODES,cfg['resource_task_content_mode'],self.fields)
            self.fields['resource_task_threshold']=check('按阈值显示彩色读数',cfg['resource_task_threshold']);bar.addWidget(self.fields['resource_task_threshold'])
            self.fields['resource_task_threshold'].setToolTip('实时上传用橙色，下载用蓝色。启用后，上传达到提示阈值时箭头和数值变为柠檬黄，达到警戒阈值时数值变红。')
            spin(placement_form,'resource_task_font','字体大小（像素）',2,24,cfg['resource_task_font'],self.fields)
            bar=section(layout,'音乐组件')
            self.fields['resource_task_music']=check('横向任务栏显示音乐（封面、控制与律动）',cfg['resource_task_music']);bar.addWidget(self.fields['resource_task_music'])
            self.fields['resource_task_music_colorful']=check('音乐多彩样式（频谱与进度线）',cfg['resource_task_music_colorful']);bar.addWidget(self.fields['resource_task_music_colorful'])
            media_grid=QGridLayout();bar.addLayout(media_grid)
            for i,(key,title) in enumerate(TASK_MEDIA_PARTS.items()):
                field=check(title,key in cfg['resource_task_media_parts']);self.task_media_fields[key]=field;media_grid.addWidget(field,i//3,i%3)
            note=QLabel('可只保留频谱或封面图标；关闭的组件让出空间，全部取消则只显示资源读数。');note.setWordWrap(True);bar.addWidget(note)
            bar=section(layout,'任务栏读数')
            form=QFormLayout();bar.addLayout(form)
            combo(form,'resource_task_readout_mode','默认设备显示',[('常规读数','multi'),('同一指标轮换设备','single')],cfg['resource_task_readout_mode'],self.fields)
            spin(form,'resource_task_rotate_interval','设备轮换间隔（秒）',*COMPACT_ROTATE_INTERVAL_RANGE,cfg['resource_task_rotate_interval'],self.fields)
            metric_groups(bar,{k:k in cfg['resource_task_metrics'] for k in TASK_METRICS},self.task_fields)
            chooser=button('配置各指标的固定设备或轮换范围…',self.edit_task_devices);bar.addWidget(chooser)
            bar.addWidget(button('编辑读数英文名称…',lambda:self.tabs.setCurrentIndex(READOUT_NAMES)))
            self.task_device_button=chooser
            from resource_options import TASK_DEVICE_TYPES
            choices=[self.task_fields[k] for k in TASK_DEVICE_TYPES]
            def update_chooser():
                chooser.setEnabled(any(field.isChecked() for field in choices))
            for field in choices:field.toggled.connect(update_chooser)
            update_chooser()
            bar.addWidget(button('监控列排序…', lambda: self.edit_order('resource_task_order', TASK_COLUMN_NAMES)))
            layout.addStretch()

        def build_2():
            layout=page(2)
            info=section(layout,'文字提醒宽度')
            form=QFormLayout();info.addLayout(form)
            for kind,(title,_) in INFO_REMINDERS.items():
                key='resource_info_width_'+kind
                field=self.fields[key]=ModernSpinBox()
                field.setRange(*INFO_WIDTH_RANGE);field.setValue(cfg[key]);field.setSuffix(' px')
                field.setAccessibleName(title+'宽度上限')
                auto_key='resource_info_auto_'+kind
                auto=self.fields[auto_key]=check('自适应',cfg[auto_key])
                auto.setAccessibleName(title+'自适应宽度')
                auto.setToolTip('按同一行的剩余空间显示完整标题，空间不足时缩短。')
                field.setDisabled(auto.isChecked());auto.toggled.connect(field.setDisabled)
                row=QHBoxLayout();row.addWidget(field,1);row.addWidget(auto);form.addRow(title,row)
            readouts=section(layout,'收起时显示的项目')
            form=QFormLayout();readouts.addLayout(form)
            combo(form,'resource_compact_readout_mode','资源显示方式',[('单项轮换','single'),('多项并排','multi')],cfg['resource_compact_readout_mode'],self.fields)
            tools=QHBoxLayout()
            hint=QLabel('资源读数共用一个排序位置。并排时空间不足可翻页。');hint.setWordWrap(True)
            tools.addWidget(hint,1)
            tools.addWidget(button('显示顺序…',self.edit_compact_order))
            readouts.addLayout(tools)
            for title,keys in COMPACT_GROUPS:
                heading=QLabel(title);heading.setProperty('role','group-title');readouts.addWidget(heading)
                grid=QGridLayout();readouts.addLayout(grid)
                for i,key in enumerate(keys):
                    if key in COMPACT_CONTENT:
                        option=COMPACT_CONTENT[key]
                        field=check(PINNABLE[key],cfg[option]);self.fields[option]=field
                    else:
                        field=check(COMPACT_ITEMS[key],key in cfg['resource_compact_metrics']);self.compact_fields[key]=field
                    grid.addWidget(field,i//3,i%3)
            clock=section(layout,'日期与时间')
            show_clock=check('显示日期或时间',cfg['resource_clock'])
            self.fields['resource_clock']=show_clock;clock.addWidget(show_clock)
            form=QFormLayout();clock.addLayout(form)
            clock_format=combo(form,'resource_clock_format','显示格式',[(label,key) for key,(label,_) in COMPACT_CLOCK_FORMATS.items()],
                               cfg['resource_clock_format'],self.fields)
            clock_format.setEnabled(show_clock.isChecked());show_clock.toggled.connect(clock_format.setEnabled)
            from compact_clock import CALENDAR_OPTIONS
            details = QHBoxLayout()
            for suffix, title in CALENDAR_OPTIONS.items():
                key = 'resource_clock_' + suffix
                field = self.fields[key] = check(title, cfg[key])
                details.addWidget(field)
                field.setEnabled(show_clock.isChecked())
                show_clock.toggled.connect(field.setEnabled)
            details.addStretch()
            form.addRow('日期行内容', details)
            layout.addStretch()

        def build_3():
            layout=page(3)
            deck=section(layout,'AI 用量')
            price_actions=QHBoxLayout()
            price_actions.addWidget(button('自定义用量接口…',self.gateway_connections))
            price_actions.addWidget(button('模型计价…',self.model_prices))
            deck.addLayout(price_actions)
            for key,title in [('resource_ai','桌面 AI 额度与用量'),('resource_ai_tray','独立 AI 用量托盘图标'),
                              ('resource_compact_codex_speed','收起胶囊显示 Codex 上轮输出速度（保留额度环）'),
                              ('resource_ai_price_auto','启用 AI 用量时，每天自动更新模型价格'),
                              ('resource_quota_alert','额度剩余降至 40% / 20% 时提醒')]:
                self.fields[key]=check(title,cfg[key]);deck.addWidget(self.fields[key])
            provider_grid=QGridLayout();deck.addLayout(provider_grid)
            for i,key in enumerate(AI_PROVIDERS):
                field=check(AI_PROVIDER_NAMES.get(key,key),key in cfg['resource_ai_providers'])
                self.ai_fields[key]=field;provider_grid.addWidget(field,i//3,i%3)
            info=QLabel('最多选择 7 个工具。Codex 按本机会话统计用量和参考费用，官方额度按账号显示。');info.setWordWrap(True);deck.addWidget(info)
            from deck_runtime import installed_runtime,private_runtime,RUNTIME_URL
            bundled=private_runtime()
            runtime_label=('正在使用便携包自带的 .NET 10 桌面运行库' if bundled else
                           '已检测到 .NET 10 桌面运行库' if installed_runtime() else 'AI / 音乐需要安装 .NET 10 桌面运行库（x64）')
            runtime_note=QLabel(runtime_label);runtime_note.setWordWrap(True);deck.addWidget(runtime_note)
            from PyQt5.QtGui import QDesktopServices
            from PyQt5.QtCore import QUrl
            deck.addWidget(button('打开运行库下载页',lambda:QDesktopServices.openUrl(QUrl(RUNTIME_URL))))
            tray=section(layout,'托盘显示')
            tray_form=QFormLayout();tray.addLayout(tray_form)
            draft=self.drafts.get(3, {}).get('stores', {})
            values=draft.get('fields', cfg)
            mode=combo(tray_form,'resource_ai_tray_mode','显示方式',[('自动 · 最多三环','auto'),('固定 · 单项','fixed')],
                       values['resource_ai_tray_mode'],self.fields)
            provider=combo(tray_form,'resource_ai_tray_provider','固定工具',[],'',self.fields)
            combo(tray_form,'resource_ai_tray_metric','固定额度',[],'',self.fields)
            note=QLabel('彩色表示剩余额度，浅灰表示本周期内今日已用。自动模式优先显示最短周期，仅有余额时显示金额。')
            note.setProperty('role','muted');note.setWordWrap(True);tray.addWidget(note)
            for key, checked in draft.get('ai_fields', {}).items():
                self.ai_fields[key].setChecked(checked)
            self.refresh_ai_tray_choices(values['resource_ai_tray_provider'], values['resource_ai_tray_metric'])
            provider.currentIndexChanged.connect(self.choose_ai_tray_provider)
            mode.currentIndexChanged.connect(self.sync_ai_tray_fields)
            self.fields['resource_ai_tray'].toggled.connect(self.sync_ai_tray_fields)
            for field in self.ai_fields.values():
                field.toggled.connect(self.refresh_ai_tray_choices)
            layout.addStretch()

        def build_4():
            layout=page(4)
            style=section(layout,'背景材质')
            style_form=QFormLayout();style.addLayout(style_form)
            from appearance_presets import APPEARANCE_SOURCES
            source=combo(style_form,'resource_background','外观来源',[*APPEARANCE_SOURCES, ('跟随桌面收纳','global')],cfg['resource_background'],self.fields)
            combo(style_form,'resource_content_mode','文字与方块',CONTENT_MODES,cfg['resource_content_mode'],self.fields)
            backdrop=combo(style_form,'resource_backdrop_mode','玻璃背景',BACKDROP_MODES,cfg['resource_backdrop_mode'],self.fields)
            backdrop.setToolTip(BACKDROP_HINT)
            transparency=ModernSpinBox();transparency.setRange(0,100);transparency.setSuffix('%')
            transparency.setValue(cfg['resource_card_transparency']);transparency.setAccessibleName('卡底透底')
            control=NumericControl(transparency)
            control.setToolTip('默认 20%。数值越高，透出的胶囊底色越多。')
            style_form.addRow('卡底透底',control);self.fields['resource_card_transparency']=transparency
            self.custom_box=QWidget();custom=QFormLayout(self.custom_box);custom.setContentsMargins(0,0,0,0);style.addWidget(self.custom_box)
            saved=cfg['resource_appearance'] or background(cfg)
            combo(custom,'material','材质',material_choices(saved['material']),saved['material'],self.custom_fields)
            combo(custom,'theme','明暗模式',COLOR_MODES,saved['theme'],self.custom_fields)
            color_line=QHBoxLayout();self.color=QLineEdit(saved['color']);self.color.setPlaceholderText('#RRGGBB');self.color.setAccessibleName('背景主题色')
            color_line.addWidget(self.color,1);color_line.addWidget(button('选择',self.pick_background))
            color_line.addWidget(button('默认',self.color.clear));custom.addRow('主题色',color_line)
            chips=QHBoxLayout()
            for title,rgb in THEME_COLORS:chips.addWidget(ColorSwatch(self.color,title,rgb,self.custom_box))
            chips.addStretch();custom.addRow('',chips)
            for key,title,low,high in [('opacity','不透明度（%）',0,100),('blur','模糊强度',0,30),('highlight','高光（%）',0,100)]:
                spin(custom,key,title,low,high,saved[key],self.custom_fields)
            self.custom_box.setVisible(source.currentData()=='custom')
            source.currentIndexChanged.connect(lambda:self.custom_box.setVisible(source.currentData()=='custom'))
            badge_section=section(layout,'收起徽标与小方块')
            badge_form=QFormLayout();badge_section.addLayout(badge_form)
            strength=ModernSpinBox();strength.setRange(0,100)
            strength.setValue(cfg['resource_badge_strength']);strength.setAccessibleName('徽标与方块底色强度')
            strength_control=NumericControl(strength)
            strength_control.setToolTip('数值越高，徽标与小方块的底色越浓。0% 为透明。')
            badge_form.addRow('底色强度（%）',strength_control)
            self.fields['resource_badge_strength']=strength
            scheme=self.drafts.get(STATUS,{}).get('stores',{}).get('fields',{}).get('resource_device_palette',cfg['resource_device_palette'])
            badge_section.addWidget(BadgeFillPreview(strength,scheme))
            style=section(layout,'图表颜色与光环')
            graph=QFormLayout();style.addLayout(graph)
            combo(graph,'resource_palette','图表配色',[('跟随整体','theme'),('活力原色','vivid'),('自定义','custom')],cfg['resource_palette'],self.fields)
            colors=QHBoxLayout();style.addLayout(colors);self.swatches={}
            for key,title in [('cpu','CPU'),('memory','内存'),('network','网速'),('gpu','GPU')]:
                b=QPushButton(title);b.clicked.connect(lambda checked=False,key=key:self.choose(key));colors.addWidget(b);self.swatches[key]=b
            self.color_preview()
            from resource_compact import HALO_RAINBOW, halo_default_color
            from settings_field_editors import color_editor
            from spectrum_effects import color_strip_icon, palette_icon
            from spectrum_palettes import SPECTRUM_PALETTES
            self.fields['resource_halo']=check('流动光环',cfg['resource_halo'])
            style.addWidget(self.fields['resource_halo'])
            halo=QFormLayout();style.addLayout(halo)
            mode=combo(halo,'resource_halo_color_mode','光环配色',HALO_COLOR_MODES,cfg['resource_halo_color_mode'],self.fields)
            mode.setItemIcon(mode.findData('rainbow'),color_strip_icon(tuple(c.name() for c in HALO_RAINBOW)))
            for key in SPECTRUM_PALETTES:
                mode.setItemIcon(mode.findData(key),palette_icon(key))
            default=halo_default_color(cfg,self.service.runtime.dock.is_light())
            editor,mono=color_editor(self,'光环单色',default)
            mono.setText(cfg['resource_halo_mono_color'])
            self.fields['resource_halo_mono_color']=mono
            halo.addRow('光环单色',editor)
            combo(halo,'resource_halo_speed','光环流动速度',[(title,key) for key,(title,_) in HALO_SPEEDS.items()],cfg['resource_halo_speed'],self.fields)
            self.fields['resource_halo'].toggled.connect(self.sync_halo_fields)
            mode.currentIndexChanged.connect(self.sync_halo_fields)
            mono.textChanged.connect(self.sync_halo_fields)
            self.sync_halo_fields()
            layout.addStretch()

        def build_5():
            layout=page(5)
            traffic = section(layout,'应用实时流量')
            key = 'resource_app_traffic_auto_start'
            self.fields[key] = check('启动 Dock 时自动开始记录',cfg[key])
            traffic.addWidget(self.fields[key])
            hint = QLabel('下次启动 Dock 时生效。可在「流量」页手动开始或停止本次记录。')
            hint.setWordWrap(True)
            traffic.addWidget(hint)
            readouts=section(layout,'资源读数')
            form=QFormLayout();readouts.addLayout(form)
            combo(form,'resource_interval','采样间隔',[(str(s)+' 秒',s) for s in (1,2,5)],cfg['resource_interval'],self.fields)
            combo(form,'resource_memory_format','内存显示',[('占用率（%）','percent'),('已用容量（GB）','used')],cfg['resource_memory_format'],self.fields)
            combo(form,'resource_gpu_memory_format','显存显示',[('已用容量','used'),('占用率','percent')],cfg['resource_gpu_memory_format'],self.fields)
            self.fields['resource_hide_unavailable']=check('隐藏未提供读数的传感器',cfg['resource_hide_unavailable'])
            readouts.addWidget(self.fields['resource_hide_unavailable'])
            metric_groups(readouts,{k:cfg['resource_'+k] for k in METRICS if k!='bluetooth'},self.fields,'resource_')
            readouts.addWidget(button('编辑读数英文名称…',lambda:self.tabs.setCurrentIndex(READOUT_NAMES)))
            devices = section(layout, '硬件与传感器')
            fan_form=QFormLayout();devices.addLayout(fan_form)
            picker=FanPicker(self.service,cfg['resource_fan_channel']);picker.setAccessibleName('风扇显示通道')
            self.fields['resource_fan_channel']=picker;fan_form.addRow('风扇显示通道',picker)
            for role,title in (('cpu_fan','CPU 风扇接线'),('cpu_pump','水泵接线'),('board_fan','机箱风扇接线'),('board_temp','主板温度测点')):
                key='resource_'+role+'_sensor'
                picker=FanPicker(self.service,cfg[key],role);picker.setAccessibleName(title)
                self.fields[key]=picker;fan_form.addRow(title,picker)
            fan_hint=QLabel('编号风扇按实测转速自动识别。知道主板接线时，可在上方指定对应测点。')
            fan_hint.setWordWrap(True);devices.addWidget(fan_hint)
            from pawnio_setup import installed
            version = installed()
            driver = QHBoxLayout()
            readouts.addLayout(driver)
            driver.addWidget(QLabel(f'PawnIO {version} 已安装' if version else 'PawnIO 未安装（可选）'), 1)
            driver.addWidget(button('保存离线安装包…', self.export_driver))
            if not version:
                hint = QLabel('监控继续显示可读取的数据。需要 PawnIO 时，可将离线安装包交给管理员。')
                hint.setWordWrap(True)
                readouts.addWidget(hint)
            form = QFormLayout();devices.addLayout(form)
            for key, title in (('gpu', 'GPU'), ('network', '网速'), ('disk_activity', '磁盘'), ('display', '显示器')):
                hardware_picker(form, MONITOR_DEVICES[key], title, key)
            hint = QLabel('胶囊、资源卡和任务栏共用设备选择。磁盘读写取同一块磁盘，网速可选已连接网卡汇总或最活跃网卡。')
            hint.setWordWrap(True);devices.addWidget(hint)
            note = QLabel('显示器选择用于亮度和桌面更新帧率。应用帧率按应用读取。')
            note.setWordWrap(True);devices.addWidget(note)
            peripherals=section(layout,'外设电量')
            for key,title in [('resource_bluetooth','在资源卡片和胶囊中显示蓝牙设备'),('resource_bt_tray','显示外设电量托盘图标')]:
                self.fields[key]=check(title,cfg[key]);peripherals.addWidget(self.fields[key])
            profiles=self.orders.get('resource_peripheral_profiles',cfg['resource_peripheral_profiles'])
            device_row=QHBoxLayout()
            count=QLabel(f'已添加 {len(profiles)} 台设备' if profiles else '尚未添加 2.4G 外设')
            count.setWordWrap(True)
            device_row.addWidget(count,1)
            device_row.addWidget(button('管理 2.4G 设备…',lambda:self.edit_peripherals(count)))
            peripherals.addLayout(device_row)
            layout.addStretch()

        def build_calibration():
            from hardware_calibration import REFERENCE_MAX
            from resource_status import default_limit
            layout=page(CALIBRATION)
            thresholds=section(layout,'读数字色')
            self.fields['resource_threshold']=check('按阈值改变读数颜色',cfg['resource_threshold'])
            thresholds.addWidget(self.fields['resource_threshold'])
            tip=QLabel('胶囊和资源卡使用此开关。任务栏可在「任务栏监控」单独开启阈值字色。')
            tip.setWordWrap(True);thresholds.addWidget(tip)
            rates=section(layout,'网速与磁盘读写')
            grid=QGridLayout();rates.addLayout(grid)
            for i,title in enumerate(('速率','提示（MB/s）','警戒（MB/s）')):grid.addWidget(QLabel(title),0,i)
            for i,(key,title) in enumerate((('net_down','网络下载'),('net_up','网络上传'),('disk_read','磁盘读取'),('disk_write','磁盘写入')),1):
                grid.addWidget(QLabel(title),i,0)
                for j,value in enumerate(cfg['resource_rate_bands'].get(key,RATE_BANDS[key])):
                    field=QDoubleSpinBox();field.setRange(.01,100000);field.setDecimals(2);field.setValue(value)
                    field.setAccessibleName(title+('提示阈值','警戒阈值')[j]);grid.addWidget(field,i,j+1)
                    self.rate_fields[(key,j)]=field
            hardware=section(layout,'硬件最大值')
            automatic=check('根据实测峰值自动校准',cfg['resource_auto_calibrate'])
            self.fields['resource_auto_calibrate']=automatic
            hardware.addWidget(automatic)
            hint=QLabel('手动上限优先。自动模式根据连续采样学习本机峰值，读数达到上限的 60% 变黄、80% 变红。')
            hint.setWordWrap(True);hardware.addWidget(hint)
            limits_form=QFormLayout();hardware.addLayout(limits_form)
            peaks=getattr(self.service,'hardware_peaks',None)
            for key in REFERENCE_MAX:
                field=spin(limits_form,key,METRICS[key]+'（'+SENSOR_UNITS[key]+'）',0,100000,cfg['resource_limits'].get(key,0),self.limit_fields)
                peak=peaks.values.get(peaks.scope(cfg,key)) if peaks else None
                automatic_text=f'自动 · 实测峰值 {peak}' if peak else f'自动 · 参考值 {REFERENCE_MAX[key]}'
                field.setProperty('automaticLimitText',automatic_text)
                field.setSpecialValueText(automatic_text if automatic.isChecked() else '未设置')
            automatic.toggled.connect(self.sync_limit_labels)
            other=section(layout,'温度与电压上限')
            limits_form=QFormLayout();other.addLayout(limits_form)
            for key,unit in SENSOR_UNITS.items():
                if key not in REFERENCE_MAX and key!='gpu_memory':
                    spin(limits_form,key,METRICS[key]+'（'+unit+'）',0,100000,cfg['resource_limits'].get(key,default_limit(key)),self.limit_fields)
            layout.addStretch()

        def build_6():
            layout=page(6)
            interaction=section(layout,'吸附与拖动')
            for key,title in [('resource_geometry_locked','锁定位置和大小'),('resource_edge_snap','屏幕边缘吸附'),('resource_edge_hide','贴边隐藏为光条，有新提醒时短暂显示收起胶囊'),('resource_peer_snap','相邻卡片吸附'),
                              ('resource_liquid','液态拉伸、断开水滴与贴边圆角')]:
                self.fields[key]=check(title,cfg[key]);interaction.addWidget(self.fields[key])
            hint=QLabel('吸附距离在总设置的「桌面卡片与收纳」中调整。')
            hint.setWordWrap(True);interaction.addWidget(hint)
            covering=section(layout,'应用窗口前收起')
            form=QFormLayout();covering.addLayout(form)
            combo(form,'resource_app_fold','收起样式',[('光条','light'),('圆球','ball'),('关闭','off')],cfg['resource_app_fold'],self.fields)
            hint=QLabel('胶囊置顶并覆盖应用时生效。光条贴在胶囊原位置的上沿。新提醒显示 5 秒。返回桌面时只显示收起胶囊。')
            hint.setWordWrap(True);covering.addWidget(hint)
            layout.addStretch()

        def build_7():
            layout=page(7)
            daily=section(layout,'天气与空气质量')
            self.fields['resource_weather']=check('显示天气',cfg['resource_weather'])
            daily.addWidget(self.fields['resource_weather'])
            self.fields['resource_weather_location']=check('自动定位当前城市',cfg['resource_weather_location'])
            self.fields['resource_weather_location'].setToolTip('启动及跨日后在后台获取位置。')
            daily.addWidget(self.fields['resource_weather_location'])
            daily.addWidget(button('Windows 位置设置',lambda:QDesktopServices.openUrl(QUrl('ms-settings:privacy-location'))))
            self.fields['resource_weather_alert_sound']=check('异常天气提示音',cfg['resource_weather_alert_sound'])
            daily.addWidget(self.fields['resource_weather_alert_sound'])
            daily.addWidget(QLabel('天气城市（最多 6 个，以逗号分隔）'))
            self.weather_cities=QLineEdit('，'.join(cfg['resource_weather_cities']));self.weather_cities.setAccessibleName('天气城市');daily.addWidget(self.weather_cities)
            weather_form=QFormLayout();daily.addLayout(weather_form)
            spin(weather_form,'resource_weather_warning_hours','预警显示时长（小时）',1,168,cfg['resource_weather_warning_hours'],self.fields)
            self.fields['resource_weather_warning_hours'].setToolTip('从发布或更新起计算。官方提前解除或到期时，提醒随之结束。')
            combo(weather_form,'resource_weather_days','天气范围',[('昨天、今天、明天',3),('未来一周（今天起 7 天）',7),('仅今天',1),('今天、明天',2),('今天起 4 天',4),('今天起 5 天',5),('今天起 6 天',6)],cfg['resource_weather_days'],self.fields)
            combo(weather_form,'resource_air_source','空气质量来源',[('Open-Meteo 自动','auto'),('CAMS 全球小时数据','cams'),('和风天气','qweather')],cfg['resource_air_source'],self.fields)
            from weather_connection import edit_connection
            daily.addWidget(button('和风天气连接…',lambda:edit_connection(self,self.service)))
            weather=section(layout,'收起天气温度颜色')
            form=QFormLayout();weather.addLayout(form)
            labels=('深蓝低于（℃）','绿色从（℃）开始','黄色高于（℃）','红色高于（℃）')
            for index,(label,value) in enumerate(zip(labels,cfg['resource_weather_thresholds'])):
                spin(form,index,label,-80,80,value,self.weather_threshold_fields)
            hint=QLabel('深蓝和绿色之间使用浅蓝。分界值按从低到高排列。')
            hint.setWordWrap(True);weather.addWidget(hint)
            layout.addStretch()

        def build_8():
            layout=page(8)
            placement=section(layout,'胶囊栏目顺序')
            placement.addWidget(button('调整胶囊栏目顺序…',lambda:self.edit_order('resource_component_order',CAPSULE_PAGES)))
            hint=QLabel('已开启的组件可选择显示在胶囊或独立桌面卡片中。应用收纳卡片独立管理。')
            hint.setWordWrap(True);placement.addWidget(hint)
            for title,keys in PLACEMENT_GROUPS:
                placement=section(layout,title)
                form=QFormLayout();placement.addLayout(form)
                for key in keys:
                    label='番茄钟与喝水' if key=='pomodoro' else PLACED_COMPONENTS[key]
                    fade=None
                    if key not in DESKTOP_COMPONENTS:
                        from idle_fade_options import HINT, individual as fade_choice
                        fade=check('空闲淡化',fade_choice(cfg,'resource:'+key))
                        fade.setAccessibleName(label+'独立卡片空闲淡化')
                        fade.setToolTip(HINT);self.location_fades[key]=fade
                    combo(form,key,label,[('收入灵动胶囊','capsule'),('独立桌面卡片','desktop')],
                          component_location(cfg,key),self.location_fields,fade)
            layout.addStretch()

        def build_9():
            from resource_calendar_settings import CalendarAccounts

            layout=page(9)
            sounds=section(layout,'声音')
            key='resource_reminder_sound'
            self.fields[key]=check('播放提示音',cfg[key]);sounds.addWidget(self.fields[key])
            agenda=section(layout,'日程与账号')
            self.fields['resource_agenda']=check('显示日程',cfg['resource_agenda'])
            agenda.addWidget(self.fields['resource_agenda'])
            key='resource_alert_agenda'
            self.fields[key]=check('收起时显示日程提醒',cfg[key]);agenda.addWidget(self.fields[key])
            agenda.addWidget(CalendarAccounts(self.service))
            agenda.addWidget(button('日程账号接入…',self.agenda_connections))
            calendar=section(layout,'节气与节日提醒')
            show = self.fields['resource_alert_almanac'] = check('在收起胶囊中显示',cfg['resource_alert_almanac'])
            calendar.addWidget(show)
            choices=QHBoxLayout()
            for kind,title in ALMANAC_CATEGORIES.items():
                key='resource_almanac_'+kind
                self.fields[key]=check(title,cfg[key]);choices.addWidget(self.fields[key])
                self.fields[key].toggled.connect(self.sync_almanac_fields)
            choices.addStretch();calendar.addLayout(choices)
            timing=QFormLayout();calendar.addLayout(timing)
            key='resource_almanac_interval'
            spin(timing,key,'节日轮换间隔',*COMPACT_ROTATE_INTERVAL_RANGE,cfg[key],self.fields)
            self.fields[key].setSuffix(' 秒')
            show.toggled.connect(self.sync_almanac_fields)
            timers=section(layout,'专注与喝水')
            self.fields['resource_pomodoro']=check('显示番茄钟与喝水提醒',cfg['resource_pomodoro'])
            timers.addWidget(self.fields['resource_pomodoro'])
            for key,title in (('resource_alert_focus','收起时显示专注计时与完成提醒'),
                              ('resource_alert_stopwatch','收起时同步显示正计时'),('resource_alert_alarm','收起时显示下次闹钟与到点提醒'),
                              ('resource_alert_water','收起时显示喝水提醒')):
                self.fields[key]=check(title,cfg[key]);timers.addWidget(self.fields[key])
            layout.addStretch()

        def build_face():
            layout=page(FACE)
            interaction=section(layout,'表情与角色')
            for key,title in [('resource_face','显示表情（收起与展开）'),('resource_face_interactive','表情互动（跟随、眨眼与按压）')]:
                self.fields[key]=check(title,cfg[key]);interaction.addWidget(self.fields[key])
            face_form=QFormLayout();interaction.addLayout(face_form)
            from face_moods import mood_choices
            combo(face_form,'resource_face_mood','表情样式',mood_choices('靠近随机变化'),cfg['resource_face_mood'],self.fields)
            auto_switch = check('定时切换表情', cfg['resource_face_auto_switch'])
            self.fields['resource_face_auto_switch'] = auto_switch
            face_form.addRow(auto_switch)
            spin(face_form, 'resource_face_switch_minutes', '切换间隔（分钟）', *FACE_SWITCH_RANGE,
                 cfg['resource_face_switch_minutes'], self.fields)
            interval = self.fields['resource_face_switch_minutes']
            interval.setEnabled(auto_switch.isChecked())
            auto_switch.toggled.connect(interval.setEnabled)
            spin(face_form,'resource_face_scale','表情大小（%）',60,130,cfg['resource_face_scale'],self.fields)
            from face_role_controls import add_role_controls
            from grok_face_model import DEFAULTS as GROK_DEFAULTS
            role = add_role_controls(self,face_form,self.service.runtime,self.status,cfg['resource_face_role'],
                                     grok_values={key:cfg['resource_'+key] for key in GROK_DEFAULTS},
                                     interactive=self.fields['resource_face_interactive'].isChecked,
                                     auto_switch=auto_switch,interval=interval,
                                     standard_mood=self.fields['resource_face_mood'])
            self.fields['resource_face_role'] = role
            self.fields.update(('resource_'+key,field) for key,field in role.grok_fields.items())
            running=section(layout,'跑步小动物')
            show_runner = check('在收起胶囊显示小动物', cfg['resource_runner_enabled'])
            self.fields['resource_runner_enabled'] = show_runner
            running.addWidget(show_runner)
            form=QFormLayout();running.addLayout(form)
            combo(form,'resource_runner_animal','动物形象',[(label,value) for value,label in RUNNER_ANIMALS.items()],cfg['resource_runner_animal'],self.fields)
            metric = combo(form,'resource_runner_metric','监测指标',[(label,value) for value,label in RUNNER_METRICS.items()],cfg['resource_runner_metric'],self.fields)
            hardware_picker(form, 'resource_runner_device', '监测设备', cfg['resource_runner_metric'])
            combo(form,'resource_runner_speed','奔跑速度',[(label,value) for value,label in RUNNER_SPEEDS.items()],cfg['resource_runner_speed'],self.fields)
            show_runner.toggled.connect(self.sync_runner_fields)
            metric.currentIndexChanged.connect(self.sync_runner_fields)
            self.sync_runner_fields()
            layout.addStretch()

        def build_size():
            layout=page(SIZE)
            compact=section(layout,'尺寸与分页')
            compact_form=QFormLayout();compact.addLayout(compact_form)
            scale = ModernSpinBox()
            scale.setRange(*CAPSULE_CONTENT_SCALE_RANGE)
            scale.setSuffix('%')
            scale.setSingleStep(5)
            scale.setValue(cfg['resource_content_scale'])
            scale.setAccessibleName('胶囊内容缩放')
            control = NumericControl(scale)
            control.setToolTip('100% 为原始大小。文字、徽标、表情、小动物和展开页一起缩放。胶囊外框宽高单独设置。')
            compact_form.addRow('内容缩放', control)
            self.fields['resource_content_scale'] = scale
            self.fields['resource_compact_auto_width']=check('宽度随内容收紧（不超过设定宽度）',cfg['resource_compact_auto_width']);compact.addWidget(self.fields['resource_compact_auto_width'])
            spin(compact_form,'resource_compact_width','胶囊宽度',96,1400,cfg['resource_compact_width'],self.fields)
            height = spin(compact_form,'resource_compact_height','胶囊高度',28,100,cfg['resource_compact_height'],self.fields)
            diameter = BallDiameterField(height,cfg.get('resource_ball_diameter',0))
            self.fields['resource_ball_diameter'] = diameter
            compact_form.addRow('圆球直径',diameter)
            spin(compact_form,'resource_compact_badge_height','色块高度',*COMPACT_BADGE_HEIGHT_RANGE,cfg['resource_compact_badge_height'],self.fields)
            self.fields['resource_compact_badge_height'].setSuffix(' px')
            self.fields['resource_compact_badge_height'].setToolTip('调整收起时的色块和状态图标高度。资源标题和数值保留原有字体与字号，两行的上下位置与日期、时间对齐。')
            spin(compact_form,'resource_expanded_width','展开宽度（各页共用）',260,1000,cfg['resource_expanded_width'],self.fields)
            spin(compact_form,'resource_expanded_height','展开高度（各页共用）',180,800,cfg['resource_expanded_height'],self.fields)
            combo(compact_form,'resource_compact_density','内容密度',[('自动紧凑','auto'),('始终紧凑','dense')],cfg['resource_compact_density'],self.fields)
            self.fields['resource_compact_rings']=check('资源占用环',cfg['resource_compact_rings'])
            compact.addWidget(self.fields['resource_compact_rings'])
            paging = QFormLayout();paging.setHorizontalSpacing(8);compact.addLayout(paging)
            key = 'resource_compact_rotate_interval'
            spin(paging,key,'读数轮换间隔',*COMPACT_ROTATE_INTERVAL_RANGE,cfg[key],self.fields)
            self.fields[key].setSuffix(' 秒')
            zones = QHBoxLayout()
            for zone, key in ZONE_ROTATION_KEYS.items():
                field = self.fields[key] = check(COMPACT_ZONES[zone],cfg[key])
                field.setAccessibleName(COMPACT_ZONES[zone]+'区域自动翻页')
                field.setToolTip('控制该区域的多页内容。资源和节日各自在自己的位置轮换。')
                zones.addWidget(field)
            zones.addStretch()
            paging.addRow('区域自动翻页',zones)
            layout.addStretch()

        def build_status():
            layout=page(STATUS)
            compact=section(layout,'收起时自动提醒')
            for key in ('resource_alert_battery','resource_alert_weather'):
                self.fields[key]=check(REMINDER_OPTIONS[key],cfg[key]);compact.addWidget(self.fields[key])
            weather = self.fields['resource_alert_weather']
            weather.setToolTip('控制胶囊收起时的天气提醒色块。')
            tomorrow = self.fields['resource_weather_tomorrow_alert'] = check('明日天气提醒', cfg['resource_weather_tomorrow_alert'])
            compact.addWidget(tomorrow)
            reminder_time = self.fields['resource_weather_tomorrow_time'] = QTimeEdit()
            reminder_time.setDisplayFormat('HH:mm')
            reminder_time.setButtonSymbols(QTimeEdit.NoButtons)
            reminder_time.setMaximumWidth(110)
            reminder_time.setTime(QTime.fromString(cfg['resource_weather_tomorrow_time'], 'HH:mm'))
            reminder_time.setAccessibleName('明日天气提醒时间')
            reminder_time.setToolTip('按本机时间开始显示，持续到次日 02:00。')
            timing = QFormLayout()
            timing.addRow('提醒时间（本机）', reminder_time)
            compact.addLayout(timing)
            tomorrow.toggled.connect(self.sync_weather_reminder_fields)
            self.sync_weather_reminder_fields()
            devices=section(layout,'键盘与设备状态')
            form=QFormLayout();devices.addLayout(form)
            palette=combo(form,'resource_device_palette','图标配色',[(v,k) for k,v in DEVICE_PALETTES.items()],cfg['resource_device_palette'],self.fields)
            strength=self.drafts.get(4,{}).get('stores',{}).get('fields',{}).get('resource_badge_strength',cfg['resource_badge_strength'])
            devices.addWidget(BadgeFillPreview(strength,palette,devices=True))
            note=QLabel('已选状态在收起时显示图标。状态变化时显示文字，5 秒后收回。')
            note.setWordWrap(True);devices.addWidget(note)
            for kind,title in DEVICE_ALERTS.items():
                key='resource_alert_'+kind
                self.fields[key]=check(title,cfg[key]);devices.addWidget(self.fields[key])
            layout.addStretch()

        def build_music():
            layout=page(MUSIC)
            music=section(layout,'音乐与歌词')
            for key,title in [('resource_music','音乐预览与控制'),('resource_lyrics','同步歌词（允许联网匹配）')]:
                self.fields[key]=check(title,cfg[key]);music.addWidget(self.fields[key])
            music_form=QFormLayout();music.addLayout(music_form)
            combo(music_form,'resource_music_text','收起时显示',[('声音律动','wave'),('歌名','title'),('当前歌词','lyrics')],cfg['resource_music_text'],self.fields)
            combo(music_form,'resource_equalizer','音乐律动',[('声音流动','flow'),('频谱','spectrum')],cfg['resource_equalizer'],self.fields)
            layout.addStretch()

        def build_mail():
            layout=page(MAIL)
            mail=section(layout,'邮件通知')
            for key,title in (('resource_mail','显示邮箱卡片并同步邮件'),('resource_mail_notifications','来信时通知'),
                              ('resource_alert_mail_code','收起时显示验证码方块')):
                self.fields[key]=check(title,cfg[key]);mail.addWidget(self.fields[key])
            form=QFormLayout();mail.addLayout(form)
            interval=ModernSpinBox()
            interval.setRange(*MAIL_INTERVAL_RANGE);interval.setValue(cfg['resource_mail_interval'])
            self.fields['resource_mail_interval']=interval
            form.addRow('刷新周期（秒）',interval)
            from resource_mail_settings import edit_mail_accounts
            mail.addWidget(button('邮箱账号管理…',lambda:edit_mail_accounts(self.service,self)))
            mail=section(layout,'邮箱图标')
            key='resource_mail_icon'
            self.fields[key]=check('收起时显示邮箱图标',cfg[key]);mail.addWidget(self.fields[key])
            layout.addStretch()

        def build_news():
            layout=page(NEWS)
            daily=section(layout,'新闻订阅')
            daily.setAlignment(Qt.AlignTop)
            news_controls=QHBoxLayout()
            self.fields['resource_news']=check('显示新闻订阅',cfg['resource_news'])
            news_controls.addWidget(self.fields['resource_news']);news_controls.addStretch()
            presets=QPushButton('添加内置源')
            presets.setObjectName('NewsFeedPresets');presets.setAutoDefault(False)
            menu=AlignedMenu(presets)
            menu.addAction('添加全部内置源',lambda:self.add_news_sources([url for _,url in NEWS_FEED_PRESETS]))
            menu.addSeparator()
            for name,url in NEWS_FEED_PRESETS:
                menu.addAction(name,lambda checked=False,url=url:self.add_news_sources([url]))
            presets.setMenu(menu);news_controls.addWidget(presets)
            edit_links=QPushButton('编辑链接');edit_links.setAutoDefault(False);edit_links.setCheckable(True)
            news_controls.addWidget(edit_links);daily.addLayout(news_controls)
            self.news_source_list=QListWidget()
            self.news_source_list.setAccessibleName('订阅源开关')
            self.news_source_list.setTextElideMode(Qt.ElideMiddle)
            self.news_source_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.news_source_list.setStyleSheet('QListWidget{padding:2px;} QListWidget::item{min-height:22px;padding:2px 6px;}')
            self.news_source_list.itemChanged.connect(self.toggle_news_source)
            daily.addWidget(self.news_source_list)

            from PyQt5.QtWidgets import QPlainTextEdit
            editor=QWidget();editor_layout=QVBoxLayout(editor);editor_layout.setContentsMargins(0,0,0,0)
            editor_layout.addWidget(QLabel(f'RSS / Atom 订阅链接（每行一个，最多 {MAX_NEWS_FEEDS} 个）'))
            self.news_feeds=QPlainTextEdit('\n'.join(cfg['resource_news_feeds']))
            self.news_feeds.setAccessibleName('新闻订阅链接')
            self.news_feeds.setFixedHeight(82)
            self.news_feeds.textChanged.connect(self.refresh_news_sources)
            editor_layout.addWidget(self.news_feeds);daily.addWidget(editor);editor.hide()
            edit_links.toggled.connect(editor.setVisible)
            layout.addStretch()

        def build_readout_names():
            from resource_labels import LABEL_GROUPS,MAX_LABEL_LENGTH
            layout=page(READOUT_NAMES)
            hint=QLabel('任务栏和收起胶囊共用英文名称，展开后的资源页和流量页显示中文。留空使用默认缩写。')
            hint.setWordWrap(True);layout.addWidget(hint)
            for group,rows in LABEL_GROUPS:
                grid=QGridLayout();section(layout,group).addLayout(grid)
                for index,(key,title,default) in enumerate(rows):
                    field=QLineEdit(cfg['resource_readout_labels'].get(key,''))
                    field.setPlaceholderText(default);field.setMaxLength(MAX_LABEL_LENGTH)
                    field.setClearButtonEnabled(True);field.setAccessibleName(title+'显示名称')
                    label=QLabel(title);label.setBuddy(field)
                    row,col=divmod(index,2)
                    grid.addWidget(label,row,2*col);grid.addWidget(field,row,2*col+1)
                    self.readout_names[key]=field
                grid.setColumnStretch(1,1);grid.setColumnStretch(3,1)
            layout.addStretch()

        self.builders=[build_0,build_1,build_2,build_3,build_4,build_5,build_6,build_7,build_8,build_9,
                       build_face,build_size,build_status,build_music,build_mail,build_news,build_calibration,build_readout_names]
        self.tabs.currentChanged.connect(self.show_page)
        self.nav.currentItemChanged.connect(self.navigate)
        self.service.ai_data_changed.connect(self.refresh_ai_tray_choices)
        if type(initial_page) is int and 0 < initial_page < self.tabs.count():
            self.tabs.setCurrentIndex(initial_page)
        else:
            self.show_page(0)

        footer=QHBoxLayout();self.status=QLabel();self.status.setWordWrap(True);footer.addWidget(self.status,1)
        footer.addWidget(button('关闭',self.reject));footer.addWidget(button('保存设置',self.commit,'primary'));box.addLayout(footer)
        from ui_style import compact_dialog
        compact_dialog(self)
        self.nav.fit_density()

    def navigate(self, item, _previous):
        if item is not None:
            index=item.data(Qt.UserRole)
            if index is not None:
                self.tabs.setCurrentIndex(index)

    def focus_search(self):
        self.category_query.setFocus(Qt.ShortcutFocusReason)
        self.category_query.selectAll()

    def filter_categories(self,query):
        words=query.casefold().split()
        matches=0
        # Walk up from the last page so a heading can follow its children's visibility.
        group_matches=0
        for row in reversed(range(self.nav.count())):
            item=self.nav.item(row)
            if item.data(Qt.UserRole) is None:
                item.setHidden(group_matches==0)
                group_matches=0
            else:
                text=item.data(Qt.UserRole+2).casefold()
                visible=all(word in text for word in words)
                item.setHidden(not visible)
                group_matches+=visible
                matches+=visible
        self.empty_categories.setVisible(not matches)

    def open_first_match(self):
        words = self.category_query.text().casefold().split()
        if words:
            for key, spec in self.quick_fields.items():
                if not all(word in (spec.title+' '+spec.keywords).casefold() for word in words):
                    continue
                index = int(spec.target.rsplit('/', 1)[1])
                self.tabs.setCurrentIndex(index)
                widget = self.task_fields.get(spec.options) if spec.kind == 'metric' else self.fields.get(key)
                if widget is not None:
                    scroll = self.tabs.widget(index).findChild(QScrollArea)
                    scroll.ensureWidgetVisible(widget, 12, 32)
                    widget.setFocus(Qt.ShortcutFocusReason)
                    return
                self.nav.setFocus(Qt.ShortcutFocusReason)
                return
        for row in range(self.nav.count()):
            item=self.nav.item(row)
            if item.data(Qt.UserRole) is not None and not item.isHidden():
                self.nav.setCurrentItem(item)
                self.nav.setFocus(Qt.ShortcutFocusReason)
                return

    def export_driver(self):
        from pawnio_setup import export_installer
        try:
            if export_installer(self):
                self.status.setText('PawnIO 离线安装包已保存。')
        except (OSError, ValueError) as error:
            self.status.setText(str(error))

    def gateway_connections(self):
        from resource_gateway_settings import edit_gateways
        edit_gateways(self.service,self)
        self.refresh_ai_tray_choices()

    def model_prices(self):
        from resource_model_prices import show_prices
        show_prices(self,self.service)

    @staticmethod
    def fill_ai_tray_choices(combo, choices, selected):
        with QSignalBlocker(combo):
            if [(combo.itemData(i), combo.itemText(i)) for i in range(combo.count())] != list(choices.items()):
                combo.clear()
                for key, label in choices.items():
                    combo.addItem(label, key)
            combo.setCurrentIndex(max(0, combo.findData(selected)))

    def refresh_ai_tray_choices(self, provider=None, metric=None):
        if 3 not in self.loaded:
            return
        field = self.fields['resource_ai_tray_provider']
        selected = provider if isinstance(provider, str) else field.currentData()
        bridge = self.service.deck
        rows = {row['id']: row for row in bridge.providers} if bridge else {}
        choices = {'': '请选择工具'}
        choices.update((key, AI_PROVIDER_NAMES.get(key, key)) for key in AI_PROVIDERS if self.ai_fields[key].isChecked())
        if bridge and bridge.gateway:
            choices.update(('gateway-' + account['id'], account['name']) for account in bridge.gateway.accounts)
        elif bridge is None:
            from resource_gateway import load_accounts
            try:
                accounts = load_accounts(self.service.runtime.api.CONFIG_DIR)
            except (OSError, ValueError):
                accounts = []
            choices.update(('gateway-' + account['id'], account['name']) for account in accounts)
        if selected and selected not in choices:
            choices[selected] = ('原连接（未启用）' if selected.startswith('gateway-')
                                 else f'{AI_PROVIDER_NAMES.get(selected, selected)}（未启用）')
        for key in choices.keys() & rows.keys():
            row = rows[key]
            choices[key] = ' '.join(filter(None, (row['name'], provider_plan_name(row))))
        self.fill_ai_tray_choices(field, choices, selected or '')
        self.fill_ai_tray_metrics(rows.get(selected, {}), metric)
        self.sync_ai_tray_fields()

    def fill_ai_tray_metrics(self, row, metric=None):
        field = self.fields['resource_ai_tray_metric']
        selected = field.currentData() if metric is None else metric
        choices = {'': '请选择额度'}
        if self.fields['resource_ai_tray_provider'].currentData():
            choices.update(tray_metric_options(row) or TRAY_PERIODS)
            if selected and selected not in choices:
                choices[selected] = tray_label(selected) or '上次选择'
        self.fill_ai_tray_choices(field, choices, selected or '')

    def choose_ai_tray_provider(self):
        provider = self.fields['resource_ai_tray_provider'].currentData()
        bridge = self.service.deck
        row = next((row for row in bridge.providers if row['id'] == provider), {}) if bridge else {}
        self.fill_ai_tray_metrics(row, '')
        self.sync_ai_tray_fields()

    def sync_almanac_fields(self):
        enabled = self.fields['resource_alert_almanac'].isChecked()
        for kind in ALMANAC_CATEGORIES:
            self.fields['resource_almanac_'+kind].setEnabled(enabled)
        self.fields['resource_almanac_interval'].setEnabled(enabled and any(
            self.fields['resource_almanac_'+k].isChecked() for k in ALMANAC_CATEGORIES))

    def sync_runner_fields(self):
        enabled=self.fields['resource_runner_enabled'].isChecked()
        for key in ('resource_runner_animal','resource_runner_metric','resource_runner_speed'):
            self.fields[key].setEnabled(enabled)
        metric = self.fields['resource_runner_metric'].currentData()
        device = self.fields['resource_runner_device']
        device.set_metric(metric)
        device.setEnabled(enabled and metric in DEVICE_SOURCES)

    def sync_ai_tray_fields(self):
        tray_on = self.fields['resource_ai_tray'].isChecked()
        mode = self.fields['resource_ai_tray_mode']
        mode.setEnabled(tray_on)
        provider = self.fields['resource_ai_tray_provider']
        provider.setEnabled(tray_on and mode.currentData() == 'fixed')
        self.fields['resource_ai_tray_metric'].setEnabled(provider.isEnabled() and bool(provider.currentData()))

    def agenda_connections(self):
        from resource_calendar_settings import show_connections
        show_connections(self,self.service)

    def add_news_sources(self, urls):
        current=self.news_feeds.toPlainText().split()
        added=[url for url in urls if url not in current]
        if not added:
            self.status.setText('所选订阅源已在列表中。')
            return
        try:
            feeds=clean_feeds(list(dict.fromkeys(current+added)),True)
        except ValueError as error:
            self.status.setText(str(error))
            return
        self.news_feeds.setPlainText('\n'.join(feeds))
        self.status.setText(f'已添加 {len(added)} 个订阅源，保存后生效。')

    def refresh_news_sources(self):
        urls=list(dict.fromkeys(url for url in self.news_feeds.toPlainText().split() if web_url(url)))[:MAX_NEWS_FEEDS]
        names={url:name for name,url in NEWS_FEED_PRESETS}
        view=self.news_source_list
        blocked=view.blockSignals(True)
        view.clear()
        for url in urls:
            item=QListWidgetItem(names.get(url,url))
            item.setData(Qt.UserRole,url)
            item.setToolTip(url)
            item.setFlags(Qt.ItemIsEnabled|Qt.ItemIsSelectable|Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked if url in self.news_disabled_feeds else Qt.Checked)
            view.addItem(item)
        if not urls:
            item=QListWidgetItem('暂无订阅源');item.setFlags(Qt.ItemIsEnabled);view.addItem(item)
        view.blockSignals(blocked)
        view.setFixedHeight(view.count()*max(24,view.sizeHintForRow(0))+8)

    def toggle_news_source(self, item):
        url=item.data(Qt.UserRole)
        if item.checkState()==Qt.Checked:self.news_disabled_feeds.discard(url)
        else:self.news_disabled_feeds.add(url)

    def edit_task_devices(self):
        from resource_options import TASK_DEVICE_TYPES
        from taskbar_device_settings import TaskbarDeviceDialog
        metrics=[k for k in TASK_DEVICE_TYPES if self.task_fields[k].isChecked()]
        if not metrics:return
        key='resource_task_devices'
        dialog=TaskbarDeviceDialog(self,metrics,self.orders.get(key,self.baseline[key]))
        try:
            if dialog.exec_()==QDialog.Accepted:self.orders[key]=dialog.rules
        finally:
            self.service.task_edit_sensor=None
            if not self.service.closed:self.service.sync_sensors(self.service.needs())
            dialog.deleteLater()

    def edit_peripherals(self,count):
        from resource_peripheral_settings import PeripheralSettings
        service=self.service
        profiles=self.orders.get('resource_peripheral_profiles',service.cfg['resource_peripheral_profiles'])
        service.peripheral_editing=True
        service.sync_peripherals()
        try:
            dialog=PeripheralSettings(self,profiles)
            try:
                if dialog.exec_()==QDialog.Accepted:
                    self.orders['resource_peripheral_profiles']=dialog.profiles
                    n=len(dialog.profiles)
                    count.setText(f'已添加 {n} 台设备' if n else '尚未添加 2.4G 外设')
            finally:
                dialog.deleteLater()
        finally:
            service.peripheral_editing=False
            if not service.closed:service.sync_peripherals()

    def deleteLater(self):
        # Page builders close over the dialog and its placeholder widgets.
        # Break that Python cycle while the Qt parent tree is still alive.
        if self.builders:
            self.service.ai_data_changed.disconnect(self.refresh_ai_tray_choices)
        self.builders.clear()
        self._previous_page.clear()
        self.fields.clear()
        for names in self.page_stores.values():
            for name in names:
                getattr(self, name).clear()
        super().deleteLater()

    def pick_background(self):
        color=QColorDialog.getColor(QColor(self.color.text() or '#8fbfe0'),self,'背景主题色')
        if color.isValid():self.color.setText(color.name())

    def sync_halo_fields(self):
        from resource_compact import halo_default_color
        from spectrum_effects import color_strip_icon
        enabled=self.fields['resource_halo'].isChecked()
        mode=self.fields['resource_halo_color_mode']
        mono=self.fields['resource_halo_mono_color']
        mode.setEnabled(enabled)
        self.fields['resource_halo_speed'].setEnabled(enabled)
        mono.parentWidget().setEnabled(enabled and mode.currentData()=='mono')
        color=clean_halo_color(mono.text().strip()) or halo_default_color(self.service.cfg,self.service.runtime.dock.is_light())
        mode.setItemIcon(mode.findData('mono'),color_strip_icon((color,color)))

    def color_preview(self):
        for key,b in self.swatches.items():b.setStyleSheet('border-bottom:3px solid '+self.tints.get(key,TINTS[key])+';')
    def choose(self,key):
        color=QColorDialog.getColor(QColor(self.tints.get(key,TINTS[key])),self,'图表颜色')
        if color.isValid():
            self.tints[key]=color.name();self.fields['resource_palette'].setCurrentIndex(self.fields['resource_palette'].findData('custom'));self.color_preview()

    def edit_compact_order(self):
        from capsule_order import assign_visible, configured_items, display_order, item_zones
        from capsule_order_editor import CompactOrderDialog
        for index in self.loaded:
            self.snapshot_page(index)
        cfg = dict(self.service.cfg, **self.orders)
        for draft in self.drafts.values():
            stores = draft['stores']
            cfg.update(stores['fields'])
            if 'compact_fields' in stores:
                cfg['resource_compact_metrics'] = [key for key,on in stores['compact_fields'].items() if on]
            if 'location_fields' in stores:
                cfg['resource_component_locations'] = stores['location_fields']
        names = configured_items(cfg)
        dialog = CompactOrderDialog(self, names, item_zones(cfg, display_order(cfg)))
        initial = dialog.groups()
        try:
            if dialog.exec_() == QDialog.Accepted and dialog.groups() != initial:
                order, zones = assign_visible(cfg, dialog.groups())
                self.orders.update(resource_compact_order=order, resource_compact_zones=zones)
        finally:
            dialog.deleteLater()

    def edit_order(self, key, names):
        saved = self.orders.get(key, self.service.cfg[key])
        order = [item for item in dict.fromkeys([*saved, *names]) if item in names]
        selected = self.order_dialog(names, order)
        if selected is not None:
            self.orders[key] = selected

    def order_dialog(self, names, order):
        dialog = QDialog(self)
        dialog.setWindowTitle('显示顺序')
        dialog.resize(380, 390)
        layout = QVBoxLayout(dialog)
        hint = QLabel('拖动项目调整顺序，也可使用上移和下移。')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        view = QListWidget()
        view.setDragDropMode(QAbstractItemView.InternalMove)
        view.setDefaultDropAction(Qt.MoveAction)
        for item in order:
            row = QListWidgetItem(names[item])
            row.setData(Qt.UserRole, item)
            view.addItem(row)
        if order:view.setCurrentRow(0)
        layout.addWidget(view, 1)

        def move(delta):
            row = view.currentRow()
            if row >= 0 and 0 <= row + delta < view.count():
                item = view.takeItem(row)
                view.insertItem(row + delta, item)
                view.setCurrentItem(item)

        controls = QHBoxLayout()
        up = button('上移', lambda: move(-1))
        down = button('下移', lambda: move(1))
        controls.addWidget(up)
        controls.addWidget(down)
        def update_buttons():
            row = view.currentRow()
            up.setEnabled(row > 0)
            down.setEnabled(0 <= row < view.count()-1)
        view.currentRowChanged.connect(update_buttons)
        view.model().rowsMoved.connect(update_buttons)
        update_buttons()
        controls.addStretch()
        controls.addWidget(button('取消', dialog.reject))
        controls.addWidget(button('确定', dialog.accept, 'primary'))
        layout.addLayout(controls)
        try:
            if dialog.exec_() == QDialog.Accepted:
                return [view.item(i).data(Qt.UserRole) for i in range(view.count())]
        finally:
            dialog.deleteLater()

    def commit(self):
        for index in self.loaded:
            self.snapshot_page(index)
        changes = dict(self.orders)
        for draft in self.drafts.values():
            changes.update(draft['stores']['fields'])
        if 8 in self.drafts:
            locations=dict(self.service.cfg['resource_component_locations'])
            for key,value in self.drafts[8]['stores']['location_fields'].items():
                if value!=component_location(self.baseline,key):locations[key]=value
            changes['resource_component_locations']=locations
            from idle_fade_options import individual as fade_choice, selection_changes as fade_changes
            choices={'resource:'+key:value for key,value in self.drafts[8]['stores']['location_fades'].items()
                     if value!=fade_choice(self.baseline,'resource:'+key)}
            changes.update(fade_changes(self.service.cfg,choices))
        if 7 in self.drafts:
            import re
            from resource_weather import clean_cities
            try:
                changes['resource_weather_cities']=clean_cities([s.strip() for s in re.split('[,，;；]',self.drafts[7]['text']) if s.strip()],True)
                bounds=self.drafts[7]['stores']['weather_threshold_fields']
                changes['resource_weather_thresholds']=clean_weather_thresholds([bounds[i] for i in range(4)],True)
            except ValueError as error:self.status.setText(str(error));return False
        if NEWS in self.drafts:
            try:
                feeds=clean_feeds(self.drafts[NEWS]['feeds'].split(),True)
                changes['resource_news_feeds']=feeds
                changes['resource_news_disabled_feeds']=[url for url in feeds if url in self.news_disabled_feeds]
            except ValueError as error:self.status.setText(str(error));return False
        for index,key,name in [(1,'resource_task_metrics','task_fields'),(1,'resource_task_media_parts','task_media_fields'),
                               (2,'resource_compact_metrics','compact_fields'),
                               (3,'resource_ai_providers','ai_fields')]:
            if index in self.drafts:
                selected = self.drafts[index]['stores'][name]
                # Preserve the saved priority of checked items across tab changes.
                order = dict.fromkeys([*self.baseline[key], *selected])
                changes[key] = [item for item in order if selected.get(item)]
        if 2 in self.drafts:
            pins=changes.get('resource_compact_pinned',self.baseline['resource_compact_pinned'])
            previous=set(self.baseline['resource_compact_metrics'])
            added=[key for key in changes['resource_compact_metrics'] if key in PINNABLE and key not in previous]
            added.extend(key for key,option in COMPACT_CONTENT.items() if changes.get(option) and not self.baseline[option])
            if added:
                changes['resource_compact_pinned']=list(dict.fromkeys([*pins,*added]))
        if READOUT_NAMES in self.drafts:
            from resource_labels import clean_labels
            try:changes['resource_readout_labels']=clean_labels(self.drafts[READOUT_NAMES]['stores']['readout_names'],True)
            except ValueError as error:self.status.setText(str(error));return False
        if CALIBRATION in self.drafts:
            from resource_status import default_limit
            thresholds=self.drafts[CALIBRATION]['stores']
            limits=dict(self.baseline['resource_limits'])
            for k,value in thresholds['limit_fields'].items():
                if value==default_limit(k):limits.pop(k,None)
                else:limits[k]=value
            changes['resource_limits']=limits
            entries=thresholds['rate_fields']
            bands={k:[entries[k,0],entries[k,1]] for k in RATE_BANDS}
            if any(lo>=hi for lo,hi in bands.values()):
                self.status.setText('速率警戒值须高于提示值。');return False
            changes['resource_rate_bands']={k:v for k,v in bands.items() if tuple(v)!=RATE_BANDS[k]}
        bound=[changes.get('resource_'+role+'_sensor',self.baseline['resource_'+role+'_sensor']) for role in HOST_FAN_ROLES]
        bound=[v for v in bound if v]
        if len(bound)!=len(set(bound)):
            self.status.setText('CPU 风扇、水泵和机箱风扇须选择不同的硬件通道。');return False
        if len(changes.get('resource_ai_providers',[]))>7:self.status.setText('最多同时显示 7 个 AI 工具。');return False
        if changes.get('resource_ai_tray') and changes.get('resource_ai_tray_mode') == 'fixed':
            if not changes['resource_ai_tray_provider'] or not changes['resource_ai_tray_metric']:
                self.status.setText('请选择固定显示的 AI 工具和额度。')
                return False
        if 4 in self.drafts:
            try:changes['resource_halo_mono_color']=clean_halo_color(changes['resource_halo_mono_color'],True)
            except ValueError as error:self.status.setText(str(error));return False
            changes['resource_tints']=dict(self.tints)
            custom=dict(self.drafts[4]['stores']['custom_fields'], color=self.drafts[4]['text'].strip().lower())
            saved=self.baseline['resource_appearance'] or clean_background(background(self.baseline))
            if changes['resource_background']=='custom' or self.service.cfg['resource_appearance'] or custom!=saved:
                try:changes['resource_appearance']=clean_background(custom,True)
                except ValueError:
                    self.status.setText('请输入 #RRGGBB 颜色值，或点击「默认」。');return False
        pointer_modes={}
        for component,field in LEGACY.items():
            if field in changes:
                mode=changes.pop(field)
                if mode!=individual(self.baseline,component):pointer_modes[component]=mode
        changes={k:v for k,v in changes.items() if v!=self.baseline.get(k)}
        if pointer_modes:changes.update(selection_changes(self.service.cfg,pointer_modes))
        if changes.get('resource_capsule_taskbar'):changes['resource_collapsed']=True
        if changes:
            from settings_quick import track_changes
            track_changes(self.service.cfg, changes, self.quick_fields)
        ok=self.service.set_options(**changes) if changes else True
        if ok:
            self.baseline.update(changes)
            self.news_disabled_feeds.intersection_update(self.baseline['resource_news_feeds'])
        self.status.setText('已保存。' if ok else '保存失败，请重试。')
        return ok
