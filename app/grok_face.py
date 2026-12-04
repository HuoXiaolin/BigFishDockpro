"""Flat procedural GrokBot poses, looping rings and finite click effects."""
import math
import time

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QPainterPath, QPen

from grok_face_model import COLORS, RAINBOW_BELTS, SCENES, rainbow_strokes


ACTIONS = {'spin': .66, 'hop': .46, 'burst': .72, 'emphasis': .51}
RING_PERIODS = {'orbit': 1.8, 'radar': 2.4, 'progress': 3.2}
ROTATION = tuple(dict.fromkeys(('idle','happy','humming','surprised','sleeping','loading','playful',
                               'curious','excited','listening','proud','laughing','shy',*SCENES)))


def smooth(t):
    t = min(1., max(0., t))
    return t*t*(3.-2.*t)


def mix(a,b,t):
    return a+(b-a)*t


def ring(x,y,r):
    return QRectF(x-r,y-r,2*r,2*r)


def alpha(color,value):
    out = QColor(color)
    out.setAlphaF(min(1.,max(0.,value)))
    return out


class GrokFace:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        now = clock()
        self.last_attention = self.started = self.updated = now
        self.blink_at = now+3.2
        self.mood = self.previous = 'idle'
        self.forced_mood = None
        self.near = False
        self.gaze = QPointF()
        self.actions = {}

    def choose(self, mood):
        if mood != self.mood:
            self.previous,self.mood = self.mood,mood
            self.started = self.clock()

    def change_mood(self):
        current=self.forced_mood or self.mood
        following=ROTATION[(ROTATION.index(current)+1)%len(ROTATION)]
        if self.forced_mood is not None:self.forced_mood=following
        self.choose(following)

    def trigger(self, action):
        now = self.clock()
        if action == 'all':
            self.actions.update(dict.fromkeys(ACTIONS,now))
        elif action in ACTIONS:
            self.actions[action] = now

    @property
    def loops_effect(self):
        effect = SCENES[self.forced_mood or self.mood].effect
        return effect in RAINBOW_BELTS or effect in RING_PERIODS

    def stop(self):
        self.actions.clear()
        self.near = False
        self.gaze = QPointF()

    def progress(self, action, now):
        started = self.actions.get(action)
        if started is None:
            return 1.
        t = (now-started)/ACTIONS[action]
        if t >= 1.:
            self.actions.pop(action,None)
        return min(1.,max(0.,t))

    def paint(self,p,rect,color,look,near,*,dark=False,animate=True,pressed=False):
        now = self.clock()
        dt = min(.12,max(.001,now-self.updated))
        self.updated = now
        if self.forced_mood is not None:
            self.choose(self.forced_mood)
        elif animate and near and not self.near:
            self.change_mood()
        self.near = near
        if animate:
            x,y = look.x()/95.,look.y()/70.
            distance = max(1.,math.hypot(x,y))
            self.gaze += (QPointF(x/distance,y/distance)-self.gaze)*(1.-math.exp(-dt/.075))
        else:
            self.stop()
        blink = 0.
        if now >= self.blink_at+.19:
            self.blink_at = now+3. + math.sin(now)**2*2.8
        elif animate and now >= self.blink_at:
            blink = math.sin(math.pi*(now-self.blink_at)/.19)
        scene,old = SCENES[self.mood],SCENES[self.previous]
        elapsed = max(0.,now-self.started) if animate else .89
        phase = min(1.,elapsed/.89)
        blend = smooth((now-self.started)/.2) if animate else 1.
        strength = math.sin(math.pi*phase)
        wave = math.sin(math.tau*phase)
        spin,hop,burst,emphasis = (self.progress(action,now) for action in ACTIONS)
        emphasis = max(.34 if pressed else 0., math.sin(math.pi*emphasis))
        lift = 9. * math.sin(math.pi*hop)
        drift_x = drift_y = 0.
        radius = 31.5 + .62*wave + 2.*emphasis
        turn = -14. + mix(old.tilt,scene.tilt,blend) + 360.*smooth(spin)
        if scene.motion in ('hop','pop','rise','giggle'):
            drift_y = -4.*strength
        elif scene.motion in ('scan','tug','lean','write'):
            drift_x = 3.4*wave
        elif scene.motion == 'shiver':
            drift_x = 2.3*math.sin(math.tau*3*phase)*strength
        elif scene.motion == 'nod':
            drift_y = 2.3*wave
        elif scene.motion == 'spin':
            turn += 360.*smooth(phase)
        elif scene.motion == 'rest':
            radius -= strength*2.
        _,light,dark_color = COLORS.get(color,COLORS['black'])
        body = QColor(dark_color if dark else light)
        ink = QColor('#24201c' if body.lightnessF() > .63 else '#f3efe6')

        p.save()
        p.setClipRect(rect,Qt.IntersectClip)
        p.translate(rect.center())
        unit=rect.width()/100.
        p.scale(unit,unit)
        # State changes animate around the same center. A click can still make the ball hop.
        p.translate(0.,-lift)
        belts = ()
        if scene.effect in RAINBOW_BELTS:
            belt_phase = .63*elapsed/.89
            strength = smooth(4.*belt_phase)
            belts = tuple(rainbow_strokes(scene.effect,radius,belt_phase,strength))
            self.paint_belts(p,belts,False)
        p.setPen(Qt.NoPen)
        p.setBrush(body)
        p.drawEllipse(ring(0.,0.,radius))
        if belts:
            self.paint_belts(p,belts,True)
        elif scene.effect and scene.effect not in RAINBOW_BELTS:
            period = RING_PERIODS.get(scene.effect)
            ring_phase = (elapsed/period)%1. if period else phase
            self.paint_effect(p,scene.effect,body,radius,ring_phase)
        if burst < 1.:
            self.particles(p,body,radius,burst)
        if emphasis > .015:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(alpha(body,.28*emphasis),1.5))
            p.drawEllipse(ring(0.,0.,radius+3.3))
        disk = QPainterPath()
        # Even at the farthest gaze, the eye ink stays inside the solid silhouette.
        disk.addEllipse(ring(0.,0.,radius-2.))
        p.setClipPath(disk,Qt.IntersectClip)
        p.rotate(turn)
        gx = mix(old.gaze[0],scene.gaze[0],blend)*1.65 + self.gaze.x()*14. + drift_x
        gy = mix(old.gaze[1],scene.gaze[1],blend)*1.45 + self.gaze.y()*11. + drift_y
        p.translate(max(-17.,min(17.,4.+gx)),max(-16.,min(16.,-2.+gy)))
        p.setBrush(ink)
        for side,opening,previous in zip((-1,1),scene.eyes,old.eyes):
            p.save()
            p.translate(side*7.7,0)
            if self.mood=='angry':
                p.rotate(side*22.*blend)
            height = (5.1+1.8*emphasis)*mix(previous,opening,blend)*(1.-.88*blink)
            if height > 1.7:
                p.setPen(Qt.NoPen)
                p.drawRoundedRect(QRectF(-3.7,-height,7.4,2*height),3.7,3.7)
            else:
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(ink,2.6,Qt.SolidLine,Qt.RoundCap))
                eye = QPainterPath(QPointF(-4.,0.))
                eye.quadTo(0.,-2.4 if scene.mouth>.2 else .9,4.,0.)
                p.drawPath(eye)
            p.restore()
        p.restore()

    @staticmethod
    def paint_belts(p,strokes,foreground):
        for ahead,start,end,color,width in strokes:
            if ahead == foreground:
                p.setPen(QPen(QColor(*color),width,Qt.SolidLine,Qt.RoundCap))
                p.drawLine(QPointF(*start),QPointF(*end))

    @staticmethod
    def particles(p,color,radius,phase):
        opacity = .86 * smooth(phase/.16) * (1.-phase)
        if opacity <= .015:
            return
        p.setPen(Qt.NoPen)
        p.setBrush(alpha(color,opacity))
        for i in range(9):
            angle = i*math.tau/9 + .32*phase
            reach = radius+2.+12.*smooth(phase)
            p.drawEllipse(ring(reach*math.cos(angle),reach*math.sin(angle)+4*phase*phase,
                               2.3-phase*1.25))

    @staticmethod
    def paint_effect(p,name,color,radius,phase):
        r = radius+5.
        angle = math.tau*phase
        p.setPen(Qt.NoPen)
        if name == 'burst':
            GrokFace.particles(p,color,radius,phase)
        elif name in ('orbit','radar','progress','pulse','alert'):
            amount = min(1.,math.sin(math.pi*phase)*1.2)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(alpha(color,.28 if name not in ('pulse','alert') else .42*amount),1.7))
            if name in ('pulse','alert'):
                p.drawEllipse(ring(0.,0.,r+3.*amount))
                return
            p.drawEllipse(ring(0.,0.,r))
            p.setPen(QPen(alpha(color,.85),2.3,Qt.SolidLine,Qt.RoundCap))
            start = 90.-360.*phase if name!='progress' else 90.
            span = {'orbit':30., 'radar':72., 'progress':360.*phase}[name]
            p.drawArc(ring(0.,0.,r),round(start*16),-round(span*16))
            if name=='radar':
                p.drawLine(QPointF(math.cos(angle)*(radius-2.),math.sin(angle)*(radius-2.)),
                           QPointF(math.cos(angle)*r,math.sin(angle)*r))
        else:
            p.setBrush(alpha(color,.78))
            for i in range(3 if name in ('send','receive','upload','trail','ink','voice') else 2):
                u = (phase*.83+i*.24)%1.
                if name == 'receive':
                    u = 1.-u
                shape = {
                    'upload': (6+i*3,-r-6*u), 'ink': (-r-4*u,6+i*3),
                    'trail': (-r-5*u,-3+7*i), 'send': (r+5*u,-3+4*i),
                    'receive': (r+5*u,-3+4*i), 'tear': (12+i*2,8+u*9),
                    'blush': (-16+32*i,9), 'thought': (r*.7+i*4,-r*.75-i*3),
                    'rest': (r*.74+i*4,-r*.8-i*4), 'spark': (r*.72-i*5,-r*.71-i*4),
                    'voice': (r*.78+i*4,-r*.67),
                }[name]
                px,py = shape
                if name == 'voice':
                    h = 1.5+2.5*abs(math.sin(angle+i))
                    p.setPen(QPen(alpha(color,.83),2.,Qt.SolidLine,Qt.RoundCap))
                    p.drawLine(QPointF(px,py-h),QPointF(px,py+h))
                else:
                    p.drawEllipse(ring(px,py,2.3-u*.8))
