"""Calendar rollover, persistence, compact content, fonts, halo and opt-in lifecycle."""
import copy,json,time
from datetime import datetime,timedelta
from pathlib import Path
from tempfile import TemporaryDirectory


def ledger_checks(checks):
    from PyQt5.QtGui import QColor
    from resource_traffic import TrafficLedger
    from resource_status import band_ink,threshold
    with TemporaryDirectory() as root:
        path=Path(root)/'traffic.json';ledger=TrafficLedger(path)
        first=datetime(2025,12,31,23,59,59)
        ledger.observe({1:(100,50)},first)
        ledger.observe({1:(300,150),2:(900000,800000)},first+timedelta(seconds=2))
        assert ledger.days=={'2025-12-31':[100,50],'2026-01-01':[100,50]}
        assert ledger.snapshot(first+timedelta(seconds=2))['year']==(100,50)
        ledger.observe({1:(20,10)},first+timedelta(seconds=3));assert ledger.snapshot()['days']['2026-01-01']==[100,50]
        ledger.observe({1:(40,15)},first+timedelta(seconds=4));ledger.flush()
        restored=TrafficLedger(path);assert restored.days==ledger.days
        restored.observe({1:(999999,999999)},first+timedelta(seconds=5));assert restored.days==ledger.days
        restored.pause();restored.observe({1:(1999999,1999999)},first+timedelta(seconds=6));assert restored.days==ledger.days
        restored.observe({1:(2999999,2999999)},first+timedelta(hours=2));assert restored.days==ledger.days
        path.write_text('damaged',encoding='utf-8');damaged=TrafficLedger(path);damaged.add('2026-01-01',[1,1]);damaged.flush()
        assert path.read_text()=='damaged' and damaged.error
    for light in (True,False):
        for readings in ((0,30,59),(60,70,79),(80,90,100)):
            soft,middle,strong=(QColor(threshold(n,100,light)).lightness() for n in readings)
            assert soft>middle>strong
        assert threshold(60,100,light)==band_ink(.6,.6,.8,'yellow',light)
        assert threshold(80,100,light)==band_ink(.8,.8,1,'red',light)
        assert threshold(160,200,light)==threshold(80,100,light)!=threshold(79.999,100,light)
        assert threshold(120,100,light)==threshold(100,100,light)
    assert threshold(None) is None and threshold(float('nan')) is None
    assert threshold(80,0) is None
    checks.append('Traffic: per-adapter deltas, new adapter/reset baselines, midnight/month/year split, restart persistence, disabled/suspend gaps and corrupt-file preservation. Resource thresholds retain 60/80 boundaries and deepen inside each band in both themes.')


