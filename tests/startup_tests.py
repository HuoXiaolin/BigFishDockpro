"""Startup checks use a disposable registry key, never the user's Run entry."""
import copy
import winreg
from pathlib import Path
from types import SimpleNamespace
from startup_service import inspect_startup, repair_startup, read_entry, split_command


def paced_startup(checks):
    from unittest.mock import patch
    from PyQt5.QtCore import QObject, QProcess
    from startup_work import StartupIcons, StartupWork, defer, SERVICE_MS

    calls=[]
    sensors=SimpleNamespace(process=SimpleNamespace(state=lambda:QProcess.NotRunning))
    runtime=SimpleNamespace(dock=QObject(),closed=False,session_ending=False,
                            resources=SimpleNamespace(sensors=sensors,bluetooth=None,
                                                      peripherals=None,strip=None,window=None))
    runtime.dock.cfg={'startup_priority':'low'}
    def steps():
        calls.append('panels')
        yield
        calls.append('clock')

    work=runtime.startup=StartupWork(runtime,steps(),lambda:calls.append('ready'))
    for name in ('deck','bluetooth','weather','fps','sensors','monitor'):
        assert defer(runtime,name,lambda key=name:calls.append(key))
    assert defer(runtime,'monitor',lambda:calls.append('latest'))
    with patch('startup_work.monotonic',side_effect=[1.,1.4]),patch('startup_work.process_time',side_effect=[0.,.4]):
        work.advance()
    assert calls==['panels'] and work.timer.interval()==160
    with patch('startup_work.monotonic',return_value=2.):
        work.icons.started()
        work.advance()
        assert calls==['panels'] and work.timer.interval()==40
    with patch('startup_work.monotonic',return_value=3.):
        assert not work.icons.busy()
    work.icons.finished()
    runtime.session_ending=True
    work.advance()
    assert calls==['panels']
    runtime.session_ending=False
    with patch('startup_work.monotonic',side_effect=[2.,2.4]),patch('startup_work.process_time',side_effect=[0.,.02]):
        work.advance()
    assert work.timer.interval()==16
    work.advance()
    assert calls==['panels','clock','ready']
    for name in ('latest','sensors'):
        work.advance()
        assert calls[-1]==name and work.timer.interval()==SERVICE_MS
    sensors.process.state=lambda:QProcess.Running
    assert not defer(runtime,'monitor',lambda:None)
    with patch('startup_work.monotonic',return_value=10.):
        work.advance()
        assert calls[-1]=='sensors'
    with patch('startup_work.monotonic',return_value=20.):
        work.advance()
        assert calls[-1]=='fps'
    runtime.resources.sensors=None
    work.advance()
    work.advance()
    work.advance()
    assert calls==['panels','clock','ready','latest','sensors','fps','weather','bluetooth','deck']
    assert runtime.startup is None and not work.timer.isActive()
    def fail():
        raise OSError('probe unavailable')
    work=runtime.startup=StartupWork(runtime,iter(()),lambda:None)
    assert defer(runtime,'screen_fps',fail)
    assert defer(runtime,'peripherals',lambda:calls.append('peripherals'))
    work.advance()
    work.advance()
    try:
        work.advance()
    except OSError:
        assert work.timer.isActive() and work.timer.interval()==SERVICE_MS
    else:
        raise AssertionError('Missing probe error')
    work.advance()
    assert calls[-1]=='peripherals' and runtime.startup is None
    work=runtime.startup=StartupWork(runtime,steps(),lambda:calls.append('unexpected'))
    assert defer(runtime,'weather',lambda:calls.append('unexpected'))
    assert not defer(runtime,'weather',lambda:None,immediate=True)
    assert 'weather' not in work.pending and not defer(runtime,'weather',lambda:None)
    assert defer(runtime,'sensors',lambda:calls.append('unexpected'))
    runtime.closed=True
    work.advance()
    assert runtime.startup is None and not work.pending and not work.timer.isActive() and calls[-1]=='peripherals'
    waits=[]
    cancel=SimpleNamespace(is_set=lambda:False,wait=lambda delay:waits.append(delay) or False)
    icons=StartupIcons()
    with patch('startup_work.monotonic',side_effect=[1.,1.,1.05]),patch('startup_work.process_time',side_effect=[0.,0.,.5]):
        assert icons.wait(cancel) and icons.wait(cancel) and icons.wait(cancel)
    assert [round(wait,3) for wait in waits]==[.032,.15]
    cancel.is_set=lambda:True
    assert not icons.wait(cancel)
    checks.append('Startup restores UI before collectors, coalesces requests, bounds sensor waits, resumes after cancelled logoff and cancels on exit.')


