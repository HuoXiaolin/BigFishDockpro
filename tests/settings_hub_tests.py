"""Focused Qt checks. Run with tools/run_isolated_test.py and a throwaway profile."""
import copy
import json
import sys
import tempfile
import time
import traceback
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/p) for p in ('app', 'tools', 'tests')] + [str(ROOT)]
sys.dont_write_bytecode = True
from run_isolated_test import assert_isolated
desktop = assert_isolated()

from PyQt5.QtCore import Qt, QCoreApplication, QEvent
from PyQt5.QtWidgets import QApplication
from PyQt5.QtTest import QTest
import dock as api
from batch_import import BatchImporter
from runtime_controller import RuntimeController
from settings_dialog import HOME, HISTORY, CAPSULE_QUICK, MONITOR_QUICK, DOCK_QUICK, PANEL_QUICK
from settings_quick import SPEED, HEIGHT, FPS, DEFAULT_FAVORITES, FAVORITES, RECENT, SCOPES, value
from ui_style import apply_theme, shutdown_ui

out = Path(sys.argv[-1])
app = QApplication([])
app.setQuitOnLastWindowClosed(False)
apply_theme(app, True)


def settle():
    for _ in range(4):
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def run(runtime, tray, checks):
    cfg = tray.cfg
    # Let the panel manager persist its initial geometry before the snapshot.
    QTest.qWait(550)
    settle()
    before = copy.deepcopy(cfg)
    started = time.perf_counter()
    tray.show_settings()
    settle()
    main = tray.settings_dialog
    hub = main.hub
    print('open ms', round((time.perf_counter()-started)*1000, 1), flush=True)
    assert main.in_hub() and not main._mounted
    with main.suspend_page():
        assert main._suspended and not main.isVisible()
    settle()
    assert main.in_hub() and not main._mounted
    assert tuple(hub.rows) == DEFAULT_FAVORITES
    changed = {k for k in set(before) | set(cfg) if before.get(k) != cfg.get(k)}
    assert changed <= {'merged_geometry'}, changed
    main.grab().save(str(out/'home.png'))
    for group, keys in SCOPES.items():
        assert set(keys) <= set(hub.index), (group, set(keys)-set(hub.index))
    for key, spec in hub.index.items():
        if spec.kind != 'link':
            value(cfg, key)
            value(api.DEFAULT_CONFIG, key)
    checks.append('home and catalogue')
    for page, name in [(MONITOR_QUICK,'taskbar'), (CAPSULE_QUICK, 'capsule'),
                       (DOCK_QUICK, 'dock'), (PANEL_QUICK, 'panel'), (HISTORY, 'recent'), (HOME, 'home')]:
        main.tabs.setCurrentIndex(page)
        settle()
        main.grab().save(str(out/(name+'.png')))
    QTest.keyClick(main, Qt.Key_K, Qt.ControlModifier)
    main.setting_query.setText('模型计价')
    with patch('resource_model_prices.show_prices') as prices:
        QTest.keyClick(main.setting_query, Qt.Key_Return)
        prices.assert_called_once_with(main, runtime.resources)
    QTest.keyClick(main.setting_query, Qt.Key_Escape)
    assert main.isVisible() and not main.setting_query.text()
    main.setting_query.setText('Token 速度')
    main.show_results()
    settle()
    assert next(iter(hub.rows)) == SPEED
    main.grab().save(str(out/'search.png'))
    before = copy.deepcopy(cfg)
    hub.rows[SPEED].field.click()
    settle()
    assert hub.pending and cfg == before, (hub.pending, main.status.text(), [k for k in cfg if cfg[k]!=before.get(k)])
    main.grab().save(str(out/'confirm.png'))
    hub.cancel()
    assert cfg == before
    main.setting_query.clear()
    height = cfg[HEIGHT]
    hub.rows[HEIGHT].field.plus.click()
    settle()
    assert cfg[HEIGHT] == height+1, (cfg[HEIGHT], main.status.text())
    main.undo_button.click()
    assert cfg[HEIGHT] == height
    checks.append('preview, cancel and undo')
    # With the actual panel manager's change signal, keep adjacent edits.
    from settings_catalog import COLLECTION
    from settings_menu import change
    main.tabs.setCurrentIndex(COLLECTION)
    settle()
    edit = main.fields['panel_auto_hide']
    initial = edit.isChecked()
    edit.setChecked(not initial)
    main.tabs.setCurrentIndex(HOME)
    assert main.save.isVisible()
    change(runtime, 'panel_face', not cfg['panel_face'])
    assert edit.isChecked() != initial
    main.undo_button.click()
    assert edit.isChecked() != initial
    edit.setChecked(initial)
    main.tabs.setCurrentIndex(HOME)
    assert not main.save.isVisible()
    checks.append('live menu update keeps adjacent unsaved shared card fields')
    # Exercise the real persistence and synchronization path, without starting
    # the user's weather, account or monitoring services.
    with patch.object(runtime, 'apply_settings'):
        verify_quick(main, hub, cfg, checks)
        verify_menus(runtime, main, checks)
    main.setting_query.setText('图标大小')
    main.show_results()
    hub.rows['icon_size'].star.click()
    assert 'icon_size' in cfg[FAVORITES]
    main.reject()
    settle()
    assert api.load_config()[FAVORITES] == cfg[FAVORITES]
    tray.show_settings()
    settle()
    assert tray.settings_dialog.in_hub()
    assert 'icon_size' in tray.settings_dialog.hub.rows
    tray.settings_dialog.reject()
    settle()
    from resource_settings import ResourceOptions
    edit = ResourceOptions(runtime.resources)
    for key, spec in edit.quick_fields.items():
        page = int(spec.target.rsplit('/', 1)[1])
        assert spec.kind == 'metric' or key in edit.field_pages[page], (key, page)
    edit.show()
    settle()
    try:
        for query, index in [('Token 速度', 3), ('帧率', 1), ('应用窗口前收起', 6),
                             ('模型计价', 3), ('OpenTodo', 9), ('明日天气提醒时间', 12)]:
            edit.category_query.setText(query)
            edit.category_query.returnPressed.emit()
            settle()
            assert edit.tabs.currentIndex() == index, (query, edit.tabs.currentIndex())
    finally:
        edit.reject()
        edit.deleteLater()
    checks.append('capsule search targets, preferences after reopening')
    if 'regression' in out.name:
        import component_navigation_tests
        import settings_interaction_tests
        import menu_corner_tests
        # Let the just-closed editor finish its deferred destruction before
        # simulating a new system-tray activation.
        settle()
        QTest.qWait(100)
        menu_corner_tests.check_tray_rows(runtime, app, out, checks)
        settle()
        component_navigation_tests.run(runtime, app, out, checks)
        settle()
        settings_interaction_tests.run(api, runtime, ROOT, app, out, checks)