def content_column_checks(window,app,output,checks):
    from PyQt5.QtWidgets import QBoxLayout

    for key in ('resources','ai','traffic','weather','pomodoro','agenda','music','news'):
        window.select_page(key)
        for width,columns in ((360,1),(361,2),(360,1)):
            window.resize(width,window.height())
            for _ in range(3):app.processEvents()
            assert window.width()==width,(key,width,window.width())
            if key=='resources':
                scroll=window.scroll
                assert window.graph.load_columns==window.system_readout.columns==columns
                first,second=window.graph.geometry(),window.rank_section.geometry()
                assert (first.top()==second.top())==(columns==2),(width,first,second)
            elif key=='ai':
                stats=window.stats_view;scroll=stats.scroll
                assert stats.summary.columns==2 and stats.charts.columns==columns
                multi=[card[2] for card in stats.quotas.cards if len(card[0].get('quotas',[]))>1]
                assert multi and all(count==columns for count in multi),(width,multi)
            else:
                scroll=window.view(key)
                if key=='traffic':assert scroll.content.summary.columns==columns
                if key=='weather':
                    weather=scroll.content
                    assert weather.cards.columns==columns
                    assert weather.weather_head.y()==0 and weather.cards.y()==weather.weather_head.height()+4
                    assert weather.remarks_button.isVisible() and weather.remarks_button.parent() is weather
                    assert weather.cards.geometry().bottom()<weather.height()
                if key in ('pomodoro','agenda'):
                    layout=scroll.content.cards if key=='pomodoro' else scroll.content.layout_
                    direction=QBoxLayout.LeftToRight if columns==2 else QBoxLayout.TopToBottom
                    assert layout.direction()==direction,(key,width,layout.direction())
                    first,second=(layout.itemAt(index).widget().geometry() for index in (0,1))
                    assert (first.top()==second.top())==(columns==2),(key,width,first,second)
                    assert second.right()<scroll.content.width(),(key,width,second,scroll.content.width())
                    if key=='pomodoro' and columns==2:
                        assert first.height()<=124 and second.height()<=124,(width,first,second)
                        for action in (scroll.content.toggle,scroll.content.drink):
                            assert action.mapTo(scroll.viewport(),action.rect().bottomRight()).y()<scroll.viewport().height()
            assert scroll.widget().width()==scroll.viewport().width(),(key,width,scroll.widget().width(),scroll.viewport().width())
            assert abs(window.page_pager.geometry().center().x() - window.detail.rect().center().x()) <= 1, (
                key, width, window.page_pager.geometry(), window.detail.rect())
            assert window.detail.layout().indexOf(window.page_pager) == -1
            assert window.grab().save(str(output/f'capsule-columns-{key}-{width}.png'))
    checks.append('Expanded capsule: live 360 → 361 → 360 logical px resize across resource, AI, traffic, weather, focus, agenda, music and news pages. Cards and quota metrics switch at 361; each scroll viewport retains its full width.')


def footer_page_checks(window, app, output, checks):
    from PyQt5.QtCore import QEvent
    from resource_options import OPEN_PAGES
    from ui_test_events import Events

    window.select_page('weather')
    app.processEvents()
    pager = window.page_pager
    assert (pager.width(), pager.height()) == (110, 20)
    assert pager.isVisible() and pager.name.text() == '天气'
    weather_page = window.view('weather')
    assert weather_page.geometry().bottom() > pager.geometry().top()
    app.sendEvent(pager, QEvent(QEvent.Leave))
    assert pager.visibility_effect.opacity() == 0
    window.weather_view.remarks_button.click()
    assert window.weather_view.remarks_button.isChecked() and window.weather_view.notes.isVisible()
    app.processEvents()
    weather_page.verticalScrollBar().setValue(weather_page.verticalScrollBar().maximum())
    app.processEvents()
    order = window.enabled_pages()
    successor = order[(order.index('weather') + 1) % len(order)]
    assert window.grab().save(str(output / 'capsule-pager-idle.png'))
    app.sendEvent(pager, QEvent(QEvent.Enter))
    assert pager.visibility_effect.opacity() == 1
    from PyQt5.QtCore import QPoint, Qt
    from PyQt5.QtGui import QColor, QImage, QPainter, QRegion
    from PyQt5.QtWidgets import QWidget
    saved_ink=pager.appearance
    for ink in ('#15232b','#f4f8fb'):
        pager.sync_appearance(ink)
        title=pager.name
        image=QImage(title.size(),QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.transparent)
        painter=QPainter(image)
        title.render(painter,QPoint(),QRegion(),QWidget.DrawChildren)
        painter.end()
        pixels=[image.pixelColor(x,y) for y in range(image.height()) for x in range(image.width())]
        visible=[c.lightness() for c in pixels if c.alpha()>=160]
        assert visible and all(abs(level-QColor(ink).lightness())<24 for level in visible), (ink,visible[:20])
    pager.sync_appearance(saved_ink)
    assert window.grab().save(str(output / 'capsule-footer-pager.png'))
    pager.next.click()
    assert window.page_key == successor and pager.name.text() == OPEN_PAGES[successor]
    assert Events.wheel(pager.name, 60) and window.page_key == successor
    assert Events.wheel(pager.name, 60) and window.page_key == 'weather'
    assert window.weather_view.remarks_button.isChecked() and pager.name.text() == '天气'
    app.sendEvent(pager, QEvent(QEvent.Leave))
    assert pager.visibility_effect.opacity() == 0 and window.weather_view.notes.isVisible()
    window.weather_view.remarks_button.click()
    assert window.weather_view.notes.isHidden()
    first, last = order[0], order[-1]
    window.select_page(first)
    pager.previous.click()
    assert window.page_key == last
    assert Events.wheel(pager.next, -120) and window.page_key == first
    window.select_page('ai')
    stats = window.stats_view
    assert stats.notes_button.parent() is stats.scroll.widget()
    checks.append('Capsule floating page navigation: unoutlined light and dark text, hover and keyboard focus visibility, independent remarks and working arrow and wheel navigation.')


