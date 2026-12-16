"""Desktop-only middle clicks and icon visibility on test-owned windows."""
import copy,ctypes
from ctypes import wintypes
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QWidget
from desktop_shortcut import DesktopMiddleShortcut, _MiddleInput, _on_desktop, _RawMouse, _Device, WM_INPUT
from desktop_icons import DesktopIcons


def check_middle_input(app, parent, checks):
    from threading import Event
    shortcut=DesktopMiddleShortcut(parent, disabled=True)
    shortcut.set_enabled(True)
    assert shortcut.worker is None
    state={'leaf':'SysListView32','root':'Progman','pid':22,'registrations':[], 'targets':0}
    def name(hwnd,text,size):text.value=state['leaf'] if hwnd==1 else state['root'];return len(text.value)
    def pid(hwnd,out):ctypes.cast(out,ctypes.POINTER(wintypes.DWORD)).contents.value=22 if hwnd==4 else state['pid'];return 1
    def window(point):
        state['targets']+=1
        assert (point.x,point.y)==(450,250)
        return 1
    def register(ptr,count,size):
        device=ctypes.cast(ptr,ctypes.POINTER(_Device)).contents
        assert (device.page,device.usage,count)==(1,2,1)
        state['registrations'].append((device.flags,device.target))
        return 1
    # A burst of moves, wheel, up, other buttons, synthetic input and one real down.
    samples=iter([(0,9)]*1200+[(0x400,9),(32,9),(1,9),(4,9),(16,0),(16,9)])
    ready=Event()
    wake=Event()
    def message(ptr,*_):
        state['sample']=next(samples,None)
        if state['sample'] is None:
            ready.set()
            wake.wait(2)
            return 0
        msg=ctypes.cast(ptr,ctypes.POINTER(wintypes.MSG)).contents
        msg.message=WM_INPUT
        msg.pt=wintypes.POINT(450,250)
        return 1
    def read(handle,kind,ptr,*_):
        raw=ctypes.cast(ptr,ctypes.POINTER(_RawMouse)).contents
        raw.buttons,raw.header.device=state['sample']
        return ctypes.sizeof(raw)
    fake=SimpleNamespace(WindowFromPoint=window,GetAncestor=lambda hwnd,kind:2,
        GetClassNameW=name,GetShellWindow=lambda:4,GetWindowThreadProcessId=pid,
        DefWindowProcW=lambda *args:0,CreateWindowExW=lambda *args:555,DestroyWindow=lambda hwnd:None,
        GetMessageW=message,PostMessageW=lambda *args:wake.set(),GetRawInputData=read,
        RegisterRawInputDevices=register)
    hits=[]
    shortcut.triggered.connect(lambda:hits.append(1))
    shortcut.disabled=False
    try:
        with patch('desktop_shortcut._user32',return_value=fake), patch('desktop_shortcut._mouse_target',side_effect=[None,555]):
            shortcut.set_enabled(True)
            worker=shortcut.worker
            shortcut.set_enabled(True)
            assert shortcut.worker is worker and ready.wait(2) and not hits
            assert state['targets']==1
            app.processEvents()
            assert hits==[1]
            shortcut.pending.emit(worker)
            shortcut.close()
            shortcut.close()
            app.processEvents()
            assert not worker.is_alive() and hits==[1] and state['registrations']==[(256,555),(1,None)]
        with patch('desktop_shortcut._user32',return_value=fake), patch('desktop_shortcut._mouse_target',return_value=88):
            _MiddleInput(shortcut.pending.emit).run()
            assert len(state['registrations'])==2
        point=wintypes.POINT(450,250)
        for leaf,root_name in [('Qt5152QWindowIcon','Progman'),('Shell_TrayWnd','Shell_TrayWnd'),('SysListView32','CabinetWClass')]:
            state.update(leaf=leaf,root=root_name)
            assert not _on_desktop(fake,point)
        state.update(leaf='WorkerW',root='WorkerW',pid=999)
        assert not _on_desktop(fake,point)
        state['pid']=22
        assert _on_desktop(fake,point)
        checks.append('Desktop middle input: no GUI callbacks for 1200 moves, only physical desktop middle down, stale callback suppressed, registration ownership and shutdown')
    finally:
        shortcut.close()
        shortcut.deleteLater()


def run(app,api,runtime,root,checks):
    check_middle_input(app,runtime.dock,checks)
    # Real window visibility, with no Explorer/user-desktop access.
    windows=[QWidget(),QWidget()];windows[0].show();app.processEvents()
    handles=[int(w.winId()) for w in windows]
    icons=DesktopIcons(finder=lambda:handles,journal_path=str(Path(root)/'middle-icon-state.json'))
    # The hidden test launcher can suppress a frozen application's first show.
    # Seed the native states explicitly before verifying exact restoration.
    icons.user.ShowWindow(handles[0],4)
    icons.user.ShowWindow(handles[1],0)
    manager=runtime.panels;saved_icons=manager.icons;cfg=copy.deepcopy(runtime.dock.cfg)
    visible=lambda handle:bool(icons.user.GetWindowLongW(handle,-16)&0x10000000)
    try:
        manager.icons=icons;runtime.dock.cfg['panel_enabled']=False
        assert visible(handles[0]) and not visible(handles[1])
        assert manager.toggle_desktop_icons() and not any(visible(h) for h in handles)
        assert api.load_config()['desktop_icons_override'] and api.load_config()['desktop_icon_mode']=='hide_all'
        assert manager.toggle_desktop_icons() and all(visible(h) for h in handles)
        before=copy.deepcopy(runtime.dock.cfg)
        with patch.object(api,'save_config',return_value=False):assert not manager.toggle_desktop_icons()
        assert runtime.dock.cfg==before and all(visible(h) for h in handles)
        icons.close();assert visible(handles[0]) and not visible(handles[1])
        checks.append('Desktop middle button: real test-window visibility toggles without cards, saved state and failed-save protection; exit restores initially visible and hidden windows')
    finally:
        icons.close();manager.icons=saved_icons
        runtime.dock.cfg.clear();runtime.dock.cfg.update(cfg);api.save_config(cfg)
        for window in windows:window.close();window.deleteLater()