def verify_quick(main, hub, cfg, checks):
    from settings_quick import dependencies, conflict, clean_lists
    from settings_catalog import COLLECTION
    old = dict(cfg)
    hub.rows[SPEED].field.click()
    hub.accept()
    assert cfg[SPEED] and cfg['resource_enabled'] and cfg['resource_ai']
    main.undo_button.click()
    assert all(cfg[k] == old[k] for k in (SPEED, 'resource_enabled', 'resource_ai', 'resource_ai_providers'))
    full = dict(cfg, resource_ai_providers=list('ABCDEFG'))
    for candidate in [full, dict(cfg, resource_component_locations={'ai':'desktop'})]:
        try:
            dependencies(candidate, SPEED, True)
        except ValueError:
            pass
        else:
            raise AssertionError('Must not remove providers or move a detached AI card')
    malformed = {FAVORITES: [1, [], 'abc', 'abc'], RECENT: ['k'+str(i) for i in range(50)]}
    clean_lists(malformed)
    assert malformed == {FAVORITES:['abc'], RECENT:['k'+str(i) for i in range(12)]}
    assert cfg[FAVORITES] == list(DEFAULT_FAVORITES)
    metrics = cfg['resource_task_metrics'][:]
    assert 'fps' in metrics
    hub.rows[FPS].field.click()
    assert cfg['resource_task_metrics'] == [m for m in metrics if m != 'fps']
    hub.rows[FPS].field.click()
    assert hub.pending and not cfg['resource_taskbar']
    hub.accept()
    assert cfg['resource_taskbar'] and value(cfg, FPS)
    main.undo_button.click()
    assert not cfg['resource_taskbar'] and not value(cfg, FPS)
    main.undo_button.click()
    assert cfg['resource_task_metrics'] == metrics
    checks.append('explicit dependencies, metric preservation and atomic undo')
    old_height = cfg[HEIGHT]
    with patch.object(api, 'save_config', wraps=api.save_config) as writes:
        slider = hub.rows[HEIGHT].slider
        slider.setSliderDown(True)
        for n in (40, 62, 76):
            slider.setValue(n)
        hub.external_update({'merged_geometry': {}})
        assert slider.value() == 76
        assert writes.call_count == 0 and cfg[HEIGHT] == old_height
        slider.setSliderDown(False)
        assert writes.call_count == 1 and cfg[HEIGHT] == 76
    hub.rows[HEIGHT].reset.click()
    assert cfg[HEIGHT] == api.initial_defaults()[HEIGHT]
    main.undo_button.click()
    assert cfg[HEIGHT] == 76
    main.undo_button.click()
    assert cfg[HEIGHT] == old_height
    with patch.object(api, 'save_config', return_value=False):
        hub.rows[HEIGHT].field.plus.click()
        assert cfg[HEIGHT] == old_height and hub.rows[HEIGHT].field.value() == old_height
        assert '失败' in main.status.text()
        hub.rows[HEIGHT].star.click()
        assert HEIGHT in cfg[FAVORITES] and hub.rows[HEIGHT].star.isChecked()
    main.setting_query.setText('图标大小')
    QTest.qWait(115)
    settle()
    assert 'icon_size' in hub.rows
    hub.rows['icon_size'].star.click()
    assert cfg[FAVORITES][-1] == 'icon_size'
    main.setting_query.clear()
    assert 'icon_size' in hub.rows
    hub.rows['icon_size'].star.click()
    assert 'icon_size' not in hub.rows
    main.tabs.setCurrentIndex(HISTORY)
    assert HEIGHT in hub.rows and FPS in hub.rows and SPEED in hub.rows
    main.tabs.setCurrentIndex(COLLECTION)
    settle()
    field = main.fields['panel_expand_mode']
    field.setCurrentIndex(1-field.currentIndex())
    draft = field.currentData()
    assert draft != cfg['panel_expand_mode']
    main.tabs.setCurrentIndex(HOME)
    assert conflict(main.tray, {'panel_expand_mode': draft})
    quick = hub.rows['panel_expand_mode']
    quick.commit(draft)
    assert draft != cfg['panel_expand_mode'] and '未保存' in main.status.text()
    hub.rows[HEIGHT].field.plus.click()
    main.tabs.setCurrentIndex(COLLECTION)
    assert field.currentData() == draft
    main.commit()
    assert cfg['panel_expand_mode'] == draft and cfg[HEIGHT] == old_height+1
    main.tabs.setCurrentIndex(HOME)
    main.undo_button.click()
    assert cfg[HEIGHT] == old_height and cfg['panel_expand_mode'] == draft
    checks.append('single write on release, default, failed write, favorites, recent and draft conflict')
    main.size_mode.setCurrentIndex(main.size_mode.findData('small'))
    settle()
    main.grab().save(str(out/'small.png'))
    main.resize(main.minimumSize())
    settle()
    assert hub.scroll.horizontalScrollBar().maximum() == 0
    main.grab().save(str(out/'minimum.png'))
    main.size_mode.setCurrentIndex(main.size_mode.findData('medium'))
    apply_theme(app, False)
    settle()
    main.grab().save(str(out/'dark.png'))
    apply_theme(app, True)
    settle()


