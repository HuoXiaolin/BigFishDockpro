"""Dock folder entries and their transient app grid."""
from math import isqrt
import uuid

GRID_LIMIT = 9


def folder_grid(count, room_width, room_height, tile_width, tile_height, gap):
    """Balance small groups and keep the same footprint across full and partial pages."""
    max_cols = max(1, min(GRID_LIMIT, (room_width + gap) // (tile_width + gap)))
    max_rows = max(1, min(GRID_LIMIT, (room_height + gap) // (tile_height + gap)))
    visible = min(count, max_cols * max_rows)
    ideal = visible if visible <= 3 else isqrt(visible - 1) + 1
    columns = min(max_cols, max(ideal, (visible + max_rows - 1) // max_rows))
    rows = (visible + columns - 1) // columns
    return columns, rows


def entry(folder_id, children, name='应用文件夹'):
    return {'path': 'dock-folder:' + folder_id, 'name': str(name).strip()[:40] or '应用文件夹', 'folder': children}


def application_entries(items):
    for item in items:
        if 'folder' in item:
            yield from item['folder']
        elif not item.get('sep'):
            yield item


def rename_folder(dock, folder, save, name=None):
    if name is None:
        from PyQt5.QtWidgets import QInputDialog
        name, accepted = QInputDialog.getText(dock, '重命名文件夹', '文件夹名称：', text=folder.get('name', '应用文件夹'))
        if not accepted: return False
    name = str(name).strip()[:40]
    if not name: return False
    items = list(dock.cfg['items'])
    index = next((i for i, item in enumerate(items) if item.get('path') == folder['path'] and 'folder' in item), None)
    if index is None: return False
    if items[index].get('name') == name: return True
    items[index] = dict(items[index], name=name)
    return bool(dock.commit_folder_items(items, save))


def show_folder(dock, folder, save):
    from PyQt5.QtCore import QEvent, QPoint, QRectF, QSize, Qt
    from PyQt5.QtGui import QIcon, QCursor, QFont, QPainter, QPainterPath
    from PyQt5.QtWidgets import QApplication, QLabel, QToolButton, QWidget, QLineEdit
    from flash_view import icon

    if not folder.get('folder'):
        return None
    colors = dock.theme_colors()
    icon_size = max(28, min(72, dock.icon_size))
    tile_width = max(72, icon_size + 16)
    tile_height = icon_size + 30
    pad, gap, header = 12, 4, 26
    anchor = QCursor.pos()
    for item, rect in zip(dock.items, dock.rects):
        if item.get('path') == folder.get('path'):
            anchor = dock.mapToGlobal(QPoint(round(rect[0]), round(dock.bar_rect_f().center().y())))
            break
    screen = QApplication.screenAt(anchor) or dock.screen() or QApplication.primaryScreen()
    bounds = screen.availableGeometry().adjusted(6, 6, -6, -6)
    bar = dock.bar_rect_f().toAlignedRect().translated(dock.mapToGlobal(QPoint()))
    above, below = bar.top() - 8 - bounds.top(), bounds.bottom() - bar.bottom() - 8
    grid_y = pad + header + gap
    room = max(above, below)
    if room < grid_y + tile_height + pad:
        room = bounds.height()
    count = len(folder['folder'])
    columns, rows = folder_grid(count, bounds.width() - 2*pad, room - grid_y - pad,
                                tile_width, tile_height, gap)
    page_size = columns * rows
    page_count = (count + page_size - 1) // page_size
    width = 2*pad + columns*(tile_width+gap) - gap
    height = grid_y + rows*(tile_height+gap) - gap + pad

    class FolderPopup(QWidget):
        def __init__(self):
            super().__init__(dock, Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
            self.setAttribute(Qt.WA_TranslucentBackground)
            self.setAttribute(Qt.WA_DeleteOnClose)
            self.cfg = dock.cfg
            self.backdrop = None
            self.spec_alpha = 0.0

        def prepare_backdrop(self):
            if (not self.cfg['glass'] or self.cfg.get('clear_background')
                    or self.cfg.get('dock_material') in ('clear', 'solid')):
                return
            from glass_capture import capture_behind, smooth_backdrop
            wallpaper = capture_behind(self)
            if wallpaper is not None and not wallpaper.isNull():
                self.backdrop = smooth_backdrop(wallpaper, dock.blur_divisor())

        def hideEvent(self, event):
            set_marker(None)
            super().hideEvent(event)

        def set_page(self, index):
            index = max(0, min(index, page_count-1))
            if index == self.page_index or any(tile.origin is not None for tile in self.folder_tiles):
                return
            self.page_index = index
            start = index * page_size
            entries = folder['folder'][start:start+page_size]
            self.folder_tiles = tiles[:len(entries)]
            for i, tile in enumerate(tiles):
                if i < len(entries):
                    tile.bind(entries[i], start+i)
                    tile.show()
                else:
                    tile.hide()
            if page_count > 1:
                self.previous.setEnabled(index > 0)
                self.next.setEnabled(index < page_count-1)
                self.counter.setText(f'{index+1} / {page_count}')

        def eventFilter(self, child, event):
            if event.type() == QEvent.Wheel:
                self.wheelEvent(event)
                return True
            return super().eventFilter(child, event)

        def wheelEvent(self, event):
            if page_count > 1:
                delta = event.angleDelta()
                step = delta.y() if abs(delta.y()) >= abs(delta.x()) else delta.x()
                if not step:
                    delta = event.pixelDelta()
                    step = delta.y() or delta.x()
                if self.wheel_units * step < 0:
                    self.wheel_units = 0
                self.wheel_units += step
                if abs(self.wheel_units) >= 120:
                    self.set_page(self.page_index + (1 if self.wheel_units < 0 else -1))
                    self.wheel_units = 0
            event.accept()

        def keyPressEvent(self, event):
            key = event.key()
            if key == Qt.Key_Escape:
                self.close()
            elif page_count > 1 and key in (Qt.Key_PageUp, Qt.Key_PageDown, Qt.Key_Left, Qt.Key_Right):
                self.set_page(self.page_index + (-1 if key in (Qt.Key_PageUp, Qt.Key_Left) else 1))
            else:
                super().keyPressEvent(event)
                return
            event.accept()

        def paintEvent(self, event):
            painter = QPainter(self)
            painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            bounds = QRectF(self.rect()).adjusted(1, 1, -1, -1)
            radius = min(dock.corner_radius(), bounds.height() / 2)
            path = QPainterPath()
            path.addRoundedRect(bounds, radius, radius)
            dock.paint_dock_surface(self, painter, [path], bounds, colors)

    popup = FolderPopup()
    popup.setObjectName('dockFolder')
    font = QFont(popup.font())
    font.setStyleStrategy(QFont.PreferAntialias | QFont.PreferOutline | QFont.NoSubpixelAntialias)
    font.setHintingPreference(QFont.PreferNoHinting)
    popup.setFont(font)
    hover = 'rgba(0,0,0,26)' if colors['light'] else 'rgba(255,255,255,38)'
    ink = colors['fg'].name()
    popup.setStyleSheet(
        f'QToolButton {{background:transparent;color:{ink};border:0;padding:0;border-radius:8px;font-size:12px;}}'
        f'QToolButton:hover, QToolButton:focus {{background:{hover};}}'
        f'QLineEdit {{background:transparent;color:{ink};border:0;padding:0 4px;font-size:13px;font-weight:600;}}'
        f'QLineEdit:focus {{background:{hover};border-radius:6px;}}'
        f'QLabel {{background:transparent;color:{ink};border:0;padding:0;font-size:12px;}}'
    )
    popup.setFocusPolicy(Qt.StrongFocus)
    popup.setFixedSize(width, height)
    popup.page_index = -1
    popup.page_count = page_count
    popup.page_size = page_size
    popup.folder_tiles = []
    popup.wheel_units = 0
    title = QLineEdit(folder.get('name', '应用文件夹'), popup)
    title.setMaxLength(40)
    title.setAccessibleName('文件夹名称')
    title.setFocusPolicy(Qt.ClickFocus)
    title.setCursorPosition(0)
    title.setToolTip('编辑名称后按 Enter 保存')
    popup.folder_title = title
    title_width = width - 2*pad
    if page_count > 1:
        def arrow(name, glyph, step):
            button = QToolButton(popup)
            button.setAccessibleName(name)
            button.setToolTip(name)
            button.setCursor(Qt.PointingHandCursor)
            button.setIcon(icon(glyph, ink, 16))
            button.setIconSize(QSize(16,16))
            button.setFixedSize(header,header)
            button.clicked.connect(lambda: popup.set_page(popup.page_index+step))
            return button

        popup.previous = arrow('上一页', 'back', -1)
        popup.next = arrow('下一页', 'fold', 1)
        popup.counter = QLabel(popup)
        popup.counter.setAlignment(Qt.AlignCenter)
        popup.counter.setToolTip('滚轮或 Page Up / Page Down 翻页')
        counter_width = popup.counter.fontMetrics().horizontalAdvance(f'{page_count} / {page_count}') + 10
        x = width - pad - 2*header - counter_width
        popup.previous.move(x, pad)
        popup.counter.setGeometry(x+header, pad, counter_width, header)
        popup.next.move(width-pad-header, pad)
        title_width = x - pad - gap
    title.setGeometry(pad, pad, max(0,title_width), header)

    def save_title():
        nonlocal folder
        if rename_folder(dock, folder, save, title.text()):
            folder = next(item for item in dock.cfg['items'] if item.get('path') == folder['path'])
        title.setText(folder.get('name', '应用文件夹'))
        title.setCursorPosition(0)
    title.editingFinished.connect(save_title)

    def insertion_slot(point, folder_index):
        local = dock.mapFromGlobal(point)
        if dock.bar_rect_f().contains(local.x(), local.y()):
            for index, rect in enumerate(dock.rects):
                if local.x() < rect[0]:
                    return dock.page_offset + index
            return dock.page_offset + len(dock.rects)
        return folder_index + 1

    def set_marker(slot):
        if getattr(dock, '_folder_drop_slot', None) != slot:
            dock._folder_drop_slot = slot
            dock.update()

    def extract(child_index, point, origin, pixmap):
        items = list(dock.cfg['items'])
        index = next((i for i, item in enumerate(items) if item is folder), None)
        if index is None:
            return
        remaining = list(folder['folder'])
        if not 0 <= child_index < len(remaining):
            return
        child = remaining.pop(child_index)
        replacement = [dict(folder, folder=remaining)] if len(remaining) > 1 else remaining
        items[index:index+1] = replacement
        destination = insertion_slot(point, index)
        if destination > index:
            destination += len(replacement) - 1
        items.insert(destination, child)
        if dock.commit_folder_items(items, save):
            popup.close()
            animate_transfer(dock, pixmap, origin, destination, into_folder=False)

    class Tile(QToolButton):
        def __init__(self, slot):
            super().__init__(popup)
            self.move(pad + slot%columns*(tile_width+gap), grid_y + slot//columns*(tile_height+gap))
            self.setCursor(Qt.PointingHandCursor)
            self.origin = None
            self.setFixedSize(tile_width, tile_height)
            self.setIconSize(QSize(icon_size, icon_size))
            self.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            self.ensurePolished()
            self.clicked.connect(self.open_app)

        def bind(self, child, child_index):
            self.child = child
            self.child_index = child_index
            name = str(child.get('name') or child['path'])
            self.setAccessibleName(name)
            self.setText(self.fontMetrics().elidedText(name, Qt.ElideRight, tile_width - 8).replace('&', '&&'))
            self.setToolTip(name + '\n拖出文件夹可放回 Dock')
            pixmap = dock.icons.for_entry(child, icon_size * 2)
            if dock.cfg.get('dock_icon_shape') == 'circle':
                from dock_icon_shape import circular_icon
                pixmap = circular_icon(pixmap, icon_size * 2)
            self.setIcon(QIcon(pixmap))

        def open_app(self):
            popup.close()
            dock.launch(self.child)

        def mousePressEvent(self, event):
            self.origin = event.globalPos() if event.button() == Qt.LeftButton else None
            super().mousePressEvent(event)

        def mouseMoveEvent(self, event):
            point = event.globalPos()
            dragging = (self.origin is not None and event.buttons() & Qt.LeftButton
                        and (point-self.origin).manhattanLength() >= QApplication.startDragDistance())
            outside = dragging and not popup.geometry().contains(point)
            folder_index = next((i for i, item in enumerate(dock.cfg['items']) if item is folder), None)
            set_marker(insertion_slot(point, folder_index) if outside and folder_index is not None else None)
            if outside:
                self.setCursor(Qt.DragMoveCursor)
            else:
                self.setCursor(Qt.PointingHandCursor)
            super().mouseMoveEvent(event)

        def mouseReleaseEvent(self, event):
            point = event.globalPos()
            set_marker(None)
            self.setCursor(Qt.PointingHandCursor)
            origin, self.origin = self.origin, None
            if (event.button() == Qt.LeftButton and origin is not None
                    and (point-origin).manhattanLength() >= QApplication.startDragDistance()
                    and not popup.geometry().contains(point)):
                self.setDown(False)
                center = self.rect().center()
                center.setY(self.iconSize().height() // 2 + 4)
                extract(self.child_index, point, self.mapToGlobal(center),
                        self.icon().pixmap(self.iconSize()))
                event.accept()
                return
            super().mouseReleaseEvent(event)

    # Reuse at most one screenful of buttons. A large folder should not load
    # every Shell icon just to show its first page.
    tiles = [Tile(i) for i in range(min(count, page_size))]
    if page_count > 1:
        for child in popup.findChildren(QWidget, options=Qt.FindDirectChildrenOnly):
            child.installEventFilter(popup)
    popup.set_page(0)
    x = anchor.x() - width//2
    y = bar.top() - 8 - height if above >= below else bar.bottom() + 9
    popup.move(max(bounds.left(), min(x, bounds.right()-width+1)),
               max(bounds.top(), min(y, bounds.bottom()-height+1)))
    popup.prepare_backdrop()
    popup.show()
    popup.setFocus(Qt.PopupFocusReason)
    return popup


def combine(items, source, target):
    dragged, destination = items[source], items[target]
    if 'folder' in dragged or dragged.get('sep') or destination.get('sep'):
        return None
    children = destination.get('folder', [destination])
    result = list(items)
    result[target] = dict(destination, folder=children+[dragged]) if 'folder' in destination else entry(uuid.uuid4().hex, children+[dragged])
    del result[source]
    return result


def normalize_folder(item, strict=False):
    from shortcut_mapping import map_entry

    children = item.get('folder')
    folder_path = item.get('path')
    valid_id = (isinstance(folder_path, str) and folder_path.startswith('dock-folder:')
                and len(folder_path) == 44 and all(c in '0123456789abcdef' for c in folder_path[12:]))
    if not isinstance(children, list) or (strict and (not valid_id or len(children) < 2)):
        if strict:
            raise ValueError('Dock 文件夹格式不正确。')
        return []
    apps = []
    for child in children:
        valid = (isinstance(child, dict) and not child.get('sep') and 'folder' not in child
                 and isinstance(child.get('path'), str) and bool(child['path'].strip())
                 and '\x00' not in child['path'] and len(child['path']) <= 32768)
        if not valid:
            if strict:
                raise ValueError('Dock 文件夹中存在无效应用。')
            continue
        apps.append(map_entry(child, validate=False) or dict(child))
    if len(apps) <= 1:
        return apps
    folder_id = folder_path[12:] if valid_id else uuid.uuid4().hex
    return [entry(folder_id, apps, item.get('name') or '应用文件夹')]


def folder_icon(dock, folder):
    from PyQt5.QtCore import QRectF, Qt
    from PyQt5.QtGui import QColor, QPainter, QPixmap

    pixmap = QPixmap(128, 128)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(210, 232, 255, 48))
    bounds = QRectF(3, 3, 122, 122)
    children = folder['folder'][:9]
    columns, side, pitch = (2, 44, 50) if len(children) <= 4 else (3, 30, 34)
    if dock.cfg.get('dock_icon_shape') == 'circle':
        painter.drawEllipse(bounds)
        if len(children) > 2:
            side, pitch = (40, 46) if columns == 2 else (26, 30)
    else:
        painter.drawRoundedRect(bounds, 26, 26)
    rows = (len(children) + columns - 1) // columns
    for index, child in enumerate(children):
        preview = dock.icons.for_entry(child, 32)
        if preview and not preview.isNull():
            row, col = divmod(index, columns)
            in_row = min(columns, len(children) - row * columns)
            x = (128 - side - (in_row-1)*pitch)//2 + col*pitch
            y = (128 - side - (rows-1)*pitch)//2 + row*pitch
            painter.drawPixmap(x, y, side, side, preview)
    painter.end()
    return pixmap


def remove_applications(items, keys):
    from app_catalog import launch_identity

    result = []
    for item in items:
        if 'folder' in item:
            children = [child for child in item['folder'] if launch_identity(child) not in keys]
            result.extend([dict(item, folder=children)] if len(children) > 1 else children)
        elif not item.get('path') or launch_identity(item) not in keys:
            result.append(item)
    return result



def animate_transfer(dock, pixmap, origin, destination, *, into_folder):
    """Animate a cached icon toward the committed Dock slot."""
    from PyQt5.QtCore import QEasingCurve, QPoint, QRectF, Qt, QVariantAnimation
    from PyQt5.QtGui import QPainter
    from PyQt5.QtWidgets import QWidget

    index = destination - dock.page_offset
    if not 0 <= index < len(dock.rects) or pixmap is None or pixmap.isNull():
        return
    previous = getattr(dock, '_folder_motion', None)
    if previous is not None:
        previous.close()

    x, width, height, edge = dock.rects[index][:4]
    target = dock.mapToGlobal(QPoint(round(x), round(edge + height/2 if dock.bump_down() else edge-height/2)))
    side = max(24, round(width))
    start_size, end_size = (side, side * .33) if into_folder else (side * .75, side)
    rise = max(16, min(54, (target-origin).manhattanLength() * .15))
    lift = rise if dock.bump_down() else -rise

    class Transfer(QWidget):
        def __init__(self):
            super().__init__(dock, Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowTransparentForInput)
            self.setAttribute(Qt.WA_TranslucentBackground)
            self.setAttribute(Qt.WA_ShowWithoutActivating)
            self.setAttribute(Qt.WA_DeleteOnClose)
            self.resize(side + 8, side + 8)
            self.progress = 0.0
            self.animation = QVariantAnimation(self)
            self.animation.setDuration(280 if into_folder else 340)
            self.animation.setStartValue(0.0)
            self.animation.setEndValue(1.0)
            self.animation.setEasingCurve(QEasingCurve.InOutCubic if into_folder else QEasingCurve.OutCubic)
            self.animation.valueChanged.connect(self.advance)
            self.animation.finished.connect(self.close)

        def advance(self, progress):
            self.progress = progress
            x = origin.x() + (target.x()-origin.x()) * progress
            y = origin.y() + (target.y()-origin.y()) * progress + 4 * lift * progress * (1-progress)
            self.move(round(x-self.width()/2), round(y-self.height()/2))
            self.update()

        def paintEvent(self, event):
            painter = QPainter(self)
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            size = start_size + (end_size-start_size) * self.progress
            if into_folder:
                painter.setOpacity(min(1.0, (1-self.progress) * 3))
            rect = QRectF((self.width()-size)/2, (self.height()-size)/2, size, size)
            painter.drawPixmap(rect, pixmap, QRectF(pixmap.rect()))

        def closeEvent(self, event):
            self.animation.stop()
            if getattr(dock, '_folder_motion', None) is self:
                dock._folder_motion = None
                dock._folder_landing_path = None
                dock.update()
            super().closeEvent(event)

    motion = Transfer()
    dock._folder_motion = motion
    if not into_folder:
        dock._folder_landing_path = dock.items[index]['path']
        dock.update()
    motion.advance(0.0)
    motion.show()
    motion.animation.start()
