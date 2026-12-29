from ui_style import compact_dialog, compact_px
"""Settings for existing upstream features; edits apply only on Save."""
import os
import copy
from contextlib import contextmanager
from weakref import proxy
from PyQt5.QtCore import Qt, QSignalBlocker, QTimer, QEvent
from PyQt5.QtGui import QPalette, QColor, QKeySequence
from PyQt5.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QWidget,
    QFormLayout, QSpinBox, QCheckBox, QComboBox, QScrollArea, QShortcut, QApplication, QLineEdit, QColorDialog,
    QStackedWidget, QSizePolicy, QFileDialog, QPushButton, QProgressBar, QMessageBox)
from ui_style import (label, button, apply_theme, ModernComboBox, ModernSpinBox,
                      ModernCheckBox, SettingsHeader, SettingsGrip, ThemeSwatches)
from app_version import VERSION, AUTHOR, PROJECT_URL
from appearance_presets import DOCK_PRESETS, material_choices, select_material, COLOR_MODES
from window_backdrop import BACKDROP_HINT
from settings_catalog import (ABOUT, APPEARANCE, APPS, CAPSULES, COLLECTION, CURSORS, DATA, PAGE_GROUPS,
                              PAGE_SYMBOLS, PAGE_TARGETS, PAGES, RUNNING, TASKBAR, UPDATES, USAGE,
                              WIDGETS, INTERACTION, VISUALS, START_MENU, NOTIFICATIONS, field_catalog)
from settings_field_editors import SettingsFieldEditors
from settings_design import SettingsNavigation


HOME, HISTORY, CAPSULE_QUICK, MONITOR_QUICK, DOCK_QUICK, PANEL_QUICK = -2, -3, -4, -5, -6, -7
QUICK_PAGES = {HOME: ('常用设置', 'favorite'), HISTORY: ('最近调整', 'update'),
               DOCK_QUICK: ('Dock 常用', 'apps'), CAPSULE_QUICK: ('灵动胶囊', 'wave'),
               PANEL_QUICK: ('桌面卡片', 'panels'), MONITOR_QUICK: ('任务栏监控', 'monitor')}
QUICK_SCOPES = {DOCK_QUICK: ('dock', '@dock'), CAPSULE_QUICK: ('capsule', '@editor/resource/0'),
                PANEL_QUICK: ('panel', '@collection'), MONITOR_QUICK: ('taskbar', '@editor/resource/1')}


class SettingsPages(QWidget):
    def __init__(self, owner):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.compact_nav = ModernComboBox()
        self.compact_nav.setAccessibleName('选择设置分类')
        outer.addWidget(self.compact_nav)
        self.compact_nav.hide()
        layout = QHBoxLayout()
        outer.addLayout(layout, 1)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        self.nav = SettingsNavigation()
        self.nav.setAccessibleName('总设置分类')
        self.owner = proxy(owner)
        self.content = QStackedWidget()
        self.pages = QStackedWidget()
        self.content.addWidget(self.pages)
        self.nav_items = {}
        for _ in PAGES:
            self.pages.addWidget(QWidget())
        if getattr(owner.tray, 'runtime', None):
            self.nav.add_group('快速访问')
            for index, (title, icon) in QUICK_PAGES.items():
                self.nav_items[index] = self.nav.add_page(title, icon, index)
                self.compact_nav.addItem(title, index)
        for group, indices in PAGE_GROUPS:
            self.nav.add_group(group)
            for index in indices:
                self.nav_items[index] = self.nav.add_page(PAGES[index], PAGE_SYMBOLS[index], index)
                self.compact_nav.addItem(f'{group} · {PAGES[index]}', index)
        layout.addWidget(self.nav)
        layout.addWidget(self.content, 1)
        self.nav.currentItemChanged.connect(self.navigate)
        self.compact_nav.currentIndexChanged.connect(lambda row: self.setCurrentIndex(self.compact_nav.itemData(row)))
        self.pages.currentChanged.connect(self.select_nav_item)
        self.select_nav_item(APPEARANCE)

    def scroll_for(self, index):
        # Only visited categories need a viewport, two scrollbars and a style.
        placeholder = self.pages.widget(index)
        if isinstance(placeholder, QScrollArea):
            return placeholder
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        current = self.pages.currentIndex()
        with QSignalBlocker(self.pages):
            self.pages.insertWidget(index, scroll)
            if current == index:
                self.pages.setCurrentWidget(scroll)
            self.pages.removeWidget(placeholder)
            placeholder.deleteLater()
        return scroll

    def navigate(self, item, _previous):
        index = item.data(Qt.UserRole) if item is not None else None
        if index is not None:
            self.setCurrentIndex(index)

    def select_nav_item(self, index):
        item = self.nav_items[index]
        with QSignalBlocker(self.nav), QSignalBlocker(self.compact_nav):
            if self.nav.currentItem() is not item:
                self.nav.setCurrentItem(item)
            self.compact_nav.setCurrentIndex(self.compact_nav.findData(index))
        if index in (HOME, PAGE_GROUPS[0][1][0]):
            self.nav.scrollToTop()

    def count(self): return self.pages.count()
    def currentIndex(self): return self.pages.currentIndex()
    def setCurrentIndex(self, index):
        if index not in self.nav_items:
            return
        self.owner.switch_section(index)

    def clear_selection(self):
        with QSignalBlocker(self.nav), QSignalBlocker(self.compact_nav):
            self.nav.setCurrentRow(-1)
            self.compact_nav.setCurrentIndex(-1)

    def resizeEvent(self, event):
        self.nav.fit_density()
        narrow = self.width() < self.nav.width() + 315
        self.compact_nav.setVisible(narrow)
        self.nav.setVisible(not narrow)
        super().resizeEvent(event)


from settings_layout import SETTINGS_MINIMUM, SETTINGS_SIZE, SettingsSizingMixin
from settings_profiles import AppearanceProfileMixin


class SettingsFields(dict):
    def __init__(self, dialog):
        super().__init__()
        self.dialog = proxy(dialog)

    def __missing__(self, key):
        if key not in self.dialog.catalog:
            raise KeyError(key)
        self.dialog.ensure_page(self.dialog.catalog[key][0])
        return dict.__getitem__(self, key)


