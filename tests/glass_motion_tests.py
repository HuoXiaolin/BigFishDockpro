"""Exercise real Dock hit-testing, local deformation and finite glass feedback."""
import copy
import os
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from PyQt5.QtCore import QEvent, QEventLoop, QPoint, QPointF, QRectF, Qt, QTimer
from PyQt5.QtGui import QColor, QImage, QMouseEvent, QPainter, QPainterPath
from PyQt5.QtWidgets import QApplication, QPushButton, QWidget


def wait_ms(milliseconds):
    loop = QEventLoop()
    QTimer.singleShot(milliseconds,loop.quit)
    loop.exec_()


def move_pointer(widget, point, kind=QEvent.MouseMove, button=Qt.NoButton, buttons=Qt.NoButton):
    local = QPointF(point)
    event = QMouseEvent(kind, local, QPointF(widget.mapToGlobal(local.toPoint())), button, buttons, Qt.NoModifier)
    QApplication.sendEvent(widget, event)


def sample_dock(api):
    from appearance_presets import DOCK_PRESETS, PRESET_IDS
    cfg = api.normalize_features(copy.deepcopy(api.DEFAULT_CONFIG))
    cfg.update(DOCK_PRESETS[PRESET_IDS.index('liquid')][1])
    windows = Path(os.environ['SystemRoot'])
    entries = [('文件', 'explorer.exe'), ('记事本', 'System32/notepad.exe'),
               ('任务管理器', 'System32/taskmgr.exe'), ('远程桌面', 'System32/mstsc.exe')]
    items = [dict(name=name, path=str(windows/file)) for name, file in entries]
    items.insert(2, {'sep': True})
    cfg.update(items=items, sep_split=True, icon_size=42, show_name=True,
               dock_clock=False, dock_app_search=False, running_dots=False,
               position='bottom', screen_corners=False, motion_enabled=True, magnify=True)
    return api.Dock(cfg, preview=True)


def check_bump_settings(api, dock, checks):
    from settings_dialog import SettingsDialog
    tray = api.DockTray(dock)
    preview_images = []
    heights = []
    with tempfile.TemporaryDirectory() as root, patch.object(api, 'CONFIG_DIR', root), \
            patch.object(api, 'CONFIG_PATH', str(Path(root)/'config.json')), patch.object(api, '_config_store', None):
        for level in ('low', 'mid', 'high'):
            dialog = SettingsDialog(tray, api)
            try:
                dialog.reveal()
                field = dialog.fields['bump_level']
                previous = dock.cfg['bump_level']
                assert field.currentData() == previous
                field.setCurrentIndex(field.findData(level))
                preview_images.append(dialog.dock_preview.grab().toImage())
                assert dock.cfg['bump_level'] == previous
                dialog.save.click()
                assert dock.cfg['bump_level'] == level and api.load_config()['bump_level'] == level
                dock.stretch = dock.stretch_target = 1.
                dock.mouse_smooth = dock.rects[1][0]
                heights.append(dock.shape_paths()[0].boundingRect().height()-dock.bar_rect_f().height())
            finally:
                dialog.reject()
                dialog.deleteLater()
        assert preview_images[0] != preview_images[1] and preview_images[1] != preview_images[2]
        assert abs(heights[1] - dock.icon_size*.31) < .5
        assert heights[0] < .6*heights[1] and heights[2] > 1.5*heights[1], heights
        assert tray.set_bump('mid') and api.load_config()['bump_level'] == 'mid'
    tray.deleteLater()
    checks.append('Dock hover bulge: selected low, medium and high in Settings, verified three preview images, saved and reloaded the levels and measured their actual silhouettes. Medium retains the original arch.')


