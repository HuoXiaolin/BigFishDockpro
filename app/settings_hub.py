"""Inline settings home, recent destinations and field-level search."""
from functools import partial

from PyQt5.QtCore import Qt, QSignalBlocker, QTime, QSize, QPointF
from PyQt5.QtGui import QPalette, QColor, QPainter, QFont, QPen
from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QScrollArea, QAbstractButton,
                             QSizePolicy, QFrame, QSlider, QTimeEdit)

from component_switches import Switch
from settings_preview import QuickPreview
from settings_quick import (SPEED, HEIGHT, SCOPES, FAVORITES, RECENT, DEFAULT_FAVORITES, LIMITS,
                            catalogue, value, dependencies, save_quick, save_metadata)
from ui_style import button, label, widget_px, ModernComboBox, ModernSpinBox


class FlatButton(QAbstractButton):
    """Text or symbol with native button accessibility and keyboard focus."""
    def __init__(self, text, tooltip, parent, *, small=False):
        super().__init__(parent)
        self.small = small
        self.setText(text)
        self.setAccessibleName(tooltip)
        self.setToolTip(tooltip)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizePolicy(QSizePolicy.Expanding if small else QSizePolicy.Fixed, QSizePolicy.Fixed)

    def sizeHint(self):
        size = widget_px(self, 34)
        return QSize(0, self.fontMetrics().height()+3) if self.small else QSize(size, size)

    def paintEvent(self, event):
        p = QPainter(self)
        pal = self.palette()
        active = self.underMouse() or self.hasFocus()
        color = pal.color(QPalette.Link if active else QPalette.Text)
        if not active:
            color.setAlpha(170 if self.isEnabled() else 60)
        if self.isChecked():
            color = QColor('#aa6609' if pal.color(QPalette.Window).lightness() > 128 else '#ffce72')
        p.setPen(color)
        font = QFont(self.font())
        if self.small:
            font.setPixelSize(max(10, widget_px(self, 14)))
            font.setUnderline(active)
        else:
            font.setFamily('Segoe UI Symbol')
            font.setPixelSize(widget_px(self, 21))
        p.setFont(font)
        p.drawText(self.rect(), Qt.AlignVCenter | (Qt.AlignLeft if self.small else Qt.AlignHCenter),
                   p.fontMetrics().elidedText(self.text(), Qt.ElideRight, self.width()))
        p.end()


