"""Render unsaved Dock settings against a stable Windows desktop scene."""
import os
from pathlib import Path
from types import SimpleNamespace
from weakref import proxy

from PyQt5.QtCore import QRectF, QSize, Qt
from PyQt5.QtGui import QColor, QFont, QImage, QImageReader, QPainter, QPainterPath, QPixmap
from PyQt5.QtWidgets import QStyle, QWidget

from background_worker import ReadJob
from calendar_almanac import ASSETS
from appearance_presets import MATERIALS
from dock_icon_shape import circular_icon
from dock_contour import bump_height, segment_path
from glass_capture import smooth_backdrop
from liquid_glass import dock_theme_colors, material_blur
from ui_style import widget_px


def _read_wallpaper(path, extent):
    reader = QImageReader(str(path))
    size = reader.size()
    if size.isValid() and max(size.width(), size.height()) > extent:
        reader.setScaledSize(size.scaled(extent, extent, Qt.KeepAspectRatio))
    return reader.read()


class DockPreview(QWidget):
    keys=('theme','dock_material','theme_color','dock_highlight','transparency','blur_px','glass',
          'clear_background','icon_size','dock_icon_shape','position','bump_level','magnify','motion_enabled')

    def __init__(self, dialog):
        super().__init__()
        self.dialog=proxy(dialog)
        self.dock=dialog.tray.dock
        self.setObjectName('SettingsPreview')
        self.setAccessibleName('Dock 外观实时预览')
        self.setFixedHeight(138)
        self.setMouseTracking(True)
        self._pointer_x = None
        self._scene_key=self._blur_key=None
        self._scene=self._blurred=QPixmap()
        self._icons=[item['pixmap'] for item in self.dock.items if item.get('pixmap') and not item['pixmap'].isNull()][:5]
        windows=Path(os.environ.get('SystemRoot','C:/Windows'))
        for source in (windows/'explorer.exe',ASSETS.parent/'dock.ico',windows/'System32'/'notepad.exe',
                       windows/'System32'/'Taskmgr.exe',windows/'System32'/'charmap.exe'):
            if len(self._icons)==5:break
            if source.is_file():
                pixmap=self.dock.icons.get(str(source),72)
                if not pixmap.isNull():self._icons.append(pixmap)
        if not self._icons:self._icons.append(self.style().standardIcon(QStyle.SP_DirIcon).pixmap(72,72))
        self._round_icons=None
        self.source=windows/'Web/Wallpaper/Windows/img0.jpg'
        if not self.source.is_file():self.source=ASSETS/'pictures'/'summer-5.jpg'
        # Decode once while the rest of the page is being built. QPixmap and
        # all widget updates stay on the GUI thread, even during a resize.
        self._wallpaper = QImage()
        extent = min(1600, max(960, round(dialog.width() * dialog.devicePixelRatioF())))
        self._reader = ReadJob(_read_wallpaper, self.source, extent)
        self._reader.finished.connect(self._wallpaper_ready)
        self._reader.start()
        for key in self.keys:
            dialog.change_signal(dialog.fields[key]).connect(self.update)

    def _wallpaper_ready(self):
        if not self._reader.error:
            self._wallpaper = self._reader.value
        self._reader = None
        self._scene_key = None
        self.update()

    def sizeHint(self):
        return QSize(widget_px(self,420),widget_px(self,138))

    def mouseMoveEvent(self, event):
        self._pointer_x = event.pos().x()
        self.update()

    def leaveEvent(self, event):
        self._pointer_x = None
        self.update()
        super().leaveEvent(event)

    def scene(self, blur):
        dpr=self.devicePixelRatioF()
        physical=self.size()*dpr
        key=(physical.width(),physical.height(),dpr)
        if key!=self._scene_key:
            source = self._wallpaper
            if source.isNull() or physical.isEmpty():
                self._scene = QPixmap(physical)
                self._scene.fill(QColor('#7ca7bc'))
            else:
                # Only resize the visible strip of the wallpaper.
                crop = physical.scaled(source.size(), Qt.KeepAspectRatio)
                x = (source.width() - crop.width()) // 2
                y = (source.height() - crop.height()) // 2
                strip = source.copy(x, y, crop.width(), crop.height())
                self._scene = QPixmap.fromImage(strip.scaled(physical, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
            self._scene.setDevicePixelRatio(dpr)
            self._scene_key=key;self._blur_key=None
        if blur!=self._blur_key:
            self._blurred=smooth_backdrop(self._scene,blur) if blur else self._scene
            self._blur_key=blur
        return self._scene

    def paintEvent(self,event):
        cfg={key:self.dialog.field_value(key,self.dialog.fields[key]) for key in self.keys}
        if not QColor(cfg['theme_color']).isValid():cfg['theme_color']=''
        material=cfg['dock_material']
        colors=dock_theme_colors(cfg,self.dock._sys_light)
        samples_wallpaper=cfg['glass'] and not cfg['clear_background'] and material not in ('clear','solid')
        blur=material_blur(cfg['blur_px'],material) if samples_wallpaper else 0
        p=QPainter(self);p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform)
        frame=QRectF(self.rect())
        clip=QPainterPath();clip.addRoundedRect(frame,10,10);p.setClipPath(clip)
        p.drawPixmap(0,0,self.scene(blur))
        h=frame.height();w=frame.width()
        size=min(w/7.5,h*.42,max(h*.19,h*.28*(cfg['icon_size']/48)**.52))
        gap=size*.36
        length=(size+gap)*len(self._icons)+gap
        bar_h=size*1.60
        top=cfg['position']=='top'
        y=h*.12 if top else h-h*.12-bar_h
        bar=QRectF((w-length)/2,y,length,bar_h)
        radius=min(bar_h*.5,max(8,bar_h*colors['corner']))
        centers = [bar.left()+gap+i*(size+gap)+size/2 for i in range(len(self._icons))]
        focus = (len(centers)-1)//2 if self._pointer_x is None else min(range(len(centers)), key=lambda i:abs(centers[i]-self._pointer_x))
        width = size * (1.28 if cfg['magnify'] else 1.)
        peak = bump_height(size, cfg['bump_level']) if cfg['motion_enabled'] else 0.
        path = segment_path(bar, radius, centers[focus], width, size, peak, top)
        surface=SimpleNamespace(cfg=cfg,backdrop=self._blurred if samples_wallpaper else None,spec_alpha=0.)
        self.dock.paint_dock_surface(surface,p,[path],bar,colors,preview_rim=True)
        icons=self._icons
        if cfg['dock_icon_shape']=='circle':
            if self._round_icons is None:self._round_icons=[circular_icon(pm,72) for pm in icons]
            icons=self._round_icons
        for i,icon in enumerate(icons):
            side = width if i == focus else size
            y = bar.center().y() - size/2
            if not top:y -= side-size
            rect=QRectF(centers[i]-side/2,y,side,side)
            p.drawPixmap(rect,icon,QRectF(icon.rect()))
        material_label=self.dialog.fields['dock_material'].currentText()
        if material_label=='自定义材质':
            material_label=next((name for name,key in MATERIALS if key==material),material_label)
        description='全透明' if cfg['clear_background'] else f'{material_label}  ·  不透明度 {100-cfg["transparency"]}%'
        font=QFont(self.font());font.setPixelSize(max(10,round(h*.085)));p.setFont(font)
        label=QRectF(10,h-29 if top else 9,p.fontMetrics().horizontalAdvance(description)+16,20)
        p.setPen(Qt.NoPen);p.setBrush(QColor(16,25,38,185));p.drawRoundedRect(label,6,6)
        p.setPen(Qt.white);p.drawText(label,Qt.AlignCenter,description)