def check_dock_motion(api, checks):
    from PyQt5.QtGui import QEnterEvent
    dock = sample_dock(api)
    dock.show()
    try:
        with patch.dict(dock.cfg, blur_mode='smart'),patch.object(dock,'refresh_backdrop') as capture:
            pos = dock.bar_rect_f().center()
            dock.enterEvent(QEnterEvent(pos,pos,QPointF(dock.mapToGlobal(pos.toPoint()))))
            dock._refresh_when_still()
            assert dock._backdrop_pending and not capture.called
            dock.timer.stop()
            dock._refresh_when_still()
            assert not dock._backdrop_pending and capture.call_count==1
            dock.leaveEvent(QEvent(QEvent.Leave))
        check_bump_settings(api, dock, checks)
        for at_top in (False, True):
            dock.label_below = at_top
            dock.resize(dock.total_size())
            dock.stretch = dock.stretch_target = 1.
            dock._recalc(uniform=True)
            base = dock.bar_rect_f()
            for target in (1, 3):
                dock.mouse_x = dock.mouse_smooth = dock.rects[target][0]
                shapes = [shape.boundingRect() for shape in dock.shape_paths()]
                active = int(target > 2)
                assert len(shapes) == 2
                idle, wave = shapes[1-active], shapes[active]
                assert abs(idle.height()-base.height()) < .02
                assert wave.height() > idle.height()+3, (active, wave, idle)
                edge = 'top' if at_top else 'bottom'
                assert abs(getattr(wave,edge)()-getattr(base,edge)()) < .02
        # Check the painted silhouette, including both rounded ends of a split
        # segment. The full icon must sit under a broad crown at every size.
        for icon_size, magnify in ((26,False),(42,True),(68,True)):
            dock.cfg.update(icon_size=icon_size,magnify=magnify)
            dock.reload()
            for at_top in (False,True):
                dock.label_below=at_top
                dock.resize(dock.total_size())
                dock.stretch=dock.stretch_target=1.
                dock._recalc(uniform=True)
                for index in (0,1,3):
                    dock.hover_index=index
                    dock.mouse_x=dock.mouse_smooth=dock.rects[index][0]
                    dock._recalc(light=True)
                    for _ in range(42):
                        dock._motion_tick=time.perf_counter()-.016
                        dock._tick()
                    cx,w,h,anchor,_=dock.rects[index]
                    icon=dock.icon_feedback[index].rect(cx,w,h,anchor,at_top)
                    assert abs(icon.width()-dock.wave_width)<.5
                    path=dock.shape_paths()[int(index>2)]
                    bounds,base=path.boundingRect(),dock.bar_rect_f()
                    peak=bounds.height()-base.height()
                    def inside(offset, fraction):
                        y = base.bottom()+peak*fraction if at_top else base.top()-peak*fraction
                        return path.contains(QPointF(cx+offset*icon.width(),y))
                    assert peak>3 and inside(0,.97)
                    for side in (-.45,.45):
                        assert inside(side,.66) and not inside(side,.93), (icon_size,at_top,index,side,peak)
        dock.cfg.update(icon_size=42,magnify=True)
        dock.reload()
        dock.label_below = False
        dock.resize(dock.total_size())
        dock._recalc(uniform=True)
        center, width, _, by, _ = dock.rects[1]
        pos = QPoint(round(center), round(by-width/2))
        with patch.object(dock,'launch') as launch:
            move_pointer(dock,pos)
            wait_ms(95)
            assert dock.hover_index == 1 and dock.icon_feedback[1].hover > .20
            move_pointer(dock,pos,QEvent.MouseButtonPress,Qt.LeftButton,Qt.LeftButton)
            wait_ms(65)
            assert dock.pressed == 1 and dock.icon_feedback[1].press > .25
            move_pointer(dock,pos,QEvent.MouseButtonRelease,Qt.LeftButton)
            assert launch.call_count == 1 and dock.selected_item == ('entry',dock.items[1]['path']) and dock.icon_feedback[1].release == 1.
            QApplication.sendEvent(dock,QEvent(QEvent.Leave))
            wait_ms(680)
            assert dock.icon_feedback[1].release == 0 and not dock.timer.isActive()
        with patch.object(dock.extras,'activate') as activate:
            pt=dock.extras.rects()['quick'].center().toPoint()
            move_pointer(dock,pt)
            wait_ms(75)
            pt=dock.extras.rects()['quick'].center().toPoint()
            assert dock.icon_feedback['quick'].hover > .2
            move_pointer(dock,pt,QEvent.MouseButtonPress,Qt.LeftButton,Qt.LeftButton)
            move_pointer(dock,pt,QEvent.MouseButtonRelease,Qt.LeftButton)
            assert dock.selected_item == ('utility','quick')
            activate.assert_called_once_with('quick')
        checks.append('Dock: rounded summit and gradually lower shoulders across the painted width of 26/42/68 px icons, with and without magnification. Both dock edges, split ends, utility clicks, single launch and idle settling verified.')
    finally:
        dock.hide()
        dock.deleteLater()


