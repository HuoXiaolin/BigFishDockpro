"""Use publisher-shaped fixtures and the real warning widgets, with no network calls."""
from datetime import datetime,timedelta,timezone
from unittest.mock import patch

from PyQt5.QtCore import QRectF,Qt
from PyQt5.QtGui import QImage,QPainter


def run(api,runtime,app,output,checks):
    import weather_alerts as w
    import weather_warning_icons as icons
    from resource_extras_view import WeatherWarnings
    from resource_quota import subscription_end_text
    from resource_statistics import QuotaOverview
    from resource_weather import WeatherJob
    from types import SimpleNamespace
    now=datetime.now(timezone.utc).replace(second=0,microsecond=0)
    stamp=now.timestamp()
    def bulletin(code,label,hours=0,area='天津市滨海新区',action='发布',agency='41600000'):
        at=(now-timedelta(hours=hours)).astimezone(w.BEIJING)
        return dict(id=code+agency+'_'+at.strftime('%Y%m%d%H%M%S'), title=area+'气象台'+action+label,
                    effective=at.strftime('%Y/%m/%d %H:%M'),description='发布机构的预警正文。',type='p0005003')
    def nmc(item):
        return dict(alertid=item['id'],title=item['title'],issuetime=item['effective'],
                    pic='https://image.nmc.cn/assets/img/alarm/p0005003.png')
    sea=bulletin('120116','海上大风黄色预警',2)
    typhoon=bulletin('120000','台风橙色预警',1,area='天津市')
    cancelled=bulletin('120116','海上大风黄色预警',1,action='解除')
    sibling=bulletin('120115','雷电红色预警',1,area='天津市宝坻区')
    other=bulletin('220100','森林火险红色预警',1,area='吉林省长春市')
    unusual=bulletin('520500','试验性复合灾害黄色预警',1,area='贵州省毕节市',agency='Y0100000')
    old=bulletin('120116','霜冻蓝色预警',9)
    region=('120116',('天津市','滨海新区'))
    visited=[]
    def collect(primary,backup,*,regions=None,previous=None,hours=8):
        visited.clear()
        def lookup(url,**kwargs):
            visited.append(url)
            if url==w.CMA_URL:
                if primary is None:raise OSError()
                return dict(code=0,data=primary)
            if backup is None:raise OSError()
            return dict(code=0,data=dict(page=dict(pageNo=1,count=len(backup),list=list(map(nmc,backup)))))
        return w.read_warnings(regions or {'滨海':region},lookup,lambda:False,now=stamp,
                               previous=previous,hours=hours)
    alerts=collect([sea,typhoon,sibling,other,old],[])
    assert [a['label'] for a in w.active_alerts(alerts['滨海'],stamp)]==['台风橙色预警','海上大风黄色预警']
    assert len(visited)==1 and len(w.active_alerts(alerts['滨海'],stamp,12))==3
    both=collect([sea],[unusual],regions={'滨海':region,'毕节':('520500',('毕节市',))})
    assert len(visited)==2 and both['毕节']['warnings'][0]['label']=='试验性复合灾害黄色预警'
    assert both['滨海']['warning_source']==w.CMA and both['毕节']['warning_source']==w.NMC
    backup=collect(None,[sea])
    assert backup['滨海']['warnings'][0]['id']==sea['id'] and backup['滨海']['warning_source']==w.NMC
    assert not collect([cancelled],[sea])['滨海']['warnings']
    cleared=collect([], [sea],previous=collect([sea],[]))
    assert not cleared['滨海']['warnings'] and not collect(None,[sea],previous=cleared)['滨海']['warnings']
    assert w.active_alerts(collect(None,None,previous=backup)['滨海'],stamp)
    assert not w.active_alerts(backup['滨海'],stamp+w.MAX_STALE)
    timed=dict(backup['滨海'],warnings_checked=stamp+6*3600)
    assert not w.active_alerts(timed,stamp+6*3600) and w.active_alerts(timed,stamp+6*3600,9)
    ended=dict(timed,warnings=[dict(timed['warnings'][0],expires=stamp)])
    assert not w.active_alerts(ended,stamp+10,168)
    assert not collect([sibling],[other])['滨海']['warnings']
    assert len(collect([sea,sibling],[],regions={'天津':('120000',('天津',))})['天津']['warnings'])==2
    assert w.china_area('纽约',(40.7,-74),{},lambda *_:None) is None
    address={'countryCode':'CN','localityInfo':{'administrative':[{'name':'天津市','chinaAdminCode':'12'},
                                                               {'name':'滨海新区','chinaAdminCode':'12 01 16'}]}}
    area_cache={}
    assert w.china_area('天津市 · 滨海新区',(39,117),area_cache,lambda *_:address,True)==region
    assert w.china_area('滨海新区',(39,117),area_cache,lambda *_:1/0)[0]=='120116'
    pages=[]
    def paged(url,**kwargs):
        pages.append(url);return dict(code=0,data=dict(page=dict(pageNo=len(pages),count=2,list=[nmc(sea)])))
    assert len(w.fetch_nmc(paged,lambda:False))==2 and 'pageNo=2' in pages[-1]
    # Independent of the temperature/AQI requests, including fallback symbol download.
    with patch('resource_weather.forecast',side_effect=OSError()),patch.object(WeatherJob,'read_air',return_value=({},'')), \
         patch('resource_weather.locate',return_value=(27.3,105.3)), \
         patch('weather_alerts.china_area',return_value=('520500',('毕节市',))), \
         patch('resource_weather.fetch_json',return_value=dict(code=0,data=[unusual])), \
         patch.object(icons,'official_png',return_value=b'fixture') as image:
        job=WeatherJob(['毕节']);received=[];job.ready.connect(received.extend);job.run()
        alert=received[0]['warnings'][0];assert received[0]['error'] and alert['icon_png']==b'fixture'
        image.assert_called_once_with('p0005003',w.CMA)
    checks.append('Weather warnings use both official feeds with per-place fallback, administrative matching, non-numeric agency IDs, cancellation, paging, stale limits and an independent forecast failure path.')
    # Only official current-period metadata can produce the displayed date.
    future=(now+timedelta(days=20)).isoformat()
    provider=dict(id='Codex',name='Codex',plan='prolite',quotas=[],subscriptionEndsAt=future,
                  resetCredits=dict(available=2,expiries=[(now+timedelta(days=2)).isoformat()]))
    assert subscription_end_text(provider)==datetime.fromisoformat(future).astimezone().strftime('%Y-%m-%d %H:%M')
    assert subscription_end_text(dict(provider,subscriptionEndsAt=None))=='账户暂未提供'
    assert subscription_end_text(dict(provider,plan='free'))=='' and subscription_end_text(dict(provider,id='Other'))==''
    assert subscription_end_text(dict(provider,subscriptionEndsAt=(now-timedelta(days=2)).isoformat()))=='账户暂未提供'
    service=runtime.resources;owner=SimpleNamespace(service=service,width=lambda:302,colors={'light':True,'ink':'#16202a','muted':'#53606b','hover':'#bbccdd'})
    warnings=WeatherWarnings(owner)
    actual=w.active_alerts(alerts['滨海'],stamp)
    warnings.update_row(alerts['滨海'],actual);warnings.show();warnings.resize(320,100);app.processEvents()
    assert len(warnings.buttons)==2
    first=warnings.buttons[actual[0]['id']];first.click()
    assert warnings.box.itemAt(1).widget().isVisible() and w.CMA in warnings.box.itemAt(1).widget().text()
    warnings.update_row(alerts['滨海'],list(actual));assert warnings.buttons[actual[0]['id']] is first and first.isChecked()
    warnings.grab().save(str(output/'weather-warnings.png'))
    warnings.update_row({},[]);assert warnings.isHidden()
    signatures=set()
    for symbol in icons.PATHS:
        img=icons.vector_image(symbol,'#995000')
        bits=img.constBits().asstring(img.byteCount())
        assert any(bits) and bits not in signatures,symbol
        signatures.add(bits)
    assert icons.symbol_for('海区大雾红色预警')=='sea_fog' and icons.symbol_for('道路冰雪蓝色预警')=='icy_road'
    assert len({icons.symbol_for(x) for x in ('台风','海上大风','大风','沙尘','霾','冰雹','寒潮','森林火险','山洪','地质灾害','高温')})==11
    assert set(icons.HAZARD_TONES)==set(icons.PATHS)
    for name,rank in w.LEVELS.items():
        label={'label':'海上大风'+name+'预警'}
        assert icons.warning_tones(label)==icons.warning_tones(dict(label,rank=rank))==icons.TONES[icons.LEVEL_TONES[rank]]
    plain=['大风','海上大风','沙尘','霾','雨','雪','雾']
    for light in (False,True):
        assert len({icons.warning_ink({'label':label},light) for label in plain})==len(plain)
        assert all(icons.warning_fill({'label':label},{'light':light,'badge_strength':0}).alpha()==0 for label in plain)
    image=QImage(24,24,QImage.Format_ARGB32_Premultiplied);image.fill(Qt.transparent)
    p=QPainter(image);icons.paint_warning(p,QRectF(2,2,14,14),actual[0],icons.warning_ink(actual[0],False));p.end()
    assert any(image.constBits().asstring(image.byteCount()))
    warnings.close();warnings.deleteLater()
    overview=QuotaOverview(SimpleNamespace(owner=owner));overview.resize(302,100);overview.refresh([provider])
    assert subscription_end_text(provider) in overview.accessibleName()
    bottom=overview.reset_buttons[0].geometry().bottom()
    assert overview.height()-bottom>=22
    overview.resize(160,100);overview.fit_rows()
    assert overview.height()-overview.reset_buttons[0].geometry().bottom()>=35
    check_manual_end(api,overview,provider,now)
    overview.deleteLater()
    checks.append('All warning rows, hazard glyphs, fallback symbol and distinct official levels render. The shared AI footer fits one or two lines below reset cards and only formats subscription-period metadata.')
    check_tomorrow_reminder(checks)
    check_tomorrow_settings(api, runtime.resources, app, output, checks)
    check_tomorrow_capsule(runtime.resources, alerts['滨海'], app, output, checks)


