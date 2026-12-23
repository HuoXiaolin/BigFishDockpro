"""Independent inactivity fading for floating desktop components."""
import math
import time
from weakref import WeakKeyDictionary

from PyQt5 import sip
from PyQt5.QtCore import QEvent, QObject, Qt, QTimer, QVariantAnimation, QEasingCurve
from PyQt5.QtGui import QCursor
from PyQt5.QtWidgets import QApplication, QGraphicsOpacityEffect, QWidget
from idle_fade_options import HINT, LABEL, enabled, individual, selection_changes
from ui_style import ModernCheckBox


IDLE_MS = 6000
INPUT_EVENTS = frozenset((QEvent.Enter, QEvent.MouseMove, QEvent.HoverMove,
                          QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick,
                          QEvent.Wheel, QEvent.KeyPress, QEvent.TouchBegin, QEvent.TouchUpdate,
                          QEvent.TabletMove, QEvent.DragEnter, QEvent.DragMove))


def visible_opacity(window):
    surface = getattr(window, '_fold_surface', None)
    if surface is not None:
        return surface.opacity
    effect = getattr(window, '_idle_opacity_effect', None)
    return window.windowOpacity() * (effect.opacity() if effect is not None and effect.isEnabled() else 1.)


class _WindowOpacityEffect(QGraphicsOpacityEffect):
    def draw(self, painter):
        mask = self.parent().mask()
        if mask.isEmpty():
            super().draw(painter)
            return
        # QWidget::render places the mask's bounding box at the start of the
        # source pixmap. Put it back at its position inside the native window.
        pixmap, offset = self.sourcePixmap(Qt.LogicalCoordinates, self.NoPad)
        if not pixmap.isNull():
            painter.save()
            painter.setOpacity(self.opacity())
            painter.drawPixmap(offset + mask.boundingRect().topLeft(), pixmap)
            painter.restore()


class FadeCheckBox(ModernCheckBox):
    def __init__(self, cfg, key=None):
        super().__init__(LABEL)
        self.setToolTip(HINT)
        self.load(cfg, key)

    def load(self, cfg, key):
        self.key = key
        self.saved = individual(cfg, key) if key else False
        self.setChecked(self.saved)

    def changes(self, cfg, key=None):
        if self.isChecked() == self.saved:
            return {}
        return selection_changes(cfg, {key or self.key: self.isChecked()})


def add_action(menu, runtime, key):
    from settings_effects import save_changes
    action = menu.addAction(LABEL)
    action.setCheckable(True)
    action.setChecked(individual(runtime.dock.cfg, key))
    action.setToolTip(HINT)

    def toggle(checked):
        if not save_changes(runtime.tray, runtime.api, selection_changes(runtime.dock.cfg, {key: checked})):
            action.setChecked(individual(runtime.dock.cfg, key))

    action.triggered.connect(toggle)
    return action


class WindowFade(QObject):
    def __init__(self, window, cfg):
        super().__init__(window)
        self.cfg = cfg
        surface = getattr(window, '_fold_surface', None)
        self.base = surface.base_opacity if surface else window.windowOpacity()
        self.pixel_alpha = (window.property('desktopLayerKey') != 'watermark'
                            and window.testAttribute(Qt.WA_TranslucentBackground)
                            and bool(window.windowFlags() & Qt.FramelessWindowHint)
                            and window.graphicsEffect() is None)
        self.factor = self.target = 1.
        self.idle = False
        self.had_hover = window.testAttribute(Qt.WA_Hover)
        window.setAttribute(Qt.WA_Hover, True)
        self.delay = QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.setTimerType(Qt.PreciseTimer)
        self.delay.setInterval(IDLE_MS)
        self.delay.timeout.connect(self.check_deadline)
        self.animation = QVariantAnimation(self)
        self.animation.setEasingCurve(QEasingCurve.InOutSine)
        self.animation.valueChanged.connect(self.paint_opacity)
        self.interact()

    def paint_opacity(self, factor):
        self.factor = float(factor)
        opacity = self.base * self.factor
        window = self.parent()
        surface = getattr(window, '_fold_surface', None)
        if self.pixel_alpha:
            # Keep the HWND's blend constant. Compose the fade into the finished
            # ARGB frame so an animated child cannot publish a different blend.
            effect = getattr(window, '_idle_opacity_effect', None)
            if effect is None and self.factor < 1.:
                effect = window._idle_opacity_effect = _WindowOpacityEffect(window)
                effect.setEnabled(False)
                window.setGraphicsEffect(effect)
            if effect is not None and self.factor >= 1.:
                # Even a disabled graphics effect makes Qt 5 promote small
                # hover and halo updates to its entire bounding rectangle.
                del window._idle_opacity_effect
                window.setGraphicsEffect(None)
            elif effect is not None:
                effect.setOpacity(self.factor)
                effect.setEnabled(surface is None)
        if surface is not None:
            # The folding animation temporarily owns the visible pixels and
            # restores its recorded opacity when it hands the window back.
            surface.opacity = opacity
            if not surface.preparing:
                surface.setWindowOpacity(opacity)
        elif not self.pixel_alpha:
            window.setWindowOpacity(opacity)
            edge=getattr(window,'edge_reveal',None)
            if edge and edge.visible_ball is not None:edge.visible_ball.update()

    def fade_to(self, target, duration):
        if target == self.target:
            return
        self.target = target
        self.animation.stop()
        if not self.cfg.get('motion_enabled', True):
            self.paint_opacity(target)
            return
        self.animation.setStartValue(self.factor)
        self.animation.setEndValue(target)
        self.animation.setDuration(duration)
        self.animation.start()

    def dim(self):
        grabber = QWidget.mouseGrabber()
        window = self.parent()
        if grabber is not None and grabber.window() is window and not window.testAttribute(Qt.WA_TransparentForMouseEvents):
            self.interact()
            return
        self.idle = True
        # Window overlap and backdrop updates do not change the idle opacity.
        self.fade_to(1. - self.cfg['desktop_idle_fade_amount'] / 100., 240)

    def check_deadline(self):
        remaining = math.ceil((self.deadline-time.monotonic())*1000)
        if remaining > 0:
            self.delay.start(remaining)
        else:
            self.dim()

    def interact(self):
        # High-rate mice generate both MouseMove and HoverMove. Extend the
        # deadline without cancelling and registering a Win32 timer per event.
        self.deadline = time.monotonic() + IDLE_MS / 1000
        if self.idle:
            self.idle = False
            self.fade_to(1., 110)
        if not self.delay.isActive():
            self.delay.start(IDLE_MS)

    def release(self):
        self.delay.stop()
        self.animation.stop()
        if self.factor != 1.:
            self.paint_opacity(1.)
        window = self.parent()
        if self.pixel_alpha and hasattr(window, '_idle_opacity_effect'):
            del window._idle_opacity_effect
            window.setGraphicsEffect(None)
        window.setAttribute(Qt.WA_Hover, self.had_hover)
        self.deleteLater()


