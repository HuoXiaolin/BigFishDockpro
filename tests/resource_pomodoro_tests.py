"""Native status card, timer persistence, and collapsed reminder regression."""
import copy
from datetime import datetime
import json
import tempfile
from pathlib import Path
import time
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch
import wave

from PyQt5.QtCore import QDate, QDateTime, QEvent, QPointF, QRectF, QTimer, Qt
from PyQt5.QtGui import QMouseEvent
from PyQt5.QtWidgets import QApplication, QBoxLayout, QDateTimeEdit, QLineEdit, QPlainTextEdit, QPushButton


def audio_regressions(api,service,checks):
    from resource_reminder_audio import CUE_SPACING_MS, SOUND_DIR, SOUND_KINDS, winsound
    from resource_settings import ResourceOptions

    waveforms=set()
    for kind in SOUND_KINDS:
        with wave.open(str(SOUND_DIR / (kind + '.wav')),'rb') as sound:
            duration=1000*sound.getnframes()/sound.getframerate()
            assert 350<=duration<=700<CUE_SPACING_MS
            assert (sound.getnchannels(),sound.getsampwidth(),sound.getcomptype())==(1,2,'NONE')
            waveforms.add(sound.readframes(sound.getnframes()))
    assert len(waveforms)==len(SOUND_KINDS)==7

    settings=ResourceOptions(service)
    switch=settings.fields['resource_reminder_sound']
    weather=settings.fields['resource_weather_alert_sound']
    assert switch.isChecked()
    assert not weather.isChecked()
    flags=winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT
    with patch.object(winsound,'PlaySound') as playback:
        try:
            service.play_reminder_sound('agenda')
            with patch.object(service.runtime.dock,'preview',False),patch.object(service.runtime,'game_active',True):
                service.play_reminder_sound('agenda')
            playback.assert_not_called()
            with patch.object(service.runtime.dock,'preview',False):
                for kind in ('agenda','water','agenda','battery','water'):
                    service.play_reminder_sound(kind)
            player=service.reminder_audio
            playback.assert_called_once_with(str(SOUND_DIR / 'agenda.wav'),flags)
            assert list(player.pending)==['water','battery'] and player.timer.isActive()
            player.timer.stop();player.timer.timeout.emit()
            assert playback.call_args.args==(str(SOUND_DIR / 'water.wav'),flags)
            switch.setChecked(False)
            assert settings.commit() and api.load_config()['resource_reminder_sound'] is False
            assert playback.call_args.args==(None,0) and not player.pending and not player.timer.isActive()
            player.timer.timeout.emit()
            with patch.object(service.runtime.dock,'preview',False):
                service.play_reminder_sound('agenda')
            assert playback.call_count==3
            switch.setChecked(True)
            assert settings.commit() and api.load_config()['resource_reminder_sound'] is True
            assert playback.call_count==3
            with patch.object(service.runtime.dock,'preview',False):
                service.play_reminder_sound('quota')
            assert playback.call_args.args==(str(SOUND_DIR / 'quota.wav'),flags) and playback.call_count==4
            with patch.object(service.runtime.dock,'preview',False):
                service.play_reminder_sound('weather')
            assert 'weather' not in player.pending
            weather.setChecked(True)
            assert settings.commit() and api.load_config()['resource_weather_alert_sound'] is True
            with patch.object(service.runtime.dock,'preview',False):
                service.play_reminder_sound('weather')
            assert 'weather' in player.pending
            weather.setChecked(False)
            assert settings.commit() and 'weather' not in player.pending and player.current=='quota'
        finally:
            if service.reminder_audio:service.reminder_audio.stop()
            settings.reject();settings.deleteLater()
    checks.append('Seven distinct bundled WAV clips fit the queue spacing. The weather switch removes its queued cue without stopping other reminders. The master switch stops playback and clears the queue. Preview and pause stay silent.')


def assert_single_caption(dialog):
    from ui_style import SettingsHeader
    from window_layers import native

    headers = dialog.findChildren(SettingsHeader)
    assert len(headers) == 1 and headers[0].isVisible()
    assert dialog.windowFlags() & Qt.FramelessWindowHint
    style = native().GetWindowLongW(int(dialog.winId()), -16)  # GWL_STYLE
    caption = 0x00C00000  # WS_CAPTION
    assert style & caption != caption, f'Unexpected native caption: {style:#x}'
    return headers[0]


def check_agenda_order(page, checks):
    from resource_agenda import normalize_events
    from ui_test_events import Events

    agenda = page.model
    from resource_compact import compact_badges
    from datetime import datetime
    noon=datetime(2026,11,27,12,0).timestamp()
    with patch.dict(agenda.owner.cfg,resource_compact_metrics=['agenda'],resource_agenda=True,
                    resource_component_locations={'agenda':'capsule'},resource_alert_almanac=False), \
         patch.object(agenda,'clock',return_value=noon), patch.object(agenda.owner,'reminders',return_value=[]):
        for offset, suffix in ((-60,'进行中'),(3600,'13:00'),(86400,'11/28')):
            with patch.object(agenda,'next_event',return_value=dict(title='项目周会',start=noon+offset)):
                assert ('agenda','项目周会 · '+suffix) in compact_badges(agenda.owner)[0]
    now = int(agenda.clock())
    clock = [now]
    fixtures = (
        ('结束', -180, -60, False),
        ('进行', -60, 90, True),
        ('即将开始', 120, 360, True),
        ('提醒', 150, 420, False),
        ('稍后开始', 600, 720, True),
    )
    rows = normalize_events([dict(id=f'{index:032x}', title=title, start=now+start, end=now+end, ack=ack)
                             for index, (title, start, end, ack) in enumerate(fixtures)], strict=True)

    def titles():
        return [page.rows.item(i).data(Qt.UserRole+1)[0] for i in range(page.rows.count())]

    with patch.object(agenda, 'clock', lambda: clock[0]), patch.dict(agenda.owner.cfg, resource_agenda_events=rows):
        page.calendar.setSelectedDate(QDateTime.fromSecsSinceEpoch(now).date())
        page.refresh()
        assert titles() == ['提醒', '进行', '即将开始', '稍后开始', '结束'], titles()
        assert page.rows.item(0).data(Qt.UserRole+1)[-1] == ' · 提醒中'
        page.rows.setCurrentRow(2)
        selected = page.selected()
        agenda.owner.cfg['resource_alert_agenda'] = False
        page.order_timer.stop()
        clock[0] = now+89.95
        page.refresh()
        assert titles() == ['进行', '即将开始', '提醒', '稍后开始', '结束'], titles()
        assert 0 < page.order_timer.interval() <= 60
        clock[0] = now+90
        Events.qWait(100)
        assert titles() == ['即将开始', '提醒', '稍后开始', '结束', '进行'], titles()
        assert page.selected() == selected and page.order_timer.isActive()
        page.hide()
        assert not page.order_timer.isActive()
        page.show()
        assert page.order_timer.isActive()
    page.refresh()
    checks.append('Agenda orders reminders, ongoing, upcoming, and ended events. Visible rows re-sort at their time boundaries with reminders disabled, retain selection, and stop timing when hidden.')


