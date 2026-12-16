"""Observe physical middle clicks on Explorer's desktop without blocking input."""
import ctypes
from ctypes import wintypes as W
import logging
from threading import Event, Thread

from PyQt5.QtCore import QObject, Qt, pyqtSignal


WM_INPUT = 0x00FF
RID_INPUT = 0x10000003
RIDEV_INPUTSINK = 0x100
RIDEV_REMOVE = 1
RI_MOUSE_MIDDLE_BUTTON_DOWN = 0x10


class _Device(ctypes.Structure):
    _fields_ = [('page', W.USHORT), ('usage', W.USHORT), ('flags', W.DWORD), ('target', W.HWND)]


class _Header(ctypes.Structure):
    _fields_ = [('kind', W.DWORD), ('size', W.DWORD), ('device', W.HANDLE), ('param', W.WPARAM)]


class _RawMouse(ctypes.Structure):
    _fields_ = [('header', _Header), ('flags', W.USHORT), ('reserved', W.USHORT),
                ('buttons', W.USHORT), ('data', W.USHORT), ('rawButtons', W.DWORD),
                ('x', W.LONG), ('y', W.LONG), ('extra', W.DWORD)]


def _user32():
    user = ctypes.WinDLL('user32', use_last_error=True)
    user.CreateWindowExW.argtypes = [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_int, ctypes.c_int, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID]
    user.CreateWindowExW.restype = W.HWND
    user.DestroyWindow.argtypes = [W.HWND]
    user.GetRegisteredRawInputDevices.argtypes = [ctypes.POINTER(_Device), ctypes.POINTER(W.UINT), W.UINT]
    user.RegisterRawInputDevices.argtypes = [ctypes.POINTER(_Device), W.UINT, W.UINT]
    user.GetMessageW.argtypes = [ctypes.POINTER(W.MSG), W.HWND, W.UINT, W.UINT]
    user.PostMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
    user.DefWindowProcW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
    user.DefWindowProcW.restype = W.LPARAM
    user.GetRawInputData.argtypes = [W.HANDLE, W.UINT, W.LPVOID, ctypes.POINTER(W.UINT), W.UINT]
    user.WindowFromPoint.argtypes = [W.POINT]
    user.WindowFromPoint.restype = W.HWND
    user.GetAncestor.argtypes = [W.HWND, W.UINT]
    user.GetAncestor.restype = W.HWND
    user.GetClassNameW.argtypes = [W.HWND, W.LPWSTR, ctypes.c_int]
    user.GetShellWindow.restype = W.HWND
    user.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
    return user


def _mouse_target(user):
    # A raw-input registration belongs to the process, not the thread.
    count = W.UINT()
    size = ctypes.sizeof(_Device)
    if user.GetRegisteredRawInputDevices(None, ctypes.byref(count), size) == -1:
        raise ctypes.WinError(ctypes.get_last_error())
    if count.value:
        devices = (_Device * count.value)()
        n = user.GetRegisteredRawInputDevices(devices, ctypes.byref(count), size)
        if n == -1:
            raise ctypes.WinError(ctypes.get_last_error())
        for device in devices[:n]:
            if device.page == 1 and device.usage == 2:
                return device.target or 0
    return None


def _on_desktop(user, point):
    def name(hwnd):
        text = ctypes.create_unicode_buffer(128)
        user.GetClassNameW(hwnd, text, len(text))
        return text.value

    def process(hwnd):
        pid = W.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value

    hwnd = user.WindowFromPoint(point)
    if not hwnd or name(hwnd) not in ('Progman', 'WorkerW', 'SHELLDLL_DefView', 'SysListView32'):
        return False
    root = user.GetAncestor(hwnd, 2)
    if not root or name(root) not in ('Progman', 'WorkerW'):
        return False
    shell = user.GetShellWindow()
    pid = process(root)
    return bool(shell and pid and pid == process(shell))


class _MiddleInput(Thread):
    """A message-only window. Windows never waits for us before delivering a move."""
    def __init__(self, notify):
        super().__init__(name='DesktopMiddleButton', daemon=True)
        self.notify = notify
        self.stopping = Event()
        self.user = _user32()
        self.hwnd = None

    def stop(self):
        self.stopping.set()
        hwnd = self.hwnd
        if hwnd:
            self.user.PostMessageW(hwnd, 0, 0, 0)  # Wake GetMessage, even if the mouse is idle.
        self.join(.35)

    def run(self):
        user = self.user
        registered = False
        try:
            if self.stopping.is_set():
                return
            if _mouse_target(user) is not None:
                logging.warning('Desktop middle button unavailable: mouse input already registered')
                return
            hwnd = self.hwnd = user.CreateWindowExW(0, 'STATIC', None, 0, 0, 0, 0, 0, -3, None, None, None)
            if not hwnd:
                raise ctypes.WinError(ctypes.get_last_error())
            device = _Device(1, 2, RIDEV_INPUTSINK, hwnd)
            if not user.RegisterRawInputDevices(ctypes.byref(device), 1, ctypes.sizeof(device)):
                raise ctypes.WinError(ctypes.get_last_error())
            registered = True
            msg, raw = W.MSG(), _RawMouse()
            size = W.UINT()
            capacity, header = ctypes.sizeof(raw), ctypes.sizeof(_Header)
            while not self.stopping.is_set():
                result = user.GetMessageW(ctypes.byref(msg), hwnd, 0, 0)
                if result < 0:
                    raise ctypes.WinError(ctypes.get_last_error())
                if not result or self.stopping.is_set():
                    break
                if msg.message == WM_INPUT:
                    size.value = capacity
                    n = user.GetRawInputData(msg.lParam, RID_INPUT, ctypes.byref(raw), ctypes.byref(size), header)
                    if (n == capacity and raw.header.kind == 0 and raw.header.device
                            and raw.buttons & RI_MOUSE_MIDDLE_BUTTON_DOWN and _on_desktop(user, msg.pt)):
                        self.notify(self)
                user.DefWindowProcW(hwnd, msg.message, msg.wParam, msg.lParam)
        except OSError:
            logging.exception('Desktop middle-button input failed')
        finally:
            hwnd, self.hwnd = self.hwnd, None
            try:
                if registered and _mouse_target(user) == hwnd:
                    remove = _Device(1, 2, RIDEV_REMOVE, None)
                    if not user.RegisterRawInputDevices(ctypes.byref(remove), 1, ctypes.sizeof(remove)):
                        logging.warning('Could not release desktop mouse registration')
            except OSError:
                logging.exception('Could not check desktop mouse registration')
            finally:
                if hwnd:
                    user.DestroyWindow(hwnd)


class DesktopMiddleShortcut(QObject):
    triggered = pyqtSignal()
    pending = pyqtSignal(object)

    def __init__(self, parent=None, disabled=False):
        super().__init__(parent)
        self.disabled = disabled
        self.worker = None
        self.pending.connect(self.dispatch, Qt.QueuedConnection)
        self.destroyed.connect(lambda: self.close())

    def dispatch(self, source):
        if source is self.worker:
            self.triggered.emit()

    def set_enabled(self, enabled):
        if self.disabled or not enabled:
            self.close()
        elif self.worker is None or not self.worker.is_alive():
            self.worker = _MiddleInput(self.pending.emit)
            self.worker.start()

    def close(self):
        worker, self.worker = self.worker, None
        if worker is not None:
            worker.stop()
