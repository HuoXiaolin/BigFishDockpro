"""Immediate component switches shared by the tray and the main settings window."""
from functools import partial

from PyQt5.QtCore import QRectF, QSize, Qt
from PyQt5.QtGui import QColor, QPainter, QPalette, QPen
from PyQt5.QtWidgets import (QCheckBox, QDialog, QGridLayout, QHBoxLayout,
                             QScrollArea, QStyle, QVBoxLayout, QWidget)

from resource_options import RESOURCE_PAGES, component_enabled, component_location
from settings_effects import save_changes
from settings_layout import available_settings_area
from ui_style import SettingsHeader, button, compact_dialog, label, widget_px


GROUPS = (
    ('桌面组件', (
        ('dock_visible', 'Dock 栏'), ('panel_enabled', '桌面卡片'),
        ('clock_enabled', '桌面时钟'), ('calendar_enabled', '桌面日历'),
        ('notes_enabled', '便签卡片'), ('daily_picture_enabled', '每日图片'),
        ('spectrum_enabled', '音乐频谱'), ('watermark_enabled', '桌面水印'),
    )),
    ('胶囊与监控', (
        ('resource_enabled', '灵动胶囊'), ('flash_enabled', '闪念胶囊'),
        ('resource_taskbar', '任务栏监控'), ('resource_mail', '邮件提醒'),
        ('resource_runner_enabled', '胶囊小动物'), ('resource_tray_runner_enabled', '托盘小动物'),
        ('resource_ai_tray', 'AI 用量托盘'), ('resource_bt_tray', '外设电量托盘'),
    )),
    ('系统外观', (
        ('taskbar_mode', '任务栏美化'), ('shell_start_enabled', '开始菜单美化'),
        ('shell_notifications_enabled', '通知与快捷面板'), ('screen_corners', '屏幕圆角'),
    )),
)


def groups(cfg):
    yield from GROUPS
    detached = [('card:' + key, title) for key, title in RESOURCE_PAGES.items()
                if component_location(cfg, key) == 'desktop' and component_enabled(cfg, key)]
    if detached:
        yield '独立栏目卡片', detached
    if cfg['custom_cards']:
        yield '原生卡片', [('custom:' + card['id'], card['title']) for card in cfg['custom_cards']]


def enabled(cfg, key):
    if key == 'taskbar_mode':
        return cfg[key] != 'system'
    if key.startswith('card:'):
        return key[5:] not in cfg['resource_hidden_cards']
    if key.startswith('custom:'):
        return any(card['id'] == key[7:] and card['visible'] for card in cfg['custom_cards'])
    return bool(cfg[key])


def switch_changes(cfg, key, on):
    if key == 'taskbar_mode':
        # Re-enable the last chosen effect without changing monitor or flyout settings.
        if not on:
            resume = {'mode': cfg[key], 'text': cfg['taskbar_text_mode']}
            return {key: 'system', 'taskbar_text_mode': 'system', 'taskbar_resume': resume}
        from taskbar_appearance import MODES
        resume = cfg.get('taskbar_resume')
        resume = resume if isinstance(resume, dict) else {}
        mode = resume.get('mode')
        changes = {key: mode if mode in [value for _, value in MODES if value != 'system'] else 'clear'}
        if cfg['taskbar_text_mode'] == 'system' and resume.get('text') in ('light', 'dark'):
            changes['taskbar_text_mode'] = resume['text']
        return changes
    if key.startswith('card:'):
        hidden = set(cfg['resource_hidden_cards'])
        if on:
            hidden.discard(key[5:])
        else:
            hidden.add(key[5:])
        return {'resource_hidden_cards': sorted(hidden)}
    if key.startswith('custom:'):
        return {'custom_cards': [dict(card, visible=on) if card['id'] == key[7:] else card
                                 for card in cfg['custom_cards']]}
    changes = {key: on}
    if on and key == 'panel_enabled':
        changes['panels_visible'] = True
    if on and key == 'notes_enabled':
        changes['notes_visible'] = True
    return changes


def apply_switch(runtime, key, on):
    cfg = runtime.dock.cfg
    if enabled(cfg, key) == on:
        return True
    if not on:
        if key == 'notes_enabled' and not runtime.notes.flush():
            return False
        if key == 'flash_enabled' and not runtime.flash.save_draft():
            return False
    if not save_changes(runtime.tray, runtime.api, switch_changes(cfg, key, on)):
        return False
    if not on:
        runtime.memory_budget.after_disable.start()
    return True


