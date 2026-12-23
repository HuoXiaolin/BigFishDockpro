"""Exercise scheme selection and restore without writing user cursor settings."""
from pathlib import Path
import math
import struct
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PyQt5.QtWidgets import QMenu

from cursor_styles import BUILTINS, GROKBOT_CURSORS, LEGACY_GROKBOT, CursorStyles, read_pack
from cursor_style_ui import CursorStylePanel, add_tray_menu, chunks, pointer_image
from cursor_windows import AERO_NAME, CursorSystem, ROLES
from grok_cursor_operations import OPERATIONS, operation_file
from cursor_images import frame_image, operation_frames


class MemoryCursorSystem(CursorSystem):
    def __init__(self):
        super().__init__()
        self.values = {'': ('Custom external scheme', 1), 'Arrow': (r'C:\custom\pointer.cur', 2)}
        self.fail_reload = False
        self.pixels = 32
        self.size_writes = []

    def _size_parameter(self, action, value, flags):
        if action == 0x2028:
            value._obj.value = self.pixels
        else:
            assert (action, flags) == (0x2029, 3)
            self.pixels = value
            self.size_writes.append(value)

    def read(self):
        return self.values.copy()

    def write(self, values):
        self.values = values.copy()

    def reload(self):
        if self.fail_reload:
            self.fail_reload = False
            raise OSError('simulated Windows reload failure')


def check_operation_widgets(service, pair):
    from PyQt5.QtCore import QEvent, QMimeData, QPoint, Qt
    from PyQt5.QtGui import QDrag, QPixmap
    from PyQt5.QtWidgets import QApplication, QTableWidget, QWidget
    from dock_operation_cursors import DockOperationCursors

    app = QApplication.instance()
    service.apply(pair[0])
    manager = DockOperationCursors(service, app)
    owner = QWidget()
    tile, table = QWidget(owner), QTableWidget(2,2,owner)
    try:
        tile.setCursor(Qt.OpenHandCursor)
        app.sendEvent(tile,QEvent(QEvent.Enter))
        assert manager.role == 'grab' and manager.timer.isActive() and tile.cursor().shape() == Qt.BitmapCursor
        manager.advance()
        assert manager.step == 1
        tile.setCursor(Qt.OpenHandCursor)
        assert manager.step == 1
        for shape,role in ((Qt.ClosedHandCursor,'grabbing'),(Qt.DragCopyCursor,'copy'),(Qt.DragLinkCursor,'alias')):
            tile.setCursor(shape)
            assert manager.role == role and tile.cursor().shape() == Qt.BitmapCursor
        app.sendEvent(tile,QEvent(QEvent.Leave))
        assert not manager.timer.isActive() and tile.cursor().shape() == Qt.DragLinkCursor
        viewport = table.viewport()
        app.sendEvent(viewport,QEvent(QEvent.Enter))
        assert manager.role == 'cell'
        for header,shape,role in ((table.horizontalHeader(),Qt.SplitHCursor,'col-resize'),
                                  (table.verticalHeader(),Qt.SplitVCursor,'row-resize')):
            header.viewport().setCursor(shape)
            app.sendEvent(header.viewport(),QEvent(QEvent.Enter))
            assert manager.role == role
        tile.unsetCursor()
        tile.setProperty('grokCursorRole','zoom-in')
        app.sendEvent(tile,QEvent(QEvent.Enter))
        assert manager.role == 'zoom-in'
        tile.setProperty('grokCursorRole','zoom-out')
        assert manager.role == 'zoom-out'
        service.set_size_percent(150)
        assert manager.role == 'zoom-out' and tile.cursor().pixmap().width()==round(48*tile.devicePixelRatioF())
        old_image = tile.cursor().pixmap().toImage()
        service.apply(pair[1])
        assert manager.role == 'zoom-out' and old_image != tile.cursor().pixmap().toImage()
        drag = QDrag(tile)
        mime = QMimeData()
        mime.setText('payload')
        drag.setMimeData(mime)
        pix = QPixmap(24,24)
        pix.fill(Qt.red)
        drag.setPixmap(pix)
        drag.setHotSpot(QPoint(5,7))
        manager.prepare_drag(drag, Qt.CopyAction | Qt.MoveAction | Qt.LinkAction)
        for action in (Qt.CopyAction, Qt.MoveAction, Qt.LinkAction):
            assert not drag.dragCursor(action).isNull()
        assert drag.pixmap().cacheKey()==pix.cacheKey() and drag.hotSpot()==QPoint(5,7) and drag.mimeData() is mime
        assert manager.frames.cache_info().currsize <= 3
        for ratio in (1,1.25,1.5,2):
            cursor,hot,_ = manager.frames('zoom-in', round(32*ratio), ratio)[0]
            assert cursor.pixmap().width()==round(32*ratio) and cursor.pixmap().devicePixelRatioF()==ratio
            assert cursor.hotSpot()==QPoint(round(hot.x()/ratio),round(hot.y()/ratio))
        service.apply(None)
        assert not manager.timer.isActive() and not tile.testAttribute(Qt.WA_SetCursor), (manager.role,tile.cursor().shape())
        tile.setCursor(Qt.OpenHandCursor)
        app.sendEvent(tile,QEvent(QEvent.Enter))
        assert tile.cursor().shape() == Qt.OpenHandCursor
    finally:
        manager.close()
        owner.deleteLater()


