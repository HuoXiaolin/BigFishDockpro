"""Manage desktop visibility, fullscreen pausing and background services."""
from functools import cached_property
from PyQt5.QtCore import QObject, QTimer, Qt, pyqtSignal
from PyQt5.QtWidgets import QApplication, QDialog
from screen_corners import CornerManager
from platform_services import foreground_fullscreen, fullscreen_window, set_priority
from update_service import UpdateService


class SaveFeedback(QObject):
    failed = pyqtSignal(int)

    def __init__(self, runtime):
        super().__init__(runtime.dock)
        self.runtime = runtime
        self.writer = runtime.api._configuration_store().writer
        self.failed.connect(self.show_failure, Qt.QueuedConnection)
        self.writer.notify = self.failed.emit

    def show_failure(self, generation):
        runtime = self.runtime
        if runtime.closed or self.writer.failed != generation:
            return
        message = '本次调整尚未写入磁盘，请检查数据目录后重新保存。'
        dialog = getattr(runtime.tray, 'settings_dialog', None)
        if dialog and dialog.isVisible():
            dialog.status.setText(message)
        elif not runtime.dock.preview:
            runtime.tray.showMessage('设置保存失败', message, runtime.tray.icon(), 6000)

    def close(self):
        self.writer.notify = None
        if not self.writer.stop():
            self.runtime.api.log('退出时仍有配置未写入。')