def run(api,runtime,root,app,output,checks):
    from PyQt5.QtCore import Qt,QRect,QRectF,QTimer
    from PyQt5.QtGui import QColor,QPixmap
    from resource_options import DEFAULTS,METRICS,SENSOR_UNITS,COMPACT_METRICS
    from resource_settings import ResourceOptions
    from resource_panel import display_values
    from resource_taskbar import Placement,free_slot
    from unittest.mock import patch
    ledger_checks(checks)
    cfg=runtime.dock.cfg;before=copy.deepcopy(cfg);service=runtime.resources;dialog=None
    try:
        cfg.update(copy.deepcopy(DEFAULTS));cfg.update(resource_enabled=True,resource_auto_hide=False,resource_collapsed=False,
            resource_ai=True,resource_music=True,resource_weather=True,resource_news=True,resource_background='custom',
            resource_appearance=dict(material='solid',theme='dark',color='#436d86',opacity=95,blur=8,highlight=45))
        for key in SENSOR_UNITS:cfg['resource_'+key]=True
        service.sync();w=service.window;assert service.deck and service.deck.process.state()==0
        sensors={key:dict(value=84 if key.endswith('temp') else 72 if key=='gpu_memory' else 1300 if key.endswith(('fan','pump')) else 3100 if key.endswith('frequency') else 1.2 if key.endswith('voltage') else 32,
                         label=METRICS[key],source='隔离测试数据') for key in SENSOR_UNITS}
        sensors['gpu_memory'].update(used_bytes=432*2**20,total_bytes=600*2**20)
        service.sensors.values=sensors
        data=dict(time=time.monotonic(),cpu=62.,gpu=84.,memory=(42.,6.72*2**30,16*2**30),network=(2**20,220*1024),cpu_cores=[20,40,61,80]*4,
            traffic=dict(day=(3*2**30,800*2**20),month=(30*2**30,8*2**30),year=(300*2**30,80*2**30),days={'2026-11-07':[3*2**30,800*2**20]},error=''))
        service.accept_sample(data)
        assert set(SENSOR_UNITS)<=set(row[0] for row in display_values(service))
        from taskbar_readout import columns
        from resource_status import memory_text, metric_number
        from resource_charts import text as chart_text
        from resource_compact import cell_width
        from compact_text import readout_fonts
        from PyQt5.QtGui import QFontMetrics
        painted_labels=[]
        def record_text(painter,area,label,*style):
            painted_labels.append(label)
            return chart_text(painter,area,label,*style)
        w.select_page('resources')
        with patch.dict(cfg,resource_memory=True,resource_compact_metrics=['memory'],resource_task_metrics=['memory']):
            for mode,card_text,task_text in [('percent','42%','42.0%'),('used','6.7 GB','6.7 GB')]:
                cfg['resource_memory_format']=mode
                for folded in (False,True):
                    row=next(r for r in display_values(service,folded) if r[0]=='memory')
                    assert row[2]==card_text and '16.0 GB' in row[3]
                w.refresh()
                painted_labels.clear()
                with patch('resource_charts.text',record_text):
                    w.graph.grab()
                assert card_text in painted_labels
                assert columns(service)[0][0][1:4]==(task_text,'memory',42.)
                assert metric_number(service,'memory')==42.
            assert memory_text((50,8*2**30,16*2**30),cfg)=='8.0 GB'
            assert memory_text((0,0,16*2**30),cfg)=='0.0 GB'
            with patch.dict(service.latest,memory=(99.8,127.75*2**30,128*2**30)):
                row=display_values(service,True)[0]
                assert row[2]=='127.8 GB'
                for dense in (False,True):
                    font=readout_fonts(w.height(),dense)[1]
                    assert cell_width(row,dense,w)>=QFontMetrics(font).horizontalAdvance(row[2])
            with patch.dict(service.latest,memory=None):
                assert display_values(service,True)[0][2]=='—' and columns(service)[0][0][1:4]==('—','memory',None)
        checks.append('System RAM format reaches the resource card painter, folded capsule and taskbar. GB retains one decimal, wide readings fit, and colors and gauges keep the measured percentage.')
        from resource_probes import valid_reading
        assert valid_reading('gpu_memory',dict(value=None,used_bytes=0)) and not valid_reading('gpu_memory',dict(value=None))
        with patch.dict(cfg,resource_gpu_memory=True,resource_compact_metrics=['gpu_memory'],resource_task_metrics=['gpu_memory'],resource_task_devices={}):
            for mode,capacity,strip_value in [('used','432 MB','432MB'),('percent','72 %','72%')]:
                cfg['resource_gpu_memory_format']=mode
                for folded in (True,False):
                    row=next(r for r in display_values(service,folded) if r[0]=='gpu_memory')
                    assert row[2]==capacity and '600 MB' in row[3]
                assert columns(service)[0][0][1:4]==(strip_value,'gpu_memory',72)
            from taskbar_devices import choices_for
            a,b='gpu:'+'1'*32,'gpu:'+'2'*32
            from resource_devices import Device
            per_gpu={a:sensors['gpu_memory'],b:dict(value=0,used_bytes=0,total_bytes=2**30,source='独显')}
            with patch.dict(service.hardware,gpu={a:Device('核显',1),b:Device('独显',2)}),patch.dict(service.sensors.task_devices,gpu_memory=per_gpu):
                cfg['resource_gpu_memory_format']='used'
                slots=choices_for(service,'gpu_memory','rotate',[],str)['gpu_memory']
                assert [(c[1],c[3]) for c in slots]==[('432MB',72),('0MB',0)]
                pinned=choices_for(service,'gpu_memory','fixed',[b],str)['gpu_memory'][0]
                assert pinned[:2]==('GPUM','0MB')
                del per_gpu[b]
                assert choices_for(service,'gpu_memory','fixed',[b],str)['gpu_memory'][0][1]=='—'
        checks.append('VRAM capacity and occupancy reach the expanded card, compact capsule and taskbar, including per-adapter rotation, a measured zero and a missing pinned GPU.')
        bridge=service.deck
        # The detail dialog opens on the last seven days.
        now=datetime.now().astimezone()
        providers=[dict(id=name,name=name,plan='测试套餐',status='已连接',source='fixture',note='隔离测试数据',usageNote='fixture',usageAvailable=True,
                         quotas=[dict(label='5小时 · 已用',percent=value,value=f'{value}%',reset=(now+timedelta(hours=4)).isoformat()),
                                 dict(label='每周 · 已用',percent=max(0,value-18),value=f'{max(0,value-18)}%',reset=(now+timedelta(days=5)).isoformat())],
                        today=dict(tokens=12345,cost=None,unpriced=1),week=dict(tokens=654321,cost=1.23,unpriced=0),
                         days=[dict(date=now.date().isoformat(),model='fixture-model',summary=dict(tokens=12345,cost=None,unpriced=1))])
                   for name,value in [('Claude',34),('Codex',72),('Cursor',87),('Antigravity',51)]]
        bridge.accept(dict(type='ai',at=now.isoformat(),providers=providers))
        assert bridge.alert == 'Cursor  额度剩余 13%'
        bridge.alert_until=0
        bridge.accept(dict(type='media',tracks=[dict(id='fixture',source='测试播放器',title='午后的海风')],pinned=False,
                          track=dict(id='fixture',title='午后的海风',artist='测试音乐家',state='Playing',duration=200,position=72,
                                     canToggle=True,canPrevious=True,canNext=True,canSeek=True,canShuffle=True,canRepeat=True,
                                     lyric='海风从窗边轻轻吹过',lyricSource='测试歌词',repeat='None',shuffle=False)))
        bridge.cover=QPixmap(60,60);bridge.cover.fill(QColor('#5287a1'));bridge.levels=[.1,.4,.9,.5,.2,.7,.6,.3]
        w.select_page('resources');service.display();app.processEvents();w.grab().save(str(output/'upgrade-resources.png'))
        assert w._traffic_view is None and w.animation.isActive()
        expanded = cfg['resource_expanded_width'], cfg['resource_expanded_height']
        for width in (260, 360, 361, 500, 720):
            cfg.update(resource_expanded_width=width, resource_expanded_height=321)
            w.sync_window();app.processEvents()
            readings = w.sensor_columns
            assert set(SENSOR_UNITS) <= {key for key, *_ in readings.cells}
            assert (readings.cells[0][3].top() == readings.cells[1][3].top()) == (width>360), (width, readings.width(), readings.cells[:2])
            value_starts={}
            for _, label, value, label_area, value_area in readings.cells:
                assert label and '…' not in value and not label_area.intersects(value_area), (width,label,value,label_area,value_area)
                assert QRectF(readings.rect()).contains(label_area.united(value_area))
                assert value_starts.setdefault(label_area.left(),value_area.left())==value_area.left()
            w.scroll.verticalScrollBar().setValue(w.scroll.verticalScrollBar().maximum())
            app.processEvents();w.grab().save(str(output/f'resource-sensor-grid-{width}.png'))
        cfg['resource_expanded_width'], cfg['resource_expanded_height'] = expanded
        w.sync_window();app.processEvents();w.scroll.verticalScrollBar().setValue(0)
        checks.append('Sensor layout: all values and units stay visible at 260, 360, 361, 500 and 720 logical px. Readings share rows above 360 px.')
        content_column_checks(w,app,output,checks)
        footer_page_checks(w,app,output,checks)
        w.select_page('resources');w.sync_window();app.processEvents()
        geometry=w.geometry();w.select_page('traffic');app.processEvents()
        assert w.traffic.isVisible() and w.geometry()==geometry
        w.grab().save(str(output/'upgrade-traffic.png'))
        w.select_page('ai');app.processEvents();w.grab().save(str(output/'upgrade-ai.png'))
        assert len(w.ai_view.summary.rows)==4 and w.ai_view.models.rowCount()==4
        w.ai_view.provider.setCurrentIndex(1);assert w.ai_view.models.rowCount()==1
        w.ai_view.provider.setCurrentIndex(0)
        for attempt in range(2):
            QTimer.singleShot(50,w.ai_view.detail_dialog.reject);w.ai_view.show_details('Codex')
            assert w.ai_view.models.rowCount()==1
        w.select_page('music');app.processEvents();w.grab().save(str(output/'upgrade-music.png'))
        assert w.music_view.slider.isEnabled() and w.music_view.title.text()=='午后的海风'
        with patch.object(bridge,'send') as send:
            w.music_view.buttons['PlayPause'].click();send.assert_called_once_with(op='PlayPause',id='fixture')
            w.music_view.slider.setValue(500);w.music_view.seek();send.assert_called_with(op='seek',fraction=.5)
        recorded = bridge.media
        live = dict(recorded['track'], title='直播音频示例', artist='', lyric='', state='Paused', duration=0, position=0,
                    canSeek=False, canPrevious=False, canNext=False, canShuffle=False, canRepeat=False, liveAudio=True)
        bridge.accept(dict(recorded,track=live));app.processEvents()
        assert w.music_view.buttons['PlayPause'].toolTip() == '恢复直播声音'
        assert w.music_view.status.text() == '直播声音已暂停'
        assert w.grab().save(str(output/'live-audio-paused.png'))
        bridge.accept(recorded)
        service.fold(True);app.processEvents();assert 'gpu' in service.active_keys()
        assert not w.detail.isVisible() and w.clock_tick.isActive() and w.rotate.isActive()
        w.animation.stop();w.halo_phase=.1;first=w.grab().toImage();w.halo_phase=.5;second=w.grab().toImage();assert first!=second
        assert cfg['resource_halo_speed']=='medium'
        for speed, seconds in [('slow',12),('medium',8),('fast',4)]:
            cfg['resource_halo_speed']=speed;w.halo_phase=.1;w.halo_updated_at=100
            with patch('resource_panel.time.monotonic',return_value=101):w.animate()
            assert abs(w.halo_phase-(.1+1/seconds))<1e-9
        cfg['resource_halo_speed']='medium'
        second.save(str(output/'upgrade-compact.png'));assert len({'cpu','gpu','memory','network'}.intersection(w.compact_shown))<=1
        cfg['resource_halo']=False;w.sync_window();app.processEvents();assert not w.animation.isActive()
        assert w.grab().toImage()!=second and w.clock_tick.isActive() and service.deck
        w.grab().save(str(output/'upgrade-compact-halo-off.png'))
        cfg['resource_halo']=True;w.sync_window();app.processEvents();assert w.animation.isActive()
        w.animation.stop();start=time.perf_counter()
        for frame in range(60):w.halo_phase=frame/60;w.grab()
        (output/'halo-render.json').write_text(json.dumps({'frames':60,'average_ms':round((time.perf_counter()-start)*1000/60,2),'dpr':w.devicePixelRatioF()}),encoding='utf-8')
        cfg['resource_music_text']='lyrics';w.grab().save(str(output/'upgrade-compact-lyrics.png'))
        seen=set()
        from capsule_order_tests import readout_frames
        for _ in readout_frames(w):w.grab();seen.update(w.compact_shown)
        assert {'cpu','gpu','memory','network','traffic'}<=seen
        for width in (220,380,800):
            cfg['resource_compact_width']=width;w.sync_window();app.processEvents();w.grab().save(str(output/f'upgrade-compact-{width}.png'))
        cfg.update(resource_compact_width=560,resource_compact_height=38);w.offset=0;w.sync_window();app.processEvents();w.grab().save(str(output/'upgrade-compact-short.png'))
        cfg['resource_compact_height']=54;cfg['resource_appearance']['theme']='light';w.sync_window();app.processEvents();w.grab().save(str(output/'upgrade-compact-light.png'))
        service.fold(False);w.select_page('ai');app.processEvents();w.grab().save(str(output/'upgrade-ai-light.png'))
        w.select_page('music');app.processEvents();w.grab().save(str(output/'upgrade-music-light.png'))
        cfg['resource_appearance']['theme']='dark';w.sync_window()
        dialog=ResourceOptions(service);dialog.show();app.processEvents()
        from appearance_presets import CONTENT_MODES
        dialog.tabs.setCurrentIndex(1)
        mode=dialog.fields['resource_task_content_mode']
        assert [(mode.itemText(i),mode.itemData(i)) for i in range(mode.count())]==CONTENT_MODES
        mode.setCurrentIndex(mode.findData('app'))
        dialog.fields['resource_task_font'].setValue(18)
        dialog.tabs.setCurrentIndex(5)
        ram_format=dialog.fields['resource_memory_format']
        assert ram_format.currentData()=='percent' and ram_format.count()==2
        ram_format.setCurrentIndex(ram_format.findData('used'))
        memory_format=dialog.fields['resource_gpu_memory_format']
        memory_format.setCurrentIndex(memory_format.findData('percent'))
        assert dialog.commit()
        saved=api.load_config()
        assert saved['resource_memory_format']=='used'
        assert saved['resource_task_font']==18 and saved['resource_task_content_mode']=='app' and saved['resource_gpu_memory_format']=='percent'
        ram_format.setCurrentIndex(ram_format.findData('percent'))
        assert dialog.commit() and api.load_config()['resource_memory_format']=='percent'
        dialog.tabs.setCurrentIndex(2);app.processEvents();dialog.grab().save(str(output/'upgrade-settings-compact.png'))
        dialog.tabs.setCurrentIndex(3);app.processEvents();dialog.grab().save(str(output/'upgrade-settings-media.png'));dialog.reject()
        dialog.tabs.setCurrentIndex(4);dialog.show();app.processEvents()
        speed=dialog.fields['resource_halo_speed'];assert speed.currentData()=='medium'
        dialog.grab().save(str(output/'upgrade-settings-halo.png'))
        speed.setCurrentIndex(speed.findData('fast'));dialog.tabs.setCurrentIndex(2)
        assert dialog.commit() and api.load_config()['resource_halo_speed']=='fast';dialog.reject()
        from resource_halo_tests import run as check_halo
        check_halo(api,service,app,output,checks)
        cfg.update(resource_task_metrics=['cpu','gpu','memory','network','traffic'],resource_taskbar=True)
        bar=dict(rect=QRect(0,740,1366,40),screen='test',hwnd=1,map=(0,0,0,0,1,1))
        with patch.object(Placement,'bars',return_value=[bar]),patch.object(Placement,'query',lambda p,b,r:p.accept(b,r,free_slot(b['rect'],[],r))):service.sync()
        service.accept_sample(data);strip=service.strip
        for size in (8,11,18,24):
            cfg['resource_task_font']=size;strip.refresh();app.processEvents();strip.grab().save(str(output/f'upgrade-taskbar-{size}.png'))
            assert strip.effective_font<=size and strip.page_count>=1
        assert '年' in strip.toolTip()
        cfg.update(resource_enabled=False,resource_taskbar=False);service.sync();app.processEvents()
        assert not service.deck and not service.signature and not service.window and not service.strip
        assert not w.animation.isActive() and not w.clock_tick.isActive() and not w.rotate.isActive()
        checks.append('Native resource UI: sensors, AI and music controls, compact hardware carousel with CPU/GPU/memory/network, ring/media/clock composition, 220–800 widths, themes, animated halo, taskbar fonts and complete feature shutdown.')
        from deck_bridge_qt_tests import run as pipe_check
        from resource_redesign_tests import run as redesign
        redesign(api,runtime,app,output,checks)
        from taskbar_media_tests import run as taskbar_media
        taskbar_media(api,runtime,app,output,checks)
        from resource_resize_tests import run as resize_ui
        resize_ui(api,runtime,app,output,checks)
        from resource_liquid_tests import run as liquid_ui
        liquid_ui(api,runtime,app,output,checks)
        from resource_companion_tests import run as companion_ui
        companion_ui(api,runtime,app,output,checks)
        from resource_runner_tests import run as runner_ui
        runner_ui(api,runtime,app,output,checks)
        from tray_readout_tests import run as tray_hovers
        tray_hovers(service,app,output,checks)
        from quota_day_tests import run as quota_day_ui
        quota_day_ui(api,runtime,app,output,checks)
        from resource_performance_tests import run as performance_ui
        performance_ui(api,runtime,app,output,checks)
        from resource_render_cache_tests import run as rendering_ui
        rendering_ui(api,runtime,app,output,checks)
        from panel_face_tests import run as panel_faces
        panel_faces(api,runtime,app,output,checks)
        pipe_check(app,output,checks)
        from model_price_tests import run as check_model_prices
        check_model_prices(app,output,checks)
    finally:
        if dialog:dialog.deleteLater()
        cfg.clear();cfg.update(before);service.sync();api.save_config(cfg)
