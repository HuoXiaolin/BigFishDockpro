"""Edit the same per-model price catalog used by the AI usage bridge."""
from datetime import datetime
from decimal import Decimal

from PyQt5.QtCore import QDateTime, Qt, QTimer
from PyQt5.QtWidgets import (QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel,
                             QLineEdit, QMessageBox, QVBoxLayout)

from ui_style import SettingsHeader, button, compact_dialog, exec_dialog


FIELDS = (('input','输入'), ('output','输出'), ('cacheRead','缓存读取'),
          ('cacheWrite','缓存写入'), ('cacheWriteHour','缓存写入 · 1 小时'))


def catalog_name(name, models, codex):
    key = name.casefold()
    if key in models:
        return models[key]['model']
    if codex:
        bare = key.removeprefix('openai/')
        for size, fmt in ((11, '-%Y-%m-%d'), (9, '-%Y%m%d')):
            if len(bare) <= size or bare[-size] != '-':
                continue
            try:
                datetime.strptime(bare[-size:], fmt)
            except ValueError:
                continue
            bare = bare[:-size]
            break
        if bare.startswith('gpt-'):
            for candidate in (bare, 'openai/' + bare):
                if candidate in models:
                    return models[candidate]['model']
            return name
    matches = [m['model'] for k,m in models.items() if k.rsplit('/',1)[-1] == key]
    return matches[0] if len(matches) == 1 else name


