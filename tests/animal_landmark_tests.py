"""Keep native eyes, mouths and identifying marks registered at compact sizes."""
from unittest.mock import patch
from PyQt5.QtCore import QPointF, QRect, QRectF, Qt
from PyQt5.QtGui import QImage, QPainter, QPainterPath


def ink_bounds(image, rect):
    points = [QRect(x,y,1,1) for x in range(rect.left(),rect.right()+1)
              for y in range(rect.top(),rect.bottom()+1) if image.pixelColor(x,y).alpha()>=96]
    assert points
    result = QRect(points[0])
    for pixel in points[1:]:
        result = result.united(pixel)
    return result


def run(checks):
    from animal_face import features, panda_eye_patch
    from face_geometry import EYE_HEIGHT, EYE_WIDTH
    from face_moods import ANIMALS
    from resource_face import PetFace

    # Separated landmarks let us measure the glyphs independently of the native role artwork.
    for scale,dpr in ((.56,1),(.72,1.25),(1.25,2)):
        def anchored(kind):
            tile = QImage(round(100*dpr),round(66*dpr),QImage.Format_ARGB32_Premultiplied)
            tile.setDevicePixelRatio(dpr)
            tile.fill(Qt.transparent)
            face = PetFace()
            face.forced_mood = kind
            painter = QPainter(tile)
            painter.setRenderHint(QPainter.Antialiasing)
            try:
                face.paint(painter,50,33,scale,1,QPointF(),False,dict(light=True,ink='#243744'),
                           animate=False,anchors=((18,19),(74,25),(43,49)))
            finally:
                painter.end()
            return [ink_bounds(tile,QRect(round(x*dpr),round(y*dpr),round(25*dpr),round(25*dpr)))
                    for x,y in ((6,7),(62,13),(31,37))]

        left,right,mouth = anchored('default')
        for kind in ANIMALS:
            first,second,lips = anchored(kind)
            for i,(eye,original) in enumerate(((first,left),(second,right))):
                assert abs(eye.width()-original.width())<=2,(kind,scale,eye,original)
                assert abs(eye.center().x()-original.center().x())<=1,(kind,scale,eye)
                if kind in ('bunny','chick','frog') or (kind,i) in (('fox',0),('puppy',1)):
                    assert abs(eye.height()-original.height())<=1,(kind,scale,eye,original)
                    assert abs(eye.center().y()-original.center().y())<=1,(kind,scale,eye)
            assert abs(lips.width()-mouth.width())<=2,(kind,scale,lips,mouth)
            assert abs(lips.center().x()-mouth.center().x())<=1,(kind,scale,lips)
    checks.append('Native face rasters: all eight animals share the original eye and mouth widths at three scale/DPI combinations, including open-eye height and off-centre role anchors.')

    eye = QPainterPath()
    eye.addRoundedRect(QRectF(-EYE_WIDTH/2,-EYE_HEIGHT/2,EYE_WIDTH,EYE_HEIGHT),
                       EYE_WIDTH*.42,EYE_WIDTH*.42)
    for kind in ANIMALS:
        eyes,head,muzzle = features(kind)
        assert eyes
        for path,_,_ in eyes:
            if kind=='panda' and path==panda_eye_patch():
                assert path.contains(QPointF(0,0))
            else:
                assert not eye.intersects(path),(kind,path.boundingRect())
        if kind in ('tabby','otter'):
            assert muzzle and min(p.boundingRect().center().x() for p,_,_ in muzzle)<0
            assert max(p.boundingRect().center().x() for p,_,_ in muzzle)>0
    checks.append('Animal ears, cheek marks and frog ridges clear the open-eye silhouette; the panda eye patches frame the eyes, and cat and otter whiskers are paired around the muzzle.')
    check_tracking(checks)


def check_tracking(checks):
    import animal_face as art
    from face_geometry import MOUTH_Y
    from face_moods import ANIMALS
    from resource_face import PetFace

    tile=QImage(100,80,QImage.Format_ARGB32_Premultiplied)
    tile.fill(Qt.transparent)
    painter=QPainter(tile)
    paint_marks,draw_eye=art.paint_marks,art.draw_eye
    try:
        for kind in ANIMALS:
            outer,head,muzzle=art.features(kind)
            face=PetFace()
            for direction,pressed in ((-1,False),(-1,True),(1,True),(1,False)):
                transforms={'parts':[],'eyes':[]}
                face.ex.x=face.ey.x=direction
                face.spread,face.tilt=(6,14) if pressed else (0,0)
                face._near=not pressed

                def record_marks(p,marks,palette):
                    if marks is outer:
                        transforms['parts'].append(p.worldTransform())
                    elif marks is head:
                        transforms['head']=p.worldTransform().map(QPointF())
                    elif marks is muzzle:
                        transforms['muzzle']=p.worldTransform().map(QPointF())
                    paint_marks(p,marks,palette)

                def record_eye(p,*args):
                    transforms['eyes'].append(p.worldTransform())
                    draw_eye(p,*args)

                with patch.object(art,'paint_marks',record_marks),patch.object(art,'draw_eye',record_eye):
                    art.paint_animal(painter,face,kind,50,40,1,1,0,dict(light=True,ink='#243744'),None,True)
                assert len(transforms['parts'])==len(transforms['eyes'])==2
                for side,part,eye in zip((-1,1),transforms['parts'],transforms['eyes']):
                    for point in (QPointF(),QPointF(3,-7)):
                        assert part.map(point)==eye.map(QPointF(side*point.x(),point.y())),(kind,pressed)
                if head:
                    assert transforms['head']+QPointF(0,MOUTH_Y)==transforms['muzzle']
                if not pressed:
                    muzzle_x=transforms['muzzle'].x()
                    assert (muzzle_x-50)*direction>0
    finally:
        painter.end()
    checks.append('Left/right gaze and press/release: ear and cheek landmarks keep the orientation of their own eye; muzzle features follow the mouth independently of eye spread.')
