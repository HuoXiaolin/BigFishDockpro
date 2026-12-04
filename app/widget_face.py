"""Shared, bounded face animation for resource and desktop collection cards."""
import math
import time
from PyQt5.QtCore import QPointF,QRectF,QTimer,Qt
from PyQt5.QtGui import QColor,QCursor
from PyQt5.QtWidgets import QApplication

from grok_face_model import GROK_ROLE


IDLE_POLL=120
ACTIVE_POLL=42
EFFECT_FRAME_MS=50


def folded_face_slot(height, percent, zoom=1.):
    """Face space in painter coordinates for a folded surface of this window height."""
    base=min(40,max(16,height-5))
    return min(round(base*percent/100),max(1,int((height-2)/zoom)))


class FaceRotation(QTimer):
    """Keep the next change due even when Windows briefly hides a surface."""
    def __init__(self, owner, advance):
        super().__init__(owner)
        self.advance=advance
        self.period=0
        self.due=0.
        self.setSingleShot(True)
        self.setTimerType(Qt.PreciseTimer)
        self.timeout.connect(self.tick)

    def configure(self, minutes):
        period=minutes*60_000
        if not period:
            self.stop()
            self.period=0
        elif period!=self.period:
            self.period=period
            self.due=time.monotonic()+period/1000
            self.start(period)
        elif not self.isActive():
            self.start(max(1,math.ceil((self.due-time.monotonic())*1000)))

    def tick(self):
        if self.period:
            self.due=time.monotonic()+self.period/1000
            self.start(self.period)
            self.advance()


