"""Per-card/group/note folding and centered geometry, independent of shared colors."""
import copy
import ctypes
from ctypes import wintypes
from PyQt5.QtCore import Qt,QPoint,QRect
from PyQt5.QtGui import QIcon,QPainter,QPalette
from PyQt5.QtWidgets import QDialog,QVBoxLayout,QFormLayout,QHBoxLayout,QToolButton,QApplication
from ui_style import SettingsHeader,ModernComboBox,ModernSpinBox,button,label,compact_dialog
from panel_preferences import FOLD_SIZE_RANGE, CARD_FOLD_SIZE, NOTE_FOLD_SIZE


def normalize(value):
    if not isinstance(value,dict):return {}
    style=value.get('style','capsule');ratio=value.get('ratio',70)
    result = {'style':style if style in ('bar','capsule','ball') else 'capsule','ratio':max(1,min(100,ratio)) if type(ratio) is int else 70}
    lower, upper = FOLD_SIZE_RANGE
    for key in ('diameter', 'height'):
        size = value.get(key)
        if type(size) is int:
            result[key] = max(lower, min(upper, size))
    return result


def panel_defaults(cfg):
    return {'style': cfg.get('panel_collapse_style', 'ball'), 'ratio': cfg.get('panel_capsule_ratio', 70),
            'diameter': cfg.get('panel_ball_diameter', CARD_FOLD_SIZE),
            'height': cfg.get('panel_fold_height', CARD_FOLD_SIZE)}


def note_defaults():
    return {'style': 'bar', 'ratio': 100, 'diameter': NOTE_FOLD_SIZE, 'height': NOTE_FOLD_SIZE}


def settings(window):
    if hasattr(window,'model'):
        cfg=window.dock.cfg;default=panel_defaults(cfg)
        row=next((g for g in cfg['merge_groups'] if g['id']==window.manager.group_id(window.identity)),{}) if window.manager.is_merged(window.identity) else window.model
    else:default=note_defaults();row=window.row()
    return {**default, **normalize(row.get('fold'))}


def geometry(expanded,options,height,scale=1.0,default_size=None):
    x,y,w,h=expanded
    key = 'diameter' if options['style'] == 'ball' else 'height'
    size = options.get(key)
    if size is not None and size != default_size:
        height = max(1, round(size * scale))
    if options['style']=='ball':
        diameter = min(w, height)
        return [x+round((w-diameter)/2), y, diameter, diameter]
    width=w if options['style']=='bar' else max(height,round(w*options['ratio']/100))
    width=min(w,width)
    return [x+round((w-width)/2),y,width,height] if options['style']!='bar' else [x,y,width,height]


