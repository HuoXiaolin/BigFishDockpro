"""Portable display names. Telemetry, source IDs and settings retain their original keys."""
LABEL_GROUPS = (
    ('CPU', (
        ('cpu', 'CPU 使用率', 'CPU'), ('cpu_temp', 'CPU 温度', 'CPUT'),
        ('cpu_frequency', 'CPU 频率', 'CPUC'), ('cpu_power', 'CPU 功率', 'CPUP'),
        ('cpu_voltage', 'CPU 电压', 'CPUV'), ('cpu_fan', 'CPU 风扇', 'CPUF'),
        ('cpu_pump', 'CPU 水泵', 'CPUW'), ('thermal_zone', '系统温区', 'SYST'),
    )),
    ('GPU', (
        ('gpu', 'GPU 占用率', 'GPU'), ('gpu_temp', 'GPU 温度', 'GPUT'),
        ('gpu_frequency', 'GPU 频率', 'GPUC'), ('gpu_power', 'GPU 功率', 'GPUP'),
        ('gpu_fan', 'GPU 风扇', 'GPUF'), ('gpu_memory', '显存占用', 'GPUM'),
    )),
    ('主机与磁盘', (
        ('memory', '内存占用', 'MEM'), ('fps', '实时帧率', 'FPS'),
        ('board_temp', '主板温度', 'MBT'), ('case_temp', '机箱温度', 'CASET'),
        ('board_fan', '主板／机箱风扇', 'MBF'), ('disk_activity', '磁盘活动', 'DISKA'),
        ('disk_temp', '磁盘温度', 'DISKT'), ('disk_read', '磁盘读取', 'DISKR'),
        ('disk_write', '磁盘写入', 'DISKW'),
    )),
    ('网络与流量', (
        ('net_up', '实时上传', '↑'), ('net_down', '实时下载', '↓'),
        ('day', '今日流量', 'DAY'), ('month', '本月流量', 'MONTH'), ('year', '本年流量', 'YEAR'),
    )),
)
DEFAULT_LABELS = {key: default for _, rows in LABEL_GROUPS for key, _, default in rows}
MAX_LABEL_LENGTH = 24


def readout_label(cfg, key, index=''):
    name = cfg.get('resource_readout_labels', {}).get(key) or DEFAULT_LABELS[key]
    return name + str(index)


def clean_labels(raw, strict=False):
    if not isinstance(raw, dict):
        if strict:raise ValueError('读数名称格式无效。')
        return {}
    result = {}
    for key, value in raw.items():
        if key not in DEFAULT_LABELS:continue
        if isinstance(value, str):
            name = value.strip()
            if not name or name == DEFAULT_LABELS[key]:continue
            if len(name) <= MAX_LABEL_LENGTH and name.isascii() and name.isprintable():
                result[key] = name
                continue
        if strict:raise ValueError(f'{DEFAULT_LABELS[key]} 的名称请使用不超过 {MAX_LABEL_LENGTH} 个英文字符。')
    return result
