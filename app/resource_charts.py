"""Native-pixel resource graphs. All values come from the capsule's enabled samplers."""
import math
import time

from PyQt5.QtCore import Qt, QPointF, QRectF
from PyQt5.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PyQt5.QtWidgets import QWidget, QSizePolicy

from flash_view import blend
from card_design import paint_capsule_card
from capsule_visuals import accent, ui_font, plot_line, bar_brush
from resource_options import TINTS,page_columns
from resource_status import metric_ink,threshold
from resource_rate_text import draw_network_pair,rate


def metric_colors(service,light=None):
    cfg = service.cfg
    if cfg['resource_palette'] == 'custom':
        return dict(TINTS, **cfg['resource_tints'])
    if cfg['resource_palette'] == 'vivid':
        return dict(cpu='#5b8def', memory='#41bf76', network='#20b9c4', gpu='#ff6e89')
    accent = cfg['panel_color'] or cfg.get('theme_color') or TINTS['cpu']
    if light is None:
        return {key:blend(rgb,accent,.12).name() for key,rgb in TINTS.items()}
    # Keep the traces distinct from the colors of the current alert readings.
    palette=(dict(cpu='#014dbc',gpu='#641cb5',memory='#00725f',network='#b2390b') if light
             else dict(cpu='#75c8ff',gpu='#d4acff',memory='#40eac0',network='#ffaf67'))
    return {key:blend(rgb,accent,.08).name() for key,rgb in palette.items()}


def reading_ink(service,key,colors,fallback,displayed=None):
    ink=metric_ink(service,key,colors['light'],fallback,displayed)
    return QColor(ink).darker(121) if colors['light'] and ink!=fallback else ink


def text(p, area, label, ink, size=11, weight=QFont.Normal, align=Qt.AlignLeft):
    p.setFont(ui_font(size, weight, label.isascii()))
    p.setPen(QColor(ink))
    p.drawText(area, Qt.AlignVCenter | align, label)


def fill(p, area, ink, radius):
    if area.width() <= 0 or area.height() <= 0:
        return
    p.setPen(Qt.NoPen)
    p.setBrush(ink)
    p.drawRoundedRect(area,radius,radius)


def series(history, key, index=None):
    result = []
    for row in history:
        value = row.get(key)
        if value is not None:
            result.append((row['time'],value if index is None else value[index]))
    return result


def trend(p, box, values, now, ink, ceiling):
    if box.width() < 7 or box.height() < 3:
        return
    points = []
    for stamp,value in values:
        age = now-stamp
        if age > 60:
            continue
        x = box.right()-max(0,age)*box.width()/60
        y = box.bottom()-min(1,max(0,value)/max(1,ceiling))*box.height()
        points.append(QPointF(x,y))
    if not points:
        return
    plot_line(p, points, ink, box.bottom())


def sync_card_controls(widget,colors):
    ink,muted=colors['ink'],colors['muted']
    if widget.property('cardInk')==ink:return
    widget.setProperty('cardInk',ink)
    # The application stylesheet gives QLabel its own color. Scope the override
    # to these cards so an independent capsule theme stays readable.
    widget.setStyleSheet(f'''
        QLabel{{color:{ink};}}
        QLabel#Subtle,QLabel#RankMemory{{color:{muted};}}
        QToolButton{{color:{muted};}}
        QToolButton:hover{{color:{ink};}}
        QToolButton:checked{{color:{accent(colors['light'])};}}
    ''')


def sync_note_controls(button, note, colors):
    if not colors:
        return
    ink = colors['ink']
    if button.property('noteInk') == ink:
        return
    button.setProperty('noteInk', ink)
    button.setStyleSheet(f'QToolButton, QToolButton:checked, QToolButton:hover {{color:{ink};}}')
    note.setStyleSheet(f'color:{ink};')


class DashboardCard(QWidget):
    def __init__(self,window,tone,parent=None):
        super().__init__(parent)
        self.owner=window
        self.tone=tone

    def paint_surface(self,p):
        paint_capsule_card(p,QRectF(self.rect()),self.owner.colors,self.tone,self.owner.background)

    def paintEvent(self,event):
        if not self.owner.colors:return
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        self.paint_surface(p)


