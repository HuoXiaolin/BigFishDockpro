"""Measured desktop update rates for the taskbar's explicitly selected displays."""
import time
from PyQt5.QtCore import QObject, QTimer, Qt
from probe_lifecycle import allowed
from resource_fps import DesktopCapture, FrameMonitor
from resource_options import task_device_policy


class ScreenRates(QObject):
    def __init__(self,owner):
        super().__init__(owner)
        self.owner=owner
        self.jobs={}
        self.values={}
        self.seen={}
        self.retry={}
        self.dirty=False
        self.closed=False
        self.timer=QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.sync)
        owner.hardware_changed.connect(self.sync)
        if not owner.runtime.dock.preview:self.timer.start()

    def sync(self):
        if self.closed or not allowed():return
        if not self.jobs and getattr(self.owner.runtime,'startup',None):
            from startup_work import defer
            if defer(self.owner.runtime,'screen_fps',self.sync):return
        self.owner.discover_hardware('display')
        mode,selected=task_device_policy(self.owner.cfg,'fps')
        targets=[(key,display) for key,display in self.owner.hardware.get('display',{}).items()
                 if not selected or key in selected]
        targets=dict(targets[:1] if mode=='fixed' else targets if mode=='rotate' else ())
        now=time.monotonic()
        for key,job in list(self.jobs.items()):
            stalled=now-self.seen.get(key,now)>FrameMonitor.STALL_TIMEOUT
            if targets.get(key)!=job.display or stalled:
                self.jobs.pop(key)
                job.requestInterruption();job.deleteLater()
                if stalled:self.retry[key]=now+3
        for key in list(self.values):
            if key not in self.jobs or now-self.seen[key]>FrameMonitor.MAX_AGE:
                del self.values[key];self.dirty=True
        self.retry={key:due for key,due in self.retry.items() if key in targets and due>now}
        self.seen={key:at for key,at in self.seen.items() if key in self.jobs}
        if not self.owner.runtime.dock.preview:
            for key,display in targets.items():
                if key in self.jobs or key in self.retry:continue
                job=DesktopCapture(display)
                job.screen_id=key
                self.jobs[key]=job;self.seen[key]=now
                job.updated.connect(self.measured,Qt.QueuedConnection)
                job.finished.connect(self.finished,Qt.QueuedConnection)
                job.start()
        if self.dirty:
            self.dirty=False
            if self.owner.strip:self.owner.strip.refresh()

    def measured(self,info):
        job=self.sender()
        if self.closed or not job or self.jobs.get(job.screen_id) is not job:return
        value,_,at=info
        self.seen[job.screen_id]=at
        previous=self.values.get(job.screen_id)
        self.values[job.screen_id]=value
        if previous is None or round(previous)!=round(value):self.dirty=True

    def finished(self):
        job=self.sender()
        if self.closed or not job or self.jobs.get(job.screen_id) is not job:return
        key=job.screen_id
        self.jobs.pop(key);job.deleteLater()
        if self.values.pop(key,None) is not None:self.dirty=True
        self.retry[key]=time.monotonic()+5

    def close(self):
        self.closed=True;self.timer.stop()
        for job in self.jobs.values():
            job.requestInterruption();job.deleteLater()
        self.jobs.clear();self.values.clear()
        self.deleteLater()
