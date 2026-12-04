"""Use the selected GrokBot pack for Qt operations owned by this application."""
from functools import lru_cache
from pathlib import Path

from PyQt5 import sip
from PyQt5.QtCore import QEvent, QObject, QTimer, Qt
from PyQt5.QtGui import QCursor, QPixmap
from PyQt5.QtWidgets import QApplication, QHeaderView, QTableView, QWidget

from cursor_images import frame_image, operation_frames
from grok_cursor_operations import OPERATIONS, operation_file
from grok_face_model import GROKBOT_CURSORS


SHAPES = {Qt.OpenHandCursor: 'grab', Qt.ClosedHandCursor: 'grabbing', Qt.DragMoveCursor: 'grabbing',
          Qt.DragCopyCursor: 'copy', Qt.DragLinkCursor: 'alias',
          Qt.SplitHCursor: 'col-resize', Qt.SplitVCursor: 'row-resize'}
DROP_ROLES = {Qt.MoveAction: 'grabbing', Qt.CopyAction: 'copy', Qt.LinkAction: 'alias'}


def widget_role(widget, shape):
    if not widget.isEnabled():
        return None
    role = widget.property('grokCursorRole')
    if role in OPERATIONS:
        return role
    if shape in SHAPES:
        return SHAPES[shape]
    view = widget.parentWidget()
    if isinstance(widget, QHeaderView) or (isinstance(view, QHeaderView) and widget is view.viewport()):
        return {Qt.SizeHorCursor: 'col-resize', Qt.SizeVerCursor: 'row-resize'}.get(shape)
    if (shape == Qt.ArrowCursor and isinstance(view, QTableView) and widget is view.viewport()
            and view.selectionBehavior() == view.SelectItems and view.selectionMode() != view.NoSelection):
        return 'cell'
    return None


