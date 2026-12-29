"""One ordered, bounded writer per settings file. No Qt operations on the worker."""
from copy import deepcopy
from threading import Condition, Thread
from time import monotonic


class ConfigWriter:
    # A burst ends after a short pause. Continuous changes still get checkpoints.
    delay = .12
    max_delay = .5
    idle = 3.
    timeout = 5.

    def __init__(self, store):
        self.store = store
        self.cv = Condition()
        self.pending = self.thread = None
        self.writing = self.syncing = False
        self.generation = 0
        self.failed = 0
        self.notify = None
        self.stopping = False
        self.submitted = self.coalesced = self.committed = 0

    def submit(self, data):
        if self.store.blocked:
            return False
        # Nested lists (panels, notes, folders) can change in the next UI event.
        try:
            snapshot = deepcopy(data)
        except (TypeError, ValueError, RecursionError):
            return False
        with self.cv:
            if self.store.blocked:
                return False
            self.generation += 1
            now = monotonic()
            if self.pending is None:
                self.limit = now + self.max_delay
            else:
                self.coalesced += 1
            self.submitted += 1
            self.pending = snapshot
            self.deadline = min(now + self.delay, self.limit)
            self.stopping = False
            if self.thread is None:
                self.thread = Thread(target=self._run, name='DockConfigWriter', daemon=True)
                try:
                    self.thread.start()
                except RuntimeError:
                    self.pending = self.thread = None
                    return False
            self.cv.notify_all()
        return True

    def _run(self):
        while True:
            with self.cv:
                if self.pending is None:
                    self.cv.wait_for(lambda: self.pending is not None or self.stopping, self.idle)
                    if self.pending is None:
                        self.thread = None
                        return
                if self.syncing:
                    self.cv.wait(self.timeout)
                    continue
                delay = self.deadline - monotonic()
                if delay > 0:
                    self.cv.wait(delay)
                    continue
                data, self.pending = self.pending, None
                generation = self.generation
                self.writing = True
            try:
                ok = self.store._write(data)
            except Exception as exc:
                self.store.log('后台配置保存异常 '+type(exc).__name__)
                ok = False
            finally:
                del data
            with self.cv:
                self.writing = False
                if ok:
                    self.committed += 1
                    self.failed = 0
                else:
                    self.failed = generation
                callback = self.notify if not ok and self.pending is None else None
                self.cv.notify_all()
            if callback:
                try:
                    callback(generation)
                except RuntimeError:  # the owning Qt object has already been disposed
                    pass

    def sync(self, data=None, *, explicit_recovery=False):
        """Serialize imports, manual saves, reloads and shutdown with the worker.

        A full successful snapshot supersedes all older requests. A rejected
        manual edit leaves any earlier pending interaction available to save.
        """
        with self.cv:
            if not self.cv.wait_for(lambda: not self.writing and not self.syncing, self.timeout):
                self.store.log('等待配置写入超时，已保留原文件。')
                return False
            if data is None:
                if self.pending is None:
                    return not self.failed
                data = self.pending
            self.syncing = True
            generation = self.generation
        ok = False
        try:
            ok = self.store._write(data, explicit_recovery)
            return ok
        finally:
            with self.cv:
                self.syncing = False
                if ok:
                    self.failed = 0
                    if self.generation == generation:
                        self.pending = None
                self.cv.notify_all()

    def stop(self):
        ok = self.sync()
        with self.cv:
            # Wake an idle worker immediately; never start a second writer
            # while a timed-out Windows write is still outstanding.
            self.stopping = True
            self.cv.notify_all()
        return ok
