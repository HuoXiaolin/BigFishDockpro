"""Compact, theme-aware cost distribution and usage history from real aggregates."""
from math import ceil
from PyQt5.QtCore import QEvent,Qt,QRect,QRectF,QPointF,QSignalBlocker,QUrl
from PyQt5.QtGui import QColor,QFont,QFontMetrics,QPainter,QPen,QDesktopServices
from PyQt5.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QBoxLayout,QToolButton,QLabel,QSizePolicy,QToolTip
from ui_style import ModernComboBox
from capsule_visuals import text, bar_brush, ui_font
from resource_charts import sync_note_controls
from resource_options import page_columns
from resource_pages import CapsuleScrollArea,token_text,cost_text,cost_note,cost_label,reset_text
from resource_usage import HEATMAP_WEEKS,aggregate,heatmap_days
from resource_quota import amount_label, amount_text, codex_speed, provider_plan_name, quota_color, quota_display_rows, quota_window, remaining_percent, subscription_end_text, tray_metric_key, used_percent
from resource_status import today_ring_ink
from resource_provider_icons import paint_provider_mark
import reset_credits
import subscription_period
from card_design import blend,paint_capsule_card

COLORS=('#377be4','#08a58f','#e49132','#8864dc','#dc527c','#2a9fc8','#94ae4b')


CODEX_USAGE_URL = 'https://chatgpt.com/codex/settings/usage'


def codex_percentages(used):
    """One official account window, independent of the selected local date range."""
    if used is None or not 0 <= used <= 100:
        return '—', '—'
    # Round once so the displayed shares always add up to 100%.
    tenths = round(used * 10)
    return f'{tenths / 10:g}%', f'{(1000 - tenths) / 10:g}%'


class SubscriptionButton(QToolButton):
    def __init__(self, overview):
        super().__init__(overview)
        self.clicked.connect(lambda: subscription_period.edit_period(overview, self.provider))

    def refresh(self, provider):
        self.provider = provider
        self.value, source = subscription_period.reading(provider)
        self.label = '本期订阅到期 · 手动' if source == '手动' else '本期订阅到期'
        self.setAccessibleName(f'{self.label} {self.value}')
        editable = bool(subscription_period.account_key(provider))
        self.setEnabled(editable)
        self.setCursor(Qt.PointingHandCursor if editable else Qt.ArrowCursor)
        hint = '日期由账号提供。' if source == '账号' else ''
        self.setToolTip(hint + ('点击设置手动日期。' if editable else self.value))
        self.setVisible(bool(self.value))

    def row_height(self, width):
        font = QFont(self.font())
        font.setPixelSize(11)
        metrics = QFontMetrics(font)
        need = metrics.horizontalAdvance(self.label) + metrics.horizontalAdvance(self.value) + 22
        return 35 if width < need else 22

    def paintEvent(self, event):
        colors = self.parentWidget().view.owner.colors
        if not colors:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.isEnabled() and (self.underMouse() or self.hasFocus()):
            p.setBrush(QColor(colors['hover']))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(self.rect()), 5, 5)
        area = QRectF(self.rect()).adjusted(4, 0, -4, 0)
        narrow = self.height() > 22
        text(p, QRectF(area.x(), 0, area.width(), 17 if narrow else area.height()), self.label, colors['muted'], 11)
        value = QRectF(area.x(), self.height()-18, area.width(), 18) if narrow else area
        text(p, value, self.value, colors['ink'], 11, False, Qt.AlignLeft if narrow else Qt.AlignRight)


