"""Taskbar media transport and centered glyphs in verified simulated slots."""
import copy,time
from unittest.mock import patch
from PyQt5.QtCore import Qt,QRect,QPointF,QEvent,QRectF,QObject
from PyQt5.QtGui import QMouseEvent,QPixmap,QColor,QPainter


def fullscreen_round_trip(runtime, app, bar, checks):
    """A hidden Explorer bar keeps its verified monitor, page, and live collectors."""
    from PyQt5.QtWidgets import QApplication
    from desktop_panel_tests import wait_for
    service = runtime.resources
    strip = service.strip
    place = strip.placement
    cfg = service.cfg
    cfg.update(resource_task_music=False, resource_task_metrics=['cpu','gpu','memory','network','fps'])
    bar = dict(bar, screen=QApplication.primaryScreen().name())
    cfg['resource_taskbar_anchor'] = {'screen':bar['screen'], 'ratio':1.}
    slot = QRect(bar['rect'].left()+8, bar['rect'].top()+2, 82, bar['rect'].height()-4)
    place.target = bar
    place.accept(bar, place.ratio, slot)
    service.sync()
    service.accept_sample(dict(time=time.monotonic(), cpu=36, gpu=17, memory=(48.,8,16), network=(2048,1024)))
    strip.grab()
    assert strip.page_count >= 2
    strip.page = 1
    saved = (int(strip.winId()), strip.geometry(), strip.page, copy.deepcopy(strip.cells))
    shifted = dict(bar, rect=bar['rect'].translated(0, 19))
    other = dict(bar, screen='another-display', hwnd=9)
    visibility = []

    class WatchVisibility(QObject):
        def eventFilter(self, widget, event):
            if event.type() in (QEvent.Show,QEvent.Hide):
                visibility.append(event.type())
            return False

    watcher = WatchVisibility(strip)
    strip.installEventFilter(watcher)
    # Patch foreground detection and Explorer enumeration only. The real
    # resource service, QWidget, sampler demand and placement logic are used.
    with patch.object(runtime, 'auto_game', False), patch.object(runtime, 'game_active', False), \
         patch.object(place, 'bars') as bars, patch.object(place, 'query') as query, \
         patch('resource_taskbar.fullscreen_window') as cover, \
         patch('resource_taskbar.same_monitor', side_effect=lambda hwnd, taskbar: hwnd in (11, 12) and taskbar==bar['hwnd']):
        for layer in ('bottom','top'):
            cfg['resource_taskbar_layer'] = layer
            bars.return_value = [bar]
            cover.return_value = 0
            place.shell_changed()
            for hwnd in (11, 12):
                cover.return_value = hwnd
                bars.return_value = [other]
                place.shell_changed()
                runtime.auto_game = runtime.game_active = True
                service.sync(fullscreen_transition=True)
                place.accept_probe(bar, place.ratio, {'ok':True,'blocks':[[0,740,1366,784]]})
                assert service.strip is strip and strip.isVisible() == (layer == 'top')
                assert strip.monitoring() and {'cpu','memory','network'} <= service.active_keys()
                assert place.slot == slot and place.target == bar and strip.page == 1
                if hwnd == 11:
                    # A desktop foreground event between the two fullscreen windows is transient.
                    cover.return_value = 0
                    bars.return_value = [shifted,other]
                    place.shell_changed()
                    assert strip.isVisible() == (layer == 'top')
            visibility.clear()
            cover.return_value = 0
            bars.return_value = [shifted,other]
            place.shell_changed()
            assert strip.isVisible() == (layer == 'top') and strip.monitoring()
            bars.return_value = [other]
            place.shell_changed()
            assert strip.isVisible() == (layer == 'top') and place.target == bar
            bars.return_value = [bar]
            place.shell_changed()
            runtime.auto_game = runtime.game_active = False
            service.sync(fullscreen_transition=True)
            wait_for(app, lambda: place.pending_bar is None)
            strip.grab()
            assert strip.isVisible() and service.strip is strip
            assert visibility == ([QEvent.Show] if layer=='bottom' else [])
            assert (int(strip.winId()),strip.geometry(),strip.page,strip.cells) == saved
            # Once visible the same widget stays visible if Explorer briefly slides or hides the bar again.
            visibility.clear()
            for transient in ([shifted,other], [other], [bar]):
                bars.return_value=transient
                place.shell_changed()
                assert strip.isVisible() and strip.geometry() == saved[1]
            assert not visibility and place.target == bar
            query.assert_not_called()
        # Another display's fullscreen window leaves this monitor interactive.
        cover.return_value = 13
        place.shell_changed()
        assert strip.isVisible() and not place.fullscreen
        # Explorer really recreating the taskbar must trigger slot verification.
        bars.return_value = [dict(bar, hwnd=99)]
        place.shell_changed()
        query.assert_called_once()
    strip.removeEventFilter(watcher)
    checks.append('Taskbar monitor survives fullscreen handoffs, a sliding/hidden Explorer bar and return with a single show for the bottom layer, no hide for the top layer, and no loss of its slot, widget, page, cells or sampling. Explorer recreation rechecks placement.')