def check_synced_agenda_editor(page, app, output, checks):
    from private_storage_fixture import private_storage
    from resource_task_calendars import task_events, token_account
    from ui_style import ModernSpinBox, apply_theme

    agenda = page.model
    sync = agenda.owner.get_calendar_sync()
    now = int(agenda.clock())
    day = QDateTime.fromSecsSinceEpoch(now).date().toString('yyyy-MM-dd')
    row, = task_events('nexttodo', [dict(id='date-fixture', title='完成交付检查', due=dict(date=day))],
                       now-86400, now+86400)
    errors = []
    original_theme = app._fish_theme_light

    def submit(light, minutes):
        modal = QApplication.activeModalWidget()
        try:
            assert modal.windowTitle() == '日程提醒设置'
            assert_single_caption(modal)
            assert not modal.findChildren(QDateTimeEdit)
            fields = {field.accessibleName(): field for field in modal.findChildren(QLineEdit)}
            for name, value in (('标题', row['title']), ('日期', day)):
                field = fields[name]
                assert field.isReadOnly() and field.text() == value and not field.hasSelectedText()
                assert field.visibleRegion().boundingRect().height() == field.height()
            modal.findChild(ModernSpinBox).setValue(minutes)
            save = next(button for button in modal.findChildren(QPushButton) if button.text() == '保存')
            assert modal.childAt(save.mapTo(modal, save.rect().center())) is save
            assert modal.grab().save(str(output/('agenda-reminder-light.png' if light else 'agenda-reminder-dark.png')))
            save.click()
        except Exception as error:
            errors.append(error)
        finally:
            if modal and modal.isVisible():modal.reject()

    with private_storage(checks):
        try:
            account = token_account('nexttodo', 'fixture-token', 'local')
            assert sync.store('nexttodo', dict(account=account, updated=now, events=[row], truncated=False))
            for light, minutes in ((True, 10), (False, 15)):
                apply_theme(app, light)
                QTimer.singleShot(50, lambda: submit(light, minutes))
                page.edit(row['id'])
                assert not errors, errors
                assert sync.states['nexttodo']['events'] == [dict(row, lead=minutes, ack=False)]
        finally:
            sync.forget('nexttodo')
            apply_theme(app, original_theme)
    checks.append('Synced NextTodo reminder editor has one caption and a readable, control-free date in both themes. Save persists only the reminder settings.')


def calendar_account_ui(options, service, app, output, checks):
    from private_storage_fixture import private_storage

    with private_storage(checks):
        check_calendar_account_ui(options, service, app, output, checks)


def check_calendar_account_ui(options, service, app, output, checks):
    from traceback import format_exc

    from PyQt5.QtGui import QTextCursor
    from PyQt5.QtWidgets import QMessageBox
    from resource_calendar_settings import CalendarAccounts
    from resource_task_calendars import token_account

    accounts=options.findChild(CalendarAccounts)
    sync=accounts.sync
    errors=[]
    visible=options.isVisible()
    try:
        assert not accounts.rows
        state=dict(account=token_account('nexttodo','fixture-token','https://next.invalid'),
                   updated=int(time.time()),events=[],truncated=False)
        assert sync.store('nexttodo',state)
        sync.changed.emit()
        options.show();app.processEvents()
        row=accounts.rows['nexttodo']
        assert '已连接' in row.status.text() and '上次同步' in row.status.text()
        assert not accounts.empty.isVisible() and row.edit.isVisible() and row.remove.isVisible()

        def rename():
            modal=QApplication.activeModalWidget()
            try:
                assert modal.windowTitle()=='编辑日程账号'
                assert_single_caption(modal)
                modal.findChild(QLineEdit).setText('项目待办')
                next(control for control in modal.findChildren(QPushButton) if control.text()=='保存').click()
            except Exception:
                errors.append(format_exc())
            finally:
                if modal and modal.isVisible():modal.reject()

        QTimer.singleShot(50,rename)
        row.edit.click()
        assert not errors and row.title.text()=='NextTodo · 项目待办',errors
        assert options.grab().save(str(output/'calendar-account-management.png'))

        def check_reauthorization():
            modal=QApplication.activeModalWidget()
            try:
                header=assert_single_caption(modal)
                assert modal.source.currentData()=='nexttodo' and not modal.source.isEnabled()
                assert modal.endpoint.text()=='https://next.invalid' and modal.token.text()==''
                assert modal.connect_account.text()=='更新令牌并同步'
                modal.resize(modal.minimumWidth(),modal.height())
                message='Cloudflare 拦截了日程接口（HTTP 403，错误 1010）。请联系服务器管理员检查防护规则。\n请核对服务器地址和连接状态。'
                sync.errors['nexttodo']=message
                sync.changed.emit();app.processEvents();modal.grab()
                error=modal.error
                assert error.isVisible() and error.toPlainText()==message
                assert error.verticalScrollBar().maximum()==0
                assert error.geometry().bottom()<modal.connect_account.geometry().top()
                assert modal.token.isVisible() and modal.token.height()>=20, modal.token.geometry()
                assert modal.token_fields.rect().contains(modal.token.geometry()), (
                    modal.token_fields.rect(),modal.token.geometry(),modal.token_fields.minimumSizeHint())
                assert modal.grab().save(str(output/'calendar-connection-error.png'))
                extended=message+'\n'+'diagnostic-reference-'*64+'\n错误详情已结束。'
                sync.errors['nexttodo']=extended
                sync.changed.emit();app.processEvents();modal.grab()
                assert error.toPlainText()==extended and error.horizontalScrollBar().maximum()==0
                assert error.verticalScrollBar().maximum()>0
                error.moveCursor(QTextCursor.End)
                assert error.cursorRect().bottom()<=error.viewport().height()
                header.close.click()
                assert not modal.isVisible()
            except Exception:
                errors.append(format_exc())
            finally:
                if modal and modal.isVisible():modal.reject()

        QTimer.singleShot(50,check_reauthorization)
        row.authorize.click()
        assert not errors,errors
        with patch.object(QMessageBox,'question',return_value=QMessageBox.Cancel):
            row.remove.click()
        assert 'nexttodo' in sync.states
        with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes),patch.object(service.runtime.dock,'preview',False):
            row.remove.click()
        assert not accounts.rows and accounts.empty.isVisible()
    finally:
        if 'nexttodo' in sync.states:
            sync.forget('nexttodo')
            sync.changed.emit()
        if not visible:options.hide()
    checks.append('Calendar settings show the connected account, last sync and actions. Add, edit and reauthorization show one custom caption without a Windows caption. Editing persists the name, removal confirms, and error details wrap and scroll at the smallest width.')


