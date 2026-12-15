"""Describe the separate helper images in Dock's own process list."""
from pathlib import Path
import weakref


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


def watch_probe(process):
    """Only DesktopResourceProbe uses the same image for several jobs."""
    if getattr(process,'_dock_role_watched',False):return
    process._dock_role_watched = True
    source = weakref.ref(process)
    pid = 0
    def started():
        nonlocal pid
        child = source()
        if child is not None:
            pid = int(child.processId())
            register_probe(pid, child.program(), child.arguments())
    def finished(*_):
        nonlocal pid
        unregister_probe(pid)
        pid = 0
    process.started.connect(started)
    process.finished.connect(finished)
    process.destroyed.connect(finished)


def member_identity(pid, main, launcher, image):
    # The snapshot supplies the actual executable stem, including its casing.
    filename = image+'.exe'
    if pid==main:return filename,'Dock 主界面'
    if pid==launcher:return filename,'单文件启动器'
    key=image.casefold()
    role=COMPONENT_ROLES.get(key,'')
    return filename, _active.get(pid,role) if key=='desktopresourceprobe' else role
