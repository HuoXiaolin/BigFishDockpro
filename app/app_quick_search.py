"""The optional Dock launcher for apps visible to the current Windows user."""
from collections import OrderedDict
from functools import cmp_to_key
import time

from PyQt5.QtCore import QCollator, QEvent, QLocale, QPoint, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QFontMetrics, QIcon, QKeySequence, QPainter, QPainterPath, QPalette
from PyQt5.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListView, QListWidget, QListWidgetItem, QShortcut, QStyle, QStyledItemDelegate, QToolButton, QVBoxLayout,
)

from app_catalog import launch_identity, merge_items
from app_quick_catalog import discover, matches, words
from background_worker import BackgroundWorker
from card_file_ui import file_name_lines
from dock_folders import application_entries, remove_applications
from ui_style import AlignedMenu, ModernComboBox


class QuickAppScan(BackgroundWorker):
    ready = pyqtSignal(object)
    failed = pyqtSignal(str)

    def run(self):
        try:
            rows = discover(self.isInterruptionRequested)
        except (OSError, ValueError, TypeError) as exc:
            if not self.isInterruptionRequested():
                self.failed.emit(str(exc))
        else:
            if not self.isInterruptionRequested():
                self.ready.emit(rows)


class AppTileDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return self.parent().gridSize()

    def paint(self, painter, option, index):
        view = self.parent()
        rect = option.rect.adjusted(3, 3, -3, -3)
        if option.state & (QStyle.State_Selected | QStyle.State_MouseOver):
            tint = QColor(view.palette().color(QPalette.Text))
            tint.setAlpha(41 if option.state & QStyle.State_Selected else 26)
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(tint)
            painter.drawRoundedRect(QRectF(rect), 9, 9)
            painter.restore()
        side = min(view.iconSize().width(), rect.width() - 8)
        if side > 0:
            icon = index.data(Qt.DecorationRole)
            if icon:
                icon.paint(painter, QRect(rect.center().x() - side // 2, rect.top() + 7, side, side))
        name = index.data(Qt.DisplayRole) or ''
        text = rect.adjusted(5, side + 11, -5, -5)
        font = view.font()
        font.setWeight(QFont.Normal)
        metrics = QFontMetrics(font)
        lines = file_name_lines(name, font, max(1, text.width()), 2)
        painter.save()
        painter.setClipRect(text)
        painter.setFont(font)
        painter.setPen(view.palette().color(QPalette.Text))
        for line in lines:
            painter.drawText(QRect(text.x(), text.y(), text.width(), metrics.height()), Qt.AlignCenter, line)
            text.translate(0, metrics.height())
        painter.restore()


class AppSearchPopup(QDialog):
    def __init__(self, extras):
        super().__init__(extras.dock, Qt.Tool | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.extras = extras
        self.dock = extras.dock
        self.cfg = self.dock.cfg
        self.setObjectName('DockAppSearch')
        self.setWindowTitle('应用快搜')
        self.setProperty('ownsPopupStyle', True)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.backdrop = None
        self.spec_alpha = 0.
        self.catalog = []
        self.scanned_at = None
        self.worker = None
        self.scan_error = ''
        self.focus_check = QTimer(self)
        self.focus_check.setSingleShot(True)
        self.focus_check.timeout.connect(self.close_if_inactive)
        QApplication.instance().focusWindowChanged.connect(self.check_focus)
        self.icon_cache = OrderedDict()
        self.loaded_rows = set()
        self.generic_icon = self.style().standardIcon(QStyle.SP_DesktopIcon)
        self.collator = QCollator(QLocale('zh_CN') if self.cfg.get('lang')=='zh' else self.locale())
        self.collator.setCaseSensitivity(Qt.CaseInsensitive)
        self.collator.setNumericMode(True)

        body = QVBoxLayout(self)
        body.setContentsMargins(16, 12, 16, 12)
        body.setSpacing(9)
        heading = QHBoxLayout()
        title = QLabel('应用快搜')
        title.setObjectName('AppSearchTitle')
        heading.addWidget(title, 1)
        self.close_button = QToolButton()
        self.close_button.setFixedSize(30, 30)
        self.close_button.setAccessibleName('关闭应用快搜')
        self.close_button.clicked.connect(self.close)
        heading.addWidget(self.close_button)
        body.addLayout(heading)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.query = QLineEdit()
        self.query.setPlaceholderText('搜索应用名称')
        self.query.setAccessibleName('搜索应用名称')
        self.query.setClearButtonEnabled(True)
        self.query.installEventFilter(self)
        self.search_icon = self.query.addAction(QIcon(), QLineEdit.LeadingPosition)
        controls.addWidget(self.query, 1)
        self.order = ModernComboBox()
        self.order.setAccessibleName('应用排序')
        self.order.addItem('按名称', 'name')
        self.order.addItem('最近安装', 'installed')
        self.order.setToolTip('最近安装按 Windows 登记日期排序，未登记日期的应用排在最后。')
        self.order.setFixedWidth(112)
        self.order.view().window().installEventFilter(self)
        controls.addWidget(self.order)
        body.addLayout(controls)

        self.grid = QListWidget()
        self.grid.setAccessibleName('应用搜索结果')
        self.grid.setFrameShape(QFrame.NoFrame)
        self.grid.setViewMode(QListView.IconMode)
        self.grid.setResizeMode(QListView.Adjust)
        self.grid.setMovement(QListView.Static)
        self.grid.setWrapping(True)
        self.grid.setUniformItemSizes(True)
        self.grid.setWordWrap(True)
        self.grid.setIconSize(QSize(38, 38))
        self.grid.setGridSize(QSize(94, 88))
        self.grid.setItemDelegate(AppTileDelegate(self.grid))
        self.grid.setTextElideMode(Qt.ElideRight)
        self.grid.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.grid.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.grid.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.grid.setContextMenuPolicy(Qt.CustomContextMenu)
        self.grid.viewport().setCursor(Qt.PointingHandCursor)
        self.grid.setMouseTracking(True)
        self.grid.viewport().setMouseTracking(True)
        body.addWidget(self.grid, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setObjectName('AppSearchStatus')
        body.addWidget(self.status)

        self.icon_timer = QTimer(self)
        self.icon_timer.setSingleShot(True)
        self.icon_timer.timeout.connect(self.load_visible_icons)
        self.grid.verticalScrollBar().valueChanged.connect(self.schedule_icons)
        self.grid.itemClicked.connect(self.launch_item)
        self.grid.itemActivated.connect(self.launch_item)
        self.grid.customContextMenuRequested.connect(self.open_menu)
        self.query.textChanged.connect(self.rebuild)
        self.query.returnPressed.connect(self.launch_current)
        self.order.currentIndexChanged.connect(self.rebuild)
        escape = QShortcut(QKeySequence(Qt.Key_Escape), self)
        escape.activated.connect(self.close)

    def reveal(self):
        self.focus_check.stop()
        anchor = self.dock.mapToGlobal(self.extras.rects()['app_search'].center().toPoint())
        screen = QApplication.screenAt(anchor) or QApplication.primaryScreen()
        bounds = screen.availableGeometry().adjusted(6, 6, -6, -6)
        self.resize(min(826, bounds.width()), min(522, bounds.height()))
        center = screen.geometry().center()
        left = min(max(bounds.left(), center.x() - self.width() // 2), bounds.right() - self.width() + 1)
        top = min(max(bounds.top(), center.y() - self.height() // 2), bounds.bottom() - self.height() + 1)
        self.move(QPoint(left, top))
        self.refresh_surface()
        self.query.clear()
        self.order.setCurrentIndex(0)
        if self.scanned_at is None or time.monotonic() - self.scanned_at > 45:
            self.scan()
        self.rebuild()
        self.show()
        self.raise_()
        self.activateWindow()
        self.layout().activate()
        self.layout_grid()
        self.grid.doItemsLayout()
        self.query.setFocus(Qt.OtherFocusReason)
        self.schedule_icons()

    def check_focus(self, *_):
        if self.isVisible():
            # A Qt popup can receive activation while being shown and give it
            # back to this window when it closes.
            self.focus_check.start(40)

    def close_if_inactive(self):
        if not self.isVisible() or self.extras.pressed == 'app_search':
            return
        for widget in (QApplication.activePopupWidget(), QApplication.activeWindow()):
            while widget is not None:
                if widget is self:
                    return
                widget = widget.parentWidget()
        self.close()

    def event(self, event):
        if event.type() == QEvent.WindowDeactivate:
            self.check_focus()
        return super().event(event)

    def layout_grid(self):
        width = max(1, self.grid.viewport().width() // 8)
        cell = QSize(width, 86)
        if self.grid.gridSize()!=cell:
            self.grid.setGridSize(cell)

    def scan(self):
        if self.worker is not None:
            return
        self.scan_error = ''
        worker = self.worker = QuickAppScan()
        worker.ready.connect(self.scanned)
        worker.failed.connect(self.scan_failed)
        worker.finished.connect(self.scan_finished)
        worker.start()

    def scanned(self, rows):
        self.scanned_at = time.monotonic()
        self.catalog = rows
        if self.isVisible():
            self.rebuild()

    def scan_failed(self, message):
        self.scan_error = '读取应用列表失败，可按 F5 重试。'
        self.dock.tray.importer.log('应用快搜：' + message)

    def scan_finished(self):
        if self.worker:
            worker, self.worker = self.worker, None
            worker.deleteLater()
        if self.isVisible():
            self.update_status()

    def rebuild(self, *_):
        terms = words(self.query.text().strip())
        rows = [row for row in self.catalog if matches(row['_search'], terms)]
        rows.sort(key=cmp_to_key(lambda left, right: self.collator.compare(left['name'], right['name'])))
        if self.order.currentData() == 'installed':
            rows.sort(key=lambda row: row['_installed'], reverse=True)
        previous = self.grid.currentItem()
        current = previous.data(Qt.UserRole)['_identity'] if previous else None
        self.loaded_rows.clear()
        self.grid.clear()
        for row in rows:
            item = QListWidgetItem(self.generic_icon, row['name'])
            item.setData(Qt.UserRole, row)
            item.setToolTip(row['name'])
            self.grid.addItem(item)
            if current == row['_identity']:
                self.grid.setCurrentItem(item)
        if self.isVisible():
            self.grid.doItemsLayout()
        self.update_status()
        self.schedule_icons()

    def update_status(self):
        if self.worker is not None and not self.catalog:
            self.status.setText('正在读取已安装应用…')
        elif self.scan_error:
            self.status.setText(self.scan_error)
        elif self.grid.count():
            text = f'{self.grid.count()} 个应用'
            if self.order.currentData() == 'installed':
                text += ' · 按 Windows 登记日期'
            self.status.setText(text)
        else:
            self.status.setText('没有匹配的应用' if self.query.text().strip() else '未找到可启动的应用')

    def schedule_icons(self, *_):
        if self.isVisible() and not self.icon_timer.isActive():
            self.icon_timer.start(12)

    def load_visible_icons(self):
        if not self.isVisible() or not self.grid.count():
            return
        visible = self.grid.viewport().rect()
        size = round(self.grid.iconSize().width() * self.devicePixelRatioF())
        cell = self.grid.gridSize()
        columns = max(1, visible.width() // cell.width())
        first_top = self.grid.visualItemRect(self.grid.item(0)).top()
        first = max(0, (visible.top() - first_top) // cell.height()) * columns
        stop = min(self.grid.count(), (1 + (visible.bottom() - first_top) // cell.height()) * columns)
        for row_index in self.loaded_rows.difference(range(first,stop)):
            item = self.grid.item(row_index)
            item.setIcon(self.generic_icon)
            item.setData(Qt.UserRole + 1, False)
            self.loaded_rows.remove(row_index)
        loaded = 0
        for index in range(first,stop):
            item = self.grid.item(index)
            if index in self.loaded_rows or not visible.intersects(self.grid.visualItemRect(item)):
                continue
            row = item.data(Qt.UserRole)
            key = (row['_identity'], size)
            if key not in self.icon_cache:
                pixmap = self.dock.icons.for_entry(row, size, cache_result=False)
                self.icon_cache[key] = QIcon(pixmap) if not pixmap.isNull() else self.generic_icon
                if len(self.icon_cache) > 48:
                    self.icon_cache.popitem(last=False)
            self.icon_cache.move_to_end(key)
            item.setIcon(self.icon_cache[key])
            item.setData(Qt.UserRole + 1, True)
            self.loaded_rows.add(index)
            loaded += 1
            if loaded >= 6:
                self.schedule_icons()
                break

    def pinned(self, row):
        return any(launch_identity(item) == row['_identity'] for item in application_entries(self.cfg['items']))

    def set_pinned(self, row, pinned):
        importer = self.dock.tray.importer
        if pinned:
            items, added, _, _ = merge_items(self.cfg['items'], [row])
            if not added:
                self.status.setText('应用已固定到 Dock' if self.pinned(row) else '此应用入口已失效')
                return
        else:
            items = remove_applications(self.cfg['items'], {row['_identity']})
        if importer.apply_items(items):
            self.status.setText(('已固定到 Dock · ' if pinned else '已取消固定 · ') + row['name'])

    def open_menu(self, point):
        item = self.grid.itemAt(point)
        if item is None:
            return
        row = item.data(Qt.UserRole)
        menu = AlignedMenu(self)
        menu.aboutToHide.connect(self.check_focus)
        pin = menu.addAction('固定到 Dock 栏')
        unpin = menu.addAction('取消固定到 Dock 栏')
        pinned = self.pinned(row)
        pin.setEnabled(not pinned)
        unpin.setEnabled(pinned)
        menu.addSeparator()
        admin = menu.addAction('以管理员身份运行')
        admin.setEnabled(row['_elevated'])
        location = menu.addAction('打开软件安装位置')
        location.setEnabled(bool(row['_directory']))
        chosen = menu.exec_(self.grid.viewport().mapToGlobal(point))
        try:
            if chosen is pin or chosen is unpin:
                self.set_pinned(row, chosen is pin)
            elif chosen is admin:
                self.run_elevated(row)
            elif chosen is location:
                self.open_location(row)
        finally:
            menu.deleteLater()

    def run_elevated(self, row):
        from external_launch import startfile
        try:
            startfile(row['path'], row.get('arguments', ''), row.get('working_directory', ''), 'runas',
                      row.get('show_command', 1))
        except OSError as exc:
            if getattr(exc, 'winerror', None) != 1223:
                self.status.setText('无法以管理员身份启动此应用')
        else:
            self.close()

    def open_location(self, row):
        from external_launch import startfile
        try:
            startfile(row['_directory'])
        except OSError:
            self.status.setText('无法打开此应用的安装目录')

    def launch_current(self):
        item = self.grid.currentItem() or self.grid.item(0)
        if item:
            self.launch_item(item)

    def launch_item(self, item):
        if not self.isVisible():
            return
        if self.dock.launch(item.data(Qt.UserRole)) is False:
            self.status.setText('应用启动失败，可能已移动或卸载')
        else:
            self.close()

    def refresh_surface(self):
        from background_contrast import light_surface
        from dock_extras import dock_text_background
        from flash_view import icon
        from glass_capture import capture_behind, smooth_backdrop

        colors = self.dock.theme_colors()
        material = self.cfg['dock_material']
        glass = self.cfg['glass'] and not self.cfg['clear_background'] and material not in ('clear', 'solid')
        self.backdrop = None
        if glass and not self.dock.preview:
            sample = capture_behind(self)
            if sample is not None and not sample.isNull():
                self.backdrop = smooth_backdrop(sample, self.dock.blur_divisor())
        surface,_=dock_text_background(self,colors,QRectF(self.rect()),sample=not self.dock.preview)
        light=light_surface(surface)
        ink = QColor('#142830' if light else '#f1f5f8')
        controls = 'rgba(246,251,253,190)' if light else 'rgba(20,30,41,199)'
        hover = 'rgba(255,255,255,153)' if light else 'rgba(214,232,255,43)'
        outline = 'rgba(24,46,58,51)' if light else 'rgba(211,233,250,64)'
        self.search_icon.setIcon(icon('search', ink))
        self.close_button.setIcon(icon('close', ink))
        query_palette = self.query.palette()
        query_palette.setColor(QPalette.PlaceholderText, QColor('#435761' if light else '#bfcdd4'))
        self.query.setPalette(query_palette)
        palette = self.order.palette()
        palette.setColor(QPalette.Base, QColor('#edf4f7' if light else '#25343e'))
        palette.setColor(QPalette.WindowText, ink)
        palette.setColor(QPalette.Text, ink)
        palette.setColor(QPalette.ButtonText, ink)
        self.order.setPalette(palette)
        grid_palette = self.grid.palette()
        grid_palette.setColor(QPalette.Text, ink)
        self.grid.setPalette(grid_palette)
        self.setStyleSheet(f"""
            QDialog#DockAppSearch, QListWidget {{background:transparent; border:0;}}
            QLabel, QListWidget, QLineEdit, QComboBox, QToolButton {{color:{ink.name()};}}
            QLabel#AppSearchTitle {{ font-size:17px; font-weight:600; padding-left:2px; }}
            QLabel#AppSearchStatus {{ font-size:11px; padding:3px 4px; }}
            QLineEdit, QComboBox {{ background:{controls}; border:1px solid {outline}; border-radius:8px;
                min-height:33px; padding:0 7px; }}
            QLineEdit:focus {{border-color:{ink.name()};}}
            QToolButton {{background:transparent; border:0; border-radius:7px;}}
            QToolButton:hover {{background:{hover};}}
        """)
        self.update()

    def eventFilter(self, obj, event):
        if obj is self.query:
            if event.type() == QEvent.KeyPress and event.key() == Qt.Key_Down and self.grid.count():
                self.grid.setFocus()
                self.grid.setCurrentRow(max(0, self.grid.currentRow()))
                return True
        elif event.type() == QEvent.Hide:
            self.check_focus()
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_F5:
            self.scan()
            self.update_status()
            event.accept()
        else:
            super().keyPressEvent(event)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.layout_grid()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        bounds = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(bounds, 17, 17)
        painter.fillPath(path, QColor(0, 0, 0, 2))
        self.dock.paint_dock_surface(self, painter, [path], bounds, self.dock.theme_colors())

    def hideEvent(self, event):
        self.icon_timer.stop()
        self.focus_check.stop()
        self.order.hidePopup()
        self.backdrop = None
        self.loaded_rows.clear()
        self.grid.clear()
        self.icon_cache.clear()
        super().hideEvent(event)
        QTimer.singleShot(0, self.release_hidden_surface)

    def release_hidden_surface(self):
        if not self.isVisible() and self.testAttribute(Qt.WA_WState_Created):
            self.destroy()

    def dispose(self):
        if self.worker:
            self.worker.requestInterruption()
            self.worker.deleteLater()
            self.worker = None
        self.close()
        self.deleteLater()
