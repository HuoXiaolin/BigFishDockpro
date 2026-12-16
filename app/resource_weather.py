"""Open-Meteo forecasts and weather notices for configured cities."""
import json
import math
import time
from datetime import datetime, time as local_time, timezone, timedelta
from urllib.parse import urlencode
from PyQt5.QtCore import pyqtSignal
from background_worker import BackgroundWorker

KNOWN={'天津':(39.14222,117.17667),'乌鲁木齐':(43.80096,87.60046),'沈阳':(41.79222,123.43278)}
AIR_FIELDS=('us_aqi','pm2_5','pm10','ozone')
WEATHER_ERRORS=(OSError,ValueError,TypeError,KeyError,AttributeError,IndexError)
SHANGHAI_OFFSET=8*3600
NOTICE_MAX_AGE=30*60
HOURLY_FIELDS=('temperature_2m','weather_code','precipitation','rain','showers','snowfall','visibility')
RAIN_NOTICES=('雨','冻雨','雷雨')


def clean_cities(value,strict=False):
    valid=isinstance(value,list) and len(value)<=6 and all(isinstance(n,str) and 0<len(n.strip())<=40 and not any(ord(c)<32 for c in n) for n in value)
    if not valid:
        if strict:raise ValueError('天气城市最多 6 个，每个城市名称不超过 40 字。')
        return []
    return list(dict.fromkeys(n.strip() for n in value))


def compact_place_name(row):
    name = row['name']
    # Only automatic locations use the city · district format. Manual entries
    # are also forecast lookup keys and can contain punctuation of their own.
    return name.rpartition(' · ')[2] if row.get('located') else name


def fetch_json(url,headers=None,*,limit=256*1024):
    from urllib.request import Request,urlopen
    request=Request(url,headers={'User-Agent':'BigFishDockpro/1.1 (weather)','Accept':'application/json'})
    for name,value in (headers or {}).items():request.add_unredirected_header(name,value)
    with urlopen(request,timeout=6) as response:
        data=response.read(limit+1)
        encoding=response.headers.get('Content-Encoding','').lower()
    if len(data)<=limit and encoding=='gzip':
        from gzip import GzipFile
        from io import BytesIO
        with GzipFile(fileobj=BytesIO(data)) as stream:data=stream.read(limit+1)
    if len(data)>limit:raise ValueError('Weather response too large')
    value=json.loads(data)
    if not isinstance(value,(dict,list)):raise ValueError('Invalid weather response')
    return value


def condition(code):
    if code==0:return '晴'
    if code in (1,2,3):return '多云' if code!=3 else '阴'
    if code in (45,48):return '雾'
    if code in (51,53,55,56,57):return '毛毛雨'
    if code in (61,63,65,66,67,80,81,82):return '雨'
    if code in (71,73,75,77,85,86):return '雪'
    if code in (95,96,97,99):return '雷雨'
    return '—'


def notice_label(code):
    if code in (56,57,66,67):
        return '冻雨'
    label=condition(code)
    if label=='毛毛雨':
        return '雨'
    return label if label in ('雨','雪','雾','雷雨') else None


def notice_period(label):
    return '雨' if label in RAIN_NOTICES else label


def weather_notice(sampled,code,hourly,offset):
    label=notice_label(code)
    if not label:
        return None
    zone=timezone(timedelta(seconds=offset))
    try:
        start=datetime.fromisoformat(sampled).replace(tzinfo=zone)
    except (TypeError,ValueError):
        return None
    notice=dict(label=label,sampled_at=start.timestamp(),until=None)
    period=notice_period(label)
    previous=start
    for stamp,hour_code in zip(hourly.get('time') or [],hourly.get('weather_code') or []):
        try:
            at=datetime.fromisoformat(stamp).replace(tzinfo=zone)
        except (TypeError,ValueError):
            continue
        if at<=previous:
            continue
        if at-previous>timedelta(hours=1) or condition(hour_code)=='—':
            break
        if notice_period(notice_label(hour_code))!=period:
            notice['until']=at.timestamp()
            break
        previous=at
    return notice


def active_weather_notice(row,now=None):
    notice=row.get('notice')
    if not notice or row.get('error'):
        return None
    age=(time.time() if now is None else now)-notice['sampled_at']
    return notice if -15*60<=age<NOTICE_MAX_AGE else None


def forecast_rain_end(slots,notice=None):
    if notice and notice['label'] in RAIN_NOTICES:
        return notice['until']
    for wet,dry in zip(slots,slots[1:]):
        if (notice_label(wet['code']) in RAIN_NOTICES and condition(dry['code'])!='—'
                and notice_label(dry['code']) not in RAIN_NOTICES and 0<dry['at']-wet['at']<=3600):
            return dry['at']
    return None


