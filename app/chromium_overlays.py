"""Keep floating component pixels above Chromium's transient feedback on Windows."""
import ctypes as C
from ctypes import wintypes as W

from PyQt5.QtCore import QEvent, QObject, QTimer, QRect
from PyQt5.QtGui import QRegion
from PyQt5.QtWidgets import QApplication, QWidget

from window_layers import TOPMOST, chromium_feedback, chromium_window, client_frame, is_topmost, native, restack, window_class


class _CursorInfo(C.Structure):
    _fields_ = [('size',W.DWORD),('flags',W.DWORD),('cursor',W.HANDLE),('point',W.POINT)]


class ChromiumOverlays(QObject):
    def __init__(self, parent, top_windows):
        super().__init__(parent)
        self.top_windows = top_windows
        self.cursor = None
        self.app = QApplication.instance()
        self.app.installEventFilter(self)
        self.resync = QTimer(self)
        self.resync.setSingleShot(True)
        self.resync.timeout.connect(self.sync)
        # Some Windows versions omit the accessibility cursor-name event.
        # Read one handle only while a browser is active underneath top components.
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.check_cursor)
        native().GetCursorInfo.argtypes = [C.POINTER(_CursorInfo)]
        self.sync()

    def sync(self):
        front = native().GetForegroundWindow()
        if chromium_window(window_class(front)) and any(self.top_windows()):
            if not self.timer.isActive():
                self.check_cursor()
                self.timer.start()
        else:
            self.timer.stop()
            self.cursor = None

    def eventFilter(self, widget, event):
        if (event.type() in (QEvent.Show,QEvent.Hide) and isinstance(widget,QWidget) and widget.isWindow()
                and (widget.property('clickThroughKey') or widget.property('desktopLayerKey'))):
            self.resync.start(0)
        return False

    def check_cursor(self):
        info = _CursorInfo(size=C.sizeof(_CursorInfo))
        if native().GetCursorInfo(C.byref(info)):
            shape = info.cursor if info.flags & 1 else None
            self.cursor_changed(shape,(info.point.x,info.point.y))

    def cursor_changed(self, shape, point):
        previous = self.cursor
        self.cursor = shape,point
        if previous is None or shape == previous[0]:
            return
        # Repaint the old and new cursor footprints in the existing backing
        # stores. This is not an input event and cannot wake or unfold anything.
        user = native()
        for window in self.top_windows():
            hwnd = int(window.winId())
            frame = client_frame(hwnd)
            if not frame:continue
            x,y,width,height = frame
            sx,sy = window.width()/width,window.height()/height
            dpi = round(96*window.devicePixelRatioF())
            metrics = getattr(user,'GetSystemMetricsForDpi',None)
            rx = (metrics(13,dpi) if metrics else user.GetSystemMetrics(13)) + 2
            ry = (metrics(14,dpi) if metrics else user.GetSystemMetrics(14)) + 2
            damage = QRegion()
            for px,py in (previous[1],point):
                left,top = int((px-rx-x)*sx)-1,int((py-ry-y)*sy)-1
                rect = QRect(left,top,int(2*rx*sx)+4,int(2*ry*sy)+4).intersected(window.rect())
                if not rect.isEmpty():damage |= QRegion(rect)
            mask = window.mask()
            if not mask.isEmpty():damage &= mask
            if not damage.isEmpty():window.update(damage)

    def feedback_shown(self, hwnd):
        user = native()
        flags = user.GetWindowLongW(hwnd,-20)
        if not flags & 8 or not user.IsWindowVisible(hwnd) or not chromium_feedback(hwnd,window_class(hwnd),flags):
            return False
        windows = {int(w.winId()) for w in self.top_windows()}
        box, bounds = W.RECT(), W.RECT()
        if not windows or not user.GetWindowRect(hwnd,C.byref(box)):return True
        # Read the order before writing it. Move only configured top components
        # below this popup; keep their mutual order, its focus and its owner.
        ordered = []
        current = user.GetWindow(hwnd,2)
        seen = set()
        while windows and current and current not in seen and is_topmost(current):
            seen.add(current)
            if current in windows:
                windows.remove(current)
                if (user.GetWindowRect(current,C.byref(bounds)) and
                        max(box.left,bounds.left)<min(box.right,bounds.right) and
                        max(box.top,bounds.top)<min(box.bottom,bounds.bottom)):
                    ordered.append(current)
            current = user.GetWindow(current,2)
        if ordered:
            previous = user.GetWindow(hwnd,3)
            after = previous if previous and is_topmost(previous) else TOPMOST
            for handle in ordered:
                if restack(handle,after):after = handle
        return True

    def close(self):
        self.app.removeEventFilter(self)
        self.resync.stop()
        self.timer.stop()
        self.cursor = None
