"""Build two local animated Windows pointer schemes with a round, original character."""
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import struct
import sys
import zlib

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFont, ImageOps


PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'app'))
from grok_face_model import (COLORS, GROKBOT_CURSORS, GROKBOT_CURSOR_BASE, GROKBOT_CURSOR_CANVAS,
                             GROKBOT_CURSOR_EXTENT, RAINBOW_BELTS, SCENES, rainbow_strokes)
from grok_cursor_operations import OPERATIONS, operation_file
from soft_pointer_marks import role_mark

ROOT = PROJECT / '鼠标样式'
DESIGN_SIZE = GROKBOT_CURSOR_CANVAS
# Keep the design resolution first for readers that request the default image.
# USER32 can select another resolution when Windows cursor magnification is active.
SIZES = (DESIGN_SIZE, 32, 40, 48, 64, 16, 24, 128, 144, 192)
SUPERSAMPLE = 4
CANVAS = DESIGN_SIZE * SUPERSAMPLE
FRAME_BORDER = 1 + math.ceil(.75*CANVAS/min(SIZES))
ORB_CENTER = 58
ORB_POSITION = (68, 66)
ORB_SHIFT = tuple(v-ORB_CENTER for v in ORB_POSITION)
ORB_RADIUS = 13.5
ORB_DIAMETER = GROKBOT_CURSOR_EXTENT
ORB_SCALE = ORB_DIAMETER / (2 * ORB_RADIUS)
STROKE_UNIT = SUPERSAMPLE * ORB_SCALE
SILVER = ImageColor.getrgb('#f3efe6')


@dataclass(frozen=True)
class Finish:
    name: str
    fill: tuple
    detail: tuple


FINISHES = {
    'Black': Finish(GROKBOT_CURSORS[0], ImageColor.getrgb(COLORS['black'][1]), (162, 155, 146)),
    'Blue': Finish(GROKBOT_CURSORS[1], ImageColor.getrgb(COLORS['blue'][1]), (85, 166, 255)),
}


ROLES = {
    'Arrow': ('普通', ('humming', 'idle', 'curious', 'bored', 'drowsy', 'sleeping', 'waking', 'playful')),
    'Help': ('帮助', ('listening', 'thinking', 'confused')),
    'AppStarting': ('后台忙', ('loading', 'spawning', 'working', 'uploading')),
    'Wait': ('等待', ('loading', 'orbit', 'progress', 'powering-down')),
    'Crosshair': ('精确定位', ('radar', 'searching')),
    'IBeam': ('文本', ('dictating', 'listening')),
    'NWPen': ('手写', ('writing', 'working')),
    'No': ('不可用', ('alerting', 'suspicious', 'angry', 'scared', 'sad')),
    'SizeNS': ('纵向调整', ('dragging', 'bouncing')),
    'SizeWE': ('横向调整', ('dragging', 'bouncing')),
    'SizeNWSE': ('斜向调整', ('dragging', 'sending')),
    'SizeNESW': ('反斜调整', ('dragging', 'receiving')),
    'SizeAll': ('移动', ('dragging', 'bouncing', 'receiving')),
    'UpArrow': ('备用选择', ('sending', 'uploading')),
    'Hand': ('链接', ('happy', 'excited', 'surprised', 'laughing', 'celebrate')),
    'Pin': ('位置', ('notifying', 'searching')),
    'Person': ('人员', ('shy', 'proud')),
}

AXES = {
    'SizeNS': (0., 1.),
    'SizeWE': (1., 0.),
    'SizeNWSE': (.707, .707),
    'SizeNESW': (.707, -.707),
    'SizeAll': (1., 0.),
    'UpArrow': (0., -1.),
}
AIMED = {*AXES, 'IBeam', 'Crosshair', 'NWPen'}
BUSY = {'AppStarting', 'Wait'}
# The eyes complement the stationary pointing marks.
ROLE_EYES = {
    'Help': (1.06, .64), 'AppStarting': (1.04, 1.04), 'Wait': (.88, .88),
    'Crosshair': (.72, .72), 'IBeam': (1.36, 1.36), 'NWPen': (.76, 1.05),
    'No': (.40, .40), 'SizeAll': (1.15, 1.15), 'Hand': (.66, .66),
    'Pin': (.81, 1.07), 'Person': (1.05, .81),
}
ROLE_TILT = {'Crosshair': 0., 'IBeam': 0., 'NWPen': -32., 'SizeNS': 90., 'SizeWE': 0.,
             'SizeNWSE': 45., 'SizeNESW': -45., 'UpArrow': -90.}


