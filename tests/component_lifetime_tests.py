"""Focused Windows tests. Launch with tools/run_isolated_test.py --target tests/component_lifetime_tests.py."""
import ctypes as C
from ctypes import wintypes as W
import gc
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / name) for name in ('app', 'tools')]
PYTHON = sys._base_executable  # no extra venv launcher between parent and test helpers
SLEEP = ['-I', '-S', '-c', 'import time; time.sleep(20)']


def abrupt_parent(directory):
    from PyQt5.QtCore import QProcess
    from probe_lifecycle import start, start_native

    probes = [QProcess(), QProcess()]
    for i, process in enumerate(probes):
        assert start(process, PYTHON, SLEEP, graceful=bool(i))
        assert process.waitForStarted(3000)
        assert not start(process, PYTHON, SLEEP, graceful=bool(i))
    options = dict(single_key=('presentmon', 0), creationflags=subprocess.DETACHED_PROCESS,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    native = start_native([PYTHON, *SLEEP], **options)
    assert native and native.poll() is None
    assert start_native([PYTHON, *SLEEP], **options) is None
    # Same executable, launched directly like a user application. It must survive.
    code = ('import sys,time,os\nend=time.monotonic()+20\n'
            'while not os.path.exists(sys.argv[1]) and time.monotonic()<end: time.sleep(.02)')
    control = subprocess.Popen([PYTHON, '-I', '-S', '-c', code, str(directory / 'done')],
                               creationflags=subprocess.CREATE_NO_WINDOW, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    print(json.dumps([int(p.processId()) for p in probes] + [native.pid, control.pid]), flush=True)
    if sys.stdin.readline().strip() == 'exit':
        os._exit(77)  # Intentionally bypass Python finalizers, Qt and normal shutdown.
    raise RuntimeError('Test parent did not receive its stop signal')


def check_abrupt_exit():
    kernel = C.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    kernel.OpenProcess.restype = W.HANDLE
    kernel.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
    kernel.WaitForSingleObject.restype = W.DWORD
    kernel.CloseHandle.argtypes = [W.HANDLE]
    with tempfile.TemporaryDirectory(prefix='Dock-child-test-') as directory:
        command = [sys.executable, __file__, '--abrupt-parent', directory]
        with subprocess.Popen(command, creationflags=subprocess.CREATE_NO_WINDOW,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as parent:
            handles = []
            try:
                pids = json.loads(parent.stdout.readline())
                assert len(set(pids)) == 4
                for pid in pids:
                    handle = kernel.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE only
                    assert handle, C.get_last_error()
                    handles.append(handle)
                    assert kernel.WaitForSingleObject(handle, 0) == 258  # WAIT_TIMEOUT
                parent.stdin.write('exit\n')
                parent.stdin.flush()
                assert parent.wait(timeout=5) == 77
                results = [kernel.WaitForSingleObject(h, 3000) for h in handles[:3]]
                assert results == [0, 0, 0], (pids, results)
                assert kernel.WaitForSingleObject(handles[-1], 0) == 258
            finally:
                parent.stdin.close()
                (Path(directory) / 'done').touch()
                try:
                    if len(handles) == 4:
                        assert kernel.WaitForSingleObject(handles[-1], 3000) == 0
                finally:
                    for handle in handles:
                        kernel.CloseHandle(handle)


def check_deferred_delete(app):
    from PyQt5.QtCore import QCoreApplication, QEvent, QProcess
    from PyQt5 import sip
    from probe_lifecycle import start
    for i in range(60):
        child = QProcess(app)
        before = child.receivers(child.destroyed)
        for _ in range(2):
            assert start(child, PYTHON, ['-I', '-S', '-c', 'pass'])
            assert child.waitForStarted(3000) and child.waitForFinished(3000)
            assert child.exitCode() == 0
            assert child.receivers(child.destroyed) == before
            assert child._dock_child_watch.pid == 0
        child.deleteLater()
        if i % 4 == 0:
            gc.collect()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        assert sip.isdeleted(child)
        app.processEvents()


def check_retry():
    from PyQt5.QtCore import QProcess
    import probe_lifecycle as lifecycle
    command = [PYTHON, '-I', '-S', '-c', 'pass']
    old, new = QProcess(), QProcess()
    opts = dict(graceful=True, single_key=('deck', 'test'))
    assert lifecycle.start(old, PYTHON, SLEEP, **opts)
    assert old.waitForStarted(3000)
    assert not lifecycle.start(new, PYTHON, command[1:], **opts)
    old.kill()
    assert old.waitForFinished(3000)
    assert lifecycle.start(new, PYTHON, command[1:], **opts)
    assert new.waitForFinished(3000) and new.exitCode() == 0
    for _ in range(2):
        child = lifecycle.start_native(command, single_key=('presentmon', 0),
                                       creationflags=subprocess.CREATE_NO_WINDOW)
        assert child and child.wait(timeout=5) == 0
    lifecycle.release_native(child)
    assert not lifecycle._native
    blocked = QProcess()
    with patch('component_process.bind_child', side_effect=OSError('job denied')), \
         patch('component_process.logging.warning') as warning:
        assert lifecycle.start(blocked, PYTHON, SLEEP)
        assert blocked.waitForFinished(3000)
        warning.assert_called_once()
        assert blocked.state() == QProcess.NotRunning and blocked.exitCode() != 0
    with patch('probe_lifecycle.bind_child', side_effect=OSError('job denied')):
        try:
            lifecycle.start_native([PYTHON, *SLEEP], creationflags=subprocess.CREATE_NO_WINDOW)
        except OSError as error:
            assert str(error) == 'job denied'
        else:
            raise AssertionError('Unmanaged native child was accepted')
    assert not lifecycle._native


def check_shutdown():
    from PyQt5.QtCore import QProcess
    import probe_lifecycle as lifecycle
    probe = QProcess()
    assert lifecycle.start(probe, PYTHON, SLEEP) and probe.waitForStarted(3000)
    native = lifecycle.start_native([PYTHON, *SLEEP], creationflags=subprocess.CREATE_NO_WINDOW)
    assert native and native.poll() is None
    try:
        lifecycle.set_ending(True)
        assert not lifecycle.start(QProcess(), PYTHON, SLEEP)
        assert lifecycle.start_native([PYTHON, *SLEEP]) is None
        lifecycle.drain()
        assert probe.state() == QProcess.NotRunning and native.poll() is not None
        assert not lifecycle._native
    finally:
        lifecycle.set_ending(False)
    assert lifecycle.allowed()


def check_trace_recovery():
    import component_traces as traces
    from resource_processes import ProcessRanking
    stale = 'BigFishDockpro-778899-123456789abc'
    live = 'BigFishDockpro-445566-0123456789ab'
    traffic = 'BigFishDockAppTraffic-778899-' + 'b'*32
    sessions = [stale, live, 'OtherApp-778899-123456789abc', stale+'0', 'BigFishDockpro-778899-broken',
                traffic, traffic.replace('778899', '445566'), 'BigFishDockAppTraffic-' + 'b'*32]

    def query(table, capacity, count):
        assert capacity >= len(sessions)
        C.cast(count, C.POINTER(W.DWORD))[0] = len(sessions)
        for i, name in enumerate(sessions):
            props = traces.TraceProperties.from_address(table[i])
            C.memmove(table[i] + props.name_offset, C.create_unicode_buffer(name), (len(name)+1)*2)
        return 0

    with patch.object(C.windll.advapi32, 'QueryAllTracesW', Mock(side_effect=query)), \
         patch.object(traces, 'stop_trace', return_value=0) as stop, \
         patch.object(ProcessRanking, 'snapshot', return_value={os.getpid(): 1, 445566: 1}) as snapshot, \
         patch.dict(os.environ):
        os.environ.pop('FISHDOCK_TEST_DESKTOP', None)
        traces.recover_traces(Mock())
        assert [call.args[0] for call in stop.call_args_list] == [stale, traffic]
        stop.reset_mock()
        snapshot.return_value = {}
        traces.recover_traces(Mock())
        stop.assert_not_called()


def main():
    from run_isolated_test import assert_isolated
    desktop = assert_isolated()
    from PyQt5.QtCore import QCoreApplication
    app = QCoreApplication([])
    output = Path(sys.argv[-1])
    if '--abrupt-parent' in sys.argv:
        abrupt_parent(output)
    assert '--self-test' in sys.argv
    started = time.monotonic()
    check_trace_recovery()
    check_retry()
    check_deferred_delete(app)
    check_shutdown()
    for _ in range(3):
        check_abrupt_exit()
    result = dict(passed=True, desktop=desktop, starts=120, deferred_deletions=60,
                  simulated_crashes=3, helpers_reaped=9, unrelated_survivors=3,
                  dedup_and_retry=True, trace_filter=True, shutdown=True,
                  seconds=round(time.monotonic()-started, 2))
    (output / 'result.json').write_text(json.dumps(result, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