def hourly_rainfall(row):
    rain,showers=(measurement(row.get(key)) for key in ('rain','showers'))
    if rain is not None and showers is not None:
        return rain+showers
    total=measurement(row.get('precipitation'))
    snow=measurement(row.get('snowfall'))
    if total==0 or snow==0 or (snow is None and notice_label(row['code']) in RAIN_NOTICES):
        return total
    return None


def forecast_hours(sampled,hourly,offset):
    zone=timezone(timedelta(seconds=offset))
    try:
        start=datetime.fromisoformat(sampled).replace(tzinfo=zone)
    except (TypeError,ValueError):
        return []
    last=start+timedelta(hours=6)
    columns={key:hourly.get(key) or [] for key in HOURLY_FIELDS}
    slots=[]
    for index,stamp in enumerate(hourly.get('time') or []):
        if not isinstance(stamp,str) or stamp[:16]<=sampled[:16]:
            continue
        try:
            at=datetime.fromisoformat(stamp).replace(tzinfo=zone)
        except ValueError:
            continue
        if at>last or len(slots)==6:
            break
        row={key:number(values[index]) if index<len(values) else None for key,values in columns.items()}
        row['code']=row.pop('weather_code')
        row['rainfall']=hourly_rainfall(row)
        slots.append(dict(row,time=at.strftime('%H:%M'),at=at.timestamp()))
    return slots


def number(value):
    return float(value) if type(value) in (float,int) and math.isfinite(value) else None


def locate(name,lookup):
    coordinates=KNOWN.get(name)
    if coordinates is None:
        found=lookup('https://geocoding-api.open-meteo.com/v1/search?'+urlencode(dict(name=name,count=1,language='zh'))).get('results') or []
        if not found:raise ValueError('未找到城市')
        row=found[0];coordinates=(number(row.get('latitude')),number(row.get('longitude')))
        if any(n is None for n in coordinates):raise ValueError('城市坐标无效')
    return coordinates


def forecast(name,lookup=fetch_json,coordinates=None):
    coordinates=coordinates or locate(name,lookup)
    lat,lon=coordinates
    raw=lookup('https://api.open-meteo.com/v1/forecast?'+urlencode(dict(latitude=lat,longitude=lon,
        current='temperature_2m,weather_code,relative_humidity_2m,wind_speed_10m,apparent_temperature',
        hourly=','.join(HOURLY_FIELDS),
        daily='temperature_2m_max,temperature_2m_min,weather_code,precipitation_probability_max,sunrise,sunset,daylight_duration',
        timezone='auto',forecast_days=7,past_days=1)))
    if not isinstance(raw,dict):raise ValueError('天气暂无读数')
    current=raw.get('current') or {};daily=raw.get('daily') or {};days=[]
    sampled=str(current.get('time',''))[:19]
    for i,day in enumerate((daily.get('time') or [])[:8]):
        def at(key, convert=number):
            values=daily.get(key) or []
            return convert(values[i]) if len(values)>i and values[i] is not None else None
        code=at('weather_code')
        days.append(dict(date=str(day)[:10],low=at('temperature_2m_min'),high=at('temperature_2m_max'),
                         code=code,condition=condition(code),rain=at('precipitation_probability_max'),
                         sunrise=at('sunrise',str),sunset=at('sunset',str),daylight=at('daylight_duration')))
    temp=number(current.get('temperature_2m'))
    if temp is None:raise ValueError('天气暂无读数')
    hourly=raw.get('hourly') or {}
    offset=raw.get('utc_offset_seconds')
    if type(offset) is not int or abs(offset)>=86400:offset=SHANGHAI_OFFSET
    code=current.get('weather_code')
    slots=forecast_hours(sampled,hourly,offset)
    hours=[(slot['time'],slot['temperature_2m']) for slot in slots]
    return dict(name=name,temperature=temp,code=code,condition=condition(code),days=days,
                humidity=number(current.get('relative_humidity_2m')),wind=number(current.get('wind_speed_10m')),
                feels=number(current.get('apparent_temperature')),hours=hours,sampled=sampled,
                forecast_hours=slots,
                notice=weather_notice(sampled,code,hourly,offset),
                utc_offset_seconds=offset,updated=time.time())


def weather_time(row, now=None):
    # Sunrise and sunset from this response use the same fixed offset.
    zone = timezone(timedelta(seconds=row.get('utc_offset_seconds', SHANGHAI_OFFSET)))
    return datetime.now(zone) if now is None else now.astimezone(zone)


def forecast_reminder_times(now, reminder_time):
    start = datetime.combine(now.date(), local_time.fromisoformat(reminder_time), tzinfo=now.tzinfo)
    if now < start:
        start -= timedelta(days=1)
    next_start = start + timedelta(days=1)
    midnight = next_start.replace(hour=0, minute=0)
    end = midnight + timedelta(hours=2)
    if now >= end:
        return None, next_start
    return start, min(next_start, midnight if now < midnight else end)


