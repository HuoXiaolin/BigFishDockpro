"""Cached glass tint and optional wallpaper texture for floating widgets."""
from types import SimpleNamespace

from PyQt5.QtCore import Qt, QPoint, QRect, QRectF
from PyQt5.QtGui import QColor, QPainter, QPainterPath, QPixmap
from PyQt5.QtWidgets import QApplication

from appearance_presets import panel_appearance
from glass_capture import reduced_backdrop_resolution, smooth_backdrop
from liquid_glass import GLASS_MATERIALS, glass_light, material_blur, material_palette, paint_liquid_glass, tint_palette
from glass_feedback import attach
from liquid_lens import pointer_glint
from wallpaper_source import capture
from window_backdrop import desktop_backdrop, uses_wallpaper


class CapsuleGlass:
    def __init__(self):
        self.uses_wallpaper = False
        self.clear()

    def clear(self):
        self.key = None
        self.image = None
        self.source_key = self.texture = None
        self.path = self.light = None

    def paint(self, painter, widget, dock, radius, moving=False, appearance=None, inset=0, shape=None,
              backdrop_mode=None, outline=None, connector=None, edge_tint=None):
        if backdrop_mode is None:
            backdrop_mode = desktop_backdrop(widget, dock.cfg)
        style=appearance if appearance is not None else panel_appearance(dock.cfg)
        material=style['material']
        self.uses_wallpaper = uses_wallpaper(backdrop_mode, style)
        dynamic = backdrop_mode == 'dynamic'
        if material == 'clear' and connector is None:
            self.clear()
            return
        feedback = attach(widget, dock.cfg) if connector is None and (material in GLASS_MATERIALS or self.uses_wallpaper) else None
        if feedback is not None:
            # A liquid outline can reach into the interior during a drag.
            widget._glint_rim = (max(shape) if shape else radius, inset + 1) if outline is None else None
        origin = feedback.sample_origin if feedback is not None and feedback.sample_timer.isActive() else widget.mapToGlobal(QPoint())
        rect = QRect(origin, widget.size()) if self.uses_wallpaper else widget.rect()
        if rect.isEmpty():
            return
        dpr = widget.devicePixelRatioF()
        blur = material_blur(style['blur'], material) if self.uses_wallpaper and style.get('blur_enabled', True) else 0
        mode = style['theme']
        light = dock._sys_light if mode == 'auto' else mode == 'light'
        key = (rect.getRect(), dpr, radius, inset, tuple(shape) if shape else None, outline, connector, light, material, blur,
               style['opacity'], style['highlight'], style['color'], edge_tint, self.uses_wallpaper, dynamic, dock.preview)
        if self.key != key and (feedback is not None or not moving or self.image is None or shape):
            reduced = reduced_backdrop_resolution(rect.width()*dpr, rect.height()*dpr, blur*dpr)
            texture_dpr = dpr * .5 if reduced else dpr
            buffer = QPixmap(max(1,round(rect.width()*texture_dpr)),max(1,round(rect.height()*texture_dpr)))
            buffer.fill(Qt.transparent)
            source_key = (rect.getRect(), dpr, blur) if self.uses_wallpaper and not dock.preview else None
            if self.source_key != source_key:
                self.texture = None
                if source_key is not None:
                    screen = QApplication.screenAt(rect.center()) or QApplication.primaryScreen()
                    source = SimpleNamespace(frameGeometry=lambda:rect, devicePixelRatioF=lambda:dpr, winId=widget.window().winId)
                    try:
                        if screen is not None:
                            self.texture = smooth_backdrop(capture(source,screen),blur)
                    except (OSError,ValueError,RuntimeError,AttributeError):
                        pass
                self.source_key = source_key
            colors = material_palette(tint_palette(dock.base_theme_colors(mode),style['color']),material)
            if edge_tint:
                colors['edge_tint'] = QColor(edge_tint)
            strength = style['highlight']/45
            colors['border'].setAlpha(min(255,round(colors['border'].alpha()*strength)))
            stops = [(pos,min(255,round(alpha*strength))) for pos,alpha in dock.merged_grad_stops(colors)]
            surface = SimpleNamespace(cfg={'glass':self.uses_wallpaper,'dock_material':material,'live_backdrop':dynamic},
                                      backdrop=self.texture,spec_x=0,spec_alpha=0)
            area = QRectF(widget.rect()).adjusted(.8+inset,.8+inset,-.8-inset,-.8-inset)
            if outline is not None:
                path=outline
                area=path.boundingRect()
            elif shape:
                from resource_liquid_shape import body_path
                path=body_path(area,shape)
            else:
                path = QPainterPath()
                path.addRoundedRect(area,radius,radius)
            brush = QPainter(buffer)
            brush.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            # Paint the cache in physical pixels. A subunit pixmap DPR can
            # leave the rounded path at full size and clip it at the cache edge.
            brush.scale(buffer.width() / rect.width(), buffer.height() / rect.height())
            paint_liquid_glass(surface,brush,path,area,area,colors,round(style['opacity']*2.55),stops,
                               connector=connector,cache_frame=False)
            brush.end()
            if not shape and outline is None and connector is None:
                # Hover and press reuse the finished image. Only a morphing
                # silhouette needs its undistorted crop for a subsequent frame.
                self.texture = self.source_key = None
            self.key, self.image = key, buffer
            self.path = path
            self.light = glass_light(colors, stops, material) if material in GLASS_MATERIALS else None
        if self.image is not None:
            painter.save()
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            target = QRectF(widget.rect())
            interaction = feedback is not None and self.light is not None and feedback.cfg.get('motion_enabled', True)
            path = self.path
            if interaction and abs(feedback.press) >= .002:
                transform = feedback.shell_transform(path.boundingRect())
                target = transform.mapRect(target)
                path = transform.map(path)
            painter.drawPixmap(target, self.image, QRectF(self.image.rect()))
            if interaction and feedback.hover and self.light:
                pointer_glint(painter, path, path.boundingRect(), *self.light, feedback.pointer, feedback.hover)
            painter.restore()
