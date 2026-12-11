"""Repeated Windows polling and tracking messages must reuse their native types."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


def run(output, checks):
    import fold_options
    import resource_calendar_sync
    import shell_appearance
    import window_activation

    # MINMAXINFO contains five POINTs. Only the fourth is the minimum track size.
    points = (wintypes.POINT * 5)()
    message = wintypes.MSG()
    message.message = 0x24
    message.lParam = ctypes.addressof(points)
    card = SimpleNamespace(model=True, collapsed=True)
    note = SimpleNamespace(collapsed=True)
    message.message = 0x02e0  # WM_DPICHANGED, unrelated to the minimum calculation.
    assert not fold_options.native_minimum(note, ctypes.addressof(message))
    message.message = 0x24
    assert fold_options.native_minimum(note, ctypes.addressof(message))
    payload = b'calendar native lifetime test'
    modules = {module.__name__ for module in (shell_appearance, fold_options, resource_calendar_sync, window_activation)}

    def exercise():
        names = {}
        hosts = shell_appearance.shell_hosts(names)
        assert hosts == {pid: shell_appearance.HOSTS[name] for pid, name in names.items()}
        points[3].x, points[3].y = 70, 60
        assert fold_options.native_minimum(card, ctypes.addressof(message))
        assert (points[3].x, points[3].y) == (1, 1)
        encrypted = resource_calendar_sync.protect(payload, True)
        assert resource_calendar_sync.protect(encrypted, False) == payload

    def pointer_types():
        return {key for key in ctypes._pointer_type_cache if getattr(key, '__module__', None) in modules}

    exercise()
    warm = pointer_types()
    for _ in range(12):
        exercise()
    assert pointer_types() == warm, 'Windows polling retained a new ctypes type after warm-up'
    checks.append('Repeated Shell host scans, collapsed tracking messages and calendar encryption round trips reuse native types.')

    # Simulate Windows foreground locking without flashing a user's real window.
    with patch.object(window_activation.ctypes, 'WinDLL') as load:
        user = load.return_value
        user.IsWindow.return_value = user.IsWindowVisible.return_value = True
        user.IsIconic.return_value = user.SetForegroundWindow.return_value = False
        user.GetLastActivePopup.return_value = 0
        assert window_activation.activate_window(7)
        warm = pointer_types()
        for _ in range(12):
            assert window_activation.activate_window(7)
        assert pointer_types() == warm and user.FlashWindowEx.call_count == 13
        flash = user.FlashWindowEx.call_args.args[0]._obj
        assert (flash.size, flash.hwnd, flash.flags, flash.count, flash.timeout) == (ctypes.sizeof(flash), 7, 3, 3, 0)
    checks.append('Foreground lock keeps the existing window and reuses the native three-flash notification structure.')

    from PyQt5.QtCore import QObject, QProcess
    from taskbar_xaml import XamlTaskbar
    dock = QObject()
    dock.preview = True
    backend = XamlTaskbar(dock, output, lambda _message: None)
    cmd = Path(os.environ['SystemRoot']) / 'System32' / 'cmd.exe'
    process = backend.process
    process.start(str(cmd), ['/d', '/q', '/c', 'echo stdout & echo stderr 1>&2'])
    assert process.waitForStarted(5000) and process.waitForFinished(5000) and process.exitCode() == 0
    assert not process.readAllStandardOutput() and not process.readAllStandardError()
    checks.append('The taskbar worker exits normally without retaining its unused stdout or stderr in the Dock process.')
