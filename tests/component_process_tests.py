"""Check the actual executable image and probe protocols in the frozen package."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def run(checks):
    if not getattr(sys, 'frozen', False):
        return
    from probe_lifecycle import start_native, release_native
    from deck_runtime import installed_runtime
    from resource_deck import deck_program
    from resource_probes import binary
    from shell_appearance import payload_root, verify_payload

    main_image = Path(sys.executable).resolve()
    query = ctypes.WinDLL('kernel32', use_last_error=True).QueryFullProcessImageNameW
    query.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    query.restype = wintypes.BOOL

    def child(program, args, expected, flags=subprocess.CREATE_NO_WINDOW, input_data=None, env=None):
        program = program.resolve()
        assert program.suffix.casefold() == '.exe' and program != main_image, program
        stdin = subprocess.DEVNULL if input_data is None else subprocess.PIPE
        process = start_native([str(program), *args], stdin=stdin, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, creationflags=flags, env=env)
        assert process is not None
        with process:
            try:
                image = ctypes.create_unicode_buffer(32768)
                size = wintypes.DWORD(len(image))
                # The original process handle remains valid if a probe exits immediately.
                assert query(int(process._handle), 0, image, ctypes.byref(size)), ctypes.get_last_error()
                assert Path(image.value).resolve() == program, (image.value, program)
                output, error = process.communicate(input_data, timeout=25)
                assert process.returncode == expected, (program.name, args, process.returncode, error[-500:])
                return output, error
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
                release_native(process)

    output, _ = child(binary('DesktopResourceProbe.exe'), ['--peripherals-scan'], 0)
    assert isinstance(json.loads(output), list)
    child(binary('DesktopFrameProbe.exe'), ['extra', 'argument'], 1)
    output, error = child(binary('PresentMon.exe'), ['--help'], 1, subprocess.DETACHED_PROCESS)
    assert all(word in output + error for word in (b'PresentMon 2.3.1', b'--output_stdout',
                                                   b'--session_name', b'--v1_metrics')), (output[:500], error[:500])
    verify_payload(payload_root())
    child(payload_root()/'BigFishShellAppearance.exe', ['--self-test'], 0)
    checks.append('Verified resource, DXGI, PresentMon and shell EXE paths from Windows process handles.')
    bridge = deck_program()
    assert bridge.is_file() and bridge.name == 'BigFishDeckBridge.exe'
    runtime = installed_runtime()
    if runtime:
        env = dict(os.environ, DOTNET_ROOT_X64=str(runtime), DOTNET_ROOT=str(runtime), DOTNET_DISABLE_GUI_ERRORS='1')
        output, _ = child(bridge, ['--self-test'], 0, env=env)
        assert json.loads(output)['passed']
        with tempfile.TemporaryDirectory(prefix='Dock-bridge-test-') as data:
            output, _ = child(bridge, [data], 0, input_data=b'{"op":"quit"}\n', env=env)
        assert any(json.loads(line).get('type') == 'ready' for line in output.splitlines())
        checks.append('Verified BigFishDeckBridge.exe path and ready/quit protocol.')
    # Never run a taskbar controller in a test session. The installer supplies
    # the optional payload separately, whereas the portable app embeds it.
    from taskbar_appearance import backend_ready
    from taskbar_xaml import XamlTaskbar
    backend = Path(sys._MEIPASS) / 'taskbar-payload/backend'
    if backend.exists():
        assert backend_ready(backend)
        taskbar = XamlTaskbar(None, backend, checks.append)
        assert Path(taskbar.process.program()) == backend / 'TranslucentTB.exe'
        assert not taskbar.process.arguments()
        taskbar.close()
        checks.append('Verified portable taskbar files and TranslucentTB.exe launch path without changing Explorer.')
