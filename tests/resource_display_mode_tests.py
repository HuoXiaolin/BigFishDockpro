"""Rendering and persistence of the capsule, taskbar and physical fan display choices."""
from types import SimpleNamespace
from unittest.mock import patch


def check_resource_measurements():
    from tempfile import TemporaryDirectory
    from unittest.mock import Mock
    from hardware_calibration import HardwarePeaks, REFERENCE_MAX, effective_limit
    from resource_metrics import Sampler, counter_groups
    from resource_options import METRICS, RATE_BANDS, RESOURCE_GROUPS
    from resource_labels import clean_labels,DEFAULT_LABELS,readout_label
    from resource_status import band_ink, value_shade

    keys=[key for _,group in RESOURCE_GROUPS for key in group]
    assert set(keys)==set(METRICS)-{'bluetooth'} and len(keys)==len(set(keys))
    assert 'fps' not in REFERENCE_MAX and not counter_groups({'fps'})
    assert clean_labels({'cpu_fan':' FANS ', 'gpu':'GPU','net_up':'↑','fps':''},True)=={'cpu_fan':'FANS'}
    for device in ('cpu','gpu'):
        for metric,suffix in [('temp','T'),('power','P'),('frequency','C'),('fan','F')]:
            assert DEFAULT_LABELS[f'{device}_{metric}']==device.upper()+suffix
    assert DEFAULT_LABELS['cpu_pump']=='CPUW'
    assert len(set(DEFAULT_LABELS.values()))==len(DEFAULT_LABELS)
    overrides=clean_labels({'cpu_temp':'CTEMP','cpu_power':'CPUP'},True)
    assert overrides=={'cpu_temp':'CTEMP'} and readout_label({'resource_readout_labels':overrides},'cpu_temp')=='CTEMP'
    assert not clean_labels({'cpu_fan':'无效','gpu':'x'*25})
    assert all(name.isascii() for key,name in DEFAULT_LABELS.items() if key not in ('net_up','net_down'))
    sampler=Sampler.__new__(Sampler)
    sampler.metrics={'disk_activity','disk_read','disk_write'}
    sampler.device_status=sampler.ranking=None
    samples={'disk_idle':{'0 C:':80,'1 D:':30,'_Total':0},
             'disk_read':{'0 C:':200,'1 D:':0,'_Total':200},'disk_write':{'0 C:':999,'1 D:':45}}
    sampler.pdh=Mock(collect=lambda:True,read=samples.get)
    reading=sampler.sample()
    assert (reading['disk_activity'],reading['disk_read'],reading['disk_write'])==(70,0,45)
    del samples['disk_read']['1 D:']
    assert sampler.sample()['disk_read'] is None
    assert counter_groups({'disk_write'})=={'disk_io','disk_activity'}

    with TemporaryDirectory() as directory:
        peaks=HardwarePeaks(directory,'fixture')
        cfg={'resource_auto_calibrate':True,'resource_rate_bands':{'disk_write':(.5,4)}}
        service=SimpleNamespace(cfg=cfg,hardware_peaks=peaks)
        for value in (57.1,62.3):
            peaks.observe(cfg,{'cpu_power':{'value':value},'fps':{'value':320}},{'cpu':92})
        assert effective_limit(service,'cpu_power')==58 and effective_limit(service,'fps')==0
        assert effective_limit(service,'gpu_power')==REFERENCE_MAX['gpu_power']
        peaks.observe(cfg,{'cpu_power':{'value':520}},{'cpu':91})
        peaks.observe(cfg,{'cpu_power':{'value':63}},{'cpu':90})
        peaks.flush()
        assert HardwarePeaks(directory,'fixture').values=={'cpu_power|':63}
        assert not HardwarePeaks(directory,'other hardware').values
        cfg['resource_limits']={'cpu_power':120,'cpu_temp':0}
        cfg['resource_auto_calibrate']=False
        assert effective_limit(service,'cpu_power')==120 and effective_limit(service,'cpu_temp')==0
        assert effective_limit(service,'gpu_power')==0
        for light in (True,False):
            for key,(warning,high) in (RATE_BANDS|cfg['resource_rate_bands']).items():
                low_hue={'net_up':'orange','net_down':'blue'}.get(key,'green')
                warning_hue='lemon' if key=='net_up' else 'yellow'
                for value,lo,hi,hue in ((0,0,warning,low_hue),(warning,warning,high,warning_hue),(high,high,high*2,'red')):
                    assert value_shade(service,key,value*2**20,light)==band_ink(value,lo,hi,hue,light)
                assert value_shade(service,key,None,light) is None


