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


def check_grokbot(service, styles, checks):
    assert all(style.name.casefold() not in LEGACY_GROKBOT for style in styles)
    pair = [style for style in styles if style.name in GROKBOT_CURSORS]
    if not pair:
        return  # The release workflow can build without the local cursor payload.
    assert {style.name for style in pair} == set(GROKBOT_CURSORS)
    sizes = (96,32,40,48,64,16,24,128,144,192)
    for style in pair:
        _, mapping, files = read_pack(style.source)
        assert set(mapping) == set(ROLES) and b'canvas=48' in files['pack.ini'].splitlines()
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
            cx,cy = anchor[0]+49,anchor[1]+34
            chord = [x for x in range(cx-20,cx+21) if image.pixelColor(x,cy).alpha() > 127]
            assert chord == list(range(cx-17,cx+19)), (style.name,role,chord)
            fill = '#000000' if style.name == GROKBOT_CURSORS[0] else '#2a92fe'
            assert all(image.pixelColor(cx+x,cy+11).name()==fill for x in (-3,0,3))
            mark = tuple(image.pixelColor(x,y).rgba() for y in range(39) for x in range(43))
            marks.add(mark)
            for size in sizes:
                hx,hy = (a*size//96 for a in anchor)
                first = pointer_image(data,size)
                animated = pointer_image(data,size,frame_index=7)
                assert first.pixelColor(hx,hy).alpha() >= 100, (role,size)
                assert first.pixelColor(hx,hy) == animated.pixelColor(hx,hy)
                # Only the pointing mark is outside the neutral disk. Measure
                # its ink, not the transparent canvas, on each native DPI frame.
                k = size/96
                pixels = [(x,y) for y in range(size) for x in range(size)
                          if (x-hx-49*k)**2+(y-hy-34*k)**2 > (18*k+1)**2
                          and first.pixelColor(x,y).alpha()>=128]
                xs,ys = zip(*pixels)
                longest = max(max(xs)-min(xs),max(ys)-min(ys))+1
                assert abs(longest-36*k)<=(0 if size in (48,96) else 1), (style.name,role,size,longest)
                # The lower arc must carry the ball's RGB right through the
                # partially transparent edge, including the six-pixel ball at 16 px.
                cx,cy = hx+49*k,hy+34*k
                half_width = max(1,5*k)
                edge = [first.pixelColor(x,y)
                        for x in range(math.ceil(cx-half_width),math.floor(cx+half_width)+1)
                        for y in range(math.ceil(cy+15*k),min(size,math.floor(cy+22*k)+1))]
                assert any(0<c.alpha()<255 for c in edge), (style.name,role,size)
                assert all(c.name()==fill for c in edge if c.alpha()), (style.name,role,size)
                if size==48:
                    occupied=[(x,y) for y in range(size) for x in range(size) if first.pixelColor(x,y).alpha()>=128]
                    disk=[x for x,y in occupied if y==round(hy+34*k) and x>hx+15]
                    assert max(disk)-min(disk)+1==18, (style.name,role,disk)
                    if role=='Arrow':
                        xs,ys=zip(*occupied)
                        assert (max(xs)-min(xs)+1,max(ys)-min(ys)+1)==(34,28)
            if role in ('Arrow','AppStarting','Wait'):
                rainbow = pointer_image(data, size=64, frame_index=7)
                hues = {color.hue()//24 for y in range(64) for x in range(64)
                        if (color:=rainbow.pixelColor(x,y)).alpha()>150 and color.saturation()>100}
                assert len(hues) >= 4, (style.name,role,hues)
            if role in ('Crosshair','No','Pin'):
                effect = pointer_image(data,size=96,frame_index=7)
                cx,cy = anchor[0]+49,anchor[1]+34
                outside = [(x,y) for y in range(96) for x in range(96)
                           if 20**2<(x-cx)**2+(y-cy)**2<33**2]
                assert sum(image.pixelColor(x,y).alpha()<12 and effect.pixelColor(x,y).alpha()>45
                           for x,y in outside)>24, (style.name,role)
        assert len(marks) == 16  # Arrow and AppStarting share the normal pointing mark.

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
        assert system.pixels == 48 and service.size_percent() == 100
        assert all(Path(active[role][0]).is_file() for role in ROLES)
    old_folder = service.library/'bundled'/'previous-96'
    old_folder.mkdir()
    (old_folder/'pack.ini').write_bytes(b'canvas=96\n')
    for style in pair:
        for percent in (50,100,125,150):
            system.values = {'':(style.name,1), 'Arrow':(str(old_folder/'arrow.ani'),2)}
            system.pixels = 96*percent//100
            service.migrate_grokbot()
            assert system.pixels==48*percent//100 and service.size_percent()==percent
            writes=len(system.size_writes)
            service.migrate_grokbot()
            assert len(system.size_writes)==writes and system.read()[''][0]==style.name
    for percent,pixels in ((50,24),(150,72),(100,48)):
        service.set_size_percent(percent)
        assert system.pixels == pixels and service.size_percent()==percent
    service.apply(None)
    assert system.pixels == 32 and service.size_percent()==100
    before = system.read()
    with patch.object(system,'_size_parameter',wraps=system._size_parameter) as size_api:
        def fail_size(action,value,flags):
            if action == 0x2029 and value==48:
                raise OSError('simulated size change failure')
            return MemoryCursorSystem._size_parameter(system,action,value,flags)
        size_api.side_effect = fail_size
        try:
            service.apply(pair[0])
        except OSError as error:
            assert 'simulated' in str(error)
        else:
            raise AssertionError('Cursor size change failure was not reported')
    assert system.read()==before and system.pixels==32
    system.values = original
    checks.append('At 100 percent the compact GrokBot arrow and ball together occupy 34 x 28 px. Both colors retain 18 px marks and balls for all 17 roles, ten native resolutions, stable hotspots and rainbow frames. Migration from 32 and 96 px bases preserves the selected percentage.')
    checks.append('Both GrokBot cursor palettes have solid RGB through their antialiased edges for all 17 roles. Radar, alert and notification animation frames still draw their separate rings.')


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
                page = main.findChild(CursorStylePanel)
                assert page.current.text().endswith('Windows 当前方案')
                assert page.choices.count() == len(choices)
                assert [page.choices.itemText(index) for index in range(len(choices))] == [
                    style.title for style in choices]
                assert all(not icon.pixmap().isNull() for preview in page.previews for icon in preview)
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
                    assert page.choices.currentData()==black
                    for icon in page.previews[0]:
                        pix = icon.pixmap()
                        assert round(pix.width()/pix.devicePixelRatioF()) == 48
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
