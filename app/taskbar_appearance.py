"""Opt-in composition effects for classic Windows taskbars."""
import ctypes
import os
import sys
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from ctypes import wintypes
from PyQt5.QtCore import QObject, pyqtSignal
from taskbar_xaml import effect_key, effect_settings, taskbar_surfaces_requested

MODES = [('跟随系统', 'system'), ('全透明', 'clear'), ('自定义颜色', 'color'),
         ('亚克力模糊', 'acrylic'), ('玻璃模糊', 'glass')]
BACKEND_VERSION = '2026.2-flyouts-2'
# Newest first. Only these Dock releases are eligible for upgrade and retirement.
PREVIOUS_BACKENDS = ('2026.2-tray-menu-windowed', '2026.2-tray-menu-input', '2026.2-tray-menu',
                     '2026.2-tray', '2026.2-xamlroot', '2026.2')
BACKEND_LIBRARIES = ('ExplorerTAP.dll', 'ExplorerHooks.dll')
BACKEND_FILES = (*BACKEND_LIBRARIES, 'Xaml.dll', 'ProgramLog.dll', 'resources.pri', 'TranslucentTB.exe')


class AccentPolicy(ctypes.Structure):
    _fields_ = [('state', ctypes.c_int), ('flags', ctypes.c_int),
                ('color', wintypes.DWORD), ('animation', ctypes.c_int)]


class CompositionData(ctypes.Structure):
    _fields_ = [('attribute', ctypes.c_int), ('data', ctypes.c_void_p),
                ('size', ctypes.c_size_t)]


def accent_policy(mode, color, opacity):
    from PyQt5.QtGui import QColor

    shade = QColor(color)
    if not shade.isValid():
        shade = QColor('#85c6ed')
    alpha = round(255 * max(0, min(100, opacity)) / 100)
    abgr = (alpha << 24) | (shade.blue() << 16) | (shade.green() << 8) | shade.red()
    if mode == 'clear':
        return AccentPolicy(2, 0, 0, 0)
    if mode == 'color':
        return AccentPolicy(2, 0, abgr, 0)
    if mode == 'acrylic':
        return AccentPolicy(4, 0, abgr | 0x01000000 if not alpha else abgr, 0)
    if mode == 'glass':
        return AccentPolicy(3, 0, abgr, 0)
    return AccentPolicy(0, 0, 0, 0)


def backend_ready(directory, files=BACKEND_FILES):
    try:
        return all((directory / name).is_file() and (directory / name).stat().st_size > 0
                   for name in files)
    except OSError:
        return False


def upgrade_installed_backend(payload, directory):
    # Existing installations already have the Windows UI prerequisites.
    if directory.exists():
        if backend_ready(directory) or not backend_ready(directory, BACKEND_LIBRARIES):
            return
    elif not any((directory.with_name(old) / 'TranslucentTB.exe').is_file() for old in PREVIOUS_BACKENDS):
        return
    source = payload / 'backend'
    if not backend_ready(source):
        return
    with TemporaryDirectory(prefix='taskbar-update-',dir=directory.parent) as stage:
        copy = Path(stage) / 'backend'
        copytree(source,copy)
        if not directory.exists():
            try:
                copy.rename(directory)
                return
            except FileExistsError:
                pass  # Another Dock instance finished staging first.
        # The shared-host release installed just the Explorer libraries at
        # this path. Keep loaded DLLs and user settings, fill missing files
        # atomically on Windows and make the standalone EXE available last.
        for file in sorted(copy.rglob('*'), key=lambda p: p.name == 'TranslucentTB.exe'):
            if not file.is_file():
                continue
            target = directory / file.relative_to(copy)
            if not target.exists():
                target.parent.mkdir(parents=True,exist_ok=True)
                try:
                    file.rename(target)
                except FileExistsError:
                    pass


class _TaskbarEvents(QObject):
    changed = pyqtSignal(str)