class FaceTracker:
    def __init__(self,window,config,prefix,roles):
        self.window=window;self.config=config;self.prefix=prefix
        self.roles=roles
        self.face=None;self.face_until=0.;self.cursor=None;self.was_near=False
        self.last_tired=False;self.down=False;self.face_bounds=None
        self.watch=QTimer(window);self.watch.setInterval(IDLE_POLL);self.watch.timeout.connect(self.watch_face)
        self.frames=QTimer(window);self.frames.setInterval(33);self.frames.timeout.connect(self.face_frame)
        self.rotation = None
        self.face_preference = None
        self.grok = False
        self.grok_bounds = QRectF()
        self.grok_press = None
        self.last_effect_paint = None

    def option(self,key):return self.config()[self.prefix+'_'+key]

    @property
    def interactive(self):
        return self.config().get('motion_enabled',True) and self.option('face') and self.option('face_interactive')

    def sync_face(self):
        if not self.window.isVisible() or not self.option('face'):
            self.hide_face();return
        grok = self.option('face_role') == GROK_ROLE
        if self.face is None or grok != self.grok:
            if grok:
                from grok_face import GrokFace
                self.face = GrokFace()
            else:
                from resource_face import PetFace
                self.face = PetFace()
            self.grok = grok
            self.grok_bounds = QRectF()
            self.grok_press = None
            self.face_preference = None
            self.was_near = False
        old_mood=self.face.forced_mood
        mood = self.option('face_grok_mood') if grok else self.option('face_mood')
        auto_switch = self.option('face_auto_switch')
        if self.face_preference != (mood, auto_switch):
            self.face.forced_mood = None if mood in ('random','auto') else mood
            self.face_preference = mood, auto_switch
        self.sync_rotation(auto_switch)
        if not self.interactive:self.stop_interaction()
        elif not self.watch.isActive():
            self.watch_face()
            self.watch.start()
            self.pulse(.5)
        elif self.face.forced_mood!=old_mood:self.pulse(.94 if grok else .5)

    def sync_rotation(self, enabled):
        if enabled and self.rotation is None:
            self.rotation = FaceRotation(self.window,self.rotate_face)
        if self.rotation is not None:
            self.rotation.configure(self.option('face_switch_minutes') if enabled else 0)

    def rotate_face(self):
        self.face.change_mood()
        self.redraw_face()
        self.pulse(.94 if self.grok else .5)

    def redraw_face(self):
        if self.face_bounds is None:self.window.update()
        else:self.window.update(self.face_bounds)

    def pulse(self,seconds=.6):
        if not self.interactive:return
        self.face_until=max(self.face_until,time.monotonic()+seconds)
        if self.face and self.window.isVisible():
            if self.frames.interval()!=33:self.frames.setInterval(33)
            if not self.frames.isActive():self.frames.start()

    def press(self,down,point=None):
        self.down=down;self.pulse(.5)
        if not self.grok:
            return
        hit = point is not None and self.interactive and self.grok_bounds.contains(QPointF(point))
        if down:
            self.grok_press = point if hit else None
        else:
            origin,self.grok_press = self.grok_press,None
            if hit and origin is not None and (point-origin).manhattanLength()<QApplication.startDragDistance():
                self.face.trigger('all')
                self.pulse(.80)

    def watch_face(self):
        w=self.window
        if not w.isVisible() or not self.option('face'):
            self.hide_face()
            return
        if not self.interactive or self.face is None:
            self.stop_interaction()
            return
        pos=QCursor.pos();near=w.geometry().adjusted(-50,-40,50,40).contains(pos)
        now=time.monotonic()
        moved=self.cursor is not None and pos!=self.cursor
        if moved:self.face.last_attention=now
        tired=now-self.face.last_attention>60
        idle=self.face.blink_at<=now or tired!=self.last_tired
        if near!=self.was_near or moved or idle:
            self.pulse(.94 if self.grok and near and not self.was_near else .45)
        interval=ACTIVE_POLL if moved else IDLE_POLL
        if self.watch.interval()!=interval:self.watch.setInterval(interval)
        self.cursor=pos;self.was_near=near;self.last_tired=tired

    def face_frame(self):
        if not self.window.isVisible() or not self.interactive:
            self.frames.stop();return
        now=time.monotonic()
        if now>=self.face_until:
            # A hidden tab or a light strip can leave the host window visible.
            # Only the face actually painted on screen renews its effect timer.
            if (self.grok and self.face.loops_effect and self.last_effect_paint is not None
                    and now-self.last_effect_paint<.3):
                if self.frames.interval()!=EFFECT_FRAME_MS:self.frames.setInterval(EFFECT_FRAME_MS)
            else:
                self.frames.stop()
                self.last_effect_paint=None
        # Paint the settled frame as well, so a finite pulse cannot stay visible.
        self.redraw_face()

    def paint_face(self,p,center,slot=40,colors=None,*,zoom=1.):
        if self.face is None or not self.option('face'):return
        w=self.window;center=QPointF(center)
        room=2*min(center.y()-1,w.height()/zoom-center.y()-1)
        height=max(40.,slot+6)
        self.face_bounds=QRectF((center.x()-slot/2-3)*zoom,(center.y()-height/2)*zoom,(slot+6)*zoom,height*zoom).toAlignedRect().intersected(w.rect())
        # Equal slots use the same device-pixel phase on the pill, ball and
        # marker, even when their painters have different scaled origins.
        transform=p.deviceTransform()
        inverse,valid=transform.inverted()
        if valid:center=inverse.map(QPointF(transform.map(center).toPoint()))
        cursor=w.mapFromGlobal(QCursor.pos());look=QPointF(cursor)/zoom-center
        active=self.interactive
        colors=colors or w.colors
        if self.grok:
            size = min(slot-2,34*self.option('face_scale')/100,room)
            self.grok_bounds = QRectF((center.x()-.36*size)*zoom,(center.y()-.36*size)*zoom,
                                      .72*size*zoom,.72*size*zoom) if size>=6 else QRectF()
            if size>=6:
                rect = QRectF(center.x()-size/2,center.y()-size/2,size,size)
                dark = QColor(colors['ink']).lightnessF()>.61
                self.face.paint(p,rect,self.option('face_grok_color'),look,self.was_near,
                                dark=dark,animate=active,pressed=self.down and active)
                if active and self.face.loops_effect and w.isVisible():
                    self.last_effect_paint=time.monotonic()
                    if not self.frames.isActive():self.frames.start(EFFECT_FRAME_MS)
            return
        self.face.spread=6 if self.down and active else 0;self.face.tilt=14 if self.down and active else 0
        role_id=self.option('face_role')
        if role_id and (role:=self.roles().get(role_id)):
            size=min(slot-3,26*self.option('face_scale')/100,room)
            if size>=6:
                self.paint_role(p,role,center,size,look,colors,active)
                return
        scale=min(.72*self.option('face_scale')/100,(w.height()-10)/28,(w.height()/zoom-2)/28,max(.3,(slot-4)/46))
        self.face.paint(p,center.x(),center.y(),scale,1.,look,self.was_near if active else False,colors,animate=active)

    def paint_role(self,p,role,center,size,look,colors,active):
        rect=QRectF(center.x()-size/2,center.y()-size/2,size,size)
        anchors=tuple((rect.x()+size*x/100,rect.y()+size*y/100) for x,y in role.anchors)
        pixels=min(256,max(1,round(size*p.deviceTransform().m11())))
        if role.ink:
            colors=dict(colors,ink=role.ink)
        p.save()
        try:
            p.setClipRect(rect,Qt.IntersectClip)
            self.draw_layer(p,rect,pixels,role.digest+':back',role.back)
            self.face.paint(p,center.x(),center.y(),size/76,1.,look,self.was_near if active else False,
                            colors,animate=active,anchors=anchors)
            if role.front:
                self.draw_layer(p,rect,pixels,role.digest+':front',role.front)
        finally:
            p.restore()

    @staticmethod
    def draw_layer(p,rect,pixels,layer,svg):
        from PyQt5.QtCore import QByteArray
        from PyQt5.QtGui import QPainter,QPixmap,QPixmapCache
        key=f'face-role:{layer}:{pixels}'
        pixmap=QPixmapCache.find(key)
        if pixmap is None or pixmap.isNull():
            from PyQt5.QtSvg import QSvgRenderer
            renderer=QSvgRenderer(QByteArray(svg.encode('utf-8')))
            pixmap=QPixmap(pixels,pixels)
            pixmap.fill(Qt.transparent)
            painter=QPainter(pixmap)
            renderer.render(painter,QRectF(pixmap.rect()))
            painter.end()
            QPixmapCache.insert(key,pixmap)
        p.drawPixmap(rect,pixmap,QRectF(pixmap.rect()))

    def stop_interaction(self):
        self.watch.stop();self.frames.stop();self.down=False;self.cursor=None;self.was_near=False
        self.last_effect_paint=None
        self.grok_press = None
        if self.grok:
            self.face.stop()

    def hide_face(self):
        self.stop_interaction()
        if self.rotation is not None:
            self.rotation.stop()
