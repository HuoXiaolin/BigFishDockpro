"""Deadline scheduler for animations owned by the Qt UI thread."""
from math import floor
from time import perf_counter
from weakref import ref

from PyQt5 import sip
from PyQt5.QtCore import QObject, QCoreApplication, QTimer, Qt, pyqtSignal, pyqtSlot


def shared_clock():
    app = QCoreApplication.instance()
    clock = getattr(app, '_dock_clock', None)
    if clock is None:
        app._dock_clock = clock = FrameClock(app)
    return clock


class FrameClock(QObject):
    """One precise wake for all displays. No timer while every client is idle."""
    def __init__(self, app):
        super().__init__(app)
        self.wake = QTimer(self, singleShot=True)
        self.wake.setTimerType(Qt.PreciseTimer)
        self.wake.timeout.connect(self.dispatch)
        self.active = {}
        self.dispatching = False
        self.next_due = None
        self.wakes = self.callbacks = self.skipped = 0

    def cancel(self, key):
        if self.active.pop(key, None) is not None and not sip.isdeleted(self) and not sip.isdeleted(self.wake):
            self.arm()

    def arm(self):
        if self.dispatching:
            return
        if not self.active:
            self.next_due = None
            self.wake.stop()
            return
        due = min(entry[0] for entry in self.active.values())
        if self.next_due == due and self.wake.isActive():
            return
        self.next_due = due
        self.wake.start(min(2147483647, max(1, round((due-perf_counter())*1000))))

    def dispatch(self):
        self.next_due = None
        self.wakes += 1
        self.dispatching = True
        try:
            # A slot can stop, restart or delete another window during a tick.
            for key, entry in tuple(self.active.items()):
                due, target = entry
                now = perf_counter()
                if due > now + .0005 or self.active.get(key) is not entry:
                    continue
                timer = target()
                if timer is None or sip.isdeleted(timer):
                    del self.active[key]
                    continue
                if timer.single:
                    del self.active[key]
                else:
                    missed = max(0, floor((now-due)/timer.period))
                    self.skipped += missed
                    self.active[key] = (due + timer.period*(missed+1), target)
                self.callbacks += 1
                timer.timeout.emit()
        finally:
            self.dispatching = False
            self.arm()


class FrameTimer(QObject):
    timeout = pyqtSignal()

    def __init__(self, parent, interval=16, *, single=False):
        super().__init__(parent)
        self.clock = shared_clock()
        self.key = object()
        self.single = single
        self.period = max(1, interval)/1000.
        # Stop while this child is still alive. Do not run a Python closure
        # from the destruction signal of the timer being deallocated.
        parent.destroyed.connect(self.stop)

    def start(self, interval=None):
        if interval is not None:
            self.period = max(1., interval)/1000.
        self.clock.active[self.key] = (perf_counter()+self.period, ref(self))
        self.clock.arm()

    @pyqtSlot()
    def stop(self):
        if not sip.isdeleted(self.clock):
            self.clock.cancel(self.key)

    def isActive(self):
        return self.key in self.clock.active

    def remainingTime(self):
        slot = self.clock.active.get(self.key)
        return max(0, round((slot[0]-perf_counter())*1000)) if slot else -1

    def interval(self):
        return round(self.period*1000)

    def setInterval(self, ms):
        self.period = max(1., ms)/1000.
        if self.isActive():
            self.start()