def check_column_limit(strip, checks):
    from taskbar_readout import parameter_pages
    assert parameter_pages([74]*13,500,4)==[(0,6,464),(6,12,464),(12,13,74)]
    assert parameter_pages([247,249,3,525],500,4)==[(0,2,500),(2,3,3),(3,4,500)]
    original=strip.geometry(),strip.cells,strip.page,strip.page_count,strip.device_variants
    try:
        with patch.dict(strip.service.cfg,resource_task_music=False,resource_task_threshold=False,resource_task_font=11), \
             patch.object(strip,'vertical',return_value=False):
            strip.device_variants={}
            strip.cells=[((f'P{i}','12%','cpu',12,''),None) for i in range(13)]
            strip.resize(640,44);strip.page=0
            strip.grab();assert strip.page_count==3 and len(strip.text_bounds)==6
            strip.page=2;strip.grab();assert len(strip.text_bounds)==1
            strip.page=0;strip.resize(94,44);strip.grab()
            assert strip.page_count>3 and 0<len(strip.text_bounds)<6
            strip.cells=[(('Wide'*60,'12%','cpu',12,''),None)]
            assert strip.edge_padding()==2
            assert strip.preferred_width(strip.cells)==504
            strip.resize(640,44);strip.grab()
            assert len(strip.text_bounds)==1 and strip.text_bounds[0].width()==500
    finally:
        bounds,strip.cells,strip.page,strip.page_count,strip.device_variants=original
        strip.setGeometry(bounds)
    checks.append('Horizontal taskbar: real paints cap the parameter area at 500 logical pixels and six columns; 13 short columns make 6/6/1 and narrower slots paginate earlier.')


