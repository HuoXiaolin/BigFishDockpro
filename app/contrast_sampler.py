"""Batch the slow native backdrop reads without holding up the Qt message loop."""
import ctypes as C
from ctypes import wintypes as W
import logging
from weakref import WeakSet, ref

from PyQt5 import sip
from PyQt5.QtCore import QObject, QTimer, Qt, pyqtSlot
from PyQt5.QtWidgets import QApplication

from background_worker import BackgroundWorker
from capsule_scale import native_host, widget_rect
from desktop_underlay import _sample_grid, underlay_samples
from window_layers import native
from window_readback import prepare_updates


def grid_for(widget):
    host = native_host(widget)
    rect = widget_rect(host,widget,widget.rect()).toAlignedRect()
    return _sample_grid(host,rect)


class _Batch(BackgroundWorker):
    def __init__(self, requests, overlays):
        super().__init__()
        self.requests = requests
        self.overlays = overlays
        self.results = {}
        user = native()
        user.GetThreadDesktop.argtypes = [W.DWORD]
        user.GetThreadDesktop.restype = W.HANDLE
        self.desktop = user.GetThreadDesktop(C.windll.kernel32.GetCurrentThreadId())

    def run(self):
        user = native()
        user.SetThreadDesktop.argtypes = [W.HANDLE]
        # Always bind to the requesting desktop, including isolated UI tests.
        if not self.desktop or not user.SetThreadDesktop(self.desktop):
            return
        for token, grid, history, diagnostics in self.requests:
            if self.isInterruptionRequested():break
            sources = [] if diagnostics else None
            unreadable = set()
            try:
                pixels = underlay_samples(*grid, sources=sources, unreadable=unreadable,
                                          previous_chromium=history, overlay_handles=self.overlays)
                self.results[token] = pixels, sources, unreadable, history
            except (OSError, ValueError, RuntimeError, AttributeError):
                logging.debug('Desktop colour sample unavailable', exc_info=True)


class ContrastSampler(QObject):
    """One batch at a time. Repeated invalidations retain just the newest request."""
    def __init__(self, app):
        super().__init__(app)
        prepare_updates()
        self.pending = WeakSet()
        self.targets = {}
        self.job = None
        self.flush = QTimer(self, singleShot=True, interval=8)
        self.flush.timeout.connect(self.start_batch)
        app.aboutToQuit.connect(self.close)

    def request(self, state):
        self.pending.add(state)
        if self.job is None and not self.flush.isActive():
            self.flush.start()

    def start_batch(self):
        requests = []
        for state in tuple(self.pending):
            self.pending.discard(state)
            if (sip.isdeleted(state) or not state.live or not state.widget
                    or sip.isdeleted(state.widget) or not state.widget.isVisible()):
                continue
            grid = grid_for(state.widget)
            if not grid:
                state.timer.start(900)
                continue
            token = state.sample_token = object()
            self.targets[token] = ref(state), grid
            requests.append((token, grid, state.chromium_samples.copy(),
                             getattr(state.widget,'capsule_diagnostics',None) is not None))
        if not requests:return
        # Snapshot Qt properties on the UI thread. The worker only sees numbers.
        overlays = {int(w.winId()) for w in QApplication.topLevelWidgets()
                    if w.isVisible() and w.testAttribute(Qt.WA_WState_Created)
                    and (w.property('clickThroughKey') or w.property('desktopLayerKey'))}
        self.job = _Batch(requests,overlays)
        self.job.finished.connect(self.complete,Qt.QueuedConnection)
        self.job.start()

    @pyqtSlot()
    def complete(self):
        job = self.job
        if job is None:return
        self.job = None
        targets,self.targets = self.targets,{}
        for token,(weak,grid) in targets.items():
            state = weak()
            if (state is None or sip.isdeleted(state) or state.sample_token is not token
                    or not state.widget or sip.isdeleted(state.widget) or not state.widget.isVisible() or not state.live):
                continue
            if grid != grid_for(state.widget):
                state.sample_token = None
                state.timer.start(100)
            elif token not in job.results:
                state.sample_token = None
                state.timer.start(900)
            else:
                state.refresh(job.results[token])
        job.deleteLater()
        if self.pending and not self.flush.isActive():self.flush.start()

    def close(self):
        self.flush.stop()
        self.pending.clear()
        self.targets.clear()
        if self.job:
            self.job.requestInterruption()
            self.job.deleteLater()
            self.job = None


def schedule(state):
    app = QApplication.instance()
    if not hasattr(app,'_contrast_sampler'):
        app._contrast_sampler = ContrastSampler(app)
    app._contrast_sampler.request(state)