class RuntimeController:
    @property
    def clock(self):
        return self.time_window('clock')

    @property
    def calendar(self):
        return self.time_window('calendar')

    def time_window(self, kind):
        if kind not in self.time_windows:
            if kind == 'clock':
                from desktop_clock import DesktopClock as Window
            else:
                from desktop_calendar import DesktopCalendar as Window
            window = self.time_windows[kind] = Window(self)
            from interaction_motion import attach
            from clock_appearance import effective_appearance
            attach(window,lambda:self.dock.cfg,
                   material=lambda:effective_appearance(window.draw_options(),self.dock.cfg)['material'])
        return self.time_windows[kind]

    def sync_time_windows(self, *kinds):
        from resource_options import component_location
        for kind in kinds or ('clock','calendar'):
            window = self.time_windows.get(kind)
            if self.dock.cfg[kind+'_enabled']:
                if window is None and not self.game_active:
                    if component_location(self.dock.cfg,kind) != 'capsule' or self.resources.hosted_component(kind) is not None:
                        window = self.time_window(kind)
                if window is not None:
                    window.sync()
            elif window is not None:
                window.sync()
                window.release_disabled.start()

    @cached_property
    def flash(self):
        from flash_capsule import FlashCapsule
        return FlashCapsule(self)

    @cached_property
    def watermarks(self):
        from desktop_watermark import DesktopWatermarks
        return DesktopWatermarks(self)

    def sync_watermarks(self):
        if 'watermarks' in vars(self) or self.dock.cfg['watermark_enabled']:
            self.watermarks.sync()

    def sync_flash(self):
        if 'flash' in vars(self) or self.dock.cfg['flash_enabled']:
            self.flash.sync()

    @cached_property
    def face_roles(self):
        from face_roles import RoleLibrary
        return RoleLibrary(self.api.CONFIG_DIR)

    @cached_property
    def cursor_styles(self):
        import os
        from cursor_styles import CursorStyles
        from cursor_windows import CursorSystem
        system = CursorSystem(enabled=not (self.dock.preview or os.environ.get('FISHDOCK_TEST_DESKTOP')))
        service = CursorStyles(self.api.CONFIG_DIR, system, preferences=self.dock.cfg, save=self.api.save_config)
        if system.enabled:
            from dock_operation_cursors import DockOperationCursors
            self.operation_cursors = DockOperationCursors(service, QApplication.instance())
        return service

    def migrate_cursor_styles(self):
        if self.closed:
            return
        from cursor_styles import PACK_ERRORS
        try:
            self.cursor_styles.migrate_grokbot()
        except PACK_ERRORS as error:
            self.api.log(f'鼠标方案更新失败：{error}')

    def refresh_face_roles(self, role_id):
        if self.resources.window is not None and self.dock.cfg['resource_face_role']==role_id:
            self.resources.window.update()
        if self.dock.cfg['panel_face_role']==role_id:
            for window in self.panels.windows.values():
                if window.isVisible():
                    window.update()

    def __init__(self, dock, tray, api, from_logon=False, *, startup_ready=None):
        self.dock, self.tray, self.api = dock, tray, api
        self.time_windows = {}
        from component_passthrough import ClickThroughPolicy
        dock.setProperty('clickThroughKey','dock');self.click_policy=ClickThroughPolicy(self)
        from usage_stats import UsageStore
        self.usage=dock.usage=UsageStore(api.CONFIG_DIR,dock,api.log)
        self.closed = False
        self.session_ending=False
        self.save_feedback = SaveFeedback(self) if hasattr(api, '_configuration_store') else None
        self.pawnio = None
        if from_logon:
            from time import monotonic
            self.bridge_start_after = monotonic() + 5
        self.auto_game = False
        self.game_active = False
        self.manual_game = False
        from desktop_panels import DesktopPanels
        self.panels = DesktopPanels(self)
        self.settings_open = False
        self.was_dock_visible = self.dock.cfg['dock_visible']
        self.corners = CornerManager()
        from taskbar_appearance import TaskbarAppearance
        self.taskbar = TaskbarAppearance(dock, api.log)
        from shell_appearance import ShellAppearance
        self.shell_appearance = ShellAppearance(dock, api)
        from desktop_shortcut import DesktopMiddleShortcut
        import os
        self.desktop_shortcut=DesktopMiddleShortcut(dock,disabled=dock.preview or bool(os.environ.get('FISHDOCK_TEST_DESKTOP')))
        self.desktop_shortcut.triggered.connect(lambda:self.panels.toggle_desktop_icons())
        self.updater = UpdateService(self)
        self.fullscreen_timer = QTimer(dock)
        self.fullscreen_timer.setInterval(1500)
        self.fullscreen_timer.timeout.connect(self.check_fullscreen)
        app = QApplication.instance()
        app.aboutToQuit.connect(self.close)
        # Qt fallback closes every top-level window during logout. Our close
        # buttons mean hide/collapse, so session shutdown must save separately.
        app.setFallbackSessionManagementEnabled(False)
        self._session_signals=[]
        for name in ('commitDataRequest','saveStateRequest'):
            signal=getattr(app,name,None)
            if signal is not None:
                callback=self.commit_session if name=='commitDataRequest' else self.checkpoint_session
                signal.connect(callback);self._session_signals.append((signal,callback))
        from screen_layout import DisplayLayout
        from sticky_notes import NotesManager
        self.notes=NotesManager(self)
        self.spectrum = None
        self.daily_picture = None
        self.custom_cards = None
        from resource_capsule import ResourceCapsule
        self.resources=ResourceCapsule(self)
        self.notes.changed.connect(self.resources.components_changed)
        self.layout = DisplayLayout(self)
        from productivity import Productivity
        self.productivity=Productivity(self)
        self._update_source_key=self.updater.source_key()
        from interaction_motion import attach
        attach(self.dock,lambda:self.dock.cfg,material=lambda:self.dock.cfg.get('dock_material'))
        from desktop_idle_fade import DesktopIdleFade
        self.idle_fade=DesktopIdleFade(self)
        self._card_density=dock.cfg.get('card_scale',70)
        self.startup=None
        if startup_ready is None:
            self.apply_settings()
        else:
            from startup_work import StartupWork
            # With multiple event turns, honour an already paused desktop
            # before the first paint rather than hiding it after the last step.
            self.manual_game=bool(dock.cfg['game_mode'])
            self.auto_game=bool(dock.cfg['fullscreen_detection'] and foreground_fullscreen())
            self.game_active=self.manual_game or self.auto_game
            self.panels.blocked=self.game_active
            if self.game_active:dock.hide()
            self.startup=StartupWork(self,self._settings_steps(starting=True),startup_ready)
        self._wallpaper_keys={}
        self.wallpaper_timer=QTimer(self.dock)
        self.wallpaper_timer.setTimerType(Qt.VeryCoarseTimer)
        self.wallpaper_timer.setInterval(5000)
        self.wallpaper_timer.timeout.connect(self.check_wallpaper)
        if not self.dock.preview:self.wallpaper_timer.start()
        from memory_budget import MemoryBudget
        self.memory_budget=MemoryBudget(self)
        from window_layers import ForegroundLayers
        self.foreground_layers=None if dock.preview else ForegroundLayers(dock,self.refresh_layers,self.top_windows)
        self.cleanup_cancelled = None
        if not dock.preview and not os.environ.get('FISHDOCK_TEST_DESKTOP'):
            QTimer.singleShot(0, self.migrate_cursor_styles)
            QTimer.singleShot(60000, self.cleanup_component_versions)
            status=api.config_status()
            if status.get('message'):
                QTimer.singleShot(0,lambda:self.tray.showMessage('配置恢复',status['message'],self.tray.icon(),6000) if not self.closed else None)

    def cleanup_component_versions(self):
        if self.closed or self.session_ending or self.cleanup_cancelled is not None:
            return
        if self.startup or self.ui_busy():
            QTimer.singleShot(15000, self.cleanup_component_versions)
            return
        from threading import Event, Thread
        from component_cleanup import cleanup
        self.cleanup_cancelled = Event()
        Thread(target=cleanup, args=(self.api.CONFIG_DIR, self.cleanup_cancelled, self.api.log),
               name='DockComponentCleanup', daemon=True).start()

    def screens_changed(self, *args):
        self.layout.changed(*args)

    def refresh_corners(self):
        # A fullscreen foreground window may be a browser/video, not a game.
        self.corners.apply(self.dock.cfg['screen_corners'] and not self.dock.cfg['game_mode'],
                           self.dock.cfg['corner_radius'])

    def ui_busy(self):
        return any(isinstance(widget,QDialog) and widget.isVisible() and widget not in self.panels.windows.values()
                   for widget in QApplication.topLevelWidgets()) or bool(QApplication.activePopupWidget())

    def show_settings(self):
        self.tray.show_settings()

    def show_component_switches(self):
        from component_switches import ComponentSwitches
        from ui_style import exec_dialog
        active = QApplication.activeModalWidget()
        if isinstance(active, ComponentSwitches):
            active.showNormal()
            active.raise_()
            active.activateWindow()
            return
        owner = getattr(self.tray, 'settings_dialog', None)
        exec_dialog(ComponentSwitches(self, owner if owner and owner.isVisible() else None))

    def settings_closed(self):
        self.settings_open = False
        self.check_fullscreen()

    def show_batch(self):
        self.tray.importer.show()

    def show_panel(self):
        if not self.dock.cfg['panel_enabled']:
            self.tray.showMessage('桌面面板', '请先在设置中启用桌面收纳面板。', self.tray.icon(), 3000)
            return
        if self.dock.cfg['game_mode']:
            self.set_desktop_paused(False)
        self.panels.reveal()

    def toggle_panels(self):
        if self.panels.shown and self.panels.windows:
            self.panels.toggle()
        else:
            self.show_panel()

    def set_dock_visible(self, visible):
        if self.panels.commit(dock_visible=bool(visible)):
            self.was_dock_visible = bool(visible)
            if visible and not self.game_active: self.tray._show_dock()
            else: self.dock.hide()

    def toggle_dock(self):
        if self.game_active:
            self.set_desktop_paused(False)
            self.auto_game = False
            self.apply_visibility()
            self.set_dock_visible(True)
        else: self.set_dock_visible(not self.dock.isVisible())

    def set_desktop_paused(self, enabled):
        from settings_effects import save_changes
        return save_changes(self.tray, self.api, {'game_mode': bool(enabled)})

    def set_fullscreen_pause(self, enabled):
        from settings_effects import save_changes
        return save_changes(self.tray, self.api, {'fullscreen_detection': bool(enabled)})

    def configure_fullscreen_timer(self):
        if self.dock.cfg['fullscreen_detection']:
            if not self.fullscreen_timer.isActive():self.fullscreen_timer.start()
        else:
            self.fullscreen_timer.stop()
        self.check_fullscreen()

    def check_fullscreen(self):
        self.auto_game = bool(self.dock.cfg['fullscreen_detection'] and
                              not self.settings_open and foreground_fullscreen())
        self.apply_visibility()

    def apply_visibility(self):
        manual = self.dock.cfg['game_mode'] and not self.settings_open
        active = (manual or self.auto_game) and not self.settings_open
        changed=active!=self.game_active;self.game_active=active
        manual_changed=manual!=self.manual_game;self.manual_game=manual
        # Saved intent owns visibility; temporary game/shutdown hides never do.
        self.was_dock_visible=bool(self.dock.cfg['dock_visible'])
        wanted=self.was_dock_visible and not active
        if wanted and not self.dock.isVisible():self.tray._show_dock()
        elif not wanted and self.dock.isVisible():self.dock.hide()
        if changed:
            self.dock.sync_background_polling(refresh=not active)
            self.panels.set_blocked(active);self.notes.sync();self.sync_time_windows();self.sync_flash()
            self.sync_watermarks()
            self.sync_spectrum()
            self.sync_daily_picture()
            self.sync_custom_cards()
            self.resources.sync(fullscreen_transition=not manual_changed)
        elif manual_changed:self.resources.sync()
        self.refresh_corners()

    def floating_layers(self):
        """Visible desktop windows, their own stacking choice and desktop ownership."""
        cfg=self.dock.cfg
        capsule=self.resources.window
        yield self.dock, cfg['layer']=='top', False
        if capsule and capsule.taskbar_slot() is None:
            yield capsule, cfg['resource_layer']=='top', True
        for w in self.panels.windows.values():
            yield w, cfg['panel_layer']=='top', True
        for w in self.notes.windows.values():
            yield w, w.row()['pinned'], True
        for w in self.resources.desktop_cards.values():
            yield w, False, True
        for w in self.time_windows.values():
            yield w, False, True
        if 'flash' in vars(self):
            for w in (self.flash.edge,self.flash.panel,self.flash.toast):
                yield w, True, False
        if 'watermarks' in vars(self):
            for w in self.watermarks.windows.values():
                yield w, cfg['watermark_layer']=='top', True
        yield self.spectrum, cfg['spectrum_layer']=='top', False
        yield self.daily_picture, False, False
        if self.custom_cards:
            for w in self.custom_cards.windows.values():
                yield w, False, False

    def visible_layers(self):
        return ((w,top,owned) for w,top,owned in self.floating_layers()
                if w is not None and w.isWindow() and w.isVisible())

    def top_windows(self):
        from window_layers import effective_top
        return (w for w,top,_ in self.visible_layers() if effective_top(self.dock.cfg,top))

    def refresh_layers(self,revealed=(),*,foreground_changed=True):
        if self.closed:return
        from window_layers import effective_top,native,repair_bottom,repair_top
        layers={int(w.winId()):effective_top(self.dock.cfg,top) for w,top,_ in self.visible_layers()}
        # Another program can show its window without activating it. Repair the
        # order on show/restore as well as on an actual foreground switch.
        targets=({native().GetForegroundWindow(),*revealed}-layers.keys())
        repair_bottom({hwnd for hwnd,top in layers.items() if not top},targets)
        if not foreground_changed:return
        from component_contrast import refresh_visible
        refresh_visible(live_only=True)
        self.shell_appearance.refresh_foreground()
        strip=self.resources.strip
        if strip:strip.placement.shell_changed()
        capsule=self.resources.window
        if capsule and capsule.taskbar_placement:capsule.taskbar_placement.shell_changed()
        if any(layers.values()):
            cover=fullscreen_window()
            for hwnd,top in layers.items():
                if top:repair_top(hwnd,cover)

    def apply_settings(self,changed=None):
        # An interactive save still applies all its changes synchronously.
        for _ in self._settings_steps(changed):
            pass

    def _settings_steps(self,changed=None,*,starting=False):
        from idle_fade_options import POLICY_FIELDS
        if changed is not None:changed=set(changed)
        layers=getattr(self,'foreground_layers',None)
        if layers and (changed is None or any(key.endswith('_layer') or key in ('layer','desktop_layer_mode') for key in changed)):
            layers.overlays.resync.start(0)
        if changed is None or changed & POLICY_FIELDS:
            self.idle_fade.refresh()
        if changed is not None:
            changed -= POLICY_FIELDS
            if not changed:
                quick = self.dock.extras.popup
                if quick and quick.isVisible():quick.refresh()
                return
        if changed is not None and 'desktop_layer_mode' in changed:
            from window_layers import place_desktop
            from component_contrast import refresh_visible
            for window,top,owned in self.visible_layers():
                place_desktop(window,self.dock.cfg,top,shell_owned=owned)
                if getattr(window,'refresh_timer',None) is not None and hasattr(window,'capture_backdrop'):
                    window.refresh_timer.start(100)
                window.update()
            refresh_visible()
            self.click_policy.refresh()
        from settings_effects import DOCK_GLASS
        dock_appearance_changed = changed is None or bool(changed & DOCK_GLASS)
        text_basis_changed = changed is not None and 'adaptive_text_material' in changed
        if dock_appearance_changed or text_basis_changed or any(key.startswith('shell_') for key in changed):
            self.shell_appearance.sync()
        placement_changed=changed is None or 'resource_component_locations' in changed
        policy_keys={'passthrough_mode','component_passthrough','resource_click_through','resource_taskbar_click_through'}
        policy_changed=changed is None or bool(changed&policy_keys)
        if changed is not None and 'motion_enabled' in changed:
            for window in self.panels.windows.values():window.face_tracker.sync_face();window.update()
        if self.updater.source_key()!=getattr(self,'_update_source_key',None):
            self.updater.settings_changed();self._update_source_key=self.updater.source_key()
        if changed is not None and 'motion_enabled' in changed and not self.dock.cfg.get('motion_enabled',True):
            for window in [self.dock,*self.time_windows.values(),*self.panels.windows.values(),*self.notes.windows.values()]:
                controller=getattr(window,'_interaction_motion',None)
                if controller:controller.stop()
        capsule_style=DOCK_GLASS | {'panel_appearance_source','panel_color','panel_theme','panel_material','panel_highlight','panel_opacity','panel_blur','card_design','adaptive_text_material'}
        if changed is None or any(key.startswith('watermark_') for key in changed):
            self.sync_watermarks()
        if starting:
            yield
            # Restore collections while the other animated windows and
            # collectors are still idle. Cold Shell reads run off-thread.
            self.restore_panels()
            yield
        quick = self.dock.extras.popup
        if quick and quick.isVisible():
            quick.refresh()
        app_search = self.dock.extras.app_search
        if app_search and app_search.isVisible():
            if not self.dock.cfg['dock_app_search']:app_search.close()
            elif dock_appearance_changed or text_basis_changed:app_search.refresh_surface()
        if changed is None or any(key.startswith('spectrum_') for key in changed) or changed & {'theme','theme_color','card_scale'}:
            self.sync_spectrum()
        if placement_changed or any(key.startswith('daily_picture_') for key in changed) or changed & (capsule_style|{'card_scale'}):
            self.sync_daily_picture()
        if placement_changed or changed & (capsule_style|{'card_scale','custom_cards','custom_card_content_mode'}):
            self.sync_custom_cards()
        if starting:yield
        if policy_changed or any(key.startswith('resource_') for key in changed) or changed & (capsule_style|{'taskbar_text_mode','motion_enabled','card_snap','spectrum_enabled','custom_cards','calendar_enabled'}):
            if changed and changed <= {'resource_collapsed', 'resource_compact_height', 'resource_compact_width',
                                       'resource_compact_codex_speed', 'resource_clock_format', 'resource_face_scale',
                                       'resource_ball_diameter', 'resource_expand_mode', 'resource_compact_metrics',
                                       'resource_layout', 'resource_fold', 'resource_interval'}:
                self.resources.sync_presentation()
            else:
                self.resources.sync()
        if starting:yield
        if changed is None or any(key.startswith('flash_') for key in changed) or changed & capsule_style:
            self.sync_flash()
        from taskbar_xaml import taskbar_surfaces_requested
        if (changed is None or text_basis_changed or any(key.startswith(('taskbar_', 'shell_notifications_')) for key in changed)
                or (dock_appearance_changed and taskbar_surfaces_requested(self.dock.cfg))):
            self.taskbar.sync()
            if self.resources.strip and changed and changed & {'taskbar_mode','taskbar_color','taskbar_opacity'}:
                self.resources.strip.refresh_surface()
            if self.resources.ai_tray:
                self.resources.ai_tray.sync_taskbar_text()
        if changed is not None:
            if 'desktop_middle_toggle' in changed:self.desktop_shortcut.set_enabled(self.dock.cfg['desktop_middle_toggle'])
            if 'hide_tray' in changed or policy_changed:self.sync_tray_visibility()
            panel_keys={key for key in changed if key.startswith(('panel_','desktop_','merged_','merge_')) and key not in {'desktop_middle_toggle','desktop_layer_mode'}}
            cfg=self.dock.cfg
            if panel_keys or text_basis_changed or changed&{'card_scale','card_sizing','display_layout','card_design'} or (dock_appearance_changed and (cfg['panel_appearance_source']=='app' or cfg['panel_content_mode']=='app')):
                self.panels.apply_settings(refresh_shared=bool(changed-{'panel_enabled','panels_visible'}))
            if placement_changed or text_basis_changed or changed&{'note_content_mode','note_style','note_appearance_source','note_appearance','notes_enabled','notes_visible','sticky_notes','card_scale','card_sizing','card_design'} or (dock_appearance_changed and (cfg['note_content_mode']=='app' or any(row.get('appearance_source')=='app' for row in cfg['sticky_notes']))):
                self.notes.sync()
            if placement_changed or text_basis_changed or any(key.startswith('clock_') for key in changed) or changed&{'card_scale','card_design'} or (dock_appearance_changed and ('app' in (cfg['clock_appearance'].get('source'),cfg['clock_appearance'].get('content_mode')))):
                self.sync_time_windows('clock')
            if placement_changed or text_basis_changed or any(key.startswith('calendar_') for key in changed) or changed&{'card_scale','card_design'} or (dock_appearance_changed and ('app' in (cfg['calendar_appearance'].get('source'),cfg['calendar_appearance'].get('content_mode')))):
                self.sync_time_windows('calendar')
            if changed&{'clock_enabled','calendar_enabled','daily_picture_enabled','notes_enabled','notes_visible','sticky_notes','custom_cards'}:
                self.resources.components_changed()
            if changed&{'clock_appearance','calendar_appearance'}:
                self.resources.countdowns_changed()
            if 'card_scale' in changed:
                self.panels.reposition();self.notes.reposition()
                for window in self.time_windows.values():window.reposition()
                self._card_density=self.dock.cfg['card_scale']
            if changed&{'screen_corners','corner_radius'}:self.refresh_corners()
            if 'fullscreen_detection' in changed:self.configure_fullscreen_timer()
            elif changed & {'game_mode','dock_visible'}:self.apply_visibility()
            if 'startup_priority' in changed:set_priority(self.dock.cfg['startup_priority'])
            if policy_changed or changed&{'card_edge_hide','resource_edge_hide','resource_app_fold','passthrough_alt_unlock'} or 'apps' in cfg['component_passthrough'].values():self.click_policy.refresh()
            return
        if starting:yield
        else:self.restore_panels()
        self.notes.sync()
        self.sync_time_windows()
        density=self.dock.cfg.get('card_scale',70)
        if getattr(self,'_card_density',None)!=density:
            self.panels.reposition();self.notes.reposition()
            for window in self.time_windows.values():window.reposition()
            self._card_density=density
        # check_fullscreen() also applies visibility and refreshes corners.
        self.configure_fullscreen_timer()
        if policy_changed:self.click_policy.refresh()
        set_priority(self.dock.cfg['startup_priority'])

    def restore_panels(self):
        self.desktop_shortcut.set_enabled(self.dock.cfg['desktop_middle_toggle'])
        self.sync_tray_visibility()
        self.panels.apply_settings()

    def sync_tray_visibility(self):
        from component_passthrough import pointer_mode
        self.tray.setVisible(not self.dock.cfg['hide_tray'] or bool(pointer_mode(self.dock.cfg,'dock')))

    def sync_spectrum(self):
        if self.dock.cfg['spectrum_enabled'] and not self.game_active:
            if self.spectrum is None:
                from desktop_spectrum import DesktopSpectrum
                self.spectrum = DesktopSpectrum(self)
            self.spectrum.sync()
        elif self.spectrum is not None:
            self.spectrum.hide()
            self.spectrum.deleteLater()
            self.spectrum = None

    def set_spectrum_options(self, **changes):
        from settings_effects import save_changes
        if {'spectrum_color_mode', 'spectrum_mono_color'} & changes.keys():
            changes.setdefault('spectrum_appearance_source', 'custom')
        return save_changes(self.tray, self.api, changes)

    def sync_daily_picture(self):
        from resource_options import component_location
        cfg=self.dock.cfg
        routed=component_location(cfg,'picture')=='capsule'
        host=self.resources.hosted_component('picture') if routed else None
        visible=cfg['daily_picture_enabled'] and not self.game_active and (not routed or host is not None)
        if self.daily_picture and (not visible or self.daily_picture.parentWidget() is not host):
            self.daily_picture.hide();self.daily_picture.deleteLater();self.daily_picture=None
        if visible:
            if self.daily_picture is None:
                from daily_picture_card import DailyPictureCard
                self.daily_picture=DailyPictureCard(self,host)
                if host:host.layout().addWidget(self.daily_picture)
            self.daily_picture.sync()

    def sync_hosted_component(self,key):
        if key=='notes':self.notes.sync()
        elif key=='picture':self.sync_daily_picture()
        elif key=='custom':self.sync_custom_cards()
        else:self.sync_time_windows(key)

    def wallpaper_targets(self):
        from window_backdrop import component_backdrop
        native_cards=self.custom_cards.windows.values() if self.custom_cards else ()
        cfg=self.dock.cfg
        resource=self.resources.window if component_backdrop(cfg,'resource')=='wallpaper' else None
        glass_windows=(self.daily_picture,resource,*self.resources.desktop_cards.values(),*native_cards)
        glass=[(window,window.glass) for window in glass_windows
               if window is not None and window.isWindow() and window.isVisible()]
        if 'flash' in vars(self) and component_backdrop(cfg,'flash')=='wallpaper':
            glass.extend((window,window.material) for window in (self.flash.edge,self.flash.panel,self.flash.toast)
                         if window is not None and window.isVisible())
        if component_backdrop(cfg,'spectrum')=='wallpaper' and self.spectrum is not None and self.spectrum.isVisible():
            glass.append((self.spectrum,self.spectrum.material))
        panels=self.panels.windows.values() if component_backdrop(cfg,'panel')=='wallpaper' else ()
        windows=(*self.time_windows.values(),*panels,*self.notes.windows.values())
        captures=[window for window in windows if window.isWindow() and window.isVisible()]
        return glass,captures

    def refresh_wallpaper_targets(self,glass,captures):
        for window,material in glass:
            material.clear();window.update()
        for window in captures:
            window.refresh_timer.start()

    def wallpaper_changed(self):
        if self.closed or self.session_ending:return
        from wallpaper_source import invalidate_source
        invalidate_source()
        from component_contrast import refresh_visible
        refresh_visible()
        self.refresh_wallpaper_targets(*self.wallpaper_targets())
        self.dock.extras.sync_clock()

    def check_wallpaper(self):
        if self.closed or self.session_ending or self.dock.preview:return
        from wallpaper_source import wallpaper_key
        from component_contrast import refresh_visible
        refresh_visible()
        glass,captures=self.wallpaper_targets()
        # The main capsule and Dock already check their own wallpaper.
        glass=[(window,material) for window,material in glass
               if window is not self.resources.window and material.uses_wallpaper]
        captures=[window for window in captures if window.backdrop is not None]
        keys={}
        for window in [widget for widget,_ in glass]+captures:
            screen=QApplication.screenAt(window.frameGeometry().center()) or QApplication.primaryScreen()
            if screen is None or screen.name() in keys:continue
            try:keys[screen.name()]=wallpaper_key(window,screen)
            except (OSError,ValueError,RuntimeError,AttributeError):continue
        if any(self._wallpaper_keys.get(screen)!=key for screen,key in keys.items()):
            self.refresh_wallpaper_targets(glass,captures)
        self._wallpaper_keys=keys

    def set_daily_picture_options(self, **changes):
        from settings_effects import save_changes
        if {'daily_picture_material', 'daily_picture_color'} & changes.keys():
            changes.setdefault('daily_picture_appearance_source', 'custom')
        return save_changes(self.tray,self.api,changes)

    def custom_card_manager(self):
        if self.custom_cards is None:
            from custom_cards import CustomCards
            self.custom_cards=CustomCards(self)
        return self.custom_cards

    def sync_custom_cards(self):
        if self.custom_cards or self.dock.cfg['custom_cards']:
            self.custom_card_manager().sync()

    def open_custom_cards(self,page=0):
        from contextlib import nullcontext
        dialog=getattr(self.tray,'settings_dialog',None)
        scope=dialog.suspend_page() if dialog and dialog.isVisible() else nullcontext()
        with scope:self.custom_card_manager().edit(page=page)

    def open_card_sizing(self,kind=None,identity=None,page=0):
        from card_sizing import CardSizingDialog
        from ui_style import exec_dialog
        dialog=CardSizingDialog(self,kind,identity)
        dialog.tabs.setCurrentIndex(page)
        exec_dialog(dialog)

    def checkpoint_session(self,*args):
        if self.closed:return False
        from session_state import save_state
        return save_state(self)

    def set_session_ending(self,ending):
        if self.closed or self.session_ending==bool(ending):return
        self.session_ending=bool(ending)
        from probe_lifecycle import set_ending
        set_ending(ending)
        if ending:
            self.taskbar.suspend_session()
            self.shell_appearance.suspend()
            self.resources.suspend_session()
        else:
            # Windows can cancel shutdown. Recreate demand-driven collectors
            # after the native callback, with the user's existing preferences.
            QTimer.singleShot(0,self.resume_session)

    def start_pawnio(self):
        import os

        if (self.closed or self.session_ending or self.pawnio is not None
                or self.dock.preview or os.environ.get('FISHDOCK_TEST_DESKTOP')):
            return
        from pawnio_auto import AutoInstall
        self.pawnio = AutoInstall(self)
        self.pawnio.start()

    def resume_session(self):
        if self.closed or self.session_ending:return
        from probe_lifecycle import allowed
        if not allowed():
            QTimer.singleShot(250,self.resume_session)
            return
        self.resources.sync()
        self.taskbar.resume_session()
        self.shell_appearance.resume()

    def commit_session(self,*args):
        self.set_session_ending(True)
        return self.checkpoint_session()

    def finish_session(self):
        if self.closed:
            return
        try:
            self.set_session_ending(True)
            self.close()
        finally:
            QApplication.instance().quit()

    def request_exit(self, *, before_quit=None):
        if 'flash' in vars(self) and not self.flash.save_draft(): return False
        if not self.notes.flush() and not self.notes.backup():
            from PyQt5.QtWidgets import QMessageBox
            QMessageBox.warning(None,'便签尚未保存','无法保存便签或恢复备份。请先复制内容或修复数据目录，再退出。')
            return False
        if before_quit is not None:before_quit()
        QApplication.instance().quit()
        return True

    def close(self):
        if self.closed: return
        if self.cleanup_cancelled is not None:
            self.cleanup_cancelled.set()
        if self.startup:self.startup.close()
        if hasattr(self, 'operation_cursors'):
            self.operation_cursors.close()
        self.idle_fade.close()
        self.click_policy.close()
        self.closed = True
        if getattr(self,'component_dialog',None) is not None:
            self.component_dialog.close()
        self.sync_watermarks()
        self.shell_appearance.close()
        self.wallpaper_timer.stop()
        from probe_lifecycle import drain, set_ending
        set_ending(True)
        if self.pawnio is not None:
            self.pawnio.close()
        if hasattr(self,'memory_budget'):self.memory_budget.close()
        shutdown=self.session_ending or QApplication.instance().isSavingSession()
        importer=getattr(self.tray,'importer',None)
        if importer:importer.close()
        self.updater.close(wait_ms=0 if shutdown else 100)
        if self.panels.worker:self.panels.worker.cancelled.set()
        from session_state import save_state
        save_state(self)
        self.resources.close()
        if self.custom_cards:self.custom_cards.close()
        if self.daily_picture is not None:
            self.daily_picture.hide()
            self.daily_picture.deleteLater()
            self.daily_picture=None
        if self.spectrum is not None:
            self.spectrum.hide()
            self.spectrum.deleteLater()
            self.spectrum = None
        if 'flash' in vars(self):self.flash.close()
        self.layout.close()
        for timer in (self.dock.proc_timer,self.dock.geo_timer,self.dock.blur_timer,self.dock.timer,self.dock.folder_timer):timer.stop()
        if hasattr(self,'productivity'):self.productivity.close()
        from wallpaper_source import clear_image_caches
        clear_image_caches()
        self.dock.extras.close()
        self.desktop_shortcut.close()
        self.usage.close()
        for signal,callback in self._session_signals:
            try:signal.disconnect(callback)
            except (TypeError,RuntimeError):pass
        self._session_signals.clear()
        self.notes.close(save=False)
        for window in tuple(self.time_windows.values()):window.dispose(save_geometry=False)
        self.time_windows.clear()
        self.fullscreen_timer.stop()
        if self.foreground_layers:self.foreground_layers.close()
        self.corners.close()
        self.panels.close(save_geometry=False,wait_ms=0 if shutdown else 100)
        self.taskbar.close(shutdown=shutdown)
        if self.save_feedback:
            self.save_feedback.close()
        drain()