def check_background_ink(strip,bar,output):
    from background_contrast import contrast, rgb as rgb_values
    from resource_status import value_shade, threshold, transfer_inks
    from taskbar_readout import light_readout_accent, readable_accent
    dock=strip.service.runtime.dock
    frames={int(strip.winId()):(2050,42,300,40),bar['hwnd']:(1800,40,1200,44)}
    original=strip.geometry(),strip.cells,strip.surface_rgb,strip.surface_bar
    try:
        with patch.object(dock,'preview',False),patch.dict(strip.service.cfg,adaptive_text_material=True,resource_task_content_mode='auto',taskbar_mode='system',
                resource_task_font=14,resource_limits={},resource_rate_bands={}),patch('window_layers.client_frame',side_effect=frames.get), \
                patch('window_layers.native') as native,patch('taskbar_surface.composed_samples') as sample:
            native.return_value.WindowFromPoint.return_value=bar['hwnd']
            native.return_value.GetAncestor.return_value=bar['hwnd']
            strip.resize(300,40)
            upload=round(1.3*2**20)
            strip.cells=[(('CPUT','70.4°C','cpu_temp',70.4,''),('GPUT','53.5°C','gpu_temp',53.5,'')),
                         (('MEM','90%','memory',90,''),('FPS','44','fps',44,'')),
                         (('↑','1.3M/s','net_up',upload,''),('↓','11K/s','net_down',11*1024,''))]
            snapshots=[]
            for label,rgb,ink in (('dark',(67,49,151),'#ffffff'),('light',(223,226,247),'#000000'),
                                  ('cyan',(18,143,206),'#000000'),('desktop-blue',(24,169,248),'#000000'),
                                  ('white',(250,249,245),'#000000')):
                light=ink=='#000000'
                blue_surface=label in ('cyan','desktop-blue')
                strip.service.cfg['resource_task_font']=8 if label=='desktop-blue' else 14
                sample.return_value=(rgb,)*18
                strip.refresh_surface()
                assert strip.surface_rgb==rgb
                points=sample.call_args.args[0]
                assert len(points)==18 and {y for x,y in points}=={41,82}
                with patch.dict(strip.service.cfg,resource_task_threshold=False):
                    plain=strip.grab().toImage()
                    assert strip.foreground_ink==ink
                shades=[threshold(n,100,light) for n in (70.4,53.5,90)]
                arrow,number=transfer_inks(strip.service,'net_up',upload,light)
                assert arrow==number and QColor(number).hslHue()-QColor(shades[0]).hslHue()>15
                assert number!=transfer_inks(strip.service,'net_up',upload,light,False)[1]
                shades.extend((number,value_shade(strip.service,'net_down',11*1024,light)))
                painted={}
                draw_text=QPainter.drawText
                def record_text(painter,*args):
                    painted[args[-1]]=painter.pen().color().name()
                    return draw_text(painter,*args)
                with patch.object(QPainter,'drawText',record_text):
                    colored=strip.grab().toImage()
                assert painted['44']==painted['↓'] and painted['FPS']==ink,(label,painted)
                pixels={colored.pixelColor(x,y).name() for x in range(colored.width()) for y in range(colored.height())
                        if colored.pixelColor(x,y).alpha()>245}
                for shade in shades:
                    if light:
                        adapted=light_readout_accent(shade,rgb)
                        source,actual=QColor(shade),QColor(adapted)
                        assert abs(source.hsvHue()-actual.hsvHue())<=(25 if blue_surface else 4)
                        assert actual.saturationF()>.73
                    else:
                        adapted=readable_accent(shade,rgb,False)
                    if blue_surface:
                        channels=rgb_values(adapted)
                        assert max(channels)-min(channels)>=115 and contrast(rgb,adapted)>=1.8,(label,shade,adapted)
                    else:
                        assert contrast(rgb,adapted)>=4.5,(label,shade,adapted)
                    # At 8 px even the centers of thin strokes can be antialiased.
                    assert any(max(abs(a-b) for a,b in zip(rgb_values(pixel),rgb_values(adapted)))<=18 for pixel in pixels),(label,shade,adapted)
                assert colored!=plain and ink in pixels
                # Digits and arrows may change color. Every pixel outside the
                # original text must still reveal the taskbar, including gaps.
                assert not any(colored.pixelColor(x,y).alpha()>10 and plain.pixelColor(x,y).alpha()<=1
                               for y in range(plain.height()) for x in range(plain.width()))
                if light:
                    levels=[light_readout_accent(threshold(n,100,True),rgb) for n in (5,30,55)]
                    assert len(set(levels))==3
                colored.setDevicePixelRatio(1.)
                canvas=QPixmap(colored.size());canvas.fill(QColor(*rgb));p=QPainter(canvas)
                p.drawImage(0,0,colored);p.end()
                assert canvas.save(str(output/f'taskbar-contrast-{label}.png'))
                snapshots.append(canvas)
                if label=='desktop-blue':
                    from PyQt5.QtGui import QLinearGradient
                    reading_cells=strip.cells
                    strip.cells=[(('CPUT','60°C','cpu_temp',60,''),('CPUP','32.27W','cpu_power',32.27,'')),
                                 (('GPUT','48°C','gpu_temp',48,''),('GPUP','1.09W','gpu_power',1.09,'')),
                                 (('MEM','48.1%','memory',48.1,''),('FPS','48','fps',48,'')),
                                 (('↑','5K/s','net_up',5120,''),('↓','15K/s','net_down',15360,''))]
                    with patch.dict(strip.service.cfg,resource_limits={'cpu_power':100,'gpu_power':100}):
                        strip.resize(214,38)
                        screenshot=strip.grab()
                        screenshot.setDevicePixelRatio(1)
                        comparison=QPixmap(screenshot.size())
                        gradient=QLinearGradient(0,0,comparison.width(),0)
                        gradient.setColorAt(0,QColor(12,180,250))
                        gradient.setColorAt(1,QColor(5,146,244))
                        painter=QPainter(comparison)
                        painter.fillRect(comparison.rect(),gradient)
                        painter.drawPixmap(0,0,screenshot)
                        painter.end()
                        assert comparison.save(str(output/'taskbar-cyan-8px.png'))
                    strip.cells=[(('FPS','0','fps',0,''),('FPS','—','fps',None,''))]
                    with patch.object(QPainter,'drawText',record_text):
                        strip.grab()
                        assert painted['0']==painted['↓'] and painted['—']==painted['FPS']==ink
                        with patch.dict(strip.service.cfg,resource_task_threshold=False):
                            strip.grab()
                            assert painted['0']==ink
                    strip.cells=reading_cells
                    strip.resize(300,40)
            comparison=QPixmap(snapshots[0].width(),sum(image.height() for image in snapshots));p=QPainter(comparison)
            for idx,image in enumerate(snapshots):p.drawPixmap(0,idx*image.height(),image)
            p.end();assert comparison.save(str(output/'taskbar-upload-colors.png'))
            cfg=strip.service.cfg
            for mode,theme,ink in [('dark','light','#ffffff'),('light','dark','#000000'),
                                   ('app','dark','#ffffff'),('app','light','#000000')]:
                with patch.dict(cfg,resource_task_content_mode=mode,theme=theme):
                    sample.reset_mock()
                    strip.refresh_surface()
                    image=strip.grab().toImage()
                    assert strip.foreground_ink==ink
                    expected=threshold(90,100,ink=='#000000')
                    if ink=='#000000':expected=light_readout_accent(expected)
                    assert any(image.pixelColor(x,y).name()==expected for x in range(image.width()) for y in range(image.height()))
                    sample.assert_not_called()
            with patch.dict(cfg,taskbar_mode='color',taskbar_color='#181c22',taskbar_opacity=90):
                strip.refresh_surface()
                assert strip.surface_rgb==(24,28,34)
                with patch.dict(cfg,adaptive_text_material=False),patch('desktop_underlay.underlay_samples',return_value=[(241,240,239)]*9):
                    strip.refresh_surface()
                    assert strip.surface_rgb==(241,240,239)
    finally:
        bounds,strip.cells,strip.surface_rgb,strip.surface_bar=original
        strip.setGeometry(bounds)


