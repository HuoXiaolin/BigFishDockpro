"""Launch only the optional hardware queries requested by a visible consumer."""
import json
import os
import sys
from pathlib import Path
from resource_updates import refresh_reading
from PyQt5.QtCore import QObject,QProcess,QTimer
from PyQt5.QtWidgets import QApplication
from probe_lifecycle import allowed, start as start_probe
from resource_options import FAN_METRICS, HOST_FAN_ROLES, MONITOR_DEVICES, SENSOR_UNITS, TASK_SENSOR_DEVICES, task_device_policy


SENSOR_SCOPES = {
    'gpu': frozenset(key for key in SENSOR_UNITS if key.startswith('gpu_')),
    'disk_activity': frozenset({'disk_temp'}),
    'display': frozenset({'brightness'}),
}


def valid_reading(key,row):
    if not isinstance(row,dict):return False
    value=row.get('value')
    if key=='gpu_memory':
        used=row.get('used_bytes')
        return ((type(value) in (int,float) and 0<=value<=100 or value is None and used is not None)
                and (used is None or type(used) is int and used>=0)
                and (row.get('total_bytes') is None or type(row['total_bytes']) is int and row['total_bytes']>0))
    return type(value) in (int,float) and 0<=value<=(100 if key=='brightness' else 100000)


def binary(name):
    if getattr(sys,'frozen',False):return Path(sys._MEIPASS)/'resource-probe'/name
    project=Path(__file__).resolve().parents[1]
    directories={'PresentMon.exe':'presentmon','DesktopFrameProbe.exe':'presentmon'}
    return project/'artifacts'/directories.get(name,'generated')/name


