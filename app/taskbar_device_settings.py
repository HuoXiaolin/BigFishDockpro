"""Choose the device list for each enabled taskbar metric."""
from copy import deepcopy
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import QDialog, QFormLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QVBoxLayout
from resource_labels import readout_label
from resource_options import METRICS, TASK_DEVICE_TYPES
from taskbar_devices import devices_for
from ui_style import ModernCheckBox, ModernComboBox, button


class TaskbarDeviceDialog(QDialog):
    def __init__(self,parent,metrics,rules):
        super().__init__(parent)
        self.service=parent.service
        self.rules=deepcopy(rules)
        self.metric=None
        self.names={}
        self.loading=False
        self.setWindowTitle('任务栏设备显示')
        self.resize(500,335)
        layout=QVBoxLayout(self)
        form=QFormLayout();layout.addLayout(form)
        self.metrics=ModernComboBox();self.mode=ModernComboBox()
        form.addRow('监控指标',self.metrics);form.addRow('设备显示',self.mode)
        for key in metrics:
            keys=('net_up','net_down') if key=='network' else (key,)
            short=' / '.join(readout_label(self.service.cfg,item) for item in keys)
            self.metrics.addItem(f'{METRICS[key]} · {short}',key)
        for label,key in (('跟随任务栏默认方式','inherit'),('常规读数','normal'),('固定一个设备','fixed'),('轮换指定设备','rotate')):
            self.mode.addItem(label,key)
        self.fixed=ModernComboBox();self.fixed.setAccessibleName('固定设备')
        layout.addWidget(self.fixed)
        self.all=ModernCheckBox('轮换全部可用设备');layout.addWidget(self.all)
        self.list=QListWidget();self.list.setAccessibleName('参与轮换的设备');layout.addWidget(self.list,1)
        self.hint=QLabel();self.hint.setWordWrap(True);layout.addWidget(self.hint)
        layout.addStretch()
        actions=QHBoxLayout();actions.addStretch()
        actions.addWidget(button('取消',self.reject));actions.addWidget(button('确定',self.accept));layout.addLayout(actions)
        self.metrics.currentIndexChanged.connect(self.change_metric)
        self.mode.currentIndexChanged.connect(self.change_mode)
        self.fixed.currentIndexChanged.connect(self.edited)
        self.list.itemChanged.connect(self.edited)
        self.all.toggled.connect(self.edited)
        self.service.hardware_changed.connect(self.refresh)
        self.timer=QTimer(self);self.timer.setInterval(1500);self.timer.timeout.connect(self.refresh);self.timer.start()
        self.change_metric()

    def change_metric(self):
        self.metric=self.metrics.currentData()
        if not self.metric:return
        kind=TASK_DEVICE_TYPES[self.metric]
        sensor=self.metric if kind=='fan' else None
        if self.service.task_edit_sensor!=sensor:
            self.service.task_edit_sensor=sensor
            self.service.sync_sensors(self.service.needs())
        if kind!='fan':self.service.discover_hardware(kind)
        rule=self.rules.get(self.metric,{})
        self.loading=True
        self.mode.setCurrentIndex(max(0,self.mode.findData(rule.get('mode','inherit'))))
        self.loading=False
        self.refresh(force=True)

    def refresh(self,*,force=False):
        if not self.metric:return
        rule=self.rules.get(self.metric,{})
        selected=rule.get('devices',[])
        names={key:name for key,name,*_ in devices_for(self.service,self.metric)}
        for key in selected:names.setdefault(key,'上次选择的设备（当前未连接） · '+key)
        if not force and names==self.names:return
        self.names=names
        self.loading=True
        self.fixed.clear();self.fixed.addItem('自动选择一台','')
        self.list.clear()
        for key,name in names.items():
            self.fixed.addItem(name,key)
            row=QListWidgetItem(name,self.list)
            row.setData(Qt.UserRole,key);row.setFlags(row.flags()|Qt.ItemIsUserCheckable)
            row.setCheckState(Qt.Checked if key in selected else Qt.Unchecked)
        self.fixed.setCurrentIndex(max(0,self.fixed.findData(selected[0] if selected else '')))
        self.all.setChecked(rule.get('all',not selected))
        self.loading=False
        self.show_controls()

    def change_mode(self):
        if self.loading:return
        mode=self.mode.currentData()
        previous=self.rules.get(self.metric,{}).get('devices',[])
        if mode=='inherit':self.rules.pop(self.metric,None)
        else:
            ids=[] if mode=='normal' else previous[:1] if mode=='fixed' else previous
            self.rules[self.metric]=dict(mode=mode,devices=ids)
        self.refresh(force=True)

    def edited(self,*args):
        if self.loading:return
        mode=self.mode.currentData()
        if mode=='fixed':
            device=self.fixed.currentData()
            self.rules[self.metric]=dict(mode=mode,devices=[device] if device else [])
        elif mode=='rotate':
            all_devices=self.all.isChecked()
            selected=[] if all_devices else [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())
                                             if self.list.item(i).checkState()==Qt.Checked]
            self.rules[self.metric]=dict(mode=mode,devices=selected,all=all_devices)
        self.show_controls()

    def show_controls(self):
        mode=self.mode.currentData()
        self.fixed.setVisible(mode=='fixed')
        self.all.setVisible(mode=='rotate')
        self.list.setVisible(mode=='rotate' and not self.all.isChecked())
        if self.metric=='fps':
            hint='固定或轮换时显示所选屏幕的桌面更新 FPS。常规读数优先显示应用帧率。'
        else:
            hint='轮换只切换此指标的设备。其他读数保留各自的位置。'
        self.hint.setText(hint)

    def accept(self):
        for key,rule in self.rules.items():
            if rule['mode']=='rotate' and not rule.get('all',not rule['devices']) and not rule['devices']:
                self.metrics.setCurrentIndex(self.metrics.findData(key))
                self.hint.setText('请勾选至少一台设备，或选择「轮换全部可用设备」。')
                return
        self.rules={key:{'mode':rule['mode'],'devices':rule['devices']} for key,rule in self.rules.items()}
        super().accept()
