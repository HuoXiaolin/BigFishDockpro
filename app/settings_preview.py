"""Small, static examples. Never start a collector or grab the desktop for a preview."""
from PyQt5.QtCore import Qt, QRectF, QSize, QPointF
from PyQt5.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QPalette
from PyQt5.QtWidgets import QWidget, QSizePolicy
from settings_quick import SPEED, HEIGHT
from ui_style import widget_px


class QuickPreview(QWidget):
    def __init__(self, cfg, parent):
        super().__init__(parent)
        self.cfg = cfg
        self.pending = {}
        self.taskbar = False
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def show_example(self, keys):
        capsule = bool(set(keys) & {HEIGHT, SPEED, 'resource_clock_format', 'resource_compact_ai', 'resource_face'})
        self.taskbar = not capsule and any(k.startswith(('@metric/', 'resource_task')) for k in keys)
        self.setAccessibleName('任务栏布局示例，数值为演示数据' if self.taskbar else '收起胶囊布局示例，数值为演示数据')
        self.setVisible(capsule or self.taskbar)

    def sizeHint(self):
        return QSize(0, widget_px(self, 96))

    def preview(self, key=None, value=None):
        self.pending = {key: value} if key else {}
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        dark = self.palette().color(QPalette.Window).lightness() < 128
        gradient = QLinearGradient(0, 0, self.width(), self.height())
        gradient.setColorAt(0, QColor('#21465b' if dark else '#b9e8f5'))
        gradient.setColorAt(1, QColor('#343856' if dark else '#d3d7fa'))
        rect = QRectF(self.rect())
        p.setBrush(gradient)
        p.drawRoundedRect(rect, 10, 10)
        font = QFont(self.font())
        font.setPixelSize(widget_px(self, 12))
        p.setFont(font)
        p.setPen(QColor('#bad0df' if dark else '#426481'))
        p.drawText(rect.adjusted(9, 4, -9, -4), Qt.AlignLeft | Qt.AlignTop, '示例')
        if self.taskbar:
            self.draw_taskbar(p, rect)
            p.end()
            return
        height = self.pending.get(HEIGHT, self.cfg[HEIGHT])
        speed = self.pending.get(SPEED, self.cfg[SPEED])
        clock = self.pending.get('resource_clock_format', self.cfg['resource_clock_format'])
        stamp = '10:35:20' if clock in ('date_seconds', 'seconds') else '12/17' if clock == 'date' else '10:35'
        h = min(rect.height()-20, widget_px(self, 34+(height-28)*.55))
        w = min(rect.width()-24, widget_px(self, 425))
        box = QRectF((rect.width()-w)/2, (rect.height()-h)/2+2, w, h)
        p.setBrush(QColor('#203752'))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(box, h/2, h/2)
        font.setWeight(QFont.DemiBold)
        font.setPixelSize(max(10, min(widget_px(self, 15), int(w/22))))
        p.setFont(font)
        x, y = box.left()+max(16, h*.44), box.center().y()
        if self.cfg['resource_compact_ai'] or self.pending.get(SPEED):
            ring = QRectF(x-6, y-6, 12, 12)
            p.setPen(QPen(QColor('#587285'), 2.5))
            p.drawEllipse(ring)
            p.setPen(QPen(QColor('#53e5cf'), 2.5, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(ring, 90*16, 276*16)
            p.setPen(QColor('#a7f9eb'))
            p.drawText(box.adjusted(x+13-box.left(), 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter,
                       '36.8 t/s' if speed else '78%')
        if w >= 220 and self.cfg['resource_face']:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#0c1727'))
            p.drawEllipse(box.center(), 10, 10)
            p.setBrush(Qt.white)
            for d in (-3, 3):
                p.drawEllipse(box.center()+QPointF(d, -1), 1.1, 2)
        p.setPen(Qt.white)
        if self.cfg['resource_clock'] or 'resource_clock_format' in self.pending:
            p.drawText(box.adjusted(0, 0, -max(13, h*.4), 0), Qt.AlignRight | Qt.AlignVCenter, stamp)
        if w > widget_px(self, 345):
            p.setPen(QColor('#e0ebff'))
            p.drawText(box.adjusted(0, 0, -w*.22, 0), Qt.AlignRight | Qt.AlignVCenter, '周一')
            p.setPen(QColor('#ffe9a5'))
            p.drawText(box.adjusted(w*.31, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, '晴  6°')
        p.end()

    def draw_taskbar(self, p, rect):
        font = QFont(self.font())
        font.setWeight(QFont.DemiBold)
        size = self.pending.get('resource_task_font', self.cfg['resource_task_font'])
        font.setPixelSize(max(2, widget_px(self, size)))
        p.setFont(font)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#203752'))
        area = rect.adjusted(14, 18, -14, -12)
        p.drawRoundedRect(area, 8, 8)
        samples = {'cpu_temp': 'CPU  65°C', 'gpu_temp': 'GPU  49°C', 'memory': 'MEM  48%',
                   'network': '↓  3.1 MB/s', 'cpu_power': 'CPU  15 W', 'gpu_power': 'GPU  4 W',
                   'fps': 'FPS  60', 'cpu': 'CPU  18%', 'gpu': 'GPU  9%'}
        enabled = self.cfg['resource_task_metrics']
        labels = [v for k,v in samples.items() if k in enabled]
        if 'fps' in enabled:
            labels.insert(0, labels.pop(labels.index(samples['fps'])))
        p.setPen(QColor('#78ead7') if self.cfg['resource_task_threshold'] else Qt.white)
        line = '     '.join(labels) if labels else '任务栏监控'
        p.drawText(area, Qt.AlignCenter, p.fontMetrics().elidedText(line, Qt.ElideRight, int(area.width())-18))
