"""Stationary Windows role marks, drawn around their actual pointing position."""
from functools import lru_cache
from math import cos, radians, sin, tau
from typing import NamedTuple

from PIL import Image, ImageDraw, ImageFilter, ImageOps
from grok_face_model import GROKBOT_CURSOR_EXTENT


# Anchor the arrow at the top left. Centered marks and nibs need room on the
# other side of the click point. All animations share the same ball center.
HOTSPOT = (1, 14)
OUTLINE = '#16191e'
PAPER = '#fffefb'


class Mark(NamedTuple):
    image: Image.Image
    clearance: Image.Image
    hotspot: tuple


@lru_cache(maxsize=32)
def role_mark(role, canvas, scale):
    mark = Image.new('RGBA', (canvas, canvas))
    draw = ImageDraw.Draw(mark)
    origin = canvas // 2

    def point(x, y):
        return (origin + round(x*scale), origin + round(y*scale))

    def polygon(vertices):
        coords = [point(*vertex) for vertex in vertices]
        draw.polygon(coords, fill=PAPER)
        draw.line([*coords, coords[0]], fill=OUTLINE, width=round(2.8*scale), joint='curve')

    def contour(start, curves):
        # Cubic outlines keep the short rounded wedge and curled fingers from
        # the supplied GrokBot-Soft-Pointer reference smooth at large DPI.
        vertices = [start]
        for a,b,end in curves:
            x,y = vertices[-1]
            for step in range(1,11):
                t = step/10
                u = 1-t
                vertices.append((u**3*x + 3*u*u*t*a[0] + 3*u*t*t*b[0] + t**3*end[0],
                                 u**3*y + 3*u*u*t*a[1] + 3*u*t*t*b[1] + t**3*end[1]))
        polygon(vertices)

    def strokes(paths, width=2.5):
        # Paint the outline of every branch before filling the junctions.
        for color, thickness in ((OUTLINE, width+3.2), (PAPER, width)):
            for path in paths:
                coords = [point(*vertex) for vertex in path]
                draw.line(coords, fill=color, width=round(thickness*scale), joint='curve')
                r = thickness*scale/2
                for x,y in coords:
                    draw.ellipse((x-r,y-r,x+r,y+r), fill=color)

    def ellipse(bounds, fill, outline=None, width=1):
        x1,y1,x2,y2 = bounds
        draw.ellipse((*point(x1,y1), *point(x2,y2)), fill=fill, outline=outline, width=round(width*scale))

    if role in ('Arrow', 'Help', 'AppStarting', 'alias', 'copy'):
        contour((0,.6), (
            ((0,-.9),(1.4,-1.1),(2.7,.1)), ((9,5.2),(16,11),(21,15.8)),
            ((22.5,17.1),(22.7,18.7),(21.9,20.5)), ((20.6,23.1),(19.2,26),(18.2,28)),
            ((17.3,29.8),(15.9,30),(14,29.5)), ((10.2,28.6),(5.8,27.5),(2.6,26.4)),
            ((.7,25.8),(0,24.5),(0,22.8)), ((0,16),(0,5),(0,.6))))
        if role == 'Help':
            strokes((((16,2),(18,.2),(21,.2),(23,2),(23,3.6),(20.4,6),(20.4,7.1)),), 1.8)
            ellipse((19,9.1,22,12.1), PAPER, OUTLINE, 1)
        elif role == 'copy':
            strokes((((21,9),(33,9)), ((27,3),(27,15))), 2.7)
        elif role == 'alias':
            strokes((((19,14),(19,10),(21,7),(32,7)), ((27,2),(32,7),(27,12))), 2.6)
    elif role == 'Wait':
        # The reference waiting cursor has an orbit around a dot.
        orbit = []
        for i in range(32):
            angle = tau*(.11+.86*i/31)
            u,v = 9*cos(angle),4.6*sin(angle)
            orbit.append((.8*u-.6*v,.6*u+.8*v))
        strokes((orbit,),1.65)
        ellipse((-2.7,-2.7,2.7,2.7), OUTLINE, PAPER, .9)
    elif role == 'Crosshair':
        strokes((((-10,0),(10,0)),((0,-10),(0,10))))
    elif role == 'IBeam':
        strokes((((0,-10),(0,10)),((-5,-10),(5,-10)),((-5,10),(5,10))))
    elif role == 'cell':
        polygon(((-3,-11),(3,-11),(3,-3),(11,-3),(11,3),(3,3),
                 (3,11),(-3,11),(-3,3),(-11,3),(-11,-3),(-3,-3)))
    elif role in ('col-resize','row-resize'):
        parts = (((0,-9),(0,9)), ((-4,0),(-13,0)), ((-9,-4),(-13,0),(-9,4)),
                 ((4,0),(13,0)), ((9,-4),(13,0),(9,4)))
        if role == 'row-resize':
            parts = tuple(tuple((y,x) for x,y in path) for path in parts)
        strokes(parts,1.9)
    elif role in ('zoom-in','zoom-out'):
        strokes((((5,6),(10,18)),),3.4)
        ellipse((-11,-11,10,10),PAPER,OUTLINE,2.3)
        draw.line((point(-6,0),point(5,0)),fill=OUTLINE,width=round(2.2*scale))
        if role == 'zoom-in':
            draw.line((point(0,-6),point(0,5)),fill=OUTLINE,width=round(2.2*scale))
    elif role == 'grab':
        contour((-8,2), (
            ((-11,-3),(-15,-2),(-14,1)), ((-13,5),(-9,12),(-5,15)),
            ((-2,17),(5,17),(8,14)), ((11,11),(12,7),(13,-1)),
            ((14,-6),(10,-7),(9,-3)), ((8,-1),(8,0),(7,2)),
            ((8,-4),(10,-12),(7,-12)), ((5,-13),(4,-9),(2,0)),
            ((2,-5),(4,-16),(0,-16)), ((-3,-17),(-3,-9),(-4,-1)),
            ((-5,-7),(-5,-14),(-9,-13)), ((-12,-12),(-8,-4),(-8,2))))
    elif role == 'grabbing':
        # The leading knuckle marks the drop point. Qt also uses this shape
        # for OLE drags, where the feedback pixmap is anchored at its top left.
        contour((0,.3), (
            ((2,-.4),(5,.2),(7,2.5)), ((9,.4),(12,1),(14,3.5)),
            ((17,1.8),(20,3),(21,5.8)), ((25,4.6),(28,7),(28,10)),
            ((28,16),(25,23),(20,26)), ((16,29),(9,29),(6,26)),
            ((4,24),(1,21),(.8,18)), ((.4,15),(2,13),(4.5,13)),
            ((4.5,9),(.1,5),(0,.3))))
        for x,y in ((7,3),(14,4),(21,6)):
            draw.line((point(x,y),point(x-1,y+6)),fill=OUTLINE,width=round(1.7*scale))
    elif role == 'NWPen':
        contour((-.8,1), (((-.8,1),(.5,-5.6),(1.9,-7.4)), ((4,-10),(17,-23),(19,-24.5)),
                           ((21,-26),(24,-24),(26,-22)), ((28,-20),(28,-18),(26,-16)),
                           ((24,-14),(12,-2.7),(9.2,-.3)), ((5.7,.2),(1.5,1),(-.8,1))))
        draw.line((point(2.2,-6.5),point(8.2,-.7)),fill=OUTLINE,width=round(1.5*scale))
    elif role == 'No':
        ellipse((-9,-9,9,9), PAPER, OUTLINE, 2)
        draw.line((point(-6,-6),point(6,6)), fill=OUTLINE, width=round(2.7*scale))
    elif role == 'UpArrow':
        polygon(((0,-.5),(10,11.5),(4,11.5),(4,22),(-4,22),(-4,11.5),(-10,11.5)))
    elif role.startswith('Size'):
        angles = {'SizeNS':(90,), 'SizeWE':(0,), 'SizeNWSE':(57,), 'SizeNESW':(-57,),
                  'SizeAll':(0,90)}
        paths = []
        for angle in angles[role]:
            c,s = cos(radians(angle)),sin(radians(angle))
            reach = 9 if role == 'SizeAll' else 10
            lines = (((-reach,0),(reach,0)), ((4-reach,-4),(-reach,0),(4-reach,4)),
                     ((reach-4,-4),(reach,0),(reach-4,4)))
            paths.extend(tuple((c*x-s*y,s*x+c*y) for x,y in vertices) for vertices in lines)
        strokes(paths, 2.1)
    elif role == 'Hand':
        contour((-.2,.4), (
            ((1.6,-.6),(4,0),(4.1,2.7)), ((4.1,5.5),(4.1,8),(4.1,11.4)),
            ((5.3,8.7),(8.2,8.3),(9.7,11.7)), ((11,9.4),(13.4,9.8),(14.6,13.2)),
            ((16.5,11.9),(19.4,14.1),(19.6,17)), ((20.2,21.4),(20,24),(18.3,26.8)),
            ((17.3,28.8),(16.2,30),(14.9,30.4)), ((12.2,30.8),(4,30.8),(2.2,30.2)),
            ((.6,29.6),(-4,22.8),(-7.2,19.3)), ((-9.8,16.1),(-9,13.6),(-6.4,13.3)),
            ((-4.6,13),(-3.2,15.2),(-2.1,16.1)), ((-2.1,10),(-2.1,4.4),(-2.1,2.1)),
            ((-2.1,1),(-1.3,.1),(-.2,.4))))
    elif role == 'Pin':
        contour((0,1), (((-3,-3),(-11,-12),(-11,-17)), ((-11,-23),(-6.3,-27),(0,-27)),
                        ((6.3,-27),(11,-23),(11,-17)), ((11,-12),(3,-3),(0,1))))
        ellipse((-3.8,-21.3,3.8,-13.7), OUTLINE)
    elif role == 'Person':
        ellipse((-5.8,-25.5,5.8,-13.9), PAPER, OUTLINE, 2)
        contour((-9,0), (((-9,-7),(-6,-10.7),(0,-10.7)), ((6,-10.7),(9,-7),(9,0)),
                         ((7,.5),(-7,.5),(-9,0))))
    else:
        raise ValueError(f'Unknown cursor role: {role}')
    left,top,right,bottom = mark.getbbox()
    factor = GROKBOT_CURSOR_EXTENT * scale / max(right-left,bottom-top)
    extent = (round((right-left)*factor),round((bottom-top)*factor))
    if role == 'Hand':
        extent = (round(extent[0]*.83),extent[1])
    symbol = mark.crop((left,top,right,bottom)).resize(extent,Image.Resampling.LANCZOS)
    # Move the mark and its hotspot together just far enough to fit its tip,
    # outline and antialiasing inside the frame, independently of the ball.
    ax,ay = (round((edge-origin)*length/span) for edge,length,span in
             zip((left,top),extent,(right-left,bottom-top)))
    preferred = (1,2) if role in ('Hand','grabbing') else HOTSPOT
    hotspot = tuple(max(base, -(start//scale)) for base,start in zip(preferred,(ax,ay)))
    offset = hotspot[0]*scale+ax, hotspot[1]*scale+ay
    if offset[0]+symbol.width>canvas or offset[1]+symbol.height>canvas:
        raise ValueError(f'{role} does not fit around its native hotspot')
    # Centered strokes can cover an odd number of pixels at the native hotspot.
    # Fit the visible half-alpha contour on the same grid used by native_frame.
    size = canvas // scale
    for phase in range(scale):
        mark = Image.new('RGBA',(canvas,canvas))
        mark.paste(symbol,(offset[0]+phase,offset[1]+phase))
        alpha = ImageOps.expand(mark.getchannel('A'), border=scale)
        start = scale / 2
        ink = alpha.resize((size,size), Image.Resampling.LANCZOS,
                           box=(start,start,start+canvas,start+canvas))
        x0,y0,x1,y1 = ink.point(lambda a: 255 if a >= 128 else 0).getbbox()
        if max(x1-x0,y1-y0) == GROKBOT_CURSOR_EXTENT:
            break
    else:
        raise ValueError(f'{role} has an incorrect native span')
    clearance = mark.getchannel('A').filter(ImageFilter.MaxFilter(2*scale+1))
    return Mark(mark, clearance, hotspot)