def run(api,runtime,app,output,checks):
    from resource_options import DEFAULTS
    from resource_taskbar import Placement,free_slot
    cfg=runtime.dock.cfg;before=copy.deepcopy(cfg);service=runtime.resources
    bar=dict(rect=QRect(0,740,1366,44),screen='taskbar-design-test',hwnd=1,map=(0,0,0,0,1,1))
    def query(place,b,ratio):place.accept(b,ratio,free_slot(b['rect'],[QRect(0,740,250,44),QRect(1120,740,246,44)],ratio,wanted=place.window.preferred_width()))
    try:
        cfg.update(copy.deepcopy(DEFAULTS));cfg.update(resource_taskbar=True,resource_task_music=True,resource_enabled=False,resource_ai=False,resource_music=False,resource_lyrics=False,taskbar_text_mode='light')
        with patch.object(Placement,'bars',return_value=[bar]),patch.object(Placement,'query',query),patch('taskbar_text.read_mode',return_value=0):
            service.sync();strip=service.strip;bridge=service.deck
            assert bridge and bridge.signature[2] and not bridge.signature[0] and not service.window
            service.sensors.values={key:dict(label=label,source='测试传感器',value=value) for key,label,value in
                                   [('cpu_temp','CPU 温度',76.6),('gpu_temp','GPU 温度',52.5),('cpu_power','CPU 功耗',18.61),('gpu_power','GPU 功耗',1.49)]}
            service.fps.value=14;service.fps.name='测试播放器'
            service.accept_sample(dict(time=time.monotonic(),memory=(76.2,12,16),network=(7*1024,995*1024)))
            media=dict(type='media',tracks=[dict(id='test',source='测试播放器',title='Easy Story')],track=dict(id='test',title='Easy Story',artist='隔离测试',state='Playing',duration=200,position=100,canToggle=True,canPrevious=True,canNext=True,canSeek=True))
            bridge.accept(media)
            bridge.cover=QPixmap(48,48);bridge.cover.fill(QColor('#b79273'));bridge.levels=[.2,.6,.9,.8,.5,.4,.3,.6]
            strip.placement.check();app.processEvents();strip.refresh();assert strip.width()<480 and strip.shows_wave() and bridge.signature[5]
            for size in (2,4,6,8,11,18,24):
                cfg['resource_task_font']=size;strip.refresh();app.processEvents();strip.grab()
                assert {'Previous','PlayPause','Next','seek'}<=strip.media_actions.keys(),(size,strip.width(),strip.media_actions,__import__('taskbar_media').layout(strip))
                text=QRectF()
                for rect in strip.text_bounds:text=text.united(rect);assert QRectF(strip.rect()).contains(rect)
                assert abs(text.center().y()-strip.height()/2)<=1
                assert all(abs(rect.center().y()-strip.height()/2)<=1 for rect in strip.media_bounds)
                canvas=QPixmap(strip.size()*strip.devicePixelRatioF());canvas.setDevicePixelRatio(strip.devicePixelRatioF());canvas.fill(QColor('#202b3b'))
                painter=QPainter(canvas);strip.render(painter);painter.end();canvas.save(str(output/f'taskbar-media-centered-{size}.png'))
            # Actual occupied width shrinks with text AND enabled music parts.
            shrink=[]
            for size in (11,8,6,4,2):
                cfg['resource_task_font']=size;strip.refresh();strip.placement.check();app.processEvents();strip.grab()
                assert strip.effective_font==size and strip.page_count==1
                shrink.append(strip.width());strip.grab().save(str(output/f'taskbar-shrink-{size}.png'))
            assert all(a>b for a,b in zip(shrink,shrink[1:])),shrink
            cfg['resource_task_font']=24;strip.refresh();strip.placement.check();app.processEvents();strip.grab()
            def click(point):
                for kind,buttons in [(QEvent.MouseButtonPress,Qt.LeftButton),(QEvent.MouseButtonRelease,Qt.NoButton)]:
                    app.sendEvent(strip,QMouseEvent(kind,QPointF(point),QPointF(strip.mapToGlobal(point.toPoint())),Qt.LeftButton,buttons,Qt.NoModifier))
            with patch.object(bridge,'send') as send:
                click(strip.media_actions['PlayPause'].center());send.assert_called_with(op='PlayPause',id='test')
                click(strip.media_actions['Next'].center());send.assert_called_with(op='Next',id='test')
                click(strip.media_actions['seek'].center());assert send.call_args.kwargs['op']=='seek' and .49<=send.call_args.kwargs['fraction']<=.51
            # Keep a press tied to the original button/source while samples change.
            point=strip.media_actions['PlayPause'].center();old_rect=QRect(strip.geometry())
            app.sendEvent(strip,QMouseEvent(QEvent.MouseButtonPress,point,QPointF(strip.mapToGlobal(point.toPoint())),Qt.LeftButton,Qt.LeftButton,Qt.NoModifier))
            pending=old_rect.translated(-3,0);strip.placement.accept(strip.placement.target,strip.placement.ratio,pending)
            assert strip.geometry()==old_rect and strip.placement.deferred
            previous_id=bridge.media['track']['id'];bridge.media['track']['id']='new-player'
            with patch.object(bridge,'send') as send:
                release=point+QPointF(0,10)
                app.sendEvent(strip,QMouseEvent(QEvent.MouseButtonRelease,release,QPointF(strip.mapToGlobal(release.toPoint())),Qt.LeftButton,Qt.NoButton,Qt.NoModifier))
                send.assert_called_once_with(op='PlayPause',id=previous_id)
            bridge.media['track']['id']=previous_id;assert strip.placement.deferred is None
            positions=[]
            for alignment in ('left','center','right'):
                assert service.set_options(resource_taskbar_position=alignment);strip.placement.restore();app.processEvents();positions.append(strip.geometry().x())
                assert bar['rect'].contains(strip.geometry()) and strip.x()>=250 and strip.geometry().right()<1120
            assert positions[0]<positions[1]<positions[2]
            place = strip.placement
            verified = QRect(strip.geometry())
            for response in (None, {'ok': False}, {'ok': True, 'blocks': [['invalid']]}):
                place.accept_probe(bar, place.ratio, response)
                assert not place.checked and strip.isVisible() and strip.geometry() == verified
            place.shell_changed()
            assert place.checked and strip.isVisible()
            # Win32 hit testing preserves a first click without activating the app.
            import ctypes
            from ctypes import wintypes
            msg=wintypes.MSG();msg.message=0x0021
            assert strip.nativeEvent(b'windows_generic_MSG',ctypes.addressof(msg))==(True,3)
            msg.message=0x0084;assert strip.nativeEvent(b'windows_generic_MSG',ctypes.addressof(msg))==(True,1)
            user=ctypes.windll.user32;user.GetWindowRect.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.RECT)]
            user.WindowFromPoint.argtypes=[wintypes.POINT];user.WindowFromPoint.restype=wintypes.HWND
            strip.grab();app.processEvents();native=wintypes.RECT();assert user.GetWindowRect(int(strip.winId()),ctypes.byref(native))
            target=strip.media_actions['PlayPause'].center()
            hit=wintypes.POINT(native.left+round(target.x()*(native.right-native.left)/strip.width()),native.top+round(target.y()*(native.bottom-native.top)/strip.height()))
            actual=user.WindowFromPoint(hit)
            if actual!=int(strip.winId()):
                from window_layers import window_class
                raise AssertionError(f'Music hit ({hit.x}, {hit.y}) belongs to {window_class(actual) if actual else "no window"}; strip bounds {native.left,native.top,native.right,native.bottom}')
            # Reproduce Explorer becoming topmost over an otherwise visible strip.
            from PyQt5.QtWidgets import QWidget
            from taskbar_input import place_layer, restore_input_layer
            blocker=QWidget(None,Qt.Tool|Qt.FramelessWindowHint|Qt.WindowStaysOnTopHint|Qt.WindowDoesNotAcceptFocus)
            blocker.setAttribute(Qt.WA_ShowWithoutActivating);blocker.setStyleSheet('background:#182b40');blocker.setGeometry(strip.geometry());blocker.show();app.processEvents()
            user.SetWindowPos.argtypes=[wintypes.HWND,wintypes.HWND,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,wintypes.UINT]
            user.SetWindowPos(int(blocker.winId()),-1,0,0,0,0,0x13)
            assert user.WindowFromPoint(hit)==int(blocker.winId())
            assert not restore_input_layer(int(strip.winId()),1),'Must not raise over unrelated dialogs'
            assert restore_input_layer(int(strip.winId()),int(blocker.winId()))
            assert user.WindowFromPoint(hit)==int(strip.winId())
            overlay=QWidget(None,Qt.Tool|Qt.FramelessWindowHint|Qt.WindowStaysOnTopHint|Qt.WindowDoesNotAcceptFocus)
            overlay.setAttribute(Qt.WA_ShowWithoutActivating);overlay.setStyleSheet('background:#334559');overlay.setGeometry(strip.geometry());overlay.show();app.processEvents()
            overlay_id=int(overlay.winId());strip_id=int(strip.winId());shell_id=int(blocker.winId())
            user.SetWindowPos(overlay_id,-1,0,0,0,0,0x13)
            assert place_layer(strip_id,shell_id,'bottom') and strip.isVisible() and user.WindowFromPoint(hit)==overlay_id
            with patch('taskbar_input.overlapping_topmost',return_value=overlay_id):
                assert place_layer(strip_id,shell_id,'top') and strip.isVisible() and user.WindowFromPoint(hit)==overlay_id
            overlay.close();overlay.deleteLater();app.processEvents()
            assert place_layer(strip_id,shell_id,'top') and user.WindowFromPoint(hit)==strip_id
            blocker.close();blocker.deleteLater();app.processEvents()
            for width in (280,170,83):
                strip.resize(width,40);strip.refresh();app.processEvents();strip.grab().save(str(output/f'taskbar-media-narrow-{width}.png'))
                assert all(QRectF(strip.rect()).contains(rect) for rect in strip.media_bounds+strip.text_bounds)
            cfg['resource_task_font']=11;strip.resize(480,40);bridge.configure();bridge.accept(media)
            bridge.cover=QPixmap(48,48);bridge.cover.fill(QColor('#b79273'));bridge.levels=[.2,.6,.9,.8,.5,.4,.3,.6]
            full_width=strip.preferred_width()
            cfg.update(resource_task_media_parts=['wave','progress'],resource_task_music_colorful=False)
            strip.refresh();app.processEvents();mono=strip.grab().toImage();geometry=strip.geometry();actions=dict(strip.media_actions)
            cfg['resource_task_music_colorful']=True;rainbow=strip.grab().toImage()
            assert mono!=rainbow and strip.geometry()==geometry and strip.media_actions==actions
            rainbow.save(str(output/'taskbar-music-colorful.png'))
            cfg.update(resource_task_media_parts=list(DEFAULTS['resource_task_media_parts']),resource_task_music_colorful=False)
            # Numeric colors remain independently optional; a capsule-only switch
            # cannot recolor the taskbar's system-colored text.
            cfg.update(resource_task_music=False,resource_task_metrics=['memory'],resource_task_threshold=False,resource_threshold=True)
            strip.refresh();mono=strip.grab().toImage();cfg['resource_threshold']=False
            assert strip.grab().toImage()==mono
            cfg['resource_task_threshold']=True;colored=strip.grab().toImage();assert colored!=mono
            from resource_status import threshold
            from taskbar_readout import light_readout_accent
            images=[]
            for value in (59.9,60,70,80,98):
                service.latest['memory']=(value,12,16);strip.refresh();img=strip.grab().toImage();images.append(img)
                expected=threshold(value,100,strip.system_mode!=0)
                if strip.system_mode!=0:expected=light_readout_accent(expected)
                assert any(img.pixelColor(x,y).name()==expected for x in range(img.width()) for y in range(img.height()))
            assert all(first!=second for first,second in zip(images,images[1:]))
            check_column_limit(strip,checks)
            check_background_ink(strip,bar,output)
            checks.append('Taskbar FPS digits use the download blue, including measured zero with the network column hidden. Labels and missing FPS stay neutral. Glyphs alone are painted on cyan at 8 px, pale, white and dark taskbars.')
            from resource_display_mode_tests import check_taskbar
            check_taskbar(strip,output)
            checks.append('Taskbar metrics keep their slots during independent GPU and per-monitor FPS rotation. Fixed monitor, measured zero, missing and reconnected display, fullscreen pause and device selection dialog verified.')
            cfg.update(resource_task_threshold=False,resource_threshold=True,resource_task_music=True,resource_task_metrics=list(DEFAULTS['resource_task_metrics']))
            service.sync();bridge=service.deck
            bridge.configure();bridge.accept(media);bridge.levels=[.2,.6,.9,.8,.5,.4,.3,.6]
            service.accept_sample(dict(time=time.monotonic(),memory=(76.2,12,16),network=(7*1024,995*1024)));strip.refresh()
            for mode,color in ((1,'#000000'),(0,'#ffffff')):
                with patch('taskbar_text.read_mode',return_value=mode):strip.sync_style();strip.grab();assert strip.foreground_ink==color
            strip.placement.check();strip.refresh();app.processEvents();strip.grab().save(str(output/'tight-taskbar.png'))
            assert strip.page_count==1
            assert min(r.left() for r in strip.text_bounds)-max(r.right() for r in strip.media_bounds)<=8
            assert strip.width()-max(r.right() for r in strip.text_bounds)<=8
            for parts in (['wave'],['cover'],['title'],['controls'],['progress'],['cover','wave']):
                cfg['resource_task_media_parts']=parts;strip.placement.check();service.sync();strip.refresh();app.processEvents();strip.grab()
                assert set(strip.media_parts_shown)==set(parts),strip.media_parts_shown
                assert strip.preferred_width()<full_width and strip.shows_wave()==('wave' in parts)
                assert service.deck.signature[5]==('wave' in parts)
                canvas=QPixmap(strip.size()*strip.devicePixelRatioF());canvas.setDevicePixelRatio(strip.devicePixelRatioF());canvas.fill(QColor('#202b3b'))
                painter=QPainter(canvas);strip.render(painter);painter.end();canvas.save(str(output/('taskbar-parts-'+'-'.join(parts)+'.png')))
            # Music alone may be narrower than the taskbar's thickness, but is
            # still a horizontal taskbar slot (not a vertical taskbar).
            cfg.update(resource_task_metrics=[],resource_task_media_parts=['cover']);strip.placement.check();service.sync();strip.refresh();app.processEvents();strip.grab()
            assert service.deck and strip.width()<=48 and strip.media_parts_shown==['cover'] and not strip.vertical()
            strip.grab().save(str(output/'taskbar-cover-only.png'))
            from resource_settings import ResourceOptions
            options=ResourceOptions(service)
            options.tabs.setCurrentIndex(1);options.show();app.processEvents()
            layer=options.fields['resource_taskbar_layer'];assert layer.currentData()=='bottom'
            assert options.grab().save(str(output/'taskbar-layer-settings.png'))
            layer.setCurrentIndex(layer.findData('top'))
            options.fields['resource_taskbar_position'].setCurrentIndex(options.fields['resource_taskbar_position'].findData('center'))
            for key,field in options.task_media_fields.items():field.setChecked(key=='wave')
            from resource_options import TASK_COLUMN_NAMES
            options.orders['resource_task_order']=['network', *[key for key in TASK_COLUMN_NAMES if key != 'network']]
            options.tabs.setCurrentIndex(2)
            assert options.commit() and api.load_config()['resource_task_media_parts']==['wave'] and api.load_config()['resource_taskbar_position']=='center';options.reject();options.deleteLater()
            assert api.load_config()['resource_task_order'][0] == 'network' and api.load_config()['resource_taskbar_layer']=='top'
            cfg['resource_task_metrics']=list(DEFAULTS['resource_task_metrics']);cfg['resource_task_media_parts']=[];service.sync();app.processEvents()
            assert service.deck is None and service.strip
            cfg.update(resource_task_music=False,resource_task_font=11);strip.resize(288,40);service.sync();app.processEvents();strip.grab()
            assert service.deck is None and service.strip and not strip.media_actions
            text=QRectF()
            for rect in strip.text_bounds:text=text.united(rect)
            assert abs(text.center().y()-strip.height()/2)<=1
            place.accept_probe(bar,place.ratio,{'ok':True,'blocks':[[0,740,1366,784]]})
            assert not strip.isVisible() and place.checked and place.slot is None
            place.check();assert strip.isVisible()
            fullscreen_round_trip(runtime, app, bar, checks)
            cfg['resource_taskbar']=False;service.sync();assert not service.deck and not service.strip and not service.signature
        checks.append('Taskbar media: independent/persisted cover/title/controls/wave/progress including icon-only and spectrum-only; fixed left/center/right placement avoids blocked regions; press locks source/button and defers placement, first-click native handling and WindowFromPoint hit target; click/seek routing, 8/11/18/24 fonts centered vertically, 40–480 widths with safe paging, disabling media releases the shared helper. Simulated taskbar on a private desktop; no playback commands sent.')
        checks.append('Taskbar placement: transient or invalid probes keep the last slot, a verified full taskbar hides the readout, layer defaults to bottom and persists top, and overlapping topmost windows stay clickable without hiding the readout.')
    finally:
        cfg.clear();cfg.update(before);service.sync();api.save_config(cfg)
