"""Preview original pointer images and expose the same actions in both menus."""
from PyQt5.QtCore import Qt, QSize, QSignalBlocker
from PyQt5.QtGui import QCursor, QPixmap
from PyQt5.QtWidgets import QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLayout, QSizePolicy, QVBoxLayout, QWidget

from cursor_styles import GROKBOT_CURSORS, PACK_ERRORS, read_pack
from cursor_images import chunks, frame_image, pointer_image, preview_frame
from cursor_windows import BASE_SIZE, SCALE_RANGE, scale_pixels
from grok_cursor_operations import OPERATIONS, operation_file
from settings_design import NumericControl, ResponsiveFields
from ui_style import ModernComboBox, ModernSpinBox, button, label


PREVIEW_ROLES = (('Arrow', '普通'), ('Hand', '链接'), ('IBeam', '文本'),
                 ('AppStarting', '后台忙'), ('Wait', '等待'))
RAINBOW_PREVIEWS = {'Arrow': '哼唱', 'AppStarting': '加载', 'Wait': '加载'}


def read_preview(style):
    """Drop the decompressed animation as soon as its preview planes are ready."""
    _, mapping, files = read_pack(style.source)
    grok = style.name in GROKBOT_CURSORS
    frames, hints = [], []
    for role, name in PREVIEW_ROLES:
        file = mapping.get(role, '')
        effect = RAINBOW_PREVIEWS.get(role) if grok else None
        frames.append(preview_frame(files.get(file, b''), 7 if effect else 0))
        kind = effect or ('动态指针' if file.lower().endswith('.ani') else '')
        hints.append(f'{name} · {kind}' if kind else name)
    operations = {role: preview_frame(files[operation_file(role)]) for role in OPERATIONS
                  if grok and operation_file(role) in files}
    return bool(mapping), frames, hints, operations


