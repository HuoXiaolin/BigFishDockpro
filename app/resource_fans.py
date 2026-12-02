"""Physical tachometer channels shared by the dashboard, capsule and taskbar."""
from collections import Counter
from resource_options import FAN_METRICS, METRICS
from resource_labels import readout_label


def channels(readings, enabled=FAN_METRICS, selection='all', cfg=None):
    rows=[]
    for key in FAN_METRICS:
        reading=readings.get(key)
        if key not in enabled or not reading:continue
        entries=reading.get('channels') or [{'id':'default','name':METRICS[key],'value':reading['value'],'source':reading['source']}]
        for index,entry in enumerate(entries):
            if not isinstance(entry,dict) or type(entry.get('value')) not in (int,float) or not 0<=entry['value']<=100000:continue
            raw_id=entry.get('id')
            if not isinstance(raw_id,str) or not raw_id:continue
            identity=key+'|'+raw_id
            if selection not in ('all','auto',identity) and (raw_id=='default' or selection.partition('|')[2]!=raw_id):continue
            name=entry.get('name') or METRICS[key]
            source=entry.get('source') or reading['source']
            detail=' · '.join(dict.fromkeys(v for v in (source,name,entry.get('mapping')) if v))
            rows.append((key,identity,index+1,entry['value'],detail))
    if selection=='auto' and rows:rows=[next((row for row in rows if row[3]>0),rows[0])]
    counts=Counter(row[0] for row in rows)
    result=[]
    for key,identity,number,rpm,detail in rows:
        suffix=str(number) if counts[key]>1 else ''
        label=readout_label(cfg,key,suffix) if cfg is not None else (METRICS[key]+' '+suffix).rstrip()
        result.append((key,identity,label,rpm,detail))
    return result


def choices(readings, saved):
    result=[('全部通道','all'),('单路（自动选择）','auto')]
    for _,identity,label,_,detail in channels(readings):
        same_header=saved.partition('|')[2]==identity.partition('|')[2] and not identity.endswith('|default')
        result.append((f'{label} · {detail}',saved if same_header else identity))
    if saved not in (value for _,value in result):
        result.append(('已选通道（当前未读到） · '+saved.split('|')[-1],saved))
    return result
