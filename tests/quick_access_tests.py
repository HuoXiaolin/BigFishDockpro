"""Native capsule pointer cancellation and the two search entry points."""
import os
from pathlib import Path
import shutil
from unittest.mock import patch

from PyQt5.QtCore import QEvent, QEventLoop, QPoint, QPointF, QRect, Qt, QTimer
from PyQt5.QtGui import QContextMenuEvent, QKeyEvent, QMouseEvent, QPixmap
from PyQt5.QtWidgets import QApplication, QWidget


def mouse(app, widget, kind, local, screen=None, held=Qt.NoButton):
    if screen is None:
        screen = widget.mapToGlobal(local)
    button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
    app.sendEvent(widget, QMouseEvent(kind, QPointF(local), QPointF(screen), button, held, Qt.NoModifier))


def click(app, widget, point):
    mouse(app, widget, QEvent.MouseButtonPress, point, held=Qt.LeftButton)
    mouse(app, widget, QEvent.MouseButtonRelease, point)


def capsule_alt(api, runtime, app, checks):
    cfg = runtime.dock.cfg
    service = runtime.resources
    policy = runtime.click_policy
    try:
        with patch.dict(cfg, resource_enabled=True, resource_collapsed=True, resource_expand_mode='click',
                        resource_auto_hide=False, resource_fold='pill', resource_edge='free', resource_layout=[],
                        resource_app_fold='off', resource_edge_hide=False, resource_geometry_locked=False,
                        resource_compact_auto_width=False, resource_capsule_taskbar=False,
                        resource_edge_snap=False, resource_peer_snap=False, motion_enabled=False,
                        passthrough_alt_unlock=True, passthrough_mode='custom', resource_click_through=True), \
                patch('window_layers.alt_pressed', return_value=False) as alt:
            service.auto_compact = None
            service.sync()
            window = service.window
            app.processEvents()
            original = QRect(window.geometry())
            point = window.rect().center()
            start = window.mapToGlobal(point)
            far = start + QPoint(90, 60)
            policy.apply(window)
            assert window.testAttribute(Qt.WA_TransparentForMouseEvents)
            alt.return_value = True
            policy.update_pointer()
            assert not window.testAttribute(Qt.WA_TransparentForMouseEvents)
            mouse(app, window, QEvent.MouseButtonPress, point, start, Qt.LeftButton)
            assert window.press is not None
            alt.return_value = False
            policy.update_pointer()
            assert window.press is None and not window.liquid.down
            alt.return_value = True
            policy.update_pointer()
            mouse(app, window, QEvent.MouseMove, window.mapFromGlobal(far), far)
            assert window.geometry() == original and service.compact
            # Capture loss can also occur without a change in the Alt state.
            mouse(app, window, QEvent.MouseButtonPress, point, start, Qt.LeftButton)
            mouse(app, window, QEvent.MouseMove, window.mapFromGlobal(far), far)
            assert window.press is None and window.geometry() == original
            mouse(app, window, QEvent.MouseButtonPress, point, start, Qt.LeftButton)
            app.sendEvent(window, QEvent(QEvent.UngrabMouse))
            assert window.press is None and window.geometry() == original
            with patch.object(window, 'expand_from') as expand:
                click(app, window, point)
                mouse(app, window, QEvent.MouseMove, window.mapFromGlobal(far), far)
                expand.assert_called_once_with(point)
            assert window.geometry() == original
            mouse(app, window, QEvent.MouseButtonPress, point, start, Qt.LeftButton)
            mouse(app, window, QEvent.MouseMove, window.mapFromGlobal(far), far, Qt.LeftButton)
            assert window.geometry().topLeft() == original.topLeft() + QPoint(90, 60)
            mouse(app, window, QEvent.MouseButtonRelease, window.mapFromGlobal(far), far)
            assert window.press is None and cfg['resource_layout']
            assert window.geometry().topLeft() == original.topLeft() + QPoint(90, 60)
            checks.append('Alt capsule gesture: releasing Alt before mouse-up cancels the press. Hover cannot move it; lost capture clears it; ordinary clicks and held drags still work.')
    finally:
        service.auto_compact = None
        service.sync()
        api.save_config(cfg)


