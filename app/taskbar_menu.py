"""The taskbar's shell setting and the Dock's related controls."""
import ctypes
import os
from ctypes import wintypes


class AppBarData(ctypes.Structure):
    _fields_=[('size',wintypes.DWORD),('window',wintypes.HWND),('message',wintypes.UINT),
              ('edge',wintypes.UINT),('rect',wintypes.RECT),('state',wintypes.LPARAM)]


def auto_hide(value=None):
    user=ctypes.WinDLL('user32');shell=ctypes.WinDLL('shell32')
    user.FindWindowW.argtypes=[wintypes.LPCWSTR,wintypes.LPCWSTR];user.FindWindowW.restype=wintypes.HWND
    handle=user.FindWindowW('Shell_TrayWnd',None)
    if not handle:return None
    call=shell.SHAppBarMessage;call.argtypes=[wintypes.DWORD,ctypes.POINTER(AppBarData)];call.restype=ctypes.c_size_t
    data=AppBarData();data.size=ctypes.sizeof(data);data.window=handle
    state=call(4,ctypes.byref(data))  # ABM_GETSTATE
    if value is None:return bool(state&1)
    if os.environ.get('FISHDOCK_TEST_DESKTOP'):raise OSError('隔离测试不修改任务栏。')
    data.state=(state&~1)|int(value)
    return bool(call(10,ctypes.byref(data)))  # ABM_SETSTATE


def add_menu(menu,runtime):
    from PyQt5.QtWidgets import QActionGroup
    from settings_effects import save_changes
    from taskbar_appearance import MODES as EFFECTS
    from taskbar_text import MODES as TEXT
    cfg=runtime.dock.cfg
    for title,key,values in (('任务栏效果','taskbar_mode',EFFECTS),('任务栏文字','taskbar_text_mode',TEXT)):
        submenu=menu.addMenu(title);group=QActionGroup(submenu);group.setExclusive(True)
        for label,value in values:
            action=submenu.addAction(label);action.setCheckable(True)
            action.setChecked(cfg[key]==value and (key!='taskbar_text_mode' or not cfg.get('taskbar_text_auto', False)));group.addAction(action)
            action.triggered.connect(lambda _,key=key,value=value:save_changes(runtime.tray,runtime.api,
                {key:value, **({'taskbar_text_auto': False} if key=='taskbar_text_mode' else {})}))
    automatic=menu.addAction('文字随壁纸自动切换黑白色');automatic.setCheckable(True);automatic.setChecked(cfg.get('taskbar_text_auto', False))
    automatic.triggered.connect(lambda enabled:save_changes(runtime.tray,runtime.api,{'taskbar_text_auto':enabled}))
    state=auto_hide()
    action=menu.addAction('自动隐藏 Windows 任务栏');action.setCheckable(True);action.setChecked(bool(state));action.setEnabled(state is not None)

    def change_hidden(on):
        try:success=not runtime.dock.preview and auto_hide(on)
        except OSError:success=False
        if not success:runtime.tray.showMessage('任务栏','Windows 未能修改自动隐藏状态。',runtime.tray.icon(),3000)

    action.triggered.connect(change_hidden)
    menu.addSeparator()
    from settings_menu import add_quick_menu, change
    monitor=menu.addAction('显示任务栏监控');monitor.setCheckable(True);monitor.setChecked(cfg['resource_taskbar'])
    monitor.triggered.connect(lambda on:change(runtime, 'resource_taskbar', on))
    add_quick_menu(menu, runtime, 'taskbar')
    menu.addAction('任务栏监控设置…',lambda:runtime.resources.settings(page=1))
    from resource_device_picker import device_choices
    from resource_options import DEVICE_SOURCES, RUNNER_ANIMALS, RUNNER_METRICS, RUNNER_SPEEDS
    pets = menu.addMenu('托盘小动物')
    show = pets.addAction('显示托盘小动物')
    show.setCheckable(True)
    show.setChecked(cfg['resource_tray_runner_enabled'])
    show.triggered.connect(lambda on: runtime.resources.set_options(resource_tray_runner_enabled=on))
    for title, key, choices in (('动物形象', 'resource_tray_runner_animal', RUNNER_ANIMALS),
                                ('监测指标', 'resource_tray_runner_metric', RUNNER_METRICS),
                                ('奔跑速度', 'resource_tray_runner_speed', RUNNER_SPEEDS)):
        submenu = pets.addMenu(title)
        submenu.setEnabled(show.isChecked())
        show.toggled.connect(submenu.setEnabled)
        group = QActionGroup(submenu)
        for value, label in choices.items():
            action = submenu.addAction(label)
            action.setCheckable(True)
            action.setChecked(cfg[key] == value)
            group.addAction(action)
            def choose(_, key=key, value=value):
                changes = {key: value}
                if key == 'resource_tray_runner_metric' and value != cfg[key]:
                    changes['resource_tray_runner_device'] = ''
                runtime.resources.set_options(**changes)
            action.triggered.connect(choose)

    devices = pets.addMenu('监测设备')
    devices.menuAction().setVisible(cfg['resource_tray_runner_metric'] in DEVICE_SOURCES)

    def discover():
        metric = cfg['resource_tray_runner_metric']
        devices.menuAction().setVisible(metric in DEVICE_SOURCES)
        devices.setEnabled(cfg['resource_tray_runner_enabled'])
        if devices.menuAction().isVisible():
            runtime.resources.discover_hardware(metric)

    def fill_devices():
        metric = cfg['resource_tray_runner_metric']
        selected = cfg['resource_tray_runner_device']
        devices.clear()
        for value, name in device_choices(runtime.resources, metric, selected).items():
            action = devices.addAction(name)
            action.setCheckable(True)
            action.setChecked(value == selected)
            action.triggered.connect(lambda _, value=value: runtime.resources.set_options(resource_tray_runner_device=value))

    pets.aboutToShow.connect(discover)
    devices.aboutToShow.connect(fill_devices)
    from shell_menu import open_settings
    from settings_catalog import TASKBAR
    menu.addAction('任务栏外观设置…',lambda:open_settings(runtime,TASKBAR))
