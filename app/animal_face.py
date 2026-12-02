"""Small transparent animal expressions drawn on the existing face's optical grid."""
from functools import lru_cache
import time
from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QTransform
from face_geometry import EYE_HEIGHT, EYE_OFFSET, EYE_WIDTH, MOUTH_STROKE, MOUTH_WIDTH, MOUTH_Y, SMILE_DEPTH


# The marks use the theme's ink. Each animal has one small spot colour.
ACCENTS = {
    'tabby':('#a95237','#ffae87'), 'puppy':('#ac633e','#efb185'),
    'bunny':('#c16a82','#ffc1d5'), 'fox':('#c35d22','#ffab63'),
    'panda':('#323b4a','#e1e9f2'), 'otter':('#a56c47','#eabd92'),
    'chick':('#ce801c','#ffca67'), 'frog':('#488363','#92dca7'),
}

# Resting, watching the pointer, being pressed, and idle for a minute.
EXPRESSIONS = {
    'tabby': ('curious', 'alert', 'squint', 'sleepy'),
    'puppy': ('joy', 'love', 'wink', 'yawn'),
    'bunny': ('surprise', 'shy', 'squint', 'blank'),
    'fox':   ('wink', 'curious', 'pout', 'sleepy'),
    'panda': ('sleepy', 'alert', 'yawn', 'sleepy'),
    'otter': ('pout', 'curious', 'surprise', 'blank'),
    'chick': ('chirp', 'alert', 'squint', 'sleepy'),
    'frog':  ('blank', 'surprise', 'pout', 'sleepy'),
}


def curve(start, *segments, close=False):
    path=QPainterPath(QPointF(*start))
    for points in segments:
        if len(points)==2:path.lineTo(*points)
        elif len(points)==4:path.quadTo(*points)
        else:path.cubicTo(*points)
    if close:path.closeSubpath()
    return path


def oval(x,y,w,h):
    path=QPainterPath()
    path.addEllipse(QRectF(x,y,w,h))
    return path


@lru_cache(maxsize=8)
def features(kind):
    """Eye details face outwards from each eye. Head and muzzle details use their own centres."""
    eye, head, muzzle = [], [], []
    mirror = QTransform.fromScale(-1,1)

    def pair(group,path,colour,width=0):
        group.extend(((path,colour,width),(mirror.map(path),colour,width)))

    if kind=='tabby':
        eye.extend((
            (curve((.7,-9.8),(2.7,-12.7,5.9,-14.0),(6.9,-12.1,6.6,-8.5),(3.9,-9.6,.7,-9.8),close=True),'ink',0),
            (curve((2.9,-10.5),(5.1,-12.1),(5.3,-10.0),close=True),'accent',0),
        ))
        pair(head,curve((2.5,-7.5),(3.5,-4.6)),'accent',1.6)
        pair(muzzle,curve((8.9,.3),(14.5,-.4,19.5,-1.1)),'ink',1.3)
        pair(muzzle,curve((9.4,2.0),(14.8,2.9,18.1,3.9)),'ink',1.25)
    elif kind=='puppy':
        ear = curve((2.0,-8.1),(4.3,-10.1,7.2,-8.0),(9.5,-6.1,9.6,-1.5),
                    (10.0,3.8,9.1,6.2),(7.7,8.5,5.8,6.3,5.9,3.0),(6.1,-3.4,4.6,-5.8),
                    (3.7,-7.2,2.0,-8.1),close=True)
        eye.append((ear,'accent',0))
    elif kind=='bunny':
        ear = curve((-1.2,-8.0),(-3.4,-9.9,-4.6,-13.0),(-5.2,-15.6,-3.5,-16.0),
                    (-1.1,-16.4,.8,-12.6),(2.0,-9.8,1.4,-8.1),close=True)
        eye.extend(((ear,'ink',0),(curve((-3.2,-13.8),(-1.7,-12.3,-.7,-10.0)),'accent',1.8)))
    elif kind=='fox':
        eye.extend((
            (curve((-.7,-10.0),(2.5,-12.8,6.7,-14.1),(6.5,-11.3,5.3,-8.9),close=True),'accent',0),
            (curve((3.0,-12.0),(6.7,-13.4),(6.2,-10.1),close=True),'ink',0),
            (curve((1.3,8.0),(8.1,5.6),(6.3,8.2),(7.5,8.6),(1.1,10.5),close=True),'accent',0),
        ))
    elif kind=='panda':
        eye.extend(((oval(2.6,-14.0,6.8,5.9),'ink',0),(panda_eye_patch(),'ink',0)))
    elif kind=='otter':
        eye.extend(((oval(5.9,-9.6,4.7,4.6),'accent',0),
                    (curve((7.1,-7.0),(8.4,-8.9,9.1,-7.1)),'ink',.9)))
        pair(muzzle,oval(.2,-4.4,7.5,4.9),'wash')
        for x,y in ((3.3,-3.0),(5.6,-2.2),(3.9,-.9)):
            pair(muzzle,oval(x,y,1.05,1.05),'ink')
        pair(muzzle,curve((7.8,-1.8),(10.7,-2.0,13.0,-2.6)),'accent',1.3)
    elif kind=='chick':
        head.append((curve((-3.8,-6.0),(-7.4,-13.0,-2.0,-10.5),(0,-14.0,2,-11.0),
                           (5.1,-12.4,5.0,-9.0),(2.8,-6.1,-.8,-6.0),close=True),'accent',0))
        eye.append((oval(1.5,8.0,4.9,2.5),'wash',0))
    elif kind=='frog':
        ridge = curve((-6.2,-3.6),(-7.5,-9.2,-2.1,-11.8),(2.8,-14.1,6.0,-9.0),
                      (7.6,-6.7,6.2,-3.6),(5.2,-7.9,1.6,-8.4),
                      (-2.6,-9.5,-5.1,-6.1,-6.2,-3.6),close=True)
        eye.append((ridge,'accent',0))
        pair(muzzle,oval(1.7,-6.5,1.6,1.9),'ink')
    return eye, head, muzzle


