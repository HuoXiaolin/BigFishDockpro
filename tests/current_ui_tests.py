"""Current UI runtime regression using synthetic data on a private Windows desktop."""
import copy,json,os,tempfile,time,traceback
from pathlib import Path
from unittest.mock import patch


def run(output):
    output=Path(output).resolve();output.mkdir(parents=True,exist_ok=True)
    import faulthandler,gc
    collect_automatically=gc.isenabled();gc.disable()
    # Hundreds of temporary Qt fixtures are released explicitly by shutdown_ui.
    # Do not let cyclic GC destroy native widget trees inside another Qt callback.
    fault_log=open(output/'native-fault.log','w')
    faulthandler.enable(file=fault_log,all_threads=True)
    checks=[];runtime=app=tray=None;root=None;result=None
    try:
        from run_isolated_test import assert_isolated
        desktop=assert_isolated()
        import dock as api
        from PyQt5.QtCore import Qt,QPoint,QPointF,QEvent,QTimer
        from PyQt5.QtGui import QMouseEvent
        from PyQt5.QtWidgets import QApplication,QMessageBox,QPushButton
        from ui_style import apply_theme,shutdown_ui
        from desktop_panel_tests import wait_for
        from desktop_catalog import CATEGORIES
        from runtime_controller import RuntimeController
        from glass_panel import category_color,_category_icon
        app=QApplication.instance() or QApplication([]);app.setQuitOnLastWindowClosed(False);apply_theme(app,True)
        root=tempfile.TemporaryDirectory(prefix='fishdock-current-ui-')
        api.CONFIG_DIR=root.name;api.CONFIG_PATH=str(Path(root.name)/'config.json');api.LOG_PATH=str(Path(root.name)/'dock.log')
        api.RUN_KEY=r'Software\BigFishDockpro_Test_'+desktop
        cfg=api.normalize_features(copy.deepcopy(api.DEFAULT_CONFIG))
        cfg.update(items=[],card_scale=100,settings_size='small',glass=False,running_dots=False,hide_tray=True,
                   theme='light',panel_theme='light',panel_enabled=True,panels_visible=True,desktop_auto_sort=False,
                   desktop_icon_mode='both',panel_auto_hide=False,panel_locked=False,screen_corners=False,check_updates_on_start=False,
                   merged_panels=True,merged_active='apps',merged_geometry=[70,90,640,330],merged_compact=False,
                   desktop_panels=[{'id':key,'name':name,'merged':True,'enabled':True,'compact':False,'geometry':[70,90,640,330]} for key,name in CATEGORIES])
        assert api.save_config(cfg)
        dock=api.Dock(cfg,preview=True);tray=api.DockTray(dock);dock.tray=tray
        from batch_import import BatchImporter
        tray.importer=BatchImporter(dock,tray,api.save_config)
        runtime=tray.runtime=RuntimeController(dock,tray,api)
        assert set(runtime.panels.windows)=={'apps'}
        assert set(cfg['display_layout']['panels'])=={key for key,_ in CATEGORIES}
        if os.environ.get('BIGFISH_TEST_RANK_MEMORY')=='1':
            from rank_memory_probe import measure
            (output/'rank-memory.json').write_text(json.dumps(measure(runtime,app),indent=2),encoding='utf-8')
        from corner_stacking_tests import run as run_corner_stacking
        run_corner_stacking(app, output, checks)
        from startup_tests import early_logon
        early_logon(root.name,checks)
        from menu_corner_tests import check_tray_rows
        check_tray_rows(runtime,app,output,checks)
        from desktop_shortcut_tests import run as run_desktop_shortcut
        run_desktop_shortcut(app,api,runtime,root.name,checks)
        from update_source_tests import run as run_update_sources
        run_update_sources(api,runtime,output,checks)
        from compact_face_art_tests import run as check_compact_art
        check_compact_art(output,checks)
        from usage_stats_tests import run as run_usage_stats
        run_usage_stats(api,runtime,root.name,output,checks)
        from shell_appearance_tests import run as run_shell_appearance
        run_shell_appearance(api,runtime,root.name,app,output,checks)
        from desktop_underlay_tests import run as check_underlay
        check_underlay(runtime,output,checks)
        from desktop_responsiveness_tests import run as check_responsiveness
        check_responsiveness(runtime,app,output,checks)
        from watermark_tests import run as check_watermark
        check_watermark(api,runtime,app,checks)
        from material_tests import check_edge_optics, check_zero_crystal
        check_edge_optics(checks)
        from glass_motion_tests import check_dock_motion, check_glass_feedback
        check_dock_motion(api, checks)
        check_glass_feedback(checks)
        from weather_warning_tests import run as check_weather_warnings
        check_weather_warnings(api,runtime,app,output,checks)
        check_zero_crystal(api,runtime,output,checks)
        from component_navigation_tests import run as check_component_navigation
        check_component_navigation(runtime,app,output,checks)
        app.processEvents();runtime.panels.sync_windows();app.processEvents()
        checks.append('private Windows desktop: '+desktop+'; temporary configuration and synthetic entries only')
        # Sample this test process before/after enabling one clock; this is not a power measurement.
        import ctypes
        from ctypes import wintypes
        class MemoryCounters(ctypes.Structure):
            _fields_=[('cb',wintypes.DWORD),('PageFaultCount',wintypes.DWORD)]+[(name,ctypes.c_size_t) for name in ('PeakWorkingSetSize','WorkingSetSize','QuotaPeakPagedPoolUsage','QuotaPagedPoolUsage','QuotaPeakNonPagedPoolUsage','QuotaNonPagedPoolUsage','PagefileUsage','PeakPagefileUsage','PrivateUsage')]
        def memory():
            data=MemoryCounters();data.cb=ctypes.sizeof(data)
            kernel=ctypes.windll.kernel32;kernel.GetCurrentProcess.restype=wintypes.HANDLE
            get_info=ctypes.windll.psapi.GetProcessMemoryInfo;get_info.argtypes=[wintypes.HANDLE,ctypes.c_void_p,wintypes.DWORD];get_info.restype=wintypes.BOOL
            if not get_info(kernel.GetCurrentProcess(),ctypes.byref(data),data.cb):return None
            return {'working_set':data.WorkingSetSize,'private_bytes':data.PrivateUsage}
        before=memory();clock=runtime.clock
        assert not clock.isVisible() and not clock.tick.isActive()
        clock.set_enabled(True);app.processEvents();assert clock.isVisible() and clock.tick.isActive()
        assert 0<clock.tick.remainingTime()<=60000
        clock.grab().save(str(output/'desktop-clock-digital.png'))
        clock.set_style('analog');app.processEvents();clock.grab().save(str(output/'desktop-clock-analog.png'))
        # Moving the first visible clock is a user action after Windows settles the work area.
        wait_for(app, lambda: not (runtime.layout.pending or runtime.layout.applying))
        clock.move(clock.x()-12,clock.y()+10);clock.resize(260,170);clock.save_geometry()
        assert cfg['clock_layout'], 'Clock geometry was not persisted after the desktop settled'
        assert api.load_config()['clock_style']=='analog', 'Saved analog clock style was not restored'
        after=memory()
        if before and after:(output/'clock-memory-sample.json').write_text(json.dumps({'scope':'one isolated UI process, immediate before and after opening one clock; preview mode, not steady state','before':before,'after':after,'delta':{key:after[key]-before[key] for key in before}},indent=2),encoding='utf-8')
        from desktop_clock import ClockOptions,format_clock_time
        import datetime
        assert format_clock_time(datetime.datetime(2026,10,27,0,5),'12')==('12:05','上午')
        assert format_clock_time(datetime.datetime(2026,10,27,12,5),'12')==('12:05','下午')
        assert format_clock_time(datetime.datetime(2026,10,27,15,5),'24')==('15:05','')
        original_style=cfg['clock_style'];original_appearance=copy.deepcopy(cfg['clock_appearance'])
        for style in ('digital','analog','stacked'):
            cfg['clock_style']=style
            for hour_format in ('12','24'):
                cfg['clock_appearance']['hour_format']=hour_format;clock.update();app.processEvents()
                clock.grab().save(str(output/('clock-format-'+style+'-'+hour_format+'.png')))
        cfg['clock_style']=original_style;cfg['clock_appearance']=original_appearance
        checks.append('clock format: midnight and noon labels verified, 24-hour has no period; all three styles rendered in both formats')
        from taskbar_text_tests import run as check_taskbar_text
        check_taskbar_text(output,checks)
        # With a transparent card, backdrop differences must appear inside glass glyphs only.
        from desktop_clock import draw_clock
        from PyQt5.QtCore import QRectF
        from PyQt5.QtGui import QImage,QPixmap,QPainter,QColor
        optical=dict(cfg['clock_appearance'],material='clear',opacity=0,highlight=0,show_date=False,text_effect='glass',
                     text_color='#ffffff',_now=datetime.datetime(2026,11,10,13,14,15))
        red=QPixmap(260,170);red.fill(QColor('#cc3355'));blue=QPixmap(260,170);blue.fill(QColor('#3377cc'))
        def render_clock(backdrop,effect):
            image=QImage(260,170,QImage.Format_ARGB32_Premultiplied);image.fill(Qt.transparent)
            painter=QPainter(image);draw_clock(painter,QRectF(0,0,260,170),dock,dict(optical,text_effect=effect,auto_contrast=False),'digital',backdrop);painter.end();return image
        red_image=render_clock(red,'glass');blue_image=render_clock(blue,'glass')
        differences=[(x,y) for y in range(170) for x in range(260) if red_image.pixel(x,y)!=blue_image.pixel(x,y)]
        assert len(differences)>100 and all(red_image.pixelColor(x,y).alpha()>0 for x,y in differences)
        assert red_image.pixelColor(2,2).alpha()==0 and blue_image.pixelColor(2,2).alpha()==0
        clear_red=render_clock(red,'clear');clear_blue=render_clock(blue,'clear')
        assert clear_red==clear_blue
        red_image.save(str(output/'clock-glass-text-synthetic.png'))
        checks.append('glass lettering: synthetic background is sampled inside glyphs only, transparent card stays transparent; manual clear lettering ignores backdrop when auto contrast is disabled')
        from desktop_clock import contrast_ink
        assert contrast_ink(QColor('#00aa36'),QColor('#2477d7'))!=QColor('#00aa36')
        assert contrast_ink(QColor('#ffffff'),QColor('#14273e'))==QColor('#ffffff')
        # Render against representative wallpapers, including the reported green-on-blue combination.
        for name,bg,foreground in [('blue-green','#2477d7','#00aa36'),('white','#f5f7f9',''),('dark','#14273e','')]:
            backdrop=QPixmap(354,195);backdrop.fill(QColor(bg));image=QImage(354,195,QImage.Format_ARGB32_Premultiplied);image.fill(QColor(bg))
            test_options=dict(optical,text_color=foreground,show_date=True,theme='dark' if name=='dark' else 'light')
            painter=QPainter(image);draw_clock(painter,QRectF(0,0,354,195),dock,test_options,'analog',backdrop);painter.end()
            image.save(str(output/('clock-contrast-'+name+'.png')))
        # Automatic contrast falls back to the system palette when capture is unavailable.
        fallback_options=dict(optical,source='custom',text_color='#ffffff',show_date=True,theme='auto',material='clear')
        for system_light,bg,filename in [(False,'#2477d7','clock-transparent-white-no-capture.png'),
                                         (True,'#e6edf5','clock-transparent-dark-no-capture.png')]:
            fallback=QImage(354,195,QImage.Format_ARGB32_Premultiplied);fallback.fill(QColor(bg))
            with patch.object(dock,'_sys_light',system_light):
                painter=QPainter(fallback);draw_clock(painter,QRectF(0,0,354,195),dock,fallback_options,'analog',None);painter.end()
            pixels=(fallback.pixelColor(x,y).getRgb()[:3] for y in range(45,150) for x in range(200,338))
            visible=sum(max(rgb)<110 if system_light else min(rgb)>200 for rgb in pixels)
            assert visible>300,(system_light,visible)
            fallback.save(str(output/filename))
        checks.append('Transparent clock without screen capture renders bright time for a dark system palette and dark time for a light palette.')
        checks.append('clock contrast: transparent clock rendered over light, dark and saturated blue test backgrounds, including custom green text')
        dialog=ClockOptions(clock);dialog.show();app.processEvents()
        dialog.fields['style'].setCurrentIndex(dialog.fields['style'].findData('stacked'))
        dialog.fields['font'].setCurrentIndex(dialog.fields['font'].findData('Bahnschrift'))
        assert dialog.fields['text_effect'].currentData()=='clear' and dialog.fields['text_color'].text()==cfg['clock_appearance']['text_color']
        dialog.fields['text_effect'].setCurrentIndex(dialog.fields['text_effect'].findData('clear'))
        dialog.fields['font_scale'].setValue(120);dialog.fields['text_color'].setText('#1a3355')
        dialog.fields['color'].setText('#ddbbcc');dialog.fields['opacity'].setValue(53)
        dialog.preview.grab().save(str(output/'clock-settings-preview.png'));dialog.grab().save(str(output/'clock-settings.png'))
        original_panel=cfg['panel_color'];assert dialog.commit();app.processEvents()
        assert cfg['clock_style']=='stacked' and cfg['clock_appearance']['font']=='Bahnschrift' and cfg['clock_appearance']['font_scale']==120
        assert cfg['panel_color']==original_panel and api.load_config()['clock_appearance']['text_color']=='#1a3355' and cfg['clock_appearance']['text_effect']=='clear'
        clock.grab().save(str(output/'desktop-clock-stacked.png'))
        saved=copy.deepcopy(cfg['clock_appearance']);cfg['panel_color']='#123456';clock.sync();app.processEvents();assert cfg['clock_appearance']==saved
        dialog.fields['opacity'].setValue(20)
        with patch.object(api,'save_config',return_value=False):assert not dialog.commit()
        assert cfg['clock_appearance']==saved
        dialog.fields['text_color'].setText('bad');assert not dialog.commit() and cfg['clock_appearance']==saved
        dialog.reject();dialog.deleteLater();cfg['panel_color']=original_panel
        old=copy.deepcopy(cfg);old['clock_appearance']={};old['panel_color']='#123456'
        assert api.normalize_features(old)['clock_appearance']['color']=='#123456'
        checks.append('clock appearance: independent live preview, three styles, font/size/text/background settings, persisted restore, legacy migration, failed and invalid saves retained')
        # Use the actual context-menu action and mouse events for lock semantics.
        from ui_test_events import Events
        from PyQt5.QtWidgets import QSizeGrip
        app.processEvents();assert clock.can_drag() and clock.findChild(QSizeGrip) is None
        clock.grab().save(str(output/'clock-unlocked-edges.png'))
        with patch.object(api,'save_config',return_value=False):assert not clock.set_locked(True)
        assert not cfg['clock_locked'] and clock.can_drag()
        menu=clock.build_menu();action=next(item for item in menu.actions() if item.text()=='锁定位置与大小')
        assert action.isCheckable() and not action.isChecked();action.trigger();menu.deleteLater();app.processEvents()
        assert cfg['clock_locked'] and api.load_config()['clock_locked'] and not clock.can_drag()
        locked_geometry=clock.geometry();point=QPoint(40,40);global_point=clock.mapToGlobal(point)
        for event_type,pos,global_pos,buttons in [(QEvent.MouseButtonPress,point,global_point,Qt.LeftButton),(QEvent.MouseMove,point+QPoint(40,30),global_point+QPoint(40,30),Qt.LeftButton),(QEvent.MouseButtonRelease,point+QPoint(40,30),global_point+QPoint(40,30),Qt.NoButton)]:
            button=Qt.NoButton if event_type==QEvent.MouseMove else Qt.LeftButton
            QApplication.sendEvent(clock,QMouseEvent(event_type,QPointF(pos),QPointF(global_pos),button,buttons,Qt.NoModifier))
        clock.resize(clock.width()+30,clock.height()+30);assert clock.geometry()==locked_geometry
        Events.drag(clock,QPoint(clock.width()-4,clock.height()-4),QPoint(-25,-18));assert clock.geometry()==locked_geometry
        clock.grab().save(str(output/'clock-locked.png'))
        cfg['clock_locked']=False;clock.sync();assert clock.can_drag() and clock.maximumWidth()>clock.width()
        cfg['clock_locked']=True;clock.sync();assert not clock.can_drag() and clock.maximumSize()==clock.minimumSize()
        from screen_layout import screen_records
        screens=screen_records();reduced=[dict(screens[0],area=[screens[0]['area'][0],screens[0]['area'][1],max(500,screens[0]['area'][2]//2),max(350,screens[0]['area'][3]//2)])]
        with patch('desktop_clock.screen_records',return_value=reduced):clock.reposition()
        assert clock.maximumSize()==clock.minimumSize() and cfg['clock_locked']
        menu=clock.build_menu();action=next(item for item in menu.actions() if item.text()=='锁定位置与大小');assert action.isChecked();action.trigger();menu.deleteLater();app.processEvents()
        assert not cfg['clock_locked'] and not api.load_config()['clock_locked'] and clock.can_drag()
        area=QApplication.primaryScreen().availableGeometry();clock.move(area.topLeft()+QPoint(100,100));clock.save_geometry()
        original=clock.geometry();point=QPoint(4,4)
        QApplication.sendEvent(clock,QMouseEvent(QEvent.MouseMove,QPointF(point),QPointF(clock.mapToGlobal(point)),Qt.NoButton,Qt.NoButton,Qt.NoModifier))
        assert clock.cursor().shape()==Qt.SizeFDiagCursor
        Events.drag(clock,point,QPoint(-22,-17))
        assert clock.pos()==original.topLeft()-QPoint(22,17) and clock.geometry().bottomRight()==original.bottomRight()
        assert api.load_config()['clock_layout']==cfg['clock_layout']
        checks.append('Clock lock blocks movement and resizing; unlocking enables corner resizing with the opposite corner anchored, saved geometry, and no visible grip.')
        with patch.object(api,'save_config',return_value=False):clock.set_enabled(False)
        assert cfg['clock_enabled'] and clock.isVisible()
        clock.set_enabled(False);app.processEvents();assert not clock.isVisible() and not clock.tick.isActive() and not clock.refresh_timer.isActive()
        checks.append('desktop clock: digital and analog rendered; position, size and style persisted; failed save retained; hidden clock stops timers')
        assert len({category_color(key,True) for key,_ in CATEGORIES})==7
        assert len({category_color(key,False) for key,_ in CATEGORIES})==7
        for theme in ('light','dark'):
            cfg.update(theme=theme,panel_theme=theme);apply_theme(app,theme=='light')
            for window in runtime.panels.windows.values():window.apply_options()
            panel=runtime.panels.windows[runtime.panels.active_window];tabs=panel.tabs
            assert tabs.count()==7 and tabs.isMovable()
            for index in range(7):
                assert not tabs.tabIcon(index).isNull() and tabs.tabData(index) in dict(CATEGORIES)
                assert not tabs.tabIcon(index).pixmap(tabs.iconSize()).isNull()
            panel.grab().save(str(output/('category-tabs-'+theme+'.png')))
        from glass_panel import PanelOptions
        shortcut_errors=[]
        def close_panel_options():
            try:
                modal=QApplication.activeModalWidget();assert isinstance(modal,PanelOptions)
                modal.grab().save(str(output/'panel-header-settings.png'));modal.reject()
            except Exception:
                shortcut_errors.append(traceback.format_exc())
                active=QApplication.activeModalWidget()
                if active:active.reject()
        active_panel=runtime.panels.windows[runtime.panels.active_window]
        QTimer.singleShot(30,close_panel_options);active_panel.settings_button.click()
        assert not shortcut_errors,shortcut_errors
        checks.append('card settings shortcut: header settings icon opens actual PanelOptions modal directly in a visible card')
        cfg.update(theme='light',panel_theme='light');apply_theme(app,True)
        for window in runtime.panels.windows.values():window.apply_options()
        panel=runtime.panels.windows['apps'];tabs=panel.tabs;index=1;point=tabs.tabRect(index).center()
        assert tabs.rect().contains(point)
        for event_type,buttons in ((QEvent.MouseButtonPress,Qt.LeftButton),(QEvent.MouseButtonRelease,Qt.NoButton)):
            event=QMouseEvent(event_type,QPointF(point),QPointF(tabs.mapToGlobal(point)),Qt.LeftButton,buttons,Qt.NoModifier)
            QApplication.sendEvent(tabs,event);app.processEvents()
        assert runtime.panels.active_window==tabs.tabData(index)
        current=runtime.panels.windows[runtime.panels.active_window];current.tabs.moveTab(0,1);app.processEvents()
        order=[current.tabs.tabData(i) for i in range(7)]
        assert [model['id'] for model in cfg['desktop_panels']]==order
        assert [model['id'] for model in api.load_config()['desktop_panels']]==order
        assert not current.tabs.property('pointerDown')
        checks.append('category bar: seven colored vector icons in both themes, real Qt mouse press/release changes page; movable-tab signal persists ordering; selected/pressed state resets; light/dark runtime screenshots')
        assert runtime.panels.update_panel('documents',merged=False)
        runtime.panels.sync_windows()
        independent=runtime.panels.windows['documents'];independent.resize(430,295);independent.store_geometry();app.processEvents()
        first_size=independent.size();shared_size=list(cfg['merged_geometry'][2:])
        identity=runtime.notes.new();assert identity
        note=runtime.notes.windows[identity];note.editor.setPlainText('演示便签：图标与字号运行检查');assert runtime.notes.flush()
        from sticky_notes_store import COLORS
        note_icons=set()
        for name,color in COLORS:
            note.set_option('color',color);pixmap=note.handle.pixmap()
            assert pixmap is not None and not pixmap.isNull()
            image=pixmap.toImage();pixel=max((image.pixelColor(x,y) for x in range(image.width()) for y in range(image.height())),key=lambda c:c.alpha())
            assert pixel.alpha()>0;note_icons.add(pixel.rgba())
        assert len(note_icons)==7
        for style in ('glass','paper','plain'):
            note.set_option('style',style);assert not note.handle.pixmap().isNull()
            note.grab().save(str(output/('note-icon-'+style+'.png')))
        checks.append('note header: sticky-note vector icon remains the drag handle, follows seven distinct note accents and all three note styles; runtime screenshots')
        note.resize(370,275);note.save_geometry();assert runtime.notes.flush(),runtime.notes.message;note_size=note.size()
        from card_sizing import CardSizingDialog
        sizing=CardSizingDialog(runtime);sizing.text_field.setValue(16);assert sizing.commit()
        assert independent.size()==first_size and note.size()==note_size
        assert independent.text_pixels()==16 and note.text_pixels()==16
        assert all(window.text_pixels()==16 for window in runtime.panels.windows.values())
        sizing.reject();sizing.deleteLater()
        assert runtime.panels.update_panel('documents',merged=True)
        runtime.panels.select_page('documents');app.processEvents()
        assert runtime.panels.windows['documents'].bounds()[2:]==shared_size
        checks.append('card sizing: independent card and note keep manual dimensions after shared font save; all card/note content fonts are 16 pixels; merged pages retain shared width/height')
        from PyQt5.QtGui import QKeyEvent
        from sticky_notes import NoteOptions
        assert note.title.isReadOnly() and note.title.width()<note.width()*.6
        original_title=note.row()['title']
        def begin_title():
            point=note.title.rect().center()
            event=QMouseEvent(QEvent.MouseButtonDblClick,QPointF(point),QPointF(note.title.mapToGlobal(point)),Qt.LeftButton,Qt.LeftButton,Qt.NoModifier)
            QApplication.sendEvent(note.title,event);assert not note.title.isReadOnly()
        begin_title();note.title.setText('取消的标题');QApplication.sendEvent(note.title,QKeyEvent(QEvent.KeyPress,Qt.Key_Escape,Qt.NoModifier))
        assert note.title.isReadOnly() and note.title.text()==original_title
        begin_title();note.title.setText('演示便签')
        note.editor.insertPlainText(' 正文自动保存演示');note.changed()
        assert note.row()['title']==original_title
        QApplication.sendEvent(note.title,QKeyEvent(QEvent.KeyPress,Qt.Key_Return,Qt.NoModifier));assert runtime.notes.flush()
        assert note.row()['title']=='演示便签' and note.title.isReadOnly()
        assert api.load_config()['sticky_notes'][0]['title']=='演示便签'
        dialog_errors=[]
        def edit_body_from_header():
            try:
                dialog=QApplication.activeModalWidget();assert isinstance(dialog,NoteOptions)
                dialog.body_font.setValue(22);assert dialog.commit() and dialog.isVisible()
                dialog.grab().save(str(output/'note-settings-body-font.png'));dialog.reject()
            except Exception:
                dialog_errors.append(traceback.format_exc())
                active=QApplication.activeModalWidget()
                if active:active.reject()
        QTimer.singleShot(35,edit_body_from_header);note.settings_button.click()
        assert not dialog_errors,dialog_errors
        assert note.text_pixels()==22 and note.editor.document().defaultFont().pixelSize()==22
        assert note.title.font().pixelSize()==16 and note.size()==note_size
        dialog=NoteOptions(note);dialog.body_font.setValue(30)
        with patch.object(api,'save_config',return_value=False):assert not dialog.commit()
        assert note.text_pixels()==22 and note.row()['body_font_size']==22
        dialog.reject();dialog.deleteLater()
        sizing=CardSizingDialog(runtime);sizing.text_field.setValue(18);assert sizing.commit()
        assert independent.text_pixels()==18 and note.text_pixels()==22 and note.title.font().pixelSize()==18
        sizing.text_field.setValue(16);assert sizing.commit();sizing.reject();sizing.deleteLater()
        dialog=NoteOptions(note);dialog.follow_font();assert dialog.commit() and note.text_pixels()==16
        dialog.body_font.setValue(22);assert dialog.commit();dialog.reject();dialog.deleteLater()
        runtime.notes.reload();note=runtime.notes.windows[identity]
        assert note.text_pixels()==22 and note.title.text()=='演示便签' and note.title.isReadOnly()
        assert note.title.width()<note.width()*.6
        note.editor.setPlainText('正文独立设置字号\n标题保持卡片字号\n拖动右下角调整大小');assert runtime.notes.flush()
        note.grab().save(str(output/'note-compact-title-body-font.png'))
        checks.append('note editing: compact title is read-only until double-click; Escape cancels and Enter persists; body autosave preserves uncommitted title; header settings button opens actual modal; body 22px differs from title 16px, remains after global change/reload, follow/reset and failed-save retention verified')

        from settings_dialog import SettingsDialog
        from settings_catalog import COLLECTION, WIDGETS
        settings=SettingsDialog(tray,api);settings.reveal();settings.tabs.setCurrentIndex(1);app.processEvents()
        modes=settings.fields['desktop_icon_mode'];assert [modes.itemData(i) for i in range(modes.count())]==['both','hide_all']
        for page_index,left,right in [(COLLECTION,'新建面板','分组与合并'), (WIDGETS,'新建便签','管理与搜索')]:
            settings.tabs.setCurrentIndex(page_index);app.processEvents()
            controls={b.text():b for b in settings.tabs.pages.currentWidget().findChildren(QPushButton)}
            a,b=controls[left],controls[right]
            assert a.parentWidget() is b.parentWidget() and a.geometry().y()==b.geometry().y(),(left,right)
            assert not a.geometry().intersects(b.geometry())
        settings.tabs.pages.currentWidget().ensureWidgetVisible(controls['新建便签']);app.processEvents()
        settings.grab().save(str(output/'settings-grouped-actions.png'));settings.reject();settings.deleteLater()
        checks.append('settings runtime: note and panel actions share logical rows without overlapping; sizing entry and scale control grouped; desktop page screenshot')
        # Both entry points edit one shared set; an open peer receives saved values.
        main=SettingsDialog(tray,api);main.reveal();main.tabs.setCurrentIndex(1)
        panel=runtime.panels.windows[runtime.panels.active_window];options=PanelOptions(panel);options.show();app.processEvents()
        icon_before=cfg['icon_size'];main.fields['icon_size'].setValue(icon_before+1)
        options.fields['opacity'].setValue(78);options.fields['blur'].setValue(10);options.fields['capsule_ratio'].setValue(30)
        options.fields['collapse_style'].setCurrentIndex(options.fields['collapse_style'].findData('capsule'))
        options.color.setText('#8fc8df');options.auto.setChecked(False);assert options.commit()
        assert cfg['panel_opacity']==78
        assert __import__('fold_options').settings(panel)==dict(style='capsule',ratio=30,
            diameter=cfg['panel_ball_diameter'],height=cfg['panel_fold_height'])
        assert main.fields['panel_opacity'].value()==78
        assert main.fields['icon_size'].value()==icon_before+1
        assert all(window.option('opacity')==78 and window.option('collapse_style')=='capsule' for window in runtime.panels.windows.values())
        options.fields['opacity'].setValue(99)
        main.fields['panel_collapse_style'].setCurrentIndex(main.fields['panel_collapse_style'].findData('bar'))
        main.fields['panel_locked'].setChecked(False);main.commit();app.processEvents()
        assert cfg['panel_collapse_style']=='bar' and options.fields['collapse_style'].currentData()=='capsule'
        assert options.fields['opacity'].value()==78
        assert all(window.option('collapse_style')=='capsule' for window in runtime.panels.windows.values())
        old=copy.deepcopy(cfg)
        options.fields['opacity'].setValue(31)
        with patch.object(api,'save_config',return_value=False):assert not options.commit()
        assert cfg==old and main.fields['panel_opacity'].value()==78
        options.refresh_shared()
        from panel_preferences import KEYS
        assert all(not set(model).intersection(KEYS) for model in cfg['desktop_panels'])
        legacy=copy.deepcopy(cfg);legacy['desktop_panels'][0].update(opacity=2,collapse_style='capsule')
        migrated=api.normalize_features(legacy)
        assert 'opacity' not in migrated['desktop_panels'][0] and migrated['panel_opacity']==78
        assert api.load_config()['panel_collapse_style']=='bar'
        assert note.text_pixels()==22 and note.size()==note_size
        options.grab().save(str(output/'shared-card-options.png'));main.grab().save(str(output/'shared-main-options.png'))
        options.reject();main.reject();main.deleteLater()
        checks.append('shared card preferences: card save refreshes main and every card; main save refreshes open card dialog, last saved shared values win without changing unrelated main drafts; obsolete overrides migrated, failed write retains saved values, local dimensions and note body font preserved')

        from PyQt5 import sip
        from PyQt5.QtWidgets import QMenu

        tray.rebuild()
        original_menus = tray.menu.findChildren(QMenu)
        assert original_menus
        for _ in range(20):
            tray.rebuild()
            app.sendPostedEvents(None, QEvent.DeferredDelete)
            assert len(tray.menu.findChildren(QMenu)) == len(original_menus)
        assert all(sip.isdeleted(menu) for menu in original_menus)
        from menu_paths import action_at
        titles=[action.text() for action in tray.menu.actions() if not action.isSeparator()]
        assert titles==['组件开关…','设置…','显示 / 隐藏 Dock','Dock 与应用','桌面组件','胶囊与监控','系统外观','帮助与更新','退出']
        for group,entries in [('Dock 与应用',('应用批量管理…','Dock 布局')),('桌面组件',('桌面卡片','便签','每日图片')),('胶囊与监控',('灵动胶囊','闪念胶囊'))]:
            for entry in entries:assert action_at(tray.menu,group,entry).isEnabled()
        pause_menu = action_at(tray.menu,'桌面组件','组件暂停').menu()
        assert [action.text() for action in pause_menu.actions()] == ['暂停桌面组件', '全屏自动暂停']
        assert all(action.isCheckable() for action in pause_menu.actions())
        context=dock.icon_context_menu(-1)
        dock_actions=[action.text() for action in context.actions() if not action.isSeparator()]
        assert dock_actions==['应用批量管理…','组件进程…','Dock 布局','设置…','隐藏 Dock','退出'],dock_actions
        context.deleteLater()
        tray.add_separator();assert sum(bool(item.get('sep')) for item in cfg['items'])==1
        snapshot=copy.deepcopy(cfg['items'])
        with patch.object(tray,'showMessage') as messages:
            tray.add_separator()
            assert len(cfg['items'])==len(snapshot)+1, ('Second separator was not saved', messages.call_args_list)
        with patch.object(tray,'showMessage'):
            assert not tray.remove_separator(0,snapshot)
        assert len(cfg['items'])==2
        assert tray.remove_separator(0,copy.deepcopy(cfg['items'])) and len(cfg['items'])==1
        assert tray.remove_separator(None,copy.deepcopy(cfg['items'])) and not cfg['items']
        checks.append('menus and separators: 20 tray menu rebuilds release old submenus; tray/Dock task groups, add, single removal, remove-all and stale-menu guard persist safely')
        def decide(remove):
            def click():
                modal=QApplication.activeModalWidget()
                if isinstance(modal,QMessageBox):
                    assert modal.defaultButton().text()=='取消'
                    modal.grab().save(str(output/'note-permanent-delete-confirm.png'))
                    next(button for button in modal.buttons() if button.text()==('永久删除' if remove else '取消')).click()
            QTimer.singleShot(30,click)
        decide(False);assert not runtime.notes.permanent_delete(identity,note) and identity in runtime.notes.windows
        decide(True);assert runtime.notes.permanent_delete(identity,note) and identity not in runtime.notes.windows
        second=runtime.notes.new();assert runtime.notes.delete(second)
        assert any(row['id']==second for row in cfg['notes_trash'])
        decide(True)
        with patch.object(api,'save_config',return_value=False):assert not runtime.notes.permanent_delete(second)
        assert any(row['id']==second for row in cfg['notes_trash'])
        decide(True);assert runtime.notes.permanent_delete(second)
        assert not any(row['id']==second for row in cfg['notes_trash'])
        checks.append('note permanent deletion: actual confirmation modal defaults to Cancel; cancel retains active note, confirmed deletion removes it, trash removal supported, failed write retains trash content')
        from glass_capture_tests import run as capture_checks
        capture_checks(checks)
        from desktop_reliability_tests import run as desktop_reliability_checks
        desktop_reliability_checks(api,runtime,root.name,checks)
        from card_file_tests import run as card_file_checks
        card_file_checks(api,runtime,root.name,checks,output)
        from merge_clock_tests import run as merge_clock_checks
        merge_clock_checks(api,runtime,root.name,output,checks)
        from visibility_runtime_tests import run as visibility_checks
        visibility_checks(api,runtime,checks)
        from calendar_design_tests import run as calendar_design_checks
        calendar_design_checks(api,runtime,root.name,output,checks)
        from folding_tests import run as run_folding
        run_folding(api,runtime,root.name,output,checks)
        from clock_redesign_tests import run as run_clock_redesign
        run_clock_redesign(api,runtime,root.name,output,checks)
        from panel_transition_tests import run as run_panel_transition
        run_panel_transition(api,runtime,root.name,output,checks)
        from glass_stability_tests import run as run_glass_stability
        run_glass_stability(runtime,output,checks)
        from external_launch_tests import run_routes
        run_routes(checks)
        from lunar_note_tests import run as run_lunar_notes
        run_lunar_notes(api,runtime,output,checks)
        from quality_custom_tests import run as run_quality_custom
        run_quality_custom(api,runtime,root.name,output,checks)
        from hidden_resource_tests import run as run_hidden_resources
        from launch_mapping_tests import run as run_launch_mapping
        run_launch_mapping(api,runtime,root.name,output,checks)
        run_hidden_resources(api,runtime,root.name,output,checks)
        from idle_reclaim_tests import run as run_idle_reclaim
        run_idle_reclaim(api,runtime,output,checks)
        import reliability_state_tests
        import resource_refresh_tests
        import interaction_reliability_tests
        import layout_profile_tests
        import reference_repair_tests
        import productivity_tests
        import visual_theme_tests
        for module in (reliability_state_tests,resource_refresh_tests,interaction_reliability_tests,layout_profile_tests,reference_repair_tests,productivity_tests,visual_theme_tests):
            module.run(api,runtime,None,app,output,checks)
        from card_density_tests import run as check_card_density
        check_card_density(api,runtime,root.name,app,output,checks)
        from display_transition_tests import run as check_display_transition
        check_display_transition(api,runtime,root.name,app,output,checks)
        from resource_capsule_tests import run as check_resource_capsule
        check_resource_capsule(api,runtime,root.name,app,output,checks)
        from resource_fps_tests import run as check_fps_recovery
        check_fps_recovery(app,checks)
        from resource_telemetry_tests import run as check_resource_telemetry
        check_resource_telemetry(checks)
        from native_allocation_tests import run as check_native_allocations
        check_native_allocations(output,checks)
        from resource_upgrade_tests import run as check_resource_upgrade
        check_resource_upgrade(api,runtime,root.name,app,output,checks)
        from flash_capsule_tests import run as check_flash_capsule
        check_flash_capsule(api,runtime,root.name,app,output,checks)
        from settings_interaction_tests import run as check_settings_interaction
        check_settings_interaction(api,runtime,root.name,app,output,checks)
        from cursor_styles_tests import run as check_cursor_styles
        check_cursor_styles(api,runtime,app,output,checks)
        from window_layer_tests import run as run_window_layers, bluetooth_rings
        run_window_layers(api,runtime,app,output,checks)
        bluetooth_rings(checks)
        from face_role_tests import run as check_face_roles
        check_face_roles(api,runtime,app,output,checks)
        from resource_pomodoro_tests import run as check_pomodoro
        check_pomodoro(api,runtime,app,output,checks)
        from capsule_interaction_tests import run as check_capsule_interactions
        check_capsule_interactions(api,runtime,app,output,checks)
        from capsule_order_tests import run as check_capsule_order
        check_capsule_order(api,runtime,app,output,checks)
        from resource_calendar_tests import run as check_calendar_sync
        check_calendar_sync(app,output,checks)
        from opentodo_tests import run as check_opentodo
        check_opentodo(app,output,checks)
        from mail_tests import run as check_mail
        check_mail(api,runtime,app,output,checks)
        from resource_gateway_tests import run as check_gateway
        check_gateway(api,runtime,app,output,checks)
        from shutdown_tests import run as check_shutdown
        check_shutdown(api,runtime,root.name,app,output,checks)
        from popup_style_tests import run as check_popups
        check_popups(app,output,checks)
        from desktop_idle_fade_tests import run as check_idle_fade
        check_idle_fade(api,runtime,output,checks)
        from quick_access_tests import run as check_quick_access
        check_quick_access(api,runtime,app,root.name,output,checks)
        # The process checks wait for native children. Finish the gesture and
        # animation checks first so those checks retain their usual timing.
        from component_process_tests import run as check_component_processes
        check_component_processes(checks)
        # The temporary Dock extension fixture requests app.quit on close.
        # Keep it last so later tests retain a working native event loop.
        from dock_extension_tests import run as run_dock_extensions
        run_dock_extensions(api,runtime,root.name,output,checks)
        shutdown_started=time.perf_counter();runtime.session_ending=True;runtime.close();runtime=None
        shutdown_ms=round((time.perf_counter()-shutdown_started)*1000,2)
        checks.append('simulated session-end controller cleanup persists configuration and closes owned windows/timers in %.2f ms; no OS shutdown performed'%shutdown_ms)
        result={'passed':True,'version':__import__('app_version').VERSION,'scope':'current-ui-runtime','checks':checks,'limits':['Qt mouse events and taskbar free space are simulated on a private desktop','no physical mouse/OLE drag, real monitor switching, user desktop changes or installer installation']}
    except Exception:
        result={'passed':False,'scope':'current-ui-runtime','checks':checks,'error':traceback.format_exc()}
        # Retain only the isolated fixture log before deleting its temporary data.
        # This explains transient native/filesystem failures without exposing a user profile.
        if root:
            fixture_log=Path(root.name)/'dock.log'
            if fixture_log.exists():
                try:(output/'fixture-failure.log').write_bytes(fixture_log.read_bytes())
                except OSError:pass
    finally:
        if runtime:
            try:runtime.close()
            except Exception:pass
        if app:
            try:
                from ui_style import shutdown_ui
                shutdown_ui(app)
                from glass_panel import _category_icon
                _category_icon.cache_clear()
            except Exception:pass
        if root:
            try:root.cleanup()
            except OSError:pass
    (output/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    # Quarantine unreachable Python/SIP fixture cycles until this isolated process
    # exits. Native windows have already been destroyed by shutdown_ui; releasing
    # many borrowed style/option wrappers in arbitrary GC order is unsafe in Qt5.
    debug_flags=gc.get_debug();gc.set_debug(debug_flags|gc.DEBUG_SAVEALL)
    gc.collect();gc.set_debug(debug_flags)
    if collect_automatically:gc.enable()
    return 0 if result.get('passed') else 1
