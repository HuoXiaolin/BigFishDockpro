"""Capture the first-run desktop widgets at their real positions on a private test desktop."""
import datetime
import json
import math
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/directory) for directory in ('app', 'tests', 'tools')]


def wallpaper(size, ratio):
    from PyQt5.QtCore import QPointF
    from PyQt5.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QRadialGradient
    width, height = size.width(), size.height()
    image = QImage(round(width*ratio), round(height*ratio), QImage.Format_RGB32)
    image.setDevicePixelRatio(ratio)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.scale(width, height)
    sky = QLinearGradient(0, 0, 1, .8)
    for at, color in ((0,'#b6e1ea'),(.46,'#88b6d3'),(1,'#7b85ad')):
        sky.setColorAt(at, QColor(color))
    painter.fillRect(0, 0, 1, 1, sky)
    glow = QRadialGradient(QPointF(.29,.27), .74)
    glow.setColorAt(0, QColor(224, 243, 229, 154))
    glow.setColorAt(1, QColor(224, 243, 229, 0))
    painter.fillRect(0, 0, 1, 1, glow)
    for start, end, top, bottom in (
        (.87,.25,'#a0cbd0','#859fbe'),(.98,.42,'#9fc7d2','#6c99b9'),
        (1.11,.58,'#8abbcb','#658eae'),(1.20,.73,'#81a9c0','#586f96')):
        curve = QPainterPath(QPointF(-.02,start))
        curve.cubicTo(.25,start+.15,.44,start-.29,.63,start-.31)
        curve.cubicTo(.83,start-.32,.88,end+.02,1.02,end)
        curve.lineTo(1.02,1.02);curve.lineTo(-.02,1.02);curve.closeSubpath()
        tint = QLinearGradient(0,start-.22,1,1)
        tint.setColorAt(0,QColor(top));tint.setColorAt(1,QColor(bottom))
        painter.fillPath(curve,tint)
    painter.end()
    return image


