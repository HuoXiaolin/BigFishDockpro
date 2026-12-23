"""Shared native Qt styling. Dock painting and glass rendering stay unchanged."""
from PyQt5.QtGui import QColor, QPalette, QFont, QFontInfo, QPen, QPainterPath, QPainter, QIcon, QPixmapCache,QFontDatabase,QWheelEvent,QFontMetrics
from PyQt5.QtCore import Qt, QRectF, QSize, QRect, QObject, QEvent, QCoreApplication, QPoint, QPointF
from PyQt5.QtWidgets import (QApplication, QDialog, QVBoxLayout, QLabel, QPushButton,
    QProxyStyle, QStyle, QStyleFactory, QSpinBox, QComboBox, QToolButton,
    QAbstractSpinBox, QSlider, QLineEdit, QCheckBox, QStyleOptionButton, QSizePolicy, QWidget, QHBoxLayout, QSizeGrip,
    QListView, QStyledItemDelegate, QMenu, QFrame, QAbstractItemView, QAbstractScrollArea,QToolTip)

class SubtleSizeGrip(QSizeGrip):
    """Use the standard resize target with a restrained two-stroke mark."""
    def __init__(self,parent,color_provider=None):
        super().__init__(parent);self.hovered=False;self.color_provider=color_provider
        self.setToolTip('拖动调整大小');self.setAccessibleName('调整大小')
    def enterEvent(self,event):
        self.hovered=True;self.update();super().enterEvent(event)
    def leaveEvent(self,event):
        self.hovered=False;self.update();super().leaveEvent(event)
    def paintEvent(self,event):
        from PyQt5.QtCore import QPointF
        light=self.color_provider() if self.color_provider else self.palette().color(QPalette.Window).lightness()>110
        color=QColor('#263c50' if light else '#ffffff');color.setAlpha(130 if self.hovered else 48)
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing);p.setPen(QPen(color,1,Qt.SolidLine,Qt.RoundCap))
        x=self.width()-4;y=self.height()-4
        p.drawLine(QPointF(x-6,y),QPointF(x,y-6));p.drawLine(QPointF(x-3,y+1),QPointF(x+1,y-3))


# Half the former screen area, while retaining readable text at normal DPI.
UI_DENSITY = 0.70

def widget_px(widget,value):
    # Density belongs to the settings window. Popups without an override
    # inherit from their owner, including those on a different display.
    node=widget.window() if widget is not None else None
    while node is not None:
        factor=node.property('interfaceScale')
        if factor:return max(1,round(value*float(factor)))
        node=node.parent()
    return compact_px(value)


def compact_px(value):
    return max(1, round(value * UI_DENSITY)) if value > 0 else value


def compact_dialog(dialog):
    """Apply geometry density once; theme changes and reopens must never rescale."""
    if dialog.property('densityApplied'):
        return
    from settings_design import prepare_dialog
    prepare_dialog(dialog)
    dialog.setProperty('densityApplied', True)
    dialog.setProperty('compactDialog', True)
    size = dialog.size()
    minimum = dialog.minimumSize()
    compact_widget_tree(dialog)
    dialog.setMinimumSize(compact_px(minimum.width()),compact_px(minimum.height()))
    dialog.resize(compact_px(size.width()),compact_px(size.height()))
    from settings_design import finish_dialog
    finish_dialog(dialog)


def compact_widget_tree(root):
    """Apply density to a newly constructed settings subtree exactly once."""
    for widget in [root] + root.findChildren(QWidget):
        if widget is not root and widget.window() is not root.window():
            continue
        for axis in ('Width', 'Height'):
            lower = getattr(widget, 'minimum'+axis)()
            upper = getattr(widget, 'maximum'+axis)()
            if lower == upper and upper < 16777215:
                getattr(widget, 'setFixed'+axis)(compact_px(lower))
        if isinstance(widget, QAbstractItemView):
            icons = widget.iconSize()
            if icons.isValid():widget.setIconSize(QSize(compact_px(icons.width()), compact_px(icons.height())))
        layout = widget.layout()
        def compress(current):
            margins=current.contentsMargins()
            current.setContentsMargins(*(compact_px(v) for v in (margins.left(),margins.top(),margins.right(),margins.bottom())))
            if current.spacing() >= 0:current.setSpacing(compact_px(current.spacing()))
            if hasattr(current,'horizontalSpacing'):
                for name in ('HorizontalSpacing','VerticalSpacing'):
                    value=getattr(current,name[0].lower()+name[1:])()
                    if value>=0:getattr(current,'set'+name)(compact_px(value))
            for i in range(current.count()):
                child=current.itemAt(i).layout()
                if child is not None:compress(child)
        if layout is not None:compress(layout)


def density_stylesheet(stylesheet,factor=UI_DENSITY):
    """Scope compact metrics to dialogs/menus; desktop card metrics remain local."""
    import re
    rules=[]
    for selectors,body in re.findall(r'([^{}]+)\{([^{}]*)\}',stylesheet):
        # The base stylesheet already supplies colors and other fixed values.
        # Keep the DPI overlay limited to declarations that contain pixel metrics.
        body = ';'.join(part for part in body.split(';') if re.search(r'\d+px', part))
        if not body:
            continue
        scoped=[]
        for selector in selectors.split(','):
            selector=selector.strip()
            if selector=='*':scoped.extend(('QDialog','QDialog *','QMenu','QToolTip'))
            elif selector.startswith(('QDialog','QMessageBox','QMenu','QToolTip')):scoped.append(selector)
            else:scoped.append('QDialog '+selector)
        def scale(match):
            number=int(match.group(1));prefix=body[:match.start()].rsplit(';',1)[-1]
            value=max(10,round(number*factor)) if 'font-size' in prefix else max(1,round(number*factor)) if number>0 else 0
            return str(value)+'px'
        rules.append(', '.join(scoped)+' {'+re.sub(r'(\d+)px',scale,body)+'}')
    return '\n'.join(rules)