class TaskbarAppearance:
    def __init__(self, dock, log):
        from PyQt5.QtCore import QTimer, Qt

        self.dock = dock
        self.log = log
        self.events = _TaskbarEvents(dock)
        self.changed = self.events.changed
        self.error = ''
        self._effect = None
        self._pending_effect = None
        self.active = set()
        self.timer = QTimer(dock)
        self.timer.setInterval(2500)
        self.timer.timeout.connect(self.refresh)
        self.text_timer = QTimer(dock)
        self.text_timer.setTimerType(Qt.VeryCoarseTimer)
        self.text_timer.setInterval(2000)
        self.text_timer.timeout.connect(self.sync_text)
        self.backend = None
        self.xaml = None
        self.payload = None
        self.install_process = None
        self._auto_install_attempted = False
        self.closed=False
        from taskbar_text import TaskbarText
        import dock as api
        self.text = TaskbarText(Path(api.CONFIG_DIR)/'taskbar-text-restore.json',log,
            enabled=sys.platform=='win32' and not dock.preview and not os.environ.get('FISHDOCK_TEST_DESKTOP'))
        if dock.preview or os.environ.get('FISHDOCK_TEST_DESKTOP'):
            self.status = '隔离预览中不修改系统任务栏。'
        elif sys.platform == 'win32' and sys.getwindowsversion().build >= 22000:
            self.directory = Path(os.environ['LOCALAPPDATA']) / 'BigFishDock' / 'TaskbarBackend' / BACKEND_VERSION
            payload = Path(getattr(sys, '_MEIPASS', '')) / 'taskbar-payload'
            native_arch = os.environ.get('PROCESSOR_ARCHITEW6432') or os.environ.get('PROCESSOR_ARCHITECTURE')
            if native_arch == 'AMD64' and getattr(sys, 'frozen', False) and backend_ready(payload / 'backend'):
                self.payload = payload
                try:
                    upgrade_installed_backend(payload,self.directory)
                except OSError as error:
                    self.log('任务栏兼容组件暂未更新：'+str(error))
            if not self.load_xaml():
                self.status = ('尚未安装任务栏组件，可从本程序离线安装。' if self.payload else
                               '尚未安装任务栏组件。请使用完整安装包，勾选任务栏效果组件。')
        elif sys.platform != 'win32':
            self.status = '当前 Windows 任务栏需要 XAML 后端，保留系统外观。'
        else:
            self.status = '传统任务栏后端可用，保存后应用。'
            try:
                self.backend = self.bind()
            except (OSError, AttributeError):
                self.status = '当前系统缺少任务栏合成接口。'

    def load_xaml(self):
        if self.xaml is not None:
            return True
        if not backend_ready(self.directory):
            return False
        from taskbar_xaml import XamlTaskbar
        self.xaml = XamlTaskbar(self.dock, self.directory, self.log, self.xaml_completed)
        self.backend = self.xaml
        self.status = 'Windows 11 XAML 后端已就绪。'
        return True

    def install_offline(self, complete):
        if self.closed or self.payload is None or self.install_process is not None:
            return False
        from PyQt5.QtCore import QProcess
        process = QProcess(self.dock)
        self.install_process = process

        def finish(ok):
            if self.install_process is not process:
                return
            self.install_process = None
            process.deleteLater()
            if self.closed:return
            if ok and self.load_xaml():
                self.sync()
                complete(True, self.status)
            else:
                complete(False, '组件安装失败，可重试或使用完整安装包。日志位于 %TEMP%/BigFishDockpro-taskbar-install.log。')

        process.finished.connect(lambda code, status: finish(code == 0 and status == QProcess.NormalExit))
        process.errorOccurred.connect(lambda error: finish(False) if error == QProcess.FailedToStart else None)
        powershell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
        process.start(str(powershell), ['-NoProfile', '-NonInteractive', '-WindowStyle', 'Hidden',
                      '-ExecutionPolicy', 'Bypass', '-File', str(self.payload / 'install_taskbar_frameworks.ps1'),
                      '-BackendDirectory', str(self.directory)])
        return True

    @staticmethod
    def bind():
        user = ctypes.WinDLL('user32', use_last_error=True)
        callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user.EnumWindows.argtypes = [callback, wintypes.LPARAM]
        user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user.SetWindowCompositionAttribute.argtypes = [wintypes.HWND, ctypes.POINTER(CompositionData)]
        user.SetWindowCompositionAttribute.restype = wintypes.BOOL
        user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]

        def windows():
            result = set()

            @callback
            def collect(hwnd, _):
                name = ctypes.create_unicode_buffer(64)
                user.GetClassNameW(hwnd, name, len(name))
                if name.value in ('Shell_TrayWnd', 'Shell_SecondaryTrayWnd'):
                    pid = wintypes.DWORD()
                    user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    result.add((hwnd, pid.value))
                return True

            user.EnumWindows(collect, 0)
            return result

        def apply(hwnd, policy):
            data = CompositionData(19, ctypes.addressof(policy), ctypes.sizeof(policy))
            return bool(user.SetWindowCompositionAttribute(hwnd, ctypes.byref(data)))

        def restore(hwnd):
            apply(hwnd, accent_policy('system', '', 0))
            user.PostMessageW(hwnd, 0x031A, 0, 0)

        return windows, apply, restore

    def set_status(self, message, error=''):
        self.status, self.error = message, error
        signal = getattr(self, 'changed', None)
        if signal is not None:
            signal.emit(message)

    def xaml_completed(self, effect, success, message):
        if effect != effect_key(effect_settings(self.dock.cfg)):
            return
        self._pending_effect = None
        self._effect = effect if success else None
        self.set_status(message, '' if success else message)

    def reconcile_status(self):
        if (self.closed or self.xaml is None or self._pending_effect is not None
                or self.xaml.recovery_pause or self.xaml.rebind or not (self.error or self.xaml.shared)):
            return
        cfg = effect_settings(self.dock.cfg)
        if self.xaml.confirmed(cfg):
            if self.error:
                status = self.xaml.applied_status(cfg, '任务栏组件正在使用当前效果配置。')
                self.xaml_completed(effect_key(cfg), True, status)
        elif self.xaml.shared and not self.error:
            self.xaml_completed(effect_key(cfg), False, '共享任务栏组件已退出或配置已改变，可点击重新应用。')

    def retry(self):
        self._effect = None
        self._pending_effect = None
        return self.sync(force=True)

    def sync(self, force=False):
        if getattr(self, 'closed', False):
            return False
        self.sync_text()
        settings = effect_settings(self.dock.cfg) if self.xaml is not None else self.dock.cfg
        effect = effect_key(settings)
        pending = getattr(self, '_pending_effect', None)
        if not force and (pending == effect or (pending is None and getattr(self, '_effect', None) == effect)):
            return not bool(getattr(self, 'error', ''))
        if self.xaml is not None:
            self._effect = None
            self._pending_effect = effect
            self.set_status('正在应用任务栏效果…')
            self.xaml.sync(force=force, settings=settings)
            return not bool(getattr(self, 'error', ''))
        if self.backend is None:
            needs_backend = self.dock.cfg.get('taskbar_mode', 'system') != 'system' or taskbar_surfaces_requested(self.dock.cfg)
            if not needs_backend:
                self._auto_install_attempted = False
            elif (getattr(self, 'payload', None) and self.install_process is None
                  and (force or not self._auto_install_attempted)):
                self._auto_install_attempted = True
                self.set_status('正在准备任务栏和托盘的离线组件…')
                def installed(ok, message):
                    if not ok:
                        self.set_status(message, message)
                        self.log(message)
                self.install_offline(installed)
            return False
        if self.dock.cfg['taskbar_mode'] == 'system':
            self.restore_native()
            self._effect = effect
            self.set_status('任务栏外观已恢复跟随系统。')
            return True
        accepted = self.refresh(force=True)
        self._effect = effect if accepted else None
        self.timer.start()
        return accepted

    def sync_text(self):
        from taskbar_text import background_mode, reads_wallpaper
        cfg = self.dock.cfg
        auto = cfg.get('taskbar_text_auto', False) and cfg.get('taskbar_mode', 'system') != 'system' and self.text.enabled
        timer = getattr(self, 'text_timer', None)
        wallpaper = None
        track_wallpaper=auto and reads_wallpaper(cfg)
        if track_wallpaper:
            try:
                from background_contrast import wallpaper_color
                wallpaper = wallpaper_color(self.dock)
            except (OSError, ValueError, RuntimeError, AttributeError):
                pass
        if timer is not None:
            if track_wallpaper and not timer.isActive():timer.start()
            elif not track_wallpaper:timer.stop()
        previous = self.text.selection
        self.text.sync(background_mode(cfg, wallpaper, previous=previous))
        if previous != self.text.selection:
            runtime = getattr(getattr(self.dock, 'tray', None), 'runtime', None)
            resources = getattr(runtime, 'resources', None)
            tray = getattr(resources, 'ai_tray', None)
            if tray:tray.sync_taskbar_text()
            strip = getattr(resources, 'strip', None)
            if strip:strip.sync_style()

    def refresh(self, force=False):
        windows, apply, _ = self.backend
        current = windows()
        self.active.intersection_update(current)
        cfg = self.dock.cfg
        policy = accent_policy(cfg['taskbar_mode'], cfg['taskbar_color'], cfg['taskbar_opacity'])
        rejected = False
        for handle in current if force else current - self.active:
            if apply(handle[0], policy):
                self.active.add(handle)
            else:
                rejected = True
        if rejected:
            self._effect = None
            self.set_status('系统未接受部分任务栏效果，可点击重新应用。', '系统未接受部分任务栏效果。')
            if force:
                self.log(self.error)
        elif not current:
            self._effect = None
            self.set_status('正在等待 Windows 任务栏就绪…')
        elif force or self.error or self._effect is None:
            self._effect = effect_key(cfg)
            self.set_status('任务栏效果已应用。')
        return bool(current) and not rejected

    def restore_native(self):
        self.timer.stop()
        if self.backend:
            windows, _, restore = self.backend
            for hwnd, _ in self.active & windows():
                restore(hwnd)
        self.active.clear()

    def suspend_session(self):
        self.text_timer.stop()
        if self.xaml is not None:
            self.xaml.suspend_session()

    def resume_session(self):
        self.sync_text()
        if self.xaml is not None and not self.xaml.recovery_pause and (
                self.dock.cfg['taskbar_mode'] != 'system' or taskbar_surfaces_requested(self.dock.cfg)):
            self.retry()

    def close(self,shutdown=False):
        if getattr(self,'closed',False):return
        self.timer.stop()
        self.text_timer.stop()
        self.closed=True
        process=getattr(self,'install_process',None);self.install_process=None
        if process is not None:
            from PyQt5.QtCore import QProcess
            process.blockSignals(True)
            if process.state()!=QProcess.NotRunning:
                process.terminate()
                if not process.waitForFinished(100 if shutdown else 300):
                    process.kill();process.waitForFinished(100)
            process.deleteLater()
        self.text.close(wait_ms=0 if shutdown else 300)
        if self.xaml is not None:self.xaml.close(shutdown=shutdown)
        else:self.restore_native()
