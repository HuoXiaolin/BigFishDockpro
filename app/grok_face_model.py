"""Shared expression poses and preferences for the GrokBot role and cursors."""
from colorsys import hls_to_rgb
from dataclasses import dataclass
import math


GROK_ROLE = 'builtin-grokbot'
GROKBOT_CURSORS = ('GrokBot · 黑色', 'GrokBot · 蓝色')
GROKBOT_CURSOR_CANVAS = 96  # Artwork coordinates, independent of the selected Windows size.
GROKBOT_CURSOR_EXTENT = 54  # An 18 px ball and an 18 px role mark at the standard 32 px size.
GROKBOT_CURSOR_BASE = 32  # Share the Windows baseline, including for application-owned cursors.

COLORS = {
    'black': ('黑色', '#000000', '#FFFFFF'),
    'brown': ('棕色', '#A27952', '#855C36'),
    'red': ('红色', '#FF3E51', '#E02135'),
    'orange': ('橙色', '#FF781C', '#FF6700'),
    'yellow': ('黄色', '#FFAF38', '#FF9800'),
    'green': ('绿色', '#00C972', '#009957'),
    'cyan': ('青色', '#00C3B0', '#00A592'),
    'blue': ('蓝色', '#2A92FE', '#0E74E0'),
    'violet': ('紫色', '#A97EFE', '#804EE0'),
    'magenta': ('洋红', '#FF5EB1', '#E02A88'),
    'gray': ('灰色', '#959595', '#777777'),
}


@dataclass(frozen=True)
class Scene:
    eyes: tuple = (1., 1.)
    gaze: tuple = (0., 0.)
    tilt: float = 0.
    mouth: float = 0.
    motion: str = 'breathe'
    effect: str = ''


# Keep the 39 states from the study as independent performances on the same ball.
SCENES = {
    'sleeping': Scene((.12, .12), (0, 2), mouth=.20, effect='rest'),
    'waking': Scene((1.29, 1.17), tilt=-9, motion='rise', effect='spark'),
    'idle': Scene(),
    'listening': Scene((1.12, .86), (2, 0), 12, motion='lean'),
    'thinking': Scene((.74, 1.05), (2, -2), -7, motion='lean', effect='thought'),
    'searching': Scene((1.15, 1.04), (2, -1), motion='scan'),
    'working': Scene((.76, .72), (0, 1), motion='nod'),
    'excited': Scene((1.26, 1.23), (0, -1), mouth=.85, motion='hop', effect='spark'),
    'surprised': Scene((1.38, 1.38), (0, -1), mouth=1.4, motion='rise', effect='pulse'),
    'suspicious': Scene((.44, .78), (2, 0), -8, motion='lean'),
    'angry': Scene((.51, .51), (0, 1), mouth=-1, motion='shiver'),
    'drowsy': Scene((.36, .31), (0, 2), -10, motion='nod'),
    'happy': Scene((.30, .30), mouth=.95, motion='rise'),
    'curious': Scene((1.20, .80), (-1, -1), 15, motion='lean'),
    'confused': Scene((.57, 1.05), (-2, 0), -15, mouth=-.45, motion='lean', effect='thought'),
    'bored': Scene((.38, .38), (3, 0), mouth=-.22, motion='lean'),
    'proud': Scene((.47, .47), (1, -2), -10, mouth=.60, motion='rise', effect='spark'),
    'shy': Scene((.88, .64), (-2, 2), -12, mouth=.29, motion='lean', effect='blush'),
    'sad': Scene((.53, .50), (0, 2), mouth=-.83, effect='tear'),
    'laughing': Scene((.23, .25), (0, -1), mouth=1.60, motion='giggle'),
    'scared': Scene((1.38, 1.23), (0, 1), mouth=1.45, motion='shiver'),
    'playful': Scene((1.05, .13), (-1, 0), 10, mouth=.75, motion='spin'),
    'celebrate': Scene((.38, .38), (0, -1), mouth=1.55, motion='hop', effect='burst'),
    'orbit': Scene((.96, .96), (0, -1), motion='scan', effect='orbit'),
    'radar': Scene((.73, .73), (1, 0), motion='scan', effect='radar'),
    'progress': Scene((.82, .82), (0, 1), motion='nod', effect='progress'),
    'spawning': Scene((1.28, 1.12), tilt=6, motion='pop', effect='burst'),
    'humming': Scene((1.04, .98), (1, 0), 7, motion='nod', effect='hum'),
    'loading': Scene((.90, .90), motion='breathe', effect='loading'),
    'dictating': Scene((1.05, .99), (0, 1), mouth=1.27, motion='nod', effect='voice'),
    'writing': Scene((.74, .74), (-2, 2), -9, motion='write', effect='ink'),
    'sending': Scene((1.12, .84), (3, 0), 9, motion='tug', effect='send'),
    'receiving': Scene((1.15, 1.04), (-2, 1), -8, motion='tug', effect='receive'),
    'uploading': Scene((.94, .94), (0, -3), motion='rise', effect='upload'),
    'notifying': Scene((1.18, 1.25), (0, -1), motion='pop', effect='pulse'),
    'alerting': Scene((1.30, 1.12), (0, 1), motion='shiver', effect='alert'),
    'dragging': Scene((1.06, .84), (2, 0), 9, motion='tug', effect='trail'),
    'bouncing': Scene((.51, .51), (0, 0), mouth=.58, motion='hop'),
    'powering-down': Scene((.13, .13), (0, 2), motion='rest', effect='rest'),
}

