"""Own Dock's probes across startup, normal shutdown and abnormal exit."""
import subprocess
import sys
import threading
import time
import weakref

from PyQt5 import sip
from PyQt5.QtCore import QProcess
from component_job import bind_child
from component_process import register_probe, unregister_probe, watch_probe

_ending = False
_processes = weakref.WeakSet()
_graceful = weakref.WeakSet()
_qt_slots = weakref.WeakValueDictionary()
_native = {}
_native_lock = threading.Lock()


def system_ending():
    if sys.platform != 'win32':
        return False
    import ctypes
    return bool(ctypes.windll.user32.GetSystemMetrics(0x2000))  # SM_SHUTTINGDOWN


def allowed():
    return not _ending and not system_ending()


def set_ending(value):
    global _ending
    with _native_lock:
        _ending = bool(value)
        if not _ending:
            return
        for process in _native:
            try:
                if process.poll() is None:
                    process.kill()
            except OSError:
                pass
    # The Deck bridge and traffic logger use their pipes to close cleanly.
    # Do not wait during WM_QUERYENDSESSION.
    for process in tuple(_processes):
        try:
            if process.state() != QProcess.NotRunning:
                process.kill()
        except RuntimeError:  # Qt may have deleted the wrapper during teardown.
            _processes.discard(process)


def start(process, program, arguments, *, graceful=False, single_key=None):
    if not allowed() or process.state() != QProcess.NotRunning:
        return False
    if single_key is not None:
        previous = _qt_slots.get(single_key)
        if previous is not None and not sip.isdeleted(previous) and previous.state() != QProcess.NotRunning:
            return False
        _qt_slots[single_key] = process
    (_graceful if graceful else _processes).add(process)
    watch_probe(process)
    process.start(str(program), arguments)
    return True


def start_native(arguments, *, single_key=None, **options):
    """Register a bundled probe before shutdown can proceed."""
    with _native_lock:
        if not allowed():
            return None
        for previous, key in tuple(_native.items()):
            if previous.poll() is not None:
                unregister_probe(previous.pid)
                del _native[previous]
            elif single_key is not None and key == single_key:
                return None
        process = subprocess.Popen(arguments, **options)
        try:
            if sys.platform == 'win32' and process.poll() is None:
                bind_child(process.pid, process._handle)
        except OSError:
            if process.poll() is None:
                with process:
                    process.kill()
                raise
        register_probe(process.pid, arguments[0], arguments[1:])
        _native[process] = single_key
        return process


def release_native(process):
    with _native_lock:
        if process in _native and process.poll() is not None:
            unregister_probe(process.pid)
            del _native[process]


def drain():
    """Reap our bundled helpers before the onefile parent deletes the runtime."""
    qt_processes = tuple(_processes) + tuple(_graceful)
    with _native_lock:
        native = tuple(_native)

    def wait_until(deadline):
        for process in qt_processes:
            try:
                if process.state() != QProcess.NotRunning:
                    process.waitForFinished(max(0, int((deadline - time.monotonic()) * 1000)))
            except RuntimeError:
                pass  # A finished Qt process may already have been deleted.
        for process in native:
            try:
                process.wait(timeout=max(0., deadline - time.monotonic()))
            except (OSError, subprocess.TimeoutExpired):
                pass

    wait_until(time.monotonic() + .25)
    for process in qt_processes:
        try:
            if process.state() != QProcess.NotRunning:
                process.kill()
        except RuntimeError:
            pass
    wait_until(time.monotonic() + .20)
    for process in native:
        release_native(process)
