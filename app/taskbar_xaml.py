"""Portable TranslucentTB adapter with owned process lifecycle."""
import ctypes
import json
import os
import sys
from ctypes import wintypes
from functools import lru_cache
from pathlib import Path
from time import monotonic
from PyQt5.QtCore import QProcess, QTimer
from PyQt5.QtGui import QColor
from probe_lifecycle import allowed


CONTROL_CLASS = 'TTB_WorkerWindow'
OWNER_PROPERTY = 'BigFishDock.TaskbarBackend'
READY_PROPERTY = OWNER_PROPERTY + '.Ready'
_ENUM_CHILD = getattr(ctypes, 'WINFUNCTYPE', ctypes.CFUNCTYPE)(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class ModuleEntry(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('module_id', wintypes.DWORD), ('process_id', wintypes.DWORD),
                ('global_count', wintypes.DWORD), ('process_count', wintypes.DWORD), ('base', ctypes.c_void_p),
                ('base_size', wintypes.DWORD), ('module', wintypes.HMODULE),
                ('name', wintypes.WCHAR * 256), ('path', wintypes.WCHAR * 260)]


def explorer_taskbar_library(pid, name='explorertap.dll'):
    """Read the module loaded by the taskbar owner, not the worker executable."""
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.Module32FirstW.argtypes = kernel.Module32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ModuleEntry)]
    kernel.Module32FirstW.restype = kernel.Module32NextW.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    snapshot = kernel.CreateToolhelp32Snapshot(0x08, pid)
    if not snapshot or snapshot == ctypes.c_void_p(-1).value:
        return None
    try:
        module = ModuleEntry(size=ctypes.sizeof(ModuleEntry))
        available = kernel.Module32FirstW(snapshot, ctypes.byref(module))
        while available:
            if module.name.casefold() == name and module.path:
                return Path(module.path)
            available = kernel.Module32NextW(snapshot, ctypes.byref(module))
    finally:
        kernel.CloseHandle(snapshot)
    return None


@lru_cache(maxsize=1)
def user32():
    user = ctypes.WinDLL('user32', use_last_error=True)
    user.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user.FindWindowW.restype = wintypes.HWND
    user.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    user.FindWindowExW.restype = wintypes.HWND
    user.GetForegroundWindow.restype = wintypes.HWND
    user.IsHungAppWindow.argtypes = [wintypes.HWND]
    user.IsHungAppWindow.restype = wintypes.BOOL
    user.EnumChildWindows.argtypes = [wintypes.HWND, _ENUM_CHILD, wintypes.LPARAM]
    user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
    user.RegisterWindowMessageW.restype = wintypes.UINT
    user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user.PostMessageW.restype = wintypes.BOOL
    user.GetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
    user.GetPropW.restype = wintypes.HANDLE
    return user


def window_pid(user, window):
    pid = wintypes.DWORD()
    user.GetWindowThreadProcessId(window, ctypes.byref(pid))
    return pid.value


def explorer_unresponsive(taskbar):
    """Use Windows' existing hang state without sending a message to Explorer."""
    user = user32()
    if user.IsHungAppWindow(taskbar):
        return True
    foreground = user.GetForegroundWindow()
    if not foreground or not user.IsHungAppWindow(foreground):
        return False
    # A folder can have its own UI thread while the taskbar still responds.
    name = ctypes.create_unicode_buffer(64)
    if not user.GetClassNameW(foreground, name, len(name)):
        return False
    folder_classes = ('CabinetWClass', 'ExploreWClass')
    if name.value in folder_classes:
        return True
    if name.value == 'Ghost':
        # Windows may replace the unresponsive foreground folder with a ghost
        # window. A ghost belonging to an unrelated app does not suffice.
        for class_name in folder_classes:
            folder = user.FindWindowExW(None, None, class_name, None)
            while folder:
                if user.IsHungAppWindow(folder):
                    return True
                folder = user.FindWindowExW(None, folder, class_name, None)
    return False