def run(api,runtime,app,output,checks):
    from bluetooth_gauge import devices
    from device_status import DeviceStatus, battery_status
    from resource_pomodoro import DEFAULT_STATE, Pomodoro, read_state
    from resource_pomodoro_view import reminder_ink
    from resource_options import DEFAULTS
    from resource_system_view import battery_ink
    service=runtime.resources;cfg=runtime.dock.cfg;before=copy.deepcopy(cfg)
    audio_regressions(api,service,checks)
    previous_model=service.pomodoro;service.pomodoro=None
    if previous_model:previous_model.timer.stop()
    previous_agenda=service.agenda;service.agenda=None
    if previous_agenda:previous_agenda.timer.stop()
    model=agenda=None

    assert battery_status(1,8,62)==(62,'charging')
    assert battery_status(1,128,255)==(None,'ac')
    assert battery_status(1,1,100)==(100,'full')
    assert battery_status(255,255,255)==(None,'unknown')
    assert battery_ink(12,'battery',True,'#888888')!=battery_ink(12,'charging',True,'#888888')
    for light in (True,False):
        for levels in ((15,8,0),(35,25,16),(100,65,36)):
            assert len({battery_ink(level,'battery',light,'#888888') for level in levels})==3
        assert reminder_ink('battery',light,8)==battery_ink(8,'battery',light,'#888888')
    reader=DeviceStatus.__new__(DeviceStatus);reader.connection_cache=None
    from resource_status import connection_labels
    with patch.object(reader,'network_profile',side_effect=('办公网络','')) as profile, \
         patch.object(reader,'connected_ssid',return_value='办公无线') as ssid:
        assert reader.connection_name(b'wireless','Wi-Fi',20,True)==('Wi-Fi','办公无线')
        assert reader.connection_name(b'wireless','Wi-Fi',24,True)==('Wi-Fi','办公无线')
        ssid.assert_called_once();profile.assert_not_called()
        assert reader.connection_name(b'ethernet','以太网',25)==('以太网','办公网络')
        assert connection_labels(reader.connection_name(b'ethernet','以太网',31))==('以太网','网络名称未知')
        assert reader.connection_name(None,'',32)==''
    try:
        cfg['resource_enabled']=False;service.sync()
        with tempfile.TemporaryDirectory(prefix='fishdock-pomodoro-') as folder:
            cfg.update(copy.deepcopy(DEFAULTS))
            cfg.update(resource_enabled=True,resource_collapsed=False,resource_auto_hide=False,resource_alert_almanac=False,
                       resource_open_page='resources',resource_bluetooth=True,resource_face=True,resource_cpu_power=True,
                       resource_expanded_width=620,resource_expanded_height=340,
                       resource_focus_minutes=25,resource_water_interval=45,
                       resource_background='custom',resource_appearance=dict(material='liquid',theme='light',
                           color='',opacity=52,blur=8,highlight=45))
            service.sync()
            window=service.window
            window.select_page('resources')
            now=time.monotonic()
            assert 'system_status' in service.active_keys() and 'brightness' in service.sensors.keys
            sensors=service.sensors
            sensors.values['cpu_power']={'value':8,'source':'演示数据','label':'CPU 封装功率'}
            service.sensors.values['brightness']={'value':76,'source':'Windows WMI','label':'亮度'}
            service.bluetooth.publish(devices([dict(id='00000000001A',name='BOW5.0',level=79)]),'')
            service.accept_sample(dict(time=now,cpu=18,memory=(64,10.2*2**30,16*2**30),gpu=22,network=(393216,83968),
                system_status=dict(battery=(62,'charging'),volume=(44,False),connection=('WLAN','办公无线'))))
            app.processEvents()
            status=window.system_readout.accessibleName()
            assert all(value in status for value in ('62%','充电中','44%','76%','WLAN 办公无线')) and 'bps' not in status
            assert window.rings.height()==17 and window.rings.parent() is window.battery_section
            assert window.sensor_columns.geometry().top()==window.battery_section.geometry().top()
            assert window.sensor_columns.height()==window.battery_section.height()
            assert window.graph.height()==window.rank_section.height()
            assert window.battery_section.grab().save(str(output/'readme-device-status.png'))
            assert window.grab().save(str(output/'device-status-expanded.png'))
            service.latest['system_status']=dict(battery=(12,'battery'),volume=(44,True),connection='')
            service.sensors.values.pop('brightness');service.display();app.processEvents()
            assert all(value in window.system_readout.accessibleName() for value in ('12%','静音','亮度 —','未连接'))
            assert window.battery_section.grab().save(str(output/'device-status-low.png'))

            peripherals=SimpleNamespace(rows=[
                dict(id='p310',name='华硕天选 P310',level=94,state='active',ink='#35adb3'),
                dict(id='mouse',name='鼠标',level=33,state='charging',ink='#41b66a'),
                dict(id='keyboard',name='键盘',level=26,state='sleeping',stale=True,ink='#8297c9'),
            ],status='',refresh=Mock())
            with patch.dict(cfg,resource_peripheral_profiles=[{}]), patch.object(service,'peripherals',peripherals):
                with patch.object(service.bluetooth,'refresh') as refresh_bluetooth:
                    window.refresh_battery_rows()
                    assert window.rings.height()==51 and not window.battery_next.isHidden()
                    summary=window.rings.accessibleName()
                    assert all(value in summary for value in ('蓝牙 · BOW5.0 · 79%', '2.4G · 华硕天选 P310 · 94%', '充电中'))
                    from resource_compact import status_values
                    with patch.dict(cfg,resource_compact_metrics=['bluetooth']):
                        badges=status_values(service)
                        assert len(badges)==1 and badges[0][:2]==('bluetooth','外设电量')
                        assert {row['source'] for row in badges[0][3]}=={'bluetooth','2.4g'}
                    window.battery_refresh.click()
                    refresh_bluetooth.assert_called_once()
                    peripherals.refresh.assert_called_once()
                    window.battery_next.click()
                    assert window.rings.height()==17 and '上次 26% · 休眠' in window.rings.accessibleName()
                    with patch.dict(cfg,resource_bluetooth=False,resource_system_status=False):
                        window.refresh_dashboard()
                        assert window.battery_title.text()=='外设电量' and window.battery_next.isHidden()
                        assert window.rings.height()==51 and 'BOW5.0' not in window.rings.accessibleName()
            window.refresh_dashboard()
            assert window.rings.height()==17 and 'BOW5.0' in window.rings.accessibleName()
            checks.append('Expanded device battery shows Bluetooth and 2.4G together, refreshes both, paginates together and stays visible for 2.4G-only profiles.')

            from resource_compact import compact_badges,plan,status_values
            from resource_options import COMPACT_DEVICE
            from resource_settings import ResourceOptions
            previous_metrics=list(cfg['resource_compact_metrics'])
            previous_pins=list(cfg['resource_compact_pinned'])
            from calendar_almanac import almanac
            from calendar_almanac_tests import check_badge_expansion
            from datetime import date
            with patch('calendar_almanac.almanac',return_value=almanac(date(2026,11,22))):
                settings=ResourceOptions(service);settings.tabs.setCurrentIndex(9)
                toggle=settings.fields['resource_alert_almanac'];toggle.setChecked(True)
                settings.fields['resource_almanac_lunar'].setChecked(False)
                settings.fields['resource_almanac_interval'].setValue(13)
                settings.tabs.setCurrentIndex(2);settings.tabs.setCurrentIndex(9)
                assert settings.commit()
                saved=api.load_config()
                assert saved['resource_alert_almanac'] and saved['resource_almanac_term'] and saved['resource_almanac_civil']
                assert not saved['resource_almanac_lunar'] and saved['resource_almanac_interval']==13
                check_badge_expansion(service,app)
                assert service.fold(True)
                settings.close();settings.deleteLater()
                settings=ResourceOptions(service);settings.tabs.setCurrentIndex(9)
                toggle=settings.fields['resource_alert_almanac']
                assert not settings.fields['resource_almanac_lunar'].isChecked() and settings.fields['resource_almanac_interval'].value()==13
                toggle.setChecked(False);assert settings.commit() and not api.load_config()['resource_alert_almanac']
                window.grab();assert 'almanac' not in window.reminder_kinds
                settings.close();settings.deleteLater();service.fold(False);app.processEvents()
            checks.append('The compact holiday controls retain each calendar and a 13-second interval across tabs, saving and reopening. Clicking the badge opens the chosen page; disabling it removes the badge.')
            options=ResourceOptions(service);options.tabs.setCurrentIndex(2)
            for key in COMPACT_DEVICE:options.compact_fields[key].setChecked(True)
            fmt=options.fields['resource_clock_format'];fmt.setCurrentIndex(fmt.findData('date_seconds'))
            assert options.commit()
            assert set(COMPACT_DEVICE)<=set(cfg['resource_compact_metrics'])
            assert not set(COMPACT_DEVICE)&set(cfg['resource_compact_pinned'])
            assert api.load_config()['resource_clock_format']=='date_seconds'
            options.deleteLater()
            assert service.fold(True)
            assert {'battery','connection','volume'}<=service.active_keys() and 'system_status' not in service.active_keys()
            assert 'brightness' in service.sensors.keys
            service.sensors.values['brightness']={'value':76,'source':'演示数据','label':'亮度'}
            service.accept_sample(dict(time=time.monotonic(),battery=(62,'charging'),volume=(44,False),connection=('WLAN','办公无线')))
            assert ('connection','WLAN','办公无线',('WLAN','办公无线')) in status_values(service)
            status={key:value for key,_,value,_ in status_values(service)}
            assert {key:status[key] for key in COMPACT_DEVICE}==dict(battery='62%',connection='办公无线',volume='44%',brightness='76%')
            layout=plan(window,window.width())
            assert layout['clock']==('%Y-%m-%d','%H:%M:%S')
            assert window.grab().save(str(output/'readme-compact-status.png'))
            assert set(window.status_bounds)=={*COMPACT_DEVICE,'bluetooth'}
            assert not set(window.compact_shown)&set(window.status_bounds)
            for rect in window.status_bounds.values():
                assert QRectF(window.rect()).contains(rect)
                assert rect.center().y()==window.height()/2
                assert not any(rect.intersects(bounds) for bounds in window.compact_bounds)
            assert service.set_options(resource_compact_metrics=previous_metrics,resource_compact_pinned=previous_pins,resource_clock_format='time')
            assert not ({'battery','connection','volume'} & service.active_keys()) and 'brightness' not in service.sensors.keys
            assert service.fold(False)

            clock=[datetime(2026,11,9,14,0).timestamp()]
            model=service.pomodoro=Pomodoro(service,lambda:clock[0])
            model.path=Path(folder)/'timer.json'
            model.state=dict(DEFAULT_STATE);model.changed.connect(service.reminders_changed)
            window.select_page('pomodoro');app.processEvents()
            assert 'system_status' not in service.active_keys() and (not service.sensors or 'brightness' not in service.sensors.keys)
            assert service.sensors is sensors and sensors.values['cpu_power']['value']==8
            page=window.view('pomodoro').content
            assert page.toggle.text()=='开始' and not page.water_switch.isChecked()
            page.water_switch.click();assert cfg['resource_water_enabled'] and model.water()[3]>clock[0]
            page.drink.click();page.drink.click();assert model.water()[1]==500
            page.undo.click();assert model.water()[1]==250
            page.drink.click();assert model.water()[1]==500
            page.toggle.click();assert model.focus()[1:3]==('running',1500)
            clock[0]+=53;model.sync()
            assert model.focus()[2]==1447 and read_state(model.path)['status']=='running'
            from resource_pomodoro_view import reminder_icon, ring
            with patch('resource_pomodoro_view.reminder_icon',wraps=reminder_icon) as marks, \
                 patch('resource_pomodoro_view.ring',wraps=ring) as circles:
                page.focus_summary.grab();page.water_summary.grab()
            assert [call.args[2] for call in marks.call_args_list]==['focus','water']
            focus_ring,water_ring=[call.args[1] for call in circles.call_args_list]
            assert focus_ring.center().y()==water_ring.center().y()
            for summary,circle,mark in zip((page.focus_summary,page.water_summary),
                                           (focus_ring,water_ring),marks.call_args_list):
                assert circle.center()==mark.args[1].center()
                assert summary.width()-circle.right()==3 and circle.left()>summary.width()/2
            assert service.set_options(resource_compact_metrics=[*previous_metrics,'pomodoro','water'],
                                       resource_compact_pinned=[*previous_pins,'pomodoro','water'],
                                       resource_alert_focus=False,resource_alert_water=False)
            assert service.fold(True)
            clock[0]+=1;model.sync();window.grab()
            compact,active=compact_badges(service)
            assert active==0 and dict(compact)=={'focus':'24:06','water':'500 mL'}
            window.grab();assert set(window.reminder_kinds)=={'focus','water'}
            assert model.timer.remainingTime()<=1100
            clock[0]-=1
            assert service.fold(False)
            window.select_page('pomodoro');app.processEvents()
            assert service.set_options(resource_compact_metrics=previous_metrics,resource_compact_pinned=previous_pins,
                                       resource_alert_focus=True,resource_alert_water=True)
            before_width,before_height=window.width(),window.height()
            window.resize(before_width,190);app.processEvents()
            assert window.grab().save(str(output/'readme-pomodoro.png'))
            window.resize(290,before_height);app.processEvents()
            # The width change reflows the cards before the scroll area's queued layout update.
            app.sendPostedEvents(None,QEvent.LayoutRequest)
            assert page.cards.direction()==QBoxLayout.TopToBottom
            assert window.view('pomodoro').verticalScrollBar().maximum()<=2
            for summary,action in ((page.focus_summary,page.toggle),(page.water_summary,page.drink)):
                assert summary.geometry().bottom()<action.geometry().top()
                assert action.geometry().bottom()<summary.parentWidget().height()
            assert window.grab().save(str(output/'pomodoro-narrow.png'))
            window.resize(before_width,before_height);app.processEvents()
            assert page.cards.direction()==QBoxLayout.LeftToRight

            page.toggle.click();assert page.toggle.text()=='继续'
            clock[0]+=45*60
            with patch.object(runtime.dock,'preview',False),patch.object(runtime.tray,'showMessage') as notify,patch.object(service,'play_reminder_sound') as sound:
                model.sync();model.sync()
                notify.assert_called_once()
                sound.assert_called_once_with('water')
            assert model.focus()[2]==1447 and model.badges()==(('water','喝水'),('paused','24:07'))
            assert service.set_options(resource_alert_water=False,resource_alert_focus=False)
            assert not model.badges() and model.water()[4] and model.focus()[1]=='paused'
            assert service.set_options(resource_alert_water=True,resource_alert_focus=True)
            page.toggle.click();assert model.focus()[1]=='running'
            assert service.fold(True);app.processEvents();window.grab()
            assert len(window.reminder_bounds)==2
            assert window.grab().save(str(output/'readme-pomodoro-compact.png'))
            point=window.reminder_bounds[0].center()
            global_point=QPointF(window.mapToGlobal(point.toPoint()))
            for kind,buttons in ((QEvent.MouseButtonPress,Qt.LeftButton),(QEvent.MouseButtonRelease,Qt.NoButton)):
                app.sendEvent(window,QMouseEvent(kind,point,global_point,Qt.LeftButton,buttons,Qt.NoModifier))
            assert not service.compact and window.page_key=='pomodoro'
            page.delay.click();assert not model.water()[4]
            clock[0]+=1448
            with patch.object(runtime.dock,'preview',False),patch.object(runtime.tray,'showMessage') as notify,patch.object(service,'play_reminder_sound') as sound:
                model.sync();model.sync()
                notify.assert_called_once()
                sound.assert_called_once_with('focus_done')
            assert model.badges()==(('focus_done','完成'),)
            assert service.set_options(resource_fold='ball') and service.fold(True)
            app.processEvents();assert window.grab().save(str(output/'pomodoro-ball.png'))
            page.rest_button.click();assert model.focus()==('rest','idle',300,300)
            model.toggle()
            clock[0]+=300
            with patch.object(runtime.dock,'preview',False),patch.object(runtime.tray,'showMessage') as notify,patch.object(service,'play_reminder_sound') as sound:
                model.sync();model.sync()
                notify.assert_called_once()
                sound.assert_called_once_with('rest_done')
            clock[0]+=86400;model.sync()
            assert model.water()[1]==0 and model.water()[3]>clock[0]
            assert service.set_options(resource_pomodoro=False)
            assert not model.timer.isActive() and not window.page_enabled('pomodoro') and not model.badges()

            assert service.set_options(resource_fold='pill',resource_alert_battery=True)
            assert service.fold(False)
            clock[0]=datetime(2026,11,9,11,23).timestamp()
            agenda=service.get_agenda();agenda.clock=lambda:clock[0]
            window.select_page('agenda');app.processEvents()
            agenda_page=window.view('agenda').content
            check_agenda_order(agenda_page, checks)
            check_synced_agenda_editor(agenda_page, app, output, checks)
            start=int(clock[0]+300);end=start+3600
            errors=[]
            def fill_agenda():
                modal=QApplication.activeModalWidget()
                try:
                    assert modal.windowTitle()=='新增日程'
                    assert_single_caption(modal)
                    title=next(field for field in modal.findChildren(QLineEdit) if field.accessibleName()=='标题')
                    title.setText('项目周会')
                    starts,ends=modal.findChildren(QDateTimeEdit)
                    assert starts.calendarPopup() and ends.calendarPopup()
                    starts.setDateTime(QDateTime.fromSecsSinceEpoch(start))
                    ends.setDateTime(QDateTime.fromSecsSinceEpoch(end))
                    save=next(b for b in modal.findChildren(QPushButton) if b.text()=='保存')
                    point=save.rect().center()
                    assert modal.childAt(save.mapTo(modal,point)) is save
                    assert modal.grab().save(str(output/'agenda-editor.png'))
                    for kind,buttons in ((QEvent.MouseButtonPress,Qt.LeftButton),(QEvent.MouseButtonRelease,Qt.NoButton)):
                        app.sendEvent(save,QMouseEvent(kind,QPointF(point),Qt.LeftButton,buttons,Qt.NoModifier))
                except Exception as error:
                    errors.append(error)
                finally:
                    if modal and modal.isVisible():modal.reject()
            QTimer.singleShot(50,fill_agenda)
            agenda_page.add_button.click()
            assert not errors,errors
            assert agenda.events[0]['title']=='项目周会' and agenda.events[0]['start']==start
            from ui_style import ModernComboBox
            from resource_agenda_import import parse_response,merge_import
            ding_time=lambda stamp:dict(dateTime=datetime.fromtimestamp(stamp).astimezone().isoformat())
            ding=dict(events=[dict(id='ding-sample',summary='设备调试复盘',start=ding_time(start+4*3600),end=ding_time(end+4*3600))])
            fei=dict(code=0,data=dict(items=[dict(event_id='fei-sample',summary='设计评审',
                     start_time=dict(timestamp=str(start+2*3600)),end_time=dict(timestamp=str(end+2*3600)))]))
            probe,skipped,more=parse_response('feishu',json.dumps(fei))
            assert len(probe)==1 and not skipped and not more and probe[0]['source']=='feishu'
            probe[0]['ack']=True
            refreshed=parse_response('feishu',json.dumps(fei))[0]
            assert merge_import(probe,refreshed)[0]['ack']
            options=ResourceOptions(service);options.tabs.setCurrentIndex(9)
            errors=[]
            def import_samples():
                modal=QApplication.activeModalWidget()
                try:
                    combo=modal.findChild(ModernComboBox)
                    editor=modal.findChild(QPlainTextEdit)
                    action=next(b for b in modal.findChildren(QPushButton) if b.text()=='导入日程')
                    for source,payload in (('dingtalk',ding),('feishu',fei),('feishu',fei)):
                        combo.setCurrentIndex(combo.findData(source))
                        editor.setPlainText(json.dumps(payload,ensure_ascii=False));action.click()
                        assert not editor.toPlainText()
                except Exception as error:
                    errors.append(error)
                finally:
                    if modal:modal.reject()
            def open_manual_import():
                connections=QApplication.activeModalWidget()
                try:
                    assert connections.windowTitle()=='日程账号接入'
                    assert_single_caption(connections)
                    assert '用钉钉扫码' in connections.steps.text()
                    assert connections.steps.height()>=connections.steps.heightForWidth(connections.steps.width())
                    connections.source.setCurrentIndex(connections.source.findData('feishu'))
                    app.processEvents()
                    assert '用飞书扫码' in connections.steps.text()
                    assert connections.steps.height()>=connections.steps.heightForWidth(connections.steps.width())
                    assert connections.token_fields.isHidden()
                    assert connections.grab().save(str(output/'calendar-settings.png'))
                    sync=connections.sync
                    cancelled=Event()
                    sync.job=SimpleNamespace(source='feishu',connecting=True,signed_in=False,cancelled=cancelled,
                                             requestInterruption=cancelled.set)
                    try:
                        sync.scan_info=('feishu','feishu-app','https://open.feishu.cn/page/launcher?fixture=1')
                        connections.update_status();app.processEvents()
                        assert connections.qr.isVisible() and not connections.qr.pixmap().isNull()
                        scan_height=connections.height()
                        assert connections.grab().save(str(output/'calendar-scan.png'))
                        connections.source.setCurrentIndex(connections.source.findData('dingtalk'))
                        assert connections.qr.isHidden()
                        sync.job.source='dingtalk'
                        sync.transfer=('dingtalk','download',8*1024**2,24*1024**2)
                        connections.update_status();app.processEvents()
                        assert connections.progress.isVisible() and connections.progress.value()==8*1024**2
                        assert '8.0 / 24.0 MB' in connections.status.text() and '33%' in connections.status.text()
                        assert connections.height() < scan_height
                        assert connections.connect_account.text()=='取消下载'
                        assert connections.grab().save(str(output/'calendar-download.png'))
                        connections.connect_account.click()
                        assert sync.job.cancelled.is_set() and connections.progress.isHidden()
                        sync.job=SimpleNamespace(source='tencent',connecting=True,signed_in=False,cancelled=Event())
                        connections.source.setCurrentIndex(connections.source.findData('tencent'))
                        sync.scan_info=('tencent','tencent','https://meeting.tencent.com/marketplace/tencentmeeting-cli-auth.html?code=fixture')
                        connections.update_status();app.processEvents()
                        assert connections.qr.isVisible() and '腾讯会议' in connections.status.text()
                    finally:
                        sync.job=None;sync.scan_info=None;sync.transfer=None;connections.update_status()
                    connections.source.setCurrentIndex(connections.source.findData('dida'))
                    app.processEvents()
                    assert connections.token.isVisible() and connections.token.echoMode()==QLineEdit.Password
                    assert connections.endpoint.isHidden() and connections.qr.isHidden()
                    assert 'API 口令' in connections.steps.text()
                    connections.token.setText('discard-on-provider-switch')
                    connections.source.setCurrentIndex(connections.source.findData('nexttodo'))
                    app.processEvents()
                    assert connections.token.text()=='' and connections.endpoint.text()=='local'
                    assert connections.endpoint.isVisible() and connections.connect_account.text()=='连接并同步'
                    connections.token.setText('fixture-read-token')
                    with patch.object(sync,'connect_account',return_value=True) as connect:
                        connections.connect_account.click()
                        connect.assert_called_once_with('nexttodo',token='fixture-read-token',endpoint='local')
                    assert connections.token.text()==''
                    QTimer.singleShot(50,import_samples)
                    next(b for b in connections.findChildren(QPushButton) if b.text()=='手动导入…').click()
                except Exception as error:
                    errors.append(error)
                finally:
                    if connections:connections.reject()
            QTimer.singleShot(50,open_manual_import)
            next(b for b in options.findChildren(QPushButton) if b.text()=='日程账号接入…').click()
            assert not errors,errors
            calendar_account_ui(options,service,app,output,checks)
            options.deleteLater()
            assert api.load_config()['resource_agenda_events'][0]['title']=='项目周会'
            assert {event['source'] for event in agenda.events}=={'local','dingtalk','feishu'}
            from resource_tencent_login import meeting_rows
            meetings=meeting_rows([dict(meeting_id='fixture',subject='版本验收会议',start_time=start+3*3600,
                                        end_time=end+3*3600),
                                  dict(meeting_id='tomorrow',subject='项目演示',start_time=start+86400,
                                        end_time=end+86400)],start-3600,end+2*86400)
            assert agenda.save(merge_import(agenda.local_events,meetings))
            agenda_page.calendar.setSelectedDate(QDateTime.fromSecsSinceEpoch(start).date())
            day=agenda_page.calendar.selectedDate()
            assert agenda_page.rows.count()==4 and agenda_page.reminder.isVisible(),(agenda_page.rows.count(),window.page_key)
            assert agenda_page.calendar.markers[day.toPyDate()]=={'local','dingtalk','feishu','tencent'}
            assert not agenda_page.calendar.markers.get(day.addDays(-1).toPyDate())
            assert agenda_page.calendar.markers[day.addDays(1).toPyDate()]=={'tencent'}
            agenda_page.next_month.click()
            assert agenda_page.calendar.monthShown()==day.addMonths(1).month()
            today=QDate.currentDate()
            agenda_page.calendar.setSelectedDate(today.addMonths(-1))
            agenda_page.today.click()
            assert agenda_page.calendar.selectedDate()==today
            assert agenda_page.calendar.monthShown()==today.month()
            agenda_page.calendar.setSelectedDate(day)
            original_height=window.height();window.resize(window.width(),260);app.processEvents()
            last=agenda_page.rows.visualItemRect(agenda_page.rows.item(2))
            assert last.bottom()<agenda_page.rows.viewport().height(),(last,agenda_page.rows.viewport().size())
            assert window.grab().save(str(output/'agenda-small.png'))
            window.resize(window.width(),original_height);app.processEvents()
            progress=dict(cfg['clock_appearance']['progress'])
            progress['countdowns']=[dict(id='fixtureCountdown',title='发布倒数日',date=day.toString('yyyy-MM-dd'),time='14:00',repeat='once')]
            assert runtime.clock.save(clock_appearance=dict(cfg['clock_appearance'],progress=progress))
            assert 'countdown' in agenda_page.calendar.markers[day.toPyDate()] and agenda_page.rows.count()==5
            from calendar_markers import month_markers,countdowns
            marks=month_markers(service.calendar_entries(),countdowns(cfg),day.toPyDate(),2)
            assert marks[day.toPyDate()]==agenda_page.calendar.markers[day.toPyDate()]
            from resource_task_calendars import task_events
            tomorrow=day.addDays(1)
            tomorrow_15=QDateTime.fromString(tomorrow.toString('yyyy-MM-dd')+'T15:00:00',Qt.ISODate)
            dated_tasks=[*task_events('dida',[dict(id='demo-dida',title='整理项目交付清单',status=0,
                dueDate=tomorrow_15.toString(Qt.ISODate))],start,end+2*86400),
                *task_events('nexttodo',[dict(id='demo-nexttodo',title='发出设计评审材料',
                    due=dict(date=tomorrow.toString('yyyy-MM-dd'),time='16:30'))],start,end+2*86400)]
            previous_events=agenda.local_events
            assert agenda.save(merge_import(previous_events,dated_tasks))
            agenda_page.calendar.setSelectedDate(tomorrow)
            app.processEvents()
            legend_labels=list(agenda_page.legend.values())
            assert set(agenda_page.legend)=={'local','dingtalk','feishu','tencent','dida','nexttodo','countdown'} | set(service.calendar_sync.states)
            from PyQt5.QtWidgets import QTableView
            grid=agenda_page.calendar.findChild(QTableView)
            widths=[grid.columnWidth(i) for i in range(7)]
            assert sum(widths)==grid.viewport().width() and max(widths)-min(widths)<=1
            assert all(label.font().pixelSize()>=11 and label.width()>=label.sizeHint().width()
                       for label in legend_labels)
            positions=[label.pos() for label in legend_labels]
            assert len({pos.y() for pos in positions[:3]})==1 and len({pos.x() for pos in positions[:3]})==3
            assert positions[3].x()==positions[0].x() and positions[3].y()>positions[0].y()
            assert agenda_page.calendar.markers[tomorrow.toPyDate()]=={'dida','nexttodo','tencent'}
            task_details=[agenda_page.rows.item(i).data(Qt.UserRole+1) for i in range(agenda_page.rows.count())]
            assert {row[3] for row in task_details}=={'dida','nexttodo','tencent'}
            assert all('截止' in row[1] for row in task_details if row[3] in ('dida','nexttodo'))
            assert window.grab().save(str(output/'readme-agenda.png'))
            assert agenda.save(previous_events)
            agenda_page.calendar.setSelectedDate(day)
            cfg['resource_appearance']['theme']='dark';window.sync_window();app.processEvents()
            assert window.grab().save(str(output/'agenda-dark.png'))
            cfg['resource_appearance']['theme']='light';window.sync_window()
            window.resize(window.width(),original_height);app.processEvents()
            assert service.set_options(resource_alert_agenda=False)
            assert not agenda.timer.isActive() and not agenda.due() and not service.reminders()
            assert service.set_options(resource_compact_metrics=[*previous_metrics,'agenda'],
                                       resource_compact_pinned=['agenda',*previous_pins])
            assert service.fold(True);app.processEvents()
            assert agenda.timer.isActive() and not agenda.due()
            view=plan(window,window.width())
            item=next(row for row in view['routine_badges'] if row[0]=='agenda')
            assert item[1].startswith(agenda.next_event()['title']+' · ')
            window.grab()
            point=window.reminder_bounds[window.reminder_kinds.index('agenda')].center()
            window.expand_from(point)
            assert not service.compact and window.page_key=='agenda'
            assert service.set_options(resource_compact_metrics=previous_metrics,resource_compact_pinned=previous_pins)
            assert service.set_options(resource_alert_agenda=True)
            agenda.announced.clear()
            with patch.object(runtime.dock,'preview',False),patch.object(runtime.tray,'showMessage') as notify,patch.object(service,'play_reminder_sound') as sound:
                agenda.sync();agenda.sync()
                notify.assert_called_once()
                sound.assert_called_once_with('agenda')
            assert service.fold(True)
            assert 'battery' in service.active_keys() and 'system_status' not in service.active_keys()
            with patch.object(runtime.dock,'preview',False),patch.object(runtime.tray,'showMessage') as notify,patch.object(service,'play_reminder_sound') as sound:
                for _ in range(2):service.accept_sample(dict(time=time.monotonic(),battery=(12,'battery')))
                notify.assert_called_once()
                sound.assert_called_once_with('battery')
            assert service.reminders()==(('agenda','项目周会'),('battery','12%'))
            app.processEvents();window.grab()
            assert window.reminder_kinds==['agenda','battery']
            assert window.grab().save(str(output/'readme-agenda-compact.png'))
            window.expand_from(window.reminder_bounds[0].center())
            assert window.page_key=='agenda' and not service.compact
            agenda_page.reminder.click();assert not agenda.due() and api.load_config()['resource_agenda_events'][0]['ack']
            assert agenda_page.reminder.text()=='恢复提醒'
            with patch.object(runtime.dock,'preview',False),patch.object(runtime.tray,'showMessage') as notify,patch.object(service,'play_reminder_sound') as sound:
                agenda_page.reminder.click();agenda.sync()
                notify.assert_called_once()
                sound.assert_called_once_with('agenda')
            assert agenda.due() and not api.load_config()['resource_agenda_events'][0]['ack']
            long_title='项目周会与跨部门供应链协同进度跟踪及验收工作安排、设备联调和交付问题复盘'
            assert agenda.update_event(agenda.due()[0]['id'],title=long_title)
            assert service.set_options(resource_halo=False,motion_enabled=True)
            assert service.fold(True);app.processEvents()
            window.grab()
            assert ('agenda',long_title) in window.marquees and window.animation.isActive()
            assert 37<=plan(window,window.width())['active_badges'][0][2]<=cfg['resource_info_width_agenda']
            from compact_text import MARQUEE_SPEED, MARQUEE_START_PAUSE, marquee_frame
            line=window.marquees['agenda',long_title]
            span=line.span
            travel=span/MARQUEE_SPEED
            assert window.animation.timerType()==Qt.PreciseTimer
            for cycle in range(3):
                arrival=MARQUEE_START_PAUSE+cycle*(travel+5)+travel
                assert marquee_frame(arrival-.01,span)[0]>0
                shift,wait=marquee_frame(arrival+.01,span)
                assert shift==0 and abs(wait-4.99)<.001
                assert marquee_frame(arrival+4.99,span)[0]==0
                assert marquee_frame(arrival+5.01,span)[0]>0
            since=line.since
            with patch('resource_panel.time.monotonic',return_value=since+MARQUEE_START_PAUSE+travel+2):
                window.sync_animation()
                assert window.marquees['agenda',long_title].since==since and 2999<=window.animation.interval()<=3001
            with patch('resource_panel.time.monotonic',return_value=since+MARQUEE_START_PAUSE+travel+5.1):
                window.animate()
                assert window.animation.interval()==16
            frame=window.grab().toImage()
            window.marquees['agenda',long_title].since-=2
            assert frame!=window.grab().toImage()
            window.marquees['agenda',long_title].since=time.monotonic()
            assert window.grab().save(str(output/'readme-agenda-marquee.png'))
            assert service.set_options(motion_enabled=False)
            assert not window.animation.isActive()
            options=ResourceOptions(service);options.tabs.setCurrentIndex(2)
            for key in ('resource_alert_agenda','resource_alert_focus','resource_alert_water','resource_alert_battery'):
                assert options.fields[key].isChecked();options.fields[key].setChecked(False)
            assert options.commit() and not service.reminders() and 'battery' not in service.active_keys()
            options.deleteLater()
            checks.append('Compact status icons, full date/time format, shared routine badges, scrolling agenda title and cancel/restore. Countdown and agenda markers share one projection for both calendars.')
    finally:
        cfg['resource_enabled']=False;service.sync()
        if model:
            model.timer.stop();model.deleteLater()
        if agenda:
            agenda.timer.stop();agenda.deleteLater()
        service.pomodoro=previous_model
        service.agenda=previous_agenda
        cfg.clear();cfg.update(before);service.sync();api.save_config(cfg);app.processEvents()
    checks.append('Computer status shares the sampler, shows charge/low/muted/missing states and aligns the top and bottom edges of both dashboard rows.')
    checks.append('Pomodoro and hydration align their icons and readouts, persist, notify once and open from the capsule; device status, timers and the next agenda entry can stay visible with alerts disabled.')
    checks.append('The native add-event form receives a mouse click at the visible Save button; reminders and local records persist.')
    checks.append('Settings expose QR entry points, cancellable downloads, and masked Dida and NextTodo credentials; the agenda paints per-source dates and rows in both themes.')
    checks.append('Compact agenda titles retain their phase during refresh, pause five seconds per loop, and use the precise animation timer while moving.')
