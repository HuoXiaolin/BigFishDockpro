"""Short desktop transitions timed against the target display's frame period."""
import math
import time

from PyQt5.QtCore import QTimer, Qt, QVariantAnimation


class DisplayAnimation(QVariantAnimation):
    """Keep Qt interpolation, seeking and completion, but sample on display deadlines."""

    def __init__(self, parent, window):
        super().__init__(parent)
        self.window = window
        self.wake = QTimer(self, singleShot=True)
        self.wake.setTimerType(Qt.PreciseTimer)
        self.wake.timeout.connect(self.step)
        self.finished.connect(self.wake.stop)

    def start(self):
        self.stop()
        screen = self.window.screen()
        hz = screen.refreshRate() if screen is not None else 0.
        rate = min(hz, 240.) if hz >= 24. else 60.
        # Spread a whole number of frames across this exact duration, so
        # the last sample doesn't follow its predecessor by only 1 ms.
        self.slots = max(1, round(self.duration() * rate / 1000))
        self.period = self.duration() / self.slots
        self.slot = 0
        super().start()
        if self.state() == self.Running:
            # Pause the shared Qt animation timer. setCurrentTime still
            # applies the original easing and emits finished at the endpoint.
            self.pause()
            self.epoch = time.perf_counter()
            self.schedule(0.)

    def stop(self):
        self.wake.stop()
        super().stop()

    def schedule(self, elapsed):
        # Skip expired slots rather than queuing a burst of catch-up events.
        self.slot = min(self.slots, max(self.slot+1, math.floor(elapsed/self.period + .5) + 1))
        due = self.slot * self.period
        self.wake.start(max(1, round(due - elapsed)))

    def step(self):
        if self.state() != self.Paused:
            return
        elapsed = (time.perf_counter() - self.epoch) * 1000
        now = min(self.duration(), round(elapsed))
        if now < self.duration() and self.slot == self.slots:
            self.wake.start(self.duration()-now)
            return
        if now < self.duration():
            self.schedule(elapsed)
        self.setCurrentTime(now)
