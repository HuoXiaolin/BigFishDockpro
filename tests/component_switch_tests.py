"""Run only with tools/run_isolated_test.py --target tests/component_switch_tests.py."""
import copy
import itertools
import json
from pathlib import Path
import sys
import tempfile
import time
import traceback
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / name) for name in ('app', 'tests', 'tools')]


def existing_profiles(api):
    from config_store import ConfigStore
    from default_settings import upgrade_defaults
    with tempfile.TemporaryDirectory() as folder:
        store = ConfigStore(Path(folder)/'config.json', print)
        def load():
            return api.normalize_features(store.load(api.DEFAULT_CONFIG, upgrade_defaults(api.initial_defaults()),
                                                     first_run=lambda: api.initial_defaults(first_run=True)))
        fresh = load()
        flags = ('watermark_enabled', 'shell_start_enabled', 'taskbar_mode', 'resource_taskbar')
        assert tuple(fresh[k] for k in flags) == (False, False, 'system', True)
        for values in itertools.product((True, False), (True, False), ('glass', 'system'), (True, False)):
            assert store.save(dict(fresh, **dict(zip(flags, values))))
            saved = load()
            assert tuple(saved[k] for k in flags) == values


def exercise(runtime, app, output, result):
    from PyQt5 import sip
    from PyQt5.QtCore import QEvent, QTimer
    from PyQt5.QtTest import QTest
    from PyQt5.QtWidgets import QScrollArea
    from component_switches import ComponentSwitches, apply_switch, enabled
    from memory_budget import private_resident
    from settings_effects import save_changes
    from ui_style import apply_theme
    tray, dock, api = runtime.tray, runtime.dock, runtime.api
    cfg, service = dock.cfg, runtime.resources
    checks = result['checks']

    def pulse(ms=40):
        QTest.qWait(ms)
        app.sendPostedEvents(None, QEvent.DeferredDelete)

    def stage(name):
        pulse(120)
        result['memory_mib'][name] = round(private_resident()/2**20, 2)

    def launch(trigger, test):
        dialogs, errors = [], []
        def inside():
            dialog = app.activeModalWidget()
            try:
                assert isinstance(dialog, ComponentSwitches)
                dialogs.append(dialog)
                test(dialog)
            except Exception:
                errors.append(traceback.format_exc())
            finally:
                if dialog:dialog.reject()
        QTimer.singleShot(50, inside)
        trigger()
        pulse()
        assert not errors, errors
        assert len(dialogs)==1 and sip.isdeleted(dialogs[0])

    def tray_switches(dialog):
        assert len(dialog.switches) == 20
        runtime.show_component_switches()
        assert app.activeModalWidget() is dialog
        assert dialog.grab().save(str(output/'switches.png'))
        scroll = dialog.findChild(QScrollArea)
        assert scroll.horizontalScrollBar().maximum()==0
        assert scroll.verticalScrollBar().maximum()==0
        switch = dialog.switches['watermark_enabled']
        with patch.object(api, 'save_config', return_value=False):
            switch.click()
            assert not switch.isChecked() and not cfg['watermark_enabled'] and not runtime.watermarks.windows
        switch.click()
        assert runtime.watermarks.windows and api.load_config()['watermark_enabled']
        switch.click()
        assert not runtime.watermarks.windows
        dialog.switches['dock_visible'].click()
        assert not dock.isVisible() and not dock.extras.clock.isActive()
        dialog.switches['dock_visible'].click()
        assert dock.isVisible()
        with patch.object(runtime.flash, 'save_draft', return_value=False):
            dialog.switches['flash_enabled'].click()
            dialog.switches['flash_enabled'].click()
            assert cfg['flash_enabled'] and dialog.switches['flash_enabled'].isChecked()
        dialog.switches['flash_enabled'].click()
        assert not runtime.flash.edge and not runtime.flash.reminder

    tray.rebuild()
    action = tray.menu.actions()[0]
    assert action.text()=='组件开关…'
    launch(action.trigger, tray_switches)
    checks.append('Tray opens the shared window, immediate save, failure rollback, Dock and flash draft protection')
    runtime.show_settings()
    main = tray.settings_dialog
    main.set_draft_values({'panel_opacity': 61})
    pulse()
    assert main.component_switches.isVisible()
    assert main.grab().save(str(output/'settings.png'))

    def settings_switches(dialog):
        for key in ('resource_taskbar', 'panel_enabled', 'taskbar_mode'):
            dialog.switches[key].click()
        assert service.strip and cfg['taskbar_mode']=='system' and runtime.panels.windows
        assert main.draft_values()['taskbar_mode']=='system'
        dialog.switches['taskbar_mode'].click()
        assert cfg['taskbar_mode']=='glass' and cfg['taskbar_text_mode']=='light' and service.strip
        from desktop_catalog import DesktopScan
        manager = runtime.panels
        manager.scanned_rows = [{'path':'sample'}]
        manager.file_metadata = {'sample':None}
        worker = manager.worker = DesktopScan([])
        worker.ready.connect(manager.scanned)
        dialog.switches['panel_enabled'].click()
        assert not runtime.panels.windows and not runtime.panels.reconcile_timer.isActive()
        assert not runtime.panels.scan_timer.isActive() and not runtime.panels.worker
        assert worker.cancelled.is_set() and not manager.scanned_rows and not manager.file_metadata
        dialog.switches['panel_enabled'].click()
        worker.ready.emit([{'path':'obsolete'}], [])
        assert not manager.scanned_rows
        manager.scan()
        pulse(100)
        assert not manager.worker
        dialog.switches['panel_enabled'].click()
        assert main.draft_values()['panel_opacity']==61
        dialog.switches['resource_taskbar'].click()
        assert not service.strip and cfg['taskbar_mode']=='glass'
        dialog.switches['shell_start_enabled'].click()
        dialog.switches['shell_notifications_enabled'].click()
        assert main.draft_values()['shell_start_enabled'] and main.draft_values()['shell_notifications_enabled']

    launch(main.component_switches.click, settings_switches)
    main.commit()
    assert api.load_config()['shell_start_enabled'] and cfg['panel_opacity']==61
    main.reject()
    pulse()
    checks.append('Settings opens the same switches, pending edits survive, taskbar style and monitoring are independent')

    def toggle(key, on):
        assert apply_switch(runtime, key, on) and enabled(cfg,key)==on, key

    identity = runtime.notes.new()
    note = runtime.notes.windows[identity]
    note.editor.setPlainText('Keep the note')
    note.todo_input.setText('unfinished')
    toggle('notes_enabled', False)
    assert runtime.notes.windows[identity] is note
    toggle('notes_enabled', True)
    assert note.todo_input.text()=='unfinished'
    note.todo_input.clear()
    toggle('notes_enabled', False)
    pulse()
    assert not runtime.notes.windows and sip.isdeleted(note)
    toggle('notes_enabled', True)
    assert runtime.notes.windows[identity].editor.toPlainText()=='Keep the note'
    toggle('notes_enabled', False)
    checks.append('Disabled notes release saved editors and retain unsent to-do text')

    from custom_card_data import TEMPLATE, normalize_cards
    cards=normalize_cards([dict(TEMPLATE, id='demo', visible=False)])
    assert save_changes(tray, api, dict(custom_cards=cards, resource_component_locations={'resources':'desktop'}))
    assert service.detached('resources')
    apply_theme(app, False)
    def cards_switches(dialog):
        assert dialog.grab().save(str(output/'switches-dark.png'))
        assert dialog.findChild(QScrollArea).horizontalScrollBar().maximum()==0
        dialog.switches['custom:demo'].click()
        assert runtime.custom_cards.windows and runtime.custom_cards.clock.isActive()
        dialog.switches['card:resources'].click()
        assert not service.detached('resources') and service.signature
        dialog.switches['custom:demo'].click()
        assert not runtime.custom_cards.windows and not runtime.custom_cards.clock.isActive()
        assert not service.signature and cfg['custom_cards']==cards
        assert api.load_config()['resource_hidden_cards']==['resources']
    launch(runtime.show_component_switches, cards_switches)
    assert service.set_options(resource_component_locations={})
    assert not cfg['resource_hidden_cards']
    assert service.set_options(resource_component_locations={'resources':'desktop'})
    assert service.detached('resources') and service.signature
    assert service.set_options(resource_component_locations={})
    assert not service.detached('resources') and not service.signature
    checks.append('Hidden cards can return and detach again. Cards stop timers and release the last shared sampler')

    stage('before')
    keys = ('clock_enabled', 'calendar_enabled', 'panel_enabled', 'spectrum_enabled', 'daily_picture_enabled',
            'resource_enabled', 'resource_runner_enabled', 'resource_taskbar', 'resource_ai_tray',
            'resource_bt_tray', 'flash_enabled', 'watermark_enabled')
    for cycle in range(2):
        for key in keys:toggle(key, True)
        stage('active'+str(cycle))
        windows = [*runtime.time_windows.values(), *runtime.panels.windows.values(), runtime.daily_picture,
                   runtime.spectrum, service.window, service.strip, *runtime.watermarks.windows.values()]
        assert all(w is not None for w in windows) and service.deck and service.runners and service.signature
        toggle('resource_enabled', False)
        assert service.strip and service.signature and not service.window and not service.indicators
        assert service.deck and service.ai_tray
        for key in reversed(keys):
            if key!='resource_enabled':toggle(key, False)
        pulse(1200)
        assert all(sip.isdeleted(w) for w in windows), [type(w).__name__ for w in windows if not sip.isdeleted(w)]
        assert not runtime.time_windows and not runtime.panels.windows and not runtime.watermarks.windows
        assert not service.runners and not service.ai_tray and not service.bluetooth and not service.deck
        assert not service.signature and service.history is None and not service.latest
        assert not runtime.memory_budget.after_disable.isActive()
        stage('off'+str(cycle))
    checks.append('Two enable/disable cycles: native windows destroyed, shared sampling and media released at last use')