def check_capsule(window, app, output, checks):
    from capsule_order import configured_items
    from resource_compact import plan
    from resource_settings import ResourceOptions
    from settings_sections import CALIBRATION,READOUT_NAMES
    check_resource_measurements()
    checks.append('Hardware ranges learn from consecutive samples within one machine, respect manual limits and exclude FPS. All four transfer directions use separate thresholds and colors. Both disk rates follow one physical disk.')
    service=window.service
    cfg=service.cfg
    readings={'board_fan':dict(label='主板风扇',value=1230,source='控制器',channels=[
        dict(id='/lpc/0/fan/1',source='控制器',name='SYS_FAN1',value=1230),
        dict(id='/lpc/0/fan/2',source='控制器',name='SYS_FAN2',value=0)])}
    from resource_panel import display_values
    from taskbar_readout import columns
    settings=dict(resource_fan_channel='all',resource_board_fan=True,resource_task_metrics=['board_fan'],
        resource_compact_metrics=['cpu','gpu','memory','board_fan'],resource_compact_pinned=[],
        resource_compact_order=['resources'],resource_compact_zones={'resources':'center'},
        resource_compact_readout_mode='single',resource_fold='pill',resource_face=False,resource_mail=False,
        resource_content_scale=100,resource_clock=False,resource_runner_enabled=False,resource_compact_auto_width=False)
    original=window.geometry(),dict(window.component_pages)
    try:
        with patch.dict(cfg,settings),patch.object(service,'sensors',SimpleNamespace(values=readings)), \
                patch.object(service,'set_options',side_effect=lambda **args:cfg.update(args) or True):
            def fan_rows(compact):
                return [(label,value) for key,label,value,_ in display_values(service,compact) if key=='board_fan']
            assert fan_rows(True)==[('MBF1','1230 RPM'),('MBF2','0 RPM')]
            assert fan_rows(False)==[('主板风扇 1','1230 RPM'),('主板风扇 2','0 RPM')]
            assert [c[3] for pair in columns(service) for c in pair if c]==[1230,0]
            options=ResourceOptions(service)
            try:
                options.tabs.setCurrentIndex(READOUT_NAMES)
                assert options.readout_names['board_fan'].placeholderText()=='MBF'
                assert options.readout_names['cpu_temp'].placeholderText()=='CPUT'
                options.readout_names['board_fan'].setText('CASEFAN')
                options.show();app.processEvents()
                assert options.grab().save(str(output/'resource-english-names.png'))
                options.tabs.setCurrentIndex(CALIBRATION)
                options.show();app.processEvents()
                assert options.grab().save(str(output/'hardware-calibration-settings.png'))
                options.rate_fields['net_up',0].setValue(.75)
                options.fields['resource_auto_calibrate'].setChecked(False)
                options.tabs.setCurrentIndex(5);options.tabs.setCurrentIndex(CALIBRATION)
                assert options.rate_fields['net_up',0].value()==.75 and options.limit_fields['cpu_fan'].specialValueText()=='未设置'
                options.fields['resource_compact_readout_mode'].setCurrentIndex(1)
                single=options.fields['resource_task_readout_mode']
                single.setCurrentIndex(single.findData('single'))
                picker=options.fields['resource_fan_channel']
                second=picker.findData('board_fan|/lpc/0/fan/2')
                assert second>=0
                picker.setCurrentIndex(second)
                assert options.commit()
            finally:options.close();options.deleteLater()
            assert fan_rows(True)==[('CASEFAN','0 RPM')] and fan_rows(False)==[('主板风扇','0 RPM')]
            assert cfg['resource_readout_labels']=={'board_fan':'CASEFAN'}
            assert next(c for pair in columns(service) for c in pair if c)[0]=='CASEFAN'
            assert [c[3] for pair in columns(service) for c in pair if c]==[0]
            clock_keys=['cpu_frequency','gpu_frequency']
            with patch.dict(cfg,resource_cpu_frequency=True,resource_gpu_frequency=True,resource_compact_metrics=clock_keys,
                            resource_task_metrics=clock_keys,resource_task_readout_mode='multi'), \
                    patch.dict(readings,{k:dict(label=k,source='测试控制器',value=2400) for k in clock_keys}):
                assert [name for key,name,*_ in display_values(service,True) if key in clock_keys]==['CPUC','GPUC']
                assert [c[0] for pair in columns(service) for c in pair if c]==['CPUC','GPUC']
                assert [name for key,name,*_ in display_values(service,False) if key in clock_keys]==['CPU 频率','GPU 频率']
            with patch.dict(cfg,resource_fan_channel='board_fan|/missing'):
                assert not fan_rows(True) and not columns(service)
            assert cfg['resource_task_readout_mode']=='single' and cfg['resource_compact_readout_mode']=='multi'
            assert cfg['resource_rate_bands']['net_up']==[.75,2] and not cfg['resource_auto_calibrate']
            with patch.dict(cfg,resource_fps=True,resource_task_readout_mode='multi',resource_task_devices={},resource_task_metrics=['fps'],resource_compact_metrics=['fps']), \
                    patch.object(service,'fps',SimpleNamespace(value=None,name='测试帧率来源')):
                for value,expected in ((None,'—'),(0.,'0'),(59.7,'60'),(143.8,'144')):
                    service.fps.value=value
                    for compact in (True,False):
                        fps_row=next(row for row in display_values(service,compact) if row[0]=='fps')
                        assert fps_row[2:]==(expected,service.fps.name)
                    assert next(row for pair in columns(service) for row in pair if row)[1:]==(expected,'fps',value,service.fps.name)
            checks.append('FPS in the collapsed capsule, expanded resource card and taskbar retains measured integer text, source, genuine zero and missing-value behavior.')
            rows=[('cpu','CPU','42%',''),('gpu','GPU','37%',''),('memory','内存','56%',''),
                  ('board_fan','主板风扇 1','1230 RPM',''),('board_fan','主板风扇 2','0 RPM','')]
            with patch('resource_compact.compact_values',return_value=rows),patch('resource_compact.status_values',return_value=[]), \
                    patch('resource_compact.compact_badges',return_value=([],0)),patch.object(service,'indicators',None):
                def frame(width,page=0):
                    window.resize(width,35);window.component_pages['resources']=page
                    window._compact_cache=window._compact_surface=None
                    layout=plan(window,width)
                    return layout,window.grab()
                for zones in ({'resources':'center'},{}):
                    cfg['resource_compact_zones']=zones
                    large,image=frame(540)
                    assert list(window.compact_shown)==[r[0] for r in rows] and large['component_counts']['resources']==1
                    assert image.save(str(output/'compact-resources-multiple.png'))
                    small,_=frame(125);count=small['component_counts']['resources']
                    assert 1<count<=len(rows)
                    visible=[]
                    for page in range(count):
                        layout,_=frame(125,page)
                        visible+=list(r for r,w in layout['positions']['resources'].data[0])
                    assert visible==rows
                cfg['resource_compact_readout_mode']='single'
                cfg['resource_compact_zones']={'resources':'center'}
                assert configured_items(cfg)['resources']=='资源轮换'
                for page in (0,3,4):
                    layout,_=frame(540,page)
                    assert layout['positions']['resources'].data==rows[page] and len(window.compact_shown)==1
    finally:
        bounds,pages=original
        window.setGeometry(bounds);window.component_pages.update(pages);window._compact_cache=window._compact_surface=None
    checks.append('Physical board fan channels remain distinct including 0 RPM. Pinning an absent channel never substitutes another. Wide and narrow resource groups render, page independently and restore single mode.')