def reminder_forecast_row(now, name='天津市 · 武清区'):
    day = now.date()
    return dict(name=name, updated=now.timestamp(),
                utc_offset_seconds=int(now.astimezone().utcoffset().total_seconds()),
                temperature=16, code=0, condition='晴', hourly=[],
                days=[dict(date=(day - timedelta(days=1)).isoformat(), condition='阴', low=2, high=10),
                      dict(date=day.isoformat(), condition='晴', low=5, high=20),
                      dict(date=(day + timedelta(days=1)).isoformat(), code=61, condition='雨', low=8, high=16),
                      dict(date=(day + timedelta(days=2)).isoformat(), code=71, condition='雪', low=-3, high=1)])


def check_tomorrow_reminder(checks):
    from PyQt5.QtCore import QObject
    from resource_extras import ResourceExtras
    from resource_options import DEFAULTS
    from resource_weather import forecast_reminder_times, tomorrow_forecast_reminder

    before = datetime(2026, 12, 4, 17, 59, 59)
    start = before + timedelta(seconds=1)
    midnight = datetime(2026, 12, 5)
    end = midnight + timedelta(hours=2)
    assert forecast_reminder_times(before, '18:00') == (None, start)
    assert forecast_reminder_times(start, '18:00') == (start, midnight)
    assert forecast_reminder_times(midnight, '18:00') == (start, end)
    assert forecast_reminder_times(end, '18:00') == (None, start + timedelta(days=1))
    custom = start.replace(hour=19, minute=30)
    assert forecast_reminder_times(custom, '19:30') == (custom, midnight)

    row = reminder_forecast_row(before)
    forecast = tomorrow_forecast_reminder(row, start, start)
    assert forecast['text'] == '明日雨 8～16℃ · 较今天最高降4℃、最低升3℃'
    assert forecast['code'] == 61 and forecast['date'] == '2026-12-05'
    assert tomorrow_forecast_reminder(dict(row, days=[]), start, start) is None
    assert tomorrow_forecast_reminder(dict(row, updated=start.timestamp()-90000), start, start) is None

    service = QObject()
    service.cfg = dict(DEFAULTS, resource_weather=True, resource_weather_days=1)
    extra = ResourceExtras(service)
    try:
        extra.weather = [row]
        extra.schedule_expiry(before.timestamp())
        assert not extra.forecast_reminders and extra.warning_timer.interval() in (1000, 1001)
        extra.schedule_expiry(start.timestamp())
        assert extra.forecast_reminders[row['name']] == forecast
        extra.weather = [dict(row, error='暂时无法更新')]
        extra.schedule_expiry(midnight.timestamp())
        after_midnight = extra.forecast_reminders[row['name']]
        assert after_midnight['id'] == forecast['id']
        assert after_midnight['text'] == '今日雨 8～16℃ · 较昨天最高降4℃、最低升3℃'
        extra.schedule_expiry((end-timedelta(seconds=1)).timestamp())
        assert extra.forecast_reminders and extra.warning_timer.interval() in (1000, 1001)
        extra.schedule_expiry(end.timestamp())
        assert not extra.forecast_reminders
        service.cfg['resource_weather_tomorrow_alert'] = False
        extra.schedule_expiry((midnight-timedelta(minutes=5)).timestamp())
        assert not extra.forecast_reminders and not extra.warning_timer.isActive()
    finally:
        extra.close()
    checks.append('Forecast reminders begin at the selected local time, retain the same forecast after midnight, and expire at 02:00.')