def verify_menus(runtime, main, checks):
    from settings_menu import add_quick_menu, change, TILE_TARGETS
    from quick_actions import ACTIONS
    assert set(TILE_TARGETS) <= {row[0] for row in ACTIONS}
    assert set(TILE_TARGETS.values()) <= set(main.hub.index), set(TILE_TARGETS.values()) - set(main.hub.index)
    from settings_sections import CARD_SETTINGS, MUSIC, MAIL, NEWS
    from ui_style import AlignedMenu
    assert [CARD_SETTINGS[k] for k in ('music','mail','news')] == [MUSIC,MAIL,NEWS]
    from menu_paths import action_at
    from tray_menu import common_actions
    runtime.tray.rebuild()
    root = runtime.tray.menu
    assert [a.text() for a in root.actions()[:2]] == ['组件开关…', '设置…']
    for path in [('常用设置',), ('Dock 与应用', '快速设置'),
                 ('桌面组件', '桌面卡片', '快速设置'), ('胶囊与监控','灵动胶囊','快速设置'),
                 ('系统外观','任务栏','快速设置')]:
        submenu = action_at(root, *path).menu()
        submenu.aboutToShow.emit()
        assert len(submenu.actions()) > 2
    from desktop_panel_tests import wait_for
    from settings_interaction_tests import click_at
    root.popup(app.primaryScreen().availableGeometry().center())
    app.processEvents()
    try:
        common = action_at(root, '常用设置')
        popup = common.menu()
        click_at(root, root.actionGeometry(common).center())
        wait_for(app, popup.isVisible)
        assert action_at(popup, '显示 Codex 上轮速度').isCheckable()
        popup.grab().save(str(out/'tray-favorites.png'))
        search = action_at(popup, '搜索全部设置…')
        click_at(popup, popup.actionGeometry(search).center())
        wait_for(app, lambda: not root.actions())
        assert main.in_hub() and main.isVisible()
    finally:
        root.close()
        settle()
    dock_menu = AlignedMenu(runtime.dock)
    common_actions(dock_menu, runtime.tray, dock_context=True)
    dock_quick = action_at(dock_menu, '快速设置').menu()
    dock_quick.aboutToShow.emit()
    assert action_at(dock_quick, '悬停放大图标').isCheckable()
    dock_menu.deleteLater()
    for widget in (runtime.clock, runtime.calendar):
        actual = widget.build_menu()
        quick = action_at(actual, '快速设置').menu()
        quick.aboutToShow.emit()
        assert len(quick.actions()) > 2
        actual.deleteLater()
    for window in runtime.panels.windows.values():
        actual = window.build_panel_menu()
        action_at(actual, '快速设置').menu().aboutToShow.emit()
        assert action_at(actual, '快速设置', '卡片展开方式').menu()
        actual.deleteLater()
    checks.append('tray, Dock, clock, calendar and desktop card menus')
    parent = AlignedMenu(runtime.dock)
    cfg = runtime.tray.cfg
    for scope in (*SCOPES, 'home'):
        menu = add_quick_menu(parent, runtime, scope)
        menu.aboutToShow.emit()
        first = [ac.text() for ac in menu.actions()]
        menu.aboutToShow.emit()
        assert [ac.text() for ac in menu.actions()] == first and len(first)>2
        if scope == 'panel':
            menu.popup(app.primaryScreen().availableGeometry().center())
            settle()
            menu.grab().save(str(out/'panel-menu.png'))
            menu.close()
            settle()
            combo = menu.actions()[1].menu()
            current = cfg['panel_expand_mode']
            next(ac for ac in combo.actions() if not ac.isChecked()).trigger()
            assert cfg['panel_expand_mode'] != current
            assert main.hub.rows['panel_expand_mode'].field.currentData() == cfg['panel_expand_mode']
            menu.aboutToShow.emit()
            menu.actions()[-1].trigger()
            assert cfg['panel_expand_mode'] == current
        if scope == 'ai':
            menu.actions()[0].trigger()
            assert main.hub.pending and not cfg[SPEED]
            main.hub.cancel()
            main.tabs.setCurrentIndex(HOME)
        if scope == 'taskbar':
            menu.actions()[3].trigger()
            assert tuple(main.hub.rows) == ('resource_task_font',)
            main.tabs.setCurrentIndex(HOME)
    old = cfg['resource_task_font']
    change(runtime, 'resource_task_font', old+1)
    cfg['resource_task_font'] = old+2
    main.undo_button.click()
    assert cfg['resource_task_font'] == old+2 and '跳过' in main.status.text()
    cfg['resource_task_font'] = old
    parent.deleteLater()
    settle()
    checks.append('all menu scopes, current values on reopen, dependency prompts and stale undo guard')


