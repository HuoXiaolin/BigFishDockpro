"""Group Dock's own processes by parentage, using their actual image names."""
import os
import time
from weakref import ref

from PyQt5 import sip
from PyQt5.QtCore import QTimer, Qt
from PyQt5.QtWidgets import (QDialog, QHeaderView, QHBoxLayout, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout)
from resource_processes import ProcessRanking
from settings_layout import fit_auxiliary_dialog
from ui_style import SettingsHeader, button, compact_dialog, label


class ComponentDialog(QDialog):
    def __init__(self, runtime):
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint | Qt.WindowMinimizeButtonHint)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle('组件进程 · 大肥鱼Dock')
        self.setWindowIcon(runtime.tray.icon())
        self.resize(670,430)
        body = QVBoxLayout(self)
        body.setContentsMargins(16,12,16,14)
        body.setSpacing(10)
        body.addWidget(SettingsHeader(self,'组件进程'))
        table = self.table = QTreeWidget()
        table.setIndentation(16)
        table.setUniformRowHeights(True)
        table.setHeaderLabels(['进程名','用途','PID','CPU','内存'])
        table.header().setStretchLastSection(False)
        table.header().setSectionResizeMode(0,QHeaderView.Stretch)
        for i in range(2,5):
            table.headerItem().setTextAlignment(i,Qt.AlignRight|Qt.AlignVCenter)
        self.group=QTreeWidgetItem(table)
        self.group.setIcon(0,self.windowIcon())
        self.group.setExpanded(True)
        font=table.font()
        font.setBold(True)
        for i in range(5):
            self.group.setFont(i,font)
            if i>=2:self.group.setTextAlignment(i,Qt.AlignRight|Qt.AlignVCenter)
        self.by_pid={}
        body.addWidget(table,1)
        footer = QHBoxLayout()
        footer.addWidget(label('每秒刷新一次，内存按专用工作集统计。','muted'),1)
        footer.addWidget(button('关闭',self.close))
        body.addLayout(footer)
        self.reader = ProcessRanking()
        self.reader.main = os.getpid()
        self.timer = QTimer(self,interval=1000)
        self.timer.timeout.connect(self.refresh)
        compact_dialog(self)
        fit_auxiliary_dialog(self,runtime.dock.cfg)
        metrics=table.fontMetrics()
        for i,sample in enumerate(('硬件与设备检测','0000000','100.0%','9999.9 MB'),1):
            table.setColumnWidth(i,metrics.horizontalAdvance(sample)+22)
        table.setTextElideMode(Qt.ElideMiddle)

    def showEvent(self,event):
        super().showEvent(event)
        self.refresh()
        self.timer.start()

    def hideEvent(self,event):
        self.timer.stop()
        super().hideEvent(event)

    def refresh(self):
        rows = self.reader.sample(time.monotonic(),own_only=True)
        if not rows:
            self.group.takeChildren()
            self.by_pid.clear()
            self.group.setText(0,'暂时无法读取进程')
            for col in (1,3,4):self.group.setText(col,'')
            return
        rows.sort(key=lambda r:(r[1]!=self.reader.main, r[1]==self.reader.launcher,r[1]))
        rates = [r[2] for r in rows if r[2] is not None]
        cpu = f'{sum(rates):.1f}%' if rates else '—'
        memory = sum(r[3] for r in rows)/2**20
        self.group.setText(0,f'大肥鱼Dock ({len(rows)})')
        self.group.setText(1,'合计')
        self.group.setText(3,cpu)
        self.group.setText(4,f'{memory:.1f} MB')
        # Keep the selected PID and the group's open/closed state across polls.
        for old in self.by_pid.keys()-{row[1] for row in rows}:
            self.group.removeChild(self.by_pid.pop(old))
        for i,(image,pid,rate,ram,role) in enumerate(rows):
            item = self.by_pid.get(pid)
            if item is None:
                item = self.by_pid[pid] = QTreeWidgetItem()
                self.group.insertChild(i,item)
                for col in (2,3,4):item.setTextAlignment(col,Qt.AlignRight|Qt.AlignVCenter)
            item.setText(0,image)
            item.setToolTip(0,image)
            item.setText(1,role or '—')
            item.setText(2,str(pid))
            item.setText(3,f'{rate:.1f}%' if rate is not None else '—')
            item.setText(4,f'{ram/2**20:.1f} MB')


def show_processes(runtime):
    window = getattr(runtime,'component_dialog',None)
    if window is None or sip.isdeleted(window):
        window = runtime.component_dialog = ComponentDialog(runtime)
        current = ref(window)
        def release():
            if runtime.component_dialog is current():
                runtime.component_dialog = None
        window.finished.connect(release)
        window.destroyed.connect(release)
    window.showNormal()
    window.raise_()
    window.activateWindow()