RAINBOW_BELTS = {
    # Rotation of the belt plane, depth, radius, starting phase and hue.
    'hum': ((-.62, .26, 1.08, .08, .77), (.72, .34, 1.10, .31, .47),
            (1.48, .24, 1.19, .56, .12), (-.47, .40, 1.22, .82, .28)),
    'loading': ((-.58, .48, 1.00, .04, .51), (-.58, .47, 1.13, .36, .82),
                (-.58, .44, 1.26, .69, .11)),
}


def rainbow_strokes(effect, radius, phase, strength):
    """Project short colored belts into paths in front of and behind the disk."""
    if strength < .045:
        return
    speed = .94 if effect == 'hum' else 1.52
    for roll, depth, scale, start, hue in RAINBOW_BELTS[effect]:
        head = math.tau * (start + phase * speed)
        span = 2.75 * (.74 + .26 * strength)
        arm = radius * scale
        sn, cs = math.sin(roll), math.cos(roll)
        previous = None
        for step in range(21):
            fraction = step / 20
            angle = head - span * (1. - fraction)
            u, v = arm * math.sin(angle), -arm * depth * math.cos(angle)
            point = (u*cs - v*sn, u*sn + v*cs)
            if previous is not None:
                rgb = hls_to_rgb((hue + .23*fraction + .08*phase) % 1., .55 + .14*fraction, .83)
                color = tuple(round(255*c) for c in (*rgb, strength))
                front = math.cos(angle - span/40) > 0
                width = (.13 + .115*fraction) * radius * (.55 + .45*strength)
                yield front, previous, point, color, width
            previous = point


NAMES = dict(zip(SCENES, (
    '睡眠', '醒来', '待机', '倾听', '思考', '搜索', '工作',
    '兴奋', '惊讶', '怀疑', '生气', '困倦', '开心', '好奇', '困惑',
    '无聊', '得意', '害羞', '难过', '大笑', '害怕', '俏皮', '庆祝',
    '环绕', '雷达', '进度', '出现', '哼唱', '加载', '听写', '书写',
    '发送', '接收', '上传', '提示', '警觉', '拖拽', '弹跳', '休眠',
)))

OPTIONS = {
    'face_grok_color': tuple((name, key) for key, (name, _, _) in COLORS.items()),
    'face_grok_mood': (('跟随互动轮换', 'auto'), *((name, key) for key, name in NAMES.items())),
}
DEFAULTS = {'face_grok_color': 'black', 'face_grok_mood': 'auto'}


def normalize(cfg, prefix, strict=False):
    for field, options in OPTIONS.items():
        key = f'{prefix}_{field}'
        value = cfg.get(key, DEFAULTS[field])
        if value not in tuple(option for _, option in options):
            if strict:
                raise ValueError('GrokBot 的颜色或表情设置无效。')
            value = DEFAULTS[field]
        cfg[key] = value