def run(output):
    from run_isolated_test import assert_isolated
    assert_isolated()
    import dock as api
    from PyQt5.QtCore import QRectF
    from PyQt5.QtGui import QColor, QImage, QPainter
    from PyQt5.QtTest import QTest
    from PyQt5.QtWidgets import QApplication
    from batch_import import BatchImporter
    from runtime_controller import RuntimeController
    from ui_style import apply_theme, shutdown_ui
    from desktop_spectrum import BANDS
    from resource_redesign_tests import fixtures
    output = Path(output);output.mkdir(parents=True,exist_ok=True)
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    screen = app.primaryScreen()
    bounds = screen.geometry()
    image = wallpaper(bounds.size(), screen.devicePixelRatio())
    stamp = datetime.datetime.now()
    assets = ROOT/'docs/demo-assets'
    artwork = ROOT/'assets/almanac/pictures/winter-3.jpg'
    windows = []
    with tempfile.TemporaryDirectory(prefix='bigfish-public-desktop-') as folder:
        root = Path(folder)
        api.CONFIG_DIR = str(root);api.CONFIG_PATH = str(root/'config.json');api.LOG_PATH = str(root/'dock.log')
        cfg = api.load_config()
        initial = api.initial_defaults(first_run=True)
        visual_keys = ('dock_material','theme','transparency','icon_size','resource_content_scale','resource_fold',
                       'panel_enabled','resource_enabled','clock_style','daily_picture_enabled','spectrum_style')
        assert all(cfg[key] == initial[key] for key in visual_keys)
        apply_theme(app,cfg['theme']=='light')
        entries = []
        for asset in json.loads((assets/'icons.json').read_text(encoding='utf-8')):
            path=root/(asset['key']+'.exe')
            path.touch()
            entries.append(dict(name=asset['name'], path=str(path), icon=str(assets/asset['file']),group='演示应用'))
        assert not cfg['items'], 'The gallery expects the shipping empty-Dock first-run state'
        cfg.update(desktop_entries=[dict(row, panel='apps', source='manual') for row in entries],
                   watermark_text='BigFishDock',resource_weather_cities=['示例市 · 云湾区'],
                   resource_agenda_events=[],flash_entries=[],sticky_notes=[],daily_picture_local_paths=[])
        api.save_config(cfg)
        public_wallpaper=root/'public-wallpaper.png'
        assert image.save(str(public_wallpaper))
        def demo_picture(view):
            if view.kind!='picture':
                return
            view.items=[dict(title='松间初雪',credit='项目内置节气插画 · 演示图片',date=stamp.strftime('%Y%m%d'),
                             picture=str(artwork),original=str(artwork),story='')]
            view.set_picture(QImage(str(artwork)));view.update_controls()
        with patch('wallpaper_source._source_for_monitor',return_value=(str(public_wallpaper),4,QColor('#88b6d3'),bounds,bounds)), \
             patch('resource_content.ContentView.refresh',demo_picture):
            dock=api.Dock(cfg,preview=True);tray=api.DockTray(dock);dock.tray=tray
            tray.importer=BatchImporter(dock,tray,api.save_config)
            runtime=tray.runtime=RuntimeController(dock,tray,api)
            try:
                if cfg['dock_visible']:
                    dock.reposition();dock.show()
                service=runtime.resources
                if service.extras:
                    service.extras.weather=[dict(name='示例市 · 云湾区',district='云湾区',located=True,
                                                 temperature=16,code=2,condition='多云',updated=stamp.timestamp())]
                if service.deck and cfg['resource_ai']:
                    row=fixtures()[0];row.update(plan='plus')
                    service.deck.accept(dict(type='ai',providers=[row]))
                service.latest['traffic']=dict(day=(3*2**30,480*2**20),month=(14*2**30,2*2**30),year=(105*2**30,17*2**30))
                runtime.layout.apply()
                if cfg['resource_auto_hide'] and service.window:
                    service.fold(True,automatic=True)
                QTest.qWait(420)
                if runtime.spectrum:
                    levels=[.04+.62*abs(math.sin(i*.16)*math.cos(i*.39))*(1-i/BANDS)**.7 for i in range(BANDS)]
                    runtime.spectrum.set_levels(levels)
                app.processEvents()
                # Grab only this process's known component widgets. No screen or shell capture.
                layers=[w for w,_,_ in runtime.visible_layers()]
                for w in list(runtime.watermarks.windows.values())+[runtime.spectrum]:
                    if w in layers:
                        layers.remove(w);layers.insert(0,w)
                for w in layers:
                    area=w.frameGeometry().translated(-bounds.topLeft())
                    if area.isEmpty() or not area.intersects(bounds.translated(-bounds.topLeft())):
                        continue
                    pixmap=w.grab()
                    if pixmap.isNull():
                        raise RuntimeError(type(w).__name__+' capture failed')
                    painter=QPainter(image);painter.drawPixmap(QRectF(area),pixmap,QRectF(pixmap.rect()));painter.end()
                    windows.append(dict(widget=type(w).__name__,rect=list(area.getRect())))
                required=[dock,service.window,runtime.daily_picture,runtime.time_windows.get('clock'),runtime.spectrum]
                assert all(w in layers for w in required if w is not None), windows
                assert any(w in layers for w in runtime.panels.windows.values())
                assert all(cfg[key]==initial[key] for key in visual_keys)
                assert image.save(str(output/'readme-desktop.png'))
                (output/'result.json').write_text(json.dumps(dict(passed=True,profile='first-run',pixels=[image.width(),image.height()],
                    style={key:cfg[key] for key in visual_keys},widgets=windows,source='isolated application widgets, public demo content'),
                    ensure_ascii=False,indent=2),encoding='utf-8')
            finally:
                runtime.close();dock.hide();shutdown_ui(app)
    return 0


if __name__=='__main__':
    try:
        sys.exit(run(sys.argv[-1]))
    except Exception:
        import traceback
        (Path(sys.argv[-1])/'result.json').write_text(json.dumps(dict(passed=False,error=traceback.format_exc())),encoding='utf-8')
        raise
