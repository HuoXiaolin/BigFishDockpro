"""Light grouped settings, using the existing Qt controls and save semantics."""
from PyQt5.QtCore import Qt, QSize, QTimer, QEvent, QRectF
from PyQt5.QtGui import QPainter, QColor, QPen, QFont, QPalette, QIcon, QPixmap
from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QFormLayout, QLabel, QCheckBox, QSpinBox, QSlider, QLineEdit, QComboBox,
    QPlainTextEdit, QScrollArea, QSizePolicy, QApplication, QLayout, QStyle, QStyleOptionSlider,
    QListWidget, QListWidgetItem, QStyledItemDelegate)


class SettingsNavDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        if index.data(Qt.UserRole) is not None:
            return super().paint(painter, option, index)
        rect = option.rect.adjusted(7, 3 if index.row() else 0, -5, 0)
        painter.save()
        painter.setPen(option.palette.color(QPalette.Disabled, QPalette.WindowText))
        painter.setFont(index.data(Qt.FontRole) or option.font)
        painter.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter, index.data(Qt.DisplayRole))
        painter.restore()


def navigation_icon(kind, palette):
    from dock_extras import symbol
    light = palette.color(QPalette.Window).lightness() > 128
    color = QColor('#526b7a' if light else '#bcc9d1')
    if kind=='settings':
        from flash_view import icon
        return icon('settings',color.name(),18)
    pixmap = QPixmap(40,40)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    if kind == 'favorite':
        from math import cos, sin, pi
        from PyQt5.QtGui import QPolygonF
        from PyQt5.QtCore import QPointF
        painter.setPen(QPen(color, 1.45, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPolygon(QPolygonF([QPointF(10+r*sin(i*pi/5), 10-r*cos(i*pi/5))
                                       for i, r in enumerate([8.4, 4.35]*5)]))
    elif kind in ('update','info','wave'):
        painter.setPen(QPen(color,1.3,Qt.SolidLine,Qt.RoundCap))
        if kind == 'info':
            painter.drawEllipse(QRectF(3,3,14,14))
            painter.drawLine(10,9,10,14)
            painter.drawPoint(10,6)
        elif kind == 'update':
            painter.drawArc(3,3,14,14,35*16,285*16)
            painter.drawLine(16,3,16,7)
            painter.drawLine(12,7,16,7)
        else:
            for x,height in ((4,4),(8,9),(12,14),(16,7)):
                painter.drawLine(x,10-height//2,x,10+height//2)
    else:
        symbol(painter,QRectF(0,0,20,20),kind,color)
    painter.end()
    return QIcon(pixmap)


class SettingsNavigation(QListWidget):
    """The same outline icons and themed list styling in both settings windows."""
    symbol_role = Qt.UserRole + 1

    def __init__(self):
        super().__init__()
        self.setObjectName('SettingsNav')
        self.setFixedWidth(158)
        self.setIconSize(QSize(16,16))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(self.ScrollPerPixel)
        self.setItemDelegate(SettingsNavDelegate(self))

    def add_group(self, title):
        heading = QListWidgetItem(title)
        heading.setFlags(Qt.NoItemFlags)
        self.addItem(heading)

    def add_page(self, title, symbol, page):
        item = QListWidgetItem(title)
        item.setData(self.symbol_role, symbol)
        item.setData(Qt.UserRole, page)
        item.setToolTip(title)
        self.addItem(item)
        self.set_page_icon(item)
        return item

    def fit_density(self):
        from ui_style import widget_px
        self.ensurePolished()
        size = widget_px(self,16)
        self.setIconSize(QSize(size,size))
        # Reserve eight full-width characters, plus the icon, item insets and scrollbar.
        rail_width = self.fontMetrics().horizontalAdvance('设置') * 4 + size + widget_px(self,42)
        rail_width += self.style().pixelMetric(QStyle.PM_ScrollBarExtent, None, self)
        self.setFixedWidth(max(widget_px(self,194), rail_width))
        heading = QFont(self.font())
        heading.setPixelSize(max(10, widget_px(self, 13)))
        heading.setWeight(QFont.DemiBold)
        for row in range(self.count()):
            item = self.item(row)
            if item.data(Qt.UserRole) is None:
                item.setFont(heading)
                item.setSizeHint(QSize(0, max(17, widget_px(self, 27 if row else 22))))

    def set_page_icon(self, item):
        item.setIcon(navigation_icon(item.data(self.symbol_role), self.palette()))

    def showEvent(self, event):
        super().showEvent(event)
        self.fit_density()

    def changeEvent(self,event):
        super().changeEvent(event)
        if event.type() == QEvent.PaletteChange:
            for row in range(self.count()):
                item = self.item(row)
                if item.data(self.symbol_role):self.set_page_icon(item)


def section_marker(form, text):
    from ui_style import label
    heading = label(text, 'section')
    heading.setProperty('settingsGroup', True)
    form.addRow(heading)


class ResponsiveFields(QWidget):
    """Two columns at normal width, a single column without smaller text."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(16)
        self.grid.setVerticalSpacing(10)
        self.grid.setSizeConstraint(QLayout.SetNoConstraint)
        self.cells = []
        self.columns = 1
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

    def minimumSizeHint(self):
        return QSize(0, self.grid.minimumSize().height())

    def fit_height(self):
        height=max(self.grid.minimumSize().height(),self.grid.heightForWidth(max(1,self.width())))
        if self.minimumHeight()!=height:self.setMinimumHeight(height)

    def event(self,event):
        result=super().event(event)
        if event.type() in (QEvent.LayoutRequest,QEvent.FontChange,QEvent.StyleChange) and self.isVisible() and hasattr(self,'grid'):
            self.fit_height()
        return result

    def add(self, widget, wide=False):
        self.cells.append((widget, wide))
        # During construction the editor has no final width yet. Add each cell
        # once and let the first resize choose the actual number of columns.
        if not self.isVisible() and self.columns == 1:
            self.grid.addWidget(widget, len(self.cells) - 1, 0)
        else:
            self.arrange()

    def arrange(self):
        from ui_style import widget_px
        cell_width = max((cell.minimumSizeHint().width() for cell, wide in self.cells if not wide), default=0)
        pair_width = max(widget_px(self, 410), cell_width * 2 + self.grid.horizontalSpacing())
        columns = 2 if self.width() >= pair_width else 1
        if self.columns == columns and self.grid.count() == len(self.cells):
            self.fit_height()
            return
        self.columns = columns
        while self.grid.count():
            self.grid.takeAt(0)
        row = column = 0
        for index, (widget, wide) in enumerate(self.cells):
            last = index + 1 == len(self.cells) or self.cells[index + 1][1]
            span = columns if wide or (not column and last) else 1
            self.grid.addWidget(widget, row, column, 1, span)
            column += span
            if column == columns:
                row += 1
                column = 0
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, 1 if columns == 2 else 0)
        self.fit_height()
        self.updateGeometry()

    def resizeEvent(self, event):
        self.arrange()
        super().resizeEvent(event)


class SettingsSlider(QSlider):
    """Native slider input with a flat, antialiased track and thumb."""
    def paintEvent(self,event):
        from ui_style import widget_px
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
        light=self.palette().color(QPalette.Window).lightness()>128
        option=QStyleOptionSlider();self.initStyleOption(option)
        handle=self.style().subControlRect(QStyle.CC_Slider,option,QStyle.SC_SliderHandle,self)
        radius=widget_px(self,5);margin=radius+1;cy=self.height()/2
        x=max(margin,min(self.width()-margin,handle.center().x()))
        track=QRectF(margin,cy-widget_px(self,2),max(0,self.width()-2*margin),widget_px(self,4))
        ink=QColor('#438aa7') if self.isEnabled() else self.palette().color(QPalette.Mid)
        p.setPen(Qt.NoPen);p.setBrush(QColor('#e4ebef' if light else '#42494e'));p.drawRoundedRect(track,2,2)
        p.setBrush(ink)
        filled=QRectF(track)
        if option.upsideDown:filled.setLeft(x)
        else:filled.setRight(x)
        p.drawRoundedRect(filled,2,2);p.drawEllipse(QRectF(x-radius,cy-radius,2*radius,2*radius))
        if self.hasFocus() and self.testAttribute(Qt.WA_KeyboardFocusChange):
            p.setPen(QPen(self.palette().color(QPalette.Text),1));p.setBrush(Qt.NoBrush)
            p.drawEllipse(QRectF(x-radius-2,cy-radius-2,2*radius+4,2*radius+4))


class NumericControl(QWidget):
    def __init__(self, spin):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.slider = SettingsSlider(Qt.Horizontal)
        self.slider.setRange(spin.minimum(), spin.maximum())
        self.slider.setValue(spin.value())
        self.slider.setAccessibleName(spin.accessibleName() + '滑块')
        self.slider.setFocusPolicy(Qt.StrongFocus)
        spin.setFixedWidth(106)
        layout.addWidget(self.slider, 1)
        layout.addWidget(spin)
        self.slider.valueChanged.connect(spin.setValue)
        spin.valueChanged.connect(self.slider.setValue)
        self.spin = spin
        self.slider.setEnabled(spin.isEnabled())
        spin.installEventFilter(self)
        self.setFocusProxy(spin)

    def eventFilter(self, obj, event):
        if obj is self.spin and event.type() == QEvent.EnabledChange:
            self.slider.setEnabled(self.spin.isEnabled())
        return super().eventFilter(obj, event)


def _item_widget(item):
    if item is None:
        return None
    if item.widget() is not None:
        return item.widget()
    if item.layout() is not None:
        layout = item.layout()
        layout.setParent(None)
        layout.setContentsMargins(0, 0, 0, 0)
        widget = QWidget()
        widget.setLayout(layout)
        return widget
    return None


def group_form(form, dialog):
    """Move existing controls, retaining identity, signals and validation."""
    if form.property('lightGroupsApplied'):
        return
    form.setProperty('lightGroupsApplied', True)
    rows = []
    while form.rowCount():
        row = form.takeRow(0)
        rows.append((_item_widget(row.labelItem), _item_widget(row.fieldItem)))
    if dialog.objectName() == 'SettingsDialog':
        group_main_form(form, rows)
        return
    form.setContentsMargins(10, 8, 10, 10) if dialog.objectName()=='SettingsDialog' else form.setContentsMargins(0, 4, 4, 8)
    form.setVerticalSpacing(14)
    form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    form.setRowWrapPolicy(QFormLayout.DontWrapRows)
    fields = None
    for caption, field in rows:
        if field is None:
            field, caption = caption, None
        if field is None:
            continue
        if caption is None and isinstance(field,QCheckBox):
            caption=QLabel('')
        if caption is None:
            fields = None
            form.addRow(field)
            continue
        title = caption.text() if isinstance(caption, QLabel) else ''
        if isinstance(field,QComboBox):
            field.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            field.setMinimumContentsLength(8)
            field.setMinimumWidth(0)
        if not title and not isinstance(field, QCheckBox):
            caption.deleteLater()
            fields = None
            form.addRow(field)
            continue
        if fields is None:
            fields = ResponsiveFields()
            form.addRow(fields)
        cell = QWidget()
        cell.setObjectName('SettingsField')
        layout = QVBoxLayout(cell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        if title:
            caption.setMinimumWidth(0)
            caption.setMaximumWidth(16777215)
            caption.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            caption.setProperty('role', 'field-label')
            layout.addWidget(caption)
            if isinstance(field, (QLineEdit, QSpinBox, QComboBox)):
                caption.setBuddy(field)
        else:
            caption.deleteLater()
        slider = isinstance(field,QSpinBox) and any(word in title for word in ('高光','不透明度','模糊强度','字号','图标大小','宽度比例'))
        layout.addWidget(NumericControl(field) if slider else field)
        wide = (not isinstance(field, (QComboBox,QSpinBox,QCheckBox)) or
                any(word in title for word in ('预设','配色方案')) or
                any(word in title for word in ('路径','地址','链接','字体','格式','目录','时段')))
        fields.add(cell, wide)


def group_main_form(form, rows):
    """Keep each functional group together; labels and fields share two columns."""
    form.setContentsMargins(13, 10, 13, 14)
    form.setVerticalSpacing(14)
    form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    form.setRowWrapPolicy(QFormLayout.DontWrapRows)
    group = fields = None

    def add(widget):
        if group is None:
            form.addRow(widget)
        else:
            group.addWidget(widget)

    for caption, field in rows:
        if field is None:
            field, caption = caption, None
        if field is None:
            continue
        if caption is None and isinstance(field, QLabel) and field.property('role') == 'section':
            box = QWidget()
            box.setObjectName('SettingsGroup')
            box.setAttribute(Qt.WA_StyledBackground)
            group = QVBoxLayout(box)
            group.setContentsMargins(16, 13, 16, 13)
            group.setSpacing(10)
            field.setProperty('role', 'group-title')
            group.addWidget(field)
            form.addRow(box)
            fields = None
            continue
        title = caption.text() if isinstance(caption, QLabel) else ''
        if not title and not isinstance(field, QCheckBox):
            if caption is not None:
                caption.deleteLater()
            add(field)
            fields = None
            continue
        if fields is None:
            fields = ResponsiveFields()
            add(fields)
        cell = QWidget()
        cell.setObjectName('SettingsField')
        statistic = title == '开始统计' or title.endswith(('次数', '时长'))
        reading = isinstance(field, QLabel) and not statistic
        layout = QHBoxLayout(cell) if reading else QVBoxLayout(cell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12 if reading else 4)
        if title:
            caption.setMinimumWidth(0)
            caption.setMaximumWidth(16777215)
            caption.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            caption.setProperty('role', 'field-label')
            if reading:
                caption.setFixedWidth(96)
                layout.addWidget(caption, 0, Qt.AlignTop)
            else:
                layout.addWidget(caption)
            if isinstance(field, (QLineEdit, QSpinBox, QComboBox)):
                caption.setBuddy(field)
        elif caption is not None:
            caption.deleteLater()
        if isinstance(field, QComboBox):
            if field.sizeAdjustPolicy() != QComboBox.AdjustToMinimumContentsLengthWithIcon:
                field.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            if field.minimumContentsLength() != 6:
                field.setMinimumContentsLength(6)
            field.setMinimumWidth(0)
        if isinstance(field, QLabel) and statistic:
            field.setProperty('role', 'setting-value')
        slider = isinstance(field, QSpinBox) and any(word in title for word in ('高光', '不透明度', '模糊强度', '字号', '图标大小', '宽度比例'))
        if reading:
            layout.addWidget(field, 1)
        else:
            layout.addWidget(NumericControl(field) if slider else field)
        wide = (reading or not isinstance(field, (QComboBox, QSpinBox, QCheckBox, QLabel)) or
                any(word in title for word in ('预设', '风格', '配色方案', '路径', '地址', '链接', '字体', '格式', '目录', '时段')))
        fields.add(cell, wide)


def prepare_dialog(dialog):
    if dialog.property('lightGroupsPrepared'):
        return
    dialog.setProperty('lightGroupsPrepared', True)
    dialog.setProperty('designPopup', True)
    owner=dialog.parentWidget()
    if owner is not None:
        # Component-local styles must not cascade into a settings window when
        # saving repolishes its owner (especially the note editor's text rules).
        owner_handle=owner.windowHandle()
        dialog.setParent(None,dialog.windowFlags())
        if owner_handle is not None:
            dialog.winId()
            dialog.windowHandle().setTransientParent(owner_handle)
    # Snapshot before rebuilding, so newly added layouts are never processed twice.
    if not dialog.property('simpleForms'):
        for form in list(dialog.findChildren(QFormLayout)):
            if form.parentWidget() and form.parentWidget().window() is dialog:
                group_form(form, dialog)
    from ui_style import SettingsHeader
    body = dialog.layout()
    if not isinstance(body, QVBoxLayout):
        return
    if dialog.objectName() == 'SettingsDialog':
        dialog.tabs.pages.setObjectName('SettingsSheet')
        dialog.tabs.pages.setContentsMargins(12,12,12,12)
        dialog.tabs.layout().setSpacing(14)
        return
    if dialog.findChild(SettingsNavigation) is not None:
        dialog.resize(max(720, dialog.width() + 92), max(440, dialog.height() + 52))
        dialog.setProperty('settingsCanvasSize', dialog.size())
    header_index = next((i for i in range(body.count()) if isinstance(body.itemAt(i).widget(),SettingsHeader)), None)
    if header_index is None:
        return
    # Keep the real footer outside the white sheet. Some managers have a status
    # label after the action row; that label stays in the footer as well.
    footer_index = body.count()
    for i in range(body.count()-1, header_index, -1):
        item = body.itemAt(i)
        if isinstance(item.layout(), QHBoxLayout):
            buttons = [item.layout().itemAt(j).widget() for j in range(item.layout().count())]
            if any(w is not None and hasattr(w,'text') and w.text() in ('关闭','取消','确定') for w in buttons):
                footer_index = i
                break
    if footer_index <= header_index+1:
        return
    sheet = QWidget()
    sheet.setObjectName('SettingsSheet')
    interior = QVBoxLayout(sheet)
    interior.setContentsMargins(22, 18, 22, 18)
    interior.setSpacing(14)
    for _ in range(footer_index-header_index-1):
        index = header_index+1
        stretch = body.stretch(index)
        item = body.takeAt(index)
        if item.widget() is not None:
            interior.addWidget(item.widget(), stretch, item.alignment())
        elif item.layout() is not None:
            layout=item.layout();layout.setParent(None)
            interior.addLayout(layout, stretch)
        else:
            interior.addItem(item)
    if dialog.findChildren(QFormLayout) and not dialog.findChildren(QScrollArea):
        # Short windows must scroll the form, never squeeze labels and editors
        # into overlapping rows. Lists and existing tabbed scroll panes keep
        # their own scrolling behavior.
        frame=QWidget();frame.setObjectName('SettingsSheet')
        frame_layout=QVBoxLayout(frame);frame_layout.setContentsMargins(8,8,8,8)
        scroll=QScrollArea();scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidgetResizable(True);scroll.setMinimumSize(0,0)
        sheet.setObjectName('SettingsContents');scroll.setWidget(sheet)
        frame_layout.addWidget(scroll)
        body.insertWidget(header_index+1,frame,1)
    else:
        body.insertWidget(header_index+1, sheet, 1)


def finish_dialog(dialog):
    if dialog.objectName()=='SettingsDialog':
        return
    # Share the saved display density without coupling the popup constructors.
    queue=[dialog];seen=set();cfg=None
    while queue:
        obj=queue.pop(0)
        if id(obj) in seen:continue
        seen.add(id(obj))
        candidate=getattr(obj,'cfg',None)
        if isinstance(candidate,dict):cfg=candidate;break
        for name in ('dock','tray','runtime','service','manager','importer','clock','note','panel','owner'):
            child=getattr(obj,name,None)
            if child is not None and not callable(child):queue.append(child)
    from settings_layout import fit_auxiliary_dialog
    fit_auxiliary_dialog(dialog,cfg or {})
    for nav in dialog.findChildren(SettingsNavigation):
        nav.fit_density()


def stylesheet(colors):
    c = dict(colors)
    c['frame'] = '#f0f5f8' if QColor(c['ground']).lightness()>128 else '#1c2227'
    c['group'] = '#f6f9fb' if QColor(c['ground']).lightness()>128 else '#272b30'
    return '''
    QDialog[designPopup="true"] {background:%(frame)s; border:1px solid %(line)s;}
    QWidget#SettingsSheet, QStackedWidget#SettingsSheet {background:%(surface)s; border:1px solid %(line)s; border-radius:16px;}
    QWidget#SettingsSheet QScrollArea, QWidget#SettingsSheet QScrollArea > QWidget > QWidget,
    QStackedWidget#SettingsSheet QScrollArea, QStackedWidget#SettingsSheet QScrollArea > QWidget > QWidget {background:%(surface)s; border:0;}
    QWidget#SettingsField {background:transparent; border:0;}
    QLabel[role="field-label"] {font-weight:400;}
    QWidget#QuickSettingRow {border:0; border-bottom:1px solid %(line)s;}
    QDialog[designPopup="true"] QWidget#SettingsGroup {background:%(group)s; border:0; border-radius:10px;}
    QDialog[designPopup="true"] QLabel[role="group-title"] {font-size:14px; font-weight:600; padding:0;}
    QDialog[designPopup="true"] QLabel[role="field-label"] {font-size:14px; font-weight:400;}
    QDialog[designPopup="true"] QLabel[role="muted"] {font-size:13px;}
    QDialog[designPopup="true"] QPlainTextEdit, QDialog[designPopup="true"] QTabBar,
    QDialog[designPopup="true"] QTableWidget, QDialog[designPopup="true"] QTreeWidget,
    QDialog[designPopup="true"] QListView#ComboPopup {font-size:14px;}
    QDialog[designPopup="true"] QLabel[role="setting-value"] {font-size:14px; font-weight:600;}
    QDialog[designPopup="true"] QLabel[role="usage-value"] {font-size:22px; font-weight:600;}
    QTabBar#UsageRange::tab {padding:4px 9px; border:1px solid transparent; margin-right:2px; border-radius:5px;}
    QTabBar#UsageRange::tab:hover {background:%(hover)s;}
    QTabBar#UsageRange::tab:selected {background:%(selection)s; border-color:%(line)s; color:%(text)s;}
    QTabBar#UsageRange::tab:focus {border-color:%(text)s;}
    QDialog[designPopup="true"] QComboBox#UsageRankingScope {padding-left:8px; padding-right:24px;}
    QDialog[designPopup="true"] QLineEdit, QDialog[designPopup="true"] QComboBox,
    QDialog[designPopup="true"] QSpinBox, QDialog[designPopup="true"] QPushButton {min-height:22px; padding-top:4px; padding-bottom:4px;}
    QDialog[designPopup="true"] QComboBox[modern="true"] {max-height:22px;}
    QDialog[designPopup="true"] QCheckBox {padding:2px 0;}
    QDialog[designPopup="true"] QSpinBox QLineEdit {padding:0; min-height:0;}
    QDialog[designPopup="true"] QScrollBar:vertical {width:7px;}
    QDialog[designPopup="true"] QScrollBar::handle:vertical {border-radius:3px;}
    QLabel[role="section"] {font-size:15px; font-weight:600; padding-top:8px;}
    QDialog[designPopup="true"] QLabel[role="title"] {font-size:18px; font-weight:600;}
    QDialog[designPopup="true"] QLabel[role="page-title"] {font-size:18px; font-weight:600; padding-bottom:2px;}
    QDialog[designPopup="true"] QPushButton, QDialog[designPopup="true"] QLineEdit,
    QDialog[designPopup="true"] QComboBox, QDialog[designPopup="true"] QSpinBox {border-radius:6px;}
    QDialog[designPopup="true"] QTabBar::tab {padding:6px 10px;}
    QDialog[designPopup="true"] QListWidget#SettingsNav {background:%(frame)s; border:1px solid %(line)s; border-radius:6px; padding:6px;}
    QDialog[designPopup="true"] QListWidget#SettingsNav::item {padding:4px 7px; height:23px; min-height:23px; border-radius:8px;}
    QDialog[designPopup="true"] QSlider {background:transparent; border:0; padding:0; min-height:22px;}
    QDialog[designPopup="true"] QSlider::groove:horizontal {height:5px; background:%(hover)s; border-radius:2px;}
    QDialog[designPopup="true"] QSlider::sub-page:horizontal {background:#438aa7; border-radius:2px;}
    QDialog[designPopup="true"] QSlider::handle:horizontal {background:#438aa7; border:0; width:12px; margin:-4px 0; border-radius:6px;}
    QDialog[designPopup="true"] QSlider:focus::handle:horizontal {border:1px solid %(text)s;}
    QDialog[designPopup="true"] QTreeWidget {background:%(surface)s; color:%(text)s; border:0; padding:4px;}
    QDialog[designPopup="true"] QTreeWidget::item {padding:8px 6px; border-radius:6px;}
    QDialog[designPopup="true"] QTreeWidget::item:selected {background:%(selection)s;}
    QDialog[designPopup="true"] QPlainTextEdit {padding:8px; border-radius:6px;}
    ''' % c
