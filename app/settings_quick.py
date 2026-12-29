"""One catalogue and one save path for inline controls and component menus.

Only simple, reversible preferences are editable here. Other destinations keep
their existing editors and validation, including account and file operations.
"""
from copy import deepcopy
from typing import NamedTuple

SPEED = 'resource_compact_codex_speed'
HEIGHT = 'resource_compact_height'
FPS = '@metric/fps'
DEFAULT_FAVORITES = (SPEED, HEIGHT, 'panel_expand_mode', FPS)
FAVORITES = 'settings_favorites'
RECENT = 'settings_recent'
LIMITS = {FAVORITES: 64, RECENT: 12}


def clean_lists(cfg):
    for key, limit in LIMITS.items():
        rows = cfg.get(key)
        if not isinstance(rows, list):
            rows = DEFAULT_FAVORITES if key == FAVORITES else ()
        cfg[key] = list(dict.fromkeys(k for k in rows if isinstance(k, str) and 0 < len(k) <= 160))[:limit]


class Option(NamedTuple):
    title: str
    path: str
    kind: str = 'link'
    options: object = None
    keywords: str = ''
    target: str = ''


# Ordered scopes are also used to populate the corresponding context menus.
SCOPES = {
    'dock': ('magnify', 'show_name', 'dock_clock', 'icon_size', 'dock_app_search', '@dock'),
    'panel': ('panel_expand_mode', 'panel_auto_hide', 'panel_collapse_style', 'panel_face', '@collection'),
    'capsule': ('resource_expand_mode', 'resource_auto_hide', HEIGHT, 'resource_face', 'resource_clock_format', SPEED,
                '@editor/resource/2', '@editor/resource/8'),
    'taskbar': ('resource_taskbar', FPS, 'resource_task_threshold', 'resource_task_font', 'resource_task_music', '@editor/resource/1'),
    'ai': (SPEED, 'resource_quota_alert', 'resource_ai_price_auto', '@editor/tools/prices', '@editor/tools/gateways'),
    'clock': ('clock_idle_fade', '@editor/clock/0', '@editor/clock/1', '@editor/clock/progress'),
    'calendar': ('calendar_idle_fade', '@editor/calendar/0', '@editor/calendar/3'),
    'daily_picture': ('daily_picture_idle_fade', 'daily_picture_interval', '@editor/daily_picture/0'),
    'watermark': ('watermark_auto_contrast', 'watermark_size', 'watermark_opacity', '@editor/watermark/0'),
    'spectrum': ('spectrum_style', 'spectrum_idle_fade', '@editor/spectrum/0'),
    'flash': ('flash_auto_hide', 'flash_edge_hide', 'flash_delay', '@editor/flash/0'),
    'notes': ('@editor/notes/default', '@editor/notes/manage', '@widgets'),
    'custom': ('@editor/custom/0', '@editor/custom/1', '@editor/custom/2'),
    'bluetooth': ('resource_interval', '@editor/resource/5', '@editor/resource/12'),
    'resources': ('resource_interval', 'resource_threshold', '@editor/resource/5', '@editor/resource/16'),
    'traffic': ('resource_interval', '@editor/resource/5'),
    'weather': ('resource_alert_weather', 'resource_weather_tomorrow_alert', 'resource_weather_tomorrow_time',
                '@editor/resource/7'),
    'agenda': ('resource_alert_agenda', 'resource_reminder_sound', '@editor/tools/agenda'),
    'pomodoro': ('resource_alert_focus', 'resource_reminder_sound', '@editor/resource/9'),
    'music': ('resource_compact_music', 'resource_task_music', '@editor/resource/13'),
    'mail': ('resource_alert_mail_code', '@editor/tools/mail'),
    'news': ('@editor/resource/15', '@editor/resource/8'),
}
INLINE = {k for keys in SCOPES.values() for k in keys if not k.startswith('@')} | {
    'dock_clock_seconds', 'dock_clock_weekday', 'dock_reflections', 'running_dots', 'reorder',
    'card_snap', 'panel_face_auto_switch', 'panel_face_scale', 'panel_fold_height', 'panel_ball_diameter',
    'panel_locked', 'motion_enabled', 'fullscreen_detection', 'desktop_idle_fade_amount',
    'startup_animation', 'check_updates_on_start', 'resource_idle_fade', 'dock_idle_fade',
    'watermark_idle_fade', 'flash_idle_fade', 'resource_compact_ai', 'resource_delay',
    'resource_face_scale', 'resource_face_auto_switch', 'resource_halo', 'resource_compact_rings',
}


