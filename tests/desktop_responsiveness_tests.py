"""Focused tests for the desktop event loop and component process list."""
import os
import threading
import time
from unittest.mock import Mock, patch

from PyQt5.QtCore import QEventLoop, QProcess, QTimer, Qt
from PyQt5.QtWidgets import QWidget


def wait_until(complete):
    loop = QEventLoop()
    poll = QTimer(loop,interval=10)
    poll.timeout.connect(lambda: loop.quit() if complete() else None)
    poll.start()
    QTimer.singleShot(3000,loop.quit)
    loop.exec_()
    assert complete()


def check_sampling(runtime,app,checks):
    import contrast_sampler
    from component_contrast import content_contrast
    widget = QWidget()
    widget.resize(180,42)
    widget.show()
    app.processEvents()
    ui = threading.get_ident()
    updates, ticks, workers = [], [], []
    def slow(*args,**kwargs):
        workers.append(threading.get_ident())
        time.sleep(.16)
        return ((230,240,245),)*128

    with patch('window_backdrop.desktop_backdrop',return_value='dynamic'), \
            patch('desktop_underlay.window_samples',return_value=((10,20,25),)*128):
        content_contrast(widget,runtime.dock,dict(material='clear'),'auto',
                         lambda:updates.append(threading.get_ident()),regional=True)
    state=widget._content_contrast
    assert state.live
    state.timer.stop()
    beat=QTimer(widget,interval=8,timerType=Qt.PreciseTimer)
    beat.timeout.connect(lambda:ticks.append(time.monotonic()))
    try:
        with patch.object(contrast_sampler,'underlay_samples',slow):
            for _ in range(30):state.schedule_refresh()
            batch=app._contrast_sampler
            wait_until(lambda:bool(workers))
            beat.start()
            wait_until(lambda:batch.job is None)
            beat.stop()
            assert len(workers)==1 and workers[0]!=ui and updates==[ui]
            assert len(ticks)>=4 and state.timer.isActive(),len(ticks)
            assert state.surface_samples[0]==(230,240,245),state.surface_samples[0]
            state.timer.stop()
            state.schedule_refresh()
            wait_until(lambda:len(workers)>1)
            widget.hide()
            wait_until(lambda:batch.job is None)
            assert not state.timer.isActive() and state.sample_token is None and len(updates)==1
        # Exercise the native worker on the private test desktop as well.
        widget.show()
        state.timer.stop()
        state.schedule_refresh()
        wait_until(lambda:state.timer.isActive() and batch.job is None)
        assert state.sample_token is None
        checks.append(f'30 requests merged into one background sample. {len(ticks)} UI ticks during a 160 ms read. Hide discarded late results.')
    finally:
        widget.close()
        widget.deleteLater()