THEME_COLORS = [('冰川蓝','#8fbfe0'), ('薄荷绿','#8fc9b0'), ('青碧','#70b9bc'),
                ('雾紫','#b3a0d6'), ('樱花粉','#dea6bb'), ('暖杏','#e5ba8d'), ('石墨灰','#8a95a5')]


class ColorSwatch(QToolButton):
    def __init__(self, field, name, color, parent):
        super().__init__(parent)
        self.field, self.color = field, color
        self.setFixedSize(32, 30)
        self.setAccessibleName(name+' '+color)
        self.setToolTip(name+' · '+color)
        self.clicked.connect(lambda: field.setText(color))
        field.textChanged.connect(self.update)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        chosen = self.field.text().strip().casefold() == self.color
        p.setPen(QPen(self.palette().color(QPalette.Text), 1.5) if chosen or self.property('keyboardFocus') else Qt.NoPen)
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1,1,-1,-1), 6, 6)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.color))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(5,5,-5,-5), 4, 4)
        if self.underMouse():
            p.setPen(QPen(self.palette().color(QPalette.Text), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(4,4,-4,-4), 5, 5)


class ThemeSwatches(QWidget):
    def __init__(self, field):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0,0,0,0)
        row.setSpacing(6)
        self.buttons = []
        for name, color in THEME_COLORS:
            swatch = ColorSwatch(field, name, color, self)
            row.addWidget(swatch)
            self.buttons.append(swatch)
        row.addStretch()


class CaptionButton(QToolButton):
    """DPI-independent thin strokes, with native button keyboard semantics."""
    def __init__(self, window, close=False):
        super().__init__(window)
        self.close_button = close
        self.setObjectName('CaptionClose' if close else 'CaptionMinimize')
        self.setFixedSize(36, 32)
        self.setAccessibleName('关闭' if close else '最小化')
        self.setToolTip(self.accessibleName())
        self.clicked.connect(window.reject if close else window.showMinimized)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if self.underMouse() or self.isDown() or self.property('keyboardFocus'):
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor('#c5343f') if self.close_button else self.palette().color(QPalette.AlternateBase))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(1,1,-1,-1), 6, 6)
        color = QColor('white') if self.close_button and self.underMouse() else self.palette().color(QPalette.Text)
        painter.setPen(QPen(color, 1.4, Qt.SolidLine, Qt.RoundCap))
        cx, cy = self.width()/2, self.height()/2
        if self.close_button:
            painter.drawLine(int(cx-4), int(cy-4), int(cx+4), int(cy+4))
            painter.drawLine(int(cx+4), int(cy-4), int(cx-4), int(cy+4))
        else: painter.drawLine(int(cx-5), int(cy), int(cx+5), int(cy))


class SettingsHeader(QWidget):
    def __init__(self, window, caption='大肥鱼Dock 设置'):
        super().__init__(window)
        self.drag_offset = None
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        icon = QLabel()
        icon.setFixedSize(24,24)
        icon.setPixmap(window.windowIcon().pixmap(22,22))
        icon.setAttribute(Qt.WA_TransparentForMouseEvents)
        row.addWidget(icon)
        row.addSpacing(4)
        title = label(caption, 'title')
        title.setAttribute(Qt.WA_TransparentForMouseEvents)
        row.addWidget(title)
        row.addStretch()
        self.minimize = CaptionButton(window)
        self.close = CaptionButton(window, True)
        row.addWidget(self.minimize)
        row.addWidget(self.close)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.drag_offset = event.globalPos()-self.window().pos()

    def mouseMoveEvent(self, event):
        if self.drag_offset is not None and event.buttons() & Qt.LeftButton:
            self.window().move(event.globalPos()-self.drag_offset)

    def mouseReleaseEvent(self, event): self.drag_offset = None


class SettingsGrip(QSizeGrip):
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(self.palette().color(QPalette.Mid), 1.2, Qt.SolidLine, Qt.RoundCap))
        for distance in (4, 8):
            painter.drawLine(self.width()-distance, self.height()-2, self.width()-2, self.height()-distance)