def resource_options():
    from resource_options import TASK_METRICS, METRICS, COMPACT_CLOCK_FORMATS
    from settings_sections import CAPSULE_SECTIONS, SIZE, STATUS, FACE, CALIBRATION, MAIL
    pages = {index: title for _, group in CAPSULE_SECTIONS for index, title, *_ in group}

    def item(page, title, keywords='', kind='check', options=None):
        return Option(title, '灵动胶囊 › '+pages[page], kind, options, keywords, f'@editor/resource/{page}')

    result = {
        SPEED: item(3, '显示 Codex 上轮速度', 'Token 速度 输出速度 生成速度 tokens/s t/s 速率 收起'),
        HEIGHT: item(SIZE, '收起高度', '胶囊高度 收起尺寸', 'number', (28, 100)),
        'resource_expand_mode': item(0, '胶囊展开方式', '点击展开 悬停 移入', 'combo',
                                     [('鼠标移入', 'hover'), ('点击展开', 'click')]),
        'resource_auto_hide': item(0, '鼠标离开自动收起', '胶囊 自动隐藏'),
        'resource_delay': item(0, '收起延迟（秒）', '自动收起 等待', 'number', (1, 30)),
        'resource_halo': item(4, '胶囊光环', '光效'),
        'resource_face': item(FACE, '显示小表情', 'GrokBot 表情角色'),
        'resource_face_auto_switch': item(FACE, '定时切换表情', '轮换'),
        'resource_face_scale': item(FACE, '表情大小（%）', '小表情 缩放', 'number', (60, 130)),
        'resource_clock_format': item(2, '时钟格式与秒数', '日期 时间 显示秒数 时分秒', 'combo',
                                      [(name, key) for key, (name, _) in COMPACT_CLOCK_FORMATS.items()]),
        'resource_compact_ai': item(2, '收起时显示 AI 用量', 'Codex 额度环'),
        'resource_compact_music': item(2, '收起时显示音乐', '歌词'),
        'resource_compact_rings': item(SIZE, '资源占用环'),
        'resource_quota_alert': item(3, '额度不足时提醒', 'Codex 额度剩余'),
        'resource_ai_price_auto': item(3, '每日更新模型价格', '自动更新 单价'),
        'resource_interval': item(5, '采样间隔', '监控 刷新频率', 'combo', [(f'{n} 秒', n) for n in (1, 2, 5)]),
        'resource_threshold': item(CALIBRATION, '资源读数按阈值着色', '彩色读数'),
        'resource_task_threshold': item(1, '按阈值显示彩色读数', '任务栏 阈值颜色'),
        'resource_task_font': item(1, '任务栏监控字号', '字体大小', 'number', (2, 24)),
        'resource_task_music': item(1, '任务栏显示音乐', '歌词 封面'),
        'resource_alert_weather': item(STATUS, '天气提醒', '预警 预报'),
        'resource_weather_tomorrow_alert': item(STATUS, '明日天气提醒', '明天天气 晚间'),
        'resource_weather_tomorrow_time': item(STATUS, '明日天气提醒时间', '明天天气 晚间', 'time'),
        'resource_alert_agenda': item(9, '日程到时提醒', '待办'),
        'resource_alert_focus': item(9, '番茄钟倒计时与完成提醒'),
        'resource_reminder_sound': item(9, '提醒声音'),
        'resource_alert_mail_code': item(MAIL, '收起时显示邮箱验证码', '邮件'),
    }
    for metric in TASK_METRICS:
        title = METRICS.get(metric, metric)
        result['@metric/'+metric] = item(1, '显示帧率' if metric == 'fps' else '显示'+title,
                                        '监控指标 '+title+(' 帧数 刷新率' if metric == 'fps' else ''), 'metric', metric)
    return result


def catalogue(catalog, runtime):
    from settings_catalog import targets
    index = resource_options()
    for row in targets(catalog, runtime):
        key = row['key']
        _, title, kind, options = catalog.get(key, (None, row['title'], 'link', None))
        if key not in INLINE:
            kind, options = 'link', None
        keywords = row['options']
        if key == 'panel_expand_mode':
            title = '卡片展开方式'
            keywords += ' 悬停 鼠标移动 共享'
        if key == 'icon_size':
            keywords += ' 尺寸'
        if key == 'panel_auto_hide':
            keywords += ' 移开 折叠 自动隐藏'
        index[key] = Option(title, row['page'], kind, options, keywords, key)
    return index


def search_rows(catalog, runtime):
    return [dict(key=key, title=option.title, page=option.path, options=option.keywords)
            for key, option in catalogue(catalog, runtime).items()]


def value(cfg, key):
    if key.startswith('@metric/'):
        return key[8:] in cfg['resource_task_metrics']
    return cfg[key]


def recent(cfg, keys):
    return list(dict.fromkeys([*keys, *cfg.get(RECENT, [])]))[:LIMITS[RECENT]]