class SettingsDialog(SettingsFieldEditors,AppearanceProfileMixin,SettingsSizingMixin,QDialog):
    # Keep just the previous form for quick backtracking. Pages with live
    # statistics, system checks or service actions are always opened fresh.
    REUSABLE = {APPEARANCE, INTERACTION, APPS, COLLECTION, WIDGETS, VISUALS, CAPSULES, START_MENU, NOTIFICATIONS, TASKBAR}
    PAGE_ATTRIBUTES = {
        'clock_options': APPEARANCE,
        'dock_preset': APPEARANCE,
        'dock_preview': APPEARANCE,
        'overall_style': APPEARANCE,
        'restore_style': APPEARANCE,
        'taskbar_text_status': TASKBAR,
        'panel_preset': COLLECTION,
        'current_startup_path': RUNNING,
        'startup_check': RUNNING,
        'startup_path': RUNNING,
        'startup_repair': RUNNING,
        'startup_status': RUNNING,
        'update_link': UPDATES,
        'update_status': UPDATES,
        'update_kind': UPDATES,
        'update_check': UPDATES,
        'update_apply': UPDATES,
        'update_progress': UPDATES,
        'usage_page': USAGE,
        'config_recovery': DATA,
        'config_status': DATA,
        'project': ABOUT,
        'transfer_status': DATA,
    }
    PAGE_BUILDERS = {
        APPEARANCE: 'build_appearance', COLLECTION: 'build_panel', APPS: 'build_apps', RUNNING: 'build_running',
        UPDATES: 'build_updates', USAGE: 'build_usage', ABOUT: 'build_info', TASKBAR: 'build_taskbar',
        WIDGETS: 'build_widgets', INTERACTION: 'build_interaction', VISUALS: 'build_visuals', CAPSULES: 'build_capsules', DATA: 'build_data',
        START_MENU: 'build_start_menu', NOTIFICATIONS: 'build_notifications', CURSORS: 'build_cursor_styles',
    }

    def __init__(self, tray, api, *, start_home=False):
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint | Qt.WindowMinimizeButtonHint)
        self.setObjectName('SettingsDialog')
        self.setProperty('compactDialog', True)
        self.tray, self.api = tray, api
        self.hub = None
        self.section_index = APPEARANCE
        self._search_delay = QTimer(self)
        self._search_delay.setSingleShot(True)
        self._search_delay.setInterval(24)
        self._search_delay.timeout.connect(self.show_results)
        from idle_fade_options import SINGLE_FIELDS
        self._runtime_switch_keys=('panel_enabled','notes_enabled','clock_enabled','calendar_enabled','watermark_enabled','spectrum_enabled','daily_picture_enabled','flash_enabled','resource_enabled','resource_taskbar','resource_bt_tray','hide_tray','game_mode','fullscreen_detection','passthrough_alt_unlock','desktop_layer_mode','passthrough_mode','desktop_idle_fade_mode','desktop_idle_fade_amount',*SINGLE_FIELDS.values())
        self._runtime_switch_baseline={key:tray.cfg[key] for key in self._runtime_switch_keys}
        self.fields = SettingsFields(self)
        self.import_candidate=None;self.import_path=None
        self.default_candidate = None
        self.applying_dock_preset = False
        self.setWindowTitle('设置 · 大肥鱼Dock')
        self.resize(*SETTINGS_SIZE)
        self.setMinimumSize(*SETTINGS_MINIMUM)
        body = QVBoxLayout(self)
        body.setContentsMargins(22, 16, 22, 16)
        body.setSpacing(14)
        self.header = SettingsHeader(self)
        self.create_size_selector()
        body.addWidget(self.header)
        search_row=QHBoxLayout()
        self.setting_query=QLineEdit()
        self.setting_query.setAccessibleName('搜索全部设置')
        self.setting_query.setPlaceholderText('搜索设置，如 Token 速度、帧率、圆角    Ctrl+K')
        self.setting_query.installEventFilter(self)
        self.setting_query.textChanged.connect(self.queue_search)
        for shortcut in ('Ctrl+K', 'Ctrl+F'):
            QShortcut(QKeySequence(shortcut), self, activated=self.focus_search)
        QShortcut(QKeySequence('Ctrl+S'), self, activated=self.save_edits)
        self.setting_query.setClearButtonEnabled(True);self.setting_query.returnPressed.connect(self.search_settings)
        search_row.addWidget(self.setting_query,1);search_row.addWidget(button('搜索',self.search_settings))
        if getattr(tray,'runtime',None):
            from settings_shortcuts import shortcut_menu
            self.component_switches=button('组件开关',tray.runtime.show_component_switches)
            search_row.addWidget(self.component_switches)
            self.shortcuts=QPushButton('组件设置')
            self.shortcuts.setAutoDefault(False)
            self.shortcuts.setMenu(shortcut_menu(self))
            self.shortcuts.setAccessibleName('跳转到组件设置页')
            search_row.addWidget(self.shortcuts)
        body.addLayout(search_row)
        self.tabs = SettingsPages(self)
        body.addWidget(self.tabs, 1)
        self.catalog = field_catalog(api, tray.cfg)
        self._draft = {key: tray.cfg[key] for key in self.catalog}
        self._shared_baseline = self._draft.copy()
        self._mounted = {}
        self._previous_page = {}
        self._page_density = {}
        self._scroll_positions = {}
        self._usage_view_state = (7, 'period')
        self._suspended = False
        self._startup_job = None
        self.transfer_help = '导出已保存的应用、卡片、便签正文和偏好；导入先预览，保存后替换当前配置并保留一份导入前备份。应用和桌面文件仅保存路径引用。便签正文包含在导出文件中，请妥善保管。'
        self._transfer_message = self.transfer_help
        self.status = label('修改后保存，关闭不保存。', 'muted')
        actions = QHBoxLayout()
        actions.setSpacing(10)
        actions.addWidget(self.status, 1)
        self.undo_button = button('撤销', self.undo_quick)
        self.undo_button.setToolTip('撤销最近一次快速调整')
        actions.addWidget(self.undo_button)
        self.undo_button.hide()
        actions.addWidget(button('关闭', self.reject))
        self.save = button('保存设置', self.commit, 'primary')
        self.save.setDefault(True)
        actions.addWidget(self.save)
        self.grip = SettingsGrip(self)
        self.grip.setFixedSize(12, 18)
        self.grip.setAccessibleName('调整设置窗口大小')
        actions.addWidget(self.grip, 0, Qt.AlignBottom)
        body.addLayout(actions)
        runtime = getattr(tray, 'runtime', None)
        if runtime:
            runtime.updater.changed.connect(self.update_changed)
            runtime.panels.shared_settings_changed.connect(self.refresh_shared_panel_fields)
        self.load_profile(tray.cfg)
        compact_dialog(self)
        from idle_resources import watch
        watch(self)
        self.initialize_size_behavior()
        self.tabs.pages.currentChanged.connect(self.show_page)
        self.tabs.setCurrentIndex(HOME if start_home and runtime else APPEARANCE)

    def in_hub(self):
        return self.hub is not None and self.tabs.content.currentWidget() is self.hub

    def switch_section(self, index):
        self._search_delay.stop()
        with QSignalBlocker(self.setting_query):
            self.setting_query.clear()
        self.section_index = index
        self.tabs.select_nav_item(index)
        if index in QUICK_PAGES:
            self.show_hub()
        else:
            self.tabs.content.setCurrentWidget(self.tabs.pages)
            self.undo_button.hide()
            self.save.setText('保存设置')
            self.save.show()
            self.save.setDefault(not self.setting_query.hasFocus())
            self.status.setText('修改后保存，关闭不保存。')
            if self.tabs.currentIndex() == index:
                self.show_page(index)
            else:
                self.tabs.pages.setCurrentIndex(index)

    def show_hub(self, query=''):
        if self.hub is None:
            from settings_hub import SettingsHub
            self.hub = SettingsHub(self)
            self.tabs.content.addWidget(self.hub)
        self.tabs.content.setCurrentWidget(self.hub)
        self.save.setDefault(False)
        self.save.setText('保存详细设置')
        self.undo_button.show()
        self.hub.open(self.section_index, query)

    def undo_quick(self):
        from settings_quick import undo_last
        problem = undo_last(self.tray)
        self.hub.cancel()
        self.status.setText(problem or '已撤销上一次快速调整。')

    def has_draft(self):
        return (self.import_candidate is not None or self.default_candidate is not None or self._profile_dirty
                or any(self.tray.cfg[key] != val for key, val in self.draft_values().items() if key != 'settings_size'))

    def save_edits(self):
        if not self.in_hub() or self.has_draft():
            self.commit()

    def open_secondary(self, callback):
        before={key:self.tray.cfg[key] for key in self.catalog}
        draft=self.draft_values()
        old_index = self.hub.index if self.in_hub() else None
        try:
            callback()
        finally:
            changed={key:(draft[key] if draft[key]!=previous else self.tray.cfg[key])
                     for key,previous in before.items() if self.tray.cfg[key]!=previous}
            if changed:self.set_draft_values(changed)
            if self.in_hub() and self.hub.index is old_index:
                self.hub.refresh()

    def __getattr__(self, name):
        page = self.PAGE_ATTRIBUTES.get(name)
        if page is not None and '_mounted' in self.__dict__:
            self.ensure_page(page)
            if name in self.__dict__:
                return self.__dict__[name]
        raise AttributeError(name)

    def ensure_page(self, index):
        if index < 0 or index in self._mounted:
            return
        from settings_design import group_form
        from settings_layout import apply_density, capture_density
        from ui_style import compact_widget_tree

        scroll = self.tabs.scroll_for(index)
        cached = self._previous_page.pop(index, None)
        if cached:
            fields, attributes = cached
            self.fields.update(fields)
            self.__dict__.update(attributes)
            keys = tuple(fields)
        else:
            page = QWidget(scroll.viewport())
            # Conditional fields may change visibility while being initialized.
            # Keep them on a hidden page until the whole layout is ready.
            form = self.section(index, page)
            self._mounted[index] = ()
            getattr(self, self.PAGE_BUILDERS[index])(form)
            keys = tuple(key for key in self.fields if self.catalog[key][0] == index)
        self._mounted[index] = keys
        self.set_draft_values({key: self._draft[key] for key in keys})
        if not cached:
            self.connect_profile_fields(keys)
        if index == APPEARANCE:
            self.position_changed()
            self.sync_profile_selector()
        self.refresh_preset_names(self._draft)
        if not cached:
            group_form(form, self)
            if index == RUNNING:
                self.check_startup()
            elif index == UPDATES:
                runtime = getattr(self.tray, 'runtime', None)
                if runtime:
                    self.update_changed(runtime.updater.message)
            elif index == DATA:
                self.refresh_config_status()
            for key in keys:
                field = self.fields[key]
                if field.parentWidget() is None:  # Hidden, draft-only fields.
                    field.setParent(page)
                    field.hide()
            compact_widget_tree(page)
            reference = capture_density(page)
            self._page_density[index] = reference
            apply_density(reference, float(self.property('interfaceScale') or .7))
            scroll.setWidget(page)
        scroll.verticalScrollBar().setValue(self._scroll_positions.get(index, 0))

    def unmount_page(self, index):
        if index == USAGE:
            self._usage_view_state = self.usage_page.view_state()
        fields = {key: self.fields.pop(key) for key in self._mounted.pop(index)}
        self._draft.update((key, self.field_value(key, field)) for key, field in fields.items())
        scroll = self.tabs.pages.widget(index)
        self._scroll_positions[index] = scroll.verticalScrollBar().value()
        attrs = {name: self.__dict__.pop(name) for name, owner in self.PAGE_ATTRIBUTES.items()
                 if owner == index and name in self.__dict__}
        if index in self.REUSABLE and not self._suspended:
            self._previous_page[index] = (fields, attrs)
        else:
            self.discard_page(index)

    def discard_page(self, index):
        self._previous_page.pop(index, None)
        self._page_density.pop(index, None)
        # Taking a styled subtree out of its scroll area repolishes all its
        # children as a new top-level window. Destroy it in place instead.
        page = self.tabs.pages.widget(index).widget()
        if page is not None:
            page.hide()
            page.deleteLater()

    def show_page(self, index):
        if index < 0 or self._suspended:
            return
        for previous in tuple(self._mounted):
            if previous != index:
                self.unmount_page(previous)
        self.ensure_page(index)
        while len(self._previous_page) > 1:
            self.discard_page(next(iter(self._previous_page)))

    @contextmanager
    def suspend_page(self):
        """Release the main editor's widgets and backing store for a modal editor."""
        index = self.tabs.currentIndex()
        self._suspended = True
        self.hide()
        for previous in tuple(self._mounted):
            self.unmount_page(previous)
        for previous in tuple(self._previous_page):
            self.discard_page(previous)
        self.destroy()
        self._bound_settings_screen = False
        try:
            yield
        finally:
            self._suspended = False
            if not self.tray.runtime.closed:
                if self.in_hub():
                    self.hub.refresh()
                else:
                    self.ensure_page(index)
                self.show()

    @staticmethod
    def change_signal(field):
        if isinstance(field, QComboBox):
            return field.currentIndexChanged
        if isinstance(field, QSpinBox):
            return field.valueChanged
        if isinstance(field, QLineEdit):
            return field.textChanged
        return field.toggled

    def draft_values(self):
        return dict(self._draft, **{key: self.field_value(key, field) for key, field in self.fields.items()})

    def set_draft_values(self, changes):
        for key, value in changes.items():
            if key not in self.catalog:
                continue
            self._draft[key] = value
            field = self.fields.get(key)
            if field is None:
                continue
            blocked = field.blockSignals(True)
            try:
                if key in ('dock_material', 'panel_material'):
                    select_material(field, value)
                elif key == 'panel_face_role':
                    field.select(value)
                elif key == 'resource_tray_runner_device':
                    pass  # Restore after the metric has been updated below.
                elif isinstance(field, QComboBox):
                    field.setCurrentIndex(max(0, field.findData(value)))
                elif isinstance(field, QSpinBox):
                    field.setValue(100 - value if key == 'transparency' else value)
                    if isinstance(field, ModernSpinBox):
                        field.sync_steps()
                elif isinstance(field, QLineEdit):
                    field.setText(value)
                else:
                    field.setChecked(bool(value))
            finally:
                field.blockSignals(blocked)
        if 'dock_clock' in changes and 'dock_clock' in self.fields:
            self.clock_options.setEnabled(self.fields['dock_clock'].isChecked())
        if 'panel_collapse_style' in changes and 'panel_fold_height' in self.fields:
            self.sync_fold_size()
        if 'panel_face_auto_switch' in changes and 'panel_face_auto_switch' in self.fields:
            self.fields['panel_face_switch_minutes'].setEnabled(self.fields['panel_face_auto_switch'].isChecked())
        if 'taskbar_text_auto' in changes and 'taskbar_text_mode' in self.fields:
            self.fields['taskbar_text_mode'].setEnabled(not changes['taskbar_text_auto'])
        if ('resource_tray_runner_device' in self.fields and
                changes.keys() & {'resource_tray_runner_enabled','resource_tray_runner_metric','resource_tray_runner_device'}):
            self.sync_tray_runner_fields(changes.get('resource_tray_runner_device'))
        if 'watermark_mode' in changes and 'watermark_mode' in self.fields:
            self.sync_watermark_fields()
        if 'spectrum_style' in changes or any(key.endswith('_appearance_source') for key in changes):
            self.sync_appearance_sources()
        from settings_design import NumericControl
        for control in self.findChildren(NumericControl):
            control.slider.setValue(control.spin.value())
        dock_preview=self.__dict__.get('dock_preview')
        if dock_preview is not None and changes.keys() & set(dock_preview.keys):
            dock_preview.update()
        if any(key.startswith('shell_') for key in changes):
            from shell_appearance_settings import ShellPreview
            for preview in self.findChildren(ShellPreview):
                preview.refresh()

    def build_appearance(self, appearance):
        from settings_design import section_marker
        self.create_profile_controls(appearance)
        section_marker(appearance,'Dock 材质与配色')
        self.dock_preset = ModernComboBox()
        self.dock_preset.addItem('自定义')
        self.dock_preset.addItems([name for name, _ in DOCK_PRESETS])
        appearance.addRow(self.field_label('主题预设'), self.dock_preset)
        self.add_field(appearance, 'dock_material')
        self.add_field(appearance, 'theme')
        self.add_field(appearance, 'theme_color')
        self.add_field(appearance, 'adaptive_text_material')
        self.fields['adaptive_text_material'].setToolTip('开启后，高透材质按背景选色，材质占主导时按底色选色。关闭后，始终按背景选色。')
        section_marker(appearance,'质感与尺寸')
        self.add_field(appearance, 'dock_highlight')
        self.add_field(appearance, 'transparency')
        self.add_field(appearance, 'blur_px')
        self.add_field(appearance, 'icon_size')
        self.add_field(appearance, 'dock_icon_shape')
        self.fields['dock_icon_shape'].setToolTip('圆形模式根据原图标的颜色填充背景。')
        self.add_field(appearance, 'glass')
        self.add_field(appearance, 'clear_background')
        self.fields['clear_background'].setToolTip('仅保留图标与文字，不绘制玻璃背景。')
        self.add_field(appearance, 'blur_mode')
        self.add_field(appearance, 'magnify')
        self.add_field(appearance, 'motion_enabled')
        self.fields['motion_enabled'].setToolTip('鼠标经过时显示边缘高光和拉伸鼓包，按下图标时轻压回弹。')
        self.add_field(appearance, 'bump_level')
        self.fields['bump_level'].setToolTip('调节指针经过图标时 Dock 边缘的拱起高度，可在上方预览。')
        section_marker(appearance,'Dock 扩展')
        from settings_design import ResponsiveFields
        extras=ResponsiveFields()
        for key,title in [('dock_reflections','图标倒影'),('dock_clock','时间'),('dock_quick_settings','九宫格'),
                          ('dock_app_search','应用快搜'),('dock_add_button','＋ 添加')]:
            control=ModernCheckBox(title);self.fields[key]=control;extras.add(control)
        appearance.addRow(extras)
        from compact_clock import CALENDAR_OPTIONS
        clock_options = ResponsiveFields()
        for suffix, title in {'seconds':'秒数', **CALENDAR_OPTIONS}.items():
            control = ModernCheckBox(title)
            self.fields['dock_clock_'+suffix] = control
            clock_options.add(control)
        self.clock_options = clock_options
        self.fields['dock_clock'].toggled.connect(clock_options.setEnabled)
        appearance.addRow(self.field_label('时钟内容'), clock_options)
        layout = appearance
        section_marker(layout,'停靠与交互')
        self.add_field(layout, 'position')
        self.add_field(layout, 'custom_bottom')
        self.add_field(layout, 'bottom_margin')
        self.add_field(layout, 'layer')
        self.add_field(layout, 'dock_idle_fade')
        self.add_field(layout, 'show_name')
        self.add_field(layout, 'sep_split')
        self.add_field(layout, 'lang')
        self.fields['position'].currentIndexChanged.connect(self.position_changed)
        self.dock_preset.currentIndexChanged.connect(self.apply_dock_preset)
        self.fields['dock_material'].currentIndexChanged.connect(self.material_changed)
        for key in DOCK_PRESETS[0][1]:
            self.change_signal(self.fields[key]).connect(self.customize_dock)
        from dock_appearance_preview import DockPreview
        self.dock_preview = DockPreview(self)
        appearance.insertRow(2, self.dock_preview)
        section_marker(appearance, '默认设置')
        defaults = QHBoxLayout()
        defaults.addWidget(button('使用默认设置', self.stage_defaults))
        defaults.addWidget(label('载入默认配置，保存后生效。', 'muted'), 1)
        appearance.addRow(defaults)

    def build_interaction(self, layout):
        from settings_design import section_marker
        section_marker(layout, '桌面层级与鼠标穿透')
        self.add_field(layout, 'desktop_layer_mode')
        self.add_field(layout, 'passthrough_mode')
        self.add_field(layout, 'passthrough_alt_unlock')
        self.fields['passthrough_alt_unlock'].setToolTip('按住左 Alt 或右 Alt 可以点击或拖动穿透中的组件，松开后恢复原模式。')
        section_marker(layout,'桌面组件空闲淡化')
        self.add_field(layout,'desktop_idle_fade_mode')
        self.add_field(layout,'desktop_idle_fade_amount')
        layout.addRow(label('自定义时，按各组件自己的开关生效。连续 6 秒无操作时淡化，交互时恢复。','muted'))
        section_marker(layout,'屏幕圆角')
        self.add_field(layout, 'screen_corners')
        self.fields['screen_corners'].setToolTip('手动暂停桌面组件时隐藏，圆角区域允许鼠标穿透。')
        self.add_field(layout, 'corner_radius')

    def build_start_menu(self, form):
        from shell_appearance_settings import build_page
        build_page(self, form, 'start')

    def build_notifications(self, form):
        from shell_appearance_settings import build_page
        build_page(self, form, 'notifications')

    def build_cursor_styles(self, form):
        from cursor_style_ui import CursorStylePanel
        from settings_design import section_marker
        service = getattr(getattr(self.tray, 'runtime', None), 'cursor_styles', None)
        if service is not None:
            section_marker(form, '鼠标方案')
            form.addRow(CursorStylePanel(service))

    def build_taskbar(self, form):
        from settings_design import section_marker
        runtime = getattr(self.tray, 'runtime', None)
        section_marker(form, '效果与文字')
        self.add_field(form, 'taskbar_mode')
        self.add_field(form, 'taskbar_text_auto')
        self.add_field(form, 'taskbar_text_mode')
        auto = self.fields['taskbar_text_auto']
        auto.toggled.connect(lambda enabled: self.fields['taskbar_text_mode'].setEnabled(not enabled))
        self.fields['taskbar_text_mode'].setEnabled(not auto.isChecked())
        self.taskbar_text_status=label('自动配色按任务栏所在位置的壁纸选择黑字或白字。多屏共用 Windows 任务栏字色，优先取 Dock 所在屏幕。系统默认任务栏跟随 Windows。','muted')
        form.addRow(self.taskbar_text_status)
        self.add_field(form, 'taskbar_color')
        self.add_field(form, 'taskbar_opacity')
        self.add_field(form, 'taskbar_blur')
        taskbar = getattr(runtime, 'taskbar', None)
        if taskbar:
            taskbar_status = label(taskbar.status, 'muted')
            form.addRow(taskbar_status)
            taskbar.changed.connect(taskbar_status.setText)
            self.action_row(form,'应用状态',button('重试任务栏效果',taskbar.retry))
            controls = tuple(self.fields[key] for key in ('taskbar_mode', 'taskbar_color', 'taskbar_opacity', 'taskbar_blur'))
            if taskbar.payload:
                def installed(success, message):
                    from PyQt5 import sip
                    if sip.isdeleted(taskbar_status):
                        return
                    taskbar_status.setText(message)
                    setup.setEnabled(True)
                    if success:
                        for control in controls:
                            control.setEnabled(True)

                def install_taskbar():
                    if taskbar.install_offline(installed):
                        setup.setEnabled(False)
                        taskbar_status.setText('正在安装任务栏组件和缺失的依赖…')

                setup = button('安装或修复离线组件', install_taskbar)
                form.addRow(setup)
            if taskbar.backend is None:
                import sys
                if sys.platform == 'win32' and sys.getwindowsversion().build >= 22000:
                    from update_sources import DEFAULT_SOURCE
                    download = label(f'<a href="{DEFAULT_SOURCE}">下载完整安装包并安装任务栏效果组件</a>', 'muted')
                    download.setOpenExternalLinks(True)
                    form.addRow(download)
                for control in controls:
                    control.setEnabled(False)
        section_marker(form, '任务栏监控')
        if runtime:
            self.component_row(form, 'resource_taskbar', self.catalog['resource_taskbar'][1],
                               button('监控设置…', lambda: runtime.resources.settings(page=1)))
        else:
            self.add_field(form, 'resource_taskbar')
        section_marker(form, '托盘小动物')
        for key in ('resource_tray_runner_enabled', 'resource_tray_runner_animal', 'resource_tray_runner_metric'):
            self.add_field(form, key)
        from resource_device_picker import DevicePicker
        key = 'resource_tray_runner_device'
        device = self.fields[key] = DevicePicker(getattr(runtime, 'resources', None),
                                                self._draft['resource_tray_runner_metric'], self._draft[key], form.parentWidget())
        device.setAccessibleName(self.catalog[key][1])
        form.addRow(self.field_label(self.catalog[key][1]), device)
        self.add_field(form, 'resource_tray_runner_speed')
        self.fields['resource_tray_runner_enabled'].toggled.connect(self.sync_tray_runner_fields)
        self.fields['resource_tray_runner_metric'].currentIndexChanged.connect(self.sync_tray_runner_fields)
        self.sync_tray_runner_fields()

    def sync_tray_runner_fields(self, selected=None):
        from resource_options import DEVICE_SOURCES
        enabled = self.fields['resource_tray_runner_enabled'].isChecked()
        for key in ('resource_tray_runner_animal', 'resource_tray_runner_metric', 'resource_tray_runner_speed'):
            self.fields[key].setEnabled(enabled)
        metric = self.fields['resource_tray_runner_metric'].currentData()
        device = self.fields['resource_tray_runner_device']
        device.set_metric(metric, selected if isinstance(selected, str) else None)
        device.setEnabled(enabled and metric in DEVICE_SOURCES)

    def build_panel(self, panel):
        from settings_design import section_marker
        panel.addRow(label('外观与收起选项应用到全部卡片，位置和内容分别保存。', 'muted'))
        section_marker(panel,'显示与分类')
        self.add_field(panel, 'panel_enabled')
        self.add_field(panel, 'desktop_auto_sort')
        section_marker(panel,'卡片材质与配色')
        from appearance_presets import PANEL_PRESETS
        self.add_field(panel, 'panel_appearance_source')
        self.add_field(panel, 'panel_content_mode')
        self.add_field(panel, 'panel_backdrop_mode')
        self.fields['panel_backdrop_mode'].setToolTip(BACKDROP_HINT)
        self.panel_preset=ModernComboBox();self.panel_preset.addItem('自定义')
        self.panel_preset.addItems([name for name,_ in PANEL_PRESETS])
        panel.addRow(self.field_label('主题预设'),self.panel_preset)
        self.panel_preset.currentIndexChanged.connect(self.apply_panel_preset)
        self.add_field(panel, 'card_design', visible=False)
        self.add_field(panel, 'panel_material')
        self.add_field(panel, 'panel_theme')
        self.add_field(panel, 'panel_color')
        self.add_field(panel, 'panel_highlight')
        self.add_field(panel, 'panel_opacity')
        self.add_field(panel, 'panel_blur')
        section_marker(panel,'收起与桌面交互')
        self.add_field(panel, 'panel_layer')
        self.add_field(panel, 'panel_locked')
        self.add_field(panel, 'card_snap')
        self.add_field(panel, 'card_snap_distance')
        self.add_field(panel, 'card_edge_hide')
        self.fields['card_snap_distance'].setToolTip('松手时检查与屏幕边缘、相邻卡片的距离。')
        self.add_field(panel, 'panel_auto_hide')
        self.add_field(panel, 'panel_expand_mode')
        self.add_field(panel, 'panel_face')
        self.add_field(panel, 'panel_face_interactive')
        self.add_field(panel, 'panel_face_mood')
        self.add_field(panel, 'panel_face_auto_switch')
        self.add_field(panel, 'panel_face_switch_minutes')
        self.fields['panel_face_auto_switch'].toggled.connect(self.fields['panel_face_switch_minutes'].setEnabled)
        self.add_field(panel, 'panel_face_scale')
        self.add_field(panel, 'panel_face_role')
        self.add_field(panel, 'panel_collapse_style')
        self.add_field(panel, 'panel_capsule_ratio')
        self.add_field(panel, 'panel_ball_diameter')
        self.add_field(panel, 'panel_fold_height')
        self.fields['panel_collapse_style'].currentIndexChanged.connect(self.sync_fold_size)
        self.sync_fold_size()
        self.add_field(panel, 'desktop_icon_mode')
        self.add_field(panel, 'desktop_middle_toggle')
        self.fields['desktop_middle_toggle'].setToolTip('仅点击 Windows 桌面时触发；滚动滚轮、点击任务栏、卡片或其他软件均不触发。')
        self.fields['desktop_icon_mode'].setToolTip('同时显示时可拖入桌面图标；隐藏全部只影响桌面图标视图，不修改文件属性。')
        self.fields['panel_material'].setToolTip('材质控制质感，颜色模式控制明暗，主题色控制配色；全部桌面卡片同步。')
        self.fields['panel_capsule_ratio'].setToolTip('胶囊宽度按卡片展开宽度的百分比计算。')
        section_marker(panel,'分组与尺寸')
        self.action_row(panel,'面板管理',button('新建面板',lambda:self.tray.runtime.panels.new_panel()),button('分组与合并',lambda:self.tray.runtime.panels.manage_groups()))
        panel.addRow(label('支持默认分类、自定义格式与多个合并组，文件只保存引用。','muted'))

        scale=ModernSpinBox();scale.setRange(50,150);scale.setAccessibleName('卡片整体缩放（%）');self.fields['card_scale']=scale
        self.action_row(panel,'卡片缩放（%）',scale,button('尺寸与文字…',lambda:self.tray.runtime.open_card_sizing()))
        panel.addRow(label('标题字号同步；便签正文单独设置。宽高可自由拖动，同一合并组共用尺寸。','muted'))
        self.fields['panel_material'].currentIndexChanged.connect(self.panel_material_changed)
        self.fields['panel_appearance_source'].currentIndexChanged.connect(self.sync_appearance_sources)

    def build_widgets(self, panel):
        from settings_design import section_marker
        section_marker(panel,'时钟与日历')
        self.component_row(panel, 'clock_enabled', '桌面时钟', button('时钟设置', lambda:self.tray.runtime.clock.open_settings()))
        self.add_field(panel, 'clock_idle_fade')
        self.component_row(panel, 'calendar_enabled', '桌面日历', button('日历设置', lambda:self.tray.runtime.calendar.open_settings()))
        self.add_field(panel, 'calendar_idle_fade')
        section_marker(panel,'便签与原生卡片')
        self.component_row(panel, 'notes_enabled', '便签卡片', button('新建便签', self.new_note), button('管理与搜索', lambda:self.tray.runtime.notes.manage()))
        self.add_field(panel, 'note_appearance_source')
        self.add_field(panel, 'note_content_mode')
        self.add_field(panel, 'note_style')
        self.fields['note_appearance_source'].currentIndexChanged.connect(self.sync_appearance_sources)
        panel.addRow(label('便签支持文字格式、待办与自动保存，删除后可恢复。内容保存在本机，导出配置包含正文。','muted'))
        self.add_field(panel, 'custom_card_content_mode')
        self.action_row(panel,'自定义桌面卡片',button('原生卡片编辑器…',lambda:self.tray.runtime.open_custom_cards()))

    def build_visuals(self, panel):
        from settings_design import section_marker
        section_marker(panel,'每日图片')
        self.add_field(panel, 'daily_picture_enabled')
        self.add_field(panel, 'daily_picture_idle_fade')
        self.add_field(panel, 'daily_picture_appearance_source')
        self.add_field(panel, 'daily_picture_content_mode')
        self.add_field(panel, 'daily_picture_material')
        self.add_field(panel, 'daily_picture_color')
        self.add_field(panel, 'daily_picture_source')
        self.add_field(panel, 'daily_picture_interval')
        def choose_picture(folder=False):
            from daily_picture_card import choose_local
            choose_local(self.tray.runtime,folder=folder)
        self.action_row(panel,'本地图片',button('选择图片…',lambda:choose_picture()),
                        button('选择文件夹…',lambda:choose_picture(True)))
        section_marker(panel,'音乐频谱')
        self.add_field(panel, 'spectrum_enabled')
        self.add_field(panel, 'spectrum_idle_fade')
        self.add_field(panel, 'spectrum_style')
        self.add_field(panel, 'spectrum_appearance_source')
        self.add_field(panel, 'spectrum_backdrop_mode')
        self.fields['spectrum_backdrop_mode'].setToolTip(BACKDROP_HINT)
        self.add_field(panel, 'spectrum_layer')
        self.add_field(panel, 'spectrum_color_mode')
        self.add_field(panel, 'spectrum_mono_color')
        self.fields['spectrum_enabled'].setToolTip('跟随默认播放设备的声音。拖动频谱移动，拖右下角调整大小，右键可切换样式或锁定。')
        section_marker(panel,'桌面文字水印')
        from feature_config import WATERMARK_TEXT_LIMIT
        for key in ('enabled','idle_fade','text','color','auto_contrast','size','angle','opacity','layer','mode','position','density'):
            self.add_field(panel, 'watermark_'+key)
        self.fields['watermark_text'].setMaxLength(WATERMARK_TEXT_LIMIT)
        self.fields['watermark_mode'].currentIndexChanged.connect(self.sync_watermark_fields)
        panel.addRow(label('单一水印显示在主屏幕，平铺覆盖每个屏幕。鼠标和键盘输入穿透水印。','muted'))
        for key in ('daily_picture_appearance_source', 'spectrum_appearance_source', 'spectrum_color_mode'):
            self.fields[key].currentIndexChanged.connect(self.sync_appearance_sources)

    def build_capsules(self, panel):
        from flash_data import COLORS
        from settings_design import section_marker
        section_marker(panel,'灵动胶囊')
        self.component_row(panel,'resource_enabled','显示灵动胶囊',button('打开详情',lambda:self.tray.runtime.resources.open()),button('显示与采样…',lambda:self.tray.runtime.resources.settings()))
        self.add_field(panel, 'resource_idle_fade')
        self.add_field(panel, 'resource_bt_tray')
        self.add_field(panel, 'resource_ai_tray')

        section_marker(panel,'闪念胶囊')
        self.component_row(panel,'flash_enabled','显示贴边胶囊',button('记一条',lambda:self.tray.runtime.flash.open(compose=True)),button('查看闪念',lambda:self.tray.runtime.flash.open()))
        self.add_field(panel, 'flash_idle_fade')
        self.add_field(panel, 'flash_appearance_source')
        self.add_field(panel, 'flash_content_mode')
        self.add_field(panel, 'flash_backdrop_mode')
        self.fields['flash_backdrop_mode'].setToolTip('动态透明实时透出后方的窗口与桌面。仅壁纸使用所在屏幕的壁纸。')
        self.add_field(panel, 'flash_palette')
        self.fields['flash_appearance_source'].currentIndexChanged.connect(self.sync_appearance_sources)
        self.add_field(panel, 'flash_color')
        from flash_view import color_icon
        for index,key in enumerate(COLORS):self.fields['flash_color'].setItemIcon(index,color_icon(key))
        self.add_field(panel, 'flash_side')
        self.add_field(panel, 'flash_edge_hide')
        self.add_field(panel, 'flash_drop')
        self.add_field(panel, 'flash_auto_hide')
        self.add_field(panel, 'flash_delay')

    def build_apps(self, apps):
        tray, api = self.tray, self.api
        from settings_design import section_marker
        section_marker(apps,'Dock 应用')
        apps.addRow(label('把应用、文件或文件夹固定到 Dock。移除快捷入口时，原文件和文件夹保留在原处。', 'muted'))
        self.action_row(apps,'应用列表',button('批量管理…',self.open_batch))
        self.add_field(apps, 'reorder')
        self.add_field(apps, 'running_dots')
        apps.addRow(label('也可直接拖入应用或快捷方式。Dock 仅保存快捷引用，移除入口不会删除原文件。', 'muted'))

    def build_running(self, running):
        tray, api = self.tray, self.api
        from settings_design import section_marker
        section_marker(running,'后台运行')
        running.addRow(label('空闲时自动释放隐藏的收纳窗口、资源页和可重建缓存。', 'muted'))
        self.add_field(running, 'hide_tray')
        section_marker(running, '启动动画')
        preview = button('预览动画', self.preview_startup_animation)
        preview.setAccessibleName('预览启动动画')
        self.component_row(running, 'startup_animation', self.catalog['startup_animation'][1], preview)
        self.add_field(running, 'startup_animation_style')
        section_marker(running,'开机启动')
        self.add_field(running, 'autostart')
        running.addRow(label('启动后恢复上次的显示与运行状态。', 'muted'))
        self.startup_status = label('', 'muted')
        running.addRow(self.startup_status)
        self.startup_path = QLineEdit()
        self.startup_path.setReadOnly(True)
        self.startup_path.setAccessibleName('已登记的自启动路径')
        running.addRow(self.field_label('已登记路径'), self.startup_path)
        self.current_startup_path = QLineEdit(api.SCRIPT_PATH)
        self.current_startup_path.setReadOnly(True)
        self.current_startup_path.setAccessibleName('当前运行文件路径')
        running.addRow(self.field_label('当前运行路径'), self.current_startup_path)
        startup_actions = QHBoxLayout()
        self.startup_check = button('检测自启动路径', self.check_startup)
        self.startup_repair = button('修复并启用自启动', self.repair_startup)
        startup_actions.addWidget(self.startup_check)
        startup_actions.addWidget(self.startup_repair)
        startup_actions.addStretch()
        running.addRow('', startup_actions)
        running.addRow(label('修复会立即将当前运行版本登记为开机自启动，其他未保存的设置保持不变。', 'muted'))
        self.add_field(running, 'startup_priority')
        self.add_field(running, 'startup_delay')
        running.addRow(label('启用后在登录时尽早启动。设为 0 秒可免除程序等待；进程优先级作用于运行期间。', 'muted'))
        section_marker(running,'组件暂停')
        self.add_field(running, 'game_mode')
        self.add_field(running, 'fullscreen_detection')
        running.addRow(label('手动暂停会隐藏 Dock、卡片、胶囊、任务栏监控和圆角。全屏自动暂停独立启用，保留已置顶的任务栏监控，退出全屏后恢复。', 'muted'))

    def preview_startup_animation(self):
        from startup_animation import StartupAnimation
        if self.findChild(StartupAnimation) is not None:
            return
        style = self.fields['startup_animation_style'].currentData()
        animation = StartupAnimation(style, self.tray.cfg['lang'], self)
        animation.play(self.screen())

    def build_updates(self, updates):
        from settings_design import section_marker
        from update_sources import PACKAGE_LABELS
        service=getattr(getattr(self.tray,'runtime',None),'updater',None)
        section_marker(updates,'应用更新')
        self.update_kind=ModernComboBox()
        for kind,name in PACKAGE_LABELS.items():
            if kind=='portable_dotnet' and (not service or service.local_kind!=kind):continue
            self.update_kind.addItem(name+('（当前）' if service and service.local_kind==kind else ''),kind)
        if service:self.update_kind.setCurrentIndex(max(0,self.update_kind.findData(service.kind)))
        self.update_kind.currentIndexChanged.connect(lambda _:service and service.select_kind(self.update_kind.currentData()))
        updates.addRow('更新版本类型',self.update_kind)
        self.update_status=label('当前版本 '+VERSION,'muted')
        self.update_status.setTextFormat(Qt.PlainText)
        self.update_status.setWordWrap(True)
        updates.addRow(self.update_status)
        self.update_progress=QProgressBar()
        self.update_progress.setAccessibleName('更新下载进度')
        self.update_progress.hide()
        updates.addRow(self.update_progress)
        self.update_check=button('检查更新',self.check_update)
        self.update_apply=button('下载更新',self.apply_update,'primary')
        self.update_apply.setEnabled(False)
        self.update_link=button('查看发布页',self.open_update_link)
        self.action_row(updates,'更新操作',self.update_check,self.update_apply,self.update_link)
        section_marker(updates,'检查方式')
        self.add_field(updates, 'check_updates_on_start')
        self.add_field(updates, 'update_use_proxy')
        section_marker(updates,'更新来源')
        self.add_field(updates, 'update_source')
        updates.addRow(label('支持 GitHub 正式发布和 HTTPS 版本清单。安装成功后自动删除本次下载的安装包。','muted'))

    def build_usage(self, usage):
        from usage_stats_view import UsagePage
        self.usage_page = UsagePage(self, usage, self._usage_view_state)

    def build_info(self, info):
        from settings_design import section_marker
        info.addRow(label('大肥鱼Dock  ' + VERSION, 'section'))
        info.addRow(label('Windows 桌面整理与美化工具，集成快捷启动、分类收纳、资源监控和桌面组件。', 'muted'))
        info.addRow('维护作者', label(AUTHOR))
        info.addRow('平台', label('Windows 10 / 11 · x64'))
        info.addRow('项目许可', label('GPL-3.0-only · 正文见发行文件 LICENSE。'))
        info.addRow('第三方许可', label('PyQt5 GPLv3；Qt、Python 等许可见发行文件 licenses。'))
        self.project = label('')
        self.project.setOpenExternalLinks(False)
        self.project.linkActivated.connect(lambda url: self.tray.dock.launch(url))
        self.project.setText('<a href="%s">BigFishDockpro</a>' % PROJECT_URL)
        info.addRow('项目地址', self.project)
        section_marker(info, '开源致谢')
        links = (
            '<a href="https://github.com/WKaleXD/iOS-style-Dock">iOS-style-Dock</a>',
            '<a href="https://github.com/MoFeng2223/BrimDeck">BrimDeck</a>',
            '<a href="https://github.com/deviffyy/OpenQuota">OpenQuota</a>',
            '<a href="https://github.com/AsamiAkito/wisland">Wisland</a>',
            '<a href="https://github.com/hmgvibe/FullWidget">FullWidget</a>',
        )
        credits = label('感谢 ' + '、'.join(links) + ' 等开源项目。完整致谢和许可见 README 与发行包。', 'muted')
        credits.setOpenExternalLinks(False)
        credits.linkActivated.connect(lambda url: self.tray.dock.launch(url))
        info.addRow(credits)

    def build_data(self, form):
        from settings_design import section_marker
        section_marker(form, '本机数据与迁移')
        path = label(self.api.CONFIG_DIR)
        path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        data_actions = QHBoxLayout()
        data_actions.addWidget(path, 1)
        data_actions.addWidget(button('打开目录', self.open_data))
        form.addRow(self.field_label('数据目录'), data_actions)
        form.addRow(label('config.json 保存 Dock、桌面收纳记录与面板布局。卸载默认保留个人配置。', 'muted'))
        self.action_row(form, '配置迁移', button('导入配置…', self.import_configuration), button('导出配置…', self.export_configuration))
        self.transfer_status = label(self._transfer_message, 'muted')
        form.addRow(self.transfer_status)
        self.config_status = label('', 'muted')
        form.addRow(self.config_status)
        self.config_recovery = button('恢复默认配置…', self.recover_configuration)
        form.addRow(self.config_recovery)
        runtime = getattr(self.tray, 'runtime', None)
        if runtime:
            section_marker(form, '整理工具')
            self.action_row(form, '桌面整理', button('撤销上次整理', runtime.productivity.undo),
                            button('布局方案…', runtime.productivity.open_layouts))
            self.action_row(form, '查找与修复', button('统一搜索…', runtime.productivity.open_search),
                            button('失效入口检查…', runtime.productivity.open_references))

    def after_close(self):
        self._search_delay.stop()
        # Only the small, clean landing page can be reopened without rebuilding.
        # Never retain a detailed editor, an import or pending interactive state.
        if (self.in_hub() and self.section_index == HOME and not self._mounted
                and not self._previous_page and not self._suspended and not self.setting_query.text()
                and not self.hub.pending and not self.has_draft() and not self.hub.home.isVisibleTo(self.hub)
                and len(self.hub.rows) <= self.hub.BATCH and not self.tray.runtime.closed):
            self._idle_release.timer.setInterval(8000)
            self._idle_release.timer.start()
            return
        self.release_idle_resources()

    def release_idle_resources(self):
        if self.isVisible() or self._suspended:return False
        if getattr(self.tray,'settings_dialog',None) is self:del self.tray.settings_dialog
        self.deleteLater()
        return True

    def component_row(self, form, key, title, *actions):
        row = QHBoxLayout()
        row.setSpacing(8)
        check = ModernCheckBox(title)
        self.fields[key] = check
        row.addWidget(check, 1)
        for action in actions:
            row.addWidget(action)
        form.addRow(row)

    def action_row(self,form,title,*widgets):
        container=QWidget();row=QHBoxLayout(container);row.setContentsMargins(0,0,0,0);row.setSpacing(8)
        caption=label(title, 'field-label');row.addWidget(caption)
        for widget in widgets:
            if isinstance(widget,QSpinBox):widget.setFixedWidth(106)
            row.addWidget(widget)
        row.addStretch()
        form.addRow(container)

    def section(self, index, page):
        form = QFormLayout(page)
        form.setContentsMargins(2, 8, 12, 12)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        form.addRow(label(PAGES[index], 'page-title'))
        return form

    def sync_fold_size(self):
        shape = self.fields['panel_collapse_style'].currentData()
        self.fields['panel_capsule_ratio'].setEnabled(shape == 'capsule')
        self.fields['panel_ball_diameter'].setEnabled(shape == 'ball')
        self.fields['panel_fold_height'].setEnabled(shape != 'ball')

    def face_role(self, form, key, title):
        from face_role_controls import add_role_controls
        from grok_face_model import DEFAULTS as GROK_DEFAULTS
        role = add_role_controls(self,form,self.tray.runtime,self.status,self._draft[key],
                                 grok_values={name:self._draft['panel_'+name] for name in GROK_DEFAULTS},
                                 interactive=self.fields['panel_face_interactive'].isChecked,
                                 auto_switch=self.fields['panel_face_auto_switch'],interval=self.fields['panel_face_switch_minutes'],
                                 standard_mood=self.fields['panel_face_mood'])
        self.fields[key] = role
        self.fields.update(('panel_'+name,field) for name,field in role.grok_fields.items())

    def panel_material_changed(self):
        if getattr(self,'_profile_loading',False) or self.applying_dock_preset:return
        from appearance_presets import material_design
        field=self.fields['card_design'];value=material_design(self.fields['panel_material'].currentData(),field.currentData())
        field.setCurrentIndex(field.findData(value))
        if self.fields['panel_material'].currentData()=='clear':
            self.fields['panel_opacity'].setValue(0);self.fields['panel_highlight'].setValue(0)
        elif self.fields['panel_opacity'].value()==0 and self.fields['panel_highlight'].value()==0:
            from appearance_presets import PANEL_PRESETS
            values=next((v for _,v in PANEL_PRESETS if v['material']==self.fields['panel_material'].currentData()),dict(opacity=38,highlight=45))
            self.fields['panel_opacity'].setValue(values['opacity']);self.fields['panel_highlight'].setValue(values['highlight'])

    def material_changed(self):
        if not self.applying_dock_preset and self.fields['dock_material'].currentData()=='clear':
            self.fields['clear_background'].setChecked(True)
            self.fields['transparency'].setValue(0);self.fields['dock_highlight'].setValue(0)
        if not self.applying_dock_preset and self.fields['dock_material'].currentData()!='clear' and self.fields['clear_background'].isChecked():
            self.fields['clear_background'].setChecked(False)
            from appearance_presets import PANEL_PRESETS
            material=self.fields['dock_material'].currentData()
            values=next((v for _,v in PANEL_PRESETS if v['material']==material),dict(opacity=38,highlight=45,blur=6))
            if self.fields['transparency'].value()==0: self.fields['transparency'].setValue(values['opacity'])
            if self.fields['dock_highlight'].value()==0: self.fields['dock_highlight'].setValue(values['highlight'])
            if material=='crystal':self.fields['blur_px'].setValue(values['blur'])

    def apply_dock_preset(self, index):
        if index <= 0: return
        self.applying_dock_preset = True
        for key, value in DOCK_PRESETS[index-1][1].items():
            field = self.fields[key]
            if isinstance(field, QComboBox): field.setCurrentIndex(field.findData(value))
            elif isinstance(field, QSpinBox): field.setValue(100-value if key == 'transparency' else value)
            elif isinstance(field, QLineEdit): field.setText(value)
            else: field.setChecked(value)
        self.applying_dock_preset = False

    def customize_dock(self, *args):
        if not self.applying_dock_preset: self.dock_preset.setCurrentIndex(0)

    def position_changed(self):
        self.fields['custom_bottom'].setEnabled(self.fields['position'].currentData() == 'custom')

    def refresh_shared_panel_fields(self):
        if self.import_candidate is not None:
            return
        from panel_preferences import CONFIG_KEYS
        # A menu can change one shared preference while other card fields
        # have unsaved edits. Only follow fields still on their old values.
        current = {key: self.tray.cfg[key] for key in CONFIG_KEYS + ('card_design',)}
        draft = self.draft_values()
        updates = {key: val for key, val in current.items()
                   if draft[key] == self._shared_baseline[key] and val != draft[key]}
        self._shared_baseline.update(current)
        if updates:
            self.set_draft_values(updates)
        self.refresh_preset_names(self.profile_candidate())

    def fill_fields(self, cfg):
        self._runtime_switch_baseline = {key: cfg[key] for key in self._runtime_switch_keys}
        self.set_draft_values({key: cfg[key] for key in self.catalog})
        if 'position' in self.fields:
            self.position_changed()
        self.refresh_preset_names(cfg)
        self.load_profile(cfg)

    def reveal(self):
        link_color = QApplication.palette().color(QPalette.Link).name()
        if 'project' in self.__dict__:
            self.project.setText('<a style="color:%s" href="%s">BigFishDockpro</a>' % (link_color, PROJECT_URL))
        cfg = self.tray.cfg
        self.import_candidate=None;self.import_path=None
        self.default_candidate = None
        self.set_transfer_message(self.transfer_help)
        self._manual_dimensions=list(cfg.get('settings_manual_size',[]));self._custom_density=cfg.get('settings_custom_density',100)
        self._shared_baseline = {key: cfg[key] for key in self.catalog}
        self.fill_fields(dict(cfg,settings_size='medium'));self.adapt_interface()
        runtime = getattr(self.tray, 'runtime', None)
        if runtime:
            runtime.taskbar.reconcile_status()
            self.update_changed(runtime.updater.message)
        if 'startup_status' in self.__dict__:
            self.check_startup()
        if self.in_hub():
            if self.section_index == HOME and self.hub.keys != [key for key in cfg.get('settings_favorites', []) if key in self.hub.index]:
                self.hub.refresh()
            else:
                self.hub.sync()
        else:
            self.status.setText('未保存的修改会在关闭时放弃。')
        self.refresh_config_status()
        usage = self.__dict__.get('usage_page')
        if usage is not None:
            usage.refresh()
        self.move(self.available_interface_area().center() - self.rect().center())
        self.showNormal() if self.isMinimized() else self.show()
        self.raise_()
        self.activateWindow()

    def stage_defaults(self):
        from default_settings import apply, load
        try:
            preset = load()
            candidate = apply(self.tray.cfg, preset)
        except (OSError, ValueError, KeyError, TypeError) as error:
            self.api.log('读取默认设置失败：'+str(error))
            self.status.setText('无法载入默认设置。')
            return False
        self.import_candidate = None
        self.import_path = None
        self.default_candidate = preset
        self._manual_dimensions = list(candidate['settings_manual_size'])
        self._custom_density = candidate['settings_custom_density']
        self.fill_fields(candidate)
        self.adapt_interface()
        self.set_transfer_message(self.transfer_help)
        self.status.setText('已载入默认设置，点击「保存设置」应用。')
        return True

    def import_configuration(self):
        path,_=QFileDialog.getOpenFileName(self,'导入 BigFishDockpro 配置','','JSON 配置 (*.json);;所有文件 (*)')
        if path:self.stage_import(path)

    def stage_import(self,path):
        try:
            from config_transfer import read_configuration
            cfg=read_configuration(path,self.api)
        except (OSError,ValueError,TypeError,RecursionError) as error:
            self.api.log('导入配置失败: '+str(error))
            self.status.setText('导入失败，当前配置未更改：'+str(error)[:80]);return False
        self.default_candidate = None
        self.fill_fields(cfg);self.import_candidate=cfg;self.import_path=path
        self.set_transfer_message('已载入 %d 个 Dock 入口、%d 个卡片、%d 张便签。保存后替换当前配置，关闭则放弃；文件仅保存路径引用，便签包含正文。'%(len(cfg['items']),len(cfg['desktop_panels']),len(cfg['sticky_notes'])))
        self.status.setText('配置已预览，尚未应用；点击“保存设置”生效。');return True

    def export_configuration(self):
        path,_=QFileDialog.getSaveFileName(self,'导出 BigFishDockpro 配置','BigFishDockpro-配置.json','JSON 配置 (*.json)')
        if path:self.export_to(path)

    def export_to(self,path):
        try:
            from config_transfer import export_configuration
            export_configuration(path,self.tray.cfg,self.api)
        except (OSError,ValueError,TypeError) as error:
            self.api.log('导出配置失败: '+str(error))
            self.status.setText('导出失败：'+str(error)[:80]);return False
        self.status.setText('已导出当前已保存的配置，未保存的修改未包含。');return True

    def apply_imported_state(self):
        self.api.set_lang(self.tray.cfg['lang'])
        self.tray.dock._sys_light=self.api.system_is_light()
        apply_theme(QApplication.instance(),self.tray.dock.is_light())
        runtime=getattr(self.tray,'runtime',None)
        if runtime:
            runtime.panels.shown=self.tray.cfg['panels_visible']
            runtime.was_dock_visible=self.tray.cfg['dock_visible']
            if 'flash' in vars(runtime) or self.tray.cfg['flash_enabled']:
                runtime.flash.sync(reload=True)
            runtime.apply_settings()
            if getattr(runtime,'notes',None):runtime.notes.reload()
            runtime.layout.apply()
            self.tray.dock.setVisible(self.tray.cfg['dock_visible'] and not runtime.game_active)
        else:self.tray.dock.reload()
        self.tray.dock.apply_layer()
        importer=getattr(self.tray,'importer',None)
        if importer and importer.dialog:importer.dialog.render()

    def reject(self):
        self.import_candidate=None;self.import_path=None
        self.default_candidate = None
        self.set_transfer_message(self.transfer_help)
        super().reject()

    def open_data(self):
        try:
            os.makedirs(self.api.CONFIG_DIR, exist_ok=True)
            from external_launch import startfile
            startfile(self.api.CONFIG_DIR)
        except OSError as error:
            self.api.log('打开数据目录失败: ' + str(error))
            self.status.setText('无法打开数据目录，请检查目录是否可用。')

    def commit(self):
        import re
        notes=getattr(getattr(self.tray,'runtime',None),'notes',None)
        if notes and not notes.flush():
            self.status.setText('便签尚未保存，请先保存便签后重试。');return
        runtime=getattr(self.tray,'runtime',None)
        flash=vars(runtime).get('flash') if runtime else None
        if flash and not flash.save_draft():
            self.status.setText('闪念草稿尚未保存，请先检查后重试。');return
        imported=self.import_candidate is not None
        defaults_selected = self.default_candidate is not None
        previous=copy.deepcopy(self.tray.cfg)
        cfg = copy.deepcopy(self.import_candidate) if imported else dict(self.tray.cfg)
        if defaults_selected:
            from default_settings import apply
            cfg = apply(self.tray.cfg, self.default_candidate)
        for key, value in self.draft_values().items():
            if not (imported or defaults_selected) and key in self._runtime_switch_baseline and value == self._runtime_switch_baseline[key]:
                continue
            cfg[key] = value
        cfg = self.stage_profile(cfg)
        cfg['settings_manual_size']=list(self._manual_dimensions)
        cfg['settings_custom_density']=self._custom_density
        for key in ('theme_color', 'panel_color', 'spectrum_mono_color', 'daily_picture_color', 'watermark_color'):
            if cfg[key] and not re.fullmatch(r'#[0-9a-fA-F]{6}', cfg[key]):
                self.status.setText('主题色请使用 #RRGGBB，或留空使用默认色。')
                return
            cfg[key] = cfg[key].lower()
        cfg['watermark_color'] = cfg['watermark_color'] or '#ffffff'
        if cfg['update_source'] and not cfg['update_source'].startswith('https://'):
            self.status.setText('更新源必须是 HTTPS 发布地址或版本清单地址。')
            return
        backup=None
        if imported:
            runtime=getattr(self.tray,'runtime',None)
            importer=getattr(self.tray,'importer',None)
            dialog=importer.dialog if importer else None
            if dialog and (dialog.pending_add or dialog.pending_remove):
                self.status.setText('请先保存或关闭应用批量管理中的待保存改动，再保存导入配置。');return
            if runtime and (runtime.layout.pending or not runtime.layout.screens()):
                self.status.setText('显示器正在切换，请稍后再保存导入配置。');return
            try:
                from config_transfer import backup_before_import
                backup=backup_before_import(self.api,previous,self.import_path)
            except (OSError,ValueError) as error:
                self.api.log('配置备份失败: '+str(error))
                self.status.setText('无法备份当前配置，未导入：'+str(error)[:80]);return
        if not imported and cfg==previous:
            self.default_candidate = None
            self.status.setText('设置未变化，无需重复刷新。');return
        startup_changed = cfg['autostart'] != self.tray.cfg['autostart']
        if startup_changed and not self.api.set_autostart(cfg['autostart']):
            self.status.setText('启动项保存失败，设置尚未应用。请查看日志。')
            return
        if not imported and not defaults_selected:
            from settings_quick import track_changes
            track_changes(previous, cfg, self.catalog)
        recover=imported and self.api.config_status().get('blocked',False)
        saved=self.api.recover_config_defaults(cfg) if recover else self.api.save_config(cfg)
        self.refresh_config_status()
        if saved is False:
            if startup_changed and not self.api.set_autostart(self.tray.cfg['autostart']):
                self.status.setText('配置保存失败，且自启动恢复失败，请检测修复启动项。');return
            self.status.setText('配置保存失败，设置尚未应用。请检查数据目录权限。')
            return
        self.tray.cfg.update(cfg)
        self._profile_loading=True
        if imported or defaults_selected:
            action = '导入配置' if imported else '默认设置'
            try:self.apply_imported_state()
            except Exception as error:
                self.api.log(action+'应用失败: '+str(error))
                self.tray.cfg.clear();self.tray.cfg.update(previous)
                restored=self.api.save_config(previous)
                startup_restored=not startup_changed or self.api.set_autostart(previous['autostart'])
                ui_restored=True
                try:self.apply_imported_state()
                except Exception as rollback_error:
                    ui_restored=False;self.api.log('界面恢复失败: '+str(rollback_error))
                message=action+'应用失败，原配置已恢复，可重新尝试。' if ui_restored else '原配置已恢复，请重启程序以恢复界面。'
                if not startup_restored:message='原配置已恢复，但自启动恢复失败，请检测修复启动项。'
                self.status.setText(message if restored else '恢复配置失败，请检查数据目录。')
                return
            if imported:
                service=getattr(getattr(self.tray,'runtime',None),'productivity',None)
                if service:service.history.entries.clear();service.history.message='配置已导入，整理记录已清空'
                self.import_candidate=None;self.import_path=None
                self.set_transfer_message('导入已保存。导入前备份：'+backup.name+'；可从数据目录重新导入恢复。')
            self.default_candidate = None
            self.tray._quick_history = []
        else:
            from settings_effects import apply_changes
            apply_changes(self.tray,self.api,previous)
        self._runtime_switch_baseline = {key: self.tray.cfg[key] for key in self._runtime_switch_keys}
        self.set_draft_values(self._runtime_switch_baseline)
        self.load_profile(self.tray.cfg)
        self.refresh_preset_names(self.tray.cfg)
        if previous.get('autostart') != self.tray.cfg['autostart']:
            self._startup_job = None
        if 'startup_status' in self.__dict__:
            self.check_startup()
        self._shared_baseline = {key: self.tray.cfg[key] for key in self.catalog}
        if self.in_hub():
            self.hub.refresh()
            self.save.hide()
        self.status.setText('设置已保存并生效，可继续调整。')
        taskbar=getattr(getattr(self.tray,'runtime',None),'taskbar',None)
        error=getattr(taskbar,'error','') or getattr(getattr(taskbar,'text',None),'error','')
        if error:self.status.setText(error)

    def check_startup(self):
        from background_worker import ReadJob
        from startup_service import inspect_startup
        self.startup_status.setText('正在检测自启动路径…')
        if self._startup_job is not None:
            return
        self._startup_job = ReadJob(inspect_startup, self.api)
        self._startup_job.finished.connect(self.startup_checked)
        self._startup_job.start()

    def startup_checked(self):
        job = self._startup_job
        if job is None or self.sender() is not job:
            return
        self._startup_job = None
        if 'startup_status' not in self.__dict__:
            return
        if job.error:
            self.startup_status.setText('检测自启动路径失败，请重试。')
            return
        self.show_startup_result(job.value)

    def show_startup_result(self, result):
        self.startup_status.setText(result['message'])
        self.startup_path.setText(result['path'] or '未登记')
        self.startup_path.setCursorPosition(0)
        self.startup_path.setToolTip(str(result['command']))
        self.current_startup_path.setText(self.api.SCRIPT_PATH)
        self.current_startup_path.setCursorPosition(0)
        self.current_startup_path.setToolTip(result['expected'])

    def repair_startup(self):
        from startup_service import inspect_startup, repair_startup
        # A check begun before repair must never replace the verified result.
        self._startup_job = None
        success, message = repair_startup(self.api, self.tray.cfg)
        if success:
            self.tray.cfg['autostart'] = True
            self.fields['autostart'].setChecked(True)
        self.show_startup_result(inspect_startup(self.api))
        self.startup_status.setText(message)
        self.status.setText(message)

    def new_note(self):
        identity=self.tray.runtime.notes.new()
        if identity:self.fields['notes_enabled'].setChecked(True)

    def open_batch(self):
        runtime = getattr(self.tray, 'runtime', None)
        if runtime:
            runtime.show_batch()
        else:
            self.tray.importer.show()

    def check_update(self):
        if self.fields['update_source'].text().strip() != self.tray.cfg['update_source'] or self.fields['update_use_proxy'].isChecked() != self.tray.cfg['update_use_proxy']:
            self.update_status.setText('请先保存更新设置，再执行检查。')
            return
        if hasattr(self.tray, 'runtime'):
            self.tray.runtime.updater.check()

    def update_changed(self, message):
        if 'update_status' not in self.__dict__:
            return
        self.update_status.setText(message)
        service=self.tray.runtime.updater
        busy=service.phase in ('downloading','cancelling','applying')
        self.update_link.setEnabled(bool(service.release_url))
        self.update_kind.setEnabled(not busy)
        self.update_check.setEnabled(not busy and service.phase!='checking')
        self.update_progress.setVisible(service.phase in ('downloading','cancelling'))
        self.update_progress.setRange(0,100 if service.percent>=0 else 0)
        self.update_progress.setValue(max(0,service.percent))
        ready=service.phase=='ready'
        caption='安装并重启' if service.kind=='installer' else '替换并重启'
        self.update_apply.setText('取消下载' if service.phase in ('downloading','cancelling') else caption if ready else '下载更新')
        available=(service.result or {}).get('packages',{})
        self.update_apply.setEnabled(ready or service.phase=='downloading' or
                                     (service.phase=='available' and service.kind in available and not service.downloader))

    def apply_update(self):
        from pathlib import Path
        import sys
        from update_packages import install_directory
        from update_sources import PACKAGES, PORTABLE
        service=self.tray.runtime.updater
        if service.phase=='downloading':
            service.cancel_download()
            return
        if (self.fields['update_source'].text().strip(),self.fields['update_use_proxy'].isChecked())!=service.source_key():
            self.update_status.setText('请先保存更新来源和代理设置，再执行更新。')
            return
        if service.phase!='ready':
            service.start_download()
            return
        installed=service.kind=='installer'
        inplace=service.local_kind=='installer' if installed else service.local_kind.startswith('portable')
        if inplace:
            target=Path(sys.executable)
        elif installed:
            target=install_directory()/PORTABLE
        else:
            directory=QFileDialog.getExistingDirectory(self,'选择便携版保存位置')
            if not directory:return
            target=Path(directory)/PACKAGES[service.kind]
        action='安装并重启' if installed else '替换并重启'
        details=f'版本 {service.package["version"]}\n程序位置：{target}\n\n'
        details+=('安装成功后自动删除本次下载的安装包。' if installed else '个人设置和桌面布局会保留。')
        confirm=QMessageBox(QMessageBox.Question,action,details,parent=self)
        confirm.setTextFormat(Qt.PlainText)
        accept=confirm.addButton(action,QMessageBox.AcceptRole)
        cancel=confirm.addButton('取消',QMessageBox.RejectRole)
        confirm.setDefaultButton(cancel)
        backup=QCheckBox('额外保留旧版程序备份') if not installed and inplace else None
        if backup:confirm.setCheckBox(backup)
        confirm.exec_()
        if confirm.clickedButton() is accept:service.apply(target,bool(backup and backup.isChecked()))

    def open_update_link(self):
        if hasattr(self.tray, 'runtime') and self.tray.runtime.updater.release_url:
            self.tray.dock.launch(self.tray.runtime.updater.release_url)

    def search_targets(self):
        from settings_quick import search_rows
        return search_rows(self.catalog, self.tray.runtime)

    def focus_search(self):
        self.setting_query.setFocus(Qt.ShortcutFocusReason)
        self.setting_query.selectAll()

    def eventFilter(self, watched, event):
        if watched is self.__dict__.get('setting_query'):
            if event.type() == QEvent.KeyPress and event.key() == Qt.Key_Escape and watched.text():
                watched.clear()
                return True
            if event.type() in (QEvent.FocusIn, QEvent.FocusOut) and 'save' in self.__dict__:
                self.save.setDefault(event.type() == QEvent.FocusOut and not self.in_hub())
        return super().eventFilter(watched, event)

    def queue_search(self, text):
        if text.strip():
            self._search_delay.start()
        else:
            self.switch_section(self.section_index)

    def show_results(self):
        self._search_delay.stop()
        query = self.setting_query.text().strip()
        if query:
            self.tabs.clear_selection()
            self.show_hub(query)

    def search_settings(self):
        if not self.setting_query.text().strip():
            self.focus_search()
            return
        self.show_results()
        self.hub.first_result()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and self.setting_query.text():
            self.setting_query.clear()
            self.focus_search()
            return
        super().keyPressEvent(event)

    def focus_setting(self,key):
        if key.startswith(('@metric/', 'resource_')) and key not in self.catalog:
            from settings_quick import resource_options
            if key in resource_options():
                self.tabs.setCurrentIndex(HOME)
                self.hub.show_one(key)
                return
        if key.startswith('@editor/'):
            from settings_shortcuts import component_links
            for entry in component_links(self.tray.runtime,self.catalog):
                if entry.key==key:
                    self.open_secondary(entry.action)
                    return
            self.status.setText('该组件已关闭。请重新搜索或从「组件设置」选择当前组件。')
            return
        if key in PAGE_TARGETS:
            self.tabs.setCurrentIndex(PAGE_TARGETS[key])
            navigation = self.tabs.compact_nav if self.tabs.compact_nav.isVisible() else self.tabs.nav
            navigation.setFocus(Qt.ShortcutFocusReason)
            return
        if key == 'settings_size':
            self.size_mode.setFocus(Qt.ShortcutFocusReason)
            return
        runtime=getattr(self.tray, 'runtime', None)
        if key.startswith('@') and not runtime:
            return
        actions={'@clock':lambda:runtime.clock.open_settings(),'@calendar':lambda:runtime.calendar.open_settings(),'@notes':runtime.notes.manage,'@groups':runtime.panels.manage_groups,'@layouts':runtime.productivity.open_layouts,'@references':runtime.productivity.open_references} if runtime else {}
        if key in actions:actions[key]();return
        if key not in self.catalog:
            return
        page = self.catalog[key][0]
        if page >= 0:
            self.tabs.setCurrentIndex(page)
        field = self.fields[key]
        if page >= 0:
            scroll = self.tabs.pages.widget(page)
            QApplication.processEvents()
            scroll.ensureWidgetVisible(field, 12, 36)
        field.setFocus(Qt.ShortcutFocusReason)

    def set_transfer_message(self, message):
        self._transfer_message = message
        status = self.__dict__.get('transfer_status')
        if status is not None:
            status.setText(message)

    def refresh_config_status(self):
        if 'config_status' not in self.__dict__:
            return
        status=self.api.config_status()
        self.config_status.setText(status.get('message',''))
        self.config_status.setVisible(bool(status.get('message')))
        self.config_recovery.setVisible(bool(status.get('blocked')))

    def recover_configuration(self):
        from PyQt5.QtWidgets import QMessageBox
        if QMessageBox.question(self,'恢复默认配置','当前配置无法读取。恢复默认将保留异常原件，重新建立应用入口与布局配置。\n如果有导出备份，建议先从备份恢复。是否恢复默认？',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        if self.api.recover_config_defaults():
            previous=copy.deepcopy(self.tray.cfg);candidate=self.api.load_config();self.tray.cfg.clear();self.tray.cfg.update(candidate)
            self.apply_imported_state();self.fill_fields(self.tray.cfg);self.refresh_config_status();self.status.setText('默认配置已恢复，异常原件已保留。')
            service=getattr(getattr(self.tray,'runtime',None),'productivity',None)
            if service:service.history.entries.clear();service.history.message='配置已恢复，整理记录已清空'
        else:self.refresh_config_status();self.status.setText('无法保留异常配置，未恢复默认。请检查数据目录。')
