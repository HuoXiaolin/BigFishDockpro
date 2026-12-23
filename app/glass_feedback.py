"""Event-driven glass interaction and coalesced desktop wallpaper positioning."""
import time
from PyQt5.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, QTimer, Qt, QVariantAnimation, QEasingCurve
from PyQt5.QtGui import QCursor, QRegion, QTransform
from PyQt5.QtWidgets import QApplication, QWidget


SAMPLE_INTERVAL_MS = 32
_POINTER_EVENTS = (QEvent.Enter, QEvent.HoverMove, QEvent.MouseMove, QEvent.Leave,
                   QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.UngrabMouse)


def pointer_busy():
    """Use existing Qt events so deferred cleanup never polls global input."""
    router = getattr(QApplication.instance(), '_glass_router', None)
    return (time.monotonic()-getattr(router, 'last_input', 0.) < .4
            or QApplication.mouseButtons()!=Qt.NoButton)


def update_press_rims(widget, radius):
    # The vertical transform moves the corners and the upper/lower lips.
    # Leave stationary content (including the file list) outside the damage.
    band = round(radius) + 10
    center = widget.rect().adjusted(0, band, 0, -band)
    if center.isValid():
        widget.update(QRegion(widget.rect()) - QRegion(center))
    else:
        widget.update()


