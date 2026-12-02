"""Render the built-in animal artwork and measure folded reading spacing."""
import time
from PyQt5.QtCore import Qt, QPointF, QRectF
from PyQt5.QtGui import QColor, QFont, QImage, QPainter


def run(output,checks):
    from compact_text import draw_stacked_text,readout_fonts
    from face_moods import ANIMALS, mood_choices
    from resource_face import PetFace
    from resource_options import normalize
    from feature_config import normalize as normalize_features

    assert len(ANIMALS)==8 and set(ANIMALS)<=set(PetFace.MOODS)
    from animal_face import EXPRESSIONS
    captions={'curious':'疑惑','joy':'吐舌','surprise':'吃惊','wink':'眨眼坏笑',
              'sleepy':'犯困','pout':'嘟嘴','chirp':'啾鸣','blank':'发呆'}
    assert set(captions)=={poses[0] for poses in EXPRESSIONS.values()}
    def frame(face,state,light,scale=1.38):
        tile=QImage(164,94,QImage.Format_ARGB32_Premultiplied)
        tile.setDevicePixelRatio(2);tile.fill(Qt.transparent)
        ink='#243744' if light else '#eef4f6'
        face.spread=6 if state=='按下' else 0;face.tilt=14 if face.spread else 0
        p=QPainter(tile)
        p.setRenderHint(QPainter.Antialiasing)
        try:face.paint(p,41,25,scale,1,QPointF(),state in ('靠近','按下'),dict(light=light,ink=ink),animate=face.forced_mood in ANIMALS)
        finally:p.end()
        return tile

    left=52;column=82;row_height=49;header=39
    width=left+(len(ANIMALS)+1)*column
    sheet=QImage(width*2,(header+3*row_height)*2,QImage.Format_ARGB32_Premultiplied)
    sheet.setDevicePixelRatio(2)
    painter=QPainter(sheet)
    font=QFont('Microsoft YaHei UI');font.setPixelSize(12)
    try:
        painter.fillRect(QRectF(0,0,width,header),QColor('#f0f5f5'))
        states=('常态','靠近','按下')
        for row,state in enumerate(states):
            y=header+row*row_height
            light=row!=1
            painter.fillRect(QRectF(0,y,width,row_height),QColor('#edf3f4' if light else '#263541'))
            painter.setFont(font);painter.setPen(QColor('#526672' if light else '#c2d1d8'))
            painter.drawText(QRectF(1,y,left-1,row_height),Qt.AlignCenter,state)
        painter.setFont(font);painter.setPen(QColor('#243744'))
        painter.drawText(QRectF(left,3,column,19),Qt.AlignCenter,'原版表情')
        caption=QFont(font);caption.setPixelSize(10);painter.setFont(caption)
        painter.drawText(QRectF(left,22,column,15),Qt.AlignCenter,'尺寸参照')
        reference=PetFace()
        for row,(state,mood) in enumerate(zip(states,('default','happy','squint'))):
            reference.forced_mood=mood
            painter.drawImage(QPointF(left,header+row*row_height),frame(reference,state,row!=1))
        for index,(kind,name) in enumerate(ANIMALS.items(),start=1):
            face=PetFace();face.forced_mood=kind
            cfg={'resource_face_mood':kind};normalize(cfg)
            assert cfg['resource_face_mood']==kind and (name,kind) in mood_choices()
            assert normalize_features({'panel_face_mood':kind})['panel_face_mood']==kind
            x=left+index*column
            painter.setFont(font);painter.setPen(QColor('#243744'))
            painter.drawText(QRectF(x,3,column,19),Qt.AlignCenter,name)
            caption=QFont(font);caption.setPixelSize(10)
            painter.setFont(caption);painter.setPen(QColor('#526672'))
            painter.drawText(QRectF(x,22,column,15),Qt.AlignCenter,captions[EXPRESSIONS[kind][0]])
            for light in (True,False):
                tiles=[frame(face,state,light) for state in states]
                assert all(tile!=other for i,tile in enumerate(tiles) for other in tiles[i+1:]),kind
                assert frame(face,'靠近',light)==tiles[1] and frame(face,'常态',light)==tiles[0]
                assert face.mood==kind
                for row,tile in enumerate(tiles):
                    if light==(row!=1):painter.drawImage(QPointF(x,header+row*row_height),tile)
            face.blink_at=time.monotonic()-.08
            assert face._step(QPointF(50,0),False,1)>.8
    finally:painter.end()
    assert sheet.save(str(output/'animal-expressions.png'))
    for row in range(3):
        tiles=[sheet.copy((left+i*column)*2,(header+row*row_height)*2,column*2,row_height*2) for i in range(1,len(ANIMALS)+1)]
        assert all(tile!=other for i,tile in enumerate(tiles) for other in tiles[i+1:])
    checks.append('All eight animal faces have distinct resting emotions and change expression on hover and press in each palette, recover after release and exit, blink and retain their selected species in both configurations.')
    from animal_landmark_tests import run as check_landmarks
    check_landmarks(checks)

    def bounds(height,dense,style):
        image=QImage(440,round(height*4),QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.transparent)
        p=QPainter(image)
        try:
            p.scale(4,4)
            draw_stacked_text(p,QRectF(0,0,110,height),('CPUT','55.7 °C'),
                              ('#ff0000','#0000ff'),style,readout_fonts(36,dense))
        finally:p.end()
        upper=[];lower=[]
        for y in range(image.height()):
            pixels=[image.pixelColor(x,y) for x in range(0,image.width(),2)]
            if any(c.alpha()>80 and c.red()>200 for c in pixels):upper.append(y)
            if any(c.alpha()>80 and c.blue()>200 for c in pixels):lower.append(y)
        return min(upper),max(upper),min(lower),max(lower)
    for dense in (True,False):
        for height in (22,28,34):
            before=bounds(height,dense,'reading');after=bounds(height,dense,'resource')
            old_gap=before[2]-before[1]-1;new_gap=after[2]-after[1]-1
            assert abs(new_gap-old_gap*.70)<=3,(height,before,after)
            assert abs((after[1]-after[0])-(before[1]-before[0]))<=1
            assert abs((after[3]-after[2])-(before[3]-before[2]))<=1
    checks.append('Folded resource captions and values: 30% less ink gap at three heights and both densities, with glyph sizes preserved.')