def early_logon(root, checks):
    from unittest.mock import patch
    from startup_service import configure
    from startup_task import inspect_xml, SWITCH
    sid='S-1-5-21-104-201-301-1001'
    path=Path(root)/'大肥鱼 Dock & test.exe';path.write_bytes(b'fixture')
    command=f'"{path}" --autostart'
    api=SimpleNamespace(IS_FROZEN=True,COMPAT_NAME='BigFishDock',RUN_KEY='fixture',
                        log=lambda _message:None, autostart_command=lambda:command)
    old=dict(exists=True,command=command,kind=winreg.REG_SZ,error='')
    missing=dict(exists=False,command='',kind=winreg.REG_SZ,error='')
    store=[old]
    class Task:
        sid=None
        data=None
        fail=False
        def write(self, data):
            if self.fail:raise PermissionError('Task Scheduler unavailable')
            self.data=data
        def read(self):return inspect_xml(self.data,self.sid) if self.data else None
        def remove(self):self.data=None
    task=Task();task.sid=sid
    with patch('startup_service.scheduler',return_value=task), \
         patch('startup_service.read_entry',side_effect=lambda _:store[0]), \
         patch('startup_service.set_run',side_effect=lambda _,entry:store.__setitem__(0,entry or missing)):
        try:configure(api,True,save=lambda:False)
        except OSError:pass
        else:raise AssertionError('Failed settings save must undo task migration')
        assert task.read() is None and store[0]==old
        task.fail=True
        assert configure(api,True)=='run' and store[0]==old
        task.fail=False
        assert configure(api,True)=='task' and store[0]==missing
        record=task.read()
        assert record['valid'] and record['enabled'] and split_command(record['command'])==[str(path),'--autostart',SWITCH]
        assert inspect_startup(api)['method']=='task' and inspect_startup(api)['status']=='ok'
        assert configure(api,False)=='disabled' and task.read() is None and store[0]==missing
        store[0]=old
        with patch('startup_service.run_disabled',return_value=True):
            assert configure(api,True,automatic=True)=='disabled' and task.read() is None and store[0]==old
    checks.append('Early logon: current-user interactive task, quoting Unicode paths, verify before deleting Run, fallback on registration failure, rollback on failed save, disable and preservation of a Windows-disabled startup entry.')


def run(api, tray, root, checks):
    paced_startup(checks)
    original_cfg=copy.deepcopy(tray.cfg)
    original=read_entry(api)
    assert not original['error']
    exe=Path(root)/'startup target with spaces.exe';exe.write_bytes(b'fixture')
    previous=Path(root)/'old startup target.exe';previous.write_bytes(b'fixture')
    command='"'+str(exe)+'" --autostart'
    fake=SimpleNamespace(RUN_KEY=api.RUN_KEY,COMPAT_NAME=api.COMPAT_NAME,IS_FROZEN=True,
                         autostart_command=lambda:command,save_config=lambda cfg:True,log=api.log)
    def write(value,kind=winreg.REG_SZ):
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,api.RUN_KEY,0,winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key,api.COMPAT_NAME,0,kind,value)
    def clear():
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,api.RUN_KEY,0,winreg.KEY_SET_VALUE) as key:
            try:winreg.DeleteValue(key,api.COMPAT_NAME)
            except FileNotFoundError:pass
    try:
        clear();assert inspect_startup(fake)['status']=='missing'
        write('"'+str(previous)+'" --autostart');assert inspect_startup(fake)['status']=='different_path'
        previous.unlink();assert inspect_startup(fake)['status']=='missing_file'
        write('"'+str(exe)+'"');assert inspect_startup(fake)['status']=='arguments'
        write(7,winreg.REG_DWORD);assert inspect_startup(fake)['status']=='invalid'
        write(command);assert inspect_startup(fake)['status']=='ok'
        assert split_command(command)==[str(exe),'--autostart']
        write('"missing.exe" --autostart');before=read_entry(fake)
        fake.save_config=lambda cfg:False
        assert not repair_startup(fake,original_cfg)[0] and read_entry(fake)==before
        fake.save_config=lambda cfg:True
        assert repair_startup(fake,original_cfg)[0] and inspect_startup(fake)['status']=='ok'
        clear()
        from settings_dialog import SettingsDialog
        dialog=SettingsDialog(tray,api);dialog.reveal()
        pending_icon_size=dialog.fields['icon_size'].value()+1
        dialog.fields['icon_size'].setValue(pending_icon_size)
        write('"missing.exe" --autostart')
        from desktop_panel_tests import wait_for
        from PyQt5.QtWidgets import QApplication
        dialog.startup_check.click()
        wait_for(QApplication.instance(), lambda: dialog._startup_job is None)
        assert '不存在' in dialog.startup_status.text()
        save=api.save_config
        try:
            api.save_config=lambda cfg:False
            dialog.startup_repair.click()
            assert tray.cfg==original_cfg and read_entry(api)['command']=='"missing.exe" --autostart'
        finally:api.save_config=save
        dialog.startup_repair.click()
        assert inspect_startup(api)['status']=='ok' and tray.cfg['autostart']
        assert dialog.fields['icon_size'].value()==pending_icon_size and tray.cfg['icon_size']==original_cfg['icon_size']
        assert api.load_config()['autostart'] and '已修复' in dialog.startup_status.text()
        dialog.reject()
    finally:
        tray.cfg.update(original_cfg);api.save_config(original_cfg)
        if original['exists']:write(original['command'],original['kind'])
        else:clear()
    checks.append('startup repair: real private registry key; missing/moved/invalid/argument diagnostics, quoted paths, verified repair and enable, save-failure rollback, staged settings preserved')
