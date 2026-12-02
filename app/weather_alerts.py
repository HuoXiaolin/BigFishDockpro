"""Regional meteorological bulletins. Forecast-based notices live in resource_weather."""
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

CMA = '中国气象局天气预报网'
NMC = '中央气象台'
CMA_URL = 'https://weather.cma.cn/api/map/alarm'
NMC_URL = 'https://www.nmc.cn/rest/findAlarm'
BEIJING = timezone(timedelta(hours=8))
MAX_STALE = 30 * 60
DAY = 24 * 3600
LEVELS = {'红色':4, '橙色':3, '黄色':2, '蓝色':1}
ID = re.compile(r'([0-9]{6})[A-Za-z0-9-]{0,30}_[0-9]{8,18}')
ACTIONS = re.compile(r'解除|取消|撤销|发布|更新|变更为|升级为|降级为')
MUNICIPALITIES = {'北京':'11', '天津':'12', '上海':'31', '重庆':'50'}
ERRORS = (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError)


def timestamp(value):
    if not isinstance(value,str):
        return None
    try:
        stamp = datetime.fromisoformat(value.strip().replace('/','-').replace('Z','+00:00'))
        return (stamp if stamp.tzinfo else stamp.replace(tzinfo=BEIJING)).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def bulletin(raw, source, now):
    from weather_warning_icons import symbol_code
    if not isinstance(raw,dict):
        return None
    identifier = str(raw.get('id') or raw.get('alertid') or '')
    match = ID.fullmatch(identifier)
    title = str(raw.get('title') or raw.get('headline') or '').strip()
    issued = timestamp(raw.get('effective') or raw.get('issuetime'))
    if not match or not title or issued is None or issued > now + 15*60:
        return None
    expires = timestamp(raw.get('expires'))
    if source == NMC:
        # The NMC list covers recent issues. It does not supply an end time.
        expires = min(expires or issued+DAY, issued+DAY)
    headline = str(raw.get('headline') or title)
    action = ACTIONS.search(title)
    area = (title[:action.start()] if action else '').removesuffix('气象台')
    label = title[action.end():] if action else title
    label = re.sub(r'^(?:发布|更新|变更为|继续发布|解除|取消|撤销)+|\[.*$|信号$','',label).strip() or title
    level = next((name for name in LEVELS if name in label),'')
    hazard = re.sub(r'红色|橙色|黄色|蓝色|预警(?:信号)?|警报','',label) or label
    return dict(id=identifier, code=match.group(1), issuer=identifier.split('_')[0],
                area=area, label=label, hazard=hazard, rank=LEVELS.get(level,0),
                issued=issued, expires=expires, symbol=symbol_code(raw), cancelled=any(word in title or word in headline
                for word in ('解除','取消','撤销')), source=source, title=title,
                description=str(raw.get('description') or '').strip()[:6000])


def fetch_cma(lookup, cancelled):
    data = lookup(CMA_URL, limit=4*1024*1024)
    if data.get('code') != 0 or not isinstance(data.get('data'),list):
        raise ValueError('预警地图数据不可用')
    return data['data']


def fetch_nmc(lookup, cancelled):
    rows = []
    page = 1
    while not cancelled():
        data = lookup(NMC_URL+'?'+urlencode(dict(pageNo=page,pageSize=500)), limit=2*1024*1024)
        if data.get('code') != 0:
            raise ValueError('预警清单不可用')
        result = data['data']['page']
        batch = result['list']
        if not isinstance(batch,list) or int(result['pageNo'])!=page:
            raise ValueError('预警分页无效')
        rows.extend(batch)
        if len(rows)>=int(result['count']):
            return rows
        if not batch or page>=32:
            raise ValueError('预警清单不完整')
        page+=1
    return []


def place_key(value):
    return re.sub(r'(?:特别行政区|自治区|自治州|地区|省|市|区|县)$','',value.strip())


def china_area(name, coords, cache, lookup, located=False):
    """Resolve the requested administrative scope, including its province and city."""
    parts = tuple(p.strip() for p in name.split('·') if p.strip())
    if coords and not (17<=coords[0]<=55 and 73<=coords[1]<=136):
        return None
    if not located and len(parts)==1 and place_key(name) in MUNICIPALITIES:
        return (MUNICIPALITIES[place_key(name)].ljust(6,'0'), parts)
    if coords:
        key = tuple(round(v,3) for v in coords)
        address = cache.get(key)
        if address is None:
            try:
                from weather_location import reverse_address
                raw = reverse_address(key,lookup)
                if not raw.get('countryCode') or raw.get('lookupSource')=='ip-geolocation':
                    raise ValueError('无法核实天气地区')
                areas = []
                for item in (raw.get('localityInfo') or {}).get('administrative') or []:
                    digits = ''.join(str(item.get('chinaAdminCode','')).split())
                    if len(digits) in (2,4,6) and digits.isascii() and digits.isdecimal():
                        areas.append((str(item.get('name') or ''),digits.ljust(6,'0')))
                address = (raw['countryCode'], areas)
                if areas or raw['countryCode']!='CN':
                    if len(cache)>=32:cache.pop(next(iter(cache)))
                    cache[key]=address
            except (AttributeError,*ERRORS):
                pass
        if address:
            country, areas = address
            if country!='CN':return None
            if located and areas:return (areas[-1][1],parts)
            target = place_key(parts[-1]) if parts else ''
            for place,code in reversed(areas):
                if target and place_key(place)==target:return (code,parts)
            if areas and coords:return (areas[-1][1],parts)
    if not parts or parts==('当前位置',) or not any('\u3400'<=c<='\u9fff' for c in name):
        return None
    return ('',parts)