def check_grokbot(service, styles, checks):
    assert all(style.name.casefold() not in LEGACY_GROKBOT for style in styles)
    pair = [style for style in styles if style.name in GROKBOT_CURSORS]
    if not pair:
        return  # The release workflow can build without the local cursor payload.
    assert {style.name for style in pair} == set(GROKBOT_CURSORS)
    sizes = (96,32,40,48,64,16,24,128,144,192)
    for style in pair:
        _, mapping, files = read_pack(style.source)
        assert set(mapping) == set(ROLES) and b'canvas=32' in files['pack.ini'].splitlines()
        assert {name for name in files if name.startswith('op-')} == {operation_file(role) for role in OPERATIONS}
        marks = set()
        for role, name in mapping.items():
            data = files[name]
            frames = next(payload[4:] for kind, payload in chunks(data[12:])
                          if kind == b'LIST' and payload[:4] == b'fram')
            _, first_frame = next(chunks(frames))
            anchor = struct.unpack_from('<2H',first_frame,10+16*sizes.index(96))
            for kind, frame in chunks(frames):
                assert kind == b'icon' and struct.unpack_from('<3H',frame) == (0,2,len(sizes))
                for index, size in enumerate(sizes):
                    width, height, _, _, x, y = struct.unpack_from('<4B2H',frame,6+16*index)
                    assert (width,height)==(size,size) and (x,y)==tuple(a*size//96 for a in anchor)
            image = pointer_image(data, size=96)
            fill = '#000000' if style.name == GROKBOT_CURSORS[0] else '#2a92fe'
            for size in sizes:
                k=size/96
                hx,hy=(v*size//96 for v in anchor)
                first=pointer_image(data,size)
                animated=pointer_image(data,size,frame_index=7)
                assert first.pixelColor(hx,hy).alpha()>=100, (role,size)
                assert first.pixelColor(hx,hy)==animated.pixelColor(hx,hy), (role,size)
                diameter=round(54*k)
                phase=(diameter%2)/2
                cx,cy=(round(v*k-phase)+phase-.5 for v in (68,66))
                radius=27*k
                occupied=[(x,y) for y in range(size) for x in range(size) if first.pixelColor(x,y).alpha()>=128]
                disk=[x for x,y in occupied if y==round(cy) and abs(x-cx)<=radius+.5]
                assert abs(max(disk)-min(disk)+1-diameter)<=(0 if size==32 else 1), (style.name,role,size,disk)
                pixels=[(x,y) for x,y in occupied if (x-cx)**2+(y-cy)**2>(radius+.8)**2]
                xs,ys=zip(*pixels)
                longest=max(max(xs)-min(xs)+1,max(ys)-min(ys)+1)
                assert abs(longest-diameter)<=(0 if size==32 else 1), (style.name,role,size,longest)
                if size==96:
                    marks.add(tuple((x,y,first.pixelColor(x,y).rgba()) for x,y in pixels))
                    assert all(image.pixelColor(round(cx)+x,round(cy)+15).name()==fill for x in (-3,0,3))
                # Inspect the bare lower arc, away from the eyes and the role mark.
                edge=[first.pixelColor(x,y) for x in range(math.ceil(cx-.65*radius),math.floor(cx+.65*radius)+1)
                      for y in range(math.floor(cy+.69*radius),min(size,math.ceil(cy+radius+2)))]
                assert any(0<c.alpha()<255 for c in edge), (style.name,role,size)
                assert all(c.name()==fill for c in edge if 0<c.alpha()<255), (style.name,role,size)
                if size==32 and role=='Arrow':
                    xs,ys=zip(*occupied)
                    assert (max(xs)-min(xs)+1,max(ys)-min(ys)+1)==(32,28)
                    lower_arc=[first.pixelColor(x,y) for x in range(size) for y in range(math.ceil(cy),size)
                               if math.hypot(x-cx,y-cy)<radius+2]
                    assert sum(15<p.alpha()<240 for p in lower_arc)>=32
                    # Faint, disconnected pixels two pixels away from the nib
                    # were visible on contrasting backgrounds in the old pack.
                    for y in range(size):
                        for x in range(size):
                            if math.hypot(x-cx,y-cy)<=radius+3 or not first.pixelColor(x,y).alpha():
                                continue
                            assert any(first.pixelColor(xx,yy).alpha()>=128
                                       for xx in range(max(0,x-1),min(size,x+2))
                                       for yy in range(max(0,y-1),min(size,y+2)))
            if role in ('Arrow','AppStarting','Wait'):
                rainbow = pointer_image(data, size=64, frame_index=7)
                hues = {color.hue()//24 for y in range(64) for x in range(64)
                        if (color:=rainbow.pixelColor(x,y)).alpha()>150 and color.saturation()>100}
                assert len(hues) >= 4, (style.name,role,hues)
            if role in ('Crosshair','No','Pin'):
                effect = pointer_image(data,size=96,frame_index=7)
                cx,cy = 67.5,65.5
                outside = [(x,y) for y in range(96) for x in range(96)
                           if 29**2<(x-cx)**2+(y-cy)**2<44**2]
                assert sum(image.pixelColor(x,y).alpha()<12 and effect.pixelColor(x,y).alpha()>45
                           for x,y in outside)>24, (style.name,role)
        assert len(marks) == 16  # Arrow and AppStarting share the normal pointing mark.
        shapes = set()
        for role in OPERATIONS:
            frames, steps = operation_frames(files[operation_file(role)])
            assert len(steps) == 12 and len(frames) > 1
            for size in sizes:
                first,hot = frame_image(frames[0],size)
                k = size/96
                assert first.pixelColor(hot).alpha() >= 100
                lower=[first.pixelColor(round(x*k-.5),round(y*k-.5)) for x in (58,64,68,73,77) for y in (78,81,84)]
                assert any(c.alpha()==255 and c.name()==fill for c in lower), (style.name,role,size)
                for frame in (frames[1], frames[-1]):
                    moving,click = frame_image(frame,size)
                    assert click == hot and first.pixelColor(hot) == moving.pixelColor(click)
                if size == 32:
                    shapes.add(first.constBits().asstring(first.byteCount()))
        assert len(shapes) == 9

    system = service.system
    original = system.read()
    legacy = {'': ('GrokBot-Soft-Pointer',1), 'Arrow': (r'C:\unmanaged\arrow.ani',2)}
    system.values = legacy.copy()
    service.migrate_grokbot()
    assert system.read() == legacy
    for previous, expected in (('GrokBot-Soft-Pointer',GROKBOT_CURSORS[0]),('柔光球形 · 黑色',GROKBOT_CURSORS[0]),
                               ('柔光球形 · 蓝色',GROKBOT_CURSORS[1]), *((name,name) for name in GROKBOT_CURSORS)):
        system.pixels = 32
        system.values = {'':(previous,1), 'Arrow':(str(service.library/'bundled'/'previous'/'arrow.ani'),2)}
        with patch.object(system, 'apply', wraps=system.apply) as applied:
            service.migrate_grokbot()
            service.migrate_grokbot()
            applied.assert_called_once()
        active = system.read()
        assert active[''][0] == expected
        assert system.pixels == 32 and service.size_percent() == 100
        assert all(Path(active[role][0]).is_file() for role in ROLES)
    old_folder = service.library/'bundled'/'previous-canvas'
    old_folder.mkdir()
    for old_base in (96,48):
        (old_folder/'pack.ini').write_text(f'canvas={old_base}\n',encoding='utf8')
        for style in pair:
            for percent in (50,100,125,150):
                system.values = {'':(style.name,1), 'Arrow':(str(old_folder/'arrow.ani'),2)}
                system.pixels = old_base*percent//100
                service.migrate_grokbot()
                assert system.pixels==32*percent//100 and service.size_percent()==percent
                writes=len(system.size_writes)
                service.migrate_grokbot()
                assert len(system.size_writes)==writes and system.read()[''][0]==style.name
    for percent,pixels in ((50,16),(125,40),(150,48),(100,32)):
        service.set_size_percent(percent)
        assert system.pixels == pixels and service.size_percent()==percent
    service.apply(None)
    assert system.pixels == 32 and service.size_percent()==100
    for pixels in (16,24,32,40,48,64,72):
        system.pixels = pixels
        writes = len(system.size_writes)
        for choice in (*pair,None):
            service.apply(choice)
            assert system.pixels == pixels and len(system.size_writes) == writes
    system.values = {'':(pair[0].name,1),'Arrow':(str(old_folder/'arrow.ani'),2)}
    system.pixels = 48
    before = system.read()
    with patch.object(system,'_size_parameter',wraps=system._size_parameter) as size_api:
        def fail_size(action,value,flags):
            if action == 0x2029 and value==32:
                raise OSError('simulated size change failure')
            return MemoryCursorSystem._size_parameter(system,action,value,flags)
        size_api.side_effect = fail_size
        try:
            service.apply(pair[0])
        except OSError as error:
            assert 'simulated' in str(error)
        else:
            raise AssertionError('Cursor size change failure was not reported')
    assert system.read()==before and system.pixels==48
    service.apply(None)
    assert system.pixels==32
    check_operation_widgets(service, pair)
    system.values = original
    checks.append('At 100 percent the GrokBot arrow and ball measure 18 px each and occupy 32 x 28 px together inside a standard 32 px cursor. Both palettes retain 17 roles, 9 distinct application operations, ten native resolutions and fixed hotspots.')
    checks.append('Switching GrokBot palettes and restoring preserves the Windows base without writes. Existing 48/96 px installations migrate their selected percentage once and roll back on a failed migration.')
    checks.append('Both GrokBot cursor palettes have solid RGB through their antialiased edges for all 17 roles. Radar, alert and notification animation frames still draw their separate rings.')
    checks.append('Dock handles all nine local roles, changes and restores the actual widget cursor, and uses native-resolution drag feedback without changing the original payload or drop semantics.')


def run(api, runtime, app, output, checks):
    from dock_extras import DockQuickSettings
    from quick_actions import DEFAULT_ORDER, normalize_order
    from settings_catalog import CURSORS, NOTIFICATIONS, PAGE_GROUPS
    from settings_dialog import SettingsDialog

    assert dict(PAGE_GROUPS)['Windows 界面'][-2:] == (NOTIFICATIONS, CURSORS)
    prior_order = [key for key in reversed(DEFAULT_ORDER) if key != 'cursor_styles']
    migrated = normalize_order(prior_order)
    assert migrated.index('cursor_styles') == migrated.index('corners') + 1
    assert [key for key in migrated if key != 'cursor_styles'] == prior_order

    with TemporaryDirectory(prefix='bf-cursor-test-', dir=output) as directory:
        root = Path(directory)
        system = MemoryCursorSystem()
        soft_service = CursorStyles(root / 'soft-pointer-migration', MemoryCursorSystem())
        check_grokbot(soft_service, soft_service.styles(), checks)
        service = CursorStyles(root, system, local=root / 'user-schemes')
        styles = service.styles()
        amber, ice, *other_styles = styles
        assert [style.name for style in styles[:len(BUILTINS)]] == [name for name, _ in BUILTINS]
        assert {'【玻璃通透】Spirit', '【玻璃通透】Tinted Glass', '【动态个性】Future',
                '【圆润几何】Layan White', '【圆润几何】Phinger Light'} <= {style.name for style in styles}
        assert [style.title for style in styles[:len(BUILTINS)]] == [
            'Bibata 琥珀', 'Bibata 冰白', 'Spirit 玻璃', 'Tinted Glass', 'Future 动态', 'Layan 白色', 'Phinger 浅色']
        assert len({style.title for style in styles}) == len(styles)
        assert all('【' not in style.title and style.title.casefold() not in LEGACY_GROKBOT for style in styles)
        for style in other_styles:
            name, roles, _ = read_pack(style.source)
            assert name == style.name and 'Arrow' in roles
        _, mapping, files = read_pack(amber.source)
        assert set(mapping) == set(ROLES)
        assert mapping['AppStarting'].endswith('.ani') and mapping['Wait'].endswith('.ani')

        incoming = root / 'download'
        incoming.mkdir()
        (incoming / 'normal.cur').write_bytes(files[mapping['Arrow']])
        (incoming / 'person.cur').write_bytes(files[mapping['Person']])
        (incoming / 'pin.cur').write_bytes(files[mapping['Pin']])
        source = incoming / 'Install.inf'
        source.write_text(r'''
[Wreg]
HKCU,"Control Panel\Cursors",Person,0x00020000,"%10%\%person%"
HKCU,"Control Panel\Cursors",Arrow,0x00020000,"%10%\normal.cur"
HKCU,"Control Panel\Cursors",Pin,0x00020000,"%10%\%pin%"
HKCU,"Control Panel\Cursors",CursorBaseSize,0x00010001,999
HKLM,"Control Panel\Cursors",Arrow,0x00020000,"missing.cur"
[Strings]
SCHEME_NAME="本地方案"
person="person.cur"
pin="pin.cur"
''', encoding='utf-8-sig')
        imported = service.import_style(source)
        assert service.import_style(source) == imported
        assert imported.source.parent.is_relative_to(service.library)
        _, parsed, _ = read_pack(imported.source)
        assert parsed == {'Person': 'person.cur', 'Arrow': 'normal.cur', 'Pin': 'pin.cur'}
        for file in incoming.iterdir():
            file.unlink()
        choices = service.styles()
        assert len(choices) == len(styles) + 1 and set(choices) == {*styles, imported}

        original = system.read()
        system.fail_reload = True
        try:
            service.apply(amber)
        except OSError as error:
            assert 'simulated' in str(error)
        else:
            raise AssertionError('Reload failure must be reported')
        assert system.read() == original
        assert len(list((service.library / 'bundled').iterdir())) == 1

        with patch.object(runtime, 'cursor_styles', service):
            main = SettingsDialog(runtime.tray, api)
            quick = DockQuickSettings(runtime.dock.extras)
            menu = QMenu()
            try:
                main.focus_setting('@cursors')
                assert main.tabs.currentIndex() == CURSORS
                from desktop_panel_tests import wait_for
                page = main.findChild(CursorStylePanel)
                wait_for(app, lambda: page._preview_job is None, seconds=8)
                assert page.current.text().endswith('Windows 当前方案')
                assert page.choices.count() == len(choices)
                assert [page.choices.itemText(index) for index in range(len(choices))] == [
                    style.title for style in choices]
                assert all(not icon.pixmap().isNull() for preview in page.previews for icon in preview[:-1])
                assert page.operation_choices.isHidden()
                original_scheme = system.read()
                assert page.size_field.value() == 100
                slider = page.size_control.slider
                slider.setSliderDown(True)
                slider.setValue(50)
                assert system.size_writes == [] and page.size_field.value()==50
                preview = page.previews[0][0].pixmap()
                assert round(preview.width()/preview.devicePixelRatioF()) == 16
                slider.setSliderDown(False)
                assert system.size_writes == [16]
                page.size_field.setValue(150)
                preview = page.previews[0][0].pixmap()
                assert round(preview.width()/preview.devicePixelRatioF()) == 48
                assert system.size_writes == [16,48] and system.read()==original_scheme
                page.size_field.setValue(123)
                resumed = CursorStyles(root,system,preferences=dict(service.preferences))
                assert resumed.size_percent()==123 and system.pixels==39
                with patch.object(service, 'save', return_value=False):
                    page.size_field.setValue(75)
                    assert system.pixels==39 and service.size_percent()==123
                    assert page.size_field.value()==123 and '失败' in page.status.text()
                system.pixels = 48  # External Windows changes take precedence over an old preference.
                page.refresh()
                assert page.size_field.value()==150 and system.size_writes[-1]==39
                page.size_field.setValue(100)
                page.choices.setCurrentIndex(1)
                wait_for(app, lambda: page._preview_job is None, seconds=8)
                page.apply_button.click()
                assert page.current.text().endswith(ice.title)
                page.restore_button.click()
                assert page.current.text().endswith('系统默认')
                assert system.read()[''][0] in (AERO_NAME, '')

                quick.refresh()
                tile = quick.tiles['cursor_styles']
                assert tile.isEnabled() and tile.value == '系统默认'
                for style in choices:
                    tile.click()
                    assert tile.value == style.title, (tile.value,style.title)
                    assert page.current.text().endswith(style.title)
                    if style.name == GROKBOT_CURSORS[0]:
                        preview_menu = QMenu()
                        add_tray_menu(preview_menu, runtime)
                        preview_menu.aboutToShow.emit()
                        assert preview_menu.actions()[0].text().endswith(style.title)
                        assert system.read()[''][0] == style.name
                        preview_menu.deleteLater()
                add_tray_menu(menu, runtime)
                menu.aboutToShow.emit()
                action = menu.actions()[0]
                assert action.isEnabled() and choices[-1].title in action.text()
                action.trigger()
                choices = service.styles()
                assert service.current(choices) == (None, '系统默认')
                action.trigger()
                assert service.current(choices)[0] == amber
                for role, name in mapping.items():
                    assert Path(system.read()[role][0]).read_bytes() == files[name]

                black = next((style for style in choices if style.name==GROKBOT_CURSORS[0]), None)
                if black:
                    page.choices.setCurrentText(black.title)
                    wait_for(app, lambda: page._preview_job is None, seconds=8)
                    assert page.choices.currentData()==black
                    for icon in page.previews[0]:
                        pix = icon.pixmap()
                        assert round(pix.width()/pix.devicePixelRatioF()) == 32
                    assert page.operation_choices.count()==len(OPERATIONS)
                    with patch('cursor_style_ui.read_pack',side_effect=AssertionError('archive reopened')):
                        for i,role in enumerate(OPERATIONS):
                            page.operation_choices.setCurrentIndex(i)
                            assert page.operation_choices.currentData()==role
                            for surface in page.surfaces:
                                assert surface.operation_caption.text()==OPERATIONS[role][0]
                                assert surface.icons[-1].cursor().pixmap().width()==surface.icons[-1].pixmap().width()
                main.show()
                app.processEvents()
                assert main.grab().save(str(output / 'cursor-styles-settings.png'))
            finally:
                main.close()
                main.deleteLater()
                quick.deleteLater()
                menu.deleteLater()
                app.processEvents()
    checks.append('mouse styles are navigable, preserve CUR/ANI bytes, import role names, cycle through settings and both menus to Windows defaults, and roll back on reload failure')
    checks.append('Cursor size previews on drag, commits on release, supports 50/100/150 percent, preserves the current scheme, restores exact percent on reopen, and rolls back on save failure.')
