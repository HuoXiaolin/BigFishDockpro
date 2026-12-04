"""Open the quota buttons through real scaled capsule and detached AI views."""
from datetime import datetime,timedelta,timezone
from unittest.mock import patch

from PyQt5.QtCore import Qt,QTimer
from PyQt5.QtWidgets import QDateTimeEdit,QDialog,QLabel,QPushButton,QTableWidget


def run(runtime,app,output,checks):
    from resource_desktop_card import ResourceDesktopCard
    from window_layers import owner_of
    service=runtime.resources
    cfg=service.cfg
    folded=service.auto_compact
    now=datetime.now(timezone.utc)
    provider=dict(id='Codex',name='Codex',plan='Pro 100',quotas=[],subscriptionAccountKey='a'*64,
                  resetCredits=dict(available=2,expiries=[(now+timedelta(days=n)).isoformat() for n in (1,7)]))
    seen=[]
    def exercise(host,overview,label):
        for field in ('credits','subscription'):
            overview.refresh([provider])
            button=overview.reset_buttons[0]
            control=button if field=='credits' else button.subscription
            errors=[]
            def inspect():
                dialog=app.activeModalWidget()
                try:
                    assert isinstance(dialog,QDialog) and dialog.parentWidget() is host
                    assert dialog.graphicsProxyWidget() is None and owner_of(int(dialog.winId()))==int(host.winId())
                    assert 'Codex' in dialog.windowTitle() and dialog.width()>=360
                    if field=='credits':
                        table=dialog.findChild(QTableWidget)
                        assert table.rowCount()==2 and table.verticalScrollBar().maximum()==0
                        for i in range(2):
                            assert table.viewport().rect().contains(table.visualItemRect(table.item(i,0)))
                            assert table.item(i,1).text()=='1 张'
                            assert table.columnWidth(0)>table.fontMetrics().horizontalAdvance(table.item(i,0).text())
                    else:
                        editor=dialog.findChild(QDateTimeEdit)
                        assert editor.calendarPopup() and editor.geometry().width()>=editor.sizeHint().width()
                        for name in ('保存','取消','清除手动日期'):
                            item=next(b for b in dialog.findChildren(QPushButton) if b.text()==name)
                            assert item.isVisibleTo(dialog) and item.width()>=item.minimumSizeHint().width()
                        hint=next(w for w in dialog.findChildren(QLabel) if '优先' in w.text())
                        assert hint.height()>=hint.heightForWidth(hint.width())
                    assert dialog.grab().save(str(output/f'ai-{label}-{field}.png'))
                    seen.append((label,field))
                except Exception as exc:errors.append(exc)
                finally:
                    if dialog:dialog.reject()
            QTimer.singleShot(80,inspect)
            control.click()
            if errors:raise errors[0]
            assert seen[-1]==(label,field)
    try:
        with patch.dict(cfg,resource_enabled=True,resource_ai=True,resource_collapsed=False,resource_app_fold='off',
                        resource_auto_hide=False,motion_enabled=False,resource_content_scale=90):
            service.auto_compact=False
            service.sync()
            host=service.window
            host.select_page('ai')
            for scale in (90,100,145):
                cfg['resource_content_scale']=scale
                host.sync_window()
                exercise(host,host.ai_view.statistics.quotas,str(scale))
            card=ResourceDesktopCard(service,'ai')
            try:
                card.sync_window()
                exercise(card,card.content.statistics.quotas,'desktop')
            finally:card.hide();card.deleteLater()
            checks.append('Both quota dialogs used native owner HWNDs at 90%, 100%, 145% and on a detached AI card; both expiry rows, dates, hint and action buttons fit.')
    finally:
        service.auto_compact=folded
        service.sync()
