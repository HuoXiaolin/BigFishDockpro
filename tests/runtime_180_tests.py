"""Local component timing and lifecycle checks on an isolated Windows desktop."""
import json
import os
from pathlib import Path
import statistics
import sys
import tempfile
import time
import traceback
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / name) for name in ('app', 'tests', 'tools')]
from run_isolated_test import assert_isolated
desktop = assert_isolated()

from PyQt5.QtCore import QEvent, QEventLoop, QTimer
from PyQt5.QtWidgets import QApplication
import dock as api
from glass_motion_tests import sample_dock
from runtime_controller import RuntimeController
from ui_style import apply_theme, shutdown_ui


def pulse(ms=1):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec_()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def measure(name, repeat, fn, delay=0):
    series = []
    for i in range(repeat):
        start = time.perf_counter()
        fn(i)
        series.append((time.perf_counter()-start)*1000)
        if delay:
            pulse(delay)
    values = (series[0], statistics.median(series), sorted(series)[int(repeat*.95)], max(series))
    result[name+'_ms'] = {key:round(x,4) for key,x in zip(('first','median','p95','max'),values)}


def exercise(runtime):
    from settings_dialog import HOME, DOCK_QUICK, CAPSULE_QUICK, MONITOR_QUICK
    import dock_contour
    dock, tray, cfg = runtime.dock, runtime.tray, runtime.dock.cfg
    resource = runtime.resources
    pulse(500)
    def show(i):
        tray.show_settings()
        QApplication.processEvents()
    show_start = time.perf_counter()
    show(0)
    result['home_open_ms'] = round((time.perf_counter()-show_start)*1000,2)
    def page(i):
        tray.settings_dialog.tabs.setCurrentIndex((MONITOR_QUICK,CAPSULE_QUICK,DOCK_QUICK,HOME)[i%4])
        QApplication.processEvents()
    measure('quick_page', 16, page, 15)
    tray.settings_dialog.reject()
    pulse(20)
    measure('reopen', 3, lambda i: (show(i), tray.settings_dialog.reject()), 40)
    pulse(100)
    dock.stretch=1.
    dock._recalc(uniform=True)
    cx = dock.rects[1][0]
    def contour(i):
        dock.mouse_smooth = cx + (i%50)-25.
        dock.shape_paths()
    measure('shape_paths', 1200, contour)
    result['native_outline'] = bool(getattr(dock_contour,'outline_kernel',lambda:None)())
    panel = runtime.panels.windows['a']
    resource.fold(False)
    pulse(300)
    resource.fold(True)
    pulse(300)
    store = api._configuration_store()
    import config_store
    atomic = config_store._atomic
    writes = []
    def delayed(path,payload):
        import threading
        writes.append(threading.current_thread() is threading.main_thread())
        time.sleep(.012)
        atomic(path,payload)
    profile = os.environ.get('DOCK_PROFILE')
    if profile:
        import cProfile
        profiler = cProfile.Profile()
        profiler.enable()
    with patch.object(config_store, '_atomic', delayed):
        measure('card', 8, lambda i: panel.change_fold(not panel.collapsed), 42)
        measure('capsule', 8, lambda i: resource.fold(not resource.compact), 42)
        pulse(460)
    if profile:
        profiler.disable()
        import pstats
        with (output/'timings.txt').open('w', encoding='utf8') as report:
            pstats.Stats(profiler,stream=report).strip_dirs().sort_stats('time').print_stats(38)
    result.update(ui_disk_writes=sum(writes), atomic_writes=len(writes))
    assert not panel.collapsed and resource.compact
    assert store.path.exists()
    if os.environ.get('BIGFISH_BASELINE')!='1':
        assert writes and not any(writes), writes
        verify(runtime)
    result['checks'].append('Dock shape, settings, card and capsule folds, including delayed disk writes')


