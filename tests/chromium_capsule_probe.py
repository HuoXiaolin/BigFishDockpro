"""Opt-in Windows test with a maximized Chromium window and a disposable local page."""
import ctypes as C
from ctypes import wintypes as W
from contextlib import contextmanager
from base64 import b64decode
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import traceback
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'app'),str(ROOT/'tests'),str(ROOT/'tools')]

PAGE="""<!doctype html><meta charset=utf-8><title>probe-ready</title>
<style>html {background:linear-gradient(to right,#224488 50%,#e98633 50%);color:white} body{margin:0;height:2400px}
#text{font:32px Arial;position:fixed;inset:0;padding:40px}</style>
<div id=text>Chromium mouse selection and scrolling probe. Select these words.</div>
<script>
let clicks=0,wheels=0,drags=0;
function report(){document.title='probe-'+[clicks,wheels,drags].join('-')}
addEventListener('click',()=>{++clicks;report()});
addEventListener('wheel',()=>{++wheels;report()},{passive:true});
addEventListener('mouseup',()=>{if(String(getSelection()).length>0)++drags;report()});
report();
</script>"""


@contextmanager
def browser(desktop,folder):
    from portable_shutdown_test import Windows,StartupInfo,ProcessInfo
    from ui_test_events import Events
    api=Windows(desktop)
    executable=Path(os.environ['ProgramFiles'])/'Google/Chrome/Application/chrome.exe'
    assert executable.is_file(),executable
    page=folder/'probe.html'
    page.write_text(PAGE,encoding='utf-8')
    args=[str(executable),'--user-data-dir='+str(folder/'profile'),'--no-first-run','--no-default-browser-check',
          '--disable-background-networking','--disable-extensions','--disable-sync','--disable-component-update',
          '--disable-backgrounding-occluded-windows','--disable-renderer-backgrounding','--start-maximized',
          '--remote-debugging-address=127.0.0.1','--remote-debugging-port=0',page.as_uri()]
    si=StartupInfo(cb=C.sizeof(StartupInfo),lpDesktop=api.desktop_path,dwFlags=1,wShowWindow=3)
    info=ProcessInfo()
    line=C.create_unicode_buffer(subprocess.list2cmdline(args))
    if not api.kernel.CreateProcessW(str(executable),line,None,None,False,0,None,str(folder),C.byref(si),C.byref(info)):
        raise C.WinError(C.get_last_error())
    api.kernel.CloseHandle(info.hThread)
    user=api.user
    user.GetWindowTextW.argtypes=[W.HWND,W.LPWSTR,C.c_int]
    user.PostMessageW.argtypes=[W.HWND,W.UINT,W.WPARAM,W.LPARAM]
    user.FindWindowExW.argtypes=[W.HWND,W.HWND,W.LPCWSTR,W.LPCWSTR]
    user.FindWindowExW.restype=W.HWND
    user.ShowWindow.argtypes=[W.HWND,C.c_int]
    def title(handle):
        value=C.create_unicode_buffer(256)
        user.GetWindowTextW(handle,value,len(value))
        return value.value
    handle=None
    try:
        end=time.monotonic()+24
        while time.monotonic()<end:
            try:
                windows=api.windows_for(info.dwProcessId)
            except OSError as exc:
                if exc.winerror:raise
                windows={}
            handle=next((h for h,name in windows.items() if name.startswith('Chrome_WidgetWin_')
                         and title(h).startswith('probe-0-0-0')),None)
            if handle:break
            Events.qWait(100)
        assert handle,('Local Chrome test page did not become ready',api.exit_code(info.hProcess),
                       [(name,title(h)) for h,name in windows.items() if name.startswith('Chrome_WidgetWin_')])
        user.ShowWindow(handle,3)
        port=int((folder/'profile'/'DevToolsActivePort').read_text().splitlines()[0])
        connection=HTTPConnection('127.0.0.1',port,timeout=3)
        try:
            connection.request('GET','/json/list')
            tabs=json.load(connection.getresponse())
        finally:connection.close()
        url=next(t['webSocketDebuggerUrl'] for t in tabs if t.get('url')==page.as_uri())
        yield user,handle,title,url
    finally:
        if handle:user.PostMessageW(handle,0x10,0,0)
        if not api.wait(info.hProcess,5000):
            api.kernel.TerminateProcess(info.hProcess,0)
            api.wait(info.hProcess,2000)
        api.kernel.CloseHandle(info.hProcess)