class _Router(QObject):
    """Child controls receive their own native events. Observe them without consuming them."""
    def eventFilter(self, target, event):
        kind = event.type()
        if kind in _POINTER_EVENTS and isinstance(target, QWidget):
            owner = target.window()
            state = getattr(owner, '_glass_feedback', None)
            if kind in (QEvent.MouseMove, QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
                self.last_input = time.monotonic()
            if state is not None:
                if kind == QEvent.Leave and target is not owner:
                    return False
                if kind in (QEvent.MouseMove, QEvent.HoverMove, QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
                    position = target.mapTo(owner, event.pos()) if target is not owner else event.pos()
                else:
                    position = owner.mapFromGlobal(QCursor.pos())
                state.observe(kind, position, event)
        return False


class GlassFeedback(QObject):
    def __init__(self, widget, cfg):
        super().__init__(widget)
        self.widget, self.cfg = widget, cfg
        self.request_frame = getattr(widget, 'request_glass_frame', widget.update)
        self.local_glint = not hasattr(widget, 'request_glass_frame')
        self.pointer = QPointF()
        self.latest = QPointF()
        self.last_glint = 0.
        self.glint_period = 0.
        self.rim_key = None
        self.glint_timer = QTimer(self, singleShot=True)
        self.glint_timer.setTimerType(Qt.PreciseTimer)
        self.glint_timer.timeout.connect(self.present_pointer)
        self.contact = QPointF()
        self.hover = self.press = 0.
        self.hovering = self.held = False
        self.hover_animation = self.animation('hover')
        self.press_animation = self.animation('press')
        self.sample_origin = widget.mapToGlobal(QPoint())
        self.sample_timer = QTimer(self)
        self.sample_timer.setTimerType(Qt.PreciseTimer)
        self.sample_timer.setSingleShot(True)
        self.sample_timer.timeout.connect(self.sample)
        widget.installEventFilter(self)
        widget.setAttribute(Qt.WA_Hover)

    def animation(self, name):
        from display_animation import DisplayAnimation
        # Dock icon feedback already runs on its own screen clock.
        animation = DisplayAnimation(self,self.widget) if self.local_glint else QVariantAnimation(self)
        def advance(value):
            setattr(self, name, float(value))
            if name == 'hover':
                self.present_pointer()
            elif hasattr(self.widget, 'update_glass_press'):
                self.widget.update_glass_press()
            else:
                self.request_frame()
        animation.valueChanged.connect(advance)
        return animation

    def present_pointer(self):
        # Publish one position per display frame. Unrelated paints (clock,
        # progress, face) must not draw a newer position before the old one
        # has also been marked dirty.
        self.glint_timer.stop()
        self.last_glint = time.monotonic()
        previous, self.pointer = self.pointer, self.latest
        self.glint_frame(previous)

    def move_pointer(self, point, immediate):
        self.latest = QPointF(point)
        if not self.local_glint:
            self.pointer = self.latest
            self.request_frame()
        elif immediate:
            self.present_pointer()
        elif not self.glint_timer.isActive() and self.hover_animation.state() == self.hover_animation.Stopped:
            remaining = self.glint_period - (time.monotonic() - self.last_glint)
            if remaining <= .0005:
                self.present_pointer()
            else:
                self.glint_timer.start(max(1, round(remaining * 1000)))

    def rim(self, radius, inset):
        # Straight edges reflect within 1.4 px. Allow for smoothing, rounded
        # corners and a small offset between the paint and window origins.
        width, height = self.widget.width(), self.widget.height()
        band = round(inset) + 5
        corner = band + round(radius)
        key = width, height, band, corner
        if self.rim_key != key:
            region = QRegion(self.widget.rect())
            for x,y in ((corner,band),(band,corner)):
                if width > 2*x and height > 2*y:
                    region -= QRegion(QRect(x,y,width-2*x,height-2*y))
            self.rim_key, self.rim_region = key, region
        return self.rim_region

    def glint_frame(self, previous):
        # The light is clipped to an 84px radius in liquid_lens. Invalidate
        # both footprints even when Qt coalesces several mouse moves.
        if self.local_glint and abs(self.press)<.002:
            def footprint(pos):
                return QRegion(QRectF(pos.x()-86,pos.y()-86,172,172).toAlignedRect())
            damage=footprint(previous) | footprint(self.pointer)
            radius=getattr(self.widget,'surface_radius',None)
            shape = (radius(), 1) if callable(radius) else getattr(self.widget, '_glint_rim', None)
            if shape is not None:
                damage &= self.rim(*shape)
            if not damage.isEmpty():self.widget.update(damage)
        else:
            self.request_frame()

    def transition(self, animation, current, target, milliseconds, easing):
        animation.stop()
        animation.setDuration(milliseconds)
        animation.setEasingCurve(easing)
        animation.setStartValue(current)
        animation.setEndValue(target)
        animation.start()

    def observe(self, kind, position, event):
        if not self.cfg.get('motion_enabled', True) or not self.widget.isVisible():
            return
        inside = kind != QEvent.Leave and self.widget.rect().contains(position)
        if inside and not self.hovering and self.local_glint:
            screen = self.widget.screen()
            hz = screen.refreshRate() if screen else 0.
            self.glint_period = 1. / (min(hz, 240.) if hz >= 24. else 60.)
        if inside and self.latest != position:
            self.move_pointer(position, not self.hovering or kind not in (QEvent.MouseMove, QEvent.HoverMove))
        if inside != self.hovering:
            self.hovering = inside
            self.transition(self.hover_animation, self.hover, float(inside), 115, QEasingCurve.OutCubic)
        if kind in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease) and event.button() == Qt.LeftButton:
            held = kind == QEvent.MouseButtonPress
            if held:
                self.contact = QPointF(position)
            if held != self.held:
                self.held = held
                # A quick click can finish before Qt's first animation tick.
                start = self.press if held else max(.30, self.press)
                self.transition(self.press_animation, start, float(held), 80 if held else 200,
                                QEasingCurve.OutCubic if held else QEasingCurve.OutBack)
            if not held and self.sample_timer.isActive():
                self.sample_timer.start(0)
        elif kind == QEvent.UngrabMouse and self.held:
            self.held = False
            self.transition(self.press_animation, self.press, 0., 200, QEasingCurve.OutBack)

    def eventFilter(self, target, event):
        kind = event.type()
        if kind in (QEvent.Move, QEvent.Resize) and self.widget.isVisible():
            if not self.sample_timer.isActive():
                self.sample_timer.start(SAMPLE_INTERVAL_MS)
        elif kind in (QEvent.Hide, QEvent.WindowDeactivate):
            self.glint_timer.stop()
            self.hover_animation.stop()
            self.press_animation.stop()
            self.latest = self.pointer
            self.hover = self.press = 0.
            self.hovering = self.held = False
            if kind == QEvent.Hide:
                self.sample_timer.stop()
            else:
                self.widget.update()
        elif kind == QEvent.Show:
            self.sample_origin = self.widget.mapToGlobal(QPoint())
        return False

    def sample(self):
        if not self.widget.isVisible():
            return
        self.sample_origin = self.widget.mapToGlobal(QPoint())
        refresh = (getattr(self.widget, 'capture_backdrop', None) or getattr(self.widget, 'refresh_backdrop', None)
                   or getattr(self.widget, 'refresh_surface', None) or getattr(self.widget, 'prepare_backdrop', None))
        if refresh is not None:
            refresh()
        else:
            self.widget.update()

    def shell_path(self, path):
        if abs(self.press) < .002 or not self.cfg.get('motion_enabled', True):
            return path
        rect = path.boundingRect()
        if hasattr(self.widget, 'shape_segments'):
            if not rect.left() <= self.contact.x() <= rect.right():
                return path
            anchor = rect.top() if self.widget.bump_down() else rect.bottom()
            return self.shell_transform(rect, anchor).map(path)
        return self.shell_transform(rect).map(path)

    def shell_transform(self, rect, anchor=None):
        if rect.height() < 5:
            return QTransform()
        scale = 1. - self.press * min(.058, 3.5/rect.height())
        y = rect.center().y() if anchor is None else anchor
        return QTransform(1, 0, 0, scale, 0, y*(1-scale))


def attach(widget, cfg):
    if not isinstance(widget, QWidget) or not widget.isWindow():
        return None
    key = str(widget.property('clickThroughKey') or widget.property('desktopLayerKey') or '').partition(':')[0]
    if key in ('spectrum', 'watermark', 'taskbar'):
        return None
    state = getattr(widget, '_glass_feedback', None)
    if state is None:
        app = QApplication.instance()
        if not hasattr(app, '_glass_router'):
            app._glass_router = _Router(app)
            from ui_events import observe
            observe(app, app._glass_router, _POINTER_EVENTS)
        state = widget._glass_feedback = GlassFeedback(widget, cfg)
    state.cfg = cfg
    return state


def for_painter(painter, surface):
    widget = painter.device()
    if not isinstance(widget, QWidget) or not widget.isWindow():
        return None
    dock = getattr(widget, 'dock', None)
    return attach(widget, dock.cfg if dock is not None and hasattr(dock,'cfg') else getattr(widget,'cfg',surface.cfg))