class Switch(QCheckBox):
    """Keep checkbox keyboard/accessibility semantics and make the whole row clickable."""
    def sizeHint(self):
        return QSize(widget_px(self, 210), max(widget_px(self, 39), self.fontMetrics().height()+10))

    def hitButton(self, point):
        return self.rect().contains(point)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pal = self.palette()
        light = pal.color(QPalette.Window).lightness() > 128
        accent = QColor('#126da9' if light else '#69c3ff')
        if self.underMouse() or self.hasFocus():
            shade = QColor(accent)
            shade.setAlpha(22)
            p.setBrush(shade)
            p.setPen(QPen(accent, 1) if self.hasFocus() else Qt.NoPen)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 6, 6)
        height = widget_px(self, 23)
        margin = widget_px(self, 9)
        track = QRectF(self.width()-margin-2*height, (self.height()-height)/2, 2*height, height)
        text = self.rect().adjusted(margin, 0, -2*(height+margin), 0)
        p.setPen(pal.color(QPalette.Text))
        p.drawText(text, Qt.AlignLeft | Qt.AlignVCenter,
                   self.fontMetrics().elidedText(self.text(), Qt.ElideRight, text.width()))
        p.setPen(Qt.NoPen)
        p.setBrush(accent if self.isChecked() else QColor('#8797a3' if light else '#596875'))
        p.drawRoundedRect(track, height/2, height/2)
        p.setBrush(QColor('#112636') if self.isChecked() and not light else Qt.white)
        p.drawEllipse(track.adjusted(height if self.isChecked() else 0, 0,
                                     0 if self.isChecked() else -height, 0).adjusted(2, 2, -2, -2))


class ComponentSwitches(QDialog):
    def __init__(self, runtime, owner=None):
        super().__init__(owner, Qt.Window | Qt.FramelessWindowHint | Qt.WindowMinimizeButtonHint)
        self.runtime = runtime
        self.setWindowTitle('组件开关 · 大肥鱼Dock')
        self.setWindowIcon(runtime.tray.icon())
        self.resize(540, 740)
        body = QVBoxLayout(self)
        body.addWidget(SettingsHeader(self, '组件开关'))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        body.addWidget(scroll, 1)
        content = QWidget()
        scroll.setWidget(content)
        sections = QVBoxLayout(content)
        sections.setContentsMargins(0, 0, 0, 0)
        sections.setSpacing(10)
        self.switches = {}
        cfg = runtime.dock.cfg
        for title, entries in groups(cfg):
            box = QWidget()
            box.setObjectName('SettingsGroup')
            grid = QGridLayout(box)
            grid.setContentsMargins(12, 10, 12, 10)
            grid.setHorizontalSpacing(22)
            grid.setVerticalSpacing(3)
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, 1)
            grid.addWidget(label(title, 'group-title'), 0, 0, 1, 2)
            for index, (key, name) in enumerate(entries):
                switch = self.switches[key] = Switch(name)
                switch.setAccessibleName(name)
                switch.setToolTip(name)
                switch.setChecked(enabled(cfg, key))
                switch.clicked.connect(partial(self.change, key))
                grid.addWidget(switch, index//2+1, index%2)
            sections.addWidget(box)
        sections.addStretch()
        footer = QHBoxLayout()
        self.status = label('开关立即生效并自动保存。', 'muted')
        self.status.setTextFormat(Qt.PlainText)
        footer.addWidget(self.status, 1)
        footer.addWidget(button('关闭', self.accept))
        body.addLayout(footer)
        compact_dialog(self)
        # Fit the actual rows after the saved density and theme have been applied.
        # Long lists of personal cards still scroll within the available screen.
        self.ensurePolished()
        gutter = scroll.style().pixelMetric(QStyle.PM_ScrollBarExtent, None, scroll)
        scroll.setMinimumSize(content.minimumSizeHint().width() + gutter + 2,
                              content.sizeHint().height() + widget_px(self, 8))
        size = body.minimumSize()
        scroll.setMinimumSize(0, 0)
        width = min(available_settings_area(self).width() - 24, max(self.width(), size.width()))
        self.resize(width, min(self.height(), size.height()))

    def change(self, key, on):
        switch = self.switches[key]
        if not apply_switch(self.runtime, key, on):
            switch.setChecked(enabled(self.runtime.dock.cfg, key))
            self.status.setText('保存失败，开关未更改。')
            return
        self.status.setText(switch.text() + ('已开启' if on else '已关闭'))