def track_changes(cfg, changes, allowed):
    """Record identifiers only. No note text, paths, credentials or prior values."""
    keys = [key for key in changes if key in allowed and key != 'card_design' and changes[key] != cfg.get(key)]
    if 'resource_task_metrics' in changes:
        old, new = cfg['resource_task_metrics'], changes['resource_task_metrics']
        keys.extend('@metric/'+k for k in dict.fromkeys(old+new) if (k in old) != (k in new))
    if keys:
        changes[RECENT] = recent(cfg, keys)


def dependencies(cfg, key, new):
    """Return a proposed diff and the extra enabled features requiring consent."""
    changes, labels = {}, []
    def require(name, title):
        if not cfg[name]:
            changes[name] = True
            labels.append(title)
    if key.startswith('@metric/'):
        metric = key[8:]
        current = cfg['resource_task_metrics']
        if new:
            if metric not in current:
                changes['resource_task_metrics'] = [*current, metric]
            require('resource_taskbar', '任务栏监控')
        else:
            changes['resource_task_metrics'] = [k for k in current if k != metric]
    else:
        changes[key] = new
    if new and key == SPEED:
        from resource_options import component_location
        if component_location(cfg, 'ai') != 'capsule':
            raise ValueError('AI 已独立显示，请先在「栏目与独立卡片」中移回胶囊。')
        require('resource_enabled', '灵动胶囊')
        require('resource_ai', 'AI 用量')
        require('resource_compact_ai', '收起显示 AI')
        providers = cfg['resource_ai_providers']
        if 'Codex' not in providers:
            if len(providers) >= 7:
                raise ValueError('已选满 7 个工具，请先在「AI 用量与额度」中选择 Codex。')
            changes['resource_ai_providers'] = [*providers, 'Codex']
            labels.append('Codex')
    if key == 'resource_clock_format':
        require('resource_clock', '胶囊日期和时间')
    if new and key in ('dock_clock_seconds', 'dock_clock_weekday'):
        require('dock_clock', 'Dock 时钟')
    if new and key in ('panel_face_auto_switch', 'resource_face_auto_switch'):
        require(key.split('_')[0]+'_face', '显示小表情')
    if new and key in ('resource_weather_tomorrow_alert', 'resource_weather_tomorrow_time'):
        if key == 'resource_weather_tomorrow_time':
            require('resource_weather_tomorrow_alert', '明日天气提醒')
        require('resource_weather', '天气')
        require('resource_alert_weather', '天气提醒')
    return changes, labels


def save_metadata(tray, key, rows):
    if tray.runtime.api.save_config(dict(tray.cfg, **{key: rows}), background=True) is False:
        return False
    tray.cfg[key] = rows
    return True


def conflict(tray, changes):
    dialog = getattr(tray, 'settings_dialog', None)
    if dialog is None or not (dialog.isVisible() or dialog._suspended):
        return ''
    if dialog.import_candidate is not None or dialog.default_candidate is not None:
        return '请先保存或取消导入、恢复默认的预览。'
    draft = dialog.draft_values()
    if any(k in draft and draft[k] != tray.cfg[k] for k in changes):
        return '这项设置还有未保存的编辑，请先保存或放弃编辑。'
    return ''


def save_quick(tray, key, changes, *, undo=False):
    from settings_effects import save_changes
    issue = conflict(tray, changes)
    if issue:
        return issue
    changes = {k: v for k, v in changes.items() if tray.cfg[k] != v}
    if not changes:
        return ''
    before = {k: deepcopy(tray.cfg[k]) for k in changes}
    patch = dict(changes, settings_recent=recent(tray.cfg, [key]))
    runtime = tray.runtime
    if any(k.startswith('resource_') for k in changes):
        saved = runtime.resources.set_options(_interactive=True, **patch)
    else:
        saved = save_changes(tray, runtime.api, patch, interactive=True)
    if not saved:
        return '保存失败，原设置已保留。'
    if any(changes.get(k) is False for k in ('resource_taskbar', 'resource_enabled', 'resource_ai')):
        runtime.memory_budget.after_disable.start()
    if not undo:
        history = getattr(tray, '_quick_history', [])
        tray._quick_history = [*history[-11:], (key, before, deepcopy(changes))]
    return ''


def undo_last(tray):
    history = getattr(tray, '_quick_history', [])
    if not history:
        return '暂无可撤销的快速调整。'
    key, before, after = history[-1]
    if any(tray.cfg[k] != v for k, v in after.items()):
        history.pop()
        return '该项已在别处修改，已跳过这次撤销。'
    issue = save_quick(tray, key, before, undo=True)
    if not issue:
        history.pop()
    return issue
