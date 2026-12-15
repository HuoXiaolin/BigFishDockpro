"""Track the lifetime and display names of Dock's own helper processes."""
import logging
from pathlib import Path
from PyQt5.QtCore import QObject, QProcess, pyqtSlot
from component_job import bind_child


COMPONENT_ROLES = {
    'bigfishdeckbridge': 'AI 与媒体服务',
    'translucenttb': '任务栏美化',
    'desktopframeprobe': '桌面帧率采集',
    'presentmon': '应用帧率采集',
    'bigfishshellappearance': '系统外观服务',
    'desktopresourceprobe': '硬件与设备检测',
}
PROBE_NAMES = {
    '--sensors': '硬件传感器',
    '--taskbar': '任务栏布局检测',
    '--bluetooth-links': '蓝牙连接检测',
    '--app-traffic': '应用流量记录',
    '--touchpad-events': '触控板状态',
    '--weather-location': '天气定位',
    '--weather-location-refresh': '天气定位',
    '--peripherals-scan': '外设扫描',
    '--peripherals-read': '外设电量',
    '--peripherals-sample': '外设电量采样',
}
_active = {}


def register_probe(pid, program, arguments):
    # Store only the static label. The command can include device identifiers.
    if pid and Path(program).name.casefold() == 'desktopresourceprobe.exe':
        _active[pid] = (PROBE_NAMES.get(arguments[0], COMPONENT_ROLES['desktopresourceprobe'])
                        if arguments else '蓝牙电量')


def unregister_probe(pid):
    _active.pop(pid,None)


class _ChildWatch(QObject):
    """Qt owns the receiver. Never enter a Python closure from QObject::destroyed."""
    def __init__(self, process):
        super().__init__(process)
        self.pid = 0
        process.started.connect(self.started)
        process.finished.connect(self.finished)

    @pyqtSlot()
    def started(self):
        child = self.parent()
        unregister_probe(self.pid)
        self.pid = int(child.processId())
        if not self.pid:
            return
        try:
            bind_child(self.pid)
        except OSError as error:
            # Never leave a newly started, unowned service running.
            logging.warning('Dock helper %s could not join job: %s', self.pid, error)
            child.kill()
            return
        register_probe(self.pid, child.program(), child.arguments())

    @pyqtSlot()
    def finished(self):
        # An earlier finished handler can already have restarted this QProcess.
        if self.parent().state() == QProcess.NotRunning:
            unregister_probe(self.pid)
            self.pid = 0


def watch_probe(process):
    if not getattr(process, '_dock_child_watch', None):
        process._dock_child_watch = _ChildWatch(process)


def member_identity(pid, main, launcher, image):
    # The snapshot supplies the actual executable stem, including its casing.
    filename = image+'.exe'
    if pid==main:return filename,'Dock 主界面'
    if pid==launcher:return filename,'单文件启动器'
    key=image.casefold()
    role=COMPONENT_ROLES.get(key,'')
    return filename, _active.get(pid,role) if key=='desktopresourceprobe' else role
