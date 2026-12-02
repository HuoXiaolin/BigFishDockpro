"""Taskbar device choices and the alternative readings for one metric slot."""
from resource_options import (DEVICE_SAMPLE_KEYS, METRICS, SENSOR_UNITS, TASK_DEVICE_TYPES,
                              TASK_SENSOR_DEVICES, task_device_policy)
from resource_labels import readout_label


def devices_for(service,metric):
    """Return stable IDs, names, compact labels and the latest per-device measurements."""
    kind=TASK_DEVICE_TYPES[metric]
    sensors=service.sensors
    if kind=='fan':
        reading=sensors.values.get(metric,{}) if sensors else {}
        return [(c['id'],c.get('name') or METRICS[metric],str(i),c['value'],c.get('source',''))
                for i,c in enumerate(reading.get('channels') or (),1)]
    devices=service.hardware.get(kind,{})
    if metric=='fps':
        collector=getattr(service,'screen_fps',None)
        readings=collector.values if collector else {}
    elif metric in TASK_SENSOR_DEVICES:
        readings=getattr(sensors,'task_devices',{}).get(metric,{})
    else:
        readings=service.device_readings.get(DEVICE_SAMPLE_KEYS[metric],{})
    result=[]
    for index,(identity,device) in enumerate(devices.items(),1):
        row=readings.get(identity)
        source=''
        if metric in TASK_SENSOR_DEVICES:
            source=row.get('source','') if row else ''
            if metric!='gpu_memory':row=row.get('value') if row else None
        elif metric=='network' and row is not None:
            row=row[0]
        tag=str(device.number) if kind=='disk_activity' else str(index)
        if kind=='display':
            display_number=str(device.number).upper().rsplit('DISPLAY',1)[-1]
            if display_number.isdecimal():tag=display_number
        result.append((identity,device.name,tag,row,source))
    return result


def choices_for(service,metric,mode,selected,format_rate):
    """Use only distinct, measured devices. A specified missing device keeps its own slot."""
    inventory=devices_for(service,metric)
    devices=[r for r in inventory if r[3] is not None and (not selected or r[0] in selected)]
    if mode=='fixed':devices=devices[:1]
    directions=('net_up','net_down') if metric=='network' else (metric,)
    if not devices:
        if not selected and metric!='fps':return {}
        absent=next((name for identity,name,*_ in inventory if identity in selected),'指定设备')
        tip='等待显示器桌面更新帧率' if metric=='fps' and not selected else absent+' · 暂无读数'
        return {k:[(readout_label(service.cfg,k),'—',k,None,tip)] for k in directions}
    choices={k:[] for k in directions}
    for key in directions:
        for identity,name,tag,raw,source in devices:
            label=readout_label(service.cfg,key,tag if len(devices)>1 else '')
            number=raw
            if metric=='network':
                up=key=='net_up'
                number=raw[int(up)]
                value=format_rate(number)
            elif metric in ('disk_read','disk_write'):
                value=format_rate(number)
            elif metric in ('gpu','disk_activity'):
                value=f'{number:.0f}%'
            elif metric=='fps':
                value=f'{number:.0f}'
                source='桌面更新帧率 · DXGI'
            elif metric=='gpu_memory':
                from resource_status import sensor_text
                value,source=sensor_text(metric,raw,service.cfg,compact=True)
                number=raw.get('value')
            else:
                value=f'{number:g}'+SENSOR_UNITS[metric]
            detail=' · '.join(dict.fromkeys(s for s in (METRICS[metric],name,source) if s))
            choices[key].append((label,value,key,number,detail))
    return choices


def alternatives(service,format_rate):
    result={}
    for metric in service.cfg['resource_task_metrics']:
        if metric in TASK_DEVICE_TYPES:
            mode,selected=task_device_policy(service.cfg,metric)
            if mode!='normal':result.update(choices_for(service,metric,mode,selected,format_rate))
    return result