def check_desktop_rates(app):
    from PyQt5.QtCore import QObject, pyqtSignal
    from resource_devices import Device, device_key
    from resource_fps_tests import Probe
    from taskbar_screen_fps import ScreenRates
    class Owner(QObject):
        hardware_changed=pyqtSignal()
        def discover_hardware(self,*metrics):pass
    class Capture(Probe):
        def __init__(self,display):
            super().__init__(display);self.display=display
    owner=Owner();a,b=(device_key('display',v) for v in ('A','B'))
    owner.hardware={'display':{a:Device('内屏','DISPLAY1'),b:Device('外屏','DISPLAY2')}}
    owner.cfg={'resource_task_devices':{'fps':{'mode':'rotate','devices':[a,b]}}}
    owner.runtime=SimpleNamespace(dock=SimpleNamespace(preview=False))
    owner.strip=None
    with patch('taskbar_screen_fps.DesktopCapture',Capture),patch('taskbar_screen_fps.allowed',return_value=True), \
            patch('taskbar_screen_fps.time.monotonic',return_value=100):
        rates=ScreenRates(owner)
        try:
            rates.sync();first,second=rates.jobs[a],rates.jobs[b]
            first.updated.emit((0.,'DXGI A',100));second.updated.emit((59.7,'DXGI B',100));app.processEvents()
            assert rates.values=={a:0.,b:59.7}
            owner.cfg['resource_task_devices']['fps']={'mode':'fixed','devices':[b]}
            rates.sync();assert first.cancelled and list(rates.jobs)==[b] and rates.jobs[b] is second
            first.updated.emit((144.,'stale',100));app.processEvents();assert rates.values=={b:59.7}
            del owner.hardware['display'][b];owner.hardware_changed.emit()
            assert second.cancelled and not rates.values and not rates.jobs
            owner.hardware['display'][b]=Device('外屏','DISPLAY3');owner.hardware_changed.emit()
            assert rates.jobs[b].target.number=='DISPLAY3'
        finally:rates.close()