def tomorrow_forecast_reminder(row, start, now):
    updated = number(row.get('updated'))
    if updated is None or updated > now.timestamp() or updated < start.timestamp() - 24 * 3600:
        return None
    today_date = weather_time(row, start).date()
    tomorrow_date = today_date + timedelta(days=1)
    days = {day['date']: day for day in row.get('days', ())}
    today = days.get(today_date.isoformat(), {})
    tomorrow = days.get(tomorrow_date.isoformat(), {})
    low, high = number(tomorrow.get('low')), number(tomorrow.get('high'))
    weather = tomorrow.get('condition')
    if low is None or high is None or low > high or not weather or weather == '—':
        return None

    changes = []
    for key, label, new_temperature in (('high', '最高', high), ('low', '最低', low)):
        previous_temperature = number(today.get(key))
        if previous_temperature is None:
            continue
        change = round(new_temperature - previous_temperature, 1)
        if change:
            direction = '升' if change > 0 else '降'
            changes.append(f'{label}{direction}{abs(change):g}℃')
        else:
            changes.append(f'{label}持平')
    after_midnight = weather_time(row, now).date() >= tomorrow_date
    day_label = '今日' if after_midnight else '明日'
    compare_day = '昨天' if after_midnight else '今天'
    comparison = f"较{compare_day}{'、'.join(changes)}" if changes else f'昼夜温差 {round(high - low, 1):g}℃'
    label = f'{day_label}{weather} {low:.0f}～{high:.0f}℃'
    return dict(id=f'forecast:{row["name"]}:{tomorrow_date}', forecast=True, name=row['name'],
                compact_name=compact_place_name(row), date=tomorrow_date.isoformat(),
                code=tomorrow.get('code'), condition=weather, label=label, comparison=comparison,
                text=f'{label} · {comparison}')


def measurement(value):
    result=number(value)
    return result if result is not None and result>=0 else None


def air_quality(coordinates,lookup=fetch_json,hourly=False):
    if not coordinates:return {}
    lat,lon=zip(*coordinates.values())
    query=dict(latitude=','.join(map(str,lat)),longitude=','.join(map(str,lon)),timezone='Asia/Shanghai')
    if hourly:query.update(hourly=','.join(AIR_FIELDS),domains='cams_global',past_hours=6,forecast_hours=1)
    else:query['current']=','.join(AIR_FIELDS)
    raw=lookup('https://air-quality-api.open-meteo.com/v1/air-quality?'+urlencode(query))
    rows=[raw] if isinstance(raw,dict) else raw
    if len(rows)!=len(coordinates):return {}
    result={}
    for name,row in zip(coordinates,rows):
        if not isinstance(row,dict):continue
        current=latest_air_hour(row.get('hourly',{})) if hourly else row.get('current')
        if not isinstance(current,dict):continue
        values={key:measurement(current.get(key)) for key in AIR_FIELDS}
        if any(value is not None for value in values.values()):
            result[name]=dict(values,source='Open-Meteo',scale='US AQI',hourly=hourly,received=time.time())
    return result


def latest_air_hour(hourly):
    if not isinstance(hourly,dict):return None
    now=datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='minutes')[:16]
    times=hourly.get('time') or []
    for index in reversed(range(len(times))):
        if not isinstance(times[index],str) or times[index]>now:continue
        values={key:series[index] if isinstance(series,list) and index<len(series) else None
                for key in AIR_FIELDS for series in (hourly.get(key),)}
        if any(measurement(value) is not None for value in values.values()):return values
    return None


def qweather_air(coordinates,host,key,lookup=fetch_json):
    lat,lon=coordinates
    raw=lookup(f'https://{host}/airquality/v1/current/{lat:.2f}/{lon:.2f}?lang=zh',
               {'X-QW-Api-Key':key,'Accept-Encoding':'gzip'})
    if not isinstance(raw,dict):return None
    indexes={entry.get('code'):entry for entry in raw.get('indexes',[]) if isinstance(entry,dict)}
    for code,scale in (('cn-mee','中国 AQI'),('cn-mee-1h','中国 AQI · 1 小时'),('us-epa','US AQI')):
        entry=indexes.get(code,{})
        aqi=measurement(entry.get('aqi'))
        if aqi is not None:break
    else:return None
    concentrations={}
    for pollutant in raw.get('pollutants',[]):
        if not isinstance(pollutant,dict):continue
        reading=pollutant.get('concentration') or {}
        value=measurement(reading.get('value'))
        unit=reading.get('unit')
        if value is not None and unit in ('μg/m3','µg/m3','μg/m³','ppb','ppm'):
            concentrations[pollutant.get('code')]=(value,unit.replace('m3','m³').replace('µ','μ'))
    return dict(aqi=aqi,scale=scale,source='和风天气',received=time.time(),
                pollutants={key:concentrations.get(code) for key,code in (('pm2_5','pm2p5'),('pm10','pm10'),('ozone','o3'))})


