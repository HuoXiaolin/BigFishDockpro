"""Material rendering regressions against the same synthetic wallpaper and tint."""
from pathlib import Path
from types import SimpleNamespace
from PyQt5.QtCore import Qt,QRectF,QPointF
from PyQt5.QtGui import QImage,QPixmap,QPainter,QPainterPath,QColor,QLinearGradient,QFont
from liquid_glass import material_palette,material_blur,paint_liquid_glass
from appearance_presets import MATERIALS


def run(api,runtime,output,checks):
    from glass_capture_tests import run as check_capture
    check_capture(checks)
    dock=runtime.dock;output=Path(output)
    wallpaper=QImage(300,112,QImage.Format_ARGB32_Premultiplied)
    p=QPainter(wallpaper);gradient=QLinearGradient(0,0,300,112);gradient.setColorAt(0,QColor('#6eb7d9'));gradient.setColorAt(1,QColor('#d7a7c3'));p.fillRect(wallpaper.rect(),gradient)
    for x in range(0,300,30):p.fillRect(x,0,10,112,QColor(255,255,255,85))
    p.end()
    sheet=QImage(940,12+((len(MATERIALS)+2)//3)*164,QImage.Format_ARGB32_Premultiplied);sheet.fill(QColor('#f4f6f8'))
    rendered=[]
    for index,(name,material) in enumerate(MATERIALS):
        image=QImage(wallpaper);p=QPainter(image);p.setRenderHint(QPainter.Antialiasing)
        rect=QRectF(8,8,284,96);path=QPainterPath();path.addRoundedRect(rect,18,18)
        divisor=max(1,material_blur(6,material))
        blurred=QPixmap.fromImage(wallpaper.scaled(max(1,300//divisor),max(1,112//divisor),Qt.IgnoreAspectRatio,Qt.SmoothTransformation).scaled(wallpaper.size(),Qt.IgnoreAspectRatio,Qt.SmoothTransformation))
        palette=material_palette(dock.base_theme_colors('light'),material)
        surface=SimpleNamespace(cfg={'glass':material not in ('clear','solid'),'dock_material':material,'clear_background':False},backdrop=blurred,spec_x=140,spec_alpha=.7)
        paint_liquid_glass(surface,p,path,rect,rect,palette,96,dock.merged_grad_stops(palette));p.end();rendered.append(image)
        p=QPainter(sheet);p.setPen(QColor('#20252c'));p.setFont(QFont('Microsoft YaHei UI',11));x=10+(index%3)*310;y=12+(index//3)*164
        p.drawText(x+8,y+20,name);p.drawImage(x,y+32,image);p.end()
    for i in range(len(rendered)):
        for j in range(i):
            delta=sum(abs(rendered[i].pixelColor(x,y).red()-rendered[j].pixelColor(x,y).red())+abs(rendered[i].pixelColor(x,y).green()-rendered[j].pixelColor(x,y).green())+abs(rendered[i].pixelColor(x,y).blue()-rendered[j].pixelColor(x,y).blue()) for x in range(20,280,8) for y in range(20,95,8))
            assert delta>1000,(MATERIALS[i][0],MATERIALS[j][0],delta)
    assert sheet.save(str(output/'material-comparison.png'))
    from settings_dialog import SettingsDialog
    from glass_panel import PanelOptions
    from appearance_presets import DOCK_PRESETS,PANEL_PRESETS,PRESET_IDS
    dialog=SettingsDialog(runtime.tray,api);dialog.reveal();dialog.dock_preset.setCurrentIndex(PRESET_IDS.index('transparent')+1)
    assert dialog.fields['clear_background'].isChecked()
    dialog.fields['dock_material'].setCurrentIndex(dialog.fields['dock_material'].findData('flowing'))
    assert not dialog.fields['clear_background'].isChecked() and dialog.fields['transparency'].value()>0
    dialog.reject();dialog.deleteLater()
    panel=next(iter(runtime.panels.windows.values()));dialog=PanelOptions(panel);dialog.preset.setCurrentIndex(PRESET_IDS.index('transparent')+1)
    dialog.fields['material'].setCurrentIndex(dialog.fields['material'].findData('liquid'))
    assert dialog.fields['opacity'].value()>0 and dialog.fields['highlight'].value()>0
    dialog.reject();dialog.deleteLater()
    checks.append('materials: distinct rendered outputs with the same tint/wallpaper, acrylic grain/blur and opaque simulated mica; clear-to-other selection restores visible defaults without changing saved config')

    check_clock_materials(api,runtime,output,checks)
    check_appearance_sources(api,runtime,output,checks)
    from component_contrast_tests import badge_settings, check_widgets
    check_widgets(api,runtime,output,checks)
    badge_settings(api,runtime,output,checks)
    check_zero_crystal(api,runtime,output,checks)


def check_edge_optics(checks):
    from unittest.mock import patch
    from liquid_glass import GLASS_OPTICS, base_theme_colors
    material = 'liquid'
    colors = material_palette(base_theme_colors('dark', False), material)
    colors.pop('wash', None)
    rect = QRectF(20, 16, 152, 76)
    path = QPainterPath()
    path.addRoundedRect(rect, 15, 15)
    stops = [(0., 0), (1., 0)]

    for dpr in (1., 1.25, 1.5, 2.):
        texture = QPixmap(round(192*dpr), round(108*dpr))
        texture.setDevicePixelRatio(dpr)
        texture.fill(QColor('#25536c'))
        painter = QPainter(texture)
        for y in range(0, 108, 5):
            painter.fillRect(0, y, 192, 2, QColor('#acc5b3'))
        for x in range(2, 192, 7):
            painter.fillRect(x, 0, 3, 108, QColor('#5680a0'))
        painter.end()
        surface = SimpleNamespace(cfg={'glass': True, 'dock_material': material}, backdrop=texture,
                                  spec_x=0., spec_alpha=0.)

        def draw(clip=None, lighting=stops, backing=1., dock_rim=False):
            frame = QImage(texture.size(), QImage.Format_ARGB32_Premultiplied)
            frame.setDevicePixelRatio(dpr)
            frame.fill(Qt.transparent)
            painter = QPainter(frame)
            painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            if clip is not None:
                painter.setClipRect(clip)
            paint_liquid_glass(surface, painter, path, rect, rect, colors, 22, lighting,
                               backing_opacity=backing, dock_rim=dock_rim)
            painter.end()
            return frame

        lens = draw()
        _, sheen, rim = GLASS_OPTICS[material]
        with patch.dict(GLASS_OPTICS, liquid=(0., sheen, rim)):
            flat = draw()
        def pixel(frame, x, y):
            return frame.pixelColor(round(x*dpr), round(y*dpr))
        assert all(pixel(lens, x, y) == pixel(flat, x, y) for x in (49, 96, 134) for y in (38, 54, 71))
        assert any(pixel(lens, x, y) != pixel(flat, x, y) for x in range(48, 145) for y in range(16, 22))
        assert all(pixel(lens, x, 25) == pixel(flat, x, 25) for x in range(48,145))
        assert all(pixel(lens, x, y).alpha() == 0 for x, y in ((19, 15), (21, 17), (176, 70)))
        clipped = draw(QRectF(0, 0, 90, 108))
        assert pixel(clipped, 48, 28).alpha() == 255 and pixel(clipped, 98, 42).alpha() == 0
        surface.cfg.update(glass=False, live_backdrop=True)
        dynamic = draw()
        assert pixel(dynamic, 96, 54).alpha() == 22
        brighter = draw(lighting=[(0., 255), (1., 255)])
        dock_light = draw(lighting=[(0., 255), (1., 255)], dock_rim=True)
        lit = [(64,16), (132,91), (20,54), (171,54)]
        assert all(abs(pixel(brighter,x,y).alpha()-pixel(dock_light,x,y).alpha()) <= 2
                   for x,y in lit + [(96,54),(64,18),(169,54)])
        assert all(pixel(brighter,x,y).alpha() > pixel(dynamic,x,y).alpha() for x,y in lit)
        assert all(pixel(brighter,x,y) == pixel(dynamic,96,54) for x,y in
                   ((64,18),(132,89),(22,54),(169,54),(96,54)))
        for ground in ('#244566', '#c4d4d7'):
            composed=QImage(brighter.size(),QImage.Format_RGB32)
            composed.setDevicePixelRatio(dpr); composed.fill(QColor(ground))
            painter=QPainter(composed);painter.drawImage(QPointF(),brighter);painter.end()
            body=pixel(composed,96,54).lightness()
            assert all(pixel(composed,x,y).lightness()>body+8 for x,y in lit[:2])
            assert all(pixel(composed,x,y).lightness()<body-3 for x,y in lit[2:])
        texture.fill(QColor('#4377ab'))  # same object, new pixel content
        surface.cfg.update(glass=True,live_backdrop=False)
        faded = draw(backing=.42)
        assert all(pixel(faded,x,y) == pixel(faded,96,54) for x,y in
                   ((64,18),(64,20),(64,23),(22,54),(26,54),(132,89)))
        surface.cfg['clear_background'] = True
        cleared = draw()
        assert all(pixel(cleared, x, y).alpha() == 0 for x, y in ((48, 17), (96, 54), (120, 91)))
    check_lens_coordinates()
    check_lens_coordinates(dock_rim=True)
    import sys
    from dock_refraction import rasterizer
    if getattr(sys, 'frozen', False):
        assert rasterizer() is not None, 'Packaged Dock renderer did not load'
    with patch('dock_refraction.rasterizer',return_value=None):
        check_lens_coordinates(dock_rim=True)
    checks.append('Liquid glass: upper/lower light, darker flanks, clear centre on bright/dark backgrounds, one uniform alpha over flat wallpaper and curve-normal refraction at 100/125/150/200% DPI.')


def check_lens_coordinates(dock_rim=False):
    """Encode wallpaper coordinates in RGB and read the actual displaced samples."""
    from liquid_lens import draw_backdrop
    for dpr in (.75, 1., 1.25, 1.5, 2.):
        original=QImage(round(192*dpr),round(108*dpr),QImage.Format_RGB32)
        for y in range(original.height()):
            for x in range(original.width()):
                original.setPixelColor(x,y,QColor(round(x/dpr),round(2*y/dpr),82))
        original.setDevicePixelRatio(dpr)
        texture=QPixmap.fromImage(original)
        area=QRectF(20,16,152,76)
        path=QPainterPath();path.addRoundedRect(area,15,15)
        def render():
            frame=QImage(original)
            # Qt 5 clamps the paint-device scale to 1 for subunit DPR. Reduced
            # glass caches explicitly scale a physical-pixel painter in production.
            frame.setDevicePixelRatio(1.)
            painter=QPainter(frame);painter.scale(dpr,dpr);painter.setClipPath(path)
            draw_backdrop(painter,path,area,texture,1.,dock_rim=dock_rim);painter.end()
            return frame
        warped=render()
        assert render()==warped
        def delta(x,y):
            point=int(x*dpr),int(y*dpr)
            a,b=warped.pixelColor(*point),original.pixelColor(*point)
            return a.red()-b.red(),a.green()-b.green()
        upper=[delta(92,y) for y in (16.9,18.5,20.5,24.5)]
        assert all(abs(dx)<=1 for dx,_ in upper), (dpr,upper)
        shifts=[dy for _,dy in upper]
        assert shifts==sorted(shifts,reverse=True) and 4<=shifts[0]<=10 and shifts[-1]==0, (dpr,shifts)
        assert delta(21.4,52)[0]>=2 and abs(delta(21.4,52)[1])<=1
        assert delta(170.4,52)[0]<=-2 and abs(delta(170.4,52)[1])<=1
        assert delta(95,90.8)[1]<=-4 and abs(delta(95,90.8)[0])<=1
        dx,dy=delta(25.4,21.5)
        assert dx>=1 and dy>=2, (dpr,dx,dy)
        assert delta(95,54)==(0,0)


def check_zero_crystal(api,runtime,output,checks):
    import copy,json
    from appearance_presets import DEFAULT_PANEL_STYLE,DOCK_PRESETS,PRESET_IDS,normalize_note_appearance
    from appearance_profiles import apply_profile,clean_snapshot,snapshot
    from clock_appearance import normalize as normalize_clock
    from desktop_catalog import normalize_desktop
    from glass_capture import smooth_backdrop
    from glass_panel import PanelOptions
    from resource_options import clean_background
    from settings_dialog import SettingsDialog
    from shell_appearance_model import appearance,background
    style=DEFAULT_PANEL_STYLE
    assert style['opacity']==style['highlight']==style['blur']==0
    cfg=api.normalize_features(copy.deepcopy(runtime.dock.cfg))
    styled=apply_profile(cfg,'crystal',cfg)
    assert clean_snapshot(json.loads(json.dumps(snapshot(styled))))==snapshot(styled)
    assert styled['transparency']==100 and styled['blur_px']==styled['dock_highlight']==0
    assert clean_background(style,strict=True)==style
    assert normalize_note_appearance(style)['blur']==normalize_clock(style)['blur']==0
    single=normalize_desktop(dict(cfg,desktop_panels=[dict(id='zero-blur',name='Test',category='apps',material='crystal',blur=0)]))
    assert single['desktop_panels'][0]['blur']==0 and single['desktop_panels'][0]['material']=='crystal'
    for kind in ('start','notifications'):
        native=appearance(styled,kind)
        assert native['blur']==native['highlight']==native['opacity']==0 and 'SolidColorBrush' in background(native)
    assert all(material_blur(0,material)==0 for _,material in MATERIALS)
    pixmap=QPixmap(40,40);pixmap.fill(QColor('#8bc4ee'));pixmap.setDevicePixelRatio(1.25)
    assert smooth_backdrop(pixmap,material_blur(0,'crystal')) is pixmap
    old=copy.deepcopy(runtime.dock.cfg)
    try:
        runtime.dock.cfg.update(DOCK_PRESETS[PRESET_IDS.index('crystal')][1])
        palette=runtime.dock.theme_colors()
        assert palette['tint_floor']==runtime.dock.base_theme_colors()['tint_floor']*.5
        assert palette['spec']==palette['border'].alpha()==0
        canvas=QImage(40,40,QImage.Format_ARGB32_Premultiplied);canvas.fill(Qt.transparent)
        painter=QPainter(canvas);painter.setRenderHint(QPainter.Antialiasing);rect=QRectF(0,0,40,40);path=QPainterPath();path.addRect(rect)
        surface=SimpleNamespace(cfg={'glass':False,'dock_material':'crystal'},backdrop=None,spec_x=20,spec_alpha=1)
        paint_liquid_glass(surface,painter,path,rect,rect,palette,0,runtime.dock.merged_grad_stops(palette));painter.end()
        assert all(canvas.pixelColor(x,y).alpha()==30 for x in range(8,32) for y in range(8,32))
        assert canvas.pixelColor(20,0).alpha()==30
    finally:runtime.dock.cfg.clear();runtime.dock.cfg.update(old)
    dialog=SettingsDialog(runtime.tray,api)
    try:
        dialog.reveal()
        option=dialog.fields['adaptive_text_material']
        assert option.isChecked() and '关闭后' in option.toolTip()
        option.setChecked(False)
        assert not dialog.draft_values()['adaptive_text_material']
        option.setChecked(True)
        dialog.dock_preset.setCurrentIndex(PRESET_IDS.index('crystal')+1)
        assert all(dialog.fields[key].value()==0 for key in ('transparency','dock_highlight','blur_px'))
        assert dialog.fields['blur_px'].minimum()==dialog.fields['panel_blur'].minimum()==0
        dialog.grab().save(str(Path(output)/'settings-crystal-zero.png'))
    finally:dialog.reject();dialog.deleteLater()
    panel=PanelOptions(next(iter(runtime.panels.windows.values())))
    try:
        panel.preset.setCurrentIndex(PRESET_IDS.index('crystal')+1)
        assert all(panel.fields[key].value()==0 for key in ('opacity','highlight','blur'))
        assert panel.fields['blur'].minimum()==0
    finally:panel.reject();panel.deleteLater()
    from clock_options import ClockOptions
    for component in (runtime.clock,runtime.calendar):
        dialog=ClockOptions(component)
        try:
            dialog.preset.setCurrentIndex(PRESET_IDS.index('crystal')+1)
            assert dialog.fields['blur'].minimum()==0 and dialog.values()['blur']==0
        finally:dialog.reject();dialog.deleteLater()
    from resource_settings import ResourceOptions
    dialog=ResourceOptions(runtime.resources)
    try:
        dialog.tabs.setCurrentIndex(4)
        assert dialog.custom_fields['blur'].minimum()==0
        dialog.custom_fields['blur'].setValue(0)
        assert dialog.custom_fields['blur'].value()==0
    finally:dialog.reject();dialog.deleteLater()
    checks.append('crystal zero opacity/highlight/blur: controls, JSON roundtrip, component/native inheritance and an even clear surface through the edge')


def check_appearance_sources(api,runtime,output,checks):
    import copy
    from PyQt5 import sip
    from PyQt5.QtWidgets import QApplication
    from appearance_presets import APPEARANCE_SOURCES, dock_appearance, panel_appearance
    from clock_appearance import effective_appearance
    from clock_options import ClockOptions
    from custom_card_data import TEMPLATE, validate_card
    from custom_card_editor import CardEditor
    from flash_view import flash_appearance
    from glass_panel import PanelOptions
    from resource_options import background
    from resource_settings import ResourceOptions
    from settings_catalog import WIDGETS, VISUALS
    from settings_dialog import SettingsDialog
    from sticky_notes import NoteOptions

    cfg=runtime.dock.cfg;before=copy.deepcopy(cfg);dialogs=[]
    def select(field,key):field.setCurrentIndex(field.findData(key))
    def options(field):return [(field.itemText(i),field.itemData(i)) for i in range(field.count())]

    try:
        cfg.update(dock_material='flowing',theme_color='#9151d1',theme='dark',transparency=43,glass=False,clear_background=False)
        expected=dock_appearance(cfg)
        for component in (runtime.clock,runtime.calendar):
            saved=copy.deepcopy(component.option('appearance'))
            dialog=ClockOptions(component);dialogs.append(dialog);dialog.tabs.setCurrentIndex(2)
            source=dialog.fields['source'];assert options(source)==APPEARANCE_SOURCES
            select(source,'app')
            assert not dialog.fields['material'].isEnabled() and dialog.commit()
            assert api.load_config()[component.kind+'_appearance']['source']=='app'
            active=effective_appearance(component.option('appearance'),cfg)
            assert all(active[key]==value for key,value in expected.items())
            assert component.option('appearance')['material']==saved['material']
            dialog.show();QApplication.processEvents()
            dialog.grab().save(str(Path(output)/(component.kind+'-follow-dock.png')))
            select(source,'custom');assert dialog.fields['material'].isEnabled() and dialog.commit()
            assert component.option('appearance')['color']==saved['color']
            dialog.close()

        panel=next(iter(runtime.panels.windows.values()))
        dialog=PanelOptions(panel);dialogs.append(dialog)
        source=dialog.fields['appearance_source'];assert options(source)==APPEARANCE_SOURCES
        select(source,'app');assert dialog.commit()
        assert panel_appearance(cfg)==expected and panel.colors()['material']=='flowing'
        select(source,'custom');assert dialog.commit() and cfg['panel_color']==before['panel_color']
        dialog.close()

        assert background(dict(cfg,resource_background='app'))==expected
        saved_background={key:value for key,value in expected.items() if key!='blur_enabled'}
        saved_background.update(material='solid',color='#123456')
        assert background(dict(cfg,resource_background='custom',resource_appearance=saved_background))==saved_background
        assert flash_appearance(dict(cfg,flash_appearance_source='app'))==expected
        dialog=ResourceOptions(runtime.resources);dialogs.append(dialog);dialog.tabs.setCurrentIndex(4)
        source=dialog.fields['resource_background'];assert options(source)[:2]==APPEARANCE_SOURCES
        select(source,'custom');dialog.color.setText('#123456')
        dialog.tabs.setCurrentIndex(0);dialog.tabs.setCurrentIndex(4)
        assert not dialog.custom_box.isHidden() and dialog.color.text()=='#123456'
        select(dialog.fields['resource_background'],'app');assert dialog.custom_box.isHidden() and dialog.commit()
        assert background(cfg)==expected and cfg['resource_appearance']['color']=='#123456'
        dialog.close()

        identity=runtime.notes.new();note=runtime.notes.windows[identity]
        dialog=NoteOptions(note);dialogs.append(dialog);saved_color=note.row()['color']
        assert options(dialog.source)==APPEARANCE_SOURCES
        select(dialog.source,'app');assert not dialog.color.isEnabled() and dialog.commit()
        assert note.effective_appearance()['color']==expected['color'] and note.row()['color']==saved_color
        select(dialog.source,'custom');assert dialog.commit() and note.effective_appearance()['color']==saved_color
        dialog.close()

        dialog=CardEditor(runtime.custom_card_manager(),None);dialogs.append(dialog)
        legacy=validate_card(dict(TEMPLATE,colors={'surface':'#123456'}))
        assert legacy['appearance_source']=='custom'
        dialog.fill(legacy);assert options(dialog.source)==APPEARANCE_SOURCES
        select(dialog.source,'app');assert not dialog.style.isEnabled()
        assert dialog.values()['colors']==legacy['colors']
        select(dialog.source,'custom');assert dialog.style.isEnabled() and dialog.values()==legacy

        dialog=SettingsDialog(runtime.tray,api);dialogs.append(dialog);dialog.tabs.setCurrentIndex(WIDGETS)
        for component,setting in (('daily_picture','material'),('spectrum','mono_color'),('note','style')):
            dialog.tabs.setCurrentIndex(WIDGETS if component=='note' else VISUALS)
            if component=='spectrum':dialog.set_draft_values({'spectrum_color_mode':'mono'})
            source=dialog.fields[component+'_appearance_source'];assert options(source)==APPEARANCE_SOURCES
            dialog.set_draft_values({component+'_appearance_source':'app'})
            assert not dialog.fields[component+'_'+setting].isEnabled()
            dialog.set_draft_values({component+'_appearance_source':'custom'})
            assert dialog.fields[component+'_'+setting].isEnabled()
        checks.append('Component appearance sources save independently, follow Dock at render time and retain the custom draft when switching back')
    finally:
        for dialog in reversed(dialogs):
            if not sip.isdeleted(dialog):dialog.reject();dialog.deleteLater()
        cfg.clear();cfg.update(before);api.save_config(cfg);runtime.apply_settings();QApplication.processEvents()


def check_clock_materials(api,runtime,output,checks):
    import copy
    from clock_options import ClockOptions
    from clock_appearance import PRESETS
    from appearance_presets import PANEL_PRESETS,DOCK_PRESETS,MATERIAL_CHOICES,PRESET_IDS
    from desktop_clock import draw_clock
    from PyQt5.QtWidgets import QApplication
    dock=runtime.dock;before=copy.deepcopy(dock.cfg);dialog=None
    try:
        assert [n for n,_ in PRESETS]==[n for n,_ in PANEL_PRESETS]==[n for n,_ in DOCK_PRESETS]
        assert len(PRESETS)==len(PRESET_IDS)==9 and ('液态玻璃','liquid') in MATERIAL_CHOICES
        for component in (runtime.clock,runtime.calendar):
            original=copy.deepcopy(component.option('appearance'))
            dialog=ClockOptions(component);dialog.show();dialog.tabs.setCurrentIndex(2);QApplication.processEvents()
            assert dialog.fields['design'].isHidden()
            material=dialog.fields['material'];assert material.findText('全透明')>=0
            material.setCurrentIndex(material.findData('clear'));QApplication.processEvents();values=dialog.values()
            assert values['opacity']==values['highlight']==0 and values['material']=='clear'
            assert all(not dialog.fields[key].isEnabled() for key in ('opacity','blur','highlight'))
            for style in ('digital','calendar_card'):
                image=QImage(624,280,QImage.Format_ARGB32_Premultiplied);image.fill(Qt.transparent)
                painter=QPainter(image);draw_clock(painter,QRectF(0,0,624,280),dock,values,style);painter.end()
                assert all(image.pixelColor(x,1).alpha()==0 for x in range(624))
                assert any(image.pixelColor(x,y).alpha()>0 for y in range(30,250,3) for x in range(30,590,3))
            assert dialog.commit();assert component.option('appearance')['material']=='clear'
            dialog.grab().save(str(Path(output)/(component.kind+'-transparent-settings.png')))
            dialog.reject();dialog.deleteLater()
            dialog=ClockOptions(component);assert dialog.fields['material'].currentData()=='clear'
            dialog.preset.setCurrentIndex(PRESET_IDS.index('liquid')+1)
            assert dialog.values()['material']=='liquid' and dialog.values()['highlight']==36
            assert all(dialog.fields[key].isEnabled() for key in ('opacity','blur','highlight'))
            dialog.reject();dialog.deleteLater();dialog=None
            assert component.option('appearance')['material']=='clear'
            component.save(clock_appearance=original)
        from settings_dialog import SettingsDialog
        dialog=SettingsDialog(runtime.tray,api)
        legacy=copy.deepcopy(before);legacy.update(dock_material='mica',panel_material='acrylic',card_design='paper')
        dialog.fill_fields(legacy)
        assert dialog.fields['dock_material'].currentData()=='mica'
        assert dialog.fields['panel_material'].currentData()=='acrylic'
        assert dialog.fields['card_design'].isHidden()
        assert not any(row['key']=='card_design' for row in dialog.search_targets())
        assert dialog.profile_candidate()['card_design']=='paper'
        dialog.reject();dialog.deleteLater();dialog=None
        checks.append(f'{len(PRESETS)} common presets; clock/calendar transparent rendering, save/reopen and cancel; material controls follow preset changes and preserve legacy custom materials.')
    finally:
        if dialog:dialog.reject();dialog.deleteLater()
        dock.cfg.clear();dock.cfg.update(before);api.save_config(dock.cfg);runtime.apply_settings();QApplication.processEvents()