class ResetCreditButton(QToolButton):
    def __init__(self, overview):
        super().__init__(overview)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.subscription = SubscriptionButton(overview)
        self.clicked.connect(lambda: reset_credits.show_details(overview, self.provider))

    def refresh(self, provider, colors):
        self.provider = provider
        self.subscription.refresh(provider)
        self.setText('重置卡 ' + reset_credits.badge_text(provider))
        summary = reset_credits.summary(provider)
        self.setAccessibleName(f"{provider['name']} {summary}，查看重置卡详情")
        self.setToolTip(summary + '\n' + (reset_credits.expiry_note(provider) or '查看重置卡详情'))
        if colors:
            self.setIcon(reset_credits.card_icon(colors['muted']))
        self.show()

    def row_height(self, width):
        font = self.font()
        font.setPixelSize(11)
        fits = QFontMetrics(font).horizontalAdvance(self.text()) <= width - 45
        return 25 if fits else 39

    def paintEvent(self, event):
        colors = self.parentWidget().view.owner.colors
        if not colors:
            return
        p = QPainter(self)
        p.setFont(self.font())
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        if self.underMouse() or self.isDown() or self.hasFocus():
            p.setBrush(QColor(colors['hover']))
            p.setPen(QPen(QColor(colors['muted']), 1) if self.hasFocus() else Qt.NoPen)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 5, 5)
        center = 11 if self.height() > 25 else self.height() // 2
        width = max(0, self.width() - 45)
        if self.height() > 25:
            label, separator, expiry = self.text().partition(' · ')
            if not separator:
                label, _, expiry = self.text().partition(' ')
            self.icon().paint(p, QRect(4, 3, 16, 16))
            text(p, QRectF(25, 1, width, 18), label, colors['ink'], 11)
            text(p, QRectF(25, 19, self.width() - 30, 17), expiry, colors['muted'], 11)
        else:
            self.icon().paint(p, QRect(4, center - 8, 16, 16))
            text(p, QRectF(25, 0, width, self.height()), self.text(), colors['ink'], 11)
        x = self.width() - 12
        p.setPen(QPen(QColor(colors['muted']), 1.35, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(x - 2, center - 3), QPointF(x + 1, center))
        p.drawLine(QPointF(x + 1, center), QPointF(x - 2, center + 3))


class QuotaOverview(QWidget):
    """The same quota cards fit the capsule, desktop card and tray popup."""

    inset = 12
    header_height = 32
    metric_gap = 16
    card_gap = 6

    def __init__(self, view):
        super().__init__()
        self.view = view
        self.rows = []
        self.cards = []
        self.reset_buttons = []

    def refresh(self, rows):
        self.rows = rows
        credits = [row for row in rows if reset_credits.applicable(row)]
        while len(self.reset_buttons) > len(credits):
            button = self.reset_buttons.pop()
            button.subscription.hide()
            button.subscription.deleteLater()
            button.hide()
            button.deleteLater()
        while len(self.reset_buttons) < len(credits):
            self.reset_buttons.append(ResetCreditButton(self))
        for button, row in zip(self.reset_buttons, credits):
            button.refresh(row, self.view.owner.colors)
        details=[f"{row['name']} 本期订阅到期 {value}" for row in rows if (value:=subscription_end_text(row))]
        for row in rows:
            if row['id'] != 'Codex':
                continue
            title = 'Codex 账号总用量' + ('（上次读数）' if row.get('stale') else '')
            for metric in row.get('quotas', []):
                if amount_text(metric) is None:
                    used, left = codex_percentages(used_percent(metric))
                    label = metric['label'].replace(' · 已用', '')
                    details.append(f"{title}，{label}已用 {used}，剩余 {left}，{reset_text(metric.get('reset'))}")
        self.setAccessibleName('\n'.join(details))
        self.fit_rows()
        self.update()

    def fit_rows(self):
        self.cards = []
        y = 0
        buttons = iter(self.reset_buttons)
        columns = page_columns(self.view.owner)
        for row in self.rows:
            quotas = row.get('quotas', [])
            card_columns = min(columns, max(1, len(quotas)))
            account = row['id'] == 'Codex'
            usable = self.width() - 2 * self.inset
            if account and usable < 2 * 168 + self.metric_gap:
                card_columns = 1
            cell_width = (usable - self.metric_gap * (card_columns - 1)) / card_columns
            metric_height = 64 if cell_width < (248 if account else 168) else 48
            if quotas and all(amount_text(q) is not None for q in quotas):
                font=QFont(self.font());font.setPixelSize(16);font.setWeight(QFont.DemiBold)
                values=QFontMetrics(font)
                font.setPixelSize(11);font.setWeight(QFont.Normal)
                labels=QFontMetrics(font)
                needed=max(82, max(max(values.horizontalAdvance(amount_text(q)),labels.horizontalAdvance(amount_label(q)))+4 for q in quotas))
                card_columns=max(1,min(3,len(quotas),(usable+self.metric_gap)//(needed+self.metric_gap)))
                metric_height=31 if card_columns==1 and usable>=164 else 45
                if any(q.get('reset') for q in quotas):metric_height+=16
            metric_rows = (len(quotas) + card_columns - 1) // card_columns
            body_height = metric_rows * metric_height if quotas else 28
            footer_y = y + self.header_height + body_height
            button = next(buttons) if reset_credits.applicable(row) else None
            height = self.header_height + body_height + 2
            if button:
                button_width = max(0, self.width() - 2 * self.inset + 8)
                button_height = button.row_height(button_width)
                button.setGeometry(self.inset - 4, footer_y + 2, button_width, button_height)
                height += button_height + 3
                if button.subscription.value:
                    sub_height = button.subscription.row_height(button_width)
                    button.subscription.setGeometry(self.inset-4, footer_y+2+button_height, button_width, sub_height)
                    height += sub_height
            self.cards.append((row, QRectF(0, y, self.width(), height), card_columns, metric_height, footer_y if button else None))
            y += height + self.card_gap
        self.setFixedHeight(y - self.card_gap if self.cards else 38)

    def resizeEvent(self, event):
        self.fit_rows()
        super().resizeEvent(event)

    def paintEvent(self, event):
        colors = self.view.owner.colors
        if not colors:
            return
        p = QPainter(self)
        p.setFont(QFont('Microsoft YaHei UI'))
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        if not self.cards:
            bridge = self.view.owner.service.deck
            text(p, QRectF(10, 4, self.width() - 20, 30), bridge.ai_status if bridge else '等待 AI 额度', colors['muted'])
            return
        for row, rect, columns, metric_height, footer_y in self.cards:
            self.paint_card(p, colors, row, rect, columns, metric_height, footer_y)

    def paint_card(self, p, colors, row, rect, columns, metric_height, footer_y):
        quotas = row.get('quotas', [])
        amounts=bool(quotas) and all(amount_text(q) is not None for q in quotas)
        surface(p, rect, self.view.owner, 'mint' if amounts else 'lavender')
        left = self.inset
        right = rect.width() - left
        width = max(0, right - left)
        plan = provider_plan_name(row)
        if row.get('stale'):
            plan = f'{plan} · 上次读数' if plan else '上次读数'
        elif row.get('balanceStatus'):
            plan = f'{plan} · {row["balanceStatus"]}' if plan else row['balanceStatus']
        elif not plan and quotas:
            plan = row.get('status') or ''
        mark=QRectF(left,rect.top()+9,16,16)
        p.save();paint_provider_mark(p,mark,row,colors['ink']);p.restore()
        title_left=mark.right()+7
        plan_font=QFont(p.font());plan_font.setPixelSize(10)
        plan_width=min(width*.44,QFontMetrics(plan_font).horizontalAdvance(plan)+14) if plan else 0
        title = row['name'] + (' · 账号总用量' if row['id'] == 'Codex' else '')
        text(p, QRectF(title_left, rect.top()+5, max(0,right-title_left-plan_width-4), 23), title, colors['ink'], 13, True)
        if plan:
            tag=QRectF(right-plan_width,rect.top()+8,plan_width,18)
            tone=QColor(colors['muted']);tone.setAlpha(25 if colors['light'] else 47)
            p.setBrush(tone);p.setPen(Qt.NoPen);p.drawRoundedRect(tag,5,5)
            text(p,tag.adjusted(3,0,-3,0),plan,colors['muted'],10,False,Qt.AlignHCenter)

        top = rect.top() + self.header_height
        if not quotas:
            status = row.get('status') or '等待读取额度'
            text(p, QRectF(left, top, width, 22), '暂无额度数据' if status == '已连接' else status, colors['muted'])
        gap = self.metric_gap
        cell_width = (width - gap * (columns - 1)) / columns
        for index, metric in enumerate(quotas):
            x = left + (index % columns) * (cell_width + gap)
            y = top + (index // columns) * metric_height
            if amounts:
                inline=columns==1 and width>=164
                if columns>1 and index%columns:
                    rule=QColor(colors['muted']);rule.setAlpha(50)
                    p.setPen(QPen(rule,1));p.drawLine(QPointF(x-gap/2,y+4),QPointF(x-gap/2,y+metric_height-7))
                reset=reset_text(metric.get('reset'))
                if inline:
                    value_box=QRectF(x+cell_width*.42,y,cell_width*.58,26)
                    label_box=QRectF(x,y,cell_width*.42-3,26)
                else:
                    value_box=QRectF(x,y+15,cell_width,24)
                    label_box=QRectF(x,y,cell_width,16)
                text(p,label_box,amount_label(metric),colors['muted'],11)
                text(p,value_box,amount_text(metric),colors['muted' if row.get('stale') else 'ink'],16,True,
                     Qt.AlignRight if inline else Qt.AlignLeft)
                if reset:text(p,QRectF(x,value_box.bottom(),cell_width,16),reset,colors['muted'],10)
            else:
                daily=row.get('_quota_today',{}).get((tray_metric_key(metric),quota_window(metric)))
                self.paint_metric(p, colors, metric, x, y, cell_width, metric_height == 64,
                                  account=row['id'] == 'Codex', stale=bool(row.get('stale')), daily=daily)

        if footer_y is not None:
            line = QColor(colors['ink'])
            line.setAlpha(28)
            p.setPen(QPen(line, 1))
            p.drawLine(QPointF(left, footer_y), QPointF(right, footer_y))

    @staticmethod
    def paint_metric(p, colors, metric, x, y, width, narrow, *, account=False, stale=False, daily=None):
        money = amount_text(metric)
        value_y = y + 16 if narrow else y
        if money is not None:
            label_width = width if narrow else width * .47
            label_height = 16 if narrow else 28
            text(p, QRectF(x, y, label_width, label_height), amount_label(metric), colors['muted'], 12)
            value_left = x if narrow else x + label_width
            text(p, QRectF(value_left, value_y, x + width - value_left, 28),
                 money, colors['muted' if stale else 'ink'], 18, True, Qt.AlignRight)
            if reset := reset_text(metric.get('reset')):
                text(p, QRectF(x, value_y + 31, width, 16), reset, colors['muted'])
            return

        label = metric['label'].replace(' · 已用', '')
        percent = used_percent(metric)
        if account:
            used, value = codex_percentages(percent)
            remaining = remaining_percent(percent) if percent is not None and 0 <= percent <= 100 else None
        else:
            remaining = remaining_percent(percent)
            value = '—' if remaining is None else f'{remaining:.0f}%'
        ink = colors['muted'] if stale else quota_color(remaining, colors['light'])
        size = 16 if account and width < 168 else 20
        value_width = QFontMetrics(ui_font(size, QFont.DemiBold, True)).horizontalAdvance(value) + 3
        value_x = x + width - value_width
        label_width = width if narrow else max(0, width - value_width - 40)
        if account:
            # Keep both shares together when the window label wraps to its own line.
            used_width = min(80, max(0, value_x - x - 38))
            used_x = x if narrow else value_x - 46 - used_width
            if not narrow:
                label_width = max(0, used_x - x - 4)
            text(p, QRectF(used_x, value_y, used_width, 23), f'已用 {used}',
                 colors['muted'] if stale else colors['ink'], 12, False, Qt.AlignLeft if narrow else Qt.AlignRight)
        text(p, QRectF(x, y, label_width, 16 if narrow else 23), label, colors['ink'], 12, True)
        text(p, QRectF(value_x - 32, value_y, 26, 23), '剩余', colors['muted'])
        text(p, QRectF(value_x, value_y - 2, value_width, 25), value, ink, size, True, Qt.AlignRight)

        track = QRectF(x, value_y + 25, width, 4)
        track_color = QColor(colors['ink'])
        track_color.setAlpha(30 if colors['light'] else 45)
        p.setPen(Qt.NoPen)
        p.setBrush(track_color)
        p.drawRoundedRect(track, 2, 2)
        if daily and daily.in_window and remaining is not None:
            part=QRectF(track.x()+width*remaining/100,track.y(),width*daily.in_window/100,track.height())
            p.setBrush(QColor(today_ring_ink(not colors['light'])))
            p.drawRoundedRect(part,2,2)
        if remaining:
            track.setWidth(width * remaining / 100)
            p.setBrush(QColor(ink))
            p.drawRoundedRect(track, 2, 2)
        text(p, QRectF(x, value_y + 31, width, 16),
             reset_text(metric.get('reset')) or '未提供恢复时间', colors['muted'])


def number(value):return '—' if value is None else token_text(value)


def surface(p,rect,owner,tone,*,base=None):
    colors=owner.colors
    if hasattr(owner,'background'):
        paint_capsule_card(p,rect,colors,tone,owner.background,base=base)
        return
    color=QColor(colors['field']);color.setAlpha(170 if colors['light'] else 155)
    p.setBrush(color);p.setPen(Qt.NoPen);p.drawRoundedRect(rect,9,9)


class UsageSummary(QWidget):
    def __init__(self,view):
        super().__init__();self.view=view
        self.fit_rows()

    def fit_rows(self):
        self.columns=2 if self.width()>=284 else 1
        self.row_height=36 if self.columns==1 else 54
        self.setFixedHeight(4*self.row_height//self.columns + (26 if getattr(self.view,'speed_text','') else 0))

    def resizeEvent(self,event):
        self.fit_rows()
        super().resizeEvent(event)

    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHints(QPainter.Antialiasing|QPainter.TextAntialiasing);c=self.view.owner.colors
        if not c:return
        p.setFont(QFont('Microsoft YaHei UI'))
        surface(p,QRectF(self.rect()),self.view.owner,'sky');data=self.view.data;total=data['total'];w=self.width()/self.columns
        local = len(data['groups']) == 1 and data['groups'][0]['id'] == 'Codex'
        fields=[('本机 Token · ' + self.view.period_selector.currentText() if local else 'Token',number(total['tokens']),f"输入 {number(total['input'])} · 输出 {number(total['output'])}"),
                ('调用记录',number(total['records']),'仅本机 Codex 会话' if local else '按来源计量记录'),
                (('本机' if local else '')+cost_label(total),cost_text(total),cost_note(total)),
                ('缓存命中',f"{total['cacheRate']:.0f}%" if total['cacheRate'] is not None else '—','占输入 Token')]
        if not data['available']:
            label = '本机 Token' if local else 'Token'
            note = self.view.local_status or '暂无用量记录'
            fields = [(label, '—', note), *[(key, '—', '') for key, _, _ in fields[1:]]]
        if self.view.local_status:
            label,value,_ = fields[1]
            fields[1] = (label,value,self.view.last_scan)
            if data['available']:
                label,value,_ = fields[0]
                fields[0] = (label,value,'仅统计可读记录')
        values=(('#104bad','#5436a3','#006353','#12556d') if c['light']
                else ('#80d9ff','#e0c2ff','#64f2cc','#88eafa'))
        for i,(label,value,note) in enumerate(fields):
            x=(i%self.columns)*w+10;y=(i//self.columns)*self.row_height
            ink=values[i] if data['available'] else c['muted']
            value=value if data['available'] else '—'
            rule=QColor(c['muted']);rule.setAlpha(35)
            p.setPen(QPen(rule,1))
            if y:p.drawLine(QPointF(x,y),QPointF(x+w-20,y))
            if i%self.columns:p.drawLine(QPointF(x-10,y+7),QPointF(x-10,y+self.row_height-7))
            if self.columns==1:
                text(p,QRectF(x,y+2,w/2-12,18),label,c['muted'],10)
                text(p,QRectF(w/2,y+3,w/2-10,22),value,ink,16,True,Qt.AlignRight)
                text(p,QRectF(x,y+19,w-20,15),note,c['muted'],9)
                continue
            text(p,QRectF(x,y+3,w-19,14),label,c['muted'],10)
            text(p,QRectF(x,y+16,w-19,22),value,ink,16,True)
            text(p,QRectF(x,y+37,w-19,14),note,c['muted'],9)

        if self.view.speed_text:
            y=self.height()-26
            p.setPen(QPen(rule,1))
            p.drawLine(QPointF(10,y),QPointF(self.width()-10,y))
            label='Codex 上轮平均输出' if self.width()>=240 else '上轮均速'
            text(p,QRectF(10,y,self.width()-124,25),label,c['muted'],10)
            text(p,QRectF(self.width()-114,y,104,25),self.view.speed_text,values[3],11,True,Qt.AlignRight)


class UsageCharts(QWidget):
    def __init__(self,view):
        super().__init__();self.view=view;self.bars=[];self.hover=-1;self.setMouseTracking(True)
        self.fit_charts()

    def fit_charts(self):
        self.columns=page_columns(self.view.owner)
        self.setFixedHeight(262 if self.columns==1 else 128)

    def resizeEvent(self,event):
        self.fit_charts()
        super().resizeEvent(event)
    def mouseMoveEvent(self,event):
        found=next((i for i,(rect,_,_) in enumerate(self.bars) if rect.adjusted(-2,-100,2,25).contains(event.pos())),-1)
        if found!=self.hover:self.hover=found;self.update()
    def leaveEvent(self,event):self.hover=-1;self.update();super().leaveEvent(event)
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHints(QPainter.Antialiasing|QPainter.TextAntialiasing);c=self.view.owner.colors
        if not c:return
        surface(p,QRectF(self.rect()),self.view.owner,'mint');data=self.view.data;total=data['total'];metric=self.view.metric
        text(p,QRectF(12,7,140,18),'已计价费用分布' if total.get('unpriced') else '费用分布',c['ink'],10,True)
        narrow=self.columns==1;shift=(self.width()-126)/2 if narrow else 0;offset=134 if narrow else 0
        ring=QRectF(28+shift,31,70,70);p.setBrush(Qt.NoBrush);p.setPen(QPen(QColor(c['hover']),9));p.drawEllipse(ring)
        groups=[(i,g) for i,g in enumerate(data['groups']) if (g['summary']['cost'] or 0)>0]
        cost=sum(g['summary']['cost'] for _,g in groups);angle=90*16
        for i,group in groups:
            span=round(group['summary']['cost']/cost*360*16);p.setPen(QPen(QColor(COLORS[i%len(COLORS)]),9,Qt.SolidLine,Qt.FlatCap));p.drawArc(ring,angle,-max(0,span-24));angle-=span
        value=cost_text(total,currency=False) if data['available'] else '—'
        text(p,QRectF(30+shift,49,66,23),value,c['ink'],12 if len(value)<8 else 10,True,Qt.AlignCenter)
        if value not in ('未定价','—'):
            text(p,QRectF(30+shift,71,66,16),'USD',c['muted'],10,False,Qt.AlignCenter)
        label=groups[0][1]['name'] if len(groups)==1 else f'{len(groups)} 个来源' if groups else '暂无费用记录'
        text(p,QRectF(10+shift,108,110,17),label,c['muted'],9,False,Qt.AlignCenter)
        x=44. if narrow else 164.;w=max(40,self.width()-x-16);plot=QRectF(x,34+offset,w,62);series=data['series'];max_value=max((s.get(metric) or 0 for _,s in series),default=0)
        ceiling=(max_value or 1) if metric=='cost' else max(1,max_value)
        grid=QColor(c['muted']);grid.setAlpha(34)
        title_x=12 if narrow else 132
        text(p,QRectF(title_x,7+offset,self.width()-title_x-12,18),{'cost':'费用趋势 · USD','tokens':'Token 趋势','records':'调用记录趋势'}[metric],c['ink'],10,True)
        for ratio in (0,.5,1):
            y=plot.bottom()-plot.height()*ratio;p.setPen(QPen(grid,.8));p.drawLine(QPointF(plot.x(),y),QPointF(plot.right(),y))
            value=ceiling*ratio
            label=cost_text({'cost':value},currency=False).rstrip('0').rstrip('.') if metric=='cost' and value else token_text(round(value))
            text(p,QRectF(x-45,y-7,39,15),label,c['muted'],10,False,Qt.AlignRight)
        self.bars=[]
        if series and data['available']:
            step=w/len(series);bar_width=min(16,step*.72);p.setPen(Qt.NoPen)
            for i,(day,summary) in enumerate(series):
                v=summary.get(metric);height=0 if v is None else plot.height()*v/ceiling
                box=QRectF(x+i*step+(step-bar_width)/2,plot.bottom()-max(1,height),bar_width,max(1,height));self.bars.append((box,day,v))
                if height>0:
                    radius=min(3,height/2,bar_width/2)
                    p.setBrush(bar_brush(box,COLORS[1] if i==self.hover else COLORS[0]))
                    p.drawRoundedRect(box,radius,radius)
            for index,align in ((0,Qt.AlignLeft),(len(series)-1,Qt.AlignRight)):
                date=series[index][0];label=date[11:]+':00' if len(date)>10 else date[5:]
                text(p,QRectF(x,99+offset,w,14),label,c['muted'],10,False,align)
        else:text(p,plot,'暂无用量记录',c['muted'],11,False,Qt.AlignCenter)
        if 0<=self.hover<len(self.bars):
            _,day,value=self.bars[self.hover]
            amount=cost_text(series[self.hover][1],currency=False) if metric=='cost' else number(value)
            if not series[self.hover][1]:amount='—'
            label=day.replace('T',' ')+(':00' if 'T' in day else '')+'  '+amount
            text(p,QRectF(x,113+offset,w,14),label,c['ink'],9,False,Qt.AlignRight)


class UsageProviders(QWidget):
    def __init__(self,view):super().__init__();self.view=view;self.setCursor(Qt.PointingHandCursor)
    def refresh(self):self.setFixedHeight(max(34,len(self.view.data['groups'])*42));self.update()
    def mouseReleaseEvent(self,event):
        groups=self.view.data['groups'];index=event.y()//42
        if event.button()==Qt.LeftButton and 0<=index<len(groups):self.view.show_details(groups[index]['id'])
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHints(QPainter.Antialiasing|QPainter.TextAntialiasing);c=self.view.owner.colors
        if not c:return
        groups=self.view.data['groups'];total=sum(g['summary']['cost'] or 0 for g in groups)
        for i,g in enumerate(groups):
            y=i*42;s=g['summary'];p.setPen(Qt.NoPen);p.setBrush(QColor(COLORS[i%len(COLORS)]));p.drawRoundedRect(QRectF(8,y+8,6,6),2,2)
            cost_x=max(90,self.width()*.52)
            name = g['name'] + (' · 本机' if g['id']=='Codex' else '')
            text(p,QRectF(22,y,cost_x-27,22),name,c['ink'],11,True)
            text(p,QRectF(cost_x,y,self.width()-cost_x-10,22),cost_text(s) if g['available'] else '—',c['ink'],11,True,Qt.AlignRight)
            meta=f"{number(s['records'])} 条记录 · {number(s['tokens'])} Token" if g['available'] else '来源未提供用量记录'
            if g['available'] and (note:=cost_note(s)):meta+=' · '+note
            text(p,QRectF(22,y+21,self.width()-32,16),meta,c['muted'],9)
            if total and s['cost']:
                p.setPen(Qt.NoPen);p.setBrush(QColor(COLORS[i%len(COLORS)]));p.drawRoundedRect(QRectF(22,y+39,(self.width()-32)*s['cost']/total,2),1,1)


class UsageHeatmap(QWidget):
    WEEKDAYS = ('周一', '周二', '周三', '周四', '周五', '周六', '周日')
    GRID_LEFT = 32
    GRID_TOP = 46

    def __init__(self, view):
        super().__init__()
        self.view = view
        self.days = []
        self.data_key = None
        self.hover = -1
        self.setAccessibleName('用量热力图')
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setMouseTracking(True)
        self.setFixedHeight(142)

    def refresh(self, providers, provider, today):
        key = (id(providers), provider, today)
        if key != self.data_key:
            self.days = heatmap_days(providers, provider, today)
            self.data_key = key
        self.update()

    def pitch(self):
        return min(18, max(1, (self.width()-self.GRID_LEFT-10)/HEATMAP_WEEKS))

    def resizeEvent(self, event):
        self.setFixedHeight(ceil(self.GRID_TOP + 7*self.pitch() + 25))
        super().resizeEvent(event)

    def hit_rect(self, index):
        pitch = self.pitch()
        week, weekday = divmod(index, 7)
        return QRectF(self.GRID_LEFT+week*pitch, self.GRID_TOP+weekday*pitch, pitch, pitch)

    def cell_at(self, pos):
        x, y = pos.x()-self.GRID_LEFT, pos.y()-self.GRID_TOP
        pitch = self.pitch()
        if 0 <= x < HEATMAP_WEEKS*pitch and 0 <= y < 7*pitch:
            index = 7*int(x/pitch)+int(y/pitch)
            if index < len(self.days):
                return index
        return -1

    def mouseMoveEvent(self, event):
        index = self.cell_at(event.pos())
        if index != self.hover:
            self.hover = index
            self.update()

    def leaveEvent(self, event):
        self.hover = -1
        self.update()
        super().leaveEvent(event)

    def day_details(self, index):
        day, summary = self.days[index]
        heading = f'{day:%Y-%m-%d}  {self.WEEKDAYS[day.weekday()]}'
        if summary is None:
            return heading + '\n暂无当日用量明细'
        records, tokens = (f'{summary[key]:,}' if summary[key] is not None else '—' for key in ('records','tokens'))
        price = cost_text(summary)
        note = cost_note(summary)
        details = f'{heading}\n调用记录 {records}\nToken {tokens}\n参考费用 {price}'
        return details + (f'\n{note}' if note else '')

    def event(self, event):
        if event.type() == QEvent.ToolTip:
            index = self.cell_at(event.pos())
            if index >= 0:
                QToolTip.showText(event.globalPos(), self.day_details(index), self, self.hit_rect(index).toAlignedRect())
            else:
                QToolTip.hideText()
                event.ignore()
            return True
        return super().event(event)

    def paintEvent(self, event):
        c = self.view.owner.colors
        if not c:
            return
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        surface(p, QRectF(self.rect()), self.view.owner, 'mint')
        text(p, QRectF(12, 7, 70, 18), '用量热力图', c['ink'], 10, True)

        neutral = blend(QColor(c['field']), QColor(c['ink']), .12)
        ramp = [blend(neutral, QColor(COLORS[0]), amount) for amount in (0, .28, .50, .74, 1)]
        step = 8 if self.width() < 180 else 11
        legend = self.width()-4*step-47
        text(p, QRectF(legend, 7, 12, 18), '少', c['muted'], 9)
        for index, color in enumerate(ramp):
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawRoundedRect(QRectF(legend+14+index*step, 12, step-2, 8), 2, 2)
        text(p, QRectF(self.width()-23, 7, 13, 18), '多', c['muted'], 9)

        pitch = self.pitch()
        for row in ((0, 6) if pitch < 6 else (0, 2, 4, 6)):
            y = self.GRID_TOP+(row+.5)*pitch
            text(p, QRectF(10, y-7, 21, 14), self.WEEKDAYS[row], c['muted'], 9)
        month = None
        label_right = 0
        for offset in range(0, len(self.days), 7):
            day = self.days[min(offset+6, len(self.days)-1)][0]
            if day.month != month:
                left = min(self.hit_rect(offset).x(), self.width()-31)
                label_width = 20 if day.month >= 10 else 16
                if left >= label_right:
                    text(p, QRectF(left, 28, label_width, 15), f'{day.month}月', c['muted'], 9)
                    label_right = left+label_width+2
                month = day.month

        metric = self.view.metric
        values = [summary.get(metric) if summary is not None else None for _, summary in self.days]
        maximum = max((amount or 0 for amount in values), default=0)
        border = QPen(blend(QColor(c['field']), QColor(c['ink']), .19), .7)
        hovered = QPen(QColor(c['ink']), 1)
        gap = min(3, pitch*.22)
        for index, amount in enumerate(values):
            rect = self.hit_rect(index).adjusted(gap/2, gap/2, -gap/2, -gap/2)
            level = min(4, ceil(4*amount/maximum)) if amount is not None and amount > 0 and maximum else 0
            p.setBrush(Qt.NoBrush if amount is None else ramp[level])
            p.setPen(hovered if index == self.hover else border if amount is None else Qt.NoPen)
            p.drawRoundedRect(rect, min(2.5, rect.width()*.26), min(2.5, rect.height()*.26))
        label = {'tokens': 'Token', 'cost': '费用（USD）', 'records': '调用记录'}[metric]
        caption = f'近 {HEATMAP_WEEKS} 周 · {label}' if any(value is not None for value in values) else '暂无按日用量记录'
        text(p, QRectF(12, self.height()-21, self.width()-24, 14), caption, c['muted'], 9)


class StatisticsView(QWidget):
    def __init__(self,owner, *, notes_in_content=False):
        super().__init__();self.owner=owner;self.period='today';self.metric='cost';self.signature=None;self.data=aggregate([])
        self.quota_focus = None
        lay=QVBoxLayout(self);lay.setContentsMargins(4,0,4,0);lay.setSpacing(5)
        filter_bar = QWidget()
        filter_bar.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.filter_box = QBoxLayout(QBoxLayout.LeftToRight, filter_bar)
        self.filter_box.setContentsMargins(0, 0, 0, 0)
        self.filter_box.setSpacing(4)
        lay.addWidget(filter_bar)
        self.range_tabs = QWidget()
        filters = QHBoxLayout(self.range_tabs)
        filters.setContentsMargins(0, 0, 0, 0)
        filters.setSpacing(1)
        self.ranges = {}
        field_style = 'QComboBox{min-height:0;padding:1px 28px 1px 5px;font-size:10px;border:0}'
        self.period_selector = ModernComboBox()
        self.period_selector.setAccessibleName('用量时间范围')
        self.period_selector.setFixedSize(76, 24)
        self.period_selector.setStyleSheet(field_style)
        self.period_selector.setProperty('glassField', True)
        for key,label in [('today','今天'),('yesterday','昨天'),('week','7 天'),('month','30 天'),('all','全部')]:
            b=QToolButton();b.setText(label);b.setCheckable(True);b.clicked.connect(lambda checked=False,key=key:self.set_period(key));self.ranges[key]=b;filters.addWidget(b)
            self.period_selector.addItem(label, key)
        self.period_selector.currentIndexChanged.connect(lambda: self.set_period(self.period_selector.currentData()))
        filters.addStretch()
        self.filter_box.addWidget(self.range_tabs, 1)
        self.filter_box.addWidget(self.period_selector)
        self.filter_box.addStretch(1)
        tool_row = QWidget()
        tools = QHBoxLayout(tool_row)
        tools.setContentsMargins(0, 0, 0, 0)
        tools.setSpacing(4)
        tools.addStretch()
        self.filter_box.addWidget(tool_row)
        self.provider=ModernComboBox();self.provider.setMinimumWidth(70);self.provider.setMaximumWidth(124);self.provider.setFixedHeight(24);self.provider.setStyleSheet(field_style)
        self.provider.setProperty('glassField',True)
        self.provider.setAccessibleName('额度服务商')
        self.provider.addItem('全部工具','');self.provider.currentIndexChanged.connect(self.recalculate);tools.addWidget(self.provider)
        self.official = QToolButton()
        self.official.setAccessibleName('打开 Codex 官方用量页')
        self.official.setToolTip('在浏览器中查看 Codex 官方用量，请确认登录的是同一账号。')
        self.official.setCursor(Qt.PointingHandCursor)
        self.official.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(CODEX_USAGE_URL)))
        tools.addWidget(self.official)
        refresh=QToolButton();refresh.setText('刷新');refresh.clicked.connect(self.refresh_request);tools.addWidget(refresh)
        scroll=self.scroll=CapsuleScrollArea()
        body=QWidget();scroll.setWidget(body);stack=QVBoxLayout(body);stack.setContentsMargins(0,0,3,0);stack.setSpacing(6);lay.addWidget(scroll,1)
        self.quotas=QuotaOverview(self);stack.addWidget(self.quotas)
        self.summary=UsageSummary(self);stack.addWidget(self.summary)
        self.mode_box = QBoxLayout(QBoxLayout.LeftToRight)
        self.mode_box.setSpacing(3)
        self.trend_title = QLabel('用量趋势')
        self.trend_title.setObjectName('RankTitle')
        self.mode_box.addWidget(self.trend_title, 1)
        mode_row = QWidget()
        modes = QHBoxLayout(mode_row)
        modes.setContentsMargins(0, 0, 0, 0)
        modes.setSpacing(3)
        self.modes = {}
        for key,label in [('tokens','Token'),('cost','费用'),('records','记录')]:
            b=QToolButton();b.setText(label);b.setCheckable(True);b.clicked.connect(lambda checked=False,key=key:self.set_metric(key));modes.addWidget(b);self.modes[key]=b
            b.setStyleSheet('padding:3px 5px;')
        self.mode_box.addWidget(mode_row)
        detail=self.detail_button=QToolButton();detail.setText('模型明细');detail.clicked.connect(self.show_details)
        self.mode_box.addWidget(detail, 0, Qt.AlignRight)
        stack.addLayout(self.mode_box)
        self.charts=UsageCharts(self);stack.addWidget(self.charts);self.providers=UsageProviders(self);stack.addWidget(self.providers)
        self.heatmap = UsageHeatmap(self);stack.addWidget(self.heatmap)
        self.note=QLabel();self.note.setWordWrap(True);self.note.setObjectName('Subtle');self.note.hide()
        self.notes_button=QToolButton();self.notes_button.setText('备注');self.notes_button.setCheckable(True);self.notes_button.toggled.connect(self.note.setVisible)
        if notes_in_content:
            stack.addWidget(self.notes_button, 0, Qt.AlignLeft)
            stack.addWidget(self.note)
        else:
            lay.addWidget(self.note)
            lay.addWidget(self.notes_button, 0, Qt.AlignLeft)
        stack.addStretch(1)
        self.recalculate()
    def layout_controls(self):
        show_official = not self.official.isHidden()
        small = self.width() < (500 if show_official and not self.provider.isHidden() else 420)
        narrow = self.width() < 220
        self.range_tabs.setVisible(not small)
        self.period_selector.setVisible(small)
        stacked_filters = (narrow and show_official) or (
            not self.provider.isHidden() and self.width() < (310 if show_official else 220))
        self.filter_box.setDirection(QBoxLayout.TopToBottom if stacked_filters else QBoxLayout.LeftToRight)
        self.mode_box.setDirection(QBoxLayout.TopToBottom if narrow else QBoxLayout.LeftToRight)
        self.trend_title.setVisible(not small)
        self.detail_button.setText('明细' if small else '模型明细')

    def resizeEvent(self,event):
        self.layout_controls()
        super().resizeEvent(event)
    def showEvent(self,event):
        super().showEvent(event)
        self.request_usage()
    def request_usage(self):
        request=getattr(self.owner.service.deck,'request_usage',None)
        if request:
            request(self.period=='all')
    def set_period(self,key):
        self.period=key
        if key=='all' and self.owner.service.deck:self.owner.service.deck.request_history()
        if self.isVisible():self.request_usage()
        self.recalculate()
    def set_metric(self,key):self.metric=key;self.recalculate()
    def refresh_request(self):
        if self.owner.service.deck:self.owner.service.deck.refresh()
        self.request_usage()
    def show_details(self,provider=None):
        self.owner.ai_view.show_details(provider if isinstance(provider,str) else self.provider.currentData() or '',self.period)
    def focus_quota(self, focus):
        self.quota_focus = focus
        with QSignalBlocker(self.provider):
            self.provider.setCurrentIndex(0)

    def quota_rows(self, rows, selected):
        visible = [row for row in rows if not selected or row['id'] == selected]
        if self.quota_focus:
            provider, metric = self.quota_focus
            for index, row in enumerate(visible):
                if row['id'] == provider:
                    quotas = sorted(row.get('quotas', []), key=lambda q: tray_metric_key(q) != metric)
                    visible.pop(index)
                    visible.insert(0, dict(row, quotas=quotas))
                    break
        return visible

    def refresh(self):
        if self.isVisible():self.request_usage()
        bridge=self.owner.service.deck;rows=bridge.providers if bridge else [];signature=tuple((r['id'],r['name']) for r in rows)
        if signature!=self.signature:
            old=self.provider.currentData();self.provider.blockSignals(True);self.provider.clear();self.provider.addItem('全部工具','')
            for row in rows:self.provider.addItem(row['name'],row['id'])
            self.provider.setCurrentIndex(max(0,self.provider.findData(old)));self.provider.blockSignals(False);self.signature=signature
        self.provider.setVisible(len(rows)>1)
        self.recalculate()
    def recalculate(self):
        from datetime import date
        bridge=self.owner.service.deck;rows=bridge.providers if bridge else []
        selected=self.provider.currentData() or '';today=date.today();key=(id(rows),self.period,selected,today)
        if key!=getattr(self,'data_key',None):self.data=aggregate(rows,self.period,selected,today);self.data_key=key
        display_rows = quota_display_rows(bridge, getattr(self.owner.service, 'cfg', {}))
        visible = self.quota_rows(display_rows, selected)
        codex_row = next((row for row in visible if row['id'] == 'Codex'), None)
        codex = codex_row is not None
        self.speed_text = ((codex_speed(codex_row) or '—') + ' Token/s') if codex else ''
        self.summary.fit_rows()
        self.official.setVisible(codex)
        if codex:
            self.official.setText('Codex 用量 ↗' if len(visible) > 1 else '官方用量 ↗')
        self.layout_controls()
        self.quotas.refresh(visible)
        self.local_status = self.last_scan = ''
        for row in visible:
            if row['id'] != 'Codex':
                continue
            if not row.get('usageAvailable'):
                self.local_status = row.get('usageNote') or '本机统计暂不可用'
            elif not row.get('usageComplete', True):
                self.local_status = '仅统计可读记录。' + (row.get('usageNote') or '')
            if self.local_status and row.get('lastCompleteScan'):
                self.last_scan = '上次完整 ' + row['lastCompleteScan']
        for key,b in self.ranges.items():b.setChecked(key==self.period)
        self.period_selector.blockSignals(True)
        self.period_selector.setCurrentIndex(self.period_selector.findData(self.period))
        self.period_selector.blockSignals(False)
        for key,b in self.modes.items():b.setChecked(key==self.metric)
        self.summary.update();self.charts.update();self.providers.refresh()
        self.heatmap.refresh(rows, selected, today)
        note='按时间和工具查看 Token、调用与参考费用。费用采用来源记录或模型单价估算，模型明细列出各模型的计价情况。'
        if codex:
            note=('Codex 账号总用量按官方额度周期显示，涵盖同一账号的各台设备，部分额度与 ChatGPT 共享。'
                  '时间筛选仅影响本机 Codex 会话的 Token、调用和参考费用。估算金额不代表订阅扣费。'
                  '\n上轮平均输出按本机最近完成的 Codex 回合计算，含推理 Token，扣除首个 Token 等待时间，包含中途工具耗时。缺少计时数据时显示横线。')
        if self.local_status:
            note += '\n' + self.local_status + (' · ' + self.last_scan if self.last_scan else '')
        if self.period=='all':note+='「全部」汇总各来源当前可读取的历史。'
        sync_note_controls(self.notes_button, self.note, self.owner.colors)
        self.note.setText(note)
        self.summary.setToolTip(note)