def moon_phase(stamp):
    try:local=datetime.fromisoformat(stamp)
    except (TypeError,ValueError):return '',None
    if local.tzinfo is None:local=local.replace(tzinfo=timezone(timedelta(hours=8)))
    epoch=datetime(2000,1,6,18,14,tzinfo=timezone.utc)
    phase=((local-epoch).total_seconds()/86400/29.530588853)%1
    names=('新月','蛾眉月','上弦月','盈凸月','满月','亏凸月','下弦月','残月')
    return names[int(phase*8+.5)%8],round((1-math.cos(phase*2*math.pi))*50)


class WeatherJob(BackgroundWorker):
    ready=pyqtSignal(object)
    location_ready=pyqtSignal(object,str)
    def __init__(self,cities,source='auto',connection=('', ''),location_dir=None,*,location_session=None,refresh_location=False,
                 previous_weather=(),area_cache=None,warning_hours=8,correction=None):
        super().__init__();self.cities=list(cities);self.source=source;self.connection=connection
        self.location_dir=location_dir;self.refresh_location=refresh_location;self.location_status='disabled'
        if location_dir and location_session is None:
            from weather_location import WeatherLocation
            location_session=WeatherLocation()
        self.location_session=location_session
        self.correction=correction
        self.previous_weather={row['name']:row for row in previous_weather}
        self.area_cache=dict(area_cache or {})
        self.warning_hours=warning_hours

    def read_warnings(self,rows,locations):
        from weather_alerts import active_alerts,china_area,read_warnings
        from weather_warning_icons import official_png,symbol_for
        regions={}
        for row in rows:
            if self.cancelled.is_set():return
            name=row['name']
            regions[name]=china_area(name,locations.get(name),self.area_cache,fetch_json,row.get('located',False))
        by_city=read_warnings(regions,fetch_json,self.cancelled.is_set,previous=self.previous_weather,hours=self.warning_hours)
        icons={}
        for row in rows:
            row.update(by_city[row['name']])
            for alert in active_alerts(row,hours=self.warning_hours):
                if self.cancelled.is_set():return
                if not alert['symbol'] or alert.get('icon_png') or symbol_for(alert['label'])!='warning':continue
                key=alert['symbol'],alert['source']
                if key not in icons:
                    try:icons[key]=official_png(*key)
                    except (ValueError,OSError):icons[key]=None
                if icons[key]:alert['icon_png']=icons[key]

    def read_air(self,locations):
        if self.source=='qweather':
            if not all(self.connection):return {},'请配置和风天气连接'
            result={}
            for name,coordinates in locations.items():
                if self.cancelled.is_set():break
                try:
                    if row:=qweather_air(coordinates,*self.connection):result[name]=row
                except WEATHER_ERRORS:pass
            return result,'和风天气暂不可用'
        result={}
        if self.source=='auto':
            try:result=air_quality(locations)
            except WEATHER_ERRORS:pass
        missing={name:coords for name,coords in locations.items() if result.get(name,{}).get('us_aqi') is None}
        for name,coordinates in missing.items():
            if self.cancelled.is_set():break
            try:result.update(air_quality({name:coordinates},hourly=True))
            except WEATHER_ERRORS:pass
        return result,'Open-Meteo 暂不可用'

    def run(self):
        rows=[];locations={}
        located=None
        if self.location_dir:
            located,self.location_status=self.location_session.resolve(self.location_dir,fetch_json,self.cancelled.is_set,
                                                                       refresh=self.refresh_location)
            if self.cancelled.is_set():return
            self.location_ready.emit(located[0] if located else None,self.location_status)
            if self.correction:
                from weather_correction import corrected
                located=corrected(located,self.correction)
        cities={located[0]:located[1]} if located else {}
        for name in self.cities:cities.setdefault(name,None)
        for city,coordinates in cities.items():
            if self.cancelled.is_set():return
            try:
                coordinates=coordinates or locate(city,fetch_json)
                locations[city]=coordinates
                row=forecast(city,coordinates=coordinates)
            except WEATHER_ERRORS:row=dict(name=city,error='暂时无法更新')
            if located and city==located[0]:row['located']=True
            rows.append(row)
        if self.cancelled.is_set():return
        self.read_warnings(rows,locations)
        if self.cancelled.is_set():return
        air,error=self.read_air(locations)
        for row in rows:
            if row['name'] in air:row['air']=air[row['name']]
            else:row['air_error']=error
        if not self.cancelled.is_set():self.ready.emit(rows)