def paint_marks(p,marks,palette):
    for path,colour,width in marks:
        paint=palette[colour]
        p.setBrush(Qt.NoBrush if width else QBrush(paint))
        p.setPen(QPen(paint,width,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin) if width else Qt.NoPen)
        p.drawPath(path)


@lru_cache(maxsize=1)
def mouths():
    # All poses share the original mouth width and origin, including the open beak.
    half = MOUTH_WIDTH / 2
    return {
        'curious':curve((-half,1.1),(-1,1.6,1,.1),(2.4,-1.1,half,-.5)),
        'joy':curve((-half,0),(0,SMILE_DEPTH,half,0)),
        'surprise':oval(-half,-2.4,MOUTH_WIDTH,5.5),
        'wink':curve((-half,.5),(1.4,2.3,half,-1.4)),
        'sleepy':curve((-half,.8),(-1.5,-.7,1,.2),(half,1.0)),
        'pout':curve((-half,-.8),(-1.3,-1.4,half,-.7),(half,1.8,-half,2.3)),
        'blank':curve((-half,.4),(half,.4)),
        'alert':oval(-half,-1.6,MOUTH_WIDTH,4.1),
        'squint':curve((-half,1.2),(-1.8,-1.5,0,1.1),(1.8,-1.6,half,1.1)),
        'yawn':oval(-half,-2.8,MOUTH_WIDTH,6.8),
        'love':curve((-half,-.2),(0,SMILE_DEPTH+.8,half,-.2)),
        'shy':curve((-half,.1),(-1.7,2.1,0,.7),(1.9,2.2,half,.1)),
    }


@lru_cache(maxsize=1)
def heart_eye():
    path = curve((0,3.0),(-1.0,1.9,-4.0,.2,-3.4,-2.0),(-2.7,-4.3,-.6,-3.7,0,-2.1),
                 (1.,-4.0,3.4,-4.0,3.6,-1.8),(3.8,.1,1.9,2.1,0,3.0),close=True)
    bounds = path.boundingRect()
    return QTransform.fromScale(EYE_WIDTH / bounds.width(), EYE_HEIGHT / bounds.height()).map(
        path.translated(-bounds.center()))


@lru_cache(maxsize=1)
def panda_eye_patch():
    return curve((-6.4,-3.8),(-6.3,-9.7,1.5,-9.2),(8.3,-8.6,7.2,0),
                 (6.7,7.5,1.6,8.3),(-6.4,9.5,-6.9,3.2,-6.4,-3.8),close=True)


