"""Pace the initial UI and the first collection requests on the Qt event loop."""
from threading import Lock
from time import monotonic, process_time
from PyQt5.QtCore import QProcess, QTimer, Qt


# Start readings used by the visible strip first. More expensive optional
# services follow on separate turns, without changing their polling intervals.
ORDER = ('monitor', 'sensors', 'fps', 'screen_fps', 'weather', 'bluetooth', 'peripherals', 'deck')
STEP_MS = 16
SERVICE_MS = 450
# Bound any extra wait for a slow, one-shot .NET hardware probe.
PROBE_GRACE_SECONDS = 1.2


class StartupIcons:
    """Share spare CPU across panels while the desktop is being restored."""
    def __init__(self):
        self.lock = Lock()
        self.next_slot = self.cpu = None
        self.deadline = None
        self.workers = 0

    # Count batches on the Qt thread. A blocked network shortcut must not
    # keep the rest of the desktop waiting for the Shell.
    def started(self):
        self.workers += 1
        if self.deadline is None:
            self.deadline = monotonic() + .65

    def finished(self):
        self.workers -= 1

    def busy(self):
        return self.workers and monotonic() < self.deadline

    def wait(self, cancelled):
        # Worker threads only. Limit overlapping bursts with Qt painting and
        # allow a bounded trickle even if the foreground stays very busy.
        with self.lock:
            if cancelled.is_set():
                return False
            now, cpu = monotonic(), process_time()
            if self.next_slot is None:
                self.next_slot, self.cpu = now, cpu
                return True
            # Include Qt work during the previous wait in the next budget.
            # Aim for 70% of one core, at least 32 ms between icon starts.
            spacing = max(.032, (cpu - self.cpu) / .70)
            self.next_slot = min(now + .15, max(now, self.next_slot + spacing))
            self.cpu = cpu
            return not cancelled.wait(self.next_slot - now)


def defer(runtime, name, callback, *, immediate=False):
    startup = getattr(runtime, 'startup', None)
    if startup is None or name not in ORDER or name in startup.released:
        return False
    if immediate:
        # A manual refresh replaces this service's queued automatic read.
        startup.pending.pop(name, None)
        startup.released.add(name)
        return False
    # Changing the selection while starting replaces the old request.
    startup.pending[name] = callback
    return True


class StartupWork:
    def __init__(self, runtime, steps, ready):
        self.runtime = runtime
        self.steps = steps
        self.ready = ready
        self.pending = {}
        self.released = set()
        self.icons = StartupIcons()
        self.wait_until = None
        self.low_priority = runtime.dock.cfg['startup_priority'] == 'low'
        self.timer = QTimer(runtime.dock)
        self.timer.setSingleShot(True)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.advance)
        self.timer.start(80 if self.low_priority else STEP_MS)

    def advance(self):
        runtime = self.runtime
        if runtime.closed:
            self.close()
            return
        if runtime.session_ending:
            # A cancelled sign-out can resume this same session.
            self.timer.start(SERVICE_MS)
            return
        if self.steps is not None:
            if self.icons.busy():
                self.timer.start(40)
                return
            before, wall = process_time(), monotonic()
            try:
                next(self.steps)
            except StopIteration:
                self.steps = None
            if runtime.startup is self:
                # Leave more time for input and paint on a CPU-heavy step.
                # Waiting on disk or the Shell already gives the CPU a break.
                share, limit = (.60, 160) if self.low_priority else (.80, 80)
                spare = (process_time() - before) / share - (monotonic() - wall)
                self.timer.start(max(STEP_MS, min(limit, round(spare * 1000))))
            return
        if self.ready is not None:
            ready, self.ready = self.ready, None
            try:
                ready()
            finally:
                if runtime.startup is self:
                    self.timer.start(STEP_MS)
            return
        for name in ORDER:
            if name not in self.pending:
                continue
            if name != 'monitor' and self.hardware_busy():
                if self.wait_until is None:
                    self.wait_until = monotonic() + PROBE_GRACE_SECONDS
                if monotonic() < self.wait_until:
                    self.timer.start(100)
                    return
            self.released.add(name)
            callback = self.pending.pop(name)
            if name in ('sensors', 'bluetooth', 'peripherals'):
                self.wait_until = None
            # Deferred methods check that their component is still active.
            try:
                callback()
            finally:
                # A failed optional service must not stall the remaining ones.
                self.schedule_next()
            return
        self.close()

    def schedule_next(self):
        runtime = self.runtime
        if runtime.startup is self:
            if self.pending:
                self.timer.start(SERVICE_MS)
            else:
                self.close()

    def hardware_busy(self):
        resources = self.runtime.resources
        # The taskbar probes run earlier to obtain the initial window positions.
        placements = (getattr(resources.strip, 'placement', None),
                      getattr(resources.window, 'taskbar_placement', None))
        return (any(slot is not None and slot.process is not None for slot in placements)
                or (resources.sensors is not None and resources.sensors.process.state() != QProcess.NotRunning)
                or (resources.bluetooth is not None and resources.bluetooth.busy)
                or (resources.peripherals is not None and resources.peripherals.probe.busy))

    def close(self):
        if self.runtime.startup is not self:
            return
        self.timer.stop()
        self.timer.deleteLater()
        self.pending.clear()
        self.ready = self.steps = None
        self.runtime.startup = None

