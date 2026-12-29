"""Demand-driven GPU/CPU sampling, Bluetooth sharing, window and settings ownership."""
from collections import deque
from functools import cached_property
from itertools import zip_longest
import time
import threading
from PyQt5.QtCore import QObject,QTimer,pyqtSignal,Qt
from background_worker import BackgroundWorker
from resource_options import (CAPSULE_PAGES,COMPACT_DEVICE,DEVICE_SAMPLE_KEYS,DEVICE_SOURCES,MONITOR_DEVICES,
                              RESOURCE_PAGES,component_available,component_location,resource_page_active)
from resource_status import BATTERY_WARNING_LEVEL


class MonitorJob(BackgroundWorker):
    sample_ready=pyqtSignal(object)
    traffic_reset=pyqtSignal(object,str)
    def __init__(self,keys,seconds,network_device='',traffic_path=None):
        super().__init__()
        self.traffic_path=traffic_path
        self.signature=(frozenset(keys),seconds,network_device)
        self.lock=threading.Lock();self.wake=threading.Event()
        self.reset_pending=False
        self.hardware_pending=False
        self.revision=0

    def reconfigure(self,signature):
        with self.lock:
            if signature != self.signature:
                self.signature = signature
                self.revision += 1
                self.wake.set()

    def requestInterruption(self):
        super().requestInterruption();self.wake.set()

    def reset_traffic(self):
        with self.lock:
            self.reset_pending=True
            self.wake.set()

    def rescan_hardware(self):
        with self.lock:
            self.hardware_pending = True
            self.wake.set()

    def run(self):
        from resource_metrics import Sampler
        reader=None
        try:
            reader=Sampler(set(),self.traffic_path)
            previous_keys=frozenset()
            previous_signature=None
            next_full=next_rank=0.
            while not self.cancelled.is_set():
                with self.lock:
                    self.wake.clear()
                    keys,interval,network_device=self.signature
                    revision=self.revision
                    reset,self.reset_pending=self.reset_pending,False
                    rescan,self.hardware_pending=self.hardware_pending,False
                if reset:
                    from resource_traffic import TrafficLedger
                    try:
                        ledger=reader.traffic or TrafficLedger(self.traffic_path)
                        self.traffic_reset.emit(ledger.reset(),'')
                    except OSError:
                        self.traffic_reset.emit(None,'重置总流量历史失败，原记录已保留。')
                now=time.monotonic()
                if rescan:
                    reader.inventory_due.clear()
                    next_full=now
                if (keys,interval,network_device)!=previous_signature:
                    reader.configure(keys)
                    reader.network_device = network_device
                    next_full=now
                    if 'rank' in keys-previous_keys:next_rank=now
                    previous_keys=keys
                    previous_signature=(keys,interval,network_device)
                rank_due='rank' in keys and now>=next_rank
                warming=rank_due and not reader.ranking.previous
                value=None
                if now>=next_full:
                    value=reader.sample(sample_rank=rank_due)
                    next_full=now+interval
                elif rank_due:
                    value={'time':now,'rank':reader.ranking.sample(now),'rank_only':True}
                if rank_due:
                    next_rank=now+(.30 if warming else 1.0)
                if value is not None and not self.cancelled.is_set():
                    # Ignore a read that finished after the subscription changed.
                    if revision == self.revision:
                        value['_revision'] = revision
                        self.sample_ready.emit(value)
                deadline=min(next_full,next_rank) if 'rank' in keys else next_full
                self.wake.wait(max(0.,deadline-time.monotonic()))
        except (OSError,ValueError,AttributeError):
            if not self.cancelled.is_set():self.sample_ready.emit({'time':time.monotonic(),'error':True})
        finally:
            if reader:reader.close()


def device_reading(sample, metric, device):
    value = sample.get(DEVICE_SAMPLE_KEYS[metric], {}).get(device)
    if value is not None:
        if metric == 'network':
            return value[0]
        if metric == 'network_utilization':
            return value[1]
    return value


class HardwareScan(BackgroundWorker):
    ready = pyqtSignal(object)

    def __init__(self, metrics):
        super().__init__()
        self.metrics = metrics

    def run(self):
        from resource_metrics import scan_devices
        for metric in self.metrics:
            if self.cancelled.is_set():
                break
            devices = scan_devices(metric)
            if not self.cancelled.is_set():
                self.ready.emit({metric: devices})


