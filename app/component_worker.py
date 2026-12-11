"""Early, headless entry point inside the packaged Dock executable."""
import ctypes as C
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import sys
from uuid import UUID


HRESULT = C.c_long
SEARCH_LOCAL_AND_SYSTEM = 0x100 | 0x800


def checked(status, operation):
    if status < 0:
        raise OSError(f'{operation} failed (0x{status & 0xffffffff:08x})')


def method(interface, index, result, *types):
    table = C.cast(interface, C.POINTER(C.POINTER(C.c_void_p))).contents
    return C.WINFUNCTYPE(result, C.c_void_p, *types)(table[index])


def use_framework(module, arguments):
    """Host the inbox .NET Framework for the existing WinRT/telemetry probe."""
    loader = C.WinDLL('mscoree.dll', winmode=0x800)
    bind = loader.CorBindToRuntimeEx
    bind.argtypes = (
        W.LPCWSTR, W.LPCWSTR, W.DWORD, C.c_void_p, C.c_void_p, C.POINTER(C.c_void_p),
    )
    bind.restype = HRESULT
    clsid = C.create_string_buffer(UUID('90f1a06e-7712-4762-86b5-7a5eba6bdb02').bytes_le)
    iid = C.create_string_buffer(UUID('90f1a06c-7712-4762-86b5-7a5eba6bdb02').bytes_le)
    runtime = C.c_void_p()
    checked(bind('v4.0.30319', 'wks', 0, clsid, iid, C.byref(runtime)), 'Loading .NET Framework')
    try:
        checked(method(runtime, 3, HRESULT)(runtime), 'Starting .NET Framework')
        invoke = method(runtime, 11, HRESULT, W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, C.POINTER(W.DWORD))
        result = W.DWORD()
        checked(invoke(runtime, str(module), 'BluetoothBattery', 'RunHosted',
                       json.dumps(arguments), C.byref(result)), 'Running the resource probe')
        return C.c_int(result.value).value
    finally:
        method(runtime, 2, W.ULONG)(runtime)


class HostParameters(C.Structure):
    _fields_ = [('size', C.c_size_t), ('host_path', W.LPCWSTR), ('dotnet_root', W.LPCWSTR)]


def use_desktop_runtime(module, arguments):
    from deck_runtime import installed_runtime

    runtime = installed_runtime()
    if runtime is None:
        raise OSError('.NET 10 Desktop Runtime is unavailable')
    versions = [folder for folder in (runtime / 'host/fxr').glob('10.0.*')
                if folder.name[5:].isdigit() and (folder / 'hostfxr.dll').is_file()]
    if not versions:
        raise OSError('.NET 10 hostfxr.dll is unavailable')
    hostfxr = C.CDLL(str(max(versions, key=lambda folder: int(folder.name[5:])) / 'hostfxr.dll'),
                   winmode=SEARCH_LOCAL_AND_SYSTEM)
    init = hostfxr.hostfxr_initialize_for_runtime_config
    init.argtypes = W.LPCWSTR, C.POINTER(HostParameters), C.POINTER(C.c_void_p)
    init.restype = C.c_int
    get_delegate = hostfxr.hostfxr_get_runtime_delegate
    get_delegate.argtypes = C.c_void_p, C.c_int, C.POINTER(C.c_void_p)
    get_delegate.restype = C.c_int
    close = hostfxr.hostfxr_close
    close.argtypes = C.c_void_p,
    close.restype = C.c_int
    parameters = HostParameters(C.sizeof(HostParameters), sys.executable, str(runtime))
    context = C.c_void_p()
    config = module.with_suffix('.runtimeconfig.json')
    checked(init(str(config), C.byref(parameters), C.byref(context)), 'Starting .NET Desktop Runtime')
    try:
        address = C.c_void_p()
        # hdt_load_assembly_and_get_function_pointer
        checked(get_delegate(context, 5, C.byref(address)), 'Loading the AI and media host')
    finally:
        close(context)
    load = C.WINFUNCTYPE(C.c_int, W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, C.c_void_p,
                        C.c_void_p, C.POINTER(C.c_void_p))(address.value)
    entry = C.c_void_p()
    # UNMANAGEDCALLERSONLY_METHOD requests the explicitly exported entry point.
    checked(load(str(module), 'Program, BigFishDeckBridge', 'RunHosted', C.c_void_p(-1),
                 None, C.byref(entry)), 'Loading the AI and media component')
    return C.WINFUNCTYPE(C.c_int, W.LPCWSTR)(entry.value)(json.dumps(arguments))


def use_native(module, arguments, *, wide=False):
    library = C.WinDLL(str(module), winmode=SEARCH_LOCAL_AND_SYSTEM)
    entry = library.DockComponentMainW if wide else library.DockComponentMain
    char_pointer = W.LPCWSTR if wide else C.c_char_p
    entry.argtypes = C.c_int, C.POINTER(char_pointer)
    entry.restype = C.c_int
    items = [str(module), *arguments]
    if not wide:
        items = [item.encode('utf-8') for item in items]
    argv = (char_pointer * (len(items) + 1))(*items, None)
    return entry(len(items), argv)


def use_presentmon(module, arguments):
    return use_native(module, arguments, wide=True)


def use_shell_appearance(module, arguments):
    import hashlib

    if arguments == ['--self-test']:
        return use_native(module, arguments, wide=True)
    if len(arguments) != 4 or arguments[1] != '--attach':
        return 2
    directory, _, _, kind = arguments
    engines = {'start': 'BigFishStartStyle.dll', 'notifications': 'BigFishNotificationStyle.dll'}
    if kind not in engines:
        return 2
    name = engines[kind]
    manifest = json.loads(module.with_name('manifest.json').read_text(encoding='utf-8'))
    with (Path(directory) / name).open('rb') as engine:
        if hashlib.file_digest(engine, 'sha256').hexdigest() != manifest['files'][name]:
            raise OSError('The staged shell component does not match the packaged version')
    return use_native(module, arguments, wide=True)


def run(arguments):
    root = Path(sys._MEIPASS)
    role, *parameters = arguments or ['']
    if role == 'taskbar':
        from taskbar_component import run as taskbar_main
        return taskbar_main(parameters)
    modules = {
        'resources': (use_framework, root / 'resource-probe/DesktopResourceProbe.exe'),
        'desktop-frames': (use_native, root / 'resource-probe/DesktopFrameProbe.dll'),
        'presentmon': (use_presentmon, root / 'resource-probe/PresentMon.dll'),
        'deck': (use_desktop_runtime, root / 'deck-bridge/BigFishDeckBridge.dll'),
        'shell-appearance': (use_shell_appearance, root / 'shell-appearance/BigFishShellAppearance.dll'),
    }
    if role not in modules:
        return 2
    start, path = modules[role]
    try:
        return start(path, parameters)
    except OSError as error:
        # Windowed PyInstaller does not attach Python's sys.stderr to Qt's pipe.
        # Emit through its inherited OS handle when the caller supplied one.
        import msvcrt
        kernel = C.WinDLL('kernel32', winmode=0x800)
        kernel.GetStdHandle.argtypes = W.DWORD,
        kernel.GetStdHandle.restype = W.HANDLE
        handle = kernel.GetStdHandle(-12)
        if handle and handle != C.c_void_p(-1).value:
            try:
                fd = msvcrt.open_osfhandle(handle, os.O_WRONLY)
                with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                    stream.write(f'{role}: {error}\n')
            except OSError:
                pass
        return 1
