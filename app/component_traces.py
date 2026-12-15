"""Close only Dock ETW sessions whose owning process has disappeared."""
import ctypes as C
from ctypes import wintypes as W
import os
import re


class TraceProperties(C.Structure):
    _fields_ = [('wnode', C.c_byte * 48)] + [(key, W.DWORD) for key in (
        'buffer', 'minb', 'maxb', 'file_size', 'mode', 'flush', 'enable', 'age',
        'buffers', 'free', 'events_lost', 'written', 'log_lost', 'realtime_lost')] + [
        ('thread', W.HANDLE), ('file_offset', W.DWORD), ('name_offset', W.DWORD)]


def _trace_buffer():
    size = C.sizeof(TraceProperties)
    buf = C.create_string_buffer(size + 4096)
    C.cast(buf, C.POINTER(W.DWORD))[0] = len(buf)
    props = TraceProperties.from_buffer(buf)
    props.name_offset = size
    props.file_offset = size + 2048
    return buf


def stop_trace(name):
    fn = C.windll.advapi32.ControlTraceW
    fn.argtypes = [C.c_uint64, W.LPCWSTR, C.c_void_p, W.DWORD]
    fn.restype = W.DWORD
    return fn(0, name, _trace_buffer(), 1)


def _dock_traces():
    query = C.windll.advapi32.QueryAllTracesW
    query.argtypes = [C.POINTER(C.c_void_p), W.DWORD, C.POINTER(W.DWORD)]
    query.restype = W.DWORD
    capacity = 64
    while True:
        buffers = [_trace_buffer() for _ in range(capacity)]
        table = (C.c_void_p * capacity)(*(C.addressof(buf) for buf in buffers))
        count = W.DWORD()
        status = query(table, capacity, C.byref(count))
        if status == 234 and capacity < count.value <= 256:  # ERROR_MORE_DATA
            capacity = count.value
            continue
        if status:
            raise C.WinError(status)
        break
    for buf in buffers[:count.value]:
        offset = TraceProperties.from_buffer(buf).name_offset
        if C.sizeof(TraceProperties) <= offset < len(buf) and offset % 2 == 0:
            name = C.wstring_at(C.addressof(buf) + offset, (len(buf) - offset) // 2).split('\0', 1)[0]
            # FPS uses the Dock PID, traffic uses the collector PID. Older
            # traffic sessions without a PID cannot safely be attributed.
            match = (re.fullmatch(r'BigFishDockpro-([1-9][0-9]{0,9})-[0-9a-f]{12}', name) or
                     re.fullmatch(r'BigFishDockAppTraffic-([1-9][0-9]{0,9})-[0-9a-f]{32}', name))
            if match:
                yield int(match[1]), name


def recover_traces(log):
    """A realtime session can outlive both its controller and the Dock job."""
    if os.environ.get('FISHDOCK_TEST_DESKTOP'):
        return
    try:
        traces = list(_dock_traces())
        if not traces:
            return
        from resource_processes import ProcessRanking
        owners = ProcessRanking().snapshot()
        if os.getpid() not in owners:
            return
        for pid, name in traces:
            if pid not in owners:
                # Legacy PresentMon also exits its consumer loop on a trace stop.
                status = stop_trace(name)
                kind = '帧率' if name.startswith('BigFishDockpro-') else '应用流量'
                log(f'回收旧{kind}会话，原进程 PID {pid}，返回码 {status}')
    except OSError as error:
        log(f'检查旧采集会话失败：{error}')