def shell_snapshot():
    user = user32()
    hwnd = user.FindWindowW('Shell_TrayWnd', None)
    pid = window_pid(user, hwnd) if hwnd else 0
    if not pid or explorer_unresponsive(hwnd):
        return None
    islands = []
    label = ctypes.create_unicode_buffer(96)

    # The pinned TranslucentTB backend detects these children too:
    # https://github.com/TranslucentTB/TranslucentTB/blob/2026.2/TranslucentTB/taskbar/taskbarattributeworker.cpp#L1068-L1143
    # The frame HWND can precede them.
    @_ENUM_CHILD
    def collect(child, _):
        if (user.GetClassNameW(child, label, len(label))
                and label.value == 'Windows.UI.Composition.DesktopWindowContentBridge'
                and user.GetWindowTextW(child, label, len(label))
                and label.value == 'DesktopWindowXamlSource'):
            islands.append(child)
        return True

    user.EnumChildWindows(hwnd, collect, 0)
    if user.FindWindowW('Shell_TrayWnd', None) == hwnd and window_pid(user, hwnd) == pid:
        return hwnd, pid, tuple(sorted(islands))
    return None


def configuration(cfg):
    modes = {'system': 'normal', 'clear': 'clear', 'color': 'opaque',
             'acrylic': 'acrylic', 'glass': 'blur'}
    mode = cfg.get('taskbar_mode', 'system')
    color = QColor(cfg.get('taskbar_color', '#85c6ed'))
    if not color.isValid():
        color = QColor('#85c6ed')
    alpha = round(max(0, min(100, int(cfg.get('taskbar_opacity', 32)))) * 2.55)
    tint = '#00000000' if mode in ('system', 'clear') else color.name() + f'{alpha:02x}'
    result = {'desktop_appearance': {'accent': modes.get(mode, 'normal'), 'color': tint,
              'blur_radius': max(0, min(50, int(cfg.get('taskbar_blur', 12)))),
              'show_line': mode == 'system'}, 'hide_tray': True, 'disable_saving': True,
              # The DLL and overflow preferences share the versioned LocalAppData directory.
              'copy_dlls': False}
    for state in ('visible_window', 'maximized_window', 'start_opened', 'search_opened',
                  'task_view_opened', 'battery_saver'):
        result[state + '_appearance'] = {'enabled': False}
    return result


EFFECT_KEYS = ('taskbar_mode', 'taskbar_color', 'taskbar_opacity', 'taskbar_blur')
OVERFLOW_STYLE = 'tray_overflow_style'
MENU_STYLE = 'taskbar_menu_style'
SURFACE_KEYS = (OVERFLOW_STYLE, MENU_STYLE)
RELOAD_NOTICE = '任务栏美化设置已保存。重新启动 Windows 资源管理器后加载新版任务栏组件。'
PENDING_FLYOUTS = '尚未确认 Windows 资源管理器加载了任务栏弹窗组件，可点击重新应用。'
PROTECTIVE_EXIT = '任务栏美化助手已主动退出（退出码 1），已暂停自动重试。任务栏稳定后可点击“重试任务栏效果”。'
EXPLORER_RESTARTS = 'Windows 资源管理器在 30 秒内连续重启，已暂停自动应用任务栏美化。任务栏稳定后可点击“重试任务栏效果”。'


def effect_key(cfg):
    return tuple(cfg.get(key) for key in (*EFFECT_KEYS, *SURFACE_KEYS))


def taskbar_surfaces_requested(cfg):
    return cfg.get('shell_notifications_enabled', False) and (
        cfg.get('shell_notifications_tray_overflow', True) or cfg.get('shell_notifications_taskbar_menu', True))


def effect_settings(cfg):
    settings = {key: cfg[key] for key in EFFECT_KEYS}
    if taskbar_surfaces_requested(cfg):
        import dock as api
        from shell_appearance import system_appearance
        from shell_appearance_model import appearance, brush_spec, panel_border_alpha, panel_ink, samples_backdrop
        style = appearance(cfg, 'notifications', *system_appearance(api))
        brush = brush_spec(style)
        if cfg.get('shell_notifications_tray_overflow', True):
            settings[OVERFLOW_STYLE] = brush
        if cfg.get('shell_notifications_taskbar_menu', True):
            system_text_light = None
            if style['text_mode'] == 'system':
                from taskbar_text import system_mode
                mode = system_mode()
                system_text_light = None if mode is None else bool(mode)
            ink = 0 if samples_backdrop(style) else (
                1 if panel_ink(style, system_text_light=system_text_light) == '#000000' else 2)
            settings[MENU_STYLE] = (brush, ink, panel_border_alpha(style), 0)
    return settings


def worker_needed(cfg):
    return cfg['taskbar_mode'] != 'system' or any(cfg.get(key) for key in SURFACE_KEYS)


