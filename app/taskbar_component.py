"""Headless taskbar controller for the bundled ExplorerTAP and ExplorerHooks."""
import ctypes as C
from ctypes import wintypes as W
import hashlib
import json
import os
from pathlib import Path
from uuid import UUID

from component_worker import HRESULT, SEARCH_LOCAL_AND_SYSTEM, method
from taskbar_appearance import AccentPolicy, CompositionData
from taskbar_xaml import (CONTROL_CLASS, OWNER_PROPERTY, READY_PROPERTY, explorer_taskbar_library,
                         program_path, shell_snapshot, user32, window_pid)


MUTEX = '344635E9-9AE4-4E60-B128-D53E25AB70A7'
APPEARANCE_IID = UUID('5bcf9150-c28a-4ef2-913c-4c3ea2f5ead0').bytes_le
TAP_DIGEST = '1b7ed49e36d544fe5a9a2f2b6bbe810c9e08ec6f4cf90a8d0fca0726f3939019'
HOOK_DIGEST = '5ab9ca00b41a0676c94430c43a5de106acef2ade5c42e6c2ee45912de7a718d6'
WM_TIMER = 0x0113
WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
WM_DWMCOMPOSITIONCHANGED = 0x031A
WM_QUERYENDSESSION = 0x0011
WM_ENDSESSION = 0x0016
WNDPROC = C.WINFUNCTYPE(C.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM)


class WindowClass(C.Structure):
    _fields_ = [
        ('style', W.UINT), ('proc', WNDPROC), ('class_extra', C.c_int), ('window_extra', C.c_int),
        ('instance', W.HINSTANCE), ('icon', W.HICON), ('cursor', W.HANDLE), ('background', W.HBRUSH),
        ('menu', W.LPCWSTR), ('name', W.LPCWSTR),
    ]


class ExplorerRestartRequired(OSError):
    pass


def library(directory, name, digest):
    path = directory / name
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
            raise OSError(f'Invalid taskbar library {name}')
    return C.WinDLL(str(path), winmode=SEARCH_LOCAL_AND_SYSTEM)


def appearance(path):
    with path.open('rb') as stream:
        data = stream.read(65537)
    if len(data) > 65536:
        raise ValueError('Oversized taskbar configuration')
    style = json.loads(data)['desktop_appearance']
    mode = style['accent']
    if mode not in ('normal', 'clear', 'opaque', 'acrylic', 'blur'):
        raise ValueError('Unsupported taskbar appearance')
    color = style['color']
    if len(color) != 9 or color[0] != '#':
        raise ValueError('Invalid taskbar color')
    red, green, blue, alpha = bytes.fromhex(color[1:])
    abgr = red | (green << 8) | (blue << 16) | (alpha << 24)
    return mode, abgr, min(50, max(0, int(style['blur_radius']))), bool(style['show_line'])


