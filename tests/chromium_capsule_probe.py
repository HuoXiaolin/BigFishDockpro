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
#text{font:32px Arial;position:fixed;inset:0;padding:40px}
#operations{position:fixed;top:150px;left:35px;display:flex}
#operations button{width:50px;height:32px}</style>
<div id=text>Chromium mouse selection and scrolling probe. Select these words.</div>
<div id=operations></div>
<script>
const seenCursors=[], movement=[];
for(const role of ['grab','grabbing','copy','alias','cell','col-resize','row-resize','zoom-in','zoom-out']){
  const b=document.createElement('button');
  b.textContent=b.style.cursor=role;
  b.onpointermove=e=>{
    seenCursors.push(getComputedStyle(b).cursor);
    if(b.hasPointerCapture(e.pointerId))movement.push(e.clientX);
  };
  if(role==='grab'){
    b.onpointerdown=e=>{b.setPointerCapture(e.pointerId);b.style.cursor='grabbing'};
    b.onpointerup=e=>{b.releasePointerCapture(e.pointerId);b.style.cursor='grab'};
  }
  operations.appendChild(b);
}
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
          '--start-maximized',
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
    from PyQt5.QtGui import QCursor,QImage
    from PyQt5.QtWebSockets import QWebSocket
    from PyQt5.QtNetwork import QAbstractSocket
    from PyQt5.QtWidgets import QApplication
    from desktop_panel_tests import wait_for
    from desktop_idle_fade import IDLE_MS, visible_opacity
    from resource_desktop_card import ResourceDesktopCard
    from ui_test_events import Events
    from window_layers import ForegroundLayers,TOPMOST,application_under,client_frame,is_topmost,native,restack
    from window_readback import rendered_colors
    app=QApplication.instance()
    service=runtime.resources
    cfg=service.cfg
    cfg.update(resource_enabled=True,resource_layer='top',resource_edge='free',resource_expand_mode='click',
               resource_collapsed=True,resource_edge_hide=False,resource_capsule_taskbar=False,resource_app_fold='ball',
               resource_fold='pill',resource_auto_hide=True,resource_compact_width=480,resource_compact_height=33,
               resource_face=True,resource_halo=True,resource_idle_fade=True,desktop_idle_fade_amount=50,
               resource_face_role='builtin-grokbot',resource_face_grok_mood='idle',resource_face_grok_color='black',
               desktop_idle_fade_mode='custom',component_idle_fade={'resource:resources':True},
               desktop_layer_mode='top',
               resource_backdrop_mode='dynamic',resource_content_mode='auto',resource_click_through=False,
               passthrough_mode='custom',passthrough_alt_unlock=True,component_passthrough={'resource':'apps'},
               watermark_enabled=True,watermark_text='Desktop test',watermark_mode='tile',watermark_layer='top',
               watermark_auto_contrast=True,watermark_opacity=10,watermark_idle_fade=False,
               motion_enabled=True)
    runtime.watermarks.sync()
    mark=runtime.watermarks.windows[app.primaryScreen()]
    assert mark.isVisible() and mark not in runtime.idle_fade.states
    runtime.foreground_layers=ForegroundLayers(runtime.dock,runtime.refresh_layers,runtime.top_windows)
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
        card=ResourceDesktopCard(service,'resources')
        try:
            card.sync_window()
            card.move(w.x()+190,w.y()+110)
            assert restack(int(card.winId()),TOPMOST)
            capsule_fade,card_fade=[runtime.idle_fade.states[component] for component in (w,card)]
            states = (capsule_fade,card_fade)
            started = time.monotonic()
            for state in states:
                state.interact()
            wait_for(app,lambda:all(state.factor==1. for state in states))
            assert all(state.delay.interval()==IDLE_MS==6000 for state in states)
            cx,cy,_,_=client_frame(chrome)
            scale=app.primaryScreen().devicePixelRatio()
            def hover_title(px,py):
                tx,ty=round(px*scale),round(py*scale)
                local=(tx&65535)|((ty&65535)<<16)
                screen=((tx+cx)&65535)|(((ty+cy)&65535)<<16)
                user.PostMessageW(chrome,0xa0,1,screen)  # WM_NCMOUSEMOVE
                user.PostMessageW(chrome,0x200,0,local)
                user.PostMessageW(chrome,0x2a1,0,local)  # WM_MOUSEHOVER
                Events.qWait(670)
                runtime.refresh_layers((chrome,),foreground_changed=False)
            for px,py in ((80,30),(161,67),(84,65)):
                hover_title(px,py)
                assert all(is_topmost(int(item.winId())) and item.windowOpacity()>.99 for item in (w,card))
            assert user.IsWindowVisible(chrome)
            try:
                wait_for(app,lambda:all(state.idle and state.factor==.5 for state in states),7)
            except AssertionError as exc:
                raise AssertionError(('idle over visible Chrome', [(s.idle,s.target,s.factor) for s in states])) from exc
            assert time.monotonic()-started >= IDLE_MS/1000
            assert all(abs(visible_opacity(item)-.5)<.01 for item in (w,card))
            check_faded_pixels(w,card,user,chrome,states,output,checks)
            # Title hover and changing which app is visible do not reset the
            # two inactivity states. Waking one is still a real input action.
            hover_title(80,30)
            hover_title(161,67)
            for show in (0,3):
                user.ShowWindow(chrome,show)
                runtime.refresh_layers((chrome,))
                Events.qWait(230)
                assert all(state.idle and state.factor==.5 for state in states)
            wait_for(app,lambda:edge.over_app and edge.fraction==0. and edge.visible_ball is not None)
            marker = w.mask().boundingRect().center()
            cursor = w.mapToGlobal(marker)
            x,y,width,height = client_frame(hwnd)
            hit_point = W.POINT(x+int((marker.x()+.5)*width/w.width()),y+int((marker.y()+.5)*height/w.height()))
            with patch('window_layers.alt_pressed',return_value=True), \
                 patch('window_layers.cursor_position',return_value=hit_point), patch.object(QCursor,'pos',return_value=cursor):
                policy.update_pointer()
                wait_for(app,lambda:capsule_fade.factor==1.)
                assert capsule_fade.delay.isActive() and card_fade.idle and card_fade.factor==.5
            checks.append('Above visible Chrome, the topmost capsule and desktop card each idle for six seconds before fading to 50%. Title hover and window switches keep their fade stable; Alt under the capsule wakes only that component.')
        finally:
            card.hide()
            card.deleteLater()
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
        def evaluate(seq,expression):
            socket.sendTextMessage(json.dumps(dict(id=seq,method='Runtime.evaluate',
                                                  params={'expression':expression,'returnByValue':True})))
            wait_for(app,lambda:seq in messages,4)
            return messages[seq]['result']['result']['value']
        roles=evaluate(4,"Array.from(operations.children,b=>{let r=b.getBoundingClientRect();return [b.style.cursor,r.x+r.width/2,r.y+r.height/2]})")
        for role,px,py in roles:
            send(0x200,0,px,py)
            assert edge.fraction==0. and edge.over_app and mark.isVisible()
        _,px,py=roles[0]
        send(0x200,0,px,py)
        send(0x201,1,px,py)
        for dx in (8,45,95):send(0x200,1,px+dx,py)
        send(0x202,0,px+95,py)
        cursors,drag=evaluate(5,'[Array.from(new Set(seenCursors)),movement]')
        assert {r[0] for r in roles} <= set(cursors) and len(set(drag))>=2,(cursors,drag)
        assert edge.over_app and edge.visible_ball is not None and mark.isVisible() and mark.windowOpacity()==1.
        checks.append('Native web-view mouse moves crossed nine Chromium CSS cursor roles. A grab changed to grabbing, kept pointer capture across neighboring controls and ended with the capsule folded and tiled watermark visible.')
        # The pointer is geometrically inside the expanded panel while the browser
        # receives it. A stale Enter must neither hold the panel open nor reopen it.
        with patch.dict(cfg,motion_enabled=False,resource_expand_mode='hover'):
            service.fold(False,automatic=True)
            cursor=w.geometry().center()
            with patch.object(QCursor,'pos',return_value=cursor):
                w.outside_since=None
                w.fold_idle()
                assert w.outside_since is not None, 'Browser-owned pointer held open an expanded capsule'
                wait_for(app,lambda:service.compact and edge.visible_ball is not None and edge.fraction==0.,5)
                from PyQt5.QtCore import QEvent
                app.sendEvent(w,QEvent(QEvent.Enter))
                w.expand_hover()
                assert service.compact and edge.target==0.
        checks.append('An expanded capsule with a browser-owned pointer inside its rectangle automatically returns to the ball; a stray enter does not open it again.')
        check_title_preview(runtime,w,mark,chrome,user,socket,output,checks)
        socket.close()
        checks.append('Browser compositor frames retained both test colors before and after capsule idle fade and after click, selection and scrolling.')


