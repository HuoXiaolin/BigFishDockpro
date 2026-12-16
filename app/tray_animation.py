"""Submit animation frames without waiting for Explorer in the desktop event loop."""
import ctypes as C
from collections import OrderedDict
from ctypes import wintypes as W
import threading

from PyQt5.QtCore import QSize
from PyQt5.QtWinExtras import QtWin


class _IconData(C.Structure):
    _fields_ = [('size',W.DWORD),('hwnd',W.HWND),('id',W.UINT),('flags',W.UINT),
                ('callback',W.UINT),('icon',W.HICON),('tip',W.WCHAR*128),
                ('state',W.DWORD),('stateMask',W.DWORD),('info',W.WCHAR*256),
                ('version',W.UINT),('title',W.WCHAR*64),('infoFlags',W.DWORD),
                ('guid',C.c_ubyte*16),('balloon',W.HICON)]


_notify = C.WinDLL('shell32').Shell_NotifyIconW
_notify.argtypes = W.DWORD,C.POINTER(_IconData)
_user = C.WinDLL('user32')
_user.DestroyIcon.argtypes = [W.HICON]
_user.GetThreadDesktop.argtypes = [W.DWORD]
_user.GetThreadDesktop.restype = W.HANDLE
_user.SetThreadDesktop.argtypes = [W.HANDLE]


class TrayFrames:
    """Qt owns the tray window, event handling and menu. Only replace its image."""
    def __init__(self,hwnd):
        self.hwnd = hwnd
        self.desktop = _user.GetThreadDesktop(C.windll.kernel32.GetCurrentThreadId())
        self.changed = threading.Condition()
        self.closed = False
        self.pending = None
        self.icons = OrderedDict()
        self.in_use = None
        self.thread = threading.Thread(target=self.run,name='DockTrayFrames',daemon=True)
        self.thread.start()

    def post(self,icon):
        # QPixmap conversion belongs to the GUI thread. Match Qt's tray DPI.
        size = QSize(_user.GetSystemMetrics(49),_user.GetSystemMetrics(50))
        key = icon.cacheKey(), size.width(), size.height()
        with self.changed:
            if self.closed:return False
            handle = self.icons.get(key)
            if handle is None:
                native = QtWin.toHICON(icon.pixmap(icon.actualSize(size)))
                if not native:return False
                handle = self.icons[key] = int(native)
            self.icons.move_to_end(key)
            # Drop superseded frames, never queue up past animation cycles.
            self.pending = handle
            # The longest built-in walk has 48 images. Explorer may still be
            # reading one from the previous animation or monitor DPI.
            if len(self.icons)>48:
                stale=next(k for k,v in self.icons.items() if v!=self.in_use and v!=handle)
                _user.DestroyIcon(self.icons.pop(stale))
            self.changed.notify()
        return True

    def run(self):
        try:
            if not self.desktop or not _user.SetThreadDesktop(self.desktop):return
            # Qt 5 uses id zero for its per-icon message window. NIF_ICON
            # leaves the tooltip, callback, visibility and version untouched.
            data = _IconData(C.sizeof(_IconData),self.hwnd,0,2)
            while True:
                with self.changed:
                    self.changed.wait_for(lambda:self.closed or self.pending is not None)
                    if self.closed:return
                    data.icon=self.in_use=self.pending
                    self.pending=None
                if not _notify(1,C.byref(data)):return  # NIM_MODIFY
                with self.changed:
                    self.in_use=None
        finally:
            self.close()
            # Only the writer can know that the last shell call has returned.
            for handle in self.icons.values():_user.DestroyIcon(handle)
            self.icons.clear()
            self.in_use=None

    def close(self):
        with self.changed:
            self.closed = True
            self.pending = None
            self.changed.notify()