def check_glass_feedback(checks):
    from display_animation import DisplayAnimation
    from types import SimpleNamespace
    from glass_feedback import attach, update_press_rims
    from liquid_lens import pointer_glint
    widget = QWidget()
    for hz, slots in ((60,12), (144,29), (0,12)):
        target = SimpleNamespace(screen=lambda: SimpleNamespace(refreshRate=lambda:hz))
        clock = DisplayAnimation(widget, target)
        clock.setDuration(200)
        clock.setStartValue(0.)
        clock.setEndValue(1.)
        clock.start()
        assert clock.slots == slots and clock.wake.isActive()
        clock.setCurrentTime(100)
        assert clock.currentValue() == .5
        clock.stop()
        assert not clock.wake.isActive()
        clock.start()
        clock.setCurrentTime(200)
        assert clock.currentValue() == 1. and not clock.wake.isActive()
    child = QPushButton('test',widget)
    widget.setGeometry(64,60,230,80)
    with patch.object(widget,'update') as redraw:
        update_press_rims(widget, 12)
        region, = redraw.call_args.args
        assert region.contains(QPoint(60,3)) and region.contains(QPoint(60,77))
        assert not region.contains(QPoint(60,40))
        update_press_rims(widget, 34)
        redraw.assert_called_with()
    child.setGeometry(20,12,90,30)
    state = attach(widget, {'motion_enabled':True})
    clicks = []
    child.clicked.connect(lambda:clicks.append(True))
    widget.show()
    wait_ms(30)
    try:
        rect = QRectF(widget.rect()).adjusted(1,1,-1,-1)
        path = QPainterPath()
        path.addRoundedRect(rect,16,16)
        bounds = widget.geometry(), child.geometry()
        point = child.rect().center()
        move_pointer(child,point,QEvent.MouseButtonPress,Qt.LeftButton,Qt.LeftButton)
        wait_ms(100)
        assert state.press > .75 and state.shell_path(path).boundingRect().height() < rect.height()-2
        move_pointer(child,point,QEvent.MouseButtonRelease,Qt.LeftButton)
        assert state.press_animation.duration() == 200 and clicks == [True]
        wait_ms(245)
        assert state.press == 0 and (widget.geometry(), child.geometry()) == bounds
        # Resolve a burst to the last position, not one paint per mouse packet.
        state.glint_period=.030
        state.last_glint=time.monotonic()
        with patch.object(widget,'update') as redraw:
            for x in range(30,200):
                move_pointer(widget,QPoint(x,3))
            assert state.glint_timer.isActive() and state.latest==QPointF(199,3)
            wait_ms(60)
            assert state.pointer==state.latest and not state.glint_timer.isActive()
            assert 0 < redraw.call_count < 6, redraw.call_count
            widget.resize(380,300)
            widget._glint_rim=(16,1)
            redraw.reset_mock()
            state.pointer=QPointF(180,150)
            state.glint_frame(QPointF(160,140))
            assert not redraw.called
            state.glint_frame(QPointF(20,3))
            damage,=redraw.call_args.args
            assert damage.contains(QPoint(20,3)) and not damage.contains(QPoint(80,50))
            state.latest=state.pointer
            state.last_glint=time.monotonic()
            move_pointer(widget,QPoint(170,4))
            assert state.glint_timer.isActive()
            widget.hide()
            assert not state.glint_timer.isActive()
            del widget._glint_rim
            widget.setGeometry(bounds[0])
            widget.show()
            wait_ms(40)
        checks.append('Mouse bursts coalesced, old rim cleaned, card interior untouched, pending glow stopped on hide')
        for x, y, opposite in ((105,1,(105,78)), (1,40,(228,40))):
            frame = QImage(widget.size(),QImage.Format_ARGB32_Premultiplied); frame.fill(Qt.transparent)
            p = QPainter(frame)
            pointer_glint(p,path,rect,QColor('#82aabd'),160,QPointF(x,y),1.)
            p.end()
            near, far = frame.pixelColor(x,y).alpha(), frame.pixelColor(*opposite).alpha()
            assert near>100 and far<5, (x,y,near,far)
        samples = []
        widget.capture_backdrop = lambda:samples.append(QPoint(state.sample_origin))
        start = widget.pos()
        for i in range(1,25):
            widget.move(start+QPoint(3*i,i))
            wait_ms(6)
        wait_ms(60)
        assert 2 <= len(samples) < 24 and samples[-1] == widget.mapToGlobal(QPoint())
        count=len(samples)
        wait_ms(70)
        assert len(samples)==count and not state.sample_timer.isActive()
        for name in ('watermark','spectrum','taskbar'):
            excluded = QWidget()
            excluded.setProperty('clickThroughKey',name)
            assert attach(excluded,{}) is None
        checks.append('Glass interaction: events on child controls, near-edge-only glint, shell-only pressure, 200 ms release; desktop moves sample mid-drag and at rest, no idle polling; spectrum and watermark excluded.')
    finally:
        widget.close()
        widget.deleteLater()