def surface_configuration(section, style):
    if style is None:
        return f'[{section}]\nBrush=0\n'
    from shell_appearance import owner_start_time
    mode, tint, amount = style
    index = {'solid': 1, 'acrylic': 2, 'blur': 3}[mode]
    return (f'[{section}]\nBrush={index}\nTint={tint[1:]}\nAmount={round(amount * 100)}\n'
            f'OwnerPid={os.getpid()}\nOwnerStarted={owner_start_time()}\n')


def overflow_configuration(style, menu=None):
    result = surface_configuration('Appearance', style)
    if menu is not None:
        brush, ink, edge, flowing = menu
        result += (surface_configuration('TaskbarMenu', brush) +
                   f'Ink={ink}\nEdgeAlpha={edge}\nFlowing={flowing}\n')
    return result


def program_path(pid):
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                ctypes.POINTER(wintypes.DWORD)]
    process = kernel.OpenProcess(0x1000, False, pid)
    if process:
        try:
            path = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(path))
            if kernel.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)):
                return Path(path.value)
        finally:
            kernel.CloseHandle(process)
    return None


def resident_program():
    """Identify the Dock backend or an already running standalone TranslucentTB."""
    user = user32()
    window = user.FindWindowW(CONTROL_CLASS, CONTROL_CLASS)
    if not window or not user.GetPropW(window, OWNER_PROPERTY):
        window = user.FindWindowW('TrayWindow', 'TranslucentTB')
    return program_path(window_pid(user, window)) if window else None


def worker_ready(program, owned_pid, *, rediscover=False):
    """Identify the resident worker. Only rediscover a changed XAML tree on request."""
    user = user32()
    worker = user.FindWindowW(CONTROL_CLASS, CONTROL_CLASS)
    hosted_worker = worker and user.GetPropW(worker, OWNER_PROPERTY)
    tray = worker if hosted_worker else user.FindWindowW('TrayWindow', 'TranslucentTB')
    if not (tray and worker):
        return False
    pid = window_pid(user, tray)
    if not pid or window_pid(user, worker) != pid:
        return False
    if owned_pid is not None:
        if owned_pid != pid:
            return False
    elif program_path(pid) != program:
        return False
    if not rediscover:
        return not hosted_worker or bool(user.GetPropW(worker, READY_PROPERTY))
    message = user.RegisterWindowMessageW('TaskbarCreated')
    return bool(message and user.PostMessageW(worker, message, 0, 0))