class CursorPreviewSurface(QWidget):
    """Wrap whole role previews so even a 150% pointer is shown at its real size."""
    def __init__(self,title,background,foreground):
        super().__init__()
        self.setObjectName('CursorPreview')
        self.setAttribute(Qt.WA_StyledBackground)
        self.setStyleSheet(f'QWidget#CursorPreview {{background:{background};border-radius:8px;}}'
                           f'QWidget#CursorPreview QLabel {{color:{foreground};background:transparent;}}')
        self.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        body = QVBoxLayout(self)
        body.setSizeConstraint(QLayout.SetNoConstraint)
        body.setContentsMargins(8,9,8,9)
        body.setSpacing(6)
        body.addWidget(label(title,'muted'))
        self.grid = QGridLayout()
        self.grid.setSpacing(3)
        body.addLayout(self.grid)
        self.tiles, self.icons = [], []
        self.columns = 0
        for _,name in (*PREVIEW_ROLES, ('operation','')):
            tile = QWidget(self)
            column = QVBoxLayout(tile)
            column.setContentsMargins(0,0,0,0)
            column.setSpacing(1)
            icon = QLabel(alignment=Qt.AlignCenter)
            icon.setMinimumHeight(scale_pixels(SCALE_RANGE[1]))
            column.addWidget(icon)
            caption = QLabel(name,alignment=Qt.AlignCenter)
            column.addWidget(caption)
            self.tiles.append(tile)
            self.icons.append(icon)
        self.operation_caption = caption
        self.tiles[-1].hide()
        self.arrange()

    def tile_width(self):
        return max(tile.sizeHint().width() for tile in self.tiles if not tile.isHidden())

    def minimumSizeHint(self):
        width = (self.tile_width()+self.grid.spacing())*sum(not t.isHidden() for t in self.tiles)-self.grid.spacing()+16
        return QSize(width,self.layout().minimumSize().height())

    def arrange(self):
        visible = sum(not t.isHidden() for t in self.tiles)
        count = max(1,min(visible,(self.width()-16+self.grid.spacing())//
                          max(1,self.tile_width()+self.grid.spacing())))
        if count != self.columns:
            self.columns = count
            for i,tile in enumerate(self.tiles):
                self.grid.addWidget(tile,i//count,i%count)
        self.updateGeometry()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.arrange()


class CursorStylePanel(QWidget):
    def __init__(self, service):
        super().__init__()
        self.service = service
        self.current = label('', 'muted')
        self.current.setTextFormat(Qt.PlainText)
        self.choices = ModernComboBox()
        self.choices.setAccessibleName('鼠标方案')
        self.size_field = ModernSpinBox()
        self.size_field.minus.setProperty('grokCursorRole','zoom-out')
        self.size_field.plus.setProperty('grokCursorRole','zoom-in')
        self.size_field.setAccessibleName('指针整体尺寸')
        self.size_field.setRange(*SCALE_RANGE)
        self.size_field.setSuffix('%')
        self.size_field.setValue(100)
        self.size_field.setKeyboardTracking(False)
        self.size_control = NumericControl(self.size_field)
        self.size_field.setFixedWidth(max(136, self.size_field.sizeHint().width()))
        self.size_field.setToolTip('50%–150%。拖动时预览，松开后应用到当前 Windows 指针。')
        self.size_control.slider.setToolTip(self.size_field.toolTip())
        self._preview_job = None
        self.preview_frames = []
        self.operation_frames = {}
        self.preview_scale = None
        self.preview_canvas = BASE_SIZE
        self.applied_percent = 100
        self.apply_button = button('应用方案', self.apply_choice, 'primary')
        self.restore_button = button('恢复系统默认', lambda: self.apply_choice(restore=True))
        self.status = label('', 'muted')
        self.status.setTextFormat(Qt.PlainText)
        self.status.hide()

        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(10)
        body.addWidget(self.current)
        selector = QHBoxLayout()
        selector.addWidget(self.choices, 1)
        selector.addWidget(button('导入方案…', self.import_choice))
        body.addLayout(selector)
        size_row = QHBoxLayout()
        size_label = label('指针整体尺寸')
        size_label.setBuddy(self.size_field)
        size_row.addWidget(size_label)
        size_row.addWidget(self.size_control, 1)
        body.addLayout(size_row)
        self.preview_title = label('指针预览', 'section')
        body.addWidget(self.preview_title)
        self.operation_choices = ModernComboBox()
        self.operation_choices.setAccessibleName('Dock 操作指针')
        body.addWidget(self.operation_choices)
        self.preview_fields = ResponsiveFields()
        self.surfaces = (CursorPreviewSurface('浅色背景','#f6f8fc','#1e2b38'),
                         CursorPreviewSurface('深色背景','#252e39','#edf2f7'))
        self.previews = [surface.icons for surface in self.surfaces]
        for surface in self.surfaces:
            self.preview_fields.add(surface)
        body.addWidget(self.preview_fields)
        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(self.restore_button)
        actions.addWidget(self.apply_button)
        body.addLayout(actions)
        body.addWidget(self.status)

        self.choices.currentIndexChanged.connect(self.preview_choice)
        self.operation_choices.currentIndexChanged.connect(self.preview_operation)
        self.size_field.valueChanged.connect(self.preview_size)
        self.size_control.slider.sliderReleased.connect(self.apply_size)
        self.service.size_changed.connect(self.show_size)
        self.service.changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        selected = self.choices.currentData()
        styles = self.service.styles()
        try:
            active, title = self.service.current(styles)
            self.current.setText('当前使用 · ' + title)
        except OSError:
            active = None
            self.current.setText('暂时无法读取 Windows 鼠标方案')
        with QSignalBlocker(self.choices):
            self.choices.clear()
            for style in styles:
                self.choices.addItem(style.title, style)
            selected = selected if selected in styles else active
            self.choices.setCurrentIndex(styles.index(selected) if selected in styles else 0)
        self.restore_button.setEnabled(self.service.system.enabled)
        self.preview_choice()
        try:
            self.show_size(self.service.size_percent())
            self.size_field.setEnabled(self.service.system.enabled)
        except OSError as error:
            self.size_field.setEnabled(False)
            self.report(f'无法读取 Windows 指针尺寸 · {error}')

    def show_size(self, percent):
        self.applied_percent = percent
        with QSignalBlocker(self.size_field), QSignalBlocker(self.size_control.slider):
            self.size_field.setValue(percent)
            self.size_control.slider.setValue(self.size_field.value())
        self.resize_previews()
        if not SCALE_RANGE[0] <= percent <= SCALE_RANGE[1]:
            self.report(f'Windows 当前指针尺寸为 {percent}%。可在此调整为 50%–150%。')

    def preview_size(self):
        self.resize_previews()
        if not self.size_control.slider.isSliderDown():
            self.apply_size()

    def apply_size(self):
        percent = self.size_field.value()
        if percent == self.applied_percent:
            return
        try:
            self.service.set_size_percent(percent)
        except (OSError, ValueError) as error:
            self.show_size(self.applied_percent)
            self.report(f'指针尺寸应用失败 · {error}')
            return
        self.report(f'已应用指针整体尺寸 · {percent}%')

    def preview_choice(self):
        from background_worker import ReadJob
        style = self.choices.currentData()
        self.status.hide()
        self.apply_button.setEnabled(False)
        self.operation_choices.hide()
        self.preview_title.setText('指针预览 · 正在加载…' if style else '指针预览')
        self.preview_frames = []
        self.operation_frames = {}
        self.preview_scale = None
        for surface in self.surfaces:
            for icon in surface.icons:
                icon.clear()
                icon.setToolTip('')
            surface.icons[-1].unsetCursor()
            surface.tiles[-1].hide()
        # Rapid changes only need the current archive and the final selection.
        if style is None or self._preview_job is not None:
            return
        self._preview_job = ReadJob(read_preview, style)
        self._preview_job.finished.connect(self.preview_ready)
        self._preview_job.start()

    def preview_ready(self):
        job = self._preview_job
        self._preview_job = None
        if job.args[0] != self.choices.currentData():
            self.preview_choice()
            return
        self.preview_title.setText('指针预览')
        if job.error:
            self.report(job.error)
            return
        available, self.preview_frames, hints, self.operation_frames = job.value
        self.apply_button.setEnabled(available and self.service.system.enabled)
        for icons in self.previews:
            for icon, hint in zip(icons, hints):
                icon.setToolTip(hint)
        selected = self.operation_choices.currentData()
        with QSignalBlocker(self.operation_choices):
            self.operation_choices.clear()
            for role in self.operation_frames:
                self.operation_choices.addItem(f'{OPERATIONS[role][0]} · {role}',role)
            if selected in self.operation_frames:
                self.operation_choices.setCurrentIndex(self.operation_choices.findData(selected))
        self.operation_choices.setVisible(bool(self.operation_frames))
        self.preview_operation()

    def preview_operation(self):
        role = self.operation_choices.currentData()
        for surface in self.surfaces:
            surface.tiles[-1].setVisible(bool(role))
            surface.operation_caption.setText(OPERATIONS[role][0] if role else '')
            surface.icons[-1].setToolTip(self.operation_choices.currentText())
            if not role:
                surface.icons[-1].clear()
                surface.icons[-1].unsetCursor()
        self.preview_scale = None
        self.resize_previews()

    def resize_previews(self):
        ratio = self.devicePixelRatioF()
        pixels = round(scale_pixels(self.size_field.value(),self.preview_canvas)*ratio)
        if self.preview_scale == (pixels,ratio):
            return
        self.preview_scale = (pixels,ratio)
        frames = self.preview_frames.copy()
        role = self.operation_choices.currentData()
        if role in self.operation_frames:
            frames.append(self.operation_frames[role])
        for index, frame in enumerate(frames):
            image, hot = frame_image(frame,pixels)
            pixmap = QPixmap.fromImage(image)
            pixmap.setDevicePixelRatio(ratio)
            for icons in self.previews:
                icons[index].setPixmap(pixmap)
                if index == len(PREVIEW_ROLES) and not pixmap.isNull():
                    icons[index].setCursor(QCursor(pixmap,round(hot.x()/ratio),round(hot.y()/ratio)))
        for surface in self.surfaces:
            surface.arrange()
        self.preview_fields.arrange()

    def import_choice(self):
        start = str(self.service.local) if self.service.local.is_dir() else ''
        source, _ = QFileDialog.getOpenFileName(self, '导入鼠标方案', start, '鼠标方案 (*.inf pack.ini)')
        if not source:
            return
        try:
            style = self.service.import_style(source)
        except PACK_ERRORS as error:
            self.report('导入失败 · ' + str(error))
            return
        for index in range(self.choices.count()):
            if self.choices.itemData(index) == style:
                self.choices.setCurrentIndex(index)
                break
        self.report('方案已导入，点击「应用方案」使用。')

    def apply_choice(self, restore=False):
        try:
            name = self.service.apply(None if restore else self.choices.currentData())
        except PACK_ERRORS as error:
            self.report('应用失败 · ' + str(error))
            return
        self.report('已应用 · ' + name)

    def report(self, message):
        self.status.setText(message)
        self.status.show()


def add_tray_menu(menu, runtime):
    from settings_catalog import CURSORS
    from shell_menu import open_settings

    def cycle():
        try:
            runtime.cursor_styles.cycle()
        except PACK_ERRORS as error:
            runtime.tray.showMessage('鼠标样式应用失败', str(error), runtime.tray.icon(), 5000)

    def refresh():
        service = runtime.cursor_styles
        choices = service.styles()
        try:
            _, name = service.current(choices)
        except OSError:
            name = '读取失败'
        change.setText('切换鼠标样式 · ' + name)
        change.setEnabled(bool(choices) and service.system.enabled)

    change = menu.addAction('切换鼠标样式', cycle)
    menu.addAction('鼠标样式设置…', lambda: open_settings(runtime, CURSORS))
    menu.aboutToShow.connect(refresh)