def catalog_filter(root, checks):
    from app_quick_catalog import assemble

    binary = Path(os.environ['WINDIR'], 'System32', 'where.exe')
    first = Path(root, 'viewer.exe')
    alias = Path(root, 'viewer-alias.lnk')
    runtime = Path(root, 'vc_redist.x64.exe')
    icon_only = Path(root, 'only-in-uninstall.exe')
    for path in (first, runtime, icon_only):
        shutil.copyfile(binary, path)
    document = Path(root, 'README.pdf')
    for filename in (document, alias, Path(root, 'Fake.exe'), Path(root, 'Launch.cmd')):
        filename.touch()
    rows = [
        dict(name='Viewer', path=str(first)),
        dict(name='Viewer', path=str(Path(root, 'removed.exe'))),
        dict(name='Viewer - Fixed Icon', path=str(alias)),
        dict(name='Documentation', path=str(document)),
        dict(name='Open Release Notes', path=str(first), arguments=f'"{document}"'),
        dict(name='Workspace', path=root),
        dict(name='Website', path='https://example.test'),
        dict(name='Fake executable', path=str(Path(root, 'Fake.exe'))),
        dict(name='Launch Script', path=str(Path(root, 'Launch.cmd'))),
        dict(name='Microsoft Visual C++ 2015–2022 Redistributable (x64)', path=str(runtime)),
    ]
    shell = {'apps': [
        {'Name': 'Viewer', 'AppID': str(first)},
        {'Name': 'Removed', 'AppID': str(Path(root, 'removed.exe'))},
        {'Name': 'Administrative Tools', 'AppID': 'Microsoft.Windows.AdministrativeTools'},
        {'Name': 'Packaged viewer', 'AppID': 'Example.Viewer_abc!App'},
        {'Name': 'Removed Store app', 'AppID': 'Example.Removed_abc!App'},
    ], 'packages': [{'family': 'Example.Viewer_abc', 'directory': root}]}
    installs = [('Viewer', 20261201000000, str(first), root),
                ('Registry icon only', 20261130000000, str(icon_only), root)]
    with patch('shortcut_targets.lnk_metadata', return_value={'path': str(first), 'arguments': '--quiet'}), \
            patch('app_quick_catalog.common_windows_tools', return_value=[]):
        catalog = assemble(rows, shell, installs, lambda: False, programs=[
            dict(name='Registered Viewer', path=str(first)), dict(name='Visual C++ Runtime', path=str(runtime))])
    assert {row['name'] for row in catalog} == {'Viewer', 'Packaged viewer'}, catalog
    real = next(row for row in catalog if row['name'] == 'Viewer')
    assert real['path'] == str(first) and real['_elevated'] and real['_installed'] == 20261201000000
    checks.append('App Search keeps one valid local or registered packaged launcher and filters stale links, book/document and web shortcuts, folders, scripts, installers, runtime dependencies and uninstall-only icons.')