def check_faded_pixels(capsule, card, user, chrome, states, output, checks):
    from PyQt5.QtCore import QPoint, QRect, QRectF, Qt
    from PyQt5.QtGui import QCursor
    from PyQt5.QtWidgets import QLabel
    from ui_test_events import Events
    from window_layers import client_frame, native

    marker = capsule.edge_reveal.visible_ball
    assert marker is not None
    chip = QLabel(card)
    chip.setStyleSheet('background: #e0245c; border: none;')
    chip.setAttribute(Qt.WA_TransparentForMouseEvents)
    chip.setGeometry(145, 6, 20, 16)
    chip.show()
    chip.raise_()
    view = user.FindWindowExW(chrome,None,'Chrome_RenderWidgetHostHWND',None)
    vx,vy,width,height = client_frame(view)
    assert width>32 and height>280
    px = width - 30
    records = []

    def input_at(message, flags, py):
        tx,ty = vx+px,vy+py
        assert native().GetAncestor(native().WindowFromPoint(W.POINT(tx,ty)),2)==chrome
        assert user.PostMessageW(view,message,flags,(px&65535)|((py&65535)<<16))
        return QPoint(tx,ty)

    def observe(phase):
        frame = capsule.grab().toImage()
        area = marker.geometry()
        dpr = frame.devicePixelRatioF()
        image = frame.copy(QRectF(area.x()*dpr,area.y()*dpr,area.width()*dpr,area.height()*dpr).toAlignedRect())
        alphas = [image.pixelColor(x,y).alpha() for y in range(image.height()) for x in range(image.width())]
        color = card.grab(QRect(chip.geometry().center(),chip.size()/2)).toImage().pixelColor(0,0)
        records.append(dict(phase=phase, ball_alpha=max(alphas), card=color.getRgb(),
                            native_opacity=[state.parent().windowOpacity() for state in states],
                            fade=[state.factor for state in states], ball=capsule.edge_reveal.fraction))

    try:
        for py in (110, 150, 190, 230, 270, 230, 190, 150, 110):
            pointer = input_at(0x200,0,py)
            # Keep the real face animation moving without touching the input desktop.
            with patch.object(QCursor,'pos',return_value=pointer):
                capsule.liquid.watch_face()
                chip.update(QRect(0,0,9,9))
                Events.qWait(35)
                observe('moving')
        Events.qWait(520)
        observe('stopped')
        input_at(0x201,1,110)
        input_at(0x202,0,110)
        Events.qWait(70)
        observe('click')
        assert all(126 <= row['ball_alpha'] <= 128 and 126 <= row['card'][3] <= 128
                   and max(abs(a-b) for a,b in zip(row['card'],(224,36,92)))<=2
                   and row['native_opacity']==[1.,1.] and row['fade']==[.5,.5] and row['ball']==0.
                   for row in records), records
        checks.append('The folded GrokBot and a colored card retain half-alpha ARGB pixels during vertical Chrome mouse moves, after stopping, and after a page click, with one constant native opacity.')
    finally:
        (output/'faded-pixels.json').write_text(json.dumps(records,indent=2),encoding='utf-8')
        chip.deleteLater()