def check_components(runtime,app,output,checks):
    from component_process import watch_probe,member_identity
    from probe_lifecycle import start_native, release_native
    from resource_processes import Process,ProcessRanking
    main=os.getpid()
    pid=main+1000
    with patch('probe_lifecycle.subprocess.Popen') as launch, patch('probe_lifecycle.bind_child') as bind:
        child=launch.return_value
        child.pid=pid+50
        for mode,label in (('--weather-location-refresh','天气定位'),('--touchpad-events','触控板状态')):
            child.poll.return_value=None
            args=['DesktopResourceProbe.exe',mode]
            assert start_native(args) is child
            bind.assert_called_with(child.pid,child._handle)
            launch.assert_called_with(args)
            assert member_identity(child.pid,main,0,'DesktopResourceProbe')==(args[0],label)
            child.poll.return_value=0
            release_native(child)
            assert member_identity(child.pid,main,0,'DesktopResourceProbe')[1]=='硬件与设备检测'
    def row(offset,mb):
        return Process(main+offset,main if offset else main-1,100,'BigFishDockpro',1000,int(mb*2**20))
    records={p.pid:p for p in (row(0,75.3),row(-1,1),row(1000,22.5),row(1001,18.6),row(1002,8.3))}
    records[main+9]=row(9,13)._replace(name='other')
    records[main+10]=row(10,11)._replace(born=25)
    proc=QProcess()
    proc.setProgram('DesktopResourceProbe.exe')
    proc.setArguments(['--sensors'])
    watch_probe(proc)
    watch_probe(proc)
    with patch.object(proc,'processId',return_value=pid), patch('component_process.bind_child') as bind:
        proc.started.emit()
        bind.assert_called_once_with(pid)
    for i,image in enumerate(('DesktopResourceProbe','PresentMon','TranslucentTB',
                              'BigFishDeckBridge','DesktopFrameProbe','BigFishShellAppearance')):
        records[pid+i]=records.get(pid+i,row(1000+i,6.2))._replace(name=image)
    records[pid+6]=row(1006,12)._replace(name='TranslucentTB',parent=main+9)
    menu=runtime.dock.icon_context_menu(-1)
    try:
        with patch.object(ProcessRanking,'snapshot',return_value=records):
            action=next(a for a in menu.actions() if a.text()=='组件进程…')
            action.trigger()
            window=runtime.component_dialog
            app.processEvents()
            assert window.isVisible() and window.timer.isActive()
            window.reader.launcher=main-1
            window.refresh()
            window.reader.at-=1
            records[main]=records[main]._replace(ticks=497500)
            window.refresh()
            table=window.table
            group=table.topLevelItem(0)
            assert table.topLevelItemCount()==1 and group.isExpanded() and group.text(0)=='大肥鱼Dock (8)'
            rows={int(group.child(i).text(2)):(group.child(i).text(0),group.child(i).text(1)) for i in range(group.childCount())}
            assert rows=={main:('BigFishDockpro.exe','Dock 主界面'),main-1:('BigFishDockpro.exe','单文件启动器'),
                          pid:('DesktopResourceProbe.exe','硬件传感器'),pid+1:('PresentMon.exe','应用帧率采集'),
                          pid+2:('TranslucentTB.exe','任务栏美化'),pid+3:('BigFishDeckBridge.exe','AI 与媒体服务'),
                          pid+4:('DesktopFrameProbe.exe','桌面帧率采集'),pid+5:('BigFishShellAppearance.exe','系统外观服务')},rows
            with patch('resource_processes.executable_path',return_value=''):
                group_rows=window.reader.sample(time.monotonic())['members'][main]
                assert any(r[:2]==('PresentMon.exe · 应用帧率采集',pid+1) for r in group_rows)
            assert window.grab().save(str(output/'component-list.png'))
            table.setCurrentItem(window.by_pid[pid+1])
            proc.finished.emit(0,QProcess.NormalExit)
            assert member_identity(pid,main,main-1,'DesktopResourceProbe')==('DesktopResourceProbe.exe','硬件与设备检测')
            del records[pid]
            window.refresh()
            assert group.childCount()==7 and table.currentItem().text(2)==str(pid+1)
            group.setExpanded(False)
            window.refresh()
            assert not group.isExpanded()
            window.hide()
            assert not window.timer.isActive()
            window.close()
            wait_until(lambda:runtime.component_dialog is None)
            action.trigger()
            assert runtime.component_dialog.isVisible()
            runtime.component_dialog.close()
            assert runtime.component_dialog is None
    finally:
        menu.deleteLater()
        proc.deleteLater()
    checks.append('One group with original names and roles, PID selection and collapse state preserved, timer released on close.')


def check_links(runtime,checks):
    from capsule_indicators import Indicators
    from resource_deck import DeckBridge
    owner=runtime.resources
    indicators=Indicators(owner)
    indicators.selected=('bluetooth_link',)
    bridge=Mock(owner=owner,closed=False)
    indicators.link_timer.start()
    try:
        with patch.object(owner,'deck',bridge),patch.object(owner,'indicators',indicators), \
                patch.object(indicators,'standalone_links') as fallback,patch('probe_lifecycle.allowed',return_value=True):
            indicators.read_links()
            indicators.read_links()
            bridge.request_links.assert_called_once_with(1)
            msg={'type':'bluetooth-links','request':1,'devices':[{'id':'a','name':'耳机'}]}
            DeckBridge.accept(bridge,msg)
            assert indicators.values['bluetooth_link']==(('a','耳机'),)
            assert not indicators.bridge_timeout.isActive()
            indicators.read_links()
            DeckBridge.accept(bridge,msg)
            assert indicators.bridge_timeout.isActive()
            fallback.assert_not_called()
            DeckBridge.accept(bridge,dict(type='bluetooth-links',request=2,failed=True))
            fallback.assert_called_once()
            bridge.request_links.return_value=False
            indicators.read_links()
            assert fallback.call_count==2
            indicators.configure(())
            indicators.read_links()
            assert not indicators.bridge_timeout.isActive() and fallback.call_count==2
    finally:
        indicators.link_timer.stop()
        indicators.deleteLater()
    checks.append('Bluetooth shares the live bridge, rejects old replies and falls back if the service fails or is not enabled.')


