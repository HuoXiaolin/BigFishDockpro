"""Shared settings controls for importing and selecting a face skin."""
import time

from PyQt5.QtCore import QPointF,QRectF,QTimer,Qt
from PyQt5.QtGui import QPainter
from PyQt5.QtWidgets import QApplication, QFileDialog, QFormLayout, QHBoxLayout, QVBoxLayout, QWidget

from grok_face_model import DEFAULTS as GROK_DEFAULTS, GROK_ROLE, OPTIONS as GROK_OPTIONS
from ui_style import ModernComboBox, button


ROLE_PROMPT = """请为大肥鱼Dock制作一个本地表情角色包。我会告诉你想要的形象，例如戴蓝白鲸鱼帽、有短发的女孩。请给出每个文件名和可直接保存的 UTF-8 文件内容。

必需文件只有 manifest.json 和 body.svg。需要刘海、帽檐等盖在五官上时，再提供 front.svg，并在 layers 中增加 "front": "front.svg"。文件都放在同一个文件夹。清单请输出标准 JSON，字段和结构如下。

{
  "version": 1,
  "id": "whale-girl",
  "name": "鲸鱼女孩",
  "layers": {"back": "body.svg"},
  "anchors": {"left_eye": [39, 54], "right_eye": [61, 54], "mouth": [50, 69]},
  "ink": "#23344D"
}

把 id 改成适合角色的小写英文标识，以字母开头，可含数字和连字符，最多 40 个字符。name 是设置里的名称，最多 32 字。ink 为五官颜色，省略或留空时使用应用主题色。

SVG 根节点使用 <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">。两个图层共用这一坐标系，x 向右、y 向下。back 画角色主体，front 画少量遮挡。请为两只眼睛和嘴留出空间，勿把它们画进 SVG。将三个锚点改成实际五官中心的 [x, y]。left_eye 是画面左眼，right_eye 是画面右眼，坐标范围 0 至 100。应用会在锚点绘制表情和视线跟随。

画布背景保持透明，轮廓和配色在 24 至 32 像素下也应清楚。可用 g、path、rect、circle、ellipse、line、polyline、polygon 和 defs 中的 linearGradient、radialGradient、stop。请用 fill、stroke 等元素属性配色，渐变只用 url(#id) 引用本文件定义。不使用 CSS、脚本、动画、滤镜、文字、use、图片或外部链接。每个 SVG 最多 64 KiB，清单最多 8 KiB。

保存后在大肥鱼Dock中点「导入角色包」，选择 manifest.json，再保存设置。
"""


class RolePicker(ModernComboBox):
    def __init__(self, library, selected):
        super().__init__()
        self.library = library
        self.grok_controls = None
        self.setAccessibleName('表情角色')
        self.currentIndexChanged.connect(self.sync_grok)
        self.select(selected)

    def select(self, role_id):
        blocked = self.blockSignals(True)
        try:
            self.clear()
            self.addItem('内置表情', '')
            self.addItem('GrokBot', GROK_ROLE)
            for name, key in self.library.choices():
                if key != GROK_ROLE:
                    self.addItem(name, key)
            index = self.findData(role_id)
            if index < 0 and role_id:
                index = self.count()
                self.addItem('缺少角色包 · ' + role_id, role_id)
            self.setCurrentIndex(max(0, index))
        finally:
            self.blockSignals(blocked)
        self.sync_grok()

    def sync_grok(self):
        if self.grok_controls is None:
            return
        controls,standard_mood,standard_label = self.grok_controls
        active = self.currentData()==GROK_ROLE
        controls.setVisible(active)
        standard_mood.setVisible(not active)
        if standard_label is not None:
            standard_label.setVisible(not active)

    def showPopup(self):
        self.select(self.currentData())
        super().showPopup()


