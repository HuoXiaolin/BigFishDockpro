"""Read-only WAL and cloud snapshots through the actual agenda worker."""
from copy import deepcopy
from datetime import datetime, timedelta
from io import BytesIO
import json
import sqlite3
from tempfile import TemporaryDirectory
from pathlib import Path
from time import monotonic, sleep, time
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from PyQt5.QtCore import QObject


def run(app, output, checks):
    from app_version import VERSION
    import resource_calendar_api as api
    import resource_calendar_sync as sync_api
    from resource_agenda import Agenda
    from resource_calendar_settings import CalendarConnections
    from resource_options import DEFAULTS
    from private_storage_fixture import private_storage

    with TemporaryDirectory(prefix='dock-opentodo-') as root, private_storage(checks):
        now = int(time())
        day = (datetime.fromtimestamp(now) + timedelta(days=1)).date().isoformat()
        local = [dict(id='1'*32, source='local', start=now+1000, end=now+1500,
                      title='本地日程', lead=5, ack=False)]
        service = QObject()
        service.closed = False
        service.compact = False
        service.window = None
        service.cfg = dict(DEFAULTS, resource_enabled=True, resource_agenda=True,
                           resource_alert_agenda=False, resource_agenda_events=deepcopy(local))
        service.runtime = SimpleNamespace(api=SimpleNamespace(CONFIG_DIR=root),
                                          dock=SimpleNamespace(preview=False), game_active=False)
        sync = service.calendar_sync = sync_api.CalendarSync(service, lambda:now)
        service.get_calendar_sync = lambda:sync
        agenda = service.agenda = Agenda(service, lambda:now)
        sync.events_changed.connect(agenda.sync)
        db = Path(root) / '本机 #1.sqlite'
        sql = sqlite3.connect(db)
        sql.execute('PRAGMA journal_mode=WAL')
        sql.execute('CREATE TABLE tasks(id TEXT,title TEXT,due_date TEXT,due_time INTEGER,duration INTEGER,'
                    'reminders TEXT,status INTEGER,completed_at INTEGER,trashed_at INTEGER,deleted_at INTEGER)')
        sql.executemany('INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?,?,?)', [
            ('a','送交报告',day,0,None,'[-15]',0,None,None,None),
            ('b','两天',day,None,2880,'[]',0,None,None,None),
            ('c','跨日',day,1430,75,'[0]',0,None,None,None),
            ('d','无日期',None,None,None,'[]',0,None,None,None),
            ('e','完成',day,300,None,'[]',1,1,None,None),
            ('f','放弃',day,300,None,'[]',2,None,None,None),
            ('g','回收站',day,300,None,'[]',0,None,1,None),
            ('h','删除',day,300,None,'[]',0,None,None,1)])
        sql.commit()
        dialog = CalendarConnections(None, service)
        path = sync_api.connection_path(root, 'opentodo')
        def finish():
            deadline = monotonic()+5
            while sync.job is not None and monotonic()<deadline:
                app.processEvents()
                sleep(.01)
            assert sync.job is None
            app.processEvents()
            assert agenda.local_events == local
        try:
            dialog.source.setCurrentIndex(dialog.source.findData('opentodo'))
            fields = dialog.opentodo
            fields.path.setText(str(db))
            dialog.show()
            app.processEvents()
            assert fields.file_row.isVisible() and not fields.email.isVisible() and not dialog.token.isVisible()
            dialog.grab().save(str(output/'opentodo-local.png'))
            fields.mode.setCurrentIndex(1)
            app.processEvents()
            assert fields.geometry().bottom() < dialog.sync_hint.y()
            dialog.grab().save(str(output/'opentodo-cloud.png'))
            fields.mode.setCurrentIndex(0)
            app.processEvents()
            assert fields.file_row.isVisible() and not fields.password.isVisible()
            files = (db, Path(str(db)+'-wal'))
            before = [file.read_bytes() for file in files]
            with patch.object(api,'build_opener',side_effect=AssertionError('Local mode must stay offline')):
                dialog.connect_account.click()
                finish()
            assert not sync.errors, sync.errors
            assert before == [file.read_bytes() for file in files]
            rows = {row['title']:row for row in agenda.events if row.get('synced')}
            assert set(rows) == {'送交报告','两天','跨日'} and len(agenda.events)==4
            assert rows['送交报告']['lead']==15 and rows['送交报告']['timing']=='deadline'
            assert rows['两天']['timing']=='all_day' and rows['两天']['end']-rows['两天']['start']==172800
            assert rows['跨日']['end']-rows['跨日']['start']==75*60
            assert sync.set_reminder(rows['送交报告']['id'],lead=20,ack=True)
            sql.execute("UPDATE tasks SET status=1 WHERE id='c'")
            sql.commit()
            sync.sync_now('opentodo')
            finish()
            assert len(agenda.events)==3 and next(r for r in agenda.events if r['title']=='送交报告')['ack']
            old = deepcopy(sync.states['opentodo'])
            assert sync.connect_account('opentodo', endpoint=str(db.parent/'missing.db'))
            finish()
            assert sync.states['opentodo']==old and not (db.parent/'missing.db').exists()
            checks.append('本机 SQLite 和 WAL 只读、全天与跨日、状态过滤、重复同步、提醒保留、坏路径回退')

            assert not sync.connect_account('opentodo',mode='account',endpoint='http://example.invalid',
                                            email='demo@example.invalid',password='synthetic')
            fields.mode.setCurrentIndex(1)
            fields.server.setText('https://todo.example.invalid/team/v1/')
            fields.email.setText('demo@example.invalid')
            app.processEvents()
            assert fields.email.isVisible() and not fields.file_row.isVisible()
            assert not fields.password.visibleRegion().isEmpty()
            assert fields.geometry().bottom() < dialog.sync_hint.y(), (fields.geometry(),dialog.sync_hint.geometry())
            assert fields.hint.geometry().bottom() < fields.height()
            for field in (fields.mode,fields.server,fields.email,fields.password):
                assert fields.rows[field].height() >= field.height(), (fields.geometry(),fields.rows[field].geometry(),field.geometry())
            fields.password.setText('synthetic-password')
            dialog.grab().save(str(output/'opentodo-account.png'))
            failure = ''
            requests = []
            def request(req, timeout):
                body = json.loads(req.data)
                assert req.get_method()=='POST' and timeout==8
                assert req.get_header('User-agent') == 'BigFishDockpro/' + VERSION
                if req.full_url=='https://todo.example.invalid/team/v1/auth/login':
                    assert not req.has_header('Authorization')
                    assert body['email']=='demo@example.invalid' and body['password']=='synthetic-password'
                    if failure=='edge':
                        raise HTTPError(req.full_url,403,'Forbidden',{},BytesIO(b'{"cloudflare_error":true,"error_code":1010}'))
                    if failure=='login':
                        raise HTTPError(req.full_url,401,'Unauthorized',{},BytesIO(b'{}'))
                    return BytesIO(b'{"user":{"id":"sample"},"token":"synthetic-session"}')
                assert req.full_url=='https://todo.example.invalid/team/v1/sync'
                assert req.get_header('Authorization')=='Bearer synthetic-session' and body['changes']==[]
                requests.append(body['cursor'])
                if failure=='revoked':
                    raise HTTPError(req.full_url,401,'Unauthorized',{},BytesIO(b'{}'))
                task=dict(entity='task',id='active',data=dict(title='账号日程',dueDate=day,dueTime=585,status=0))
                if body['cursor']==0:
                    page=dict(changes=[task,dict(task,id='removed'),dict(entity='list',id='l')],cursor=3,hasMore=True)
                else:
                    assert body['cursor']==3
                    page=dict(changes=[dict(task,id='removed',deletedAt=1234),dict(task,id='completed',data=dict(task['data'],status=1))],
                              cursor=5,hasMore=False)
                    if failure=='partial':
                        page.update(cursor=3,hasMore=True)
                return BytesIO(json.dumps(page).encode())
            with patch.object(api,'build_opener') as opener:
                opener.return_value.open.side_effect=request
                failure='edge'
                dialog.connect_account.click()
                finish()
                assert sync.states['opentodo']==old and not sync.reauthorize
                assert '1010' in str(sync.errors['opentodo']) and not requests
                failure='login'
                fields.password.setText('synthetic-password')
                dialog.connect_account.click()
                finish()
                assert sync.states['opentodo']==old and not sync.reauthorize
                failure=''
                fields.password.setText('synthetic-password')
                dialog.connect_account.click()
                assert not fields.password.text()
                finish()
                assert not sync.errors and requests==[0,3],sync.errors
                saved=sync_api.read_connection(path,'opentodo')
                assert saved==sync.states['opentodo'] and 'password' not in saved['account']
                assert b'synthetic-session' not in path.read_bytes()
                assert [r['title'] for r in saved['events']]==['账号日程']
                for failure in ('partial','revoked'):
                    sync.sync_now('opentodo')
                    finish()
                    assert sync.states['opentodo']['events']==saved['events'] and 'opentodo' in sync.errors
                assert 'opentodo' in sync.reauthorize
                sync.disconnect('opentodo')
                assert not path.exists() and agenda.events==local
            checks.append('模拟邮箱登录、多页空变更拉取、删除与完成、换源失败、加密缓存、授权过期和移除后原日程一致')
        finally:
            dialog.close()
            dialog.deleteLater()
            sync.close()
            agenda.timer.stop()
            sql.close()