def check_tray_frames(checks):
    import tray_animation as frames
    from resource_runner import tray_frame
    entered, release = threading.Event(),threading.Event()
    handles, delivered = [], []
    caller = threading.get_ident()

    def notify(action,arg):
        data = arg._obj
        delivered.append((action,data.hwnd,data.flags,data.icon,threading.get_ident()))
        entered.set()
        return release.wait(2)

    with patch.object(frames,'_notify',side_effect=notify), \
            patch.object(frames._user,'DestroyIcon',wraps=frames._user.DestroyIcon) as destroy:
        worker=frames.TrayFrames(123)
        try:
            assert worker.post(tray_frame('bird',0))
            wait_until(entered.is_set)
            for i in range(1,33):
                assert worker.post(tray_frame('bird',i%8))
                handles.append(worker.pending)
            assert len(delivered)==1 and len(worker.icons)==8 and not destroy.called
            release.set()
            wait_until(lambda:len(delivered)==2)
            assert all(row[:3]==(1,123,2) and row[4]!=caller for row in delivered)
            assert delivered[-1][3]==handles[-1]
        finally:
            release.set()
            worker.close()
            worker.thread.join(2)
        assert not worker.thread.is_alive() and not worker.post(tray_frame('bird',0))
        assert destroy.call_count==8 and not worker.icons
        assert {call.args[0] for call in destroy.call_args_list}==set(handles)
    checks.append('Slow tray simulation: 33 frames reuse 8 native icons, release each once and deliver the latest frame.')


def check_network_name(checks):
    from types import SimpleNamespace
    from device_status import DeviceStatus
    import ctypes
    reader=DeviceStatus(ctypes.windll.kernel32)
    key=bytes(range(16))
    wifi=SimpleNamespace(guid=key,alias='Wi-Fi',type=71)
    with patch('device_status.sys.getwindowsversion',return_value=SimpleNamespace(build=26100)), \
            patch('device_status.wlan_api',side_effect=AssertionError('Unexpected location access')), \
            patch.object(reader,'network_profile',side_effect=['无线网络','另一网络']) as profile:
        assert reader.connection_name(key,'Wi-Fi',1,True)==('Wi-Fi','无线网络')
        assert reader.active_links([wifi],2)==((key.hex(),'无线网络'),)
        assert reader.active_links([wifi],7)==((key.hex(),'另一网络'),)
        assert reader.connection_name(key,'Wi-Fi',8,True)==('Wi-Fi','另一网络')
        assert profile.call_count==2
    checks.append('Windows 11 network names refresh without requesting a BSSID or location access.')


def check_card_icons(checks):
    from PyQt5.QtGui import QImage
    from PyQt5.QtWidgets import QListWidget, QListWidgetItem
    from card_file_ui import FileNameDelegate
    from dock import IconProvider
    view=QListWidget()
    provider=IconProvider()
    delegate=FileNameDelegate(view,provider)
    view.setItemDelegate(delegate)
    item=QListWidgetItem('example',view)
    item.setData(Qt.UserRole+1,(__file__,24,False,None))
    index=view.model().index(0,0)
    ui=threading.get_ident()
    calls=[]
    entered,release=threading.Event(),threading.Event()
    def image(*args):
        calls.append(threading.get_ident())
        if len(calls)>1:
            entered.set()
            release.wait(2)
        result=QImage(24,24,QImage.Format_ARGB32_Premultiplied)
        result.fill(Qt.red if len(calls)==1 else Qt.blue)
        return result
    def color():
        return delegate.visible_icon(index).pixmap(24,24).toImage().pixelColor(0,0).name()
    try:
        with patch.object(provider,'shell_image',side_effect=image):
            assert color()=='#ff0000' and calls==[ui]
            key=next(iter(provider.shell_until))
            cost=provider.cache_bytes
            for cancel in (True,False):
                delegate.clear_cache()
                provider.shell_until[key]=0
                entered.clear()
                release.clear()
                assert color()=='#ff0000'
                wait_until(entered.is_set)
                assert calls[-1]!=ui and color()=='#ff0000'
                if cancel:delegate.clear_cache()
                release.set()
                wait_until(lambda:delegate.worker is None)
                if cancel:assert not delegate.icons
            assert color()=='#0000ff' and len(calls)==3
            assert provider.cache_bytes==cost and len(provider.cache)==len(provider.shell_until)==1
            provider.clear()
            assert not provider.cache_bytes and not provider.shell_until
    finally:
        release.set()
        delegate.clear_cache()
        view.deleteLater()
    checks.append('An expired card icon stays visible during a background Shell read. Folding cancels stale results.')


def run(runtime,app,output,checks):
    check_sampling(runtime,app,checks)
    check_components(runtime,app,output,checks)
    check_links(runtime,checks)
    check_tray_frames(checks)
    check_network_name(checks)
    check_card_icons(checks)
