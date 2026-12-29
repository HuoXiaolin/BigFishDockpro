"""Adaptive settings-window density, based on immutable compact-layout metrics."""
from PyQt5 import sip
from PyQt5.QtCore import Qt,QRect,QTimer
from PyQt5.QtGui import QCursor
from PyQt5.QtWidgets import QApplication,QWidget
from ui_style import UI_DENSITY,ModernComboBox,label,density_stylesheet

MODES=[('自动适配','auto'),('小','small'),('中','medium'),('手动调整','custom')]
SETTINGS_SIZE = (960, 700)
SETTINGS_MINIMUM = (575, 360)


def automatic_mode(area):
    return 'medium' if area.width() >= 1550 and area.height() >= 850 else 'small'


def size_factor(mode, area, custom_density):
    if mode == 'custom':
        return custom_density / 100
    if mode == 'auto':
        mode = automatic_mode(area)
    return .7 if mode == 'small' else 1.0


def content_factor(window_factor):
    # Keep text and controls close in size so a larger window shows more rows.
    return round(.25 + .53 * window_factor, 2)


def canvas_factor(mode, area, density):
    # Leave room for navigation and two-column forms even with compact controls.
    if mode == 'auto':
        mode = automatic_mode(area)
    return .8 if mode == 'small' else size_factor(mode, area, density)


def available_settings_area(dialog):
    handle = dialog.windowHandle()
    owner = handle.transientParent() if handle else None
    current = QApplication.screens()
    preferred = handle.screen() if dialog.isVisible() and handle else None
    for screen in (preferred, owner.screen() if owner else None,
                   QApplication.screenAt(QCursor.pos()), QApplication.primaryScreen(), *current):
        if screen is not None and not sip.isdeleted(screen) and any(screen is item for item in current):
            area = screen.availableGeometry()
            if area.isValid():
                return area
    return QRect(0, 0, *SETTINGS_SIZE)


def capture_density(root):
    reference=[]
    def visit_layout(layout):
        margins=layout.contentsMargins();row=[layout,[value/.7 for value in (margins.left(),margins.top(),margins.right(),margins.bottom())],layout.spacing()/.7 if layout.spacing()>=0 else None,None,None]
        if hasattr(layout,'horizontalSpacing'):
            row[3]=layout.horizontalSpacing()/.7 if layout.horizontalSpacing()>=0 else None;row[4]=layout.verticalSpacing()/.7 if layout.verticalSpacing()>=0 else None
        reference.append(('layout',row))
        for index in range(layout.count()):
            child=layout.itemAt(index).layout()
            if child is not None:visit_layout(child)
    for widget in [root]+root.findChildren(QWidget):
        if widget.window() is not root.window():continue
        for axis in ('Width','Height'):
            minimum=getattr(widget,'minimum'+axis)();maximum=getattr(widget,'maximum'+axis)()
            if minimum==maximum and maximum<16777215:reference.append(('fixed',(widget,axis,minimum/.7)))
        if widget.layout():visit_layout(widget.layout())
    return reference

def apply_density(reference, factor):
    from PyQt5 import sip
    for kind,record in reference:
        if kind=='fixed':
            widget,axis,value=record
            if not sip.isdeleted(widget):getattr(widget,'setFixed'+axis)(max(1,round(value*factor)))
        else:
            layout,margins,spacing,horizontal,vertical=record
            if sip.isdeleted(layout):continue
            layout.setContentsMargins(*(round(value*factor) for value in margins))
            if spacing is not None:layout.setSpacing(round(spacing*factor))
            if horizontal is not None:layout.setHorizontalSpacing(round(horizontal*factor))
            if vertical is not None:layout.setVerticalSpacing(round(vertical*factor))