class SensorRead(QObject):
    def __init__(self,owner,keys):
        super().__init__(owner);self.owner=owner;self.keys=frozenset();self.values={};self.closed=False
        self.scopes={};self.requested={};self.fan_diagnostics={}
        self.fan_inventory=[];self.board_temperatures=[];self.fan_observed={}
        self.sensor_preferences=None;self.request_preferences=None
        self.task_devices={};self.request_task_devices={}
        self.process=QProcess(self);self.process.finished.connect(self.finished);self.process.errorOccurred.connect(self.failed)
        self.process.setStandardErrorFile(QProcess.nullDevice())
        self.next=QTimer(self);self.next.setSingleShot(True);self.next.setInterval(10000);self.next.timeout.connect(self.read)
        self.deadline=QTimer(self);self.deadline.setSingleShot(True);self.deadline.setInterval(9500);self.deadline.timeout.connect(self.process.kill)
        owner.hardware_changed.connect(self.refresh_scope)
        self.reconfigure(keys)

    def refresh_scope(self):
        self.reconfigure(self.keys)

    def targets(self):
        keys = set(self.keys)
        gpu = disk = display = instance = '-'
        for metric, (identifier, device) in self.scopes.items():
            if device is None:
                keys.difference_update(SENSOR_SCOPES[metric])
            elif metric == 'gpu':
                gpu = str(device.number)
            elif metric == 'disk_activity':
                disk = str(device.number)
            else:
                display, instance = device.number, device.instance or '-'
        return keys, [gpu, disk, display, instance]

    @staticmethod
    def scope_for(key, scopes):
        return next((scopes.get(metric) for metric, keys in SENSOR_SCOPES.items() if key in keys), None)

    def task_targets(self):
        result={}
        strip=getattr(self.owner,'strip',None)
        if not strip or not strip.monitoring():return result
        eligible=self.keys.intersection(self.owner.cfg['resource_task_metrics'],TASK_SENSOR_DEVICES)
        for key in eligible:
            mode,selected=task_device_policy(self.owner.cfg,key)
            if mode=='normal':continue
            kind=TASK_SENSOR_DEVICES[key]
            self.owner.discover_hardware(kind)
            devices=[(identity,str(device.number)) for identity,device in self.owner.hardware.get(kind,{}).items()
                     if not selected or identity in selected]
            if devices:result[key]=dict(devices[:1] if mode=='fixed' else devices)
        return result

    def read(self):
        if self.closed or not allowed() or self.process.state()!=QProcess.NotRunning:return
        from startup_work import defer
        if defer(self.owner.runtime,'sensors',self.read):return
        self.owner.discover_hardware(*self.scopes)
        self.next.stop()
        keys, targets = self.targets()
        self.request_task_devices=self.task_targets()
        self.requested = {key: self.scope_for(key, self.scopes) for key in keys}
        if not keys and not self.request_task_devices:
            self.next.start(10000)
            return
        self.deadline.start()
        mechanical=bool(keys.intersection((*FAN_METRICS,'cpu_pump','board_temp')))
        args = ['--sensors', ','.join(sorted(keys | ({'fan_diagnostics'} if mechanical else set())))]
        self.request_preferences=self.sensor_preferences
        if self.scopes or mechanical or self.request_task_devices:args.extend(targets)
        if mechanical or self.request_task_devices:
            prefs=dict(self.sensor_preferences,observed=self.fan_observed)
            if self.request_task_devices:prefs['taskDevices']=self.request_task_devices
            args.append(json.dumps(prefs,ensure_ascii=True))
        if not start_probe(self.process,binary('DesktopResourceProbe.exe'),args):self.deadline.stop()

    def reconfigure(self,keys):
        if self.closed:return
        scopes = {}
        for metric, readings in SENSOR_SCOPES.items():
            selected = self.owner.cfg[MONITOR_DEVICES[metric]]
            if readings & keys and selected:
                scopes[metric] = (selected, self.owner.hardware.get(metric, {}).get(selected))
        cfg=self.owner.cfg
        prefs=dict(bindings={role:cfg['resource_'+role+'_sensor'] for role in HOST_FAN_ROLES if cfg.get('resource_'+role+'_sensor')},
                   pinned=cfg.get('resource_fan_channel','all'),boardTemperature=cfg.get('resource_board_temp_sensor',''))
        preferences_changed=prefs!=self.sensor_preferences
        if preferences_changed:
            self.fan_observed={}
            self.values={k:v for k,v in self.values.items() if k not in (*FAN_METRICS,'cpu_pump','board_temp')}
        self.sensor_preferences=prefs
        changed = keys - self.keys or scopes != self.scopes or preferences_changed
        self.keys=frozenset(keys)
        self.values={k:v for k,v in self.values.items() if k in keys and self.scope_for(k,self.scopes)==self.scope_for(k,scopes)}
        self.scopes = scopes
        if changed and not self.owner.runtime.dock.preview:self.read()

    def finished(self,code,status):
        if self.closed or not allowed():return
        self.deadline.stop()
        matched = {key: scope for key, scope in self.requested.items()
                   if key in self.keys and scope == self.scope_for(key, self.scopes)}
        try:
            raw=bytes(self.process.readAllStandardOutput())
            data=json.loads(raw.decode('utf-8-sig')) if not code and len(raw)<=65536 else {}
            readings={k:v for k,v in data.items() if k in matched and valid_reading(k,v)}
        except (ValueError,AttributeError):data={};readings={}
        self.task_devices={}
        device_data=data.get('task_device_readings',{}) if isinstance(data,dict) else {}
        if self.request_task_devices and isinstance(device_data,dict):
            targets=self.task_targets()
            for metric,devices in device_data.items():
                if metric not in targets or not isinstance(devices,dict):continue
                self.task_devices[metric]={k:v for k,v in devices.items() if k in targets[metric]
                    and self.request_task_devices.get(metric,{}).get(k)==targets[metric][k] and valid_reading(metric,v)}
        if self.request_preferences!=self.sensor_preferences:
            for key in (*FAN_METRICS,'cpu_pump','board_temp'):
                matched.pop(key,None);readings.pop(key,None)
        if matched.keys() & {*FAN_METRICS,'cpu_pump'}:
            diag=data.get('fan_diagnostics',{}) if isinstance(data,dict) else {}
            self.fan_diagnostics={'探针退出码':code,'数据源':diag}
            self.fan_inventory=diag.get('channels',[])
            fresh=diag.get('assignments',{})
            if fresh:
                self.fan_observed.update((i,r) for i,r in fresh.items() if r in HOST_FAN_ROLES)
                self.fan_observed=dict(list(self.fan_observed.items())[-96:])
        if 'board_temp' in matched:self.board_temperatures=data.get('board_temperature_channels',[]) if isinstance(data,dict) else []
        for key, row in readings.items():
            scope = matched[key]
            if scope:
                row['source'] += ' · ' + scope[1].name
        self.values={k:v for k,v in self.values.items() if k not in matched}
        self.values.update(readings)
        from hardware_calibration import HardwarePeaks, REFERENCE_MAX
        if matched.keys() & REFERENCE_MAX.keys() and self.owner.cfg.get('resource_auto_calibrate',True) and not self.owner.runtime.dock.preview:
            if getattr(self.owner,'hardware_peaks',None) is None:self.owner.hardware_peaks=HardwarePeaks(self.owner.runtime.api.CONFIG_DIR)
            self.owner.hardware_peaks.observe(self.owner.cfg,readings,self.owner.latest)
        indicators=getattr(self.owner,'indicators',None)
        if 'brightness' in matched and indicators:
            indicators.sensor_brightness(readings.get('brightness'))
        interval=(15000 if 'brightness' in self.values else 60000) if self.keys=={'brightness'} else 10000
        if self.keys=={'brightness'} and 'brightness' in self.values and indicators and 'brightness' in indicators.selected and not indicators.power_reading:
            interval=2000
        refresh_reading(self.owner, 'resources')
        keys, _ = self.targets()
        if keys - matched.keys():self.read()
        else:self.next.start(interval)
    def failed(self,error):
        if error==QProcess.FailedToStart:self.finished(1,QProcess.NormalExit)
    def close(self):
        self.closed=True;self.next.stop();self.deadline.stop();self.values.clear()
        peaks=getattr(self.owner,'hardware_peaks',None)
        if peaks:peaks.previous.clear();peaks.flush()
        if self.process.state()!=QProcess.NotRunning:
            p=self.process;p.setParent(QApplication.instance());p.finished.connect(p.deleteLater);p.kill()
        self.deleteLater()
