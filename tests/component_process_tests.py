"""Check the actual executable image and probe protocols in the frozen package."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import Mock


def run(checks):
    if not getattr(sys, 'frozen', False):
        return
    from component_process import command, hosted
    from deck_runtime import installed_runtime
    from resource_deck import deck_program
    from resource_probes import binary
    from shell_appearance import payload_root

    main_image = Path(sys.executable).resolve()
    query = ctypes.WinDLL('kernel32', use_last_error=True).QueryFullProcessImageNameW
    query.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    query.restype = wintypes.BOOL

    def child(args, expected, flags=subprocess.CREATE_NO_WINDOW, input_data=None):
        stdin = subprocess.DEVNULL if input_data is None else subprocess.PIPE
        with subprocess.Popen(args, stdin=stdin, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, creationflags=flags) as process:
            try:
                image = ctypes.create_unicode_buffer(32768)
                size = wintypes.DWORD(len(image))
                # The original process handle remains valid if a probe exits immediately.
                assert query(int(process._handle), 0, image, ctypes.byref(size)), ctypes.get_last_error()
                assert Path(image.value).resolve() == main_image, (image.value, main_image)
                output, error = process.communicate(input_data, timeout=25)
                assert process.returncode == expected, (args[2:], process.returncode, error[-500:])
                return output, error
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)

    output, _ = child(command(binary('DesktopResourceProbe.exe'), ['--peripherals-scan']), 0)
    assert isinstance(json.loads(output), list)
    child(command(binary('DesktopFrameProbe.exe'), ['extra', 'argument']), 1)
    output, error = child(command(binary('PresentMon.exe'), ['--help']), 1, subprocess.DETACHED_PROCESS)
    assert all(word in output + error for word in (b'PresentMon 2.3.1', b'--output_stdout',
                                                   b'--session_name', b'--v1_metrics')), (output[:500], error[:500])
    child(hosted('taskbar', ['--self-test']), 0)
    from taskbar_component import TaskbarController
    backend = TaskbarController(None, None)
    for mode, method_id, method_args in (
        ('normal', 5, (30,)),
        ('clear', 3, (30, 1, 0)),
        ('opaque', 3, (30, 1, 0xff123456)),
        ('acrylic', 3, (30, 0, 0x40123456)),
        ('blur', 4, (30, 0x40123456, 4.0)),
    ):
        color = 0 if mode in ('normal', 'clear') else 0x40123456
        backend.style = (mode, color, 12, mode == 'normal')
        backend.service_call = Mock(return_value=0)
        assert backend.xaml_effect(30)
        first, second = backend.service_call.call_args_list
        assert first.args[0] == method_id and first.args[2:] == method_args
        assert second.args[0] == 6 and second.args[2:] == (30, mode == 'normal')
    child(hosted('shell-appearance', ['--self-test']), 0)
    child(hosted('shell-appearance', [payload_root(), '--attach', str(os.getpid()), 'start']), 22)
    if installed_runtime():
        output, _ = child(command(deck_program(), ['--self-test']), 0)
        assert json.loads(output)['passed']
        with tempfile.TemporaryDirectory(prefix='Dock-bridge-test-') as data:
            output, _ = child(command(deck_program(), [data]), 0, input_data=b'{"op":"quit"}\n')
        assert any(json.loads(line).get('type') == 'ready' for line in output.splitlines())
        checks.append('hosted AI/media bridge preserves its self-tests and uses the Dock executable image')
    checks.append('Windows reports the same executable image for Dock and its resource, ETW, DXGI, taskbar and shell workers')