def draw_eye(p,pose,side,ink,blink):
    """Open eyes use the classic footprint. The lids vary inside that same width."""
    p.scale(1,max(.18,1-.85*blink))
    stroke = 2.2
    half = (EYE_WIDTH - stroke) / 2
    p.setPen(QPen(ink,stroke,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    if pose=='love':
        p.setPen(Qt.NoPen);p.setBrush(ink);p.drawPath(heart_eye())
    elif pose=='shy':
        p.drawPath(curve((-half,-.8),(0,4.4,half,-.8)))
    elif pose=='squint' or (pose=='wink' and side>0):
        p.drawPath(curve((side*half,-4.2),(-side*half,.2),(side*half,4.2)))
    elif pose in ('sleepy','yawn') or (pose=='joy' and side<0):
        bend=3.6 if pose!='joy' else -5.7
        p.drawPath(curve((-half,-.4),(0,bend,half,.15)))
        if pose=='sleepy':p.drawLine(QPointF(-half+.7,-3.3),QPointF(half-.9,-2.4))
    elif pose in ('surprise','alert'):
        p.drawEllipse(QPointF(),half,(EYE_HEIGHT-stroke)/2)
        pupil = 1.7 if pose=='surprise' else 2.4
        p.setPen(Qt.NoPen);p.setBrush(ink);p.drawEllipse(QPointF(.4,.15),pupil,pupil*1.25)
    else:
        width,height=EYE_WIDTH,EYE_HEIGHT
        if pose=='curious':
            if side<0:height*=.53
            else:
                p.drawPath(curve((-half,-6.4),(.5,-8.3,half,-7.1)))
                height*=.81
                p.translate(0,1.4)
        elif pose=='pout':
            p.rotate(-side*14);height*=.57
        p.setPen(Qt.NoPen);p.setBrush(ink)
        radius = min(width,height)*.42
        p.drawRoundedRect(QRectF(-width/2,-height/2,width,height),radius,radius)


def paint_animal(p, face, kind, cx, cy, scale, opacity, blink, colors, anchors, animate):
    eye_marks, head_marks, muzzle_marks = features(kind)
    resting, watching, pressed, idle = EXPRESSIONS[kind]
    pose = resting
    if face.spread:
        pose = pressed
    elif face._near:
        pose = watching
    elif animate and time.monotonic()-face.last_attention > 60:
        pose = idle
    ink=QColor(colors['ink'])
    accent=QColor(ACCENTS[kind][0 if colors['light'] else 1])
    wash=QColor(accent);wash.setAlpha(120)
    palette={'ink':ink,'accent':accent,'wash':wash}
    p.save()
    try:
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(p.opacity()*opacity)
        p.translate(cx,cy)
        p.scale(scale,scale)
        # Shares the gaze springs, blink phase and press tilt with the original face.
        dx,dy=face.ex.x*2.4,face.ey.x*1.65
        if not anchors and head_marks:
            p.save();p.translate(dx*.55,dy*.55)
            paint_marks(p,head_marks,palette)
            p.restore()
        for i,side in enumerate((-1,1)):
            eye_x,eye_y=side*EYE_OFFSET,0.
            if anchors:
                eye_x,eye_y=(anchors[i][0]-cx)/scale,(anchors[i][1]-cy)/scale
            p.save()
            p.translate(eye_x+dx+side*face.spread*.30,eye_y+dy)
            p.rotate(side*face.tilt)
            eye=ink
            if not anchors:
                p.save();p.scale(side,1)
                paint_marks(p,eye_marks,palette)
                if kind=='panda':
                    eye=QColor('#f6f8fb' if colors['light'] else '#253341')
                elif kind=='puppy' and side<0:
                    p.setPen(Qt.NoPen);p.setBrush(wash);p.drawEllipse(QRectF(-5.7,-5.7,11.4,10.7))
                if pose=='shy':
                    p.setPen(QPen(accent,1.15,Qt.SolidLine,Qt.RoundCap))
                    for x in (.5,3.1):p.drawLine(QPointF(x,5.1),QPointF(x-.8,7.1))
                p.restore()
            draw_eye(p,pose,side,eye,blink)
            p.restore()
        if anchors:
            p.translate((anchors[2][0]-cx)/scale,(anchors[2][1]-cy)/scale)
        else:
            p.translate(0,MOUTH_Y)
        p.translate(dx*.55,dy*.55)
        if not anchors:
            paint_marks(p,muzzle_marks,palette)
        if kind not in ('chick','frog'):
            p.setPen(Qt.NoPen);p.setBrush(accent if kind in ('bunny','tabby') else ink)
            p.drawRoundedRect(QRectF(-2.,-4.0,4.,2.8),1.3,1.3)
        if kind=='puppy' and pose=='joy':
            p.setPen(Qt.NoPen);p.setBrush(QColor('#ec91a2'));p.drawRoundedRect(QRectF(.3,1.1,3.1,3.5),1.4,1.4)
        if kind=='chick':
            p.setPen(Qt.NoPen);p.setBrush(accent)
            half = (MOUTH_WIDTH + MOUTH_STROKE)/2
            if pose=='chirp' or pose=='alert':
                p.drawPath(curve((-half,-.7),(0,-5.5,half,-.7),close=True))
                p.drawPath(curve((-half+.6,.7),(half-.6,.7),(0,3.5),close=True))
            else:
                p.drawPath(curve((-half,.1),(0,-1.9),(half,.1),(0,2.0),close=True))
        else:
            p.setPen(QPen(ink,MOUTH_STROKE,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin));p.setBrush(Qt.NoBrush)
            p.drawPath(mouths()[pose])
    finally:p.restore()
