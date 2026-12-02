"""Local peak measurements for hardware whose operating range varies by machine."""
import hashlib
import json
import math
import time
from pathlib import Path


REFERENCE_MAX = {
    'cpu_power':65, 'gpu_power':100, 'cpu_frequency':4200, 'gpu_frequency':1800,
    'cpu_fan':4000, 'cpu_pump':5000, 'gpu_fan':3500, 'board_fan':3000,
}


def machine_key():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Cryptography',
                            access=winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            identity=winreg.QueryValueEx(key,'MachineGuid')[0]
    except OSError:
        import platform
        identity=platform.node()
    return hashlib.sha256(identity.encode()).hexdigest()[:24]


class HardwarePeaks:
    def __init__(self,directory,host=None):
        self.path=Path(directory)/'hardware-peaks.json'
        self.host=host or machine_key()
        self.values={}
        self.previous={}
        self.dirty=False
        self.last_save=None
        try:
            if self.path.stat().st_size<=65536:
                record=json.loads(self.path.read_text(encoding='utf-8'))
                if isinstance(record,dict) and record.get('host')==self.host and isinstance(record.get('values'),dict):
                    self.values={k:v for k,v in list(record['values'].items())[:192]
                                 if isinstance(k,str) and type(v) is int and 0<v<=100000}
        except (OSError,ValueError,RecursionError):
            pass

    @staticmethod
    def scope(cfg,key):
        device=cfg.get('resource_'+key+'_sensor','')
        if key.startswith('gpu_'):device=cfg.get('resource_gpu_device','')
        return key+'|'+device

    def observe(self,cfg,readings,loads):
        pending={}
        for key,row in readings.items():
            if key not in REFERENCE_MAX or cfg.get('resource_limits',{}).get(key):continue
            value=row.get('value')
            if type(value) not in (int,float) or not 0<value<=100000:continue
            identity=self.scope(cfg,key)
            last=self.previous.get(identity)
            pending[identity]=value
            if last is None:continue
            # Require two real samples. A lone telemetry spike cannot redefine the range.
            peak=math.ceil(min(value,last))
            previous=self.values.get(identity,0)
            load=loads.get('gpu' if key.startswith('gpu_') else 'cpu')
            if peak<=previous or (not previous and peak<REFERENCE_MAX[key] and (load is None or load<80)):continue
            if identity not in self.values and len(self.values)>=192:del self.values[next(iter(self.values))]
            self.values[identity]=peak
            self.dirty=True
        self.previous=pending
        if self.dirty and (self.last_save is None or time.monotonic()-self.last_save>=60):self.flush()

    def flush(self):
        if not self.dirty:return
        from config_store import _atomic
        self.last_save=time.monotonic()
        try:
            _atomic(self.path,json.dumps({'host':self.host,'values':self.values}).encode())
            self.dirty=False
        except OSError:
            pass


def effective_limit(service,key):
    from resource_status import default_limit
    limits=service.cfg.get('resource_limits',{})
    if key not in REFERENCE_MAX:
        return limits.get(key,default_limit(key))
    if limits.get(key) or not service.cfg.get('resource_auto_calibrate',True):
        return limits.get(key,0)
    peaks=getattr(service,'hardware_peaks',None)
    if peaks:return peaks.values.get(peaks.scope(service.cfg,key),REFERENCE_MAX[key])
    return REFERENCE_MAX[key]