def check_tomorrow_settings(api, service, app, output, checks):
    from PyQt5.QtCore import QTime
    from resource_settings import ResourceOptions
    from settings_sections import STATUS

    enabled_key = 'resource_weather_tomorrow_alert'
    time_key = 'resource_weather_tomorrow_time'
    original = {key: service.cfg[key] for key in (enabled_key, time_key)}
    settings = ResourceOptions(service)
    try:
        settings.show_page(STATUS)
        time_field = settings.fields[time_key]
        assert settings.fields[enabled_key].isChecked() and time_field.time() == QTime(18, 0)
        settings.show()
        app.processEvents()
        scroll = settings.tabs.widget(STATUS).layout().itemAt(0).widget()
        scroll.ensureWidgetVisible(time_field, 16, 84)
        app.processEvents()
        settings.grab().save(str(output / 'tomorrow-weather-settings.png'))
        time_field.setTime(QTime(19, 30))
        settings.fields[enabled_key].setChecked(False)
        assert not time_field.isEnabled()
        settings.show_page(0)
        settings.show_page(STATUS)
        restored = settings.fields[time_key]
        assert not restored.isEnabled() and restored.time() == QTime(19, 30)
        assert settings.commit()
        saved = api.load_config()
        assert not saved[enabled_key] and saved[time_key] == '19:30'
    finally:
        settings.reject()
        settings.deleteLater()
        service.set_options(**original)
    checks.append('The weather settings default to an enabled 18:00 notification and keep both the switch and edited time across tab changes and save.')