class GrokPreview(QWidget):
    def __init__(self, color, mood, interactive, auto_switch, interval):
        super().__init__()
        from grok_face import GrokFace
        from widget_face import FaceRotation
        self.face = GrokFace()
        self.color,self.mood,self.interactive = color,mood,interactive
        self.auto_switch,self.interval = auto_switch,interval
        self.preference=None
        self.rotation=FaceRotation(self,self.rotate_face)
        auto_switch.toggled.connect(self.choices_changed)
        interval.valueChanged.connect(self.choices_changed)
        self.pointer = None
        self.until = 0.
        self.frames = QTimer(self)
        self.frames.setInterval(33)
        self.frames.timeout.connect(self.advance)
        self.setMouseTracking(True)
        self.setMinimumHeight(84)
        self.setAccessibleName('GrokBot 表情预览')

    def wake(self, seconds=.95):
        self.until = max(self.until,time.monotonic()+seconds)
        if self.frames.interval()!=33:self.frames.setInterval(33)
        if self.isVisible() and not self.frames.isActive():
            self.frames.start()
        self.update()

    def advance(self):
        if not self.isVisible():
            self.frames.stop()
            return
        if time.monotonic()>=self.until:
            if self.face.loops_effect:
                from widget_face import EFFECT_FRAME_MS
                if self.frames.interval()!=EFFECT_FRAME_MS:self.frames.setInterval(EFFECT_FRAME_MS)
            else:self.frames.stop()
        self.update()

    def play(self, action):
        self.face.trigger(action)
        self.wake(.83)

    def rotate_face(self):
        self.face.change_mood()
        self.wake()

    def choices_changed(self):
        choice=self.mood.currentData()
        enabled=self.auto_switch.isChecked()
        if (choice,enabled)!=self.preference:
            self.preference=choice,enabled
            self.face.forced_mood=None if choice=='auto' else choice
        if self.isVisible():self.rotation.configure(self.interval.value() if enabled else 0)
        self.wake()

    def showEvent(self,event):
        super().showEvent(event)
        self.choices_changed()

    def hideEvent(self,event):
        self.rotation.stop()
        self.frames.stop()
        self.face.stop()
        self.pointer = None
        super().hideEvent(event)

    def enterEvent(self,event):
        self.pointer = QPointF(self.rect().center())
        self.wake()

    def leaveEvent(self,event):
        self.pointer = None
        self.wake(.43)

    def mouseMoveEvent(self,event):
        self.pointer = event.localPos()
        if self.interactive():
            self.wake(.43)

    def mouseReleaseEvent(self,event):
        if event.button()==Qt.LeftButton and self.rect().contains(event.pos()):
            self.play('all')
            event.accept()

    def paintEvent(self,event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        area = QRectF(self.rect()).adjusted(0,0,-1,-1)
        p.setPen(Qt.NoPen)
        p.setBrush(self.palette().alternateBase())
        p.drawRoundedRect(area,7.,7.)
        center = area.center()
        side = min(area.height(),area.width())
        rect = QRectF(center.x()-side/2,center.y()-side/2,side,side)
        follow = self.pointer is not None and self.interactive()
        look = self.pointer-center if follow else QPointF()
        self.face.paint(p,rect,self.color.currentData(),look,follow,
                        dark=self.palette().alternateBase().color().lightness()<128)


def add_role_controls(owner, form, runtime, status, selected, *, grok_values, interactive, standard_mood, auto_switch, interval):
    picker = RolePicker(runtime.face_roles, selected)
    form.addRow('表情角色', picker)

    def import_role():
        path, _ = QFileDialog.getOpenFileName(owner, '选择角色包清单', '', '角色清单 (manifest.json)')
        if not path:
            return
        try:
            role_id = runtime.face_roles.import_package(path)
        except ValueError as error:
            status.setText(str(error))
            return
        except OSError:
            status.setText('无法读取或保存角色包，请检查文件和目录权限。')
            return
        picker.select(role_id)
        runtime.refresh_face_roles(role_id)
        status.setText('角色包已导入。保存设置后应用所选角色。')

    def copy_prompt():
        QApplication.clipboard().setText(ROLE_PROMPT)
        status.setText('已复制角色包提示词。')

    row = QHBoxLayout()
    row.addWidget(button('导入角色包…', import_role))
    row.addWidget(button('复制提示词', copy_prompt))
    row.addStretch()
    form.addRow(row)

    controls = QWidget()
    layout = QVBoxLayout(controls)
    layout.setContentsMargins(0,0,0,0)
    prefs = QFormLayout()
    layout.addLayout(prefs)
    picker.grok_fields = {}
    for key,title in [('face_grok_color','GrokBot 颜色'),('face_grok_mood','GrokBot 表情')]:
        field = ModernComboBox()
        field.setAccessibleName(title)
        for name,value in GROK_OPTIONS[key]:
            field.addItem(name,value)
        field.setCurrentIndex(max(0,field.findData(grok_values.get(key,GROK_DEFAULTS[key]))))
        picker.grok_fields[key] = field
        prefs.addRow(title,field)
    mood = picker.grok_fields['face_grok_mood']
    mood.setToolTip('开启定时切换时，从所选表情开始轮换。关闭后可固定表情，或选择跟随鼠标互动轮换。')
    color = picker.grok_fields['face_grok_color']
    preview = GrokPreview(color,mood,interactive,auto_switch,interval)
    picker.grok_preview = preview
    layout.addWidget(preview)
    actions = QHBoxLayout()
    for title,action in [('转一圈','spin'),('跳一下','hop'),('粒子','burst'),('强调','emphasis')]:
        actions.addWidget(button(title,lambda _=False, action=action:preview.play(action)))
    actions.addStretch(1)
    layout.addLayout(actions)
    form.addRow(controls)
    picker.grok_controls = (controls,standard_mood,form.labelForField(standard_mood))
    color.currentIndexChanged.connect(preview.choices_changed)
    mood.currentIndexChanged.connect(preview.choices_changed)
    picker.sync_grok()
    return picker