class DockOperationCursors(QObject):
    def __init__(self, service, app):
        super().__init__(app)
        self.service, self.app = service, app
        self.folder, self.base = None, 32
        self.hovered = self.role = self.original = None
        self.writing = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.advance)
        self.frames = lru_cache(maxsize=3)(self.load_frames)
        service.changed.connect(self.sync)
        service.size_changed.connect(self.sync)
        app.applicationStateChanged.connect(self.app_state)
        app.grok_operation_cursors = self
        self.sync()

    def sync(self, *_):
        try:
            state = self.service.system.read()
            arrow = Path(state.get('Arrow', ('',))[0] or '')
            folder = arrow.parent if (state.get('', ('',))[0] in GROKBOT_CURSORS
                                      and arrow.is_relative_to(self.service.library)) else None
            base = self.service.system.base_size() if folder else 32
        except (OSError, TypeError):
            folder, base = None, 32
        if (folder, base) == (self.folder, self.base):
            return
        widget = self.hovered
        self.stop()
        if self.folder:
            self.app.removeEventFilter(self)
        self.folder, self.base = folder, base
        self.frames.cache_clear()
        if folder:
            self.app.installEventFilter(self)
            if widget is None or sip.isdeleted(widget):
                widget = self.app.widgetAt(QCursor.pos())
            if widget is not None:
                self.activate(widget)

    def app_state(self, state):
        if state == Qt.ApplicationActive:
            self.sync()
        else:
            self.stop()

    def load_frames(self, role, pixels, ratio):
        path = self.folder / operation_file(role)
        try:
            with path.open('rb') as stream:
                data = stream.read(4*1024*1024 + 1)
        except OSError:
            return ()
        if len(data) > 4*1024*1024:
            return ()
        frames, steps = operation_frames(data)
        cursors = []
        for frame in frames:
            image, hot = frame_image(frame, pixels)
            if image.isNull():
                return ()
            pix = QPixmap.fromImage(image)
            pix.setDevicePixelRatio(ratio)
            cursors.append((QCursor(pix, round(hot.x()/ratio), round(hot.y()/ratio)), hot))
        return tuple((*cursors[index], duration) for index, duration in steps)

    def stop(self):
        self.timer.stop()
        widget, self.hovered = self.hovered, None
        self.role = None
        self.sequence = ()
        if widget is not None and not sip.isdeleted(widget) and self.is_drawn(widget.cursor()):
            self.writing = True
            try:
                if self.original is None:
                    widget.unsetCursor()
                else:
                    widget.setCursor(self.original)
            finally:
                self.writing = False
        self.original = None

    def is_drawn(self, current):
        return current.shape() == Qt.BitmapCursor and current.pixmap().cacheKey() == self.drawn.pixmap().cacheKey()

    def activate(self, widget):
        if self.hovered is not None and widget is not self.hovered:
            self.stop()
        current = widget.cursor()
        ours = widget is self.hovered and self.is_drawn(current)
        fallback = self.fallback if ours else current
        role = widget_role(widget, fallback.shape())
        ratio = widget.devicePixelRatioF()
        if widget is self.hovered and role == self.role and ratio == self.ratio:
            if not ours:
                self.original = current if widget.testAttribute(Qt.WA_SetCursor) else None
                self.fallback = current
                self.draw()
            return
        self.stop()
        if not role:
            return
        sequence = self.frames(role, round(self.base*ratio), ratio)
        if sequence:
            self.original = widget.cursor() if widget.testAttribute(Qt.WA_SetCursor) else None
            self.fallback = widget.cursor()
            self.hovered, self.role, self.ratio = widget, role, ratio
            self.sequence, self.step = sequence, 0
            self.draw()
            self.timer.start(sequence[0][2])

    def draw(self):
        self.drawn = self.sequence[self.step][0]
        self.writing = True
        try:
            self.hovered.setCursor(self.drawn)
        finally:
            self.writing = False

    def advance(self):
        if self.hovered is None or sip.isdeleted(self.hovered):
            self.stop()
            return
        if self.hovered.devicePixelRatioF() != self.ratio:
            self.activate(self.hovered)
            return
        self.step = (self.step+1) % len(self.sequence)
        self.draw()
        self.timer.start(self.sequence[self.step][2])

    def eventFilter(self, widget, event):
        kind = event.type()
        if self.writing or kind not in (QEvent.Enter, QEvent.Leave, QEvent.CursorChange, QEvent.Hide,
                                       QEvent.EnabledChange, QEvent.DynamicPropertyChange):
            return False
        if not isinstance(widget, QWidget):
            return False
        if kind in (QEvent.Hide, QEvent.Leave):
            if widget is self.hovered:
                self.stop()
        elif kind == QEvent.Enter or widget is self.hovered or widget.underMouse():
            if kind != QEvent.DynamicPropertyChange or event.propertyName() == b'grokCursorRole':
                self.activate(widget)
        return False

    def prepare_drag(self, drag, actions):
        if not self.folder:
            return
        ratio = drag.source().devicePixelRatioF()
        for action, role in DROP_ROLES.items():
            if actions & action:
                sequence = self.frames(role, round(self.base*ratio), ratio)
                if sequence:
                    cursor, hot, _ = sequence[0]
                    pix = cursor.pixmap()
                    # Qt's Windows OLE feedback uses the top left as its hotspot.
                    pix = pix.copy(hot.x(), hot.y(), pix.width()-hot.x(), pix.height()-hot.y())
                    pix.setDevicePixelRatio(1)
                    drag.setDragCursor(pix, action)

    def close(self):
        self.stop()
        self.app.removeEventFilter(self)
        self.service.changed.disconnect(self.sync)
        self.service.size_changed.disconnect(self.sync)
        self.app.applicationStateChanged.disconnect(self.app_state)
        if getattr(self.app, 'grok_operation_cursors', None) is self:
            del self.app.grok_operation_cursors
        self.frames.cache_clear()
        self.folder = None


def execute_drag(drag, actions):
    manager = getattr(QApplication.instance(), 'grok_operation_cursors', None)
    if manager is not None:
        manager.prepare_drag(drag, actions)
    return drag.exec_(actions)
