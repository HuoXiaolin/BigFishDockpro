"""Search desktop collection cards as a single list with source headings."""
from PyQt5.QtCore import QSize, Qt
from PyQt5.QtGui import QBrush, QColor, QFont, QIcon, QPalette
from PyQt5.QtWidgets import QAbstractItemView, QFrame, QStyle, QTreeWidget, QTreeWidgetItem


def search_groups(manager, query, first):
    # Match the saved card contents, including collapsed cards and inactive
    # tabs in a merged group. A file assigned to two cards belongs in both.
    words = query.casefold().split()
    models = sorted(manager.cfg['desktop_panels'], key=lambda model: model['id'] != first)
    groups = []
    for model in models:
        rows = []
        for row in manager.rows(model['id']):
            text = (row['name'] + ' ' + row['path']).casefold()
            if all(word in text for word in words):
                rows.append((row['name'], row['path']))
        if rows:
            groups.append((model['id'], model['name'], rows))
    return groups


class PanelSearchResults(QTreeWidget):
    def __init__(self, panel):
        super().__init__(panel.content)
        self.panel = panel
        self.signature = None
        self.light = True
        self.setObjectName('PanelSearchResults')
        self.setAccessibleName('所有桌面卡片的搜索结果')
        self.setHeaderHidden(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setIndentation(16)
        self.setIconSize(QSize(17, 17))
        self.setUniformRowHeights(False)
        self.setTextElideMode(Qt.ElideRight)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setStyleSheet("""
            QTreeWidget { background:transparent; border:0; }
            QTreeWidget::item { padding-left:4px; }
            QTreeWidget::item:hover { background:rgba(128,128,128,28); }
            QTreeWidget::item:selected { background:rgba(128,128,128,64); }
        """)
        self.itemActivated.connect(self.open_item)

    def sync_ink(self, ink, light, pixels):
        self.light = light
        palette = self.palette()
        palette.setColor(QPalette.Text, QColor(ink))
        palette.setColor(QPalette.HighlightedText, QColor(ink))
        self.setPalette(palette)
        font = self.font()
        font.setPixelSize(pixels)
        self.setFont(font)

    def show_results(self, query, groups):
        if self.signature == (query, groups):
            return
        previous_query = self.signature[0] if self.signature else None
        scroll = self.verticalScrollBar().value()
        self.signature = (query, groups)
        self.clear()
        from glass_panel import category_color, category_icon
        row_height = max(26, self.fontMetrics().height() + 10)
        if not groups:
            item = QTreeWidgetItem(self, ['所有桌面卡片中都没有匹配内容'])
            item.setFlags(Qt.ItemIsEnabled)
            item.setSizeHint(0, QSize(0, row_height))
            return
        file_icon = self.style().standardIcon(QStyle.SP_FileIcon)
        folder_icon = self.style().standardIcon(QStyle.SP_DirIcon)
        dpr = self.devicePixelRatioF()
        title = QFont(self.font())
        title.setWeight(QFont.DemiBold)
        for identity, name, rows in groups:
            section = QTreeWidgetItem(self, [f'{name}  ·  {len(rows)} 项'])
            section.setFlags(Qt.ItemIsEnabled)
            section.setFont(0, title)
            section.setSizeHint(0, QSize(0, row_height + 5))
            section.setBackground(0, QBrush(QColor(128, 128, 128, 17)))
            section.setIcon(0, QIcon(category_icon(identity, category_color(identity, self.light), 17, dpr)))
            for filename, path in rows:
                item = QTreeWidgetItem(section, [filename])
                item.setSizeHint(0, QSize(0, row_height))
                item.setData(0, Qt.UserRole, path)
                item.setToolTip(0, path)
                item.setIcon(0, folder_icon if identity=='folders' else file_icon)
            section.setExpanded(True)
        if query == previous_query:
            self.verticalScrollBar().setValue(scroll)

    def open_item(self, item, _column=0):
        path = item.data(0, Qt.UserRole)
        if path:
            self.panel.launch_path(path)

    def open_current(self):
        if not self.isVisible():
            return
        item = self.currentItem()
        if (item is None or item.parent() is None) and self.topLevelItemCount():
            item = self.topLevelItem(0).child(0)
        if item:
            self.open_item(item)