def mix(start, end, amount):
    return start + (end-start) * amount


def ease(amount):
    amount = min(1., max(0., amount))
    return amount * amount * (3. - 2. * amount)


def pixel(point):
    return tuple(round(ORB_CENTER*SUPERSAMPLE + (v-ORB_CENTER)*STROKE_UNIT) for v in point)


def box(x, y, rx, ry=None):
    ry = rx if ry is None else ry
    return pixel((x-rx, y-ry, x+rx, y+ry))


def line(draw, points, ink, width):
    coords = [pixel(point) for point in points]
    draw.line(coords, fill=ink, width=max(1, round(width*STROKE_UNIT)), joint='curve')
    for x, y in (points[0], points[-1]):
        draw.ellipse(box(x,y,width/2), fill=ink)


def motion(scene, role, t, energy):
    angle = math.tau*t
    sine = math.sin(angle)
    radius = .5*sine
    x = y = turn = glance = 0.
    axis_x, axis_y = AXES.get(role, (1., 0.))
    if scene.motion in ('lean', 'scan', 'tug', 'write'):
        distance = {'lean':1.35,'scan':.65,'tug':3.,'write':1.8}[scene.motion] * sine
        x, y = distance*axis_x, distance*axis_y
        glance = 1.9 * sine
    elif scene.motion in ('hop', 'giggle', 'rise', 'pop'):
        lift = math.sin(math.pi*t) if scene.motion!='giggle' else abs(math.sin(2*angle))
        x, y = -axis_y*2.9*lift, -axis_x*2.9*lift
        radius += (1.3 if scene.motion=='pop' else .56)*lift
    elif scene.motion == 'nod':
        y = 1.15*sine
        turn = 8*sine
    elif scene.motion == 'shiver':
        x, turn = .95*math.sin(3*angle), 10*math.cos(2*angle)
    elif scene.motion == 'spin':
        turn = 360*ease(t)
        x, y = 1.4*sine, 1.4*math.sin(math.pi*t)
    elif scene.motion == 'rest':
        radius -= 1.35
    if role in AIMED:
        x *= .75
        y *= .75
    return x*energy, y*energy, radius*energy, turn, glance


def paint_face(draw, role, scene, x, y, radius, t, energy, turn, glance, drift):
    # A low-motion blink uses the same eyes as the expressive clips.
    blink = ease(1. - abs(t-.53)/.13) if scene is SCENES['idle'] else 0.
    gaze_x, gaze_y = scene.gaze
    theta = math.radians(ROLE_TILT.get(role, -13.) + scene.tilt*energy + turn)
    sn, cs = math.sin(theta), math.cos(theta)
    scale = radius/18.

    def face_point(a, b):
        u = a + (0. if role in AIMED else 3.5) + (gaze_x+glance)*energy
        v = b - 2.0 + gaze_y*energy
        return x+scale*(u*cs-v*sn)+drift[0], y+scale*(u*sn+v*cs)+drift[1]

    base = ROLE_EYES.get(role, (1., 1.))
    for side, start, opening in zip((-1, 1), base, scene.eyes):
        opening = mix(start, opening, energy)*(1.-.90*blink)
        eye_x = side * (3.8 if role=='IBeam' else 4.5)
        if opening <= .37:
            arch = (.85 if scene.mouth>.25 else -.42)*scale
            points = [face_point(eye_x+dx,-.65+arch*(1-dx*dx/7.3))
                      for dx in (-2.6,-1.7,-.8,0.,.8,1.7,2.6)]
            line(draw,points,SILVER,1.85*scale)
            continue
        eye = []
        for step in range(22):
            a = math.tau*step/22
            u,w = math.cos(a)*2.15, math.sin(a)*3.48*opening
            if scene is SCENES['angry']:
                w += u*side*.37*energy
            eye.append(pixel(face_point(eye_x+u,-.65+w)))
        draw.polygon(eye,fill=SILVER)


def paint_belts(rear, front, name, x, y, radius, t, energy):
    for ahead, start, end, ink, width in rainbow_strokes(name, radius, t, energy):
        line(front if ahead else rear, ((x+start[0], y+start[1]), (x+end[0], y+end[1])), ink, width)
    if name == 'hum':
        for side in (-1, 1):
            cx = x + side * (radius + 3.2)
            cy = y + math.sin(math.tau*t + side)*radius*.24
            front.ellipse(box(cx, cy, 1.12), fill=(255, 162, 104, round(255*energy)))