def check_tomorrow_capsule(service, bulletin_data, app, output, checks):
    now = datetime.now()
    city = '天津市 · 滨海新区'
    row = dict(reminder_forecast_row(now, city), **bulletin_data)
    first = row['warnings'][0]
    row['warnings'] = [first]
    time_setting = (now-timedelta(minutes=2)).strftime('%H:%M')
    auto_compact = service.auto_compact
    try:
        with patch.dict(service.cfg, resource_enabled=True, resource_collapsed=True, resource_weather=True,
                        resource_compact_width=540, resource_alert_weather=True, resource_weather_tomorrow_alert=True,
                        resource_capsule_taskbar=False, resource_edge_hide=False, resource_app_fold='off',
                        resource_fold='pill', resource_weather_location=False, resource_weather_cities=[city],
                        resource_weather_tomorrow_time=time_setting):
            service.auto_compact = None
            service.sync()
            window = service.window
            extra = service.extras
            extra.weather = [row]
            extra.schedule_expiry(now.timestamp())
            service.display()
            forecast = extra.forecast_reminders[city]
            assert service.weather_alert()[1] == first['label']
            assert window.component_timers['alert_weather'].isActive()
            window.grab().save(str(output / 'weather-rotation-warning.png'))
            index = window.reminder_kinds.index('weather_notice')
            before_width = window.width()
            before_cell = QRectF(window.reminder_bounds[index])
            assert window.step_component('alert_weather', 1)
            forecast_badge = ('weather_notice', f"{forecast['text']} · {forecast['compact_name']}")
            assert forecast_badge in service.reminders() and len(service.weather_reminders()) == 2
            assert window.ball_notice() is None and window.compact_notice is None
            window.grab().save(str(output / 'weather-rotation-forecast.png'))
            index = window.reminder_kinds.index('weather_notice')
            assert window.width() == before_width and window.reminder_bounds[index] == before_cell
            assert window.step_component('alert_weather', 1) and service.weather_alert()[1] == first['label']
            assert service.fold(False, automatic=True)
            window.select_page('weather')
            service.display()
            weather_view = window.weather_view
            app.processEvents()
            buttons = weather_view.warning_list.buttons
            assert list(buttons) == [first['id'], forecast['id']]
            assert buttons[forecast['id']].text() == forecast['text']
            assert buttons[first['id']].height() == buttons[forecast['id']].height()
            window.grab().save(str(output / 'weather-forecast-and-warning.png'))
    finally:
        service.auto_compact = auto_compact
        service.sync()
    checks.append('The same compact weather slot rotates warnings and forecasts without resizing, and the weather page shows both in its warning list.')


