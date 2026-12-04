"""Check no-click stacking against a different process on the private desktop."""
import ctypes as C
from ctypes import wintypes as W
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch


def run(runtime,app,output,checks):
    from run_isolated_test import assert_isolated
    from portable_shutdown_test import Windows
    from desktop_panel_tests import wait_for
    from window_layers import ForegroundLayers,TOPMOST,is_topmost,native,restack
    from desktop_calendar import DesktopCalendar
    from daily_picture_card import DailyPictureCard
    from ui_test_events import Events
    hooks=ForegroundLayers(runtime.dock,runtime.refresh_layers)
    assert len(hooks.hooks)==5
    cfg=runtime.dock.cfg
    user=native()
    user.PostMessageW.argtypes=[W.HWND,W.UINT,W.WPARAM,W.LPARAM]
    startup=subprocess.STARTUPINFO()
    startup.lpDesktop=Windows(assert_isolated()).desktop_path
    dest=output/'fixture-windows.json'
    if dest.exists():dest.unlink()
    command=[sys.executable,str(Path(__file__).with_name('desktop_switch_fixture.py')),str(dest)]
    process=subprocess.Popen(command,startupinfo=startup,creationflags=subprocess.CREATE_NO_WINDOW)
    handles=[]
    photo=DailyPictureCard(runtime)
    calendar=DesktopCalendar(runtime)
    try:
        wait_for(app,lambda:dest.is_file() and dest.stat().st_size>4,8)
        handles=json.loads(dest.read_text(encoding='ascii'))
        with patch.object(runtime,'daily_picture',photo),patch.dict(runtime.time_windows,calendar=calendar), \
             patch.dict(cfg,panel_layer='bottom',resource_layer='top',resource_enabled=True,
                        resource_collapsed=True,resource_app_fold='off',desktop_layer_mode='custom'):
            runtime.resources.sync()
            photo.content.next_fetch=float('inf')
            photo.sync();calendar.show()
            panel=next(w for w in runtime.panels.windows.values() if w.isVisible())
            capsule=runtime.resources.window
            cards=[int(w.winId()) for w in (panel,photo,calendar)]
            def in_front(a,b):
                hwnd=user.GetWindow(b,3)
                while hwnd:
                    if hwnd==a:return True
                    hwnd=user.GetWindow(hwnd,3)
                return False
            for i,target in enumerate(handles):
                if i:cfg['desktop_layer_mode']='bottom'
                extra=int(capsule.winId())
                if i:cards.append(extra)
                else:restack(extra,TOPMOST)
                for hwnd in cards:
                    restack(hwnd,-2)
                    restack(hwnd,0)
                assert restack(target,1)
                assert all(in_front(hwnd,target) for hwnd in cards),(i,cards,target)
                before=user.GetForegroundWindow()
                assert user.PostMessageW(target,0x8001,0,0)
                wait_for(app,lambda:user.IsWindowVisible(target) and all(in_front(target,h) for h in cards),3)
                assert before==user.GetForegroundWindow()
                if not i:assert is_topmost(extra) and in_front(extra,target)
                Events.qWait(100)
                assert all(in_front(target,h) for h in cards)
                user.PostMessageW(target,0x8002,0,0)
                wait_for(app,lambda:not user.IsWindowVisible(target))
            checks.append('Two different foreign windows shown without activation immediately covered the real collection, picture and calendar cards. Custom top kept the capsule above; global bottom lowered it as well. No click or focus change.')
    finally:
        hooks.close()
        photo.hide();photo.deleteLater();calendar.hide();calendar.deleteLater()
        if handles:user.PostMessageW(handles[0],0x8003,0,0)
        try:process.wait(4)
        except subprocess.TimeoutExpired:process.terminate();process.wait(3)