class SettingsSizingMixin:
    def create_size_selector(self):
        self._interface_ready=False;self._interface_resizing=False;self._custom_density=100;self._manual_dimensions=[]
        self.size_mode=ModernComboBox()
        for title,key in MODES:self.size_mode.addItem(title,key)
        self.size_mode.setFixedWidth(132);self.size_mode.setAccessibleName('设置窗口大小')
        from PyQt5.QtWidgets import QHBoxLayout
        selector=QWidget();row=QHBoxLayout(selector);row.setContentsMargins(0,0,0,0);row.setSpacing(8)
        row.addWidget(label('界面尺寸'));row.addWidget(self.size_mode)
        self.header.layout().insertWidget(self.header.layout().count()-2,selector)
        self.fields['settings_size']=self.size_mode
    def initialize_size_behavior(self):
        self._density_reference=capture_density(self)
        self._interface_ready=True;self._custom_density=self.tray.cfg.get('settings_custom_density',100);self._manual_dimensions=list(self.tray.cfg.get('settings_manual_size',[]))
        # Open at the agreed medium size; small/custom remain available for the
        # current window. Do not increase text or control density with the frame.
        self.size_mode.setCurrentIndex(self.size_mode.findData('medium'))
        self.size_mode.currentIndexChanged.connect(self.adapt_interface);self.adapt_interface()
    def available_interface_area(self):
        return available_settings_area(self)
    def refresh_interface_style(self):
        if not getattr(self,'_interface_ready',False):return
        factor=float(self.property('interfaceScale') or .7)
        self._interface_resizing=True
        try:
            base=getattr(QApplication.instance(),'_base_stylesheet','')
            style = density_stylesheet(base, factor) if base and factor != UI_DENSITY else ''
            if self.styleSheet() != style:
                self.setStyleSheet(style)
            apply_density(self._density_reference,factor)
            for reference in getattr(self,'_page_density',{}).values():
                apply_density(reference,factor)
            self.tabs.nav.fit_density()
            hub = getattr(self, 'hub', None)
            if hub:
                hub.preview.updateGeometry()
                for item in hub.rows.values():
                    item.set_density()
            area=self.available_interface_area()
            self.setMinimumSize(min(round(SETTINGS_MINIMUM[0]*self._window_factor),area.width()-24),
                                min(round(SETTINGS_MINIMUM[1]*self._window_factor),area.height()-24))
        finally:self._interface_resizing=False
    def adapt_interface(self,*args):
        if not getattr(self,'_interface_ready',False):return
        mode=self.size_mode.currentData() or 'medium';area=self.available_interface_area()
        factor=size_factor(mode, area, self._custom_density)
        self._window_factor=factor
        self._interface_resizing=True
        self.setProperty('interfaceScale',content_factor(factor));self.refresh_interface_style();self._interface_resizing=True
        try:
            frame_scale=canvas_factor(mode,area,self._custom_density)
            target=self._manual_dimensions if mode=='custom' and len(self._manual_dimensions)==2 else [round(value*frame_scale) for value in SETTINGS_SIZE]
            width=min(target[0],max(300,area.width()-24));height=min(target[1],max(250,area.height()-24));self.resize(width,height)
            self.move(max(area.left(),min(self.x(),area.right()-self.width()+1)),max(area.top(),min(self.y(),area.bottom()-self.height()+1)))
        finally:self._interface_resizing=False
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if getattr(self,'_interface_ready',False) and not self._interface_resizing and self.isVisible() and event.oldSize().isValid():
            self._manual_dimensions=[self.width(),self.height()];self._custom_density=round(self._window_factor*100)
            blocked=self.size_mode.blockSignals(True);self.size_mode.setCurrentIndex(self.size_mode.findData('custom'));self.size_mode.blockSignals(blocked)
    def showEvent(self,event):
        super().showEvent(event)
        handle=self.windowHandle()
        if handle and not getattr(self,'_bound_settings_screen',False):
            self._bound_settings_screen=True
            self._screen_adapt_timer=QTimer(self)
            self._screen_adapt_timer.setSingleShot(True)
            self._screen_adapt_timer.timeout.connect(self._adapt_if_auto)
            handle.screenChanged.connect(self._schedule_screen_adapt)
    def _schedule_screen_adapt(self, _screen):
        self._screen_adapt_timer.start()
    def _adapt_if_auto(self):
        layout=getattr(getattr(self.tray,'runtime',None),'layout',None)
        if self.isVisible() and not (layout and layout.pending) and self.size_mode.currentData()=='auto':
            self.adapt_interface()


def fit_auxiliary_dialog(dialog,cfg):
    """New card controls inherit the saved settings density on their current screen."""
    if dialog.property('auxiliaryDensityApplied'):return
    dialog.setProperty('auxiliaryDensityApplied',True)
    area=available_settings_area(dialog)
    mode=cfg.get('settings_size','medium');density=cfg.get('settings_custom_density',100)
    window_factor=size_factor(mode,area,density)
    factor=content_factor(window_factor)
    ratio=window_factor/UI_DENSITY;size=dialog.size();minimum=dialog.minimumSize()
    dialog.setProperty('interfaceScale',factor)
    apply_density(capture_density(dialog),factor)
    base=getattr(QApplication.instance(),'_base_stylesheet','')
    if base and factor != UI_DENSITY:
        dialog.setStyleSheet(density_stylesheet(base,factor))
    dialog.setMinimumSize(min(round(minimum.width()*ratio),area.width()-24),min(round(minimum.height()*ratio),area.height()-24))
    canvas=dialog.property('settingsCanvasSize')
    if canvas is not None:
        size=canvas*canvas_factor(mode,area,density)
    else:
        size=size*ratio
    dialog.resize(min(size.width(),area.width()-24),min(size.height(),area.height()-24))