def paint_effect(draw, name, role, x, y, radius, t, energy, finish):
    if not name or energy < .045:
        return
    ink = (*finish.detail, round(226*energy))
    faint = (*finish.detail, round(75*energy))
    track = radius + 4.1
    angle = 360*t
    if name in ('orbit','radar','progress','pulse','alert'):
        if name in ('pulse','alert'):
            pulse = (t*2 if name=='alert' else t) % 1.
            draw.ellipse(box(x,y,radius+2.5+5*pulse),outline=ink,width=round(1.25*STROKE_UNIT))
            return
        ring = box(x,y,track)
        draw.ellipse(ring,outline=faint,width=round(STROKE_UNIT))
        if name == 'progress':
            start, end = -90, -90 + max(10, 355*ease(t))
        elif name == 'radar':
            start, end = angle-60, angle
            a = math.radians(end)
            outer = x+track*math.cos(a), y+track*math.sin(a)
            inner = x+(radius-2)*math.cos(a), y+(radius-2)*math.sin(a)
            line(draw,(inner,outer),ink,1.35)
        else:
            start, end = angle, angle + (28 if name=='orbit' else 95)
        draw.arc(ring,start,end,fill=ink,width=round(1.95*STROKE_UNIT))
        a = math.radians(end)
        draw.ellipse(box(x+track*math.cos(a),y+track*math.sin(a),1.28),fill=ink)
    elif name in ('send','receive','upload','trail','ink'):
        dx, dy = AXES.get(role, (1.,0.))
        if name == 'upload':
            dx, dy = 0., -1.
        elif name in ('ink','trail'):
            dx, dy = (-.7,.7) if name=='ink' else (-dx,-dy)
        for i in range(3):
            q = (t*1.45+i*.27)%1.
            if name == 'receive':
                q = 1.-q
            reach = radius + 1.6 + q*5.1
            pos = x+dx*reach, y+dy*reach
            draw.ellipse(box(*pos,1.33-q*.55),fill=ink if i<2 else faint)
    elif name in ('spark','burst','rest','thought','blush','tear','voice'):
        if name in ('spark','burst'):
            for i in range(6 if name=='burst' else 3):
                a = (i*1.11+t*.84)-2.1
                dist = radius+2.2+4.*ease(t)
                draw.ellipse(box(x+dist*math.cos(a),y+dist*math.sin(a),1.45),fill=ink)
        elif name == 'voice':
            for i in range(3):
                px, py = x+radius-1+i*2.2, y-radius*.70
                h = .9+1.65*abs(math.sin(math.tau*t+i*.83))
                line(draw,((px,py-h),(px,py+h)),ink,1.3)
        elif name == 'blush':
            for side in (-1,1):
                draw.ellipse(box(x+side*radius*.54,y+radius*.31,2.0,1.05),fill=faint)
        elif name == 'tear':
            draw.ellipse(box(x+radius*.39,y+radius*(.18+.37*t),1.15,1.68),fill=ink)
        else:
            for i in range(2):
                draw.ellipse(box(x+radius*.72+i*3.4,y-radius*.73-i*3.3,
                                 1.2+.42*math.sin(math.tau*t+i)),fill=ink)


@lru_cache(maxsize=1)
def effect_margin():
    # Feather particles and rings before the native cursor canvas clips them.
    def edge(distance):
        return [round(255*ease((min(i+distance,CANVAS-1-i-distance)/SUPERSAMPLE-.8)/1.7)) for i in range(CANVAS)]
    horizontal,vertical = (edge(delta*SUPERSAMPLE) for delta in ORB_SHIFT)
    mask = Image.new('L',(CANVAS,CANVAS))
    mask.putdata([min(x,y) for y in vertical for x in horizontal])
    return mask


@dataclass
class FrameArt:
    fill: tuple
    rear: Image.Image | None
    front: Image.Image
    eyes: Image.Image


def place_layer(image, mark):
    shifted = Image.new('RGBA',image.size)
    shifted.paste(image,tuple(delta*SUPERSAMPLE for delta in ORB_SHIFT))
    image = shifted
    image.putalpha(ImageChops.subtract(image.getchannel('A'), mark.clearance))
    return ImageOps.expand(image, border=FRAME_BORDER)