class DesktopIdleFade(QObject):
    def __init__(self, runtime):
        super().__init__(runtime.dock)
        self.runtime = runtime
        self.states = WeakKeyDictionary()
        self.app = QApplication.instance()
        from ui_events import observe
        observe(self.app, self, INPUT_EVENTS | {QEvent.DynamicPropertyChange, QEvent.Show, QEvent.Hide, QEvent.ParentChange})
        # Hit-test after all windows in a global policy change have updated.
        runtime.click_policy.input_restored.connect(self.restore_under_pointer, Qt.QueuedConnection)

    def restore_under_pointer(self, window):
        if sip.isdeleted(window):
            return
        state = self.states.get(window)
        if state is None or window.testAttribute(Qt.WA_TransparentForMouseEvents):
            return
        from window_layers import receives_pointer
        if receives_pointer(window,QCursor.pos()):
            state.interact()

    def owns_floating_window(self, window, key):
        if not window.isWindow():
            return False
        owner = getattr(window, 'runtime', None) or getattr(getattr(window, 'service', None), 'runtime', None)
        if window is not self.runtime.dock and owner is not self.runtime:
            return False
        return key != 'resource' or window.taskbar_slot() is None

    def forget(self, window):
        state = self.states.pop(window, None)
        if state is not None and not sip.isdeleted(state):
            state.release()

    def sync_window(self, window):
        cfg = self.runtime.dock.cfg
        key = window.property('clickThroughKey') or window.property('desktopLayerKey')
        if not (key and cfg['desktop_idle_fade_amount'] and enabled(cfg, key) and
                window.isVisible() and self.owns_floating_window(window, key)):
            self.forget(window)
        elif window not in self.states:
            self.states[window] = WindowFade(window, cfg)
        elif self.states[window].idle:
            self.states[window].dim()

    def refresh(self):
        for window in self.app.topLevelWidgets():
            self.sync_window(window)

    def eventFilter(self, widget, event):
        kind = event.type()
        if kind == QEvent.DynamicPropertyChange and event.propertyName() == b'clickThroughKey' and isinstance(widget, QWidget):
            # Tabbed notes and merged cards reuse the same native window for a different item.
            self.forget(widget)
            if widget.isVisible():
                self.sync_window(widget)
        elif kind in (QEvent.Show, QEvent.Hide, QEvent.ParentChange) and isinstance(widget, QWidget):
            if widget.isWindow() or widget in self.states:
                if kind == QEvent.Hide:
                    self.forget(widget)
                else:
                    self.sync_window(widget)
        elif kind in INPUT_EVENTS and self.states and isinstance(widget, QWidget):
            window = widget.window()
            state = self.states.get(window)
            if state is not None:
                # The existing click policy already polls covered windows.
                # Check synchronously on entry, waking, clicks and keys only.
                if kind in (QEvent.MouseMove, QEvent.HoverMove) and not state.idle:
                    if window.testAttribute(Qt.WA_TransparentForMouseEvents):
                        return False
                elif not self.runtime.click_policy.accepts_input(window):
                    return False
                edge = getattr(window, 'edge_reveal', None)
                # A masked capsule still has its full native rectangle. A synthetic
                # enter over the clipped-away area must not restart its idle timer.
                if kind==QEvent.KeyPress or not (edge and edge.capsule and (edge.over_app or edge.fraction<1.)) or edge.visible_at_cursor():
                    state.interact()
        return False

    def close(self):
        from ui_events import unobserve
        unobserve(self.app, self)
        for window in list(self.states):
            if not sip.isdeleted(window):
                self.forget(window)
        self.states.clear()