def check_taskbar(strip, output):
    from PyQt5.QtWidgets import QApplication,QDialog
    from PyQt5.QtCore import QPointF,Qt
    from PyQt5.QtGui import QColor,QFontMetricsF,QPainter,QPixmap
    from taskbar_device_settings import TaskbarDeviceDialog
    from resource_devices import Device, device_key
    from resource_options import clean_task_devices
    service=strip.service;cfg=service.cfg
    check_desktop_rates(QApplication.instance())
    original=strip.geometry(),strip.page,strip.device_turn
    g1,g2=[device_key('gpu',key) for key in ('a','b')]
    d1,d2=[device_key('display',key) for key in ('a','b')]
    hardware={'gpu':{g1:Device('显卡 A',10),g2:Device('显卡 B',20)},
              'display':{d1:Device('显示器 A','DISPLAY1'),d2:Device('显示器 B','DISPLAY2')}}
    rules={'gpu':dict(mode='rotate',devices=[g1,g2]),'fps':dict(mode='rotate',devices=[d1,d2])}
    assert clean_task_devices(rules,True)==rules
    def cells():
        return {item[2]:item for pair in strip.cells for item in pair if item}
    try:
        with patch.dict(cfg,resource_task_readout_mode='multi',resource_task_devices=rules,resource_task_rotate_interval=2,
                        resource_task_music=False,resource_task_metrics=['cpu','gpu','memory','fps','network']), \
                patch.object(service,'hardware',hardware),patch.object(strip,'underMouse',return_value=False), \
                patch.object(service,'screen_fps',SimpleNamespace(values={d1:0.,d2:59.7})), \
                patch.object(service,'device_readings',{'gpu_devices':{g1:15.,g2:62.}}), \
                patch.dict(service.latest,cpu=24,memory=(48.1,8,16),network=(1024,2048)):
            parent=QDialog();parent.service=service
            dialog=TaskbarDeviceDialog(parent,('fps','gpu'),{})
            try:
                dialog.mode.setCurrentIndex(dialog.mode.findData('rotate'));dialog.all.setChecked(False)
                for i in range(dialog.list.count()):dialog.list.item(i).setCheckState(Qt.Checked)
                dialog.metrics.setCurrentIndex(1);dialog.mode.setCurrentIndex(dialog.mode.findData('fixed'))
                dialog.fixed.setCurrentIndex(dialog.fixed.findData(g2))
                dialog.metrics.setCurrentIndex(0);dialog.show();QApplication.processEvents()
                assert dialog.grab().save(str(output/'taskbar-display-selection.png'))
                dialog.accept()
                assert dialog.result()==QDialog.Accepted and clean_task_devices(dialog.rules,True)=={
                    'fps':rules['fps'],'gpu':{'mode':'fixed','devices':[g2]}}
            finally:dialog.close();dialog.deleteLater();parent.deleteLater()
            strip.resize(410,40);strip.page=strip.device_turn=0;strip.refresh();strip.grab()
            first=cells();bounds=list(strip.text_bounds)
            assert strip.page_count==1 and len(bounds)==6 and strip.rotation.interval()==2000 and strip.rotation.isActive()
            assert first['gpu'][1]=='15%' and first['fps'][1]=='0'
            assert first['gpu'][0]=='GPU1' and first['fps'][0]=='FPS1'
            assert strip.grab().save(str(output/'taskbar-devices-first.png'))
            positions={}
            class RecordingPainter(QPainter):
                def drawText(self,*args):
                    if len(args)==2 and isinstance(args[0],QPointF):
                        positions.setdefault(args[1],[]).append(args[0].x())
                    return super().drawText(*args)
            with patch.object(strip,'surface_rgb',(244,244,244)),patch('taskbar_readout.QPainter',RecordingPainter), \
                    patch.dict(service.latest,network=(0,32*1024)),patch.dict(cfg,resource_readout_labels={'gpu':'Graphics','cpu':'C'}):
                strip.resize(620,68)
                for size in (8,11,18):
                    with patch.dict(cfg,resource_task_font=size):
                        with patch.dict(service.latest,network=(1023*1024,8*1024)):
                            strip.refresh();strip.grab()
                        positions.clear();strip.refresh();strip.grab()
                        fm=QFontMetricsF(strip.readout_font()[0])
                        assert positions['C']==positions['Graphics1'] and positions['24%']==positions['15%']
                        assert positions['↑']==positions['↓'] and positions['32'][0] in positions['0'] and positions['KB/s']==positions['B/s']
                        assert positions['15%'][0]-positions['Graphics1'][0]-fm.horizontalAdvance('Graphics1')>=fm.horizontalAdvance(' ')
                        assert positions['32'][0]-positions['↑'][0]-max(fm.horizontalAdvance(a) for a in '↑↓')>=fm.horizontalAdvance(' ')
                        available=positions['KB/s'][0]-positions['32'][0]
                        assert fm.horizontalAdvance('32')<=available<fm.horizontalAdvance('1023')
                        with patch.dict(service.latest,network=(128*1024,8*1024)):
                            positions.clear();strip.refresh();strip.grab()
                            assert positions['8']==positions['128'] and len(set(positions['KB/s']))==1
                            unit_gap=positions['KB/s'][0]-positions['128'][0]-fm.horizontalAdvance('128')
                            assert 0<=unit_gap<=2,(size,unit_gap)
            strip.resize(410,40)
            preview_metrics=['cpu_temp','cpu_power','gpu_temp','gpu_power','memory','fps','network','cpu_fan','board_fan']
            sample_sensors={key:dict(label=label,source='测试控制器',value=value) for key,label,value in (
                ('cpu_temp','CPU 温度',68.9),('cpu_power','CPU 功率',9.18),('gpu_temp','GPU 温度',51.7),
                ('gpu_power','GPU 功率',9.14),('cpu_fan','CPU 风扇',2547.2),('board_fan','主板风扇',534.9))}
            fixed={metric:dict(mode='fixed',devices=rule['devices'][:1]) for metric,rule in rules.items()}
            preview_rgb=(54,46,108)
            with patch.object(strip,'surface_rgb',preview_rgb), patch.object(service,'sensors',SimpleNamespace(values=sample_sensors)), \
                    patch.dict(cfg,resource_task_metrics=preview_metrics,resource_task_devices=fixed), \
                    patch.dict(service.latest,network=(128*1024,8*1024),memory=(88.9,8,16)),patch.dict(service.screen_fps.values,{d1:122.}):
                strip.refresh();strip.resize(strip.preferred_width(),40);frame=strip.grab()
                assert strip.page_count==1 and {'cpu_fan','board_fan'}<=cells().keys()
                assert [cells()[key][0] for key in preview_metrics[:4]]==['CPUT','CPUP','GPUT','GPUP']
                assert [cells()[key][0] for key in ('cpu_fan','board_fan')]==['CPUF','MBF']
                canvas=QPixmap(frame.size());canvas.setDevicePixelRatio(frame.devicePixelRatioF())
                canvas.fill(QColor(*preview_rgb));p=QPainter(canvas);p.drawPixmap(0,0,frame);p.end()
                assert canvas.save(str(output/'taskbar-aligned-readings.png'))
            strip.resize(410,40);strip.refresh();strip.grab();bounds=list(strip.text_bounds)
            strip.advance_readout();strip.grab()
            second=cells()
            assert second['gpu'][1]=='62%' and second['fps'][1]=='60' and '显示器 B' in second['fps'][4]
            assert strip.page==0 and bounds==strip.text_bounds and all(first[k]==second[k] for k in ('cpu','memory','net_up','net_down'))
            assert strip.grab().save(str(output/'taskbar-devices-second.png'))
            with patch.object(strip.placement,'fullscreen',True):
                strip.advance_readout();assert strip.device_turn==1 and strip.page==0
            cfg['resource_task_devices']={k:dict(mode='fixed',devices=[ids['devices'][1]]) for k,ids in rules.items()}
            strip.refresh();assert not strip.rotation.isActive() and cells()['gpu'][3]==62 and cells()['fps'][3]==59.7
            assert cells()['gpu'][0]=='GPU' and cells()['fps'][0]=='FPS'
            cfg['resource_task_devices']['fps']=dict(mode='rotate', devices=[d2])
            strip.refresh();assert cells()['fps'][0]=='FPS' and not strip.rotation.isActive()
            del service.screen_fps.values[d2]
            strip.refresh();assert cells()['fps'][1]=='—'
            cfg['resource_task_devices']={};cfg['resource_task_readout_mode']='single'
            cfg['resource_gpu_device']='';cfg['resource_display_device']=''
            del service.device_readings['gpu_devices'][g2]
            strip.refresh();assert not strip.rotation.isActive() and cells()['fps'][3]==0 and cells()['gpu'][3]==15
            assert cells()['gpu'][0]=='GPU' and cells()['fps'][0]=='FPS'
    finally:
        bounds,strip.page,strip.device_turn=original;strip.setGeometry(bounds);strip.refresh()
