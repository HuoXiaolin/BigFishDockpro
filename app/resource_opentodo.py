"""Read OpenTodo's Windows task database or a complete pull-only server snapshot."""
from contextlib import closing
from datetime import date, datetime, time, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from urllib.parse import urlsplit

from app_version import VERSION
from resource_calendar_api import CalendarError, request_json

DEFAULT_SERVER = 'https://todo.liaoxingyi.com'
USER_AGENT = 'BigFishDockpro/' + VERSION
PAGE_SIZE = 250
MAX_PAGES = 100
BAD_DATA = 'OpenTodo 数据格式异常，已保留上次同步结果。'


def default_database():
    base = os.environ.get('APPDATA')
    return str(Path(base) / 'OpenTodo' / 'opentodo.sqlite') if base else ''


def server_address(value):
    url = value.strip().rstrip('/').removesuffix('/v1')
    try:
        parsed = urlsplit(url)
        loopback = parsed.hostname in ('localhost', '127.0.0.1', '::1')
        if (not 0 < len(url) <= 2048 or not all(32 < ord(c) < 127 for c in url)
                or any(c in url for c in '\\?#') or '@' in parsed.netloc or not parsed.hostname
                or parsed.port == 0 or not (parsed.scheme == 'https' or parsed.scheme == 'http' and loopback)):
            raise ValueError()
    except ValueError:
        raise ValueError('请输入 OpenTodo 的 HTTPS 服务地址。本机回环地址也可以使用 HTTP。') from None
    return url


def _identity(*parts):
    return sha256(json.dumps(parts).encode('utf-8')).hexdigest()


def connection(mode, endpoint, email='', password=''):
    if mode == 'local':
        path = Path(endpoint.strip() or default_database())
        if not path.is_absolute() or len(str(path)) > 4096 or str(path).startswith('\\\\'):
            raise ValueError('请选择本机 OpenTodo 数据库文件。')
        return dict(mode=mode, endpoint=str(path), identity=_identity(mode, os.path.normcase(str(path))))
    email = email.strip()
    if mode != 'account' or not (0 < len(email) <= 320 and email.isprintable() and '@' in email):
        raise ValueError('请填写 OpenTodo 登录邮箱。')
    if not password or len(password) > 1024:
        raise ValueError('请填写 OpenTodo 登录密码。')
    return dict(mode=mode, endpoint=server_address(endpoint), email=email, password=password)


def valid_session(account):
    mode = account.get('mode')
    if mode == 'local':
        return account == connection(mode, account['endpoint'])
    if mode != 'account' or set(account) != {'mode','endpoint','email','token','identity'}:
        return False
    url, email, token = account['endpoint'], account['email'], account['token']
    return (isinstance(url, str) and server_address(url) == url and isinstance(email, str)
            and 0 < len(email) <= 320 and email.isprintable() and '@' in email
            and isinstance(token, str) and 0 < len(token) <= 8192 and all(32 < ord(c) < 127 for c in token))


def _login(account):
    # Only the session is needed after login. Never put a password in the cache.
    password = account.pop('password')
    data = request_json(account['endpoint'] + '/v1/auth/login',
                        headers={'User-Agent': USER_AGENT},
                        body=dict(email=account['email'], password=password, device='BigFishDockpro'))
    user = data.get('user')
    uid = user.get('id') if isinstance(user, dict) else None
    if not isinstance(uid, str) or not 0 < len(uid) <= 512:
        raise CalendarError('OpenTodo 登录未返回有效的账号信息。')
    account.update(token=data.get('token'), identity=_identity('account', account['endpoint'], uid))
    if not valid_session(account):
        raise CalendarError('OpenTodo 登录未返回有效的会话。')