def check(runtime,desktop,output,checks):
    from PyQt5.QtCore import Qt,QUrl
    from PyQt5.QtGui import QImage
    from PyQt5.QtWebSockets import QWebSocket
    from PyQt5.QtNetwork import QAbstractSocket
    from PyQt5.QtWidgets import QApplication
    from desktop_panel_tests import wait_for
    from ui_test_events import Events
    from window_layers import TOPMOST,application_under,client_frame,native,restack
    from window_readback import rendered_colors
    app=QApplication.instance()
    service=runtime.resources
    cfg=service.cfg
    cfg.update(resource_enabled=True,resource_layer='top',resource_edge='free',resource_expand_mode='click',
               resource_collapsed=True,resource_edge_hide=False,resource_capsule_taskbar=False,resource_app_fold='ball',
               resource_fold='pill',resource_auto_hide=True,resource_compact_width=480,resource_compact_height=33,
               resource_face=True,resource_halo=True,resource_idle_fade=True,desktop_idle_fade_amount=50,
               resource_backdrop_mode='dynamic',resource_content_mode='auto',resource_click_through=False,
               passthrough_mode='custom',passthrough_alt_unlock=True,component_passthrough={'resource':'apps'},
               motion_enabled=True)
    service.sync()
    w=service.window
    edge=w.edge_reveal
    policy=runtime.click_policy
    hwnd=int(w.winId())
    with tempfile.TemporaryDirectory(prefix='capsule-browser-',ignore_cleanup_errors=True) as folder, \
         browser(desktop,Path(folder)) as (user,chrome,title,url),patch('window_readback.rendered_colors',wraps=rendered_colors) as renders:
        from desktop_underlay import window_samples
        restack(hwnd,TOPMOST)
        x,y,width,height=client_frame(hwnd)
        middle=W.POINT(x+width//2,y+height//2)
        outside=W.POINT(x+width//2,y+height+65)
        trace={}
        assert application_under(hwnd,middle,trace),trace
        (output/'coverage.json').write_text(json.dumps(trace,ensure_ascii=False,indent=2),encoding='utf-8')
        # Button state from another app/late release must not hold the capsule open.
        with patch.object(QApplication,'mouseButtons',return_value=Qt.LeftButton):
            for _ in range(3):
                user.ShowWindow(chrome,0)
                wait_for(app,lambda:not edge.over_app and edge.fraction==1.,3)
                user.ShowWindow(chrome,3)
                wait_for(app,lambda:edge.over_app and edge.fraction==0. and edge.visible_ball is not None,3)
        assert edge.light.width()==edge.light.height()==33
        checks.append('Three Chrome hide/maximize cycles reached the 33 px ball with a stale Qt button state.')
        policy.apply(w,outside,False)
        assert native().GetWindowLongW(hwnd,-20)&0x20,'The next mouse entry would hit the capsule'
        policy.apply(w,middle,True)
        assert not native().GetWindowLongW(hwnd,-20)&0x20
        policy.apply(w,middle,False)
        assert native().GetWindowLongW(hwnd,-20)&0x20
        hit=native().WindowFromPoint(middle)
        root=native().GetAncestor(hit,2)
        assert root==chrome,('ball center did not route to Chrome',hit,root,chrome)
        checks.append('Windows hit-testing passed the ball center to Chrome. Alt restored capsule interaction and releasing it restored passthrough.')
        sources=[]
        window_samples(w,w.rect(),sources=sources)
        assert any(s['窗口类'].startswith('Chrome_WidgetWin_') for s in sources),sources
        assert not any(call.args[0]==chrome for call in renders.call_args_list),'PrintWindow readback requested from Chrome'
        checks.append('Chromium contrast sampling avoided window rendering requests. '+str(sources))
        socket=QWebSocket()
        messages={}
        def receive(data):
            response=json.loads(data)
            if 'id' in response:messages[response['id']]=response
        socket.textMessageReceived.connect(receive)
        socket.open(QUrl(url))
        wait_for(app,lambda:socket.state()==QAbstractSocket.ConnectedState,4)
        def frame(number):
            socket.sendTextMessage(json.dumps(dict(id=number,method='Page.captureScreenshot',params={'format':'png'})))
            wait_for(app,lambda:number in messages,5)
            pixels=QImage.fromData(b64decode(messages[number]['result']['data']))
            assert not pixels.isNull()
            return tuple(pixels.pixelColor(pixels.width()*n//4,pixels.height()//2).name() for n in (1,3))
        expected=('#224488','#e98633')
        assert frame(1)==expected
        Events.qWait(6500)
        assert edge.fraction==0. and frame(2)==expected

        # Send normal Win32 mouse messages to the actual hit-tested web view,
        # without moving the user's physical pointer or switching desktops.
        view=user.FindWindowExW(chrome,None,'Chrome_RenderWidgetHostHWND',None)
        assert view,'No Chrome web content HWND'
        vx,vy,vw,vh=client_frame(view)
        scale=app.primaryScreen().devicePixelRatio()
        def send(msg,flags,px,py,*,screen=False):
            a,b=round(px*scale),round(py*scale)
            tx,ty=vx+a,vy+b
            target=native().WindowFromPoint(W.POINT(tx,ty))
            assert target and native().GetAncestor(target,2)==chrome,('web hit',target,chrome,tx,ty)
            origin=client_frame(target)
            if not screen:tx,ty=tx-origin[0],ty-origin[1]
            assert user.PostMessageW(target,msg,flags,(tx&65535)|((ty&65535)<<16))
            Events.qWait(55)
        send(0x201,1,56,56);send(0x202,0,56,56)
        send(0x201,1,46,56)
        for px in (72,100,147,211):send(0x200,1,px,56)
        send(0x202,0,211,56)
        send(0x20a,120<<16,80,100,screen=True)
        def received():
            prefix=title(chrome).split(' ',1)[0].split('-')
            return len(prefix)>=4 and all(i.isdigit() and int(i)>0 for i in prefix[1:4])
        try:wait_for(app,received,3)
        except AssertionError:raise AssertionError(('web click, wheel, selection',title(chrome),view,(vx,vy,vw,vh)))
        checks.append('Chrome page received native click, wheel and text selection: '+title(chrome))
        assert frame(3)==expected
        socket.close()
        checks.append('Browser compositor frames retained both test colors before and after capsule idle fade and after click, selection and scrolling.')


if __name__=='__main__':
    from run_isolated_test import assert_isolated
    desktop=assert_isolated()
    import dock as api
    from PyQt5.QtWidgets import QApplication
    from runtime_controller import RuntimeController
    from ui_style import shutdown_ui
    output=Path(sys.argv[-1])
    checks=[]
    runtime=None
    app=QApplication([]);app.setQuitOnLastWindowClosed(False)
    with tempfile.TemporaryDirectory(prefix='capsule-probe-',ignore_cleanup_errors=True) as profile:
        api.CONFIG_DIR=profile;api.CONFIG_PATH=str(Path(profile)/'config.json');api.LOG_PATH=str(Path(profile)/'dock.log')
        api.RUN_KEY=r'Software\BigFishDockpro_Test_'+desktop
        try:
            cfg=api.normalize_features(dict(api.DEFAULT_CONFIG,items=[],check_updates_on_start=False,hide_tray=True))
            dock=api.Dock(cfg,preview=True);tray=api.DockTray(dock);dock.tray=tray
            runtime=tray.runtime=RuntimeController(dock,tray,api)
            check(runtime,desktop,output,checks)
            result=dict(passed=True,checks=checks,desktop=desktop)
        except Exception:result=dict(passed=False,checks=checks,error=traceback.format_exc())
        finally:
            if runtime:runtime.close()
            shutdown_ui(app)
        (output/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    sys.exit(0 if result['passed'] else 1)