def main():
    from run_isolated_test import assert_isolated
    desktop = assert_isolated()
    output = Path(sys.argv[-1])
    start = time.monotonic()
    import dock as api
    from PyQt5.QtCore import QRect
    from PyQt5.QtWidgets import QApplication
    from resource_taskbar import Placement
    from runtime_controller import RuntimeController
    from ui_style import apply_theme, shutdown_ui
    errors=[]
    sys.excepthook=lambda *args: errors.append(''.join(traceback.format_exception(*args)))
    app=QApplication([])
    app.setQuitOnLastWindowClosed(False)
    apply_theme(app, True)
    result={'desktop':desktop, 'checks':[], 'memory_mib':{}}
    runtime=None
    with tempfile.TemporaryDirectory(prefix='dock-switches-') as root:
        api.CONFIG_DIR=root
        api.CONFIG_PATH=str(Path(root)/'config.json')
        api.LOG_PATH=str(Path(root)/'dock.log')
        api.RUN_KEY='Software\\BigFishDockpro_Test_'+desktop
        try:
            existing_profiles(api)
            result['checks'].append('Fresh defaults and 16 existing preference combinations')
            cfg=api.normalize_features(copy.deepcopy(api.DEFAULT_CONFIG))
            cfg.update(items=[], hide_tray=True, screen_corners=False, desktop_auto_sort=True, desktop_icon_mode='both',
                       fullscreen_detection=False, panel_enabled=False, resource_ai=False, resource_music=False,
                       taskbar_mode='glass', taskbar_text_mode='light', resource_task_metrics=['cpu','memory'],
                       resource_task_music=False, resource_traffic=False, resource_taskbar=False,
                       resource_enabled=False, resource_bt_tray=False, resource_ai_tray=False, resource_ai_providers=[])
            dock=api.Dock(cfg,preview=True)
            tray=api.DockTray(dock)
            dock.tray=tray
            runtime=tray.runtime=RuntimeController(dock,tray,api)
            # No Explorer on the test desktop. Supply its geometry and occupied
            # areas only. Placement, visibility and sampler selection stay real.
            bar = dict(rect=QRect(0,740,1366,28),screen='test',hwnd=1,map=(0,0,0,0,1,1))
            def query(place, target, ratio):
                place.accept_probe(target, ratio, dict(ok=True, blocks=[[0,740,350,768],[1100,740,1366,768]]))
            with patch.object(Placement,'bars',return_value=[bar]), patch.object(Placement,'query',query):
                exercise(runtime,app,output,result)
        except Exception:
            errors.append(traceback.format_exc())
        finally:
            if runtime:runtime.close()
            shutdown_ui(app)
    result.update(passed=not errors, elapsed_seconds=round(time.monotonic()-start,2),error='\n'.join(errors[:4]))
    (output/'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    if errors:raise AssertionError(result['error'])


if __name__ == '__main__':
    main()
