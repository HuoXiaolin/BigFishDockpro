"""Reclaim unused caches when idle; never page live objects out of the process."""
import ctypes as C
import time
from ctypes import wintypes as W
from PyQt5.QtCore import QTimer,Qt
from PyQt5.QtGui import QCursor,QPixmapCache
from PyQt5.QtWidgets import QApplication


class MemoryCounters(C.Structure):
    _fields_=[('cb',W.DWORD),('faults',W.DWORD)]+[(name,C.c_size_t) for name in
        ('peak_ws','working_set','peak_paged','paged','peak_nonpaged','nonpaged','pagefile','peak_pagefile','private','private_ws','shared_commit')]


class HeapOptimizeInfo(C.Structure):
    _fields_ = [('version', W.DWORD), ('flags', W.DWORD)]


def private_resident():
    kernel=C.windll.kernel32;kernel.GetCurrentProcess.restype=W.HANDLE
    get=C.windll.psapi.GetProcessMemoryInfo;get.argtypes=[W.HANDLE,C.c_void_p,W.DWORD];get.restype=W.BOOL
    value=MemoryCounters();value.cb=C.sizeof(value)
    return value.private_ws if get(kernel.GetCurrentProcess(),C.byref(value),value.cb) else 0


def release_unused_heap():
    # Windows 8.1+: HeapOptimizeResources decommits UNUSED LFH blocks. This is
    # not EmptyWorkingSet/SetProcessWorkingSetSize and does not discard live pages.
    # https://learn.microsoft.com/windows/win32/api/heapapi/nf-heapapi-heapsetinformation
    info=HeapOptimizeInfo(1,0);function=C.windll.kernel32.HeapSetInformation
    function.argtypes=[W.HANDLE,C.c_int,C.c_void_p,C.c_size_t];function.restype=W.BOOL
    return bool(function(None,3,C.byref(info),C.sizeof(info)))


class MemoryBudget:
    def __init__(self,runtime):
        self.runtime=runtime;self.cursor=QCursor.pos();self.last_release=time.monotonic()
        self.timer=QTimer(runtime.dock);self.timer.setInterval(5000);self.timer.timeout.connect(self.check);self.timer.start()
        # Coalesce rapid switches. Let deferred deletes and the clock's release timer
        # finish, without evicting caches used by the other components.
        self.after_disable=QTimer(runtime.dock,singleShot=True,interval=1000)
        self.after_disable.timeout.connect(self.finish)

    def check(self):
        runtime=self.runtime;cursor=QCursor.pos();moved=cursor!=self.cursor;self.cursor=cursor
        from glass_feedback import pointer_busy
        if runtime.closed or moved or runtime.ui_busy() or pointer_busy():return
        if time.monotonic()-self.last_release<60:return
        if runtime.dock.timer.isActive() or any(getattr(w,'_fold_surface',None)
                                                 for w in QApplication.topLevelWidgets()):return
        # Keep live icons and wallpaper hot at moderate pressure.
        amount = private_resident()
        if 44*2**20 <= amount < 80*2**20:
            self.trim_renderers(aggressive=False)
        self.reclaim(trim_caches=amount >= 80*2**20)

    def trim_renderers(self, *, aggressive):
        dock=self.runtime.dock
        cache=getattr(dock, '_shelf_cache', None)
        if cache:
            cache.trim(0 if aggressive or not dock.isVisible() else 512*1024)
        for item in dock.items:
            scaled=item.get('_scaled')
            if scaled:
                for key in list(scaled)[:-1]:
                    scaled.pop(key,None)

    def prepare_settings(self):
        """Drop hidden renderers before allocating a settings window."""
        if self.runtime.closed:
            return
        # Keep live icons, wallpaper and Qt paint caches hot while a dialog
        # opens. The regular idle check handles cache and heap trimming.
        if not self.reclaim(trim_caches=False):self.release_hidden()

    def release_hidden(self):
        runtime = self.runtime
        runtime.panels.release_hidden_windows()
        popup = runtime.dock.extras.popup
        if popup is not None:
            popup.release_idle_resources()
        window = runtime.resources.window
        if window is not None:
            window.release_inactive_views()

    def reclaim(self, *, trim_caches=True):
        runtime=self.runtime
        if runtime.closed or runtime.ui_busy() or QApplication.mouseButtons()!=Qt.NoButton:return False
        self.last_release=time.monotonic()
        self.release_hidden()
        dialog=getattr(runtime.tray,'settings_dialog',None)
        if dialog is not None and not dialog.isVisible() and not getattr(dialog, '_suspended', False):
            dialog.deleteLater();del runtime.tray.settings_dialog
        importer=getattr(runtime.tray,'importer',None)
        if importer and (not importer.dialog or not importer.dialog.isVisible()):importer.release_memory()
        if not trim_caches:return True
        from app_catalog import clear_discovery_cache
        from wallpaper_source import clear_image_caches
        clear_discovery_cache();clear_image_caches();QPixmapCache.clear();runtime.dock.icons.clear()
        self.trim_renderers(aggressive=True)
        # Let deferred widget destruction finish before releasing allocator caches.
        QTimer.singleShot(0,self.finish)
        return True

    def finish(self):
        # A settings window can open while the deferred deletions finish.
        # Returning unused allocator pages is safe with the new window visible.
        if (not self.runtime.closed and QApplication.mouseButtons() == Qt.NoButton
                and QApplication.activePopupWidget() is None):
            release_unused_heap()

    def close(self):
        self.timer.stop()
        self.after_disable.stop()