class QuickSlider(QSlider):
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        light = self.window().palette().color(QPalette.Window).lightness() > 128
        accent = QColor('#1668bc' if light else '#7ccaff')
        rail = QColor('#dbe3ed' if light else '#495565')
        radius = widget_px(self, 6)
        left, y = radius+2, self.height()/2
        right = max(left, self.width()-left)
        x = left+(right-left)*(self.sliderPosition()-self.minimum())/max(1, self.maximum()-self.minimum())
        for color, end in ((rail, right), (accent, x)):
            p.setPen(QPen(color, widget_px(self, 4), Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(left, y), QPointF(end, y))
        p.setPen(Qt.NoPen)
        if self.hasFocus() or self.underMouse():
            hover = QColor(accent)
            hover.setAlpha(46)
            p.setBrush(hover)
            p.drawEllipse(QPointF(x, y), radius+2, radius+2)
        p.setBrush(accent)
        p.drawEllipse(QPointF(x, y), radius, radius)
        p.end()


class QuickRow(QWidget):
    def __init__(self, hub, key):
        super().__init__(hub.body)
        self.hub, self.key, self.spec = hub, key, hub.index[key]
        spec = self.spec
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 10, 1, 10)
        line.setSpacing(6)
        self.setObjectName('QuickSettingRow')
        self.setAttribute(Qt.WA_StyledBackground)
        self.star = FlatButton('☆', '收藏', self)
        self.star.setCheckable(True)
        self.star.clicked.connect(partial(hub.favorite, key))
        line.addWidget(self.star)
        text = QVBoxLayout()
        text.setSpacing(1)
        self.caption = label(spec.title, 'field-label')
        self.caption.setTextFormat(Qt.PlainText)
        self.caption.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.caption.setMinimumWidth(52)
        text.addWidget(self.caption)
        self.path = FlatButton(spec.path, '打开 '+spec.path+' › '+spec.title, self, small=True)
        self.path.setMinimumWidth(0)
        self.path.clicked.connect(self.open_editor)
        text.addWidget(self.path)
        line.addLayout(text, 1)
        self.slider = None
        self.reset = None
        kind = spec.kind
        if kind in ('check', 'metric'):
            field = Switch('', self)
            field.clicked.connect(self.commit)
        elif kind == 'combo':
            field = ModernComboBox(self)
            field.setSizeAdjustPolicy(field.AdjustToMinimumContentsLengthWithIcon)
            field.setMinimumContentsLength(4)
            for title, data in spec.options:
                field.addItem(title, data)
            field.activated.connect(lambda _: self.commit(field.currentData()))
        elif kind == 'number':
            field = ModernSpinBox(self)
            field.setRange(*spec.options)
            if key in (HEIGHT, 'icon_size', 'resource_task_font'):
                field.setSuffix(' px')
            field.setKeyboardTracking(False)
            self.slider = QuickSlider(Qt.Horizontal, self)
            self.slider.setRange(*spec.options)
            self.slider.setFocusPolicy(Qt.StrongFocus)
            self.slider.setAccessibleName(spec.title)
            line.addWidget(self.slider, 1)
            self.slider.valueChanged.connect(field.setValue)
            self.slider.sliderReleased.connect(self.finish_number)
            field.valueChanged.connect(self.preview_number)
            field.editingFinished.connect(self.finish_number)
            for step in (field.minus, field.plus):
                step.clicked.connect(self.finish_number)
        elif kind == 'time':
            field = QTimeEdit(self)
            field.setDisplayFormat('HH:mm')
            field.editingFinished.connect(lambda: self.commit(field.time().toString('HH:mm')))
        else:
            field = button('打开', self.open_editor)
        self.field = field
        self.set_density()
        field.setAccessibleName(spec.title)
        field.setObjectName('quick_'+key)
        line.addWidget(field)
        if kind != 'link':
            self.reset = FlatButton('↺', '恢复此项默认值', self)
            self.reset.clicked.connect(lambda: self.commit(value(hub.defaults, key)))
            line.addWidget(self.reset)
        self.sync()

    def set_density(self):
        width = {'combo': 192 if self.key == 'resource_clock_format' else 164,
                 'number': 134, 'time': 128, 'check': 64, 'metric': 64}.get(self.spec.kind)
        if width:
            self.field.setFixedWidth(widget_px(self, width))
        if self.slider is not None:
            self.slider.setMaximumWidth(widget_px(self, 160))

    def resizeEvent(self, event):
        if self.slider is not None:
            self.slider.setVisible(self.width() > widget_px(self, 496))
        super().resizeEvent(event)

    def sync(self):
        key, spec = self.key, self.spec
        pinned = key in self.hub.cfg.get(FAVORITES, DEFAULT_FAVORITES)
        self.star.setChecked(pinned)
        self.star.setText('★' if pinned else '☆')
        title = ('取消收藏' if pinned else '加入常用')+' · '+spec.title
        self.star.setToolTip(title)
        self.star.setAccessibleName(title)
        if spec.kind == 'link':
            return
        current = value(self.hub.cfg, key)
        default = value(self.hub.defaults, key)
        self.reset.setEnabled(current != default)
        if spec.kind == 'metric':
            disabled = not self.hub.cfg['resource_taskbar']
            self.path.setText('任务栏监控已关闭 · 点击启用' if disabled else spec.path)
            self.path.setToolTip('开启任务栏监控，保留已选指标' if disabled else '打开 '+spec.path)
            self.path.setAccessibleName(self.path.toolTip())
        if key.endswith('_idle_fade'):
            override = self.hub.cfg['desktop_idle_fade_mode'] != 'custom'
            self.path.setText('全局淡化策略生效中 · 查看设置' if override else spec.path)
        if key == SPEED and current:
            try:
                _, needs = dependencies(self.hub.cfg, key, True)
            except ValueError:
                needs = []
            self.path.setText('需要'+ '、'.join(needs)+' · 点击启用' if needs else spec.path)
        elif key == SPEED:
            self.path.setText(spec.path)
        field = self.field
        with QSignalBlocker(field):
            if spec.kind == 'combo':
                field.setCurrentIndex(field.findData(current))
            elif spec.kind == 'number':
                field.setValue(current)
                field.sync_steps()
                with QSignalBlocker(self.slider):
                    self.slider.setValue(current)
            elif spec.kind == 'time':
                field.setTime(QTime.fromString(current, 'HH:mm'))
            else:
                field.setChecked(current)

    def open_editor(self):
        if self.spec.kind == 'metric' and not self.hub.cfg['resource_taskbar']:
            self.hub.change('resource_taskbar', True)
            return
        if self.key.endswith('_idle_fade') and self.hub.cfg['desktop_idle_fade_mode'] != 'custom':
            self.hub.dialog.focus_setting('desktop_idle_fade_mode')
            return
        if self.key == SPEED and self.field.isChecked() and self.path.text() != self.spec.path:
            self.hub.change(SPEED, True)
            return
        self.hub.dialog.focus_setting(self.spec.target)

    def preview_number(self, number):
        with QSignalBlocker(self.slider):
            self.slider.setValue(number)
        self.hub.preview.preview(self.key, number)
        if self.slider.hasFocus() and not self.slider.isSliderDown():
            self.finish_number()

    def finish_number(self):
        self.commit(self.field.value())

    def commit(self, new):
        if self.hub.rows.get(self.key) is self and value(self.hub.cfg, self.key) != new:
            self.hub.change(self.key, new)


