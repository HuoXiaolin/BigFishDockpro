"""Local fallback for the active Codex subscription, scoped to its account."""
from datetime import datetime, timezone
from pathlib import Path
import re

from PyQt5.QtCore import QDateTime, QSettings, Qt


def account_key(provider):
    key = provider.get('subscriptionAccountKey')
    if provider.get('id', '').casefold() == 'codex' and isinstance(key, str) and re.fullmatch('[0-9a-f]{64}', key):
        return key
    return ''


def current_end(value):
    if isinstance(value, str):
        try:
            end = datetime.fromisoformat(value.replace('Z', '+00:00'))
            if end.tzinfo is not None and end > datetime.now(timezone.utc):
                return end.astimezone()
        except (ValueError, OverflowError, OSError):
            pass
    return None


def reading(provider):
    if provider.get('id', '').casefold() != 'codex' or str(provider.get('plan') or '').strip().casefold() == 'free':
        return '', ''
    for field, source in (('subscriptionEndsAt', '账号'), ('subscriptionManualEnd', '手动')):
        if end := current_end(provider.get(field)):
            return end.strftime('%Y-%m-%d %H:%M'), source
    if account_key(provider):
        return '填写日期', ''
    return ('账户暂未提供' if provider.get('plan') else ''), ''


def store(config_dir):
    return QSettings(str(Path(config_dir) / 'ai-subscription-periods.ini'), QSettings.IniFormat)


def edit_period(overview, provider):
    from PyQt5.QtWidgets import QDateTimeEdit, QDialog, QHBoxLayout, QLabel, QVBoxLayout
    from popup_style import owned_dialog,prepare_popup
    from ui_style import button, exec_dialog
    key = account_key(provider)
    if not key:
        return
    service = overview.view.owner.service
    settings = store(service.runtime.api.CONFIG_DIR)
    value = settings.value(key)
    dialog = owned_dialog(overview,'Codex · 本期订阅到期')
    dialog.setMinimumWidth(360)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(16,12,16,12)
    layout.setSpacing(10)
    layout.addWidget(QLabel('手动到期时间（本机时区）'))
    editor = QDateTimeEdit(calendarPopup=True)
    editor.setDisplayFormat('yyyy-MM-dd HH:mm')
    end = current_end(value) or current_end(provider.get('subscriptionEndsAt'))
    editor.setDateTime(QDateTime.fromMSecsSinceEpoch(round(end.timestamp()*1000)) if end else QDateTime.currentDateTime().addMonths(1))
    layout.addWidget(editor)
    hint = QLabel('账号提供到期时间时，卡片优先显示账号日期。')
    hint.setWordWrap(True)
    layout.addWidget(hint)
    actions = QHBoxLayout()
    layout.addLayout(actions)

    def save(clear=False):
        if clear:
            settings.remove(key)
        else:
            timestamp = editor.dateTime().toSecsSinceEpoch()
            date = datetime.fromtimestamp(timestamp, timezone.utc)
            if date <= datetime.now(timezone.utc):
                hint.setText('请选择晚于当前时间的日期。')
                return
            settings.setValue(key, date.isoformat())
        settings.sync()
        if settings.status() != QSettings.NoError:
            hint.setText('日期保存失败，请检查本机配置目录是否可写。')
            return
        dialog.accept()

    clear = button('清除手动日期', lambda: save(True))
    clear.setEnabled(bool(value))
    actions.addWidget(clear)
    actions.addStretch()
    actions.addWidget(button('取消', dialog.reject))
    actions.addWidget(button('保存', lambda: save(False)))
    prepare_popup(dialog)
    dialog.adjustSize()
    if exec_dialog(dialog) == QDialog.Accepted and service.deck:
        service.deck.publish_ai()