class TaskbarController:
    def __init__(self, folder, owner):
        self.folder = folder
        self.owner = owner
        self.user = user32()
        self.kernel = C.WinDLL('kernel32.dll', use_last_error=True, winmode=0x800)
        self.ole = C.OleDLL('ole32.dll', winmode=0x800)
        self.gdi = C.WinDLL('gdi32.dll', winmode=0x800)
        self.api()
        self.service = C.c_void_p()
        self.hooks = {}
        self.shell = None
        self.style = None
        self.stamp = None
        self.bar_windows = set()
        self.mixed = False
        self.rebind = self.changed = True
        self.failures = self.exit_code = 0
        self.tap = self.hook_library = None
        self.control = None
        self.created = self.user.RegisterWindowMessageW('TaskbarCreated')
        self.refresh_message = self.user.RegisterWindowMessageW('TTBHook_RequestAttributeRefresh')
        self.proc = WNDPROC(self.message)

    def api(self):
        user, kernel = self.user, self.kernel
        user.RegisterClassW.argtypes = C.POINTER(WindowClass),
        user.RegisterClassW.restype = W.ATOM
        user.UnregisterClassW.argtypes = W.LPCWSTR, W.HINSTANCE
        user.CreateWindowExW.argtypes = (W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD,
                                        C.c_int, C.c_int, C.c_int, C.c_int, W.HWND,
                                        W.HMENU, W.HINSTANCE, C.c_void_p)
        user.CreateWindowExW.restype = W.HWND
        user.DefWindowProcW.argtypes = W.HWND, W.UINT, W.WPARAM, W.LPARAM
        user.DefWindowProcW.restype = C.c_ssize_t
        user.GetMessageW.argtypes = C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT
        user.DispatchMessageW.argtypes = C.POINTER(W.MSG),
        user.DispatchMessageW.restype = C.c_ssize_t
        user.SetTimer.argtypes = W.HWND, C.c_size_t, W.UINT, C.c_void_p
        user.SetTimer.restype = C.c_size_t
        user.SetPropW.argtypes = W.HWND, W.LPCWSTR, W.HANDLE
        user.RemovePropW.argtypes = W.HWND, W.LPCWSTR
        user.RemovePropW.restype = W.HANDLE
        user.DestroyWindow.argtypes = W.HWND,
        user.UnhookWindowsHookEx.argtypes = W.HANDLE,
        user.ShowWindow.argtypes = W.HWND, C.c_int
        user.GetClientRect.argtypes = W.HWND, C.POINTER(W.RECT)
        user.GetDpiForWindow.argtypes = W.HWND,
        user.GetDpiForWindow.restype = W.UINT
        user.SetWindowRgn.argtypes = W.HWND, W.HANDLE, W.BOOL
        user.SetWindowCompositionAttribute.argtypes = W.HWND, C.POINTER(CompositionData)
        kernel.GetModuleHandleW.argtypes = W.LPCWSTR,
        kernel.GetModuleHandleW.restype = W.HINSTANCE
        kernel.CreateMutexW.argtypes = C.c_void_p, W.BOOL, W.LPCWSTR
        kernel.CreateMutexW.restype = W.HANDLE
        kernel.OpenProcess.argtypes = W.DWORD, W.BOOL, W.DWORD
        kernel.OpenProcess.restype = W.HANDLE
        kernel.WaitForSingleObject.argtypes = W.HANDLE, W.DWORD
        kernel.WaitForSingleObject.restype = W.DWORD
        kernel.CloseHandle.argtypes = W.HANDLE,
        self.gdi.CreateRectRgnIndirect.argtypes = C.POINTER(W.RECT),
        self.gdi.CreateRectRgnIndirect.restype = W.HANDLE
        self.gdi.DeleteObject.argtypes = W.HANDLE,

    def taskbars(self, primary, pid):
        result = {primary}
        after = None
        while after := self.user.FindWindowExW(None, after, 'Shell_SecondaryTrayWnd', None):
            if window_pid(self.user, after) == pid:
                result.add(after)
        return result

    def tap_connect(self, primary):
        if self.tap is None:
            self.tap = library(self.folder, 'ExplorerTAP.dll', TAP_DIGEST)
        inject = self.tap.InjectExplorerTAP
        inject.argtypes = W.HWND, C.c_void_p, C.POINTER(C.c_void_p)
        inject.restype = HRESULT
        guid = C.create_string_buffer(APPEARANCE_IID)
        status = inject(primary, guid, C.byref(self.service))
        if status & 0xffffffff == 0x80070666:  # HRESULT_FROM_WIN32(ERROR_PRODUCT_VERSION)
            raise ExplorerRestartRequired('Explorer still uses another version of the taskbar component')
        if status < 0 or not self.service:
            raise OSError('Cannot connect to the Explorer taskbar service')
        if self.service_call(8, (W.DWORD,), os.getpid()) < 0:
            raise OSError('Cannot register restoration of the taskbar appearance')

    def service_call(self, index, types=(), *values):
        return method(self.service, index, HRESULT, *types)(self.service, *values)

    def legacy_hook(self, window):
        if self.hook_library is None:
            self.hook_library = library(self.folder, 'ExplorerHooks.dll', HOOK_DIGEST)
        inject = self.hook_library.InjectExplorerHook
        inject.argtypes = W.HWND,
        inject.restype = W.HANDLE
        if handle := inject(window):
            self.hooks[window] = handle

    def legacy_effect(self, window):
        mode, color, _, line = self.style
        if self.mixed:
            self.legacy_line(window, line)
        if mode == 'normal':
            self.user.PostMessageW(window, WM_DWMCOMPOSITIONCHANGED, 1, 0)
            return True
        state = {'clear': 2, 'opaque': 1, 'acrylic': 4, 'blur': 3}[mode]
        if state == 4 and color >> 24 == 0:
            color |= 1 << 24
        policy = AccentPolicy(state, 0 if state == 4 else 2, color, 0)
        spec = CompositionData(19, C.addressof(policy), C.sizeof(policy))
        return bool(self.user.SetWindowCompositionAttribute(window, C.byref(spec)))

    def legacy_line(self, window, visible):
        # Early Windows 11 builds use both composition attributes and an inner XAML island.
        child = self.user.FindWindowExW(window, None, 'WorkerW', None)
        if child:
            self.user.ShowWindow(child, 8 if visible else 0)
            return
        island = self.user.FindWindowExW(window, None, 'Windows.UI.Composition.DesktopWindowContentBridge',
                                         'DesktopWindowXamlSource')
        if not island:
            return
        if not visible:
            self.user.SetWindowRgn(island, None, True)
            return
        rect = W.RECT()
        if self.user.GetClientRect(island, C.byref(rect)):
            rect.top += (self.user.GetDpiForWindow(island) + 48) // 96
            region = self.gdi.CreateRectRgnIndirect(C.byref(rect))
            if region and not self.user.SetWindowRgn(island, region, True):
                self.gdi.DeleteObject(region)

    def xaml_effect(self, window):
        mode, color, radius, line = self.style
        if mode == 'normal':
            result = self.service_call(5, (W.HWND,), window)
        elif mode == 'blur':
            result = self.service_call(4, (W.HWND, W.UINT, C.c_float), window, color, radius / 3)
        else:
            if mode == 'opaque':
                color |= 0xff000000
            result = self.service_call(3, (W.HWND, C.c_int, W.UINT), window, int(mode != 'acrylic'), color)
        border = self.service_call(6, (W.HWND, W.BOOL), window, line)
        return result >= 0 and border >= 0

    def disconnect(self, restore):
        for handle in self.hooks.values():
            self.user.UnhookWindowsHookEx(handle)
        self.hooks.clear()
        if self.service:
            if restore:
                self.service_call(7)
            method(self.service, 2, W.ULONG)(self.service)
            self.service = C.c_void_p()
        elif restore and self.style and self.style[0] != 'normal' and self.shell:
            for window in self.bar_windows:
                if window_pid(self.user, window) == self.shell[1]:
                    if self.mixed:
                        self.legacy_line(window, True)
                    self.user.PostMessageW(window, WM_DWMCOMPOSITIONCHANGED, 1, 0)
        self.bar_windows.clear()
        self.shell = None

    def refresh(self):
        current = shell_snapshot()
        if current is None:
            self.rebind = self.changed = True
            self.user.RemovePropW(self.control, READY_PROPERTY)
            return
        primary, pid, islands = current
        bars = self.taskbars(primary, pid)
        path = self.folder / 'settings.json'
        stamp = path.stat().st_mtime_ns
        if not self.changed and current == self.shell and bars == self.bar_windows and stamp == self.stamp:
            return
        if program_path(pid) != Path(os.environ['SystemRoot']) / 'explorer.exe':
            return
        style = appearance(path)
        if self.rebind or self.shell != current or bars != self.bar_windows:
            if not islands and explorer_taskbar_library(pid, 'taskbar.dll'):
                # An Explorer restart can expose the taskbar HWND before its visual tree.
                self.user.RemovePropW(self.control, READY_PROPERTY)
                return
            self.disconnect(restore=False)
            self.mixed = len(islands) == 2
            if len(islands) == 1:
                try:
                    self.tap_connect(primary)
                except OSError:
                    self.disconnect(restore=False)
                    raise
            else:
                for window in bars:
                    self.legacy_hook(window)
            self.shell, self.bar_windows = current, bars
        self.style, self.stamp, self.rebind, self.changed = style, stamp, False, False
        apply = self.xaml_effect if self.service else self.legacy_effect
        results = [apply(window) for window in bars]
        if all(results):
            self.user.SetPropW(self.control, READY_PROPERTY, 1)
        else:
            self.user.RemovePropW(self.control, READY_PROPERTY)
            self.changed = True

    def message(self, hwnd, message, wparam, lparam):
        if message == WM_TIMER:
            if self.kernel.WaitForSingleObject(self.owner, 0) != 0x102:
                self.user.DestroyWindow(hwnd)
            else:
                try:
                    self.refresh()
                    self.failures = 0
                except ExplorerRestartRequired:
                    self.exit_code = 1  # The controller pauses recovery for the existing protective exit.
                    self.user.DestroyWindow(hwnd)
                except (OSError, ValueError, KeyError, TypeError):
                    self.user.RemovePropW(hwnd, READY_PROPERTY)
                    self.failures += 1
                    if self.failures == 3:
                        self.exit_code = 2
                        self.user.DestroyWindow(hwnd)
            return 0
        if message == self.created or message == 0x007E:
            self.rebind = self.changed = True
            return 0
        if message in (0x001A, WM_DWMCOMPOSITIONCHANGED):
            self.changed = True
            return 0
        if message == self.refresh_message and lparam in self.bar_windows and not self.service and self.style:
            return int(self.style[0] != 'normal' and self.legacy_effect(lparam))
        if message == WM_QUERYENDSESSION:
            return 1
        if message == WM_CLOSE or (message == WM_ENDSESSION and wparam):
            self.user.DestroyWindow(hwnd)
            return 0
        if message == WM_DESTROY:
            self.user.PostQuitMessage(0)
            return 0
        return self.user.DefWindowProcW(hwnd, message, wparam, lparam)

    def run(self, *, self_test=False):
        instance = self.kernel.GetModuleHandleW(None)
        window_class = WindowClass(proc=self.proc, instance=instance, name=CONTROL_CLASS)
        if not self.user.RegisterClassW(C.byref(window_class)):
            return 2
        try:
            self.control = self.user.CreateWindowExW(0x80, CONTROL_CLASS, CONTROL_CLASS, 0x80000000,
                                                     0, 0, 0, 0, None, None, instance, None)
            if not self.control:
                return 2
            self.user.SetPropW(self.control, OWNER_PROPERTY, 1)
            if self_test:
                self.user.PostMessageW(self.control, WM_CLOSE, 0, 0)
            elif not self.user.SetTimer(self.control, 1, 1100, None):
                return 2
            message = W.MSG()
            while (code := self.user.GetMessageW(C.byref(message), None, 0, 0)) > 0:
                self.user.DispatchMessageW(C.byref(message))
            return self.exit_code if code == 0 else 2
        finally:
            self.disconnect(restore=True)
            if self.control:
                self.user.DestroyWindow(self.control)
            self.user.UnregisterClassW(CONTROL_CLASS, instance)


def run(arguments):
    if arguments == ['--self-test']:
        from run_isolated_test import assert_isolated
        assert_isolated()
        return TaskbarController(None, None).run(self_test=True)
    if len(arguments) != 1 or not arguments[0].isdecimal():
        return 2
    from taskbar_appearance import BACKEND_VERSION
    folder = Path(os.environ['LOCALAPPDATA']) / 'BigFishDock/TaskbarBackend' / BACKEND_VERSION
    controller = TaskbarController(folder, None)
    owner = controller.kernel.OpenProcess(0x100000, False, int(arguments[0]))
    if not owner:
        return 2
    controller.owner = owner
    try:
        # Match the existing backend's single-instance contract.
        C.set_last_error(0)
        mutex = controller.kernel.CreateMutexW(None, False, MUTEX)
        already_exists = C.get_last_error() == 183
        if not mutex:
            return 2
        try:
            if already_exists:
                return 0
            controller.ole.CoInitializeEx(None, 2)
            try:
                return controller.run()
            finally:
                controller.ole.CoUninitialize()
        finally:
            controller.kernel.CloseHandle(mutex)
    finally:
        controller.kernel.CloseHandle(owner)
