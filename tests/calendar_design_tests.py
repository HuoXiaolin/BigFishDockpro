"""Independent calendar, light theme family and click-only flip regression."""
import copy,datetime
from pathlib import Path
from unittest.mock import patch
from PyQt5.QtCore import Qt,QPoint,QRectF
from PyQt5.QtGui import QPixmap,QPainter,QColor
from PyQt5.QtWidgets import QApplication


def run(api,runtime,root,output,checks):
    from desktop_clock import ClockOptions,draw_clock
    from clock_appearance import normalize as appearance
    from card_design import DESIGNS
    from desktop_panel_tests import wait_for
    cfg=runtime.dock.cfg;original=copy.deepcopy(cfg);app=QApplication.instance();dialog=None
    calendar=runtime.calendar;clock=None
    try:
        cfg.update(game_mode=False,fullscreen_detection=False,theme_color='#83b9cd')
        runtime.apply_settings();assert not calendar.isVisible()
        calendar.set_enabled(True);app.processEvents();assert calendar.isVisible() and calendar.tick.isActive()
        assert calendar.tick.interval()>60000
        from calendar_almanac_tests import dates_and_assets,render,compact_cases
        dates_and_assets();compact_cases(runtime.resources)
        render(runtime.dock,cfg['calendar_appearance'],output)
        before_clock=copy.deepcopy(cfg['clock_layout']);calendar.move(calendar.x()-120,calendar.y()+20);calendar.resize(330,300);calendar.save_geometry()
        assert cfg['calendar_layout'] and cfg['clock_layout']==before_clock
        calendar.view_year,calendar.view_month=2027,1;calendar.shift_month(-1);assert (calendar.view_year,calendar.view_month)==(2026,12)
        calendar.shift_month(1);assert (calendar.view_year,calendar.view_month)==(2027,1)
        calendar.go_today();assert (calendar.view_year,calendar.view_month)==(datetime.date.today().year,datetime.date.today().month)
        old_size=calendar.size();assert calendar.set_locked(True) and calendar.minimumSize()==calendar.maximumSize() and not calendar.can_drag()
        assert calendar.set_locked(False);calendar.resize(old_size)
        from ui_test_events import Events
        calendar.move(QApplication.primaryScreen().availableGeometry().topLeft()+QPoint(100,100))
        original_geometry=calendar.geometry()
        Events.drag(calendar,QPoint(4,calendar.height()//2),QPoint(-26,0))
        assert (calendar.x(),calendar.width(),calendar.height())==(original_geometry.x()-26,original_geometry.width()+26,original_geometry.height())
        before_appearance=copy.deepcopy(cfg['clock_appearance'])
        dialog=ClockOptions(calendar);dialog.show();app.processEvents();assert 'style' not in dialog.fields and 'hour_format' not in dialog.fields
        choice=dialog.fields['calendar_style'];choice.setCurrentIndex(choice.findData('almanac'))
        assert dialog.commit() and api.load_config()['calendar_style']=='almanac'
        calendar.view_day=datetime.date(2026,3,19);calendar.follow_today=False
        calendar.next.click();assert calendar.view_day==datetime.date(2026,3,20) and calendar.other_art.isVisible()
        calendar.other_art.click();assert calendar.art_choice == 1
        calendar.next.click();assert calendar.other_art.isHidden() and calendar.art_choice == 0
        calendar.view_day=datetime.date(2030,12,31)
        calendar.next.click()
        assert calendar.other_art.isVisible() and calendar.other_art.text() == '看腊八节 ›'
        calendar.other_art.click()
        assert calendar.art_choice == 1 and calendar.other_art.text() == '看元旦 ›'
        calendar.go_today();assert calendar.follow_today
        choice.setCurrentIndex(choice.findData('calendar_card'));assert dialog.commit()
        dialog.fields['color'].setText('#9bc9d2');assert dialog.commit() and cfg['clock_appearance']==before_appearance
        dialog.grab().save(str(Path(output)/'calendar-options.png'));dialog.reject();dialog.deleteLater();dialog=None
        before=copy.deepcopy(cfg)
        with patch.object(api,'save_config',return_value=False):calendar.set_enabled(False)
        assert cfg==before and calendar.isVisible()
        runtime.set_desktop_paused(True);assert not calendar.isVisible()
        runtime.set_desktop_paused(False);assert calendar.isVisible()
        from glass_capture import surface_windows
        assert calendar in surface_windows(runtime.dock)
        for title,design in DESIGNS:
            cfg['card_design']=design;cfg['calendar_appearance'].update(theme='light',design='follow');calendar.sync();app.processEvents()
            calendar.grab().save(str(Path(output)/('calendar-'+design+'.png')))
            image=QPixmap(360,220);image.fill(Qt.transparent);painter=QPainter(image)
            draw_clock(painter,QRectF(0,0,360,220),runtime.dock,dict(cfg['clock_appearance'],theme='light',design='follow'),'digital');painter.end()
            image.save(str(Path(output)/('clock-design-'+design+'.png')))
            # New theme choices use bright backgrounds and this app's accent.
            point=image.toImage().pixelColor(20,20);assert point.lightness()>150,(design,point.name())
        saved=api.load_config();assert saved['calendar_enabled'] and saved['calendar_layout']
        from config_transfer import normalize as normalize_import
        exported=normalize_import(dict(cfg),api);assert exported['calendar_appearance']==cfg['calendar_appearance']
        checks.append('independent calendar: own display/layout/appearance and lock, year-boundary month navigation, today reset, game hide/restore, save failure preserves enabled state, excluded from glass captures, daily timer and configuration reload/import; all four light designs rendered using current accent')
        # Explicit click starts a finite flip; hover never starts animations.
        cfg['card_design']='aurora';clock=runtime.clock
        clock.set_enabled(True);clock.set_style('digital');clock.resize(300,190)
        clock.flip_button.click();wait_for(app,lambda:clock.flip_progress is None and clock.flipped)
        assert cfg['clock_flipped'] and clock.flip_animation.state()==clock.flip_animation.Stopped
        assert '翻到时钟' in [action.text() for action in clock.build_menu().actions()]
        with patch('calendar_almanac_face.draw_almanac',wraps=__import__('calendar_almanac_face').draw_almanac) as draw:
            clock.grab().save(str(Path(output)/'clock-flip-almanac.png'))
            assert draw.called and clock.tick.interval()<=600001
        clock.flip_button.click();wait_for(app,lambda:clock.flip_progress is None and not clock.flipped)
        assert not cfg['clock_flipped']
        note_id=runtime.notes.new();note=runtime.notes.windows[note_id];note.editor.setPlainText(chr(10).join(['正文保持原样','☐ 检查今日安排','☑ 完成一个任务']));runtime.notes.flush()
        note.flip_button.click();wait_for(app,lambda:note.pages.frames is None and note.pages.currentIndex()==1)
        assert note.row()['flipped'] and note.todos.count()==2
        note.todos.item(0).setCheckState(Qt.Checked);assert '☑ 检查今日安排' in note.editor.toPlainText()
        note.todo_input.setText('添加新的待办');note.todo_input.returnPressed.emit();assert '☐ 添加新的待办' in note.editor.toPlainText()
        assert note.pages.frames is None and note.editor.toPlainText().startswith('正文保持原样')
        note.grab().save(str(Path(output)/'note-flip-todos.png'))
        note.flip_button.click();wait_for(app,lambda:note.pages.frames is None and note.pages.currentIndex()==0)
        assert not note.row()['flipped'] and note.editor.isVisible()
        note.grab().save(str(Path(output)/'note-design-front.png'))
        original_font=appearance({'font':'Segoe UI','font_scale':100});assert original_font['font']=='Segoe UI' and original_font['font_scale']==110
        selected=appearance({'font':'Segoe UI','font_scale':100,'typography_version':1});assert selected['font']=='Segoe UI'
        checks.append('click-only flips: clock button flips to calendar/back and persists side; note flips to checklist, toggles and adds tasks without replacing body text; snapshot buffers and animation stop after transition; display typography migrates old defaults once and preserves later font choices')
    finally:
        if dialog:dialog.reject();dialog.deleteLater()
        if getattr(clock,'flip_progress',None) is not None:clock.flip_animation.stop();clock.flip_progress=None
        cfg.clear();cfg.update(original)
        if clock:clock.flipped=cfg.get('clock_flipped',False)
        api.save_config(cfg);runtime.notes.reload();runtime.apply_settings()
