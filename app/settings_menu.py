"""Lazy component menus. Rebuild on opening to reflect edits in other windows."""
from settings_quick import (SCOPES, DEFAULT_FAVORITES, FAVORITES, value, catalogue,
                            dependencies, save_quick, undo_last)


def show_center(runtime, key=None, *, search=False):
    from settings_dialog import HOME
    runtime.show_settings()
    dialog = runtime.tray.settings_dialog
    dialog.tabs.setCurrentIndex(HOME)
    if key:
        dialog.hub.show_one(key)
    if search:
        dialog.focus_search()
    return dialog


def open_target(runtime, key):
    if key == '@editor/cards/shared':
        key = 'panel_material'
    if key.startswith('@editor/'):
        from settings_shortcuts import component_links
        for entry in component_links(runtime, {}):
            if entry.key == key:
                main = getattr(runtime.tray, 'settings_dialog', None)
                if main and main.isVisible():
                    main.open_secondary(entry.action)
                else:
                    entry.action()
                return
    runtime.show_settings()
    runtime.tray.settings_dialog.focus_setting(key)


# Left-click continues to run the existing tile action. Right-click goes
# straight to the relevant editor, except clock and pointer which already
# have their own secondary actions.
TILE_TARGETS = {
    'taskbar': '@taskbar', 'taskbar_text': 'taskbar_text_mode',
    'shell_start': '@start', 'shell_notifications': '@notifications',
    'manage': '@apps', 'appearance': '@dock', 'size': 'icon_size', 'position': 'position',
    'panels': '@collection', 'magnify': 'magnify', 'notes': '@editor/notes/default',
    'calendar': '@editor/calendar/0', 'watermark': '@editor/watermark/0',
    'reflections': 'dock_reflections', 'dock_time': 'dock_clock', 'color_mode': 'theme',
    'blur': 'glass', 'panel_auto_hide': 'panel_auto_hide', 'corners': 'screen_corners',
    'flash': '@editor/flash/0', 'resources': '@editor/resource/0',
    'taskbar_monitor': '@editor/resource/1', 'almanac_alert': '@editor/resource/9',
    'daily_picture': '@editor/daily_picture/0', 'card_snap': 'card_snap', 'card_lock': 'panel_locked',
    'capsule_pet': '@editor/resource/10', 'tray_pet': 'resource_tray_runner_enabled',
    'desktop_spectrum': '@editor/spectrum/0', 'capsule_halo': '@editor/resource/4',
    'idle_fade': 'desktop_idle_fade_mode', 'global_layer': 'desktop_layer_mode',
    'global_passthrough': 'passthrough_mode',
}


def notify(runtime, error='', key=None):
    dialog = getattr(runtime.tray, 'settings_dialog', None)
    if error:
        dialog = show_center(runtime, key)
        dialog.status.setText(error)
    elif dialog and dialog.in_hub():
        dialog.hub.refresh()


def change(runtime, key, new):
    cfg = runtime.tray.cfg
    if value(cfg, key) == new:
        return
    try:
        changes, labels = dependencies(cfg, key, new)
    except ValueError as exc:
        notify(runtime, str(exc), key)
        return
    if labels:
        dialog = show_center(runtime, key)
        dialog.hub.change(key, new)
        return
    notify(runtime, save_quick(runtime.tray, key, changes), key)


def add_option(menu, runtime, key, spec):
    title = spec.title.replace('&', '&&')
    if spec.kind == 'link':
        menu.addAction(title+'…', lambda: open_target(runtime, key))
    elif spec.kind in ('check', 'metric'):
        action = menu.addAction(title)
        action.setCheckable(True)
        action.setChecked(value(runtime.tray.cfg, key))
        action.triggered.connect(lambda on: change(runtime, key, on))
    elif spec.kind == 'combo':
        from PyQt5.QtWidgets import QActionGroup
        options = menu.addMenu(title)
        group = QActionGroup(options)
        for text, choice in spec.options:
            action = options.addAction(text)
            action.setCheckable(True)
            group.addAction(action)
            action.setChecked(value(runtime.tray.cfg, key) == choice)
            action.triggered.connect(lambda _, v=choice: change(runtime, key, v))
    else:
        current = value(runtime.tray.cfg, key)
        unit = ' px' if key in ('resource_compact_height', 'icon_size', 'resource_task_font') else ''
        menu.addAction(f'{title} · {current}{unit}…', lambda: show_center(runtime, key))


def clear_menu(menu):
    for action in menu.actions():
        child = action.menu()
        if child is not None:
            child.deleteLater()
    menu.clear()


def add_quick_menu(parent, runtime, scope):
    if runtime is None:
        return
    home = scope == 'home'
    menu = parent.addMenu('常用设置' if home else '快速设置')

    def populate():
        from settings_catalog import field_catalog
        clear_menu(menu)
        cfg = runtime.tray.cfg
        index = catalogue(field_catalog(runtime.api, cfg), runtime)
        keys = cfg.get(FAVORITES, DEFAULT_FAVORITES) if home else SCOPES.get(scope, ())
        if scope == 'panel':
            menu.addAction('适用于所有桌面卡片').setEnabled(False)
        for key in [k for k in keys if k in index][:8]:
            add_option(menu, runtime, key, index[key])
        if home and len(keys) > 8:
            menu.addAction('查看全部常用项…', lambda: show_center(runtime))
        if scope == 'taskbar':
            menu.addAction('选择更多监控指标…', lambda: show_metrics(runtime))
        if menu.actions():
            menu.addSeparator()
        menu.addAction('搜索全部设置…' if home else '常用设置…', lambda: show_center(runtime, search=home))
        undo = menu.addAction('撤销上次快速调整', lambda: notify(runtime, undo_last(runtime.tray)))
        undo.setEnabled(bool(getattr(runtime.tray, '_quick_history', None)))

    menu.aboutToShow.connect(populate)
    return menu


def show_metrics(runtime):
    dialog = show_center(runtime)
    dialog.setting_query.setText('监控指标')
    dialog.show_results()