def check_manual_end(api, overview, provider, now):
    from PyQt5.QtCore import QDateTime, QTimer
    from PyQt5.QtWidgets import QApplication, QDateTimeEdit, QPushButton
    from subscription_period import reading, store
    key = 'a' * 64
    provider = dict(provider, subscriptionAccountKey=key, subscriptionEndsAt=None)
    overview.refresh([provider])
    control = overview.reset_buttons[0].subscription
    assert control.isEnabled() and control.value == '填写日期'
    actions = []
    def click_modal(label):
        dialog = QApplication.activeModalWidget()
        if dialog is None:
            return
        edit = dialog.findChild(QDateTimeEdit)
        edit.setDateTime(QDateTime.fromSecsSinceEpoch(int((now+timedelta(days=7)).timestamp())))
        for item in dialog.findChildren(QPushButton):
            if item.text() == label:
                actions.append(label)
                item.click()
                return
        dialog.reject()
    for action in ('保存', '取消', '清除手动日期'):
        QTimer.singleShot(50, lambda action=action: click_modal(action))
        control.click()
        assert actions[-1] == action
        settings = store(api.CONFIG_DIR)
        assert not settings.contains('b'*64)
        saved = settings.value(key)
        assert bool(saved) == (action != '清除手动日期')
        manual = dict(provider, subscriptionManualEnd=saved)
        assert reading(manual)[1] == ('手动' if saved else '')
        official = (now+timedelta(days=20)).isoformat()
        assert reading(dict(manual, subscriptionEndsAt=official))[1] == '账号'
        assert reading(dict(manual, subscriptionManualEnd=(now-timedelta(days=1)).isoformat())) == ('填写日期', '')