def applies(entry, region):
    code, names = region
    if code:
        # A district includes its issuing parents. A configured city or province
        # also includes its subordinate districts, with the issuer shown in the UI.
        issuer = entry['code']
        if issuer in (code,code[:4]+'00',code[:2]+'0000'):return True
        if code.endswith('0000'):return issuer[:2]==code[:2]
        return code.endswith('00') and issuer[:4]==code[:4]
    area = entry['area']
    if not area:return False
    # With no verified code only match an explicitly named issuing area. A
    # neighbouring district with the same parent does not match its sibling.
    return any(area.endswith(part) or place_key(area).endswith(place_key(part))
               for part in names if len(place_key(part))>=2) and (
               len(names)<2 or place_key(names[0]) in area)


def display_until(alert, row, hours):
    return min(alert['issued']+hours*3600,alert['expires'] or float('inf'),
               row.get('warnings_checked',0)+MAX_STALE)


def active_alerts(row, now=None, hours=8):
    now = time.time() if now is None else now
    if now >= row.get('warnings_checked',0)+MAX_STALE:return []
    return [a for a in row.get('warnings',()) if display_until(a,row,hours)>now]


def warning_key(entry):
    return entry['issuer'],entry['hazard']


def newest(entries, region):
    recent={}
    for entry in entries:
        if applies(entry,region):
            key=warning_key(entry)
            if key not in recent or (entry['issued'],entry['cancelled']) >= (recent[key]['issued'],recent[key]['cancelled']):
                recent[key]=entry
    return recent


def read_warnings(regions, lookup, cancelled, *, previous=None, now=None, hours=8):
    """Download each feed once per batch. Empty local results also try the backup."""
    now=time.time() if now is None else now
    previous=previous or {}
    result={}; pending={k:v for k,v in regions.items() if v is not None}
    primary={}; suppressed={}
    for name in pending:
        suppressed[name]={i:at for i,at in previous.get(name,{}).get('withdrawn_warnings',{}).items() if at>now-DAY}
    for source,fetch in ((CMA,fetch_cma),(NMC,fetch_nmc)):
        if cancelled() or not pending:break
        try:
            batch=fetch(lookup,cancelled)
            entries=[a for item in batch if (a:=bulletin(item,source,now))]
            if batch and not entries:raise ValueError('未识别的预警清单')
        except (AttributeError,*ERRORS):
            continue
        if cancelled():break
        for name,region in tuple(pending.items()):
            matches=newest(entries,region)
            if source==CMA:
                primary[name]=matches
                ids={a['id'] for a in matches.values() if not a['cancelled']}
                for a in previous.get(name,{}).get('warnings',()):
                    if a['source']==CMA and a['id'] not in ids:suppressed[name][a['id']]=now
                for a in matches.values():
                    if a['cancelled']:
                        suppressed[name]['/'.join(warning_key(a))]=a['issued']
            else:
                for key,entry in primary.get(name,{}).items():
                    if key not in matches or entry['issued']>=matches[key]['issued']:
                        matches[key]=entry
            alerts=sorted((a for a in matches.values() if not a['cancelled'] and
                           (a['expires'] is None or a['expires']>now) and
                           (source==CMA or a['id'] not in suppressed[name] and
                            a['issued']>suppressed[name].get('/'.join(warning_key(a)),0))),
                          key=lambda a:(-a['rank'],-a['issued'],a['id']))
            result[name]=dict(warnings=alerts,warnings_checked=now,warning_source=source,
                              withdrawn_warnings=suppressed[name])
            if active_alerts(result[name],now,hours):del pending[name]
    for name,region in regions.items():
        if name in result:continue
        old=previous.get(name,{})
        result[name]=dict(warnings=[dict(a) for a in old.get('warnings',())] if region and now<old.get('warnings_checked',0)+MAX_STALE else [],
                          warnings_checked=old.get('warnings_checked',0),warning_source=old.get('warning_source',''),
                          warning_status='unavailable' if region else 'uncovered',
                          withdrawn_warnings=suppressed.get(name,{}))
    return result