def check_title_preview(runtime, capsule, mark, chrome, user, socket, output, checks):
    from PyQt5.QtCore import QEvent, QObject, QPoint
    from PyQt5.QtWidgets import QApplication
    from desktop_idle_fade import visible_opacity
    from desktop_panel_tests import wait_for
    from screen_layout import capture, screen_records
    from ui_test_events import Events
    from window_layers import client_frame, covers_above, native, owner_of, window_class

    app=QApplication.instance()
    edge=capsule.edge_reveal
    cfg=runtime.dock.cfg
    # Put the folded ball inside an actual inactive-tab preview. Give the
    # watermark the same whole-monitor geometry as a user's tiled overlay.
    cfg['resource_layout']=capture([30,80,240,33],screen_records())
    capsule.reposition()
    socket.sendTextMessage(json.dumps(dict(id=10,method='Target.createTarget',
                                          params={'url':'data:text/html,<title>Second tab</title>'})))
    Events.qWait(550)
    hwnd, watermark=int(capsule.winId()),int(mark.winId())
    cx,cy,_,_=client_frame(chrome)
    scale=app.primaryScreen().devicePixelRatio()
    trace=[]
    # The compositor of a non-input desktop cannot report the physical mouse
    # on the user's desktop. Exercise exactly the shape/position samples that
    # the Win32 observer passes to the renderer, over a real painted glyph.
    watcher=runtime.foreground_layers.overlays
    tile=min(mark.tiles,key=lambda t:(t.center()-mark.rect().center()).manhattanLength()).toAlignedRect()
    glyph=mark.grab(tile).toImage()
    alpha=max(glyph.pixelColor(x,y).alpha() for x in range(glyph.width()) for y in range(glyph.height()))
    assert alpha==round(255*cfg['watermark_opacity']/100) and not mark.mask().isEmpty()
    mx,my,mw,mh=client_frame(watermark)
    pos=(mx+round((tile.center().x()+.5)*mw/mark.width()),my+round((tile.center().y()+.5)*mh/mark.height()))
    with patch.object(mark,'update',wraps=mark.update) as update:
        watcher.cursor=None
        watcher.cursor_changed(100,pos)
        watcher.cursor_changed(100,pos)
        assert not update.called
        watcher.cursor_changed(101,pos)
        damaged=update.call_args.args[0].boundingRect()
        assert damaged.contains(tile.center()) and damaged.width()<mark.width()/2 and damaged.height()<mark.height()/2
    Events.qWait(75)
    assert glyph==mark.grab(tile).toImage() and edge.fraction==0. and mark.windowOpacity()==1.
    checks.append('A cursor-handle change repaints only the intersecting tile area; unchanged handles issue no repaint. The rendered watermark glyph retains its color and 10% alpha.')
    from desktop_underlay import _exposed_colors
    local_points=[QPoint(x,tile.center().y()) for x in range(mark.width()//5,4*mark.width()//5,19)]
    blank=[(mx+int((p.x()+.5)*mw/mark.width()),my+int((p.y()+.5)*mh/mark.height()))
           for p in local_points if not mark.mask().contains(p)]
    assert len(blank)>3
    with patch('desktop_underlay.cursor_position',return_value=W.POINT(*blank[0])), \
         patch('desktop_underlay._colors',side_effect=lambda hwnd,points:[(36,68,132)]*len(points)):
        exposed={p for p,_ in _exposed_colors(chrome,(mx,my,mx+mw,my+mh),[pos,*blank])}
        assert pos not in exposed and blank[0] not in exposed and exposed.intersection(blank),exposed
    checks.append('Real HWND regions expose gaps between tiled stamps for Chromium contrast sampling. The painted stamp and the cursor footprint are excluded from screen readback.')

    class Watch(QObject):
        def eventFilter(self, widget, event):
            if event.type() in (QEvent.Hide,QEvent.Show):
                trace.append(('visibility',widget is mark,event.type()))
            return False
    watch=Watch()
    for window in (mark,capsule):window.installEventFilter(watch)

    def hover(px,py):
        dx,dy=round(px*scale),round(py*scale)
        local=(dx&65535)|((dy&65535)<<16)
        screen=((cx+dx)&65535)|(((cy+dy)&65535)<<16)
        user.PostMessageW(chrome,0xa0,1,screen)
        user.PostMessageW(chrome,0x200,0,local)
        user.PostMessageW(chrome,0x2a1,0,local)
    def popup():
        api=native()
        window=api.GetTopWindow(None)
        while window:
            if (api.IsWindowVisible(window) and owner_of(window)==chrome and
                    window_class(window).startswith('Chrome_WidgetWin_')):
                return window
            window=api.GetWindow(window,2)
        return None
    try:
        wait_for(app,lambda:edge.over_app and edge.fraction==0. and edge.visible_ball is not None)
        for px,py in ((80,30),(161,67),(80,30)):
            hover(360,110)
            Events.qWait(300)
            hover(px,py)
            wait_for(app,popup,3)
            Events.qWait(130)
            active=popup()
            assert active,('preview closed before observation',px,py)
            trace.append(dict(title=[px,py],popup=hex(active),capsule_covered=covers_above(active,hwnd),
                              watermark_covered=covers_above(active,watermark),ball=edge.fraction,
                              over_app=edge.over_app,watermark_opacity=mark.windowOpacity(),
                              capsule_opacity=visible_opacity(capsule)))
        assert all(isinstance(item,dict) and not item['capsule_covered'] and not item['watermark_covered']
                   and item['ball']==0. and item['over_app'] and item['watermark_opacity']==1. for item in trace),trace
        checks.append('Real Chrome inactive-tab and toolbar previews leave the folded capsule and tiled watermark visible in their topmost layer, with stable native handles and no show/hide cycle.')
    finally:
        (output/'title-overlays.json').write_text(json.dumps(trace,indent=2),encoding='utf-8')
        for window in (mark,capsule):window.removeEventFilter(watch)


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