class Badge(QToolButton):
    def __init__(self,owner):
        super().__init__(owner);self.owner=owner;self.origin=None;self.moved=False
        self.setStyleSheet('QToolButton {background:transparent;border:0;padding:0;}');self.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.setContextMenuPolicy(Qt.CustomContextMenu);self.customContextMenuRequested.connect(self.menu)
    def paintEvent(self,event):
        if hasattr(self.owner,'face_tracker') and self.owner.option('face'):return
        painter=QPainter(self);painter.setRenderHint(QPainter.Antialiasing);painter.setRenderHint(QPainter.SmoothPixmapTransform)
        size=min(round(22*self.owner.ui_factor),self.height()-12,self.width()-12)
        from glass_panel import category_icon,category_color
        if hasattr(self.owner,'model'):
            category=self.owner.identity;ink=category_color(category,self.owner.colors()['light'])
        else:
            from sticky_notes import note_icon_color
            category='note';ink=note_icon_color(self.owner.row()['color']) if self.owner.content_light else '#bccddd'
        # Render the vector at the final badge size and actual monitor DPR,
        # rather than enlarging the smaller title-bar pixmap.
        pixmap=category_icon(category,ink,size,self.devicePixelRatioF())
        painter.drawPixmap(QRect((self.width()-size)//2,(self.height()-size)//2,size,size),pixmap)
    def menu(self,point):
        menu=self.owner.build_panel_menu() if hasattr(self.owner,'model') else self.owner.build_menu()
        menu.exec_(self.mapToGlobal(point));menu.deleteLater()
    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton and hasattr(self.owner,'face_tracker'):self.owner.face_tracker.press(True)
        if event.button()==Qt.LeftButton:self.origin=event.globalPos()-self.owner.pos();self.start=event.globalPos();self.moved=False;event.accept()
        else:super().mousePressEvent(event)
    def mouseMoveEvent(self,event):
        if self.origin is not None and not (self.owner.option('locked') if hasattr(self.owner,'model') else self.owner.row()['locked']):
            if (event.globalPos()-self.start).manhattanLength()>QApplication.startDragDistance():self.moved=True
            if self.moved:
                self.owner.move(event.globalPos()-self.origin)
                if hasattr(self.owner,'model'):
                    if not self.owner.merged_view:self.owner.manager.preview_card_drop(self.owner,event.globalPos())
                else:self.owner.runtime.resources.preview_component_at('notes',event.globalPos())
    def mouseReleaseEvent(self,event):
        if event.button()==Qt.LeftButton and hasattr(self.owner,'face_tracker'):self.owner.face_tracker.press(False)
        if event.button()==Qt.LeftButton and self.origin is not None:
            self.mouseMoveEvent(event)
            self.origin=None
            if self.moved:
                from card_snap import finish_drag
                if hasattr(self.owner,'model'):
                    if self.owner.manager.drop_independent_at(self.owner,event.globalPos()):return
                    finish_drag(self.owner,event.globalPos())
                    self.owner.store_geometry()
                elif not finish_drag(self.owner,event.globalPos(),component='notes'):self.owner.save_geometry()
            elif hasattr(self.owner,'model'):self.owner.expand()
            else:self.owner.set_collapsed(False)
        else:super().mouseReleaseEvent(event)


def header(window,collapsed):
    compact=collapsed and (settings(window)['style']!='bar' or window.width()<round(240*window.ui_factor))
    if hasattr(window,'model'):
        controls=[window.header_icon,window.title,window.count,window.settings_button,window.menu_button,window.collapse_button];pixmap=window.header_icon.pixmap();title=window.model['name']
    else:
        controls=[window.handle,window.title,window.flip_button,window.settings_button,window.more,window.collapse_button];pixmap=window.handle.pixmap();title=window.row()['title']
    # Showing each control can trigger a full layout of the expanded file view.
    layout=window.layout()
    batch=layout.isEnabled() and any(c.isHidden()!=compact for c in controls)
    if batch:layout.setEnabled(False)
    try:
        for control in controls:
            if control.isHidden()!=compact:control.setVisible(not compact)
    finally:
        if batch:
            layout.setEnabled(True)
            layout.invalidate()
    badge=getattr(window,'fold_badge',None)
    if badge is None:badge=window.fold_badge=Badge(window)
    badge.setVisible(compact)
    if compact:
        badge.setFont(window.title.font());badge.setPalette(window.title.palette());badge.setGeometry(window.rect());badge.setIcon(QIcon(pixmap) if pixmap else QIcon());badge.setText('');badge.setToolTip(title+' · 点击展开，右键设置，拖动移动');badge.raise_()


def note_geometry(window,collapsed):
    options=settings(window);expanded=getattr(window,'_fold_expanded',list(window.geometry().getRect()))
    window.setMinimumSize(1,1);window.setMaximumSize(16777215,16777215)
    if collapsed:
        target=geometry(expanded,options,max(30,round(NOTE_FOLD_SIZE*window.ui_factor)),window.ui_factor,NOTE_FOLD_SIZE);window._fold_target=tuple(target);window.setFixedSize(target[2],target[3]);window.move(*target[:2]);window._fold_offset=(target[0]-expanded[0],target[1]-expanded[1])
    elif getattr(window,'_fold_was_collapsed',False):window.setGeometry(*expanded)
    else:window._fold_expanded=list(window.geometry().getRect())
    if not collapsed:window.setMinimumSize(max(160,round(230*min(1,window.ui_factor))),max(96,round(150*min(1,window.ui_factor))))
    if window.row()['locked']:window.setFixedSize(window.size())
    window.fit_title();window._fold_was_collapsed=collapsed
    header(window,collapsed)
    if collapsed:apply_compact_size(window,target);header(window,collapsed)


class FoldOptions(QDialog):
    def __init__(self,owner):
        super().__init__(owner,Qt.Window|Qt.FramelessWindowHint|Qt.WindowMinimizeButtonHint);self.owner=owner;self.setWindowTitle('收起样式');self.resize(410,230)
        from component_settings import ComponentPages, settings_footer
        self.resize(580,330)
        body=QVBoxLayout(self);body.addWidget(SettingsHeader(self,'收起样式'))
        self.tabs=ComponentPages(self,body,'收起')
        form=self.tabs.form('形状与尺寸','size','收起后的外观')
        self.style=ModernComboBox()
        for title,key in [('方条','bar'),('胶囊','capsule'),('圆球','ball')]:self.style.addItem(title,key)
        value=settings(owner)
        self.style.setCurrentIndex(self.style.findData(value['style']))
        form.addRow('收起形状',self.style)
        self.sizes = {key:value[key] for key in ('diameter','height')}
        self.size_key = None
        self.size_field = ModernSpinBox()
        self.size_field.setRange(*FOLD_SIZE_RANGE)
        self.size_label = label('圆球直径（像素）')
        form.addRow(self.size_label,self.size_field)
        self.ratio=ModernSpinBox()
        self.ratio.setRange(1,100)
        self.ratio.setValue(value['ratio'])
        self.ratio_label=label('胶囊宽度（%）')
        form.addRow(self.ratio_label,self.ratio)
        self.status=label('设置应用于当前卡片、合并组或便签。','muted')
        settings_footer(self,body,self.status,self.commit)
        compact_dialog(self)
        self.style.currentIndexChanged.connect(self.show_size_field)
        self.show_size_field()

    def show_size_field(self):
        shape = self.style.currentData()
        if self.size_key:
            self.sizes[self.size_key] = self.size_field.value()
        self.size_key = 'diameter' if shape == 'ball' else 'height'
        self.size_label.setText('圆球直径（像素）' if shape == 'ball' else '收起栏高度（像素）')
        self.size_field.setValue(self.sizes[self.size_key])
        self.ratio_label.setVisible(shape=='capsule')
        self.ratio.setVisible(shape=='capsule')

    def commit(self):
        self.sizes[self.size_key] = self.size_field.value()
        owner=self.owner;value={'style':self.style.currentData(),'ratio':self.ratio.value(),**self.sizes}
        if hasattr(owner,'model'):success=owner.manager.update_panel(owner.identity,fold=value)
        else:success=owner.manager.update_and_save(owner.identity,fold=value)
        if success:
            if hasattr(owner,'model'):owner.set_collapsed_geometry(owner.collapsed)
            else:owner.apply_style()
            self.status.setText('收起样式已保存。')
        else:self.status.setText('保存失败，原设置保留。')


class MinMaxInfo(ctypes.Structure):
    _fields_ = [(name, wintypes.POINT) for name in
                ('reserved', 'max_size', 'max_position', 'min_track', 'max_track')]


def native_minimum(window,message):
    # Windows retains a caption-sized tracking minimum on frameless tool windows.
    msg=wintypes.MSG.from_address(int(message))
    # Native layout messages can arrive while a note is being replaced or closed.
    # Read only the state already applied to the window, never its saved content.
    if msg.message!=0x24 or not msg.lParam or not getattr(window,'collapsed',False):
        return False
    limits=MinMaxInfo.from_address(msg.lParam)
    limits.min_track.x=1;limits.min_track.y=1
    return True


def apply_compact_size(window,target):
    # Enforce the requested client rectangle after Qt's Windows tool-window hint.
    import ctypes
    from ctypes import wintypes
    window.setFixedSize(target[2],target[3]);window.move(*target[:2])
    user=ctypes.windll.user32
    user.SetWindowPos.argtypes=[wintypes.HWND,wintypes.HWND,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,wintypes.UINT]
    ratio=window.devicePixelRatioF()
    # Use the target QScreen's DPR after a hot switch, rather than a widget's
    # previous-screen cache. Qt still owns all logical/native DPI conversion.
    screen=QApplication.screenAt(QPoint(target[0]+target[2]//2,target[1]+target[3]//2))
    if screen is not None:ratio=screen.devicePixelRatio()
    user.SetWindowPos(int(window.winId()),None,0,0,round(target[2]*ratio),round(target[3]*ratio),0x16)



def instant_geometry(function):
    """Commit fold layout before repainting, without DWM position transitions."""
    from functools import wraps

    @wraps(function)
    def apply(window, *args, **kwargs):
        updates = window.updatesEnabled()
        restore = None
        covered = getattr(window,'_fold_surface',None) is not None
        try:
            import ctypes
            import sys
            from ctypes import wintypes
            if sys.platform == 'win32' and window.isVisible():
                dwm = ctypes.WinDLL('dwmapi')
                dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
                dwm.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
                handle = int(window.winId())
                old = wintypes.BOOL()
                if dwm.DwmGetWindowAttribute(handle, 3, ctypes.byref(old), ctypes.sizeof(old)) == 0:
                    enabled = wintypes.BOOL(True)
                    if dwm.DwmSetWindowAttribute(handle, 3, ctypes.byref(enabled), ctypes.sizeof(enabled)) == 0:
                        restore = (dwm, handle, old)
        except (OSError, AttributeError):
            pass
        window.setUpdatesEnabled(False)
        try:
            return function(window, *args, **kwargs)
        finally:
            window.setUpdatesEnabled(updates)
            if updates and not covered:
                window.repaint()
            if restore:
                dwm, handle, old = restore
                if not covered:dwm.DwmFlush()
                dwm.DwmSetWindowAttribute(handle, 3, ctypes.byref(old), ctypes.sizeof(old))
    return apply


note_geometry = instant_geometry(note_geometry)