class SettingsHub(QWidget):
    BATCH = 8

    def __init__(self, dialog):
        super().__init__(dialog.tabs.content)
        self.setObjectName('SettingsSheet')
        self.setAttribute(Qt.WA_StyledBackground)
        self.dialog, self.cfg = dialog, dialog.tray.cfg
        # Match the packaged reset profile; code defaults cover newer options.
        self.defaults = dict(dialog.api.DEFAULT_CONFIG, **dialog.api.initial_defaults())
        self.index, self.rows, self.keys = {}, {}, []
        self.spares = {}
        self._was_searching = False
        self.pending = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 10)
        outer.setSpacing(6)
        top = QHBoxLayout()
        self.heading = label('', 'page-title')
        top.addWidget(self.heading, 1)
        self.all_settings = button('全部设置', self.open_editor)
        top.addWidget(self.all_settings)
        self.hint = label('点星标加入常用', 'muted')
        self.home = button('返回常用', self.back_home)
        top.addWidget(self.home)
        top.addWidget(self.hint)
        outer.addLayout(top)
        self.confirm = QWidget(self)
        actions = QHBoxLayout(self.confirm)
        actions.setContentsMargins(0, 2, 0, 2)
        self.requirements = label('')
        actions.addWidget(self.requirements, 1)
        actions.addWidget(button('取消', self.cancel))
        actions.addWidget(button('一并开启', self.accept, 'primary'))
        outer.addWidget(self.confirm)
        self.confirm.hide()
        self.scroll = QScrollArea(self)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(self.scroll, 1)
        self.body = QWidget()
        self.scroll.setWidget(self.body)
        self.list = QVBoxLayout(self.body)
        self.list.setContentsMargins(0, 0, 3, 0)
        self.list.setSpacing(0)
        self.preview = QuickPreview(self.cfg, self.body)
        self.list.addWidget(self.preview)
        self.empty = label('', 'muted')
        self.list.addWidget(self.empty)
        self.more = button('查看更多', self.more_rows)
        self.list.addWidget(self.more)
        self.list.addStretch()

    def open(self, section, query=''):
        from settings_dialog import HOME, HISTORY, QUICK_PAGES, QUICK_SCOPES
        self.section, self.query = section, query
        self.pending = None
        self.confirm.hide()
        runtime = getattr(self.dialog.tray, 'runtime', None)
        if not query or not self.index or not self._was_searching:
            self.index = catalogue(self.dialog.catalog, runtime)
        self._was_searching = bool(query)
        self.destination = None
        self.home.hide()
        if query:
            from command_search import matches
            sources = [dict(key=k, title=s.title, page=s.path, options=s.keywords) for k,s in self.index.items()]
            matches_, count = matches({}, [], sources, query, 'settings', limit=len(sources))
            self.keys = [m['payload'] for m in matches_]
            def rank(key):
                spec = self.index[key]
                return (spec.title.casefold() != query.casefold(), spec.kind == 'link',
                        query.casefold() not in spec.title.casefold(), spec.kind == 'metric')
            self.keys.sort(key=rank)
            title = f'搜索结果 · {count}'
            self.empty.setText('没有匹配项，试试「帧率」「表情」或「天气」。')
        else:
            title = QUICK_PAGES[section][0]
            if section == HOME:
                keys = self.cfg.get(FAVORITES, DEFAULT_FAVORITES)
                self.empty.setText('搜索设置后点左侧星标，即可在这里直接调整。')
            elif section == HISTORY:
                keys = self.cfg.get(RECENT, [])
                self.empty.setText('调整设置后，可在这里快速找到最近修改的项目。')
            else:
                scope, self.destination = QUICK_SCOPES[section]
                keys = [k for k in SCOPES[scope] if k != self.destination]
            self.keys = [k for k in keys if k in self.index]
        self.all_settings.setVisible(bool(self.destination))
        self.hint.setVisible(not self.destination)
        self.heading.setText(title)
        self.empty.setVisible(not self.keys)
        preview_keys = self.keys[:1] if query else self.keys
        self.preview.show_example(preview_keys)
        self.render()
        self.scroll.verticalScrollBar().setValue(0)

    def back_home(self):
        from settings_dialog import HOME
        self.dialog.tabs.setCurrentIndex(HOME)

    def show_one(self, key):
        if key not in self.index:
            return
        self.keys = [key]
        self.heading.setText('快速设置')
        self.hint.hide()
        self.home.show()
        self.empty.hide()
        self.preview.show_example([key])
        self.render()
        self.first_result()

    def refresh(self):
        self._was_searching = False
        self.open(self.section, self.query)

    def open_editor(self):
        self.dialog.focus_setting(self.destination)

    def render(self):
        old, self.rows = self.rows, {}
        for key, row in old.items():
            self.list.removeWidget(row)
            row.hide()
            self.spares[key] = row
        self.more_rows()
        while len(self.spares) > self.BATCH:
            self.spares.pop(next(iter(self.spares))).deleteLater()
        self.sync()

    def more_rows(self):
        start = len(self.rows)
        for key in self.keys[start:start+self.BATCH]:
            row = self.spares.pop(key, None)
            if row is not None and row.spec != self.index[key]:
                row.deleteLater()
                row = None
            if row is None:
                row = QuickRow(self, key)
            else:
                row.set_density()
                row.sync()
            self.rows[key] = row
            self.list.insertWidget(self.list.indexOf(self.more), row)
            row.show()
        remaining = len(self.keys)-len(self.rows)
        self.more.setVisible(remaining > 0)
        self.more.setText(f'查看更多 · 还有 {remaining} 项')

    def first_result(self):
        if self.rows:
            row = next(iter(self.rows.values()))
            if row.spec.kind == 'link':
                row.open_editor()
            else:
                row.field.setFocus(Qt.ShortcutFocusReason)

    def external_update(self, changes):
        # Background saves must not interrupt typing or reset a dragged slider.
        keys = set(changes)
        if 'settings_recent' in keys:
            return  # The initiating editor refreshes after the transaction.
        for key, row in self.rows.items():
            if (key in keys or
                    row.spec.kind == 'metric' and keys & {'resource_task_metrics', 'resource_taskbar'} or
                    key.endswith('_idle_fade') and 'desktop_idle_fade_mode' in keys or
                    key == SPEED and keys & {'resource_enabled', 'resource_compact_ai', 'resource_ai',
                                             'resource_ai_providers', 'resource_component_locations'}):
                row.sync()
        if any(k.startswith('resource_') for k in keys):
            self.preview.update()

    def sync(self):
        for row in self.rows.values():
            row.sync()
        self.preview.preview()
        self.dialog.undo_button.setEnabled(bool(getattr(self.dialog.tray, '_quick_history', None)))
        pending = self.dialog.has_draft()
        self.dialog.save.setVisible(pending)
        self.dialog.status.setText('还有详细设置未保存，关闭将放弃这些编辑。' if pending else
                                   '快速调整自动保存，可撤销。详细设置需手动保存。')

    def favorite(self, key, on):
        from settings_dialog import HOME
        if self.dialog.import_candidate is not None or self.dialog.default_candidate is not None:
            self.rows[key].sync()
            self.dialog.status.setText('请先保存或取消导入、恢复默认的预览。')
            return
        items = list(self.cfg.get(FAVORITES, DEFAULT_FAVORITES))
        error = ''
        if on and len(items) >= LIMITS[FAVORITES]:
            error = '常用设置已满，请先取消其他收藏。'
        else:
            rows = [k for k in items if k != key]
            if on:
                rows.append(key)
            if not save_metadata(self.dialog.tray, FAVORITES, rows):
                error = '收藏保存失败，原列表已保留。'
        if not self.query and self.section == HOME and not error:
            self.refresh()
        else:
            self.rows[key].sync()
        self.dialog.status.setText(error or ('已加入常用设置。' if on else '已取消收藏。'))

    def change(self, key, new):
        self.cancel()
        try:
            changes, labels = dependencies(self.cfg, key, new)
        except ValueError as exc:
            self.dialog.status.setText(str(exc))
            return
        if labels:
            self.pending = key, new, changes
            self.requirements.setText('同时开启'+'、'.join(labels)+'？')
            self.preview.preview(key, new)
            self.confirm.show()
        else:
            self.apply(key, changes)

    def cancel(self):
        self.pending = None
        self.confirm.hide()
        self.sync()

    def accept(self):
        if not self.pending:
            return
        key, new, changes = self.pending
        self.pending = None
        self.confirm.hide()
        try:
            current, _ = dependencies(self.cfg, key, new)
        except ValueError as exc:
            self.dialog.status.setText(str(exc))
            return
        if changes != current:
            self.change(key, new)
        else:
            self.apply(key, changes)

    def apply(self, key, changes):
        issue = save_quick(self.dialog.tray, key, changes)
        self.sync()
        self.dialog.status.setText(issue or '已保存 · '+self.index[key].title)