def system_catalog(root, checks):
    from app_catalog import common_windows_tools, launch_identity, merge_items
    from app_quick_catalog import APPS_FOLDER, assemble, matches, words

    source = Path(os.environ['WINDIR'], 'System32', 'where.exe')
    windows = Path(root, 'Quick Search Windows')
    system = windows / 'System32'
    system.mkdir(parents=True)
    for path in (windows/'explorer.exe', system/'control.exe', system/'mmc.exe', system/'perfmon.exe', system/'resmon.exe'):
        shutil.copyfile(source, path)
    console = system/'compmgmt.msc'
    console.touch()
    console_link = dict(name='Computer Management', path=str(system/'mmc.exe'), arguments=f'/s "{console}"')
    settings_id = 'windows.immersivecontrolpanel_cw5n1h2txyewy!microsoft.windows.immersivecontrolpanel'
    shell = {'apps': [{'Name': 'Settings', 'AppID': settings_id}]}
    rows = [console_link, dict(name='Control Panel', path=str(system/'control.exe')),
            dict(name='Computer Management', path=str(console), arguments='/s'),
            dict(name='Resource Monitor', path=str(system/'perfmon.exe'), arguments='/res'),
            dict(name='My Folder', path=str(windows/'explorer.exe'), arguments='/select,notes.txt'),
            dict(name='Settings subpage', path='ms-settings:display'), dict(name='Downloads', path='shell:Downloads')]
    with patch.dict(os.environ, WINDIR=str(windows)), patch('app_quick_catalog.registered_shell_command', return_value=True):
        result = assemble(rows, shell, [], lambda: False)
        apps = {row['_identity']: row for row in result}
        assert len(apps) == len(result) == 5, [row['name'] for row in result]
        control = apps['windows', 'control']
        assert control['_elevated'] and control['_directory'] == str(system)
        assert all(matches(control['_search'], words(query)) for query in ('控制面板', 'Control Panel', 'control.exe'))
        assert matches(apps['windows','compmgmt']['_search'], words('compmgmt.msc'))
        assert launch_identity(console_link) == launch_identity(str(console)) == ('windows', 'compmgmt')
        assert apps['windows','settings']['path'] == APPS_FOLDER + settings_id
        assert launch_identity('ms-settings:') == apps['windows','settings']['_identity']
        shell_pin = next(row for row in common_windows_tools() if row['name'] == '控制面板')
        assert merge_items([shell_pin], [control])[1:] == (0, 1, 0)
        fallback = assemble([], {}, [], lambda: False)
        assert next(row for row in fallback if row['name'] == 'Windows 设置')['path'] == 'ms-settings:'
        with patch('app_quick_catalog.registered_shell_command', return_value=False):
            assert 'Windows 设置' not in [row['name'] for row in assemble([], {}, [], lambda: False)]
    checks.append('App Search verifies native system tools, finds Control Panel by name or command, merges existing Shell pins, MMC and packaged aliases, and omits absent tools, folders and unregistered protocols.')