class PopupDelegate(QStyledItemDelegate):
    flags = Qt.AlignLeft | Qt.AlignTop | Qt.TextWrapAnywhere

    def icon_width(self,index):
        return widget_px(self.parent(),24) if index.data(Qt.DecorationRole) is not None else 0

    def text_bounds(self,metrics,text,width):
        return metrics.boundingRect(QRect(0,0,max(1,width),10000),self.flags,text)

    def measured_height(self,index,metrics):
        view=self.parent()
        reserve=widget_px(view,40)+self.icon_width(index)
        width=max(1,view.row_width-reserve)
        text=str(index.data(Qt.DisplayRole) or '')
        height=self.text_bounds(metrics,text,width).height()
        return max(widget_px(view,31),metrics.height()+6,height+widget_px(view,12))

    def sizeHint(self, option, index):
        view=self.parent()
        return QSize(view.row_width,self.measured_height(index,QFontMetrics(view.font())))

    def paint(self,painter,option,index):
        view=self.parent()
        rect=QRectF(option.rect).adjusted(1,1,-1,-1)
        palette=view.combo.control_palette()
        enabled=bool(index.flags()&Qt.ItemIsEnabled)
        selected=bool(option.state&(QStyle.State_Selected|QStyle.State_MouseOver)) and enabled
        checked=index.row()==view.combo.currentIndex()
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        if selected or checked:
            tone=palette.color(QPalette.Highlight)
            if not selected:tone.setAlpha(115)
            painter.setPen(Qt.NoPen);painter.setBrush(tone)
            painter.drawRoundedRect(rect,6,6)
        ink=palette.color(QPalette.Text if enabled else QPalette.Mid)
        painter.setPen(ink);painter.setFont(view.font())
        left=rect.left()+widget_px(view,9)
        icon=index.data(Qt.DecorationRole)
        if isinstance(icon,QIcon) and not icon.isNull():
            side=min(16,round(rect.height()-4))
            icon.paint(painter,QRect(round(left),round(rect.center().y()-side/2),side,side))
            left+=self.icon_width(index)
        width=max(1,rect.right()-left-widget_px(view,23))
        text=str(index.data(Qt.DisplayRole) or '')
        need=self.text_bounds(painter.fontMetrics(),text,round(width)).height()
        height=min(need,rect.height()-4)
        painter.save()
        area=QRectF(left,rect.center().y()-height/2,width,height)
        painter.setClipRect(area)
        painter.drawText(area,self.flags,text)
        painter.restore()
        if checked:
            x,y=rect.right()-widget_px(view,12),rect.center().y()
            painter.setPen(QPen(palette.color(QPalette.Link),1.4,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
            mark=QPainterPath(QPointF(x-4,y));mark.lineTo(x-1,y+3);mark.lineTo(x+4,y-3)
            painter.drawPath(mark)
        painter.restore()

    def helpEvent(self,event,view,option,index):
        text=str(index.data(Qt.DisplayRole) or '')
        extra=index.data(Qt.ToolTipRole)
        width=max(1,view.row_width-widget_px(view,40)-self.icon_width(index))
        metrics=QFontMetrics(view.font())
        if extra or metrics.horizontalAdvance(text)>width:
            message=text+'\n'+str(extra) if extra and extra!=text else text
            QToolTip.showText(event.globalPos(),message,view)
            return True
        return super().helpEvent(event,view,option,index)


def menu_heading(menu,title):
    heading=menu.addAction(title)
    heading.setEnabled(False)
    heading.setProperty('componentHeading',True)
    return heading


def menu_group(menu,title,icon):
    from settings_design import navigation_icon
    group=menu.addMenu(title)
    group.menuAction().setIcon(navigation_icon(icon,menu.palette()))
    return group


class AlignedMenu(QMenu):
    """One text column for checked, ordinary and submenu actions."""
    def __init__(self, *args):
        super().__init__(*args)
        # The custom rounded surface needs an alpha-capable, borderless popup;
        # otherwise QMenu's style/native window paints square corners beneath it.
        self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAutoFillBackground(False)
        self.setProperty('roundedPopup', True)

    def addMenu(self, title):
        if isinstance(title, str):
            menu = self.new_submenu(title)
            super().addMenu(menu)
            return menu
        return super().addMenu(title)

    def new_submenu(self,title):
        return AlignedMenu(title,self)

    def showEvent(self, event):
        super().showEvent(event)
        parent = self.parentWidget()
        if not isinstance(parent, QMenu) or parent.activeAction() is not self.menuAction():
            return
        bounds = parent.frameGeometry()
        screen = QApplication.screenAt(parent.mapToGlobal(parent.actionGeometry(self.menuAction()).center()))
        if screen is None:
            return
        work = screen.availableGeometry()
        # Continue a cascade in the direction the parent actually opened. At
        # a screen edge Qt can otherwise double back over the first menu.
        grandparent = parent.parentWidget()
        if isinstance(grandparent, QMenu) and grandparent.isVisible():
            opens_right = bounds.center().x() >= grandparent.frameGeometry().center().x()
        else:
            opens_right = self.frameGeometry().center().x() >= bounds.center().x()
        left, right = bounds.left() - self.width(), bounds.right() + 1
        preferred, other = (right, left) if opens_right else (left, right)
        last_x = max(work.left(), work.right() - self.width() + 1)
        def on_screen(x):
            return max(work.left(), min(x, last_x))
        x = min((preferred, other), key=lambda position: abs(on_screen(position) - position))
        self.move(on_screen(x), self.y())

    def paintEvent(self, event):
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.transparent)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.setRenderHint(QPainter.Antialiasing)
        palette = self.palette()
        font = self.font(); font.setUnderline(False); p.setFont(font)
        p.setPen(QPen(palette.color(QPalette.Mid), .7))
        p.setBrush(QApplication.palette().color(QPalette.Base))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.5,.5,-.5,-.5), 7, 7)
        for action in self.actions():
            if not action.isVisible(): continue
            rect = self.actionGeometry(action)
            if action.property('componentHeading'):
                p.save()
                heading=QFont(font);heading.setWeight(QFont.DemiBold);p.setFont(heading)
                p.setPen(palette.color(QPalette.Text))
                p.drawText(rect.adjusted(compact_px(12),0,-8,0),Qt.AlignVCenter,action.text())
                line=palette.color(QPalette.Mid);line.setAlpha(85)
                p.setPen(QPen(line,1))
                p.drawLine(rect.left()+compact_px(10),rect.bottom(),rect.right()-compact_px(4),rect.bottom())
                p.restore()
                continue
            if action.isSeparator():
                p.setPen(QPen(palette.color(QPalette.Mid), .5))
                p.drawLine(rect.left()+12, rect.center().y(), rect.right()-12, rect.center().y())
                continue
            if action == self.activeAction() and action.isEnabled():
                p.setPen(Qt.NoPen); p.setBrush(palette.color(QPalette.Highlight))
                p.drawRoundedRect(QRectF(rect).adjusted(3,1,-3,-1), 4, 4)
            ink = palette.color(QPalette.Text if action.isEnabled() else QPalette.Mid)
            p.setPen(ink)
            p.drawText(rect.adjusted(compact_px(30),0,-compact_px(20),0), Qt.AlignVCenter, action.text().replace('&',''))
            if action.isChecked():
                path = QPainterPath(); y = rect.center().y()
                path.moveTo(rect.left()+compact_px(11),y); path.lineTo(rect.left()+compact_px(14),y+compact_px(3)); path.lineTo(rect.left()+compact_px(20),y-compact_px(4))
                p.setPen(QPen(ink,1.5,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin)); p.drawPath(path)
            elif not action.icon().isNull():
                side=compact_px(16)
                action.icon().paint(p,rect.left()+compact_px(8),rect.center().y()-side//2,side,side)
            if action.menu():
                path = QPainterPath(); x,y = rect.right()-compact_px(13),rect.center().y()
                path.moveTo(x-2,y-3); path.lineTo(x+1,y); path.lineTo(x-2,y+3)
                p.setPen(QPen(ink,1.4)); p.drawPath(path)


class PopupList(QListView):
    def __init__(self, combo, parent):
        super().__init__(parent)
        self.combo = combo
        self.row_width = 160

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.combo.choose_popup(self.currentIndex())
            event.accept()
        elif event.key()==Qt.Key_Escape:
            self.combo.hidePopup(); event.accept()
        else: super().keyPressEvent(event)


class ComboPopupFrame(QFrame):
    def __init__(self,combo):
        super().__init__(combo,Qt.Popup|Qt.FramelessWindowHint|Qt.NoDropShadowWindowHint|Qt.BypassGraphicsProxyWidget)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setObjectName('ComboPopupFrame')

    def paintEvent(self,event):
        painter=QPainter(self);painter.setRenderHint(QPainter.Antialiasing)
        palette=self.parentWidget().control_palette()
        edge=palette.color(QPalette.Mid);edge.setAlpha(115)
        painter.setPen(QPen(edge,.8));painter.setBrush(palette.color(QPalette.Base))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5,.5,-.5,-.5),8,8)