class ResourceCapsule(QObject):
    traffic_updated=pyqtSignal()
    app_traffic_updated=pyqtSignal()
    ai_data_changed=pyqtSignal()
    hardware_changed=pyqtSignal()

    def __init__(self,runtime):
        super().__init__(runtime.dock)
        self.runtime=runtime;self.window=self.strip=self.job=self.bluetooth=None
        self.peripherals=None
        self.peripheral_editing=False
        self.app_traffic=None
        self.app_traffic_recording = self.cfg.get('resource_app_traffic_auto_start', False)
        self.traffic_reset_pending=False
        self.traffic_reset_error=''
        self.history=None;self.latest={};self.observed={};self.signature=None;self.closed=False
        self.sensors=self.fps=self.screen_fps=None;self.auto_compact=None;self.deck=None;self.ai_tray=None
        self.hardware_peaks=None
        self.runners = {}
        self.hardware = {}
        self.hardware_times = {}
        self.hardware_pending = set()
        self.hardware_job = None
        self.hardware_timer = None
        self.device_readings = {}
        self.runner_totals = {}
        self.monitor_sources = {}
        self.extras=None;self.pomodoro=None;self.agenda=None;self.battery_warned=False
        self.indicators=None
        self.reminder_audio=None
        self.mail=None
        self.calendar_sync=None;self.calendar_checked=False
        self.desktop_cards={}
        self.dependency_prompts=None
        self.options_dialog = None
        self.task_edit_sensor=None

    @property
    def cfg(self):return self.runtime.dock.cfg

    @cached_property
    def weather_location(self):
        from weather_location import WeatherLocation
        return WeatherLocation(self.runtime.api.log)

    @property
    def compact(self):
        return self.cfg['resource_collapsed'] if self.auto_compact is None else self.auto_compact

    @property
    def editing(self):
        return self.runtime.settings_open or self.options_dialog is not None

    def set_options(self,*,_interactive=False,**changes):
        interactive = _interactive or set(changes) <= {'resource_collapsed','resource_layout','resource_card_layouts'}
        if 'resource_collapsed' in changes and bool(changes['resource_collapsed']) != self.compact:
            with self.fold_transition():
                return self._save_options(changes,interactive)
        return self._save_options(changes,interactive)

    def _save_options(self,changes,interactive=False):
        from settings_effects import save_changes
        if 'resource_component_locations' in changes and self.cfg.get('resource_hidden_cards'):
            # A hidden detached card becomes visible again when moved back to
            # the capsule. A later drag to the desktop must create its window.
            locations=changes['resource_component_locations']
            changes['resource_hidden_cards']=[key for key in self.cfg['resource_hidden_cards']
                                              if locations.get(key)=='desktop']
        if 'resource_component_order' in changes:
            changes['resource_component_order']=list(dict.fromkeys([*changes['resource_component_order'],*CAPSULE_PAGES]))
        old=self.auto_compact
        was_folded=self.cfg["resource_collapsed"]
        if 'resource_collapsed' in changes or 'resource_auto_hide' in changes:self.auto_compact=None
        ok=save_changes(self.runtime.tray,self.runtime.api,changes,interactive=interactive)
        if not ok:self.auto_compact=old
        elif old is not None and self.auto_compact is None and was_folded == self.cfg["resource_collapsed"]:
            self.sync_presentation()
        return ok

    def fold_transition(self, *, content_change=False):
        from fold_transition import transition
        w = self.window
        enabled = (self.cfg.get('motion_enabled', True) and not self.runtime.game_active
                   and w and w.press is None and not w.liquid.landing)
        return transition(w, enabled, lambda: w.glass_shape()[2], content_change=content_change,
                          target_rect=None if content_change else lambda: w.target_rect(not self.compact))

    def open(self):
        if self.runtime.game_active:return
        was_expanded = self.window and self.window.isVisible() and not self.compact
        saved = self.set_options(resource_enabled=True,resource_collapsed=False)
        if self.window:
            if not self.window.isVisible():self.window.sync_window()
            self.window.raise_if_top()
            if saved and not was_expanded and self.window.isVisible() and not self.compact:
                from usage_stats import record
                record(self.runtime, 'resource_open')

    def fold(self,compact,automatic=False):
        if automatic:
            if self.compact!=bool(compact):
                with self.fold_transition():
                    self.auto_compact=bool(compact);self.sync_presentation()
            return True
        return self.set_options(resource_collapsed=bool(compact))
    def settings(self,page=None):
        from contextlib import nullcontext
        from resource_settings import ResourceOptions
        from ui_style import exec_dialog
        main = getattr(self.runtime.tray, 'settings_dialog', None)
        scope = main.suspend_page() if main is not None and main.isVisible() else nullcontext()
        with scope:
            previous = self.options_dialog
            options = self.options_dialog = ResourceOptions(self, initial_page=page)
            def inspect_sensors(index):
                self.sync_sensors(self.needs())
            options.tabs.currentChanged.connect(inspect_sensors)
            try:
                if options.tabs.currentIndex() != 0:inspect_sensors(options.tabs.currentIndex())
                exec_dialog(options)
            finally:
                self.options_dialog = previous
                self.sync_sensors(self.needs())

    def detached(self,key):
        return self.desktop_cards.get(key)

    def component_order_at(self, key, before):
        order = [item for item in self.cfg['resource_component_order'] if item != key]
        if before is not None:
            order.insert(order.index(before), key)
        else:
            last = max((i for i,item in enumerate(order) if self.window.page_enabled(item)), default=-1)
            order.insert(last + 1, key)
        return order

    def detach_component_at(self, key, point):
        from card_snap import drop_rect
        from screen_layout import capture, screen_records, valid_record
        if not self.window or not self.window.page_enabled(key):
            return False
        if key=='notes' and not self.runtime.notes.flush():
            return False
        locations = dict(self.cfg['resource_component_locations'], **{key: 'desktop'})
        changes = {'resource_component_locations': locations}
        if key in RESOURCE_PAGES:
            from resource_desktop_card import INITIAL_SIZES
            layouts = dict(self.cfg['resource_card_layouts'])
            saved = valid_record(layouts.get(key))
            size = saved['rect'][2:] if saved else INITIAL_SIZES[key]
            bounds = drop_rect(point, *size)
            if bounds is None:
                return False
            layouts[key] = capture(bounds, screen_records())
            changes['resource_card_layouts'] = layouts
        return self.set_options(**changes)

    def preview_component_at(self, key, point=None):
        window = self.window
        if window and window.isVisible() and component_location(self.cfg,key)=='desktop':
            if point is None:window.clear_tab_drop()
            else:window.preview_tab_drop(key,point,incoming=True)

    def return_component_at(self, key, point, identity=None):
        window = self.window
        if window is None:
            return False
        window.clear_tab_drop()
        if (not window.isVisible() or not window.geometry().contains(point)
                or component_location(self.cfg,key)!='desktop' or not component_available(self.cfg,key)):
            return False
        if key=='notes' and not self.runtime.notes.flush():
            return False
        locations = dict(self.cfg['resource_component_locations'], **{key: 'capsule'})
        changes = {'resource_component_locations': locations}
        slot = window.tab_drop_slot(key, point)
        if slot is not None:
            changes['resource_component_order'] = self.component_order_at(key,slot[0])
        if not self.set_options(**changes):
            return False
        if self.compact:
            self.fold(False)
        if not self.compact and window.page_enabled(key):
            window.select_page(key)
            if key=='custom' and identity:window.view(key).select(identity)
        return True

    def feature_visible(self,key):
        if self.runtime.game_active or not component_available(self.cfg,key):return False
        if component_location(self.cfg,key)=='desktop':return key in self.desktop_cards
        return bool(self.window and self.window.isVisible())

    def sync_desktop_cards(self):
        wanted=[key for key in RESOURCE_PAGES if not self.runtime.game_active and
                component_location(self.cfg,key)=='desktop' and component_available(self.cfg,key)]
        for key in self.desktop_cards.keys()-set(wanted):self.desktop_cards.pop(key).dispose()
        for key in wanted:
            if key not in self.desktop_cards:
                from resource_desktop_card import ResourceDesktopCard
                self.desktop_cards[key]=ResourceDesktopCard(self,key)
            self.desktop_cards[key].sync_window(defer_refresh=True)

    def hosted_component(self,key,identity=None):
        window=self.window
        if not window or self.compact or window.page_key!=key or not window.page_enabled(key):return None
        view=getattr(window,'_'+key+'_view',None)
        if view and view.active and (identity is None or view.selected==identity):return view.host
        return None

    def components_changed(self):
        if self.window and not self.closed:self.window.refresh()

    def open_component(self,key,identity=None):
        from contextlib import nullcontext
        card=self.detached(key)
        if card:
            card.show();card.raise_()
            return
        with self.fold_transition() if self.compact else nullcontext():
            self.open()
            if self.window and self.window.page_enabled(key):
                self.window.select_page(key)
                if identity:self.window.view(key).select(identity)

    def get_pomodoro(self):
        if self.pomodoro is None:
            from resource_pomodoro import Pomodoro
            self.pomodoro=Pomodoro(self)
            self.pomodoro.changed.connect(self.reminders_changed)
            self.pomodoro.sync()
        return self.pomodoro

    def get_agenda(self):
        if self.agenda is None:
            from resource_agenda import Agenda
            self.agenda=Agenda(self)
            self.agenda.changed.connect(self.agenda_changed)
            self.agenda.sync()
        return self.agenda

    def get_calendar_sync(self):
        if self.calendar_sync is None:
            from resource_calendar_sync import CalendarSync
            self.calendar_sync=CalendarSync(self)
            self.calendar_checked=True
            self.calendar_sync.events_changed.connect(self.calendar_changed)
            self.calendar_sync.schedule()
        return self.calendar_sync

    def get_mail(self):
        if self.mail is None:
            from resource_mail import MailInbox
            self.mail=MailInbox(self)
        return self.mail

    def calendar_changed(self):
        if self.agenda:self.agenda.sync()
        else:self.get_agenda()

    def calendar_entries(self):
        events=self.cfg['resource_agenda_events']
        return self.calendar_sync.events_for(events) if self.calendar_sync else events

    def agenda_changed(self):
        self.reminders_changed()
        calendar=self.runtime.time_windows.get('calendar')
        if calendar and calendar.isVisible():calendar.update()

    def countdowns_changed(self):
        self.agenda_changed()
        if self.window and self.compact:
            self.window._compact_cache=self.window._compact_surface=None
            self.window.sync_rotation()
            self.window.update()
        clock=self.runtime.time_windows.get('clock')
        if clock and clock.isVisible():clock.update()

    def reminders_changed(self):
        if self.window:self.window.refresh_reminders()
        for key in ('pomodoro','agenda'):
            card=self.detached(key)
            if card and card.isVisible():card.refresh()

    def peek_reminder(self,notice=None):
        window=self.window
        if (window is None or not window.isVisible() or self.closed
                or self.runtime.session_ending or self.runtime.game_active):return
        edge=getattr(window,'edge_reveal',None)
        if edge and edge.notify(notice):return
        if notice and self.compact:window.present_notice(notice)

    def active_notice(self):
        edge=getattr(self.window,'edge_reveal',None)
        return (edge.notice if edge and edge.notice and edge.peek_until>time.monotonic()
                else getattr(self.window,'compact_notice',None))

    def play_reminder_sound(self,kind):
        quota=getattr(self.deck,'alert','') if kind=='quota' else ''
        badge_kind='alarm_due' if kind=='alarm' else kind
        if kind=='weather':
            current=(self.extras.weather_alert(compact=True) if self.extras and self.cfg['resource_alert_weather'] else None)
            notice=('weather_notice',f'{current[1]} · {current[0]}') if self.compact and current else None
        else:
            notice=(('quota_notice',quota) if quota else
                    next((item for item in self.reminders() if item[0]==badge_kind),None))
        self.peek_reminder(notice)
        if (self.closed or self.runtime.session_ending or not self.cfg['resource_reminder_sound']
                or self.runtime.dock.preview or self.runtime.game_active):return
        if kind=='weather' and not self.cfg['resource_weather_alert_sound']:return
        if self.reminder_audio is None:
            from resource_reminder_audio import ReminderAudio
            self.reminder_audio=ReminderAudio(self)
        self.reminder_audio.play('focus_done' if kind=='alarm' else kind)

    def reminders(self):
        badges=[]
        notice=self.active_notice()
        code=self.mail.current_code() if self.compact and self.mail else None
        if code:badges.append(('mail_code',code.value))
        due=self.agenda.due() if self.agenda else ()
        if due:
            title=due[0]['title']
            if len(due)>1:title+=f' · +{len(due)-1}'
            badges.append(('agenda',title))
        level=self.low_battery()
        if level is not None:badges.append(('battery',f'{level}%'))
        if self.pomodoro:badges.extend(self.pomodoro.badges())
        if self.compact and (weather:=self.weather_alert(compact=True)):
            city,label=weather
            badges.append(('weather_notice',f'{label} · {city}'))
        if self.cfg['resource_alert_almanac']:
            from resource_compact import almanac_badge_lines
            due=next((key for key,(_,value) in almanac_badge_lines(self.cfg).items() if value=='今天'),None)
            if due:badges.append(('almanac',due))
        if notice:
            if notice[0] in ('mail_new','quota_notice'):
                badges.insert(0,notice)
            else:
                # Copying a code or dismissing an alarm also clears its live chip.
                live=next((item for item in badges if item[0]==notice[0]),None)
                if live:
                    badges.remove(live);badges.insert(0,live)
        return tuple(badges)

    def weather_reminders(self, *, compact=False):
        if self.extras and self.cfg['resource_weather'] and self.cfg['resource_alert_weather']:
            current = self.extras.weather_alert(compact=compact)
            forecasts = getattr(self.extras, 'forecast_reminders', {})
            forecast = next(iter(forecasts.values()), None)
            if forecast:
                name = forecast['compact_name'] if compact else forecast['name']
                upcoming = name, forecast['text']
                return (current, upcoming) if current else (upcoming,)
            if current:
                return (current,)
        return ()

    def weather_alert(self, *, compact=False):
        choices = self.weather_reminders(compact=compact)
        if not choices:
            return None
        notice = self.active_notice()
        if notice and notice[0] == 'weather_notice':
            return choices[0]
        pages = getattr(self.window, 'component_pages', {})
        return choices[pages.get('alert_weather', 0) % len(choices)]

    def weather_rotation_labels(self):
        if not getattr(self.extras, 'forecast_reminders', None):
            return ()
        return tuple(f'{label} · {city}' for city,label in self.weather_reminders(compact=True))

    def low_battery(self):
        if self.cfg['resource_alert_battery'] and self.cfg['resource_enabled']:
            level,state=self.latest.get('battery',(None,'unknown'))
            if level is not None and state=='battery' and level<=BATTERY_WARNING_LEVEL:return level
        return None

    def check_battery_alert(self):
        level,state=self.latest.get('battery',(None,'unknown'))
        if not self.cfg['resource_alert_battery'] or state in ('charging','ac','plugged','full') or level is not None and level>17:
            self.battery_warned=False
        low=self.low_battery()
        if low is not None and not self.battery_warned:
            self.battery_warned=True
            if not (self.runtime.dock.preview or self.runtime.game_active):
                tray=self.runtime.tray;tray.showMessage('电脑电量低',f'剩余 {low}%，请接上电源。',tray.icon(),5000)
                self.play_reminder_sound('battery')

    def sync_runners(self):
        available = not (self.closed or self.runtime.session_ending or self.runtime.game_active)
        folded = self.compact and self.window and self.window.isVisible()
        for target, prefix, visible in (('capsule', 'resource_runner_', folded), ('tray', 'resource_tray_runner_', True)):
            runner = self.runners.get(target)
            if available and visible and self.cfg[prefix + 'enabled']:
                if runner is None:
                    from resource_runner import RunningAnimal
                    runner = self.runners[target] = RunningAnimal(self, target)
                runner.configure(self.cfg[prefix + 'animal'], self.cfg[prefix + 'speed'],
                                 self.cfg[prefix + 'metric'], self.cfg[prefix + 'device'])
            elif runner is not None:
                self.runners.pop(target).close()

    def stop_runners(self):
        for runner in self.runners.values():
            runner.close()
        self.runners.clear()

    def discover_hardware(self, *metrics):
        if self.closed or self.runtime.session_ending or self.runtime.dock.preview:
            return
        now = time.monotonic()
        running = self.hardware_job.metrics if self.hardware_job else ()
        self.hardware_pending.update(metric for metric in metrics if metric in DEVICE_SOURCES
                                     and now - self.hardware_times.get(metric, -60) >= 15 and metric not in running)
        if self.hardware_pending and not self.hardware_job:
            self.hardware_job = HardwareScan(self.hardware_pending)
            self.hardware_pending = set()
            self.hardware_job.ready.connect(self.update_hardware, Qt.QueuedConnection)
            self.hardware_job.finished.connect(self.hardware_finished, Qt.QueuedConnection)
            self.hardware_job.start()

    def hardware_topology_changed(self):
        if self.closed or self.runtime.session_ending or not self.hardware_times:
            return
        if self.hardware_timer is None:
            self.hardware_timer = QTimer(self)
            self.hardware_timer.setSingleShot(True)
            self.hardware_timer.timeout.connect(self.rescan_hardware)
        self.hardware_timer.start(250)

    def rescan_hardware(self):
        self.hardware_times.clear()
        sampled = self.signature[0] if self.signature else ()
        devices = set(self.sensors.scopes) if self.sensors else set()
        if self.screen_fps or self.fps and self.fps.display_key:devices.add('display')
        if self.editing:devices.update(self.hardware)
        if self.job and set(DEVICE_SAMPLE_KEYS.values()).intersection(sampled):
            self.job.rescan_hardware()
            devices.difference_update(metric for metric in devices if DEVICE_SAMPLE_KEYS.get(metric) in sampled)
        self.discover_hardware(*devices)

    def update_hardware(self, inventory):
        if self.closed or self.runtime.session_ending:
            return
        now = time.monotonic()
        changed = False
        for metric, devices in inventory.items():
            changed |= self.hardware.get(metric) != devices
            self.hardware[metric] = devices
            self.hardware_times[metric] = now
        if changed:
            self.hardware_changed.emit()
            for runner in self.runners.values():
                if runner.device and runner.metric in inventory:
                    runner.update_reading()

    def hardware_finished(self):
        if self.sender() is self.hardware_job:
            job, self.hardware_job = self.hardware_job, None
            job.deleteLater()
            self.discover_hardware()

    def stop_hardware(self):
        if self.hardware_timer:self.hardware_timer.stop()
        self.hardware_pending.clear()
        if self.hardware_job:
            job, self.hardware_job = self.hardware_job, None
            job.requestInterruption()
            job.deleteLater()

    def hardware_name(self, metric, device):
        if metric == 'network':
            metric = 'network_utilization'
        entry = self.hardware.get(metric, {}).get(device)
        return entry.name if entry else f'已选{DEVICE_SOURCES[metric][1]}（未检测到）'

    def monitor_scope(self, metric):
        if metric in ('disk_read','disk_write'):metric='disk_activity'
        device = self.cfg[MONITOR_DEVICES[metric]]
        if metric=='network' and device=='active':return '最活跃的已连接网卡'
        if device:
            return self.hardware_name(metric, device)
        return '已连接网卡汇总' if metric == 'network' else DEVICE_SOURCES[metric][2]

    def runner_reading(self, metric, device):
        if device:
            return device_reading(self.device_readings, metric, device)
        if metric in DEVICE_SOURCES:
            return self.runner_totals.get(metric)
        return self.latest.get(metric)

    def runner_visibility_changed(self, window):
        if (self.window is window and self.cfg['resource_runner_enabled']
                and not self.closed and not self.runtime.session_ending):
            self.sync_runners()
            self.sync_monitor()

    def needs(self,include_taskbar=True):
        if self.closed:return set()
        desktop=set()
        detailed=self.detached('resources')
        capsule=(self.window and self.window.isVisible() and component_location(self.cfg,'resources')=='capsule')
        if detailed or capsule and not (self.compact and self.cfg['resource_fold']=='ball'):
            from resource_options import METRICS
            desktop={k for k in METRICS if k not in ('traffic','system_status') and self.cfg['resource_'+k]}
            if detailed or not self.compact and self.window.page_key=='resources':
                if 'cpu' in desktop:desktop.add('cpu_cores')
                if self.cfg['resource_system_status']:desktop.add('system_status')
            elif self.compact:
                selected=self.cfg['resource_compact_metrics']
                desktop.intersection_update(selected)
                if self.cfg['resource_system_status']:
                    desktop.update(key for key in COMPACT_DEVICE if key in selected)
            else:desktop.difference_update(('rank','bluetooth'))
        if self.feature_visible('traffic'):desktop.add('traffic')
        if self.window and self.window.isVisible() and self.cfg['resource_alert_battery']:desktop.add('battery')
        if self.indicators:
            if 'brightness' in self.indicators.selected:desktop.add('brightness')
            if 'network_link' in self.indicators.selected:desktop.add('network_links')
        if include_taskbar and self.strip and self.strip.monitoring():desktop.update(self.cfg['resource_task_metrics'])
        custom=getattr(self.runtime,'custom_cards',None)
        if custom:desktop.update(custom.needs())
        desktop.update(runner.metric for runner in self.runners.values())
        return desktop

    def active_keys(self, demand=None):
        return (self.needs() if demand is None else demand) & {'cpu','cpu_cores','gpu','memory','network','rank','traffic','system_status',
                               'battery','connection','volume','microphone','network_links','disk_activity','disk_read','disk_write','network_utilization'}

    def strip_allowed(self):
        return not self.runtime.game_active or (
            self.runtime.auto_game and not self.cfg['game_mode'])

    def make_strip(self):
        if self.strip is None:
            from taskbar_readout import TaskbarReadout
            self.strip=TaskbarReadout(self)
        return self.strip

    def return_from_taskbar(self,point):
        changes={'resource_taskbar':False,'resource_enabled':True}
        if point is not None:
            from screen_layout import screen_records,capture
            from PyQt5.QtCore import QRect
            from PyQt5.QtWidgets import QApplication
            display=QApplication.screenAt(point) or QApplication.primaryScreen()
            area=display.availableGeometry()
            rect=self.window.desktop_rect() if self.window else QRect(0,0,min(680,area.width()),min(220,area.height()))
            rect.moveLeft(max(area.left(),min(point.x()-rect.width()//2,area.right()-rect.width()+1)))
            rect.moveTop(max(area.top(),min(point.y()-15,area.bottom()-rect.height()+1)))
            changes['resource_layout']=capture(list(rect.getRect()),screen_records())
        self.set_options(**changes)

    def sync(self, *, fullscreen_transition=False):
        if self.closed or self.runtime.session_ending:return
        if self.mail or self.cfg['resource_mail']:self.get_mail().sync()
        if self.reminder_audio and (self.runtime.game_active or not self.cfg['resource_reminder_sound']):
            self.reminder_audio.stop()
        elif self.reminder_audio and not (self.cfg['resource_weather'] and self.cfg['resource_weather_alert_sound']):
            self.reminder_audio.discard('weather')
        visible=self.cfg['resource_enabled'] and not self.runtime.game_active
        if not visible:self.auto_compact=None
        if visible:
            if self.window is None:
                from resource_panel import ResourceWindow
                self.window=ResourceWindow(self)
            # display() below refreshes the selected page once all services
            # are configured. Do not render the previous data first.
            self.window.sync_window(defer_refresh=True)
        elif self.window is not None:
            window,self.window=self.window,None;window.dispose()
        self.sync_indicators(visible)
        self.sync_desktop_cards()
        if not self.runtime.game_active and resource_page_active(self.cfg,'weather'):
            if self.extras is None:
                from resource_extras import ResourceExtras
                self.extras=ResourceExtras(self)
            self.extras.sync()
        elif self.extras:self.extras.close();self.extras=None
        strip_allowed=self.strip_allowed()
        preserve_strip=fullscreen_transition and self.strip is not None
        if self.cfg['resource_taskbar'] and (self.cfg['resource_task_metrics'] or self.cfg['resource_task_music']) and strip_allowed:
            fresh=self.strip is None
            strip=self.make_strip()
            if preserve_strip:
                strip.placement.shell_changed()
            else:
                if fresh or getattr(strip.placement,'ratio',None)!=strip.placement.configured_ratio():strip.placement.restore()
                strip.reposition()
            if fresh:strip.sync_style()
        elif self.strip:
            strip,self.strip=self.strip,None;strip.dispose()
        self.sync_runners()
        demand=self.needs()
        want_tray=self.cfg['resource_ai_tray'] and not self.runtime.game_active
        want_music=bool(self.strip and self.strip.music_requested())
        want_ai=self.cfg['resource_ai'] and self.feature_visible('ai') or want_tray
        want_media=self.feature_visible('music') or want_music or bool(getattr(self.runtime,'spectrum',None))
        want_deck=want_ai or want_media
        if want_deck:
            if self.deck is None:
                from resource_deck import DeckBridge
                self.deck=DeckBridge(self)
            self.deck.configure()
        elif self.deck:self.deck.close();self.deck=None
        if want_tray and self.ai_tray is None:
            from resource_ai_tray import AiTray
            self.ai_tray=AiTray(self)
        elif not want_tray and self.ai_tray:self.ai_tray.close();self.ai_tray=None
        elif self.ai_tray:self.ai_tray.refresh()
        self.sync_peripherals()
        self.sync_app_traffic()
        self.check_dependencies(want_media or bool(want_ai and self.cfg['resource_ai_providers']))
        self.sync_collectors(demand)
        self.sync_pomodoro()
        from resource_options import calendar_data_active
        agenda_enabled=calendar_data_active(self.cfg)
        if agenda_enabled and not self.calendar_checked and not self.runtime.dock.preview:
            from pathlib import Path
            from resource_agenda import SYNC_SOURCES
            self.calendar_checked=True
            directory=Path(self.runtime.api.CONFIG_DIR)
            if any((directory/f'resource-calendar-{source}.dat').is_file() for source in SYNC_SOURCES):
                self.get_calendar_sync()
        if self.calendar_sync:self.calendar_sync.schedule()
        if self.agenda:self.agenda.sync()
        elif agenda_enabled and (self.cfg['resource_agenda_events'] or self.calendar_sync and self.calendar_sync.states):
            self.get_agenda()
        self.check_battery_alert()
        self.display(refresh_strip=not preserve_strip)

    def sync_presentation(self, *, page_only=False):
        """Reconcile only consumers whose demand can change with the visible page."""
        if self.closed or self.runtime.session_ending:
            return
        if not self.window or self.runtime.game_active or not self.cfg['resource_enabled']:
            self.sync()
            return
        if not page_only:
            self.window.sync_window(defer_refresh=True)
            self.sync_indicators(True)
            self.sync_runners()
        if self.deck:
            self.deck.configure()
        self.sync_collectors(self.needs())
        self.sync_pomodoro()
        self.check_battery_alert()
        if not page_only:
            self.window.refresh()

    def sync_indicators(self, visible):
        from resource_options import DEVICE_ALERTS
        selected=[key for key in DEVICE_ALERTS if visible and self.compact and self.cfg.get('resource_alert_'+key)]
        watch_touchpad=visible and self.cfg.get('resource_alert_touchpad',False)
        if (selected or watch_touchpad) and self.indicators is None:
            from capsule_indicators import Indicators
            self.indicators=Indicators(self)
        if self.indicators:
            self.indicators.configure(selected,watch_touchpad)
            if not self.cfg['resource_enabled']:
                self.indicators.deleteLater()
                self.indicators=None

    def sync_collectors(self, demand):
        bt_visible='bluetooth' in demand
        use_bt=bt_visible or self.cfg['resource_bt_tray']
        if use_bt and self.bluetooth is None:
            from bluetooth_gauge import BluetoothGauge
            from startup_work import defer
            self.bluetooth=BluetoothGauge(self);self.bluetooth.set_tray(self.cfg['resource_bt_tray'])
            if not defer(self.runtime,'bluetooth',self.bluetooth.refresh):self.bluetooth.refresh()
        elif use_bt:
            self.bluetooth.set_tray(self.cfg['resource_bt_tray'])
        elif self.bluetooth is not None:
            bt,self.bluetooth=self.bluetooth,None;bt.close()
        self.sync_sensors(demand)
        from resource_options import task_device_policy
        screen_fps=(self.strip and self.strip.monitoring() and 'fps' in self.cfg['resource_task_metrics']
                    and task_device_policy(self.cfg,'fps')[0]!='normal')
        if screen_fps:
            if not self.screen_fps:
                from taskbar_screen_fps import ScreenRates
                self.screen_fps=ScreenRates(self)
            self.screen_fps.sync()
        elif self.screen_fps:self.screen_fps.close();self.screen_fps=None
        want_fps='fps' in demand and (not screen_fps or 'fps' in self.needs(include_taskbar=False))
        if want_fps and not self.fps:
            from resource_fps import FrameMonitor
            self.fps=FrameMonitor(self)
        elif want_fps:self.fps.refresh_scope()
        elif not want_fps and self.fps:
            self.fps.close();self.fps=None
        self.sync_monitor(demand)

    def sync_pomodoro(self):
        if self.pomodoro:
            self.pomodoro.sync()
        elif resource_page_active(self.cfg,'pomodoro'):
            from resource_pomodoro import state_path
            choices=self.cfg['resource_compact_metrics']
            if (self.cfg['resource_water_enabled'] or state_path(self.runtime.api.CONFIG_DIR).is_file()
                    or self.window and self.compact and ('pomodoro' in choices or 'water' in choices)):
                self.get_pomodoro()

    def sync_sensors(self,demand):
        from resource_options import SENSOR_UNITS, HOST_FAN_ROLES
        sensors=frozenset(demand & SENSOR_UNITS.keys())
        if 'system_status' in demand or 'brightness' in demand:sensors=sensors|{'brightness'}
        if self.options_dialog and self.options_dialog.tabs.currentIndex()==5:
            sensors=sensors.union(HOST_FAN_ROLES,('gpu_fan','board_temp'))
        if self.task_edit_sensor:sensors=sensors|{self.task_edit_sensor}
        if self.sensors:
            if not sensors:self.sensors.close();self.sensors=None
            else:self.sensors.reconfigure(sensors)
        if sensors and not self.sensors:
            from resource_probes import SensorRead
            self.sensors=SensorRead(self,sensors)

    def check_dependencies(self,deck_needed):
        if self.runtime.dock.preview:return
        cfg=self.cfg
        taskbar=cfg['resource_taskbar'] and self.strip_allowed()
        dotnet=deck_needed or taskbar and cfg['resource_task_music']
        if self.dependency_prompts is None and dotnet:
            from dependency_prompts import DependencyPrompts
            self.dependency_prompts=DependencyPrompts(self.runtime)
        if self.dependency_prompts:self.dependency_prompts.request(dotnet)

    def sync_monitor(self, demand=None):
        keys=self.active_keys(demand)
        sources = {metric: self.cfg[key] for metric, key in MONITOR_DEVICES.items() if self.cfg[key]}
        changed = {key for key in MONITOR_DEVICES if self.monitor_sources.get(key) != sources.get(key)}
        self.monitor_sources = sources
        for key in changed:
            self.latest.pop(key, None)
            self.observed.pop(key, None)
        if 'network' in changed:
            self.latest.pop('connection', None)
            if self.latest.get('system_status'):
                self.latest['system_status'].pop('connection', None)
        if changed and self.history is not None:
            for row in self.history:
                for key in changed:
                    row.pop(key, None)
        keys.update(DEVICE_SAMPLE_KEYS[key] for key in sources if key in keys and sources[key]!='active')
        if self.strip and self.strip.monitoring():
            from resource_options import TASK_DEVICE_TYPES, task_device_policy
            for metric in self.cfg['resource_task_metrics']:
                if metric in TASK_DEVICE_TYPES and metric in DEVICE_SAMPLE_KEYS and task_device_policy(self.cfg,metric)[0]!='normal':
                    keys.add(DEVICE_SAMPLE_KEYS[metric])
        keys.update(DEVICE_SAMPLE_KEYS[runner.metric] for runner in self.runners.values() if runner.device)
        interval=max(self.cfg['resource_interval'],2 if self.compact and not self.detached('resources') else 1)
        network_device = sources.get('network', '') if keys.intersection(('system_status','connection')) or sources.get('network')=='active' else ''
        signature=(frozenset(keys),interval,network_device) if keys else None
        if signature==self.signature:return
        self.signature=signature
        now=time.monotonic()
        # A quick fold can retain the last recent value for an enabled desktop metric.
        keep=set(keys)
        if self.window and self.window.isVisible():
            keep.update(k for k in self.latest if self.cfg.get('resource_'+('cpu' if k=='cpu_cores' else k)) and
                        now-self.observed.get(k,float('-inf'))<=max(4,2*interval+1))
        self.latest={k:v for k,v in self.latest.items() if k in keep and
                     now-self.observed.get(k,float('-inf'))<=max(4,2*interval+1)}
        if signature is None:self.history=None
        elif self.history is None:self.history=deque(maxlen=65)
        else:self.history=deque(({k:v for k,v in row.items() if k=='time' or k in keys} for row in self.history),maxlen=65)
        self.observed={k:v for k,v in self.observed.items() if k in self.latest}
        self.device_readings={key:value for key,value in self.device_readings.items() if key in keys}
        self.runner_totals={key:value for key,value in self.runner_totals.items() if key in keys and key in self.observed}
        for runner in self.runners.values():
            runner.update_reading()
        if self.job and signature and not self.job.cancelled.is_set():self.job.reconfigure(signature)
        elif self.job:self.job.requestInterruption()
        else:self.start_job()

    def start_job(self):
        if self.closed or self.runtime.session_ending or not self.signature or self.runtime.dock.preview or self.job:return
        from startup_work import defer
        if defer(self.runtime,'monitor',self.start_job):return
        from pathlib import Path
        self.job=MonitorJob(*self.signature,traffic_path=Path(self.runtime.api.CONFIG_DIR)/'network-traffic.json')
        self.job.sample_ready.connect(self.receive,Qt.QueuedConnection)
        self.job.traffic_reset.connect(self.traffic_reset_finished,Qt.QueuedConnection)
        self.job.finished.connect(self.job_finished,Qt.QueuedConnection);self.job.start()

    def job_finished(self):
        job=self.sender()
        if job is not self.job:return
        self.job=None;job.deleteLater()
        if self.traffic_reset_pending:
            self.traffic_reset_finished(None,'重置被采集器停止打断，请重试。')
        if job.cancelled.is_set():self.start_job()

    def receive(self,data):
        if self.sender() is not self.job or not self.job or self.job.cancelled.is_set():return
        if data.get('_revision', 0) == getattr(self.job, 'revision', 0):
            self.accept_sample(data)

    def accept_sample(self,data):
        if not self.signature or self.history is None:return
        keys,interval,network_device=self.signature
        now=data['time']
        if data.get('rank_only'):
            if 'rank' in keys and data.get('rank') is not None:
                self.latest['rank']=data['rank']
                self.observed['rank']=now
                if self.window and self.window.dashboard is not None and self.window.page_key=='resources' and not self.compact:
                    self.window.show_ranking()
                card=self.detached('resources')
                if card and card.dashboard is not None:card.show_ranking()
            return
        traffic_before=self.latest.get('traffic')
        self.update_hardware(data.get('hardware_inventory', {}))
        self.device_readings={key:data.get(key,{}) for key in DEVICE_SAMPLE_KEYS.values() if key in keys}
        self.runner_totals={key:data.get(key) for key in keys & DEVICE_SOURCES.keys()}
        record = {}
        for key in keys:
            if key in self.device_readings:continue
            if key=='traffic' and self.traffic_reset_pending:continue
            if key in ('connection','system_status') and data.get('connection_device', network_device) != network_device:continue
            device = self.monitor_sources.get(key)
            value = device_reading(self.device_readings, key, device) if device and device!='active' else data.get(key)
            if self.indicators and key=='network_links':
                self.indicators.observe('network_link',value)
            if value is not None and (key!='cpu_cores' or value):
                self.latest[key]=value;self.observed[key]=now
                if key in ('cpu','memory','network','gpu'):record[key] = value
            elif device or now-self.observed.get(key,float('-inf'))>max(4,2*interval+1):
                self.latest.pop(key,None)
        if 'battery' in keys:self.check_battery_alert()
        for runner in self.runners.values():
            if runner.metric in keys:
                runner.update_reading()

        while self.history and now-self.history[0]['time']>60:self.history.popleft()
        self.history.append(dict(record,time=now))
        self.display(pages=('resources','traffic') if 'traffic' in keys else ('resources',))
        if self.latest.get('traffic')!=traffic_before:self.traffic_updated.emit()

    def set_app_traffic_recording(self, enabled):
        if self.closed or self.runtime.session_ending or self.app_traffic_recording == enabled:
            return
        self.app_traffic_recording = enabled
        self.sync_app_traffic()
        self.app_traffic_updated.emit()

    def sync_app_traffic(self):
        if self.app_traffic_recording and self.cfg['resource_traffic'] and not self.runtime.game_active:
            self.get_app_traffic().configure(True)
        elif self.app_traffic:
            self.app_traffic.configure(False)

    def app_traffic_path(self):
        from pathlib import Path
        return Path(self.runtime.api.CONFIG_DIR)/'app-network-traffic.sqlite3'

    def get_app_traffic(self):
        if self.app_traffic is None:
            from resource_app_traffic import AppTrafficMonitor
            self.app_traffic=AppTrafficMonitor(self,self.app_traffic_path())
        return self.app_traffic

    def app_traffic_snapshot(self,period='day'):
        if self.app_traffic:
            return self.app_traffic.snapshot(period)
        data=dict(live=[],history=[],status='',error='')
        if period and (path:=self.app_traffic_path()).is_file():
            from resource_app_traffic import AppTrafficHistory
            ledger=AppTrafficHistory(path)
            try:
                data.update(history=ledger.history(period),error=ledger.error)
            finally:
                ledger.close()
        return data

    def reset_traffic(self,apps):
        if apps:
            if self.app_traffic:
                return self.app_traffic.reset()
            path=self.app_traffic_path()
            if not path.exists():return True
            from resource_app_traffic import AppTrafficHistory
            ledger=AppTrafficHistory(path)
            try:
                ok=ledger.reset()
            finally:
                ledger.close()
            self.app_traffic_updated.emit()
            return ok
        if self.traffic_reset_pending:return False
        self.traffic_reset_error=''
        if self.job:
            if self.job.cancelled.is_set():
                self.traffic_reset_error='采集正在停止，请稍后重试。'
                return False
            self.traffic_reset_pending=True
            self.job.reset_traffic()
            return True
        from pathlib import Path
        from resource_traffic import TrafficLedger
        try:
            snapshot=TrafficLedger(Path(self.runtime.api.CONFIG_DIR)/'network-traffic.json').reset()
        except OSError:
            self.traffic_reset_finished(None,'重置总流量历史失败，原记录已保留。')
            return False
        self.traffic_reset_finished(snapshot,'')
        return True

    def traffic_reset_finished(self,snapshot,error):
        self.traffic_reset_pending=False
        self.traffic_reset_error=error
        if snapshot is not None:
            self.latest['traffic']=snapshot
            self.observed['traffic']=time.monotonic()
        self.traffic_updated.emit()

    def sync_peripherals(self):
        profiles=self.cfg.get('resource_peripheral_profiles',[])
        desktop=not self.runtime.game_active and (self.window and self.window.isVisible() or self.detached('resources'))
        enabled=(profiles and (desktop or self.cfg['resource_bt_tray']) and
                 not self.peripheral_editing and not self.runtime.dock.preview)
        if self.peripherals and (not enabled or self.peripherals.profiles!=profiles):
            monitor,self.peripherals=self.peripherals,None
            monitor.close()
            self.batteries_changed()
        if enabled and self.peripherals is None:
            from resource_peripheral_monitor import PeripheralMonitor
            self.peripherals=PeripheralMonitor(self,profiles)
            self.batteries_changed()

    def battery_rows(self,tray=False):
        from bluetooth_gauge import HUES
        from resource_peripherals import format_reading
        bluetooth=self.bluetooth.rows if self.bluetooth and (tray or self.cfg['resource_bluetooth']) else ()
        peripherals=self.peripherals.rows if self.peripherals else ()
        occupied={row['ink'] for row in bluetooth}
        colors=[ink for ink in HUES if ink not in occupied] or HUES
        wireless=(dict(row,source='2.4g',display_value=format_reading(row),ink=colors[i%len(colors)])
                  for i,row in enumerate(peripherals))
        connected=(dict(row,source='bluetooth',display_value=f"{row['level']}%" if row['level'] is not None else '未报告')
                   for row in bluetooth)
        return [row for pair in zip_longest(connected,wireless) for row in pair if row is not None]

    def battery_status(self,tray=False, *, separator=' · '):
        bt=self.bluetooth if tray or self.cfg['resource_bluetooth'] else None
        statuses=[reader.status for reader in (bt,self.peripherals) if reader and reader.status]
        return separator.join(statuses) or '暂无外设电量'

    def refresh_batteries(self):
        from startup_work import defer
        for name,reader in (('bluetooth',self.bluetooth),('peripherals',self.peripherals)):
            if reader:
                defer(self.runtime,name,reader.refresh,immediate=True)
                reader.refresh()

    def batteries_changed(self):
        if self.closed:return
        if self.bluetooth:self.bluetooth.paint_tray()
        if self.window:
            if self.compact and self.cfg['resource_fold']!='ball':
                if 'bluetooth' in self.cfg['resource_compact_metrics']:
                    self.window.refresh()
            elif self.window.page_key=='resources' and not self.compact:
                self.window.refresh_battery_rows()
        card=self.desktop_cards.get('resources')
        if card:card.refresh_battery_rows()

    def display(self, *, refresh_strip=True, pages=None):
        if self.closed:
            return
        if self.window and (pages is None or self.compact or self.window.page_key in pages):
            self.window.refresh()
        for key,card in tuple(self.desktop_cards.items()):
            if pages is None or key in pages:
                card.refresh()
        if self.strip and refresh_strip:
            self.strip.refresh()
        custom=getattr(self.runtime,'custom_cards',None)
        if custom and (pages is None or 'resources' in pages):
            custom.redraw(metrics_only=True)

    def data_changed(self, key):
        self.display(pages=(key,), refresh_strip=key=='resources' or
                     (key=='music' and bool(self.strip and self.strip.music_requested())))

    def reposition(self):
        if self.window:
            self.window.sync_taskbar();self.window.reposition()
        for card in self.desktop_cards.values():card.reposition()
        if self.strip:self.strip.placement.restore();self.strip.reposition()
    def suspend_session(self):
        """Release collectors early; settings and desktop geometry remain intact."""
        if self.screen_fps:self.screen_fps.close();self.screen_fps=None
        if self.indicators:self.indicators.configure(())
        self.signature=None
        if self.job:
            job,self.job=self.job,None
            job.requestInterruption();job.deleteLater()
        self.stop_runners()
        self.stop_hardware()
        if self.mail:self.mail.close()
        for key in ('sensors','bluetooth','peripherals','app_traffic','fps','deck'):
            reader=getattr(self,key)
            setattr(self,key,None)
            if reader:reader.close()
        if self.reminder_audio:self.reminder_audio.stop()

    def close(self):
        if self.indicators:self.indicators.configure(())
        self.closed=True;self.signature=None;self.history=None;self.latest.clear();self.observed.clear()
        self.stop_runners()
        self.stop_hardware()
        if self.mail:self.mail.close()
        if self.reminder_audio:self.reminder_audio.stop()
        if self.pomodoro:self.pomodoro.timer.stop()
        if self.agenda:self.agenda.timer.stop()
        if self.calendar_sync:self.calendar_sync.close()
        if self.dependency_prompts:self.dependency_prompts.close()
        if self.job:
            self.job.requestInterruption();self.job.deleteLater();self.job=None
        if self.bluetooth:self.bluetooth.close();self.bluetooth=None
        if self.peripherals:self.peripherals.close();self.peripherals=None
        if self.app_traffic:self.app_traffic.close();self.app_traffic=None
        if self.sensors:self.sensors.close();self.sensors=None
        if self.fps:self.fps.close();self.fps=None
        if self.screen_fps:self.screen_fps.close();self.screen_fps=None
        if self.window:self.window.dispose();self.window=None
        for card in self.desktop_cards.values():card.dispose()
        self.desktop_cards.clear()
        if self.strip:self.strip.dispose();self.strip=None
        if self.deck:self.deck.close();self.deck=None
        if self.ai_tray:self.ai_tray.close();self.ai_tray=None
        if self.extras:self.extras.close();self.extras=None