def app_search(api, runtime, app, root, output, checks):
    from app_quick_catalog import assemble, search_form
    from desktop_panel_tests import wait_for
    from settings_effects import save_changes
    from ui_style import AlignedMenu

    dock = runtime.dock
    cfg = dock.cfg
    catalog_filter(root, checks)
    system_catalog(root, checks)
    rows = []
    installs = []
    for name, filename, date in [('Photo Toolkit', 'photo.exe', 20261130000000),
                                 ('Visual Studio Code', 'code.exe', 20261125000000),
                                 ('压缩文件管理器', 'compress.exe', 0)]:
        target = Path(root) / filename
        shutil.copyfile(Path(os.environ['WINDIR'], 'System32', 'where.exe'), target)
        rows.append(dict(name=name, path=str(target)))
        installs.append((name, date, str(target), str(target.parent)))
    shell = {'apps':[{'Name':'照片编辑器', 'AppID':'example_family!App'}],
             'packages':[{'family':'example_family', 'installed':'20261201113502', 'directory':root}]}
    catalog = assemble(rows, shell, installs, lambda: False)
    catalog = [row for row in catalog if row['name'] in {'Photo Toolkit','Visual Studio Code','压缩文件管理器','照片编辑器'}]
    assert len(catalog)==4
    extra = ['Audacity', 'Blender', 'Firefox', 'Git', 'KeePassXC', 'Notepad',
             'PowerShell', 'Telegram', 'VLC', 'Windows Terminal', 'XnView', 'Zen']
    for name in extra:
        path = Path(root, name+'.exe')
        catalog.append(dict(name=name,path=str(path),_identity=('target',str(path),''),
                            _search=search_form(name),_installed=20261001000000,_directory=root,_elevated=True))
    assets = Path(api.APP_DIR, 'docs', 'demo-assets')
    def icon(row, size, *, cache_result=True):
        pixmap = QPixmap(str(assets/(row['name'].split(' ')[0].casefold()+'.png')))
        return pixmap if not pixmap.isNull() else app.windowIcon().pixmap(size)
    def settle_focus():
        loop = QEventLoop()
        QTimer.singleShot(100, loop.quit)
        loop.exec_()
    was_visible = dock.isVisible()
    try:
        with patch.dict(cfg, items=[], dock_app_search=False, passthrough_mode='none'), \
                patch('app_quick_search.discover', return_value=catalog), \
                patch.object(dock.icons, 'for_entry', side_effect=icon):
            dock.reload()
            assert 'app_search' not in dock.extras.rects()
            assert save_changes(runtime.tray, api, {'dock_app_search':True})
            dock.show()
            app.processEvents()
            button = dock.extras.rects()['app_search'].center().toPoint()
            assert dock.extras.hit(button) == 'app_search'
            click(app, dock, button)
            popup = dock.extras.app_search
            wait_for(app, lambda: popup.isVisible() and popup.grid.count()==16)
            QApplication.setActiveWindow(popup)
            screen = QApplication.screenAt(dock.mapToGlobal(button))
            assert (popup.geometry().center()-screen.geometry().center()).manhattanLength()<=2
            labels=[popup.grid.item(index).text() for index in range(16)]
            assert [name for name in labels if name.isascii()]==sorted([name for name in labels if name.isascii()],key=str.casefold)
            rects=[popup.grid.visualItemRect(popup.grid.item(index)) for index in range(16)]
            assert all(rect.top()==rects[0].top() for rect in rects[:8])
            assert rects[8].top()>rects[0].top() and rects[8].left()==rects[0].left(),rects[:9]
            popup.order.showPopup()
            settle_focus()
            assert popup.isVisible() and popup.order.view().isVisible()
            popup.order.hidePopup()
            QApplication.setActiveWindow(popup)
            popup.order.setCurrentIndex(popup.order.findData('installed'))
            assert popup.grid.item(0).text()=='照片编辑器'
            assert popup.grid.item(15).text()=='压缩文件管理器'
            popup.query.setText('ＶＳＣ')
            assert popup.grid.count()==1 and popup.grid.item(0).text()=='Visual Studio Code'
            popup.query.setText('照片')
            assert popup.grid.count()==1 and popup.grid.item(0).text()=='照片编辑器'
            popup.query.setText('vstu cod')
            assert popup.grid.count()==1
            app.processEvents()
            grid = popup.grid
            hit = grid.visualItemRect(grid.item(0)).center()
            assert grid.viewport().rect().contains(hit)
            menu_focus = []
            def close_menu():
                menu = QApplication.activePopupWidget()
                menu_focus.append(popup.isVisible() and isinstance(menu, AlignedMenu))
                if menu:
                    menu.close()
            QTimer.singleShot(90, close_menu)
            popup.open_menu(hit)
            assert menu_focus == [True] and popup.isVisible()
            QApplication.setActiveWindow(popup)
            def choose(label):
                dispatched = []
                def select(menu, _):
                    action = next(a for a in menu.actions() if a.text()==label)
                    assert action.isEnabled()
                    dispatched.append(action.text())
                    return action
                with patch.object(AlignedMenu, 'exec_', new=select):
                    app.sendEvent(grid.viewport(), QContextMenuEvent(QContextMenuEvent.Mouse, hit,
                                                                    grid.viewport().mapToGlobal(hit)))
                assert dispatched==[label]
            choose('固定到 Dock 栏')
            assert len(cfg['items'])==1 and Path(cfg['items'][0]['path']).name=='code.exe',(cfg['items'],popup.status.text())
            choose('取消固定到 Dock 栏')
            assert not cfg['items'] and Path(root, 'code.exe').is_file()
            with patch('external_launch.startfile') as launch:
                choose('打开软件安装位置')
                launch.assert_called_once_with(root)
                choose('以管理员身份运行')
                assert launch.call_args.args[3]=='runas'
                assert not popup.isVisible()
            click(app, dock, button)
            wait_for(app, popup.isVisible)
            assert popup.order.currentData()=='name' and not popup.query.text()
            app.sendEvent(popup.query,QKeyEvent(QEvent.KeyPress,Qt.Key_Escape,Qt.NoModifier))
            assert not popup.isVisible()
            assert popup.grid.count()==0 and not popup.icon_cache and not popup.loaded_rows
            click(app, dock, button)
            wait_for(app, popup.isVisible)
            QApplication.setActiveWindow(popup)
            other = QWidget(None, Qt.Window)
            try:
                other.show()
                QApplication.setActiveWindow(other)
                settle_focus()
                assert not popup.isVisible(), (QApplication.activeWindow(), QApplication.activePopupWidget(),
                                               popup.focus_check.isActive(), popup.isActiveWindow())
            finally:
                other.close()
                other.deleteLater()
            click(app, dock, button)
            wait_for(app, popup.isVisible)
            QApplication.setActiveWindow(popup)
            popup.query.setText('not installed')
            assert popup.grid.count() == 0
            popup.query.clear()
            wait_for(app,lambda:popup.grid.item(0).data(Qt.UserRole+1))
            assert popup.grab().save(str(output/'dock-app-search.png'))
            with patch.object(dock,'launch',return_value=True) as launch:
                first=grid.item(0)
                point=grid.visualItemRect(first).center()
                assert grid.itemAt(point) is first, (point, grid.visualItemRect(first), grid.viewport().rect(), grid.count())
                click(app, grid.viewport(), point)
                assert launch.call_count==1, (grid.isVisible(),grid.isEnabled(),grid.updatesEnabled(),grid.viewport().updatesEnabled(),
                                               grid.viewport().isVisible(),grid.viewport().geometry(),point,grid.currentRow(),popup.geometry())
                assert not popup.isVisible()
            click(app, dock, button)
            wait_for(app, popup.isVisible)
            popup.scanned(assemble([], {}, [], lambda: False))
            popup.query.setText('Control Panel')
            assert [grid.item(i).text() for i in range(grid.count())] == ['控制面板']
            popup.query.setText('控制面板')
            with patch.object(dock, 'launch', return_value=True) as launch:
                popup.query.returnPressed.emit()
                assert launch.call_args.args[0]['_identity'] == ('windows', 'control') and not popup.isVisible()
            checks.append('Dock app search: optional button, Windows install-date ordering, fuzzy English and Chinese filtering, native launch click closes the popup, pin/unpin preserves files, location and elevation route correctly.')
            checks.append('App Search closes on another window receiving focus, keeps the sorting popup and app context menu interactive, and reopens from the Dock.')
    finally:
        if dock.extras.app_search:
            dock.extras.app_search.dispose()
            dock.extras.app_search = None
        if not was_visible:
            dock.hide()
        dock.reload()
        api.save_config(cfg)