def task_time(row):
    if (row.get('status', 0) != 0 or row.get('completedAt') is not None or row.get('trashedAt') is not None
            or row.get('deletedAt') is not None or not row.get('dueDate')):
        return None
    day = date.fromisoformat(row['dueDate'])
    minute, span = row.get('dueTime'), row.get('duration')
    if span is not None and (type(span) is not int or span < 0):
        raise ValueError()
    # OpenTodo uses floating wall dates and minutes, including across DST.
    start = datetime.combine(day, time.min)
    if minute is None:
        end = start + timedelta(days=max(1, ((span or 0) + 1439) // 1440))
        return int(start.timestamp()), int(end.timestamp()), 5, 'all_day'
    if type(minute) is not int or not 0 <= minute < 1440:
        raise ValueError()
    start += timedelta(minutes=minute)
    end = start + timedelta(minutes=span or 1)
    reminders = row.get('reminders') or []
    if not isinstance(reminders, list):
        raise ValueError()
    lead = max((-n for n in reminders if type(n) is int and -180 <= n <= 0), default=5)
    return int(start.timestamp()), int(end.timestamp()), lead, '' if span else 'deadline'


def _local_events(path, now, cancelled):
    from resource_task_calendars import task_events
    if not path.is_file():
        raise CalendarError('找不到 OpenTodo 数据库，请先打开本机客户端或选择数据库文件。')
    # mode=ro includes committed WAL changes while the client is running.
    # No immutable snapshot, migrations, writes or checkpoints.
    query = """SELECT id, title, due_date AS dueDate, due_time AS dueTime,
                      duration, reminders FROM tasks
               WHERE deleted_at IS NULL AND trashed_at IS NULL AND completed_at IS NULL
                 AND status=0 AND due_date IS NOT NULL AND due_date <= ?"""
    end = now + 14 * 86400
    events = []
    try:
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
            db.execute('PRAGMA query_only=ON')
            db.execute('PRAGMA trusted_schema=OFF')
            db.set_progress_handler(cancelled.is_set, 1000)
            db.row_factory = sqlite3.Row
            cursor = db.execute(query, (date.fromtimestamp(end).isoformat(),))
            while not cancelled.is_set() and (items := cursor.fetchmany(PAGE_SIZE)):
                rows = [dict(item) for item in items]
                for row in rows:
                    row['reminders'] = json.loads(row['reminders'] or '[]')
                events.extend(task_events('opentodo', rows, now - 86400, end))
    except sqlite3.Error:
        raise CalendarError('无法只读打开 OpenTodo 数据库，请检查文件、版本及占用情况。') from None
    return events


def _pull(account, now, cancelled):
    from resource_task_calendars import task_events, task_identity
    # The agenda caches a rolling time window, not all remote data. Pull from
    # zero so unchanged future tasks entering that window aren't skipped.
    cursor = 0
    events = {}
    headers = {'User-Agent': USER_AGENT, 'Authorization': 'Bearer ' + account['token']}
    for _ in range(MAX_PAGES):
        if cancelled.is_set():
            return None
        page = request_json(account['endpoint'] + '/v1/sync', headers=headers,
                            body={'cursor':cursor, 'limit':PAGE_SIZE, 'changes':[]})
        items, more, next_cursor = page.get('changes'), page.get('hasMore'), page.get('cursor')
        if (not isinstance(items, list) or len(items) > PAGE_SIZE or type(more) is not bool
                or type(next_cursor) is not int or next_cursor < cursor
                or (more and not items) or (items and next_cursor <= cursor)):
            raise CalendarError(BAD_DATA)
        rows = {}
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get('entity'), str):
                raise CalendarError(BAD_DATA)
            if item['entity'] != 'task':
                continue
            key = item.get('id')
            if not isinstance(key, str) or not 0 < len(key) <= 512 or not key.isprintable():
                raise CalendarError(BAD_DATA)
            # An edit during pagination may supersede an earlier page.
            events.pop(task_identity('opentodo', key), None)
            rows.pop(key, None)
            if item.get('deletedAt') is not None:
                continue
            data = item.get('data')
            if not isinstance(data, dict) or not isinstance(data.get('title'), str):
                raise CalendarError(BAD_DATA)
            rows[key] = dict(data, id=key)
        for event in task_events('opentodo', list(rows.values()), now - 86400, now + 14 * 86400):
            events[event['id']] = event
        if not more:
            return list(events.values())
        cursor = next_cursor
    raise CalendarError('OpenTodo 数据量超过单次同步上限，已保留上次结果。')


def read_events(account, now, cancelled):
    if cancelled.is_set():
        return None
    if account['mode'] == 'local':
        return _local_events(Path(account['endpoint']), now, cancelled)
    signing_in = 'password' in account
    try:
        if signing_in:
            _login(account)
        return _pull(account, now, cancelled)
    except CalendarError as error:
        if error.kind in ('login', 'token'):
            message = 'OpenTodo 登录失败，请核对邮箱和密码。' if signing_in else 'OpenTodo 会话失效，请重新登录。'
            raise CalendarError(message, 'login') from None
        raise