def verify(runtime):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from PyQt5 import sip
    from PyQt5.QtCore import QObject
    from frame_clock import FrameTimer, shared_clock
    from memory_budget import private_resident

    cfg = runtime.dock.cfg
    store = api._configuration_store()
    assert store.writer.sync()
    saved = json.loads(store.path.read_text(encoding='utf-8-sig'))
    assert saved['resource_collapsed'] == cfg['resource_collapsed']
    assert saved['desktop_panels'][0]['collapsed'] == cfg['desktop_panels'][0]['collapsed']
    service = runtime.resources
    cards = {key:SimpleNamespace(refresh=Mock()) for key in ('resources','weather','ai','music')}
    with patch.object(service, 'desktop_cards', cards):
        for key in cards:
            service.data_changed(key)
            for page, card in cards.items():
                assert card.refresh.call_count == int(page == key)
                card.refresh.reset_mock()
    result['checks'].append('Each data source refreshes only its own detached card. Final fold state was saved.')

    def disable():
        previous = service.window
        cfg['resource_enabled'] = False
        service.sync()
        pulse(5)
        assert service.window is None and sip.isdeleted(previous)
        assert service.signature is None and service.history is None and service.job is None

    disable()
    memory = []
    for i in range(12):
        cfg.update(resource_enabled=True, resource_collapsed=bool(i%2))
        service.sync()
        pulse(12)
        assert service.window.isVisible()
        disable()
        memory.append(round(private_resident()/1048576, 2))
    result['cycle_private_mib'] = memory
    result['checks'].append('12 capsule re-creations and shutdowns release windows and sampling demand.')

    clock = shared_clock()
    before = set(clock.active)
    owner = QObject()
    timers = [FrameTimer(owner, 1000/hz) for hz in (60,144,240)]
    counts = [0] * len(timers)
    def tick(index):
        counts[index] += 1
    for index, timer in enumerate(timers):
        timer.timeout.connect(lambda i=index: tick(i))
        timer.start()
    # A late event must skip missed deadlines, never flood clients with catch-up frames.
    skipped = clock.skipped
    time.sleep(.06)
    clock.dispatch()
    assert counts == [1,1,1] and clock.skipped > skipped
    result['missed_deadlines_skipped'] = clock.skipped-skipped
    pulse(120)
    assert min(counts) > 1
    result['clock_callbacks'] = list(counts)
    owner.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert all(sip.isdeleted(timer) and timer.key not in clock.active for timer in timers)
    assert not clock.active or clock.wake.isActive()
    if not before and not clock.active:
        assert not clock.wake.isActive()
    result['checks'].append('60/144/240 Hz deadlines skip overdue frames and release active timers at teardown.')


if __name__ == '__main__':
    output = Path(sys.argv[-1])
    started = time.monotonic()
    errors=[]
    sys.excepthook=lambda *args: errors.append(''.join(traceback.format_exception(*args)))
    app=QApplication([])
    app.setQuitOnLastWindowClosed(False)
    apply_theme(app, True)
    result={'desktop':desktop,'checks':[]}
    runtime=None
    with tempfile.TemporaryDirectory(prefix='dock-timing-') as tmp:
        api.CONFIG_DIR=tmp
        api.CONFIG_PATH=str(Path(tmp)/'config.json')
        api.LOG_PATH=str(Path(tmp)/'dock.log')
        api.RUN_KEY='Software\\BigFishDockpro_Test_'+desktop
        try:
            dock=sample_dock(api)
            cfg=dock.cfg
            cfg.update(hide_tray=True, check_updates_on_start=False, desktop_auto_sort=False, desktop_icon_mode='both',
                       fullscreen_detection=False, taskbar_mode='system', resource_taskbar=False, resource_music=False,
                       resource_enabled=True, resource_collapsed=True, resource_open_page='resources', resource_auto_hide=False,
                       resource_traffic=False, resource_weather=False, resource_mail=False, resource_news=False,
                       resource_bt_tray=False, resource_bluetooth=False, resource_ai=False, resource_ai_tray=False,
                       resource_ai_providers=[], resource_task_music=False, panel_enabled=True, panels_visible=True,
                       panel_auto_hide=False, merged_panels=False, merge_groups=[], desktop_entries=[], display_layout={},
                       desktop_panels=[{'id':'a','name':'应用','geometry':[70,140,420,280]}])
            cfg.update(api.normalize_features(cfg))
            assert api.save_config(cfg)
            tray=api.DockTray(dock)
            dock.tray=tray
            runtime=tray.runtime=RuntimeController(dock,tray,api)
            group=os.environ.get('BIGFISH_CHECK', '')
            if not group:
                exercise(runtime)
            else:
                from batch_import import BatchImporter
                tray.importer = BatchImporter(dock, tray, api.save_config)
                pulse(250)
                checks=result['checks']
                if group=='fold':
                    import folding_tests
                    folding_tests.run(api,runtime,Path(tmp),output,checks)
                elif group=='screens':
                    import screen_layout_tests
                    screen_layout_tests.run(api,runtime,Path(tmp),output,checks)
                elif group=='display':
                    import display_transition_tests
                    display_transition_tests.run(api,runtime,Path(tmp),app,output,checks)
                elif group=='animations':
                    import glass_motion_tests, resource_runner_tests
                    glass_motion_tests.check_dock_motion(api,checks)
                    glass_motion_tests.check_glass_feedback(checks)
                    resource_runner_tests.run(api,runtime,app,output,checks)
                elif group=='hidden':
                    import hidden_resource_tests
                    hidden_resource_tests.run(api,runtime,Path(tmp),output,checks)
                elif group=='sampling':
                    import resource_performance_tests, resource_render_cache_tests
                    resource_performance_tests.run(api,runtime,app,output,checks)
                    resource_render_cache_tests.run(api,runtime,app,output,checks)
                else:
                    raise ValueError(group)
        except Exception:
            errors.append(traceback.format_exc())
        finally:
            if runtime:runtime.close()
            shutdown_ui(app)
    result.update(passed=not errors, elapsed_seconds=round(time.monotonic()-started,2), error='\n'.join(errors[:3]))
    (output/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    if errors:raise AssertionError(result['error'])
