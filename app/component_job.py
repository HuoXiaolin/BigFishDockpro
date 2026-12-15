"""Keep direct Dock helpers alive only as long as the Dock process."""
import ctypes as C
from ctypes import wintypes as W
import sys
import threading


class _BasicLimits(C.Structure):
    _fields_ = [('process_time', C.c_int64), ('job_time', C.c_int64),
                ('flags', W.DWORD), ('min_ws', C.c_size_t), ('max_ws', C.c_size_t),
                ('process_limit', W.DWORD), ('affinity', C.c_size_t),
                ('priority', W.DWORD), ('scheduling', W.DWORD)]


class _ExtendedLimits(C.Structure):
    _fields_ = [('basic', _BasicLimits), ('io', C.c_uint64 * 6),
                ('memory_limits_and_peaks', C.c_size_t * 4)]


_lock = threading.Lock()
_job = None
if sys.platform == 'win32':
    _kernel = C.WinDLL('kernel32', use_last_error=True)
    _kernel.CreateJobObjectW.argtypes = [C.c_void_p, W.LPCWSTR]
    _kernel.CreateJobObjectW.restype = W.HANDLE
    _kernel.SetInformationJobObject.argtypes = [W.HANDLE, C.c_int, C.c_void_p, W.DWORD]
    _kernel.SetInformationJobObject.restype = W.BOOL
    _kernel.AssignProcessToJobObject.argtypes = [W.HANDLE, W.HANDLE]
    _kernel.AssignProcessToJobObject.restype = W.BOOL
    _kernel.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    _kernel.OpenProcess.restype = W.HANDLE
    _kernel.CloseHandle.argtypes = [W.HANDLE]
    _kernel.CloseHandle.restype = W.BOOL


def _helper_job():
    # The OS closes this unnamed, non-inheritable handle even on a native crash.
    # Do not put Dock itself, user applications or helpers' descendants in it.
    global _job
    with _lock:
        if _job is None:
            job = _kernel.CreateJobObjectW(None, None)
            if not job:
                raise C.WinError(C.get_last_error())
            limits = _ExtendedLimits()
            limits.basic.flags = 0x2000 | 0x1000  # KILL_ON_JOB_CLOSE | SILENT_BREAKAWAY_OK
            if not _kernel.SetInformationJobObject(job, 9, C.byref(limits), C.sizeof(limits)):
                error = C.get_last_error()
                _kernel.CloseHandle(job)
                raise C.WinError(error)
            _job = job
        return _job


def bind_child(pid, handle=None):
    """Use Popen's original handle, or a PID while QProcess still owns its handle."""
    if sys.platform != 'win32':
        return
    job = _helper_job()
    owned = handle is None
    if owned:
        handle = _kernel.OpenProcess(0x0100 | 0x0001, False, pid)  # SET_QUOTA | TERMINATE
        if not handle:
            raise C.WinError(C.get_last_error())
    try:
        if not _kernel.AssignProcessToJobObject(job, handle):
            raise C.WinError(C.get_last_error())
    finally:
        if owned:
            _kernel.CloseHandle(handle)
