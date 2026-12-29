"""Background weather updates for the enabled resource capsule or card."""
from datetime import datetime

from resource_updates import refresh_reading
from PyQt5.QtCore import QObject, QTimer, Qt


class ResourceExtras(QObject):
    def __init__(self,service):
        super().__init__(service);self.service=service;self.closed=False;self.weather=[];self.weather_job=None
        self.weather_key=();self.location_status='disabled';self.location_name=None
        self.system_location=None;self.correction=None
        self.area_cache={};self.announced_warnings={}
        self.weather_timer=QTimer(self);self.weather_timer.setInterval(15*60*1000);self.weather_timer.timeout.connect(self.refresh_weather)
        self.location_retry=QTimer(self);self.location_retry.setSingleShot(True);self.location_retry.setTimerType(Qt.PreciseTimer)
        self.location_retry.timeout.connect(self.refresh_weather)
        self.warning_timer=QTimer(self);self.warning_timer.setSingleShot(True)
        self.warning_timer.setTimerType(Qt.PreciseTimer)
        self.warning_timer.timeout.connect(self.expire_warnings)
        self.forecast_reminders = {}
    def sync(self):
        if self.closed:return
        cfg=self.service.cfg;cities=tuple(cfg['resource_weather_cities']);source=cfg['resource_air_source']
        location=self.service.runtime.api.CONFIG_DIR if cfg['resource_weather_location'] else None
        if cfg['resource_weather'] and (cities or location):
            from weather_connection import connection
            credentials=connection(self.service.runtime.api) if source=='qweather' else ('','')
            key=(cities,source,credentials,location)
            if key!=self.weather_key:
                from weather_location import load_location
                from weather_correction import load_correction
                self.cancel();self.weather_key=key;self.weather=[]
                cached=load_location(location) if location else None
                self.system_location=cached['name'] if cached else None
                self.correction=load_correction(location) if location else None
                self.location_name=self.effective_location()
                self.location_status='cached' if cached else ('unavailable' if location else 'disabled')
                self.refresh_weather()
            elif not self.weather_timer.isActive():self.refresh_weather()
            if not self.weather_timer.isActive():self.weather_timer.start()
            self.schedule_expiry()
        else:
            self.pause();self.weather_key=();self.weather=[];self.location_status='disabled';self.location_name=None
            self.system_location=self.correction=None
            self.forecast_reminders.clear()
    @property
    def location_corrected(self):
        return bool(self.correction and self.correction['source']==self.system_location)

    def effective_location(self):
        return self.correction['name'] if self.location_corrected else self.system_location

    def set_correction(self,record):
        from weather_correction import save_correction
        save_correction(self.weather_key[3],record)
        self.cancel()
        self.correction=record
        self.location_name=self.effective_location()
        self.weather=[row for row in self.weather if not row.get('located')]
        self.schedule_expiry()
        self.refresh_weather()
        refresh_reading(self.service, 'weather')

    def located_city(self):
        return self.location_name or next((row['name'] for row in self.weather if row.get('located')),None)

    def city_names(self):
        located=self.located_city()
        cities=self.service.cfg['resource_weather_cities']
        return tuple(dict.fromkeys(([located] if located else [])+cities))

    def warnings(self,row,now=None):
        from weather_alerts import active_alerts
        return active_alerts(row,now,self.service.cfg['resource_weather_warning_hours'])

    def published(self):
        return [(a,row) for row in self.weather for a in self.warnings(row)]

    def leading_warning(self):
        return max(self.published(),key=lambda item:(item[0]['rank'],item[0]['issued']),default=(None,None))[0]

    def schedule_expiry(self, now=None):
        import time
        from weather_alerts import display_until
        now=time.time() if now is None else now
        hours=self.service.cfg['resource_weather_warning_hours']
        deadlines=[display_until(a,row,hours) for row in self.weather for a in self.warnings(row,now)]
        if (boundary := self.update_forecast_reminders(datetime.fromtimestamp(now))) is not None:
            deadlines.append(boundary.timestamp())
        deadline=min(deadlines,default=None)
        if deadline is None:self.warning_timer.stop()
        else:self.warning_timer.start(max(1,int((deadline-now)*1000)+1))

    def expire_warnings(self):
        if self.closed:return
        self.schedule_expiry()
        refresh_reading(self.service, 'weather')

    def update_forecast_reminders(self, now):
        cfg = self.service.cfg
        self.forecast_reminders.clear()
        if not (cfg['resource_weather'] and cfg['resource_weather_tomorrow_alert']):
            return None
        from resource_weather import forecast_reminder_times, tomorrow_forecast_reminder

        start, boundary = forecast_reminder_times(now, cfg['resource_weather_tomorrow_time'])
        if start is not None:
            self.forecast_reminders.update(
                (reminder['name'], reminder) for row in self.weather
                if (reminder := tomorrow_forecast_reminder(row, start, now)) is not None
            )
        return boundary

    def weather_alert(self, *, compact=False):
        from resource_weather import active_weather_notice, compact_place_name
        bulletins=self.published()
        if bulletins:
            first,row=max(bulletins,key=lambda item:(item[0]['rank'],item[0]['issued']))
            count=len({a['id'] for a,_ in bulletins})
            label=first['label']+(f' +{count-1}' if count>1 else '')
            return (compact_place_name(row) if compact else row['name']),label
        for row in self.weather:
            if notice:=active_weather_notice(row):
                return (compact_place_name(row) if compact else row['name']),notice['label']
        return None
    def cancel(self):
        job,self.weather_job=self.weather_job,None
        if job:job.requestInterruption();job.deleteLater()
    def refresh_weather(self,*,refresh_location=False):
        if self.closed or self.weather_job or not self.service.cfg['resource_weather'] or self.service.runtime.dock.preview:return
        if not self.weather_key:return
        from startup_work import defer
        if defer(self.service.runtime,'weather',self.refresh_weather,immediate=refresh_location):return
        from resource_weather import WeatherJob
        self.location_retry.stop()
        self.weather_job=WeatherJob(*self.weather_key,location_session=self.service.weather_location,
                                    correction=self.correction,
                                    refresh_location=refresh_location,previous_weather=self.weather,
                                    area_cache=self.area_cache,warning_hours=self.service.cfg['resource_weather_warning_hours']);job=self.weather_job
        if self.weather_key[3] and (refresh_location or not self.system_location):self.location_status='locating'
        job.location_ready.connect(self.receive_location,Qt.QueuedConnection)
        job.ready.connect(self.receive_weather,Qt.QueuedConnection);job.finished.connect(self.finished,Qt.QueuedConnection);job.start()
    def receive_location(self,name,status):
        if self.closed or self.sender() is not self.weather_job:return
        self.system_location=name
        current=self.effective_location()
        if self.location_name!=current:
            self.location_name=current
            self.weather=[row for row in self.weather if not row.get('located')]
            self.schedule_expiry()
        self.location_status=status
        refresh_reading(self.service, 'weather')
    def receive_weather(self,rows):
        if self.closed or self.sender() is not self.weather_job:return
        if self.weather_job:
            self.location_status=self.weather_job.location_status
            self.area_cache=self.weather_job.area_cache
        import time
        from resource_weather import active_weather_notice
        old={r['name']:r for r in self.weather};updated=[]
        new_condition=False
        cutoff=time.time()-168*3600
        self.announced_warnings={key:issued for key,issued in self.announced_warnings.items() if issued>cutoff}
        for row in rows:
            previous=old.get(row['name'],{})
            if row.get('error') and previous.get('temperature') is not None:
                row=dict({k:v for k,v in previous.items() if k not in ('air','air_error')},**row)
            notice=active_weather_notice(row)
            if notice and notice['label']!=(previous.get('notice') or {}).get('label'):
                new_condition=True
            for alert in self.warnings(row):
                if alert['id'] not in self.announced_warnings:new_condition=True
                self.announced_warnings[alert['id']]=alert['issued']
            cached=previous.get('air')
            if 'air' not in row and cached and time.time()-cached.get('received',0)<7200:
                row['air']=dict(cached,stale=True)
            updated.append(row)
        self.weather=updated
        self.schedule_expiry()
        refresh_reading(self.service, 'weather')
        if new_condition and self.service.cfg['resource_weather_alert_sound']:
            self.service.play_reminder_sound('weather')
        elif new_condition and self.service.cfg['resource_alert_weather']:
            alert=self.weather_alert(compact=True)
            if alert:self.service.peek_reminder(('weather_notice',f'{alert[1]} · {alert[0]}'))
    def finished(self):
        job=self.sender()
        if job is None or job is not self.weather_job:return
        self.weather_job=None
        job.deleteLater()
        if self.location_status=='locating':self.location_status='unavailable'
        if not self.closed and self.weather_key and self.weather_key[3] and self.service.weather_location.retry_at:
            import math,time
            self.location_retry.start(max(1,math.ceil((self.service.weather_location.retry_at-time.monotonic())*1000)))
        if not self.closed:refresh_reading(self.service, 'weather')
    def pause(self):
        self.weather_timer.stop();self.location_retry.stop();self.warning_timer.stop();self.cancel()
    def close(self):
        self.closed=True;self.pause()
        self.deleteLater()