def card_search(api, runtime, app, root, output, checks):
    cfg = runtime.dock.cfg
    manager = runtime.panels
    fixtures = []
    for identity, name, filename in [('apps','应用','Topo Viewer.exe'),
                                     ('documents','文档','Topo 项目说明.txt'),
                                     ('images','图片','示意图.png')]:
        path = Path(root) / filename
        path.touch()
        fixtures.append((dict(id=identity,name=name,geometry=[60,60,510,320],collapsed=identity=='documents'),
                         dict(path=str(path),name=filename,panel=identity,source='manual',pinned=False)))
    try:
        with patch.dict(cfg, panel_enabled=True, panels_visible=True, desktop_auto_sort=False, merged_panels=False,
                        disabled_categories=[], desktop_panels=[model for model,_ in fixtures],
                        desktop_entries=[row for _,row in fixtures]):
            manager.apply_settings()
            app.processEvents()
            panel = manager.windows['apps']
            panel.query.setText('topo')
            app.processEvents()
            tree = panel.search_results
            assert tree.isVisible() and not panel.list.isVisible()
            assert tree.topLevelItemCount()==2
            assert [tree.topLevelItem(i).text(0).split()[0] for i in range(2)]==['应用','文档']
            assert all(tree.topLevelItem(i).childCount()==1 for i in range(2))
            assert panel.grab().save(str(output/'desktop-card-search.png'))
            with patch.object(panel.dock,'launch') as launch:
                tree.setCurrentItem(tree.topLevelItem(1).child(0))
                panel.query.returnPressed.emit()
                launch.assert_called_once_with(str(Path(root)/'Topo 项目说明.txt'),source='file_open')
            panel.query.clear()
            assert panel.list.isVisible() and not tree.isVisible() and panel.list.count()==1
            checks.append('Desktop card search shows results grouped by source, opens a match from a collapsed card, and restores the current card when cleared.')
    finally:
        manager.apply_settings()
        api.save_config(cfg)


def run(api, runtime, app, root, output, checks):
    capsule_alt(api,runtime,app,checks)
    app_search(api,runtime,app,root,output,checks)
    card_search(api,runtime,app,root,output,checks)