class XamlTaskbar:
    SETTLE_MS = 1200
    CLASSIC_GRACE_SECONDS = 12
    RECOVERY_DELAYS = (2000, 5000, 10000, 20000)
    REFRESH_DELAYS = (2500, 2000, 4000, 8000)

    def __init__(self, dock, directory, log, complete=None):
        self.dock, self.directory, self.log = dock, Path(directory), log
        self.process = QProcess(dock)
        # The resident worker reports status through its control window and exit
        # signals. Qt would otherwise buffer unread output for its entire lifetime.
        self.process.setStandardOutputFile(QProcess.nullDevice())
        self.process.setStandardErrorFile(QProcess.nullDevice())
        if getattr(sys, 'frozen', False):
            from component_process import hosted
            executable, *parameters = hosted('taskbar', [os.getpid()])
            self.program = Path(executable)
            self.process.setArguments(parameters)
        else:
            self.program = self.directory / 'TranslucentTB.exe'
        self.process.setProgram(str(self.program))
        self.process.setWorkingDirectory(str(self.directory))
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.failed)
        self.process.started.connect(self.started)
        self.complete = complete
        self.pending = None
        self.starting = None
        self.active = None
        self.closed = False
        self.shared = False
        self.stop_timer = QTimer(dock)
        self.stop_timer.setSingleShot(True)
        self.stop_timer.timeout.connect(self.process.kill)
        self.monitor_shell = not (getattr(dock,'preview',False) or os.environ.get('FISHDOCK_TEST_DESKTOP'))
        self.shell = None
        self.shell_since = 0
        self.last_available_shell = None
        self.last_restart = None
        self.recovery_pause = ''
        self.rediscover = False
        self.waiting_for_shell = False
        self.rebind = False
        self.desired = None
        self.retries = 0
        self.shell_timer = QTimer(dock);self.shell_timer.setInterval(2500)
        self.shell_timer.timeout.connect(self.shell_changed)
        self.apply_timer = QTimer(dock);self.apply_timer.setSingleShot(True)
        self.apply_timer.timeout.connect(self.apply_desired)
        self.refresh_timer = QTimer(dock);self.refresh_timer.setSingleShot(True)
        self.refresh_timer.timeout.connect(self.refresh_backend)
        self.refresh_attempt = 0

    def shell_ready(self):
        return self.shell is not None and (
            len(self.shell[2]) in (1, 2) or monotonic() - self.shell_since >= self.CLASSIC_GRACE_SECONDS)

    def observe_shell(self, current):
        if current == self.shell:
            return
        self.shell = current
        self.shell_since = monotonic()
        if current:
            previous, self.last_available_shell = self.last_available_shell, current
            if previous is not None and current[1] != previous[1]:
                rapid = self.last_restart is not None and self.shell_since - self.last_restart < 30
                self.last_restart = self.shell_since
                if rapid and self.desired is not None:
                    self.pause_recovery(self.desired, EXPLORER_RESTARTS)
                    return
            # A real taskbar recreation is broadcast by Windows. A late XAML
            # child tree on the same HWND and PID has no such notification.
            if previous is None or previous[:2] != current[:2]:
                self.rediscover = False
            elif previous[2] != current[2] and (self.active is not None or self.starting is not None):
                self.rediscover = True
        self.retries = 0
        self.waiting_for_shell = self.rebind = True
        self.apply_timer.stop()
        self.refresh_timer.stop()

    def pause_recovery(self, cfg, reason):
        self.recovery_pause = reason
        self.suspend_session()
        self.stop_timer.stop()
        self.pending = self.desired = None
        self.waiting_for_shell = self.rebind = self.rediscover = False
        self.report(cfg, False, reason)

    def shell_changed(self):
        if self.closed or self.desired is None or not allowed():
            return
        if any(self.desired.get(key) for key in SURFACE_KEYS):
            # Reuse shell recovery to follow Windows theme/transparency changes.
            settings = effect_settings(self.dock.cfg)
            if settings != self.desired:
                self.sync(settings=settings)
                return
        self.observe_shell(shell_snapshot())
        self.queue_apply()

    def queue_apply(self):
        if (self.waiting_for_shell and self.pending is None and self.shell_ready()
                and not self.apply_timer.isActive()):
            self.apply_timer.start(self.SETTLE_MS)

    def apply_desired(self):
        if self.closed or self.pending is not None or self.desired is None or not allowed():
            return
        current = shell_snapshot()
        if current != self.shell:
            self.observe_shell(current)
            self.queue_apply()
        elif self.shell_ready():
            self.waiting_for_shell = False
            self.apply(self.desired)

    def schedule_recovery(self):
        if (self.monitor_shell and self.desired is not None and self.shell_ready()
                and self.retries < len(self.RECOVERY_DELAYS) and allowed()):
            self.apply_timer.start(self.RECOVERY_DELAYS[self.retries])
            self.retries += 1

    def queue_refresh(self):
        self.rebind = True
        if not self.refresh_timer.isActive() and allowed():
            self.refresh_attempt = 0
            self.refresh_timer.start(self.REFRESH_DELAYS[0])

    def refresh_backend(self):
        cfg = self.starting or self.active
        if (self.closed or self.pending is not None or self.desired is None or not self.rebind
                or cfg != self.desired or not allowed()):
            return
        current = shell_snapshot()
        if current != self.shell or not self.shell_ready():
            self.observe_shell(current)
            self.queue_apply()
            return
        state = self.process.state()
        problem = ''
        if state == QProcess.Running or self.shared:
            pid = self.process.processId() if state == QProcess.Running else None
            if worker_ready(self.program, pid, rediscover=self.rediscover):
                self.rediscover = False
                problem = self.applied_status(cfg, '')
                if problem != PENDING_FLYOUTS:
                    self.active, self.starting = cfg, None
                    self.rebind = False
                    self.report(cfg, not problem, problem or '任务栏组件已连接，已提交当前效果配置。', log=True)
                    return
        if state == QProcess.NotRunning and self.shared and resident_program() is None:
            self.shared = False
            self.active = None
            self.waiting_for_shell = True
            self.queue_apply()
            return
        self.refresh_attempt += 1
        if self.refresh_attempt < len(self.REFRESH_DELAYS):
            self.refresh_timer.start(self.REFRESH_DELAYS[self.refresh_attempt])
        else:
            self.report(cfg, False, problem or '任务栏组件未能连接到任务栏，可点击重新应用。')

    def write(self, cfg):
        path = self.directory / 'settings.json'
        temporary = path.with_suffix('.pending')
        overflow = self.directory / 'tray-overflow.ini'
        staged_overflow = overflow.with_suffix('.pending')
        try:
            temporary.write_text(json.dumps(configuration(cfg), ensure_ascii=False, indent=2), encoding='utf-8')
            if any(cfg.get(key) for key in SURFACE_KEYS) or overflow.exists():
                content = overflow_configuration(cfg.get(OVERFLOW_STYLE), cfg.get(MENU_STYLE))
                staged_overflow.write_text(content, encoding='ascii')
                os.replace(staged_overflow, overflow)
            # The existing taskbar worker sees this replacement and refreshes its surfaces.
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
            staged_overflow.unlink(missing_ok=True)

    def configuration_matches(self, cfg):
        try:
            with (self.directory / 'settings.json').open('rb') as stream:
                content = stream.read(65537)
            if len(content) > 65536:
                return False
            actual = json.loads(content.decode('utf-8-sig'))
        except (OSError, ValueError, RecursionError):
            return False
        expected = configuration(cfg)
        if not isinstance(actual, dict) or any(actual.get(key) != value for key, value in expected.items()):
            return False
        style, menu = (cfg.get(key) for key in SURFACE_KEYS)
        overflow = self.directory / 'tray-overflow.ini'
        try:
            return overflow.read_text(encoding='ascii') == overflow_configuration(style, menu)
        except FileNotFoundError:
            return style is None and menu is None
        except (OSError, ValueError):
            return False

    def owns_configuration(self, cfg):
        return (worker_needed(cfg)
                and resident_program() == self.program and self.configuration_matches(cfg))

    def confirmed(self, cfg):
        return (not self.recovery_pause and self.pending is None and not self.rebind and self.owns_configuration(cfg)
                and not self.applied_status(cfg, ''))

    def sync(self, force=False, settings=None):
        if self.closed or not allowed():
            return
        cfg = effect_settings(self.dock.cfg) if settings is None else settings
        needed = worker_needed(cfg)
        if self.recovery_pause and needed and not force:
            if self.complete is not None:
                self.complete(effect_key(cfg), False, self.recovery_pause)
            return
        if not needed or self.recovery_pause:
            self.recovery_pause = ''
            self.last_available_shell = self.last_restart = None
            self.shell = None
            self.rediscover = False
        self.apply_timer.stop()
        self.retries=0
        self.desired=cfg if needed else None
        if self.monitor_shell:
            if self.desired is None:
                self.suspend_session()
                self.shell = None
                self.waiting_for_shell = self.rebind = False
            else:
                self.observe_shell(shell_snapshot())
                if self.recovery_pause:
                    return
                if force:
                    self.rebind = True
                if not self.shell_timer.isActive():self.shell_timer.start()
        if self.pending is not None:
            # The owned process is stopping. Only the most recent request should run next.
            self.pending = cfg
            return
        if not needed and self.process.state() != QProcess.NotRunning:
            self.pending = cfg
            self.stop_timer.start(2000)
            self.process.terminate()
            return
        self.apply_when_ready(cfg)

    def apply_when_ready(self, cfg):
        if self.monitor_shell and worker_needed(cfg):
            if not self.shell_ready() or self.waiting_for_shell or self.process.state() == QProcess.NotRunning:
                self.waiting_for_shell = True
                self.shell_changed()
                return
        self.apply(cfg)

    def apply(self, cfg):
        if self.closed or not allowed():
            return
        try:
            # A live worker watches the configuration. Rewriting unchanged files
            # on shell recovery would ask it to refresh during Explorer startup.
            if not (self.monitor_shell and worker_needed(cfg) and self.configuration_matches(cfg)):
                self.write(cfg)
        except OSError as error:
            self.report(cfg, False, '任务栏效果未应用：无法保存组件配置，'+str(error)+'；可点击重新应用。')
            if getattr(error, 'winerror', None) in (32, 33):  # transient file sharing/lock
                self.schedule_recovery()
            return
        state = self.process.state()
        if not worker_needed(cfg):
            self.active = self.starting = None
            self.shared = False
            self.report(cfg, True, '任务栏外观已恢复跟随系统。')
        elif state == QProcess.Starting:
            self.starting = cfg
        elif state == QProcess.Running:
            # The portable backend watches settings.json, including atomic replacement.
            self.active = cfg
            if self.starting is not None:
                self.starting = cfg
            if self.monitor_shell and self.rebind:
                self.queue_refresh()
            else:
                self.report(cfg, True, '已更新运行中的任务栏组件配置。')
        else:
            resident = resident_program()
            if resident == self.program:
                self.shared = True
                self.active = cfg
                if self.monitor_shell and self.rebind:
                    self.queue_refresh()
                else:
                    self.report(cfg, True, '已更新运行中的任务栏组件配置。')
            elif resident is not None:
                self.report(cfg, False, '另一份 TranslucentTB 正在管理任务栏。退出该实例后可重新应用。')
            else:
                self.shared = False
                self.rediscover = False
                self.starting = cfg
                self.process.start()

    def applied_status(self, cfg, message):
        if not self.monitor_shell or self.shell is None or not any(cfg.get(key) for key in SURFACE_KEYS):
            return message
        loaded = explorer_taskbar_library(self.shell[1])
        if loaded is None:
            return PENDING_FLYOUTS
        if loaded == self.directory / 'ExplorerTAP.dll':
            return message
        if loaded.parent.parent == self.directory.parent:
            return RELOAD_NOTICE
        return 'Windows 资源管理器当前使用其他任务栏组件，可在退出该组件后重新应用。'

    def report(self, cfg, success, message, log=False):
        if success:
            issue = self.applied_status(cfg, '')
            if issue:
                success, message = False, issue
        if log or not success or message == RELOAD_NOTICE:
            self.log(message)
        if self.complete is not None:
            self.complete(effect_key(cfg), success, message)

    def started(self):
        if self.closed or self.recovery_pause or self.starting is None or self.pending is not None:
            return
        if self.monitor_shell:
            # QProcess.started only confirms Windows loaded the process. Give the
            # worker and the taskbar visual tree time to initialise, then rebind.
            self.queue_refresh()
            return
        self.active, self.starting = self.starting, None
        self.report(self.active, True, '任务栏组件已启动。')

    def failed(self, error):
        # Read/write channel errors are unrelated to the watched settings file.
        # A crash is reported once with its exit code by finished().
        if self.closed or error != QProcess.FailedToStart:
            return
        if self.pending is not None:
            self.finished()
        elif not allowed():
            self.starting = None
        elif self.starting is not None:
            cfg, self.starting = self.starting, None
            self.report(cfg, False, '任务栏组件未能启动：'+self.process.errorString()+'；可点击重新应用。')
            self.schedule_recovery()

    def finished(self, code=0, status=QProcess.NormalExit):
        self.stop_timer.stop()
        self.refresh_timer.stop()
        if self.closed:
            return
        previous = self.starting or self.active
        self.active = self.starting = None
        if self.recovery_pause:
            self.pending = None
            return
        requested = self.pending or self.desired or previous
        if status == QProcess.NormalExit and code == 1 and requested is not None and worker_needed(requested):
            # TranslucentTB uses ExitProcess(1) after its Explorer restart warning
            # and other deliberate stops. Respect it even if polling missed a PID.
            self.shared = False
            self.pause_recovery(requested, PROTECTIVE_EXIT)
        elif not allowed():
            self.pending = None
        elif self.pending is not None:
            cfg, self.pending = self.pending, None
            self.apply_when_ready(cfg)
        elif previous is not None:
            # A second TranslucentTB launcher exits normally after handing off to its resident.
            if status == QProcess.NormalExit and code == 0 and self.owns_configuration(previous):
                self.active = previous
                self.shared = True
                if self.monitor_shell and self.rebind:
                    self.queue_refresh()
                else:
                    self.report(previous, True, '任务栏效果由现有组件提供。')
            else:
                self.report(previous, False, f'任务栏组件已退出（退出码 {code}），可点击重新应用。')
                self.schedule_recovery()

    def suspend_session(self):
        for name in ('shell_timer', 'apply_timer', 'refresh_timer'):
            timer=getattr(self,name,None)
            if timer is not None:timer.stop()

    def close(self,shutdown=False):
        self.closed = True
        self.suspend_session()
        if getattr(self, 'shared', False) and self.active and self.owns_configuration(self.active):
            # Restore only our last configuration. The other process owns its lifecycle.
            try:
                self.write(dict(self.active, taskbar_mode='system', **dict.fromkeys(SURFACE_KEYS)))
            except OSError as error:
                self.log('未能恢复共享任务栏组件配置：'+str(error))
        self.pending = None
        self.stop_timer.stop()
        if self.process.state() != QProcess.NotRunning:
            self.process.terminate()
            if not self.process.waitForFinished(100 if shutdown else 1500):
                self.process.kill()
                self.process.waitForFinished(100 if shutdown else 1000)