class MetricDisplay(DashboardCard):
    inset = 11
    load_height = 71

    def __init__(self, window):
        super().__init__(window,'load')
        self.rows = {}
        self.basic = ()
        self.extras = ()
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Preferred)

    def refresh(self, rows):
        self.rows = {key:(label,value,tip) for key,label,value,tip in rows}
        self.basic = tuple(k for k in ('cpu','gpu','memory','network') if k in self.rows)
        self.extras = tuple(k for k in self.rows if k not in self.basic)
        self.fit_height()
        self.setVisible(bool(rows))
        tips = [label+' · '+tip for _,label,_,tip in rows if tip]
        if 'cpu' in self.rows:
            tips.insert(0,'柱形按逻辑处理器顺序排列。核心较多时，相邻核心合并取平均值。')
        self.setToolTip('')
        self.setAccessibleName('，'.join(label+' '+value for _,label,value,_ in rows))
        self.update()

    def fit_height(self):
        self.load_columns = page_columns(self.owner)
        loads = int('cpu' in self.rows) + int('gpu' in self.rows)
        upper = self.load_height * math.ceil(loads / self.load_columns)
        height = 2*self.inset + upper + 25*('memory' in self.rows) + 34*('network' in self.rows)
        height += 25*math.ceil(len(self.extras)/self.load_columns)
        self.setMinimumHeight(height)

    def resizeEvent(self,event):
        if event.oldSize().width()!=event.size().width():self.fit_height()
        super().resizeEvent(event)

    def processors(self,p,area,values,history,now,inks,colors,track):
        box = QRectF(area)
        self.load_header(p,box,self.rows['cpu'][0],self.rows['cpu'][1],reading_ink(self.owner.service,'cpu',colors,inks['cpu']),colors)
        readings = series(history,'cpu')
        plot = box.adjusted(1,42,-1,-5)
        if not values:
            trend(p,plot.adjusted(2,0,-2,0),readings,now,inks['cpu'],100)
            return
        value_width=p.fontMetrics().horizontalAdvance(self.rows['cpu'][1])+9
        trend(p,QRectF(box.x()+value_width,box.y()+17,box.width()-value_width-2,19),readings,now,inks['cpu'],100)
        count = min(len(values),max(1,min(32,int(plot.width()//6))))
        step = plot.width()/count
        gap = min(3,step*.33)
        width = step-gap
        use_threshold = self.owner.service.cfg['resource_threshold']
        for i in range(count):
            first,last = i*len(values)//count,(i+1)*len(values)//count
            level = sum(values[first:last])/(last-first)
            x = plot.x()+i*step+gap/2
            radius = min(2.5,width/2)
            fill(p,QRectF(x,plot.top()+2,width,plot.height()-2),track,radius)
            if level <= 0:
                continue
            height = min(plot.height()-2,max(1.5,(plot.height()-2)*level/100))
            color = threshold(level,100,colors['light']) if use_threshold and level>=60 else inks['cpu']
            bar = QRectF(x,plot.bottom()-height,width,height)
            fill(p,bar,bar_brush(bar,color),min(radius,height/2))

    @staticmethod
    def load_header(p,box,label,value,ink,colors):
        text(p,QRectF(box.x(),box.y(),box.width(),15),label,colors['muted'],12,QFont.DemiBold)
        text(p,QRectF(box.x(),box.y()+13,box.width(),29),value,colors['muted'] if value=='—' else ink,23,QFont.DemiBold)

    def gpu(self,p,box,history,now,colors,inks):
        self.load_header(p,box,self.rows['gpu'][0],self.rows['gpu'][1],reading_ink(self.owner.service,'gpu',colors,inks['gpu']),colors)
        trend(p,box.adjusted(2,42,-2,-5),series(history,'gpu'),now,inks['gpu'],100)

    def paintEvent(self,event):
        if not self.owner.colors:
            return
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        self.paint_surface(p)
        p.translate(self.inset,self.inset)
        cfg = self.owner.colors
        service = self.owner.service
        inks = metric_colors(service,cfg['light'])
        track = QColor(cfg['ink'])
        track.setAlpha(26 if cfg['light'] else 39)
        w = self.width()-2*self.inset
        history = service.history or ()
        now = time.monotonic()
        y = 0
        if 'cpu' in self.rows or 'gpu' in self.rows:
            both = 'cpu' in self.rows and 'gpu' in self.rows
            paired = both and self.load_columns == 2
            cpu_width = max(0,w*.58-6) if paired else w
            if 'cpu' in self.rows:
                self.processors(p,QRectF(0,0,cpu_width,self.load_height),service.latest.get('cpu_cores') or (),history,now,inks,cfg,track)
            if 'gpu' in self.rows:
                x = cpu_width+12 if paired else 0
                top = self.load_height if both and not paired else 0
                if paired:
                    p.setPen(QPen(track,1))
                    p.drawLine(QPointF(x-6,3),QPointF(x-6,self.load_height-5))
                self.gpu(p,QRectF(x,top,w-x,self.load_height),history,now,cfg,inks)
            y = self.load_height * (2 if both and not paired else 1)
        if 'memory' in self.rows:
            record = service.latest.get('memory')
            label,value,_ = self.rows['memory']
            value_font=ui_font(12,QFont.DemiBold,True)
            split=max(0,w-QFontMetrics(value_font).horizontalAdvance(value)-5)
            text(p,QRectF(0,y,split,17),label,cfg['muted'],11)
            text(p,QRectF(split,y,w-split,17),value,reading_ink(service,'memory',cfg,cfg['ink']),12,QFont.DemiBold,Qt.AlignRight)
            gauge = QRectF(0,y+18,w,4)
            fill(p,gauge,track,2)
            if record and record[0]>0:
                fill(p,QRectF(gauge.x(),gauge.y(),gauge.width()*min(100,record[0])/100,4),QColor(inks['memory']),2)
            y += 25
        if 'network' in self.rows:
            font=ui_font(11,QFont.DemiBold,True)
            occupied=draw_network_pair(p,QRectF(0,y,w,32),service,cfg,font)
            for row,(index,color) in enumerate(((1,inks['network']),(0,inks['cpu']))):
                values=series(history,'network',index)
                if w-occupied>18:
                    trend(p,QRectF(occupied+8,y+16*row+3,w-occupied-8,11),values,now,color,max((v for _,v in values),default=1))
            y += 34
        cell_width = w/self.load_columns
        label_metrics=QFontMetrics(ui_font(10))
        offsets=[]
        for col in range(self.load_columns):
            rows=[self.rows[key] for key in self.extras[col::self.load_columns]]
            name_width=max((label_metrics.horizontalAdvance(label)+6 for label,_,_ in rows),default=0)
            value_width=max((label_metrics.horizontalAdvance(value)+5 for _,value,_ in rows),default=0)
            offsets.append(min(name_width,max(0,cell_width-5-value_width)))
        for i,key in enumerate(self.extras):
            x = (i%self.load_columns)*cell_width
            top = y+(i//self.load_columns)*25
            label,value,_ = self.rows[key]
            area = QRectF(x+1,top,cell_width-5,22)
            label_width=offsets[i%self.load_columns]
            text(p,QRectF(x+1,top,label_width,22),label_metrics.elidedText(label,Qt.ElideRight,max(0,int(label_width)-2)),cfg['muted'],10)
            text(p,area.adjusted(label_width,0,0,0),value,reading_ink(service,key,cfg,cfg['ink']),11,QFont.DemiBold)


class SensorColumns(DashboardCard):
    """Group sensor readings by hardware and share the capsule's column rule."""
    group_width = 36
    row_height = 21
    column_gap = 7
    inset = 9

    def __init__(self,window):
        super().__init__(window,'peach');self.groups=[];self.headings=[];self.cells=[]
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Preferred)
    def refresh(self,rows):
        self.groups=[]
        for prefix,title in (('cpu_','CPU'),('gpu_','GPU'),('','主机')):
            readings=[row for row in rows if row[0].startswith(prefix)] if prefix else [row for row in rows if not row[0].startswith(('cpu_','gpu_'))]
            if prefix:readings=[(key,label.removeprefix(title+' '),value,tip) for key,label,value,tip in readings]
            if readings:self.groups.append((title,readings))
        self.setVisible(bool(self.groups));self.fit_height();self.update()
        self.setAccessibleName('\n'.join(label+' · '+value+(' · '+tip if tip else '') for _,label,value,tip in rows));self.setToolTip('')
    def fit_height(self):
        self.headings = []
        self.cells = []
        labels = QFontMetrics(ui_font(11))
        latin = QFontMetrics(ui_font(11,numeric=True))
        values = QFontMetrics(ui_font(11,QFont.DemiBold))
        numbers = QFontMetrics(ui_font(11,QFont.DemiBold,True))
        gap = self.column_gap
        columns = page_columns(self.owner)
        available=self.width()-2*self.inset-(columns-1)*gap
        longest=max(((numbers if value.isascii() else values).horizontalAdvance(value) for _,items in self.groups for _,_,value,_ in items),default=0)
        inline_group=(available-self.group_width)/columns>=longest+2
        gutter=self.group_width if inline_group else 0
        span=max(1,(available-gutter)/columns)
        name_widths=[0]*columns
        value_widths=[0]*columns
        for _,items in self.groups:
            for i,(_,label,value,_) in enumerate(items):
                col=i%columns
                metrics=latin if label.isascii() else labels
                name_widths[col]=max(name_widths[col],metrics.horizontalAdvance(label))
                measure=numbers if value.isascii() else values
                value_widths[col]=max(value_widths[col],measure.horizontalAdvance(value))
        stacked_columns=[a+b+6>span for a,b in zip(name_widths,value_widths)]
        y = self.inset+20
        for title, readings in self.groups:
            self.headings.append((QRectF(self.inset,y,self.group_width-4 if inline_group else available,self.row_height), title))
            if not inline_group:y+=self.row_height
            for start in range(0,len(readings),columns):
                row = [(key,label,value) for key,label,value,_ in readings[start:start+columns]]
                for column,(key,label,value) in enumerate(row):
                    x = self.inset + gutter + column*(span+gap)
                    if stacked_columns[column]:
                        label_area = QRectF(x,y,span,14)
                        value_area = QRectF(x,y+14,span,16)
                    else:
                        split=name_widths[column]+5
                        label_area = QRectF(x,y,split-3,self.row_height)
                        value_area = QRectF(x+split,y,span-split,self.row_height)
                    self.cells.append((key,(latin if label.isascii() else labels).elidedText(label,Qt.ElideRight,int(label_area.width())),
                                       (numbers if value.isascii() else values).elidedText(value,Qt.ElideRight,int(value_area.width())),label_area,value_area))
                y += 32 if any(stacked_columns[:len(row)]) else self.row_height
            y += 3
        self.setMinimumHeight(y+self.inset-3 if self.groups else 1)
    def resizeEvent(self,event):
        if event.oldSize().width()!=event.size().width():self.fit_height()
        super().resizeEvent(event)
    def paintEvent(self,event):
        if not self.groups or not self.owner.colors:return
        p=QPainter(self);p.setRenderHints(QPainter.Antialiasing|QPainter.TextAntialiasing);c=self.owner.colors
        self.paint_surface(p)
        text(p,QRectF(self.inset,self.inset-1,self.width()-2*self.inset,18),'硬件读数',c['ink'],13,QFont.DemiBold)
        for area, title in self.headings:
            if area!=self.headings[0][0]:
                rule=QColor(c['muted']);rule.setAlpha(28)
                p.setPen(QPen(rule,1));p.drawLine(QPointF(self.inset,area.top()-2),QPointF(self.width()-self.inset,area.top()-2))
            text(p,area,title,c['ink'],11,QFont.DemiBold)
        for key, label, value, label_area, value_area in self.cells:
            text(p,label_area,label,c['muted'],11)
            ink = c['muted'] if value == '—' else reading_ink(self.owner.service,key,c,c['ink'],value)
            text(p,value_area,value,ink,11,QFont.DemiBold,Qt.AlignLeft)