def test():
    checks = []
    with tempfile.TemporaryDirectory(prefix='bigfish-settings-') as tmp:
        api.CONFIG_DIR = tmp
        api.CONFIG_PATH = str(Path(tmp)/'config.json')
        api.LOG_PATH = str(Path(tmp)/'dock.log')
        api.RUN_KEY = r'Software\BigFishDockpro_Test_'+desktop
        legacy = copy.deepcopy(api.DEFAULT_CONFIG)
        legacy.pop(FAVORITES)
        legacy.pop(RECENT)
        legacy.update(icon_size=53, panel_expand_mode='click', resource_compact_height=44,
                      resource_expand_mode='click', resource_ai_providers=['Codex','Claude'])
        cfg = api.normalize_features(legacy)
        for k in ('icon_size', 'panel_expand_mode', HEIGHT, 'resource_expand_mode', 'resource_ai_providers'):
            assert cfg[k] == legacy[k]
        assert cfg[FAVORITES] == list(DEFAULT_FAVORITES) and cfg[RECENT] == []
        checks.append('legacy config values retained without new metadata')
        cfg.update(items=[], glass=False, running_dots=False, hide_tray=True, screen_corners=False,
                   check_updates_on_start=False, theme='light', panel_theme='light', desktop_auto_sort=False,
                   desktop_icon_mode='both', autostart=False, resource_taskbar=False, resource_enabled=False,
                   resource_ai=False, resource_ai_tray=False)
        assert api.save_config(cfg)
        dock = api.Dock(cfg, preview=True)
        tray = api.DockTray(dock)
        dock.tray = tray
        tray.importer = BatchImporter(dock, tray, api.save_config)
        runtime = tray.runtime = RuntimeController(dock, tray, api)
        try:
            settle()
            run(runtime, tray, checks)
        finally:
            runtime.close()
            shutdown_ui(app)
    return dict(passed=True, desktop=desktop, checks=checks)


if __name__ == '__main__':
    try:
        result = test()
    except Exception:
        traceback.print_exc()
        result = dict(passed=False, error=traceback.format_exc())
    (out/'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), 'utf8')
    sys.exit(0 if result['passed'] else 1)