def draw_frame(role, scene, t, finish):
    x = y = ORB_CENTER
    energy = ease(4.*min(t,1.-t))
    dx,dy,grow,turn,glance = motion(scene,role,t,energy)
    radius = ORB_RADIUS + grow*.58
    mark = role_mark(role,CANVAS,SUPERSAMPLE)
    front = Image.new('RGBA',mark.image.size)
    rear = None
    if scene.effect:
        margin = effect_margin()
        if scene.effect in RAINBOW_BELTS:
            rear = Image.new('RGBA',front.size)
            paint_belts(ImageDraw.Draw(rear),ImageDraw.Draw(front),scene.effect,x,y,radius,t,energy)
            rear.putalpha(ImageChops.multiply(rear.getchannel('A'),margin))
            rear = place_layer(rear,mark)
        else:
            paint_effect(ImageDraw.Draw(front),scene.effect,role,x,y,radius,t,energy,finish)
        front.putalpha(ImageChops.multiply(front.getchannel('A'),margin))
    eyes = Image.new('RGBA',front.size)
    paint_face(ImageDraw.Draw(eyes),role,scene,x,y,radius,t,energy,turn,glance,(dx*.6,dy*.6))
    return FrameArt(finish.fill,rear,place_layer(front,mark),place_layer(eyes,mark))


@lru_cache(maxsize=(len(ROLES)+len(OPERATIONS))*len(SIZES))
def ball_coverage(role, size, crop):
    mark = role_mark(role,CANVAS,SUPERSAMPLE)
    dx,dy = (n*SUPERSAMPLE for n in ORB_SHIFT)
    x0,y0,x1,y1 = box(ORB_CENTER,ORB_CENTER,ORB_RADIUS)
    mask = Image.new('L',mark.image.size)
    # Pillow includes both endpoints. A one-sample inset preserves the original
    # center and visible diameter when the outline is replaced by opaque fill.
    ImageDraw.Draw(mask).ellipse((x0+dx+1,y0+dy+1,x1+dx-1,y1+dy-1),fill=255)
    mask = ImageOps.expand(ImageChops.subtract(mask,mark.clearance),border=FRAME_BORDER)
    # Integrate the contour over a native pixel. A positive tent filter keeps a
    # monotone transition on shallow arcs without introducing an outline color.
    return mask.resize((size,size),Image.Resampling.BILINEAR,box=crop)


