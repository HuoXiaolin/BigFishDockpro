"""Map capsule content coordinates to the native window, independently of screen DPI."""
from weakref import ref
from PyQt5.QtCore import QPoint, QRectF, QSize, Qt
from PyQt5.QtGui import QPainter, QPixmap, QTransform
from PyQt5.QtWidgets import QFrame, QGraphicsProxyWidget, QGraphicsScene, QGraphicsView, QStyleOptionGraphicsItem


def content_scale(window):
    return window.service.cfg.get('resource_content_scale', 100) / 100


def content_size(window):
    scale = content_scale(window)
    return QSize(max(1, round(window.width() / scale)), max(1, round(window.height() / scale)))


def window_rect(window, rect):
    scale = content_scale(window)
    return QRectF(rect.x()*scale, rect.y()*scale, rect.width()*scale, rect.height()*scale)


def native_host(widget):
    root=widget.window()
    owner=getattr(root,'capsule_owner',None)
    return owner() if owner and owner() is not None else root


def widget_rect(owner, child, rect):
    area=QRectF(rect)
    view=getattr(owner,'scaled_detail',None)
    if view and child.window() is owner.detail:
        area.translate(child.mapTo(owner.detail,QPoint()))
        area=view.viewportTransform().mapRect(area)
        area.translate(view.viewport().mapTo(owner,QPoint()))
    else:
        area.translate(child.mapTo(owner,QPoint()))
    return area


class _DetailProxy(QGraphicsProxyWidget):
    """Keep one native-resolution frame while only the parent glass changes."""
    frame = None

    def invalidate_frame(self):
        self.frame = None

    def paint(self, painter, option, widget=None):
        # Opposite strips of halo damage expose the whole proxy. Qt 5's item
        # cache resamples text at fractional DPI. Rasterize directly at the
        # target pixel scale and keep the subpixel origin of the original draw.
        transform = painter.deviceTransform()
        rect = self.boundingRect()
        pixels = transform.mapRect(rect).toAlignedRect()
        if (pixels.isEmpty() or pixels.width()*pixels.height() > 1024*1024
                or transform.type() > QTransform.TxScale or not transform.isInvertible() or self.childItems()):
            self.frame = None
            super().paint(painter, option, widget)
            return
        # A fold snapshot and the live viewport can have different integer
        # origins. Only the transform inside the raster affects its pixels.
        local = transform * QTransform.fromTranslate(-pixels.x(),-pixels.y())
        key = (rect, pixels.size(), local)
        if self.frame is None or self.frame[0] != key:
            image = QPixmap(pixels.size())
            if image.isNull():
                self.frame = None
                super().paint(painter, option, widget)
                return
            image.fill(Qt.transparent)
            layer = QPainter(image)
            try:
                layer.setRenderHints(painter.renderHints())
                layer.setWorldTransform(local)
                whole = QStyleOptionGraphicsItem(option)
                whole.exposedRect = rect
                super().paint(layer, whole, widget)
            finally:
                layer.end()
            self.frame = key, image
        painter.save()
        try:
            painter.setWorldTransform(transform.inverted()[0], True)
            painter.drawPixmap(pixels.topLeft(), self.frame[1])
        finally:
            painter.restore()


class ScaledDetailView(QGraphicsView):
    """Use Qt's native event mapping for the live controls and custom-painted pages."""

    def __init__(self, owner):
        super().__init__(owner)
        scene = QGraphicsScene(self)
        self.setScene(scene)
        self.setFrameShape(QFrame.NoFrame)
        self.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.setTransformationAnchor(QGraphicsView.NoAnchor)
        self.setResizeAnchor(QGraphicsView.NoAnchor)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setStyleSheet('QGraphicsView { background: transparent; border: 0; }')
        self.viewport().setAutoFillBackground(False)
        self.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        detail = owner.detail
        detail.capsule_owner=ref(owner)
        detail.setParent(None)
        # A fold can temporarily disable updates on the old parent. Now that
        # the page lives outside that tree it won't inherit the resume signal.
        # Only clear inherited suppression, never a page's own explicit pause.
        if not detail.updatesEnabled() and not detail.testAttribute(Qt.WA_ForceUpdatesDisabled):
            detail.setUpdatesEnabled(True)
        detail.setStyleSheet(owner.styleSheet())
        detail.setPalette(owner.palette())
        self.proxy = _DetailProxy()
        scene.addItem(self.proxy)
        self.proxy.setWidget(detail)
        self.proxy.setPos(0, 0)
        scene.changed.connect(self.proxy.invalidate_frame)

    def hideEvent(self, event):
        self.proxy.invalidate_frame()
        super().hideEvent(event)

    def fit_content(self, bounds, scale):
        if self.geometry() != bounds:
            self.setGeometry(bounds)
        if self.transform().m11() != scale:
            self.setTransform(QTransform.fromScale(scale, scale))
        detail = self.proxy.widget()
        width = max(1, int(bounds.width()/scale), detail.minimumSizeHint().width())
        bar = self.horizontalScrollBar().sizeHint().height() if width*scale > bounds.width() else 0
        detail.resize(width, max(1, int((bounds.height()-bar)/scale)))
        self.setSceneRect(self.proxy.geometry())

    def release(self, owner):
        detail = self.proxy.widget()
        self.proxy.setWidget(None)
        detail.setParent(owner)
        detail.setStyleSheet('')
        detail.setPalette(owner.palette())
        self.hide()
        self.deleteLater()