class PriceDialog(QDialog):
    def __init__(self, parent, deck, model=''):
        super().__init__(parent, Qt.Dialog | Qt.FramelessWindowHint)
        self.setProperty('simpleForms', True)
        self.setWindowTitle('模型计价')
        self.resize(518, 405)
        self.deck = deck
        self.models = {}
        self.dirty = False
        self.pending = 'list'
        layout = QVBoxLayout(self)
        layout.setSpacing(9)
        layout.addWidget(SettingsHeader(self, self.windowTitle()))
        line = QHBoxLayout()
        self.catalog = QLabel('正在读取本机价格…')
        self.catalog.setWordWrap(True)
        self.download = button('立即更新价格', lambda: self.request('update'))
        line.addWidget(self.catalog, 1)
        line.addWidget(self.download)
        layout.addLayout(line)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        self.status.hide()
        layout.addWidget(self.status)
        form = QFormLayout()
        form.setVerticalSpacing(7)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        layout.addLayout(form)
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.setInsertPolicy(QComboBox.NoInsert)
        self.model.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.model.setMaxVisibleItems(10)
        self.model.lineEdit().setPlaceholderText('搜索模型，或输入新的模型 ID')
        self.model.lineEdit().setMaxLength(200)
        self.model.completer().setFilterMode(Qt.MatchContains)
        self.model.completer().setCaseSensitivity(Qt.CaseInsensitive)
        self.model.setEditText(model)
        form.addRow('模型 ID', self.model)
        self.kind = QLabel()
        self.kind.setWordWrap(True)
        form.addRow('单价来源', self.kind)
        self.fields = {}
        for key,label in FIELDS:
            field = QLineEdit()
            field.setMaxLength(24)
            field.setPlaceholderText('必填' if key in ('input','output') else '选填')
            field.textEdited.connect(self.edited)
            form.addRow(label, field)
            self.fields[key] = field
        note = QLabel('单位为美元 / 百万 Token。已出账费用沿用账单原值。\n手动单价优先，联网更新时保留。Codex 缺少在线价格时使用内置参考价。')
        note.setWordWrap(True)
        note.setProperty('role','muted')
        layout.addWidget(note)
        layout.addStretch()
        actions = QHBoxLayout()
        self.restore = button('取消手动定价', self.restore_price)
        self.save = button('保存单价', self.save_price, 'primary')
        actions.addWidget(self.restore)
        actions.addStretch()
        actions.addWidget(button('关闭', self.reject))
        actions.addWidget(self.save)
        layout.addLayout(actions)
        self.model.currentTextChanged.connect(self.select)
        self.deadline = QTimer(self, singleShot=True)
        self.deadline.timeout.connect(lambda: self.accept_status(dict(disconnected=True, message='价格组件响应超时，请重新打开。')))
        self.deadline.start(65000)
        self.deck.price_status.connect(self.accept_status)
        self.controls(False)
        compact_dialog(self)

    def controls(self, enabled):
        self.download.setEnabled(enabled)
        self.model.setEnabled(enabled)
        for field in self.fields.values():
            field.setEnabled(enabled)
        self.save.setEnabled(enabled and bool(self.model.currentText().strip()))
        self.restore.setEnabled(enabled and bool(self.current().get('manual')))

    def edited(self):
        self.dirty = True

    def current(self):
        return self.models.get(self.model.currentText().strip().casefold(), {})

    def select(self):
        price = self.current()
        self.kind.setText('手动定价' if price.get('manual') else
                          '内置参考价 · 输入超过 272,000 Token 时分段计价' if price.get('builtIn') and price.get('tiered') else
                          '内置参考价' if price.get('builtIn') else
                          '在线目录 · 分段计价，以下为基础单价' if price.get('tiered') else
                          '在线目录' if price else '新模型')
        self.restore.setEnabled(self.download.isEnabled() and bool(price.get('manual')))
        self.save.setEnabled(self.download.isEnabled() and bool(self.model.currentText().strip()))
        for key, field in self.fields.items():
            value = price.get(key)
            field.setText('' if value is None else format(Decimal(str(value)), 'f'))
        self.dirty = False

    def message(self, text):
        self.status.setText(text or '')
        self.status.setVisible(bool(text))

    def accept_status(self, data):
        if data.get('disconnected'):
            self.deadline.stop()
            self.catalog.setText('无法读取模型价格')
            self.controls(False)
            self.message(data['message'])
            return
        rows = data.get('models')
        if isinstance(rows, list):
            name = self.model.currentText().strip()
            self.models = {row['model'].casefold():row for row in rows}
            names = [row['model'] for row in rows]
            if data.get('codex'):
                names.sort(key=lambda n: not n.casefold().removeprefix('openai/').startswith('gpt-'))
            if name and not self.dirty:
                name = catalog_name(name, self.models, data.get('codex'))
            self.model.blockSignals(True)
            self.model.clear()
            self.model.addItems(names)
            if name:
                self.model.setCurrentIndex(self.model.findText(name, Qt.MatchFixedString))
                if self.model.currentIndex() < 0:
                    self.model.setEditText(name)
            self.model.blockSignals(False)
            if not self.dirty or self.pending in ('save','restore'):
                self.select()
        stamp = data.get('updated')
        updated = QDateTime.fromSecsSinceEpoch(stamp).toString('yyyy-MM-dd HH:mm') if stamp else '尚未更新'
        count = sum(bool(row.get('builtIn')) for row in self.models.values())
        included = f'（含 {count} 个内置）' if count else ''
        self.catalog.setText(f'共 {len(self.models)} 个模型{included}  ·  在线目录 {updated}')
        if data.get('busy'):
            self.deadline.start(65000)
            self.message('正在从 OpenRouter 更新价格…')
            self.controls(False)
            self.model.setEnabled(bool(self.models))
            return
        self.deadline.stop()
        self.pending = ''
        self.message(data.get('warning') or data.get('message') or data.get('error'))
        self.controls(True)
        if data.get('warning'):
            self.restore.setEnabled(False)
            self.save.setEnabled(False)

    def request(self, action, **values):
        self.pending = action
        self.controls(False)
        self.message('正在更新价格…' if action == 'update' else '正在保存…')
        self.deadline.start(65000)
        if not self.deck.send(op='prices', action=action, **values):
            self.accept_status(dict(disconnected=True, message='未连接到 AI 组件，请重新打开。'))

    def save_price(self):
        values = {key:field.text().strip() for key,field in self.fields.items()}
        current = self.current()
        self.request('save', model=self.model.currentText().strip(),
                     replace=bool(current and not current.get('builtIn')), **values)

    def restore_price(self):
        name = self.model.currentText().strip()
        if QMessageBox.question(self, '取消手动定价', f'移除 {name} 的手动价格？将恢复在线或内置参考价，缺少单价时显示未定价。',
                                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) == QMessageBox.Yes:
            self.request('restore', model=name)


def show_prices(parent, service, model=''):
    from resource_deck import DeckBridge
    temporary = service.deck is None
    deck = DeckBridge(service) if temporary else service.deck
    dialog = PriceDialog(parent, deck, model)
    try:
        deck.price_editor = True
        deck.configure()
        if deck.process.state() == deck.process.NotRunning and not deck.restart.isActive():
            dialog.accept_status(dict(disconnected=True, message=deck.ai_status))
        exec_dialog(dialog)
    finally:
        deck.price_editor = False
        if temporary:
            deck.close()
        else:
            deck.configure()