@lru_cache(maxsize=(len(ROLES)+len(OPERATIONS))*len(SIZES))
def native_mark(role,size):
    mark=role_mark(role,CANVAS,SUPERSAMPLE)
    anchor=mark.hotspot
    hotspot = tuple(value*size//DESIGN_SIZE for value in anchor)
    # Move the whole drawing by at most half a native pixel so the nib/finger
    # lands on the center of its clickable pixel at every size, including 16 px.
    x,y = (FRAME_BORDER+(value-(hot+.5)*DESIGN_SIZE/size)*SUPERSAMPLE for value,hot in zip(anchor,hotspot))
    image=ImageOps.expand(mark.image,border=FRAME_BORDER)
    desired=round(ORB_DIAMETER*size/DESIGN_SIZE)
    for phase in (0.,.24,-.24):
        shift=phase*CANVAS/size
        # A nonnegative filter keeps antialiasing contiguous with the nib and
        # avoids dark ringing several pixels outside a high-contrast diagonal.
        frame=image.resize((size,size),Image.Resampling.HAMMING,box=(x+shift,y+shift,x+CANVAS+shift,y+CANVAS+shift))
        if phase==0.:aligned=frame
        left,top,right,bottom=frame.getchannel('A').point(lambda a:255 if a>=128 else 0).getbbox()
        if max(right-left,bottom-top)==desired and frame.getpixel(hotspot)[3]>=128:
            return hotspot,frame
    return hotspot,aligned


def native_frame(art, size, role):
    # Snap the ball center independently of each role's pointing tip so that
    # an even-diameter disk covers the same pixels when Windows changes roles.
    k=size/DESIGN_SIZE
    phase=(round(ORB_DIAMETER*k)%2)/2
    cx,cy=(round(value*k-phase)+phase for value in ORB_POSITION)
    x,y=(FRAME_BORDER+(value-center/k)*SUPERSAMPLE for value,center in zip(ORB_POSITION,(cx,cy)))
    crop=(x,y,x+CANVAS,y+CANVAS)
    dims = (size,size)
    image = art.rear.resize(dims,Image.Resampling.LANCZOS,box=crop) if art.rear is not None else Image.new('RGBA',dims)
    # Only coverage varies at a bare edge. Filtering RGB along with alpha can
    # create a pale fringe even on an opaque, single-color source disk.
    ball = Image.new('RGBA',dims,art.fill)
    coverage = ball_coverage(role,size,crop)
    ball.putalpha(coverage)
    image.alpha_composite(ball)
    image.alpha_composite(art.front.resize(dims,Image.Resampling.LANCZOS,box=crop))
    # At 16 px the eye filter can reach the opposite side of the small
    # disk. Keep its ink inside the opaque body while effects can pass outside.
    eyes = art.eyes.resize(dims,Image.Resampling.LANCZOS,box=crop)
    interior = coverage.point(lambda alpha: 255 if alpha == 255 else 0)
    eyes.putalpha(ImageChops.multiply(eyes.getchannel('A'),interior))
    image.alpha_composite(eyes)
    hotspot,mark=native_mark(role,size)
    image.alpha_composite(mark)
    return hotspot, image


def cursor_png(frame):
    # Stable scanlines and Huffman codes let the outer solid XZ archive share
    # the stationary artwork across frames. Windows still reads ordinary RGBA PNGs.
    def png_chunk(tag, payload):
        content = tag + payload
        return struct.pack('>I', len(payload)) + content + struct.pack('>I', zlib.crc32(content))

    width, height = frame.size
    pixels = frame.tobytes()
    stride = width * 4
    rows = b''.join(b'\0' + pixels[i:i+stride] for i in range(0, len(pixels), stride))
    encoder = zlib.compressobj(9, zlib.DEFLATED, zlib.MAX_WBITS, 8, zlib.Z_FIXED)
    data = encoder.compress(rows) + encoder.flush()
    header = struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + png_chunk(b'IHDR', header) + png_chunk(b'IDAT', data) + png_chunk(b'IEND', b'')


def cursor_frame(image, role):
    header = struct.pack('<HHH',0,2,len(SIZES))
    directory = bytearray()
    payload = bytearray()
    for size in SIZES:
        hot,frame = native_frame(image,size,role)
        png = cursor_png(frame)
        x,y = hot
        directory += struct.pack('<BBBBHHII',size,size,0,0,x,y,len(png),6+16*len(SIZES)+len(payload))
        payload += png
    return header+directory+payload


def chunk(tag, data):
    return struct.pack('<4sI', tag,len(data)) + data + (b'\0' if len(data)%2 else b'')


class Animation:
    def __init__(self, role):
        self.role = role
        self.images = []
        self.index = {}
        self.steps = []
        self.rates = []

    def add(self, image, ticks):
        frame = cursor_frame(image, self.role)
        if frame not in self.index:
            self.index[frame] = len(self.images)
            self.images.append(frame)
        step = self.index[frame]
        if self.steps and self.steps[-1] == step:
            self.rates[-1] += ticks
        else:
            self.steps.append(step)
            self.rates.append(ticks)

    def bytes(self):
        # Windows measures animation timing in sixtieths of a second.
        header = struct.pack('<9I',36,len(self.images),len(self.steps),0,0,32,1,3,3)
        rates = struct.pack(f'<{len(self.rates)}I',*self.rates)
        seq = struct.pack(f'<{len(self.steps)}I',*self.steps)
        frames = b'fram' + b''.join(chunk(b'icon',frame) for frame in self.images)
        return chunk(b'RIFF',b'ACON'+chunk(b'anih',header)+chunk(b'rate',rates)
                     +chunk(b'seq ',seq)+chunk(b'LIST',frames))


def make_animation(role, finish):
    animation = Animation(role)
    neutral = draw_frame(role,SCENES['idle'],0.,finish)
    animation.add(neutral,20 if role=='Arrow' else 3)
    for name in ROLES[role][1]:
        scene = SCENES[name]
        fast = scene.motion in ('hop','pop','giggle','shiver','spin') or role in BUSY or name == 'humming'
        steps,rate = (17,3) if fast else (12,4)
        if name == 'humming':
            rate = 5
        for step in range(1,steps):
            ticks = rate
            if step == steps//2 and name in ('sleeping','sad','bored','drowsy','thinking','curious','powering-down'):
                ticks += 13
            animation.add(draw_frame(role,scene,step/steps,finish),ticks)
        animation.add(neutral,13 if role=='Arrow' else 5)
    return animation


def make_operations(folder, finish):
    for role, (_, mood) in OPERATIONS.items():
        animation = Animation(role)
        animation.add(draw_frame(role,SCENES['idle'],0.,finish),24)
        for step in range(1,12):
            animation.add(draw_frame(role,SCENES[mood],step/12,finish),5)
        (folder/operation_file(role)).write_bytes(animation.bytes())


def make_scheme(key, finish):
    folder = ROOT / f'GrokBot-{key}'
    folder.mkdir(exist_ok=True)
    lines = [f'name={finish.name}',f'canvas={GROKBOT_CURSOR_BASE}']
    total = frames = 0
    for role in ROLES:
        name = f'{role.lower()}.ani'
        timeline = make_animation(role,finish)
        data = timeline.bytes()
        (folder/name).write_bytes(data)
        lines.append(f'{role}={name}')
        total += len(data)
        frames += len(timeline.images)
    make_operations(folder,finish)
    (folder/'pack.ini').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    (folder/'作者与来源.txt').write_text(
        'GrokBot 指针 / BigFishDockpro 本地方案\n'
        f'100% 时使用 Windows 标准 {GROKBOT_CURSOR_BASE} 像素画布。球直径和符号最长边各约 18 像素。\n'
        '17 种 Windows 指针与 9 种 Dock 补充操作使用同一球形、比例和热点定位方式。\n'
        '动态表情参考 grok-icon-study，球体、眼形和彩虹绕带均以代码绘制。参考资料归原权利人。\n'
        'https://github.com/blessonism/grok-icon-study/blob/b7e6cd48db4eeba13271c653c38e1ad0f48037b4/README.md\n',
        encoding='utf-8')
    print(f'{key}: {len(ROLES)} roles / {frames} unique frames / {total:,} bytes')


def make_preview():
    width,height = 1000,704
    sheet = Image.new('RGB',(width,height),'#edf1f7')
    layout = ImageDraw.Draw(sheet)
    font_path = Path('C:/Windows/Fonts/msyh.ttc')
    try:
        heading = ImageFont.truetype(str(font_path),27)
        caption = ImageFont.truetype(str(font_path),14)
        subtitle = '左黑右蓝，全部按 100% 显示。标准 32 像素画布，球和操作符号各约 18 像素。'
        title = 'GrokBot 指针'
        captions = ('待机', '哼唱 · humming', '加载 · loading')
    except OSError:
        heading = ImageFont.load_default()
        caption = heading
        title,subtitle = 'GrokBot cursors','Black on the left, blue on the right.'
        captions = ('Idle', 'Humming', 'Loading')
    layout.text((25,14),title, fill='#18243b',font=heading)
    layout.text((25,54),subtitle,fill='#405173',font=caption)
    for i,(role,state,phase) in enumerate((('Arrow','idle',0.),('Arrow','humming',.24),('Wait','loading',.48))):
        x = 20+i*322
        layout.rounded_rectangle((x,80,x+315,216),7,fill='#ffffff')
        layout.text((x+8,85),captions[i],fill='#18243b',font=caption)
        for column,finish in enumerate(FINISHES.values()):
            left = x+7+column*153
            background = ('#dce5f4','#202b41')[column]
            layout.rounded_rectangle((left,110,left+148,209),5,fill=background)
            _,frame = native_frame(draw_frame(role,SCENES[state],phase,finish),GROKBOT_CURSOR_BASE,role)
            sheet.paste(frame,(left+(148-frame.width)//2,110+(100-frame.height)//2),frame)
    for i,(role,(label,scenes)) in enumerate(ROLES.items()):
        x,y = 20+(i%6)*161,228+(i//6)*156
        layout.rounded_rectangle((x,y,x+154,y+145),7,fill='#ffffff')
        layout.text((x+8,y+4),label if font_path.is_file() else role,fill='#18243b',font=caption)
        for row,bg in enumerate(('#dce5f4','#202b41')):
            layout.rounded_rectangle((x+7,y+28+row*55,x+146,y+79+row*55),5,fill=bg)
            for column,finish in enumerate(FINISHES.values()):
                _,frame = native_frame(draw_frame(role,SCENES[scenes[0]],.40,finish),GROKBOT_CURSOR_BASE,role)
                sheet.paste(frame,(x+18+column*67,y+30+row*55),frame)
    sheet.save(ROOT/'GrokBot-指针预览.png')


if __name__ == '__main__':
    assert {scene for _, scenes in ROLES.values() for scene in scenes} == SCENES.keys()
    for key,finish in FINISHES.items():
        make_scheme(key,finish)
    make_preview()