class ModernComboBox(QComboBox):
    def __init__(self, *args):
        super().__init__(*args)
        self.setProperty('modern', True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMaxVisibleItems(9)
        self.setMinimumContentsLength(5)
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self._popup = None
        self._popup_view = None

    def view(self):
        if self._popup_view is not None:
            return self._popup_view
        self._popup = ComboPopupFrame(self)
        layout = QVBoxLayout(self._popup)
        layout.setContentsMargins(4,4,4,4)
        view = self._popup_view = PopupList(self, self._popup)
        view.setObjectName('ComboPopup')
        # PopupDelegate owns the text and check-mark insets. A parent table or
        # combo stylesheet must not add a second set of insets around each row.
        view.setStyleSheet('QListView#ComboPopup, QListView#ComboPopup::item {padding:0;margin:0;border:0;}')
        view.setUniformItemSizes(False)
        view.setMouseTracking(True)
        view.viewport().setAutoFillBackground(False)
        view.setResizeMode(QListView.Adjust)
        view.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        view.setItemDelegate(PopupDelegate(view))
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        layout.addWidget(view)
        view.clicked.connect(self.choose_popup)
        return view

    def choose_popup(self, index):
        if index.isValid() and not (index.flags()&Qt.ItemIsEnabled and index.flags()&Qt.ItemIsSelectable):
            return
        if index.isValid():
            self.setCurrentIndex(index.row())
            self.activated[int].emit(index.row())
            self.activated[str].emit(self.currentText())
        self.hidePopup()

    def showPopup(self):
        if not self.isEnabled() or not self.count(): return
        from capsule_scale import content_scale, native_host, widget_rect
        host=native_host(self)
        embedded=host is not self.window()
        scale=content_scale(host) if embedded else 1.
        view = self.view()
        view.setModel(self.model())
        view.setModelColumn(self.modelColumn())
        view.setRootIndex(self.rootModelIndex())
        font=self.font()
        if embedded:
            font.setPixelSize(max(1,round(QFontInfo(font).pixelSize()*scale)))
        view.setFont(font)
        self._popup.setProperty('interfaceScale',UI_DENSITY*scale if embedded else None)
        self._popup.ensurePolished();view.ensurePolished()
        view.setCurrentIndex(self.model().index(self.currentIndex(),self.modelColumn(),self.rootModelIndex()))
        if embedded:
            anchor=widget_rect(host,self,self.rect()).toAlignedRect().translated(host.mapToGlobal(QPoint()))
        else:
            anchor=QRect(self.mapToGlobal(QPoint()),self.size())
        point = QPoint(anchor.left(),anchor.bottom()+4)
        screen = QApplication.screenAt(point) or QApplication.primaryScreen()
        bounds = screen.availableGeometry().adjusted(5,5,-5,-5)
        metrics=QFontMetrics(font)
        contents=max(metrics.horizontalAdvance(self.itemText(i))+(widget_px(self,24) if not self.itemIcon(i).isNull() else 0)
                     for i in range(self.count()))
        reserves=widget_px(view,40)+view.verticalScrollBar().sizeHint().width()+8
        width=min(bounds.width(),max(anchor.width(),widget_px(view,120),min(widget_px(view,780),contents+reserves)))
        view.row_width=max(1,width-8-view.verticalScrollBar().sizeHint().width())
        view.doItemsLayout()
        visible=min(self.count(),self.maxVisibleItems())
        first=min(max(0,self.currentIndex()-visible//2),self.count()-visible)
        height=8+sum(view.sizeHintForRow(i) for i in range(first,first+visible))
        top=anchor.top()-3
        below=max(0,bounds.bottom()-point.y()+1)
        above=max(0,top-bounds.top())
        upward=height>below and above>below
        room=above if upward else below
        height=min(height,room if room>=view.sizeHintForRow(first)+8 else bounds.height())
        if upward:point.setY(top-height)
        point.setX(max(bounds.left(),min(point.x(),bounds.right()-width+1)))
        point.setY(max(bounds.top(),min(point.y(),bounds.bottom()-height+1)))
        self._popup.setGeometry(point.x(),point.y(),width,height)
        self._popup.show()
        self._popup.raise_()
        view.scrollTo(view.currentIndex(),QAbstractItemView.PositionAtCenter)
        view.setFocus(Qt.PopupFocusReason)

    def hidePopup(self):
        if getattr(self, '_popup', None) is not None:
            self._popup.hide()
        super().hidePopup()

    def event(self,event):
        if event.type()==QEvent.ToolTip:
            value=self.currentText()
            if QFontMetrics(self.font()).horizontalAdvance(value)>self.text_rect().width():
                tip=self.toolTip()
                QToolTip.showText(event.globalPos(),value+('\n'+tip if tip and tip!=value else ''),self)
                return True
        return super().event(event)

    def text_rect(self):
        left=widget_px(self,10)
        if self.currentIndex()>=0 and not self.itemIcon(self.currentIndex()).isNull():left+=widget_px(self,22)
        return self.rect().adjusted(left,0,-widget_px(self,30),0)

    def control_palette(self):
        palette=self.palette()
        colors=getattr(self.window(),'colors',None) if self.property('glassField') else None
        if colors:
            for role,key in ((QPalette.Text,'ink'),(QPalette.Mid,'muted'),(QPalette.Base,'field'),
                             (QPalette.Window,'surface'),(QPalette.Button,'hover'),(QPalette.Highlight,'hover')):
                palette.setColor(role,QColor(colors[key]))
        return palette

    def paintEvent(self, event):
        if self.isEditable():
            super().paintEvent(event)
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        palette=self.control_palette()
        glass=self.property('glassField')
        ink=palette.color(QPalette.Text if self.isEnabled() else QPalette.Mid)
        hovered=self.underMouse() and self.isEnabled()
        edge=palette.color(QPalette.Mid)
        if self.hasFocus():
            edge=palette.color(QPalette.Link)
        elif glass:
            edge=QColor(ink);edge.setAlpha(58)
        else:
            edge.setAlpha(115)
        painter.setPen(QPen(edge,1 if self.hasFocus() else .75))
        if glass:
            surface=palette.color(QPalette.Button)
            surface.setAlpha(72 if hovered else 44)
        else:
            surface=palette.color(QPalette.Base if self.isEnabled() else QPalette.Window)
        if hovered and not glass:
            surface=surface.darker(103) if surface.lightness()>150 else surface.lighter(110)
        painter.setBrush(surface)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5,.5,-.5,-.5),6,6)
        rect=self.text_rect()
        if self.currentIndex()>=0:
            icon=self.itemIcon(self.currentIndex())
            if not icon.isNull():
                side=min(widget_px(self,17),self.height()-4)
                icon.paint(painter,QRect(widget_px(self,10),(self.height()-side)//2,side,side))
        painter.setPen(ink);painter.setFont(self.font())
        value=self.currentText() or self.placeholderText()
        painter.drawText(rect,Qt.AlignVCenter|Qt.AlignLeft,
                         painter.fontMetrics().elidedText(value,Qt.ElideRight,max(0,rect.width())))
        painter.setPen(QPen(ink,1.4,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
        cx, cy = self.width()-widget_px(self,14), self.height()/2
        path = QPainterPath()
        path.moveTo(cx-4, cy-2)
        path.lineTo(cx, cy+2)
        path.lineTo(cx+4, cy-2)
        painter.drawPath(path)


class ModernSpinBox(QSpinBox):
    def __init__(self, *args):
        super().__init__(*args)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.setProperty('modern', True)
        self.minus = QToolButton(self)
        self.plus = QToolButton(self)
        for widget, text, name, callback in [(self.minus, '−', '减少数值', self.stepDown),
                                              (self.plus, '+', '增加数值', self.stepUp)]:
            widget.setText(text)
            widget.setAccessibleName(name)
            widget.setObjectName('SpinStep')
            widget.setAutoRepeat(True)
            widget.setFocusPolicy(Qt.NoFocus)
            widget.clicked.connect(callback)
        self.valueChanged.connect(self.sync_steps)
        self.sync_steps()

    def sync_steps(self):
        self.minus.setEnabled(self.value() > self.minimum())
        self.plus.setEnabled(self.value() < self.maximum())

    def showEvent(self, event):
        self.sync_steps()
        super().showEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        step=widget_px(self,26)
        y = (self.height()-step)//2
        self.minus.setGeometry(self.width()-widget_px(self,62), y, step, step)
        self.plus.setGeometry(self.width()-widget_px(self,32), y, step, step)


class ModernCheckBox(QCheckBox):
    """A wrapping native checkbox, retaining keyboard and accessibility behavior."""
    def __init__(self, *args):
        super().__init__(*args)
        policy = QSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def heightForWidth(self, width):
        return max(widget_px(self,30), self.fontMetrics().boundingRect(QRect(0,0,max(widget_px(self,50),width-widget_px(self,30)),1000),
                    Qt.TextWordWrap, self.text()).height()+widget_px(self,10))

    def sizeHint(self):
        width = min(widget_px(self,340), self.fontMetrics().horizontalAdvance(self.text())+widget_px(self,32))
        return QSize(width, self.heightForWidth(width))

    def minimumSizeHint(self): return QSize(widget_px(self,110), widget_px(self,30))

    def hitButton(self, point): return self.rect().contains(point)

    def paintEvent(self, event):
        painter = QPainter(self)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ''
        self.style().drawControl(QStyle.CE_CheckBox, option, painter, self)
        painter.setPen(self.palette().color(QPalette.Text if self.isEnabled() else QPalette.Mid))
        painter.drawText(self.rect().adjusted(widget_px(self,30),widget_px(self,4),0,-widget_px(self,4)), Qt.TextWordWrap | Qt.AlignVCenter, self.text())


class ReadableChecks(QProxyStyle):
    def styleHint(self, hint, option=None, widget=None, returnData=None):
        if hint == QStyle.SH_ComboBox_Popup: return 0
        return super().styleHint(hint, option, widget, returnData)

    def drawPrimitive(self, element, option, painter, widget=None):
        if element == QStyle.PE_FrameFocusRect:
            # Mouse focus must not leave an inner rounded frame after activation.
            if not option.state & QStyle.State_KeyboardFocusChange: return
            if widget is not None and widget.property('keyboardFocus') is False: return
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(option.palette.color(QPalette.Mid), 1.2))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(QRectF(option.rect).adjusted(1,1,-1,-1), 5, 5)
            painter.restore()
            return
        if element not in (QStyle.PE_IndicatorCheckBox, QStyle.PE_IndicatorItemViewItemCheck):
            return super().drawPrimitive(element, option, painter, widget)
        rect = QRectF(option.rect).adjusted(1,1,-1,-1)
        painter.save()
        painter.setRenderHint(painter.Antialiasing)
        checked = bool(option.state & (QStyle.State_On | QStyle.State_NoChange))
        ink = option.palette.color(QPalette.Text)
        paper = option.palette.color(QPalette.Base)
        painter.setPen(QPen(ink if checked else option.palette.color(QPalette.Mid), 1.1))
        painter.setBrush(ink if checked else paper)
        painter.drawRoundedRect(rect, 3, 3)
        if checked:
            tick = QPainterPath()
            tick.moveTo(rect.left()+rect.width()*.20, rect.top()+rect.height()*.52)
            tick.lineTo(rect.left()+rect.width()*.43, rect.top()+rect.height()*.75)
            tick.lineTo(rect.left()+rect.width()*.82, rect.top()+rect.height()*.26)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(paper, 1.8))
            painter.drawPath(tick)
        painter.restore()


class DialogChrome(QObject):
    def eventFilter(self, widget, event):
        # Construction/destruction events can arrive during Python cyclic GC.
        # Never inspect or repolish those partially constructed Qt objects.
        kind=event.type()
        if kind == QEvent.Wheel and isinstance(widget,QWidget):
            is_editor = isinstance(widget, (QLineEdit, QToolButton)) and isinstance(widget.parentWidget(), (QAbstractSpinBox, QComboBox))
            value_control=is_editor or isinstance(widget,(QAbstractSpinBox,QSlider,QComboBox))
            # Qt5 may stop propagation at a focused value control on Windows.
            # Route the original wheel gesture into the nearest scrollable page.
            parent = widget
            while not parent.isWindow():
                parent = parent.parentWidget()
                if isinstance(parent, QAbstractScrollArea):
                    if parent.property('scrollThroughContent') and (event.pixelDelta().y() or event.angleDelta().y()):
                        parent.wheelEvent(event)
                        return True
                    if not value_control:break
                    viewport = parent.viewport()
                    local = event.globalPosF() - QPointF(viewport.mapToGlobal(QPoint()))
                    forwarded = QWheelEvent(local, event.globalPosF(), event.pixelDelta(), event.angleDelta(),
                                            event.buttons(), event.modifiers(), event.phase(), event.inverted(),
                                            event.source())
                    forwarded.setTimestamp(event.timestamp())
                    QApplication.sendEvent(viewport, forwarded)
                    break
            if value_control:event.accept()
            return value_control
        if kind not in (QEvent.FocusIn,QEvent.FocusOut,QEvent.MouseButtonPress,QEvent.KeyPress,QEvent.Show):return False
        from PyQt5 import sip
        if sip.isdeleted(widget) or getattr(self,'_polishing',False):return False

        if isinstance(widget, (QPushButton, QToolButton, QCheckBox)):
            keyboard = None
            if event.type() == QEvent.FocusIn:
                keyboard = event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason, Qt.ShortcutFocusReason)
            elif event.type() in (QEvent.MouseButtonPress, QEvent.FocusOut): keyboard = False
            elif event.type() == QEvent.KeyPress: keyboard = True
            if keyboard is not None and widget.property('keyboardFocus') != keyboard:
                widget.setProperty('keyboardFocus', keyboard)
                self._polishing=True
                try:
                    widget.style().unpolish(widget)
                    widget.style().polish(widget)
                    widget.update()
                finally:self._polishing=False
        if event.type() == QEvent.Show and isinstance(widget, QDialog):
            from popup_style import prepare_popup
            prepare_popup(widget)
        if event.type() == QEvent.Show and isinstance(widget, QDialog) and not widget.windowFlags() & Qt.FramelessWindowHint:
            import ctypes
            from ctypes import wintypes
            api = ctypes.windll.dwmapi
            api.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
            palette = widget.palette()
            ground = palette.color(QPalette.Window)
            dark = ctypes.c_int(ground.lightness() < 128)
            handle = int(widget.winId())
            api.DwmSetWindowAttribute(handle, 20, ctypes.byref(dark), ctypes.sizeof(dark))
            for attribute, color in [(35, ground), (36, palette.color(QPalette.WindowText))]:
                value = wintypes.DWORD(color.red() | color.green()<<8 | color.blue()<<16)
                api.DwmSetWindowAttribute(handle, attribute, ctypes.byref(value), ctypes.sizeof(value))
        return False


def apply_theme(app, light):
    if getattr(app, "_fish_theme_light", None)==bool(light) and hasattr(app,"_base_stylesheet"):return
    if not hasattr(app, '_fish_icon'):
        import sys
        from pathlib import Path
        app._fish_icon = QIcon(str(Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent.parent))/'assets'/'dock.ico'))
        app.setWindowIcon(app._fish_icon)
    # Keep the base style alive for the entire QApplication. Replacing proxy
    # styles under live stylesheet widgets leaves native cached style pointers
    # vulnerable during teardown after repeated preset/theme changes.
    if not hasattr(app, '_fish_style'):
        QPixmapCache.setCacheLimit(1536)
        app._fish_style = ReadableChecks(QStyleFactory.create('Fusion'))
        app.setStyle(app._fish_style)
    app.setFont(QFont('Microsoft YaHei UI', 10))
    colors = ({'ground':'#f0f5f8','surface':'#ffffff','text':'#17191c','muted':'#5c626c',
               'line':'#d5d9df','hover':'#eceff3','primary':'#22262c','on':'#ffffff',
               'danger':'#b4232c','selection':'#e9eaec'} if light else
              {'ground':'#161719','surface':'#202124','text':'#f1f2f4','muted':'#b4b8c0',
               'line':'#44474e','hover':'#303238','primary':'#f1f2f4','on':'#18191c',
               'danger':'#ff8e99','selection':'#303236'})
    p = QPalette()
    for role, key in [(QPalette.Window,'ground'), (QPalette.Base,'surface'),
                      (QPalette.AlternateBase,'ground'), (QPalette.WindowText,'text'),
                      (QPalette.Text,'text'), (QPalette.Button,'surface'),
                      (QPalette.ButtonText,'text'), (QPalette.Highlight,'selection'),
                      (QPalette.HighlightedText,'text'), (QPalette.ToolTipBase,'surface'),
                      (QPalette.ToolTipText,'text'), (QPalette.PlaceholderText,'muted')]:
        p.setColor(role, QColor(colors[key]))
    for role in (QPalette.Text, QPalette.WindowText, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor(colors['muted']))
    p.setColor(QPalette.Mid, QColor('#7a808a' if light else '#858b95'))
    p.setColor(QPalette.Midlight,QColor(colors['line']))
    p.setColor(QPalette.Link, QColor('#225eaa' if light else '#8fc2ff'))
    p.setColor(QPalette.LinkVisited, QColor('#225eaa' if light else '#8fc2ff'))
    app.setPalette(p)
    families=set(QFontDatabase().families())
    colors['number_font']=next((name for name in ('Segoe UI Variable Text','Segoe UI Variable','Segoe UI') if name in families),'Microsoft YaHei UI')
    stylesheet = '''
        * {font-family:"Microsoft YaHei UI"; font-size:13px;}
        QDialog QSpinBox {font-family:"%(number_font)s";font-weight:400;}
        QDialog[compactDialog="true"] QLabel, QDialog[compactDialog="true"] QLineEdit,
        QDialog[compactDialog="true"] QComboBox, QDialog[compactDialog="true"] QSpinBox,
        QDialog[compactDialog="true"] QCheckBox, QDialog[compactDialog="true"] QPushButton,
        QDialog[compactDialog="true"] QListWidget {font-size:14px;}
        QDialog[compactDialog="true"] QLabel[role="title"] {font-size:20px; font-weight:600;}
        QDialog[compactDialog="true"] QLabel[role="page-title"] {font-size:17px; font-weight:600;}
        QDialog[compactDialog="true"] QLineEdit, QDialog[compactDialog="true"] QSpinBox,
        QDialog[compactDialog="true"] QComboBox {padding-top:5px; padding-bottom:5px; min-height:22px;}
        QDialog[compactDialog="true"] QPushButton {padding-top:5px; padding-bottom:5px; min-height:22px;}
        QDialog, QMessageBox {background:%(ground)s; color:%(text)s;}
        QDialog[compactDialog="true"] {border:1px solid %(line)s;}
        QLabel {color:%(text)s; background:transparent;}
        QLabel[role="title"] {font-size:22px; font-weight:600;}
        QLabel[role="muted"] {color:%(muted)s;}
        QLabel[role="section"] {font-size:15px; font-weight:600;}
        QPushButton {background:%(surface)s; color:%(text)s; border:1px solid %(line)s;
            border-radius:8px; padding:8px 16px; min-height:22px;}
        QPushButton:hover {background:%(hover)s;}
        QLineEdit:focus, QSpinBox:focus, QComboBox:focus {border:1px solid %(text)s;}
        QPushButton:pressed {background:%(selection)s;}
        QPushButton[role="primary"] {background:%(primary)s; color:%(on)s; border-color:%(primary)s;}
        QPushButton[role="primary"]:hover {border:1px solid %(muted)s;}
        QPushButton[role="danger"] {color:%(danger)s;}
        QPushButton[keyboardFocus="true"] {border:1px solid %(text)s;}
        QPushButton:disabled {color:%(muted)s; background:%(ground)s; border-color:%(line)s;}
        QLineEdit, QPlainTextEdit, QSpinBox, QComboBox {background:%(surface)s; color:%(text)s;
            border:1px solid %(line)s; border-radius:8px; padding:8px 12px; min-height:22px;}
        QComboBox {padding-right:34px;}
        QComboBox[modern="true"]::drop-down {border:0; width:32px; background:transparent;}
        QComboBox[modern="true"]::down-arrow {image:none; width:0; height:0;}
        QSpinBox[modern="true"] {padding-right:68px;}
        QSpinBox QLineEdit {border:0; background:transparent; padding:0; min-height:0;}
        QDialog[compactDialog="true"] QSpinBox QLineEdit {border:0; background:transparent; padding:0; min-height:0;}
        QToolButton#SpinStep {border:0; border-radius:5px; background:transparent; color:%(muted)s; font-size:16px;}
        QToolButton#SpinStep:hover {background:%(hover)s; color:%(text)s;}
        QToolButton#SpinStep:pressed {background:%(selection)s;}
        QToolButton#SpinStep:disabled {color:%(line)s;}
        QComboBox QAbstractItemView {background:%(surface)s; color:%(text)s;
            border:1px solid %(line)s; outline:0; selection-background-color:%(selection)s;
            selection-color:%(text)s; padding:5px;}
        QComboBox QAbstractItemView::item {min-height:28px; padding:4px 8px; border:0;}
        QFrame#ComboPopupFrame, QListView#ComboPopup {background:transparent; border:0; padding:0; outline:0;}
        QListWidget {background:%(surface)s; color:%(text)s; border:1px solid %(line)s; border-radius:8px; padding:6px;}
        QListWidget::item {min-height:30px; padding:7px 10px; border-radius:4px;}
        QListWidget::item:selected {background:%(selection)s; color:%(text)s;}
        QListWidget::item:hover {background:%(hover)s;}
        QListWidget#SettingsNav {background:transparent; border:0; padding:0; outline:0;}
        QListWidget#SettingsNav::item {height:28px; min-height:28px; padding:8px 12px; margin:2px 0; border-radius:8px; color:%(muted)s;}
        QListWidget#SettingsNav::item:selected {background:%(selection)s; color:%(text)s; font-weight:600;}
        QListWidget#SettingsNav::item:hover {background:%(hover)s;}
        QLabel[role="page-title"] {font-size:18px; font-weight:600;}
        QCheckBox {color:%(text)s; spacing:9px; padding:4px 0;}
        QCheckBox::indicator {width:18px; height:18px;}
        QTabBar::tab {background:transparent; color:%(muted)s; padding:10px 16px; border-bottom:2px solid transparent;}
        QTabBar::tab:selected {color:%(text)s; border-bottom:2px solid %(text)s;}
        QTabWidget::pane {border:0;}
        QScrollArea {border:0; background:transparent;}
        QScrollArea > QWidget > QWidget {background:%(ground)s;}
        QScrollBar:vertical {background:transparent; width:10px; margin:0;}
        QScrollBar::handle:vertical {background:%(line)s; min-height:30px; border-radius:5px;}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {height:0;}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {background:transparent;}
        QScrollBar:horizontal {background:transparent; height:8px; margin:0;}
        QScrollBar::handle:horizontal {background:%(line)s; min-width:30px; border-radius:4px;}
        QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {width:0;}
        QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {background:transparent;}
        QMenu {background:%(surface)s; color:%(text)s; border:1px solid %(line)s; padding:5px;}
        QMenu[roundedPopup="true"] {background:transparent; border:0; padding:4px 2px;}
        QMenu::item {padding:7px 26px 7px 22px; border-radius:4px;}
        QMenu[roundedPopup="true"]::item {padding:10px 21px 10px 30px;}
        QMenu::item:selected {background:%(selection)s;}
        QMenu::separator {height:1px; background:%(line)s; margin:5px 10px;}
        QToolTip {background:%(surface)s; color:%(text)s; border:1px solid %(line)s; padding:6px;}
    ''' % colors
    from settings_design import stylesheet as grouped_stylesheet
    stylesheet += grouped_stylesheet(colors)
    app._base_stylesheet=stylesheet
    app.setStyleSheet(stylesheet + density_stylesheet(stylesheet))
    app._fish_theme_light=bool(light)
    from PyQt5 import sip
    for window in app.topLevelWidgets():
        if sip.isdeleted(window):continue
        if isinstance(window,QDialog):
            from popup_style import prepare_popup
            prepare_popup(window)
        if window.isVisible() and hasattr(window,'refresh_interface_style'):window.refresh_interface_style()
    if not hasattr(app, '_chrome_filter'):
        app._chrome_filter = DialogChrome(app)
        from ui_events import observe
        observe(app, app._chrome_filter, (QEvent.Wheel, QEvent.FocusIn, QEvent.FocusOut,
                                          QEvent.MouseButtonPress, QEvent.KeyPress, QEvent.Show))


def label(text, role=None):
    widget = QLabel(text)
    widget.setWordWrap(True)
    if role:
        widget.setProperty('role', role)
    return widget


def button(text, callback, role=None):
    widget = QPushButton(text)
    widget.setAutoDefault(False)
    if role:
        widget.setProperty('role', role)
    widget.clicked.connect(callback)
    return widget


def exec_dialog(dialog):
    """Release temporary modal settings and their signals after the modal loop."""
    try:return dialog.exec_()
    finally:dialog.deleteLater()


def shutdown_ui(app):
    """Delete GUI resources while QApplication and its paint/style services live."""
    from PyQt5 import sip
    if hasattr(app, '_chrome_filter'):
        from ui_events import unobserve
        unobserve(app, app._chrome_filter)
    for widget in list(app.topLevelWidgets()):
        if not sip.isdeleted(widget):
            widget.hide()
            widget.deleteLater()
    # Tests use nested loops; simply returning would leave deferred native widget
    # destruction to Python interpreter teardown, after Qt services start dying.
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
