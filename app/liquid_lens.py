"""Screen-space lens for the Qt raster painter, in widget-local logical pixels."""
from collections import deque
from math import atan2, cos, hypot, pi, sin

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import (QBrush, QColor, QLinearGradient, QPainter, QPainterPath,
                         QPen, QPixmap, QPixmapCache, QPolygonF, QRadialGradient, QTransform)


# Qt owns the pixel budget and can evict images. Only small geometry keys live here.
_recent = deque(maxlen=12)
_candidates = deque(maxlen=8)
_faces = deque(maxlen=24)
_meshes = deque(maxlen=6)
_MESH_CELL_BUDGET = 768
_normals8 = tuple((cos(i*pi/4), sin(i*pi/4)) for i in range(8))
_dock_textures = deque(maxlen=4)


def _normals(points):
    """Inward normals of the actual silhouette, including dragged capsule shapes."""
    edges = list(zip(points, points[1:] + points[:1]))
    winding = 1 if sum(a.x()*b.y() - b.x()*a.y() for a, b in edges) > 0 else -1
    normals = []
    for a, b in edges:
        dx, dy = b.x() - a.x(), b.y() - a.y()
        scale = winding / max(.0001, hypot(dx, dy))
        normals.append(QPointF(-dy * scale, dx * scale))
    return [(before + after) / max(.65, 1 + QPointF.dotProduct(before, after))
            for before, after in zip(normals[-1:] + normals[:-1], normals)]


def _contour_cells(outline, depth, strength, available):
    points = list(outline)
    if points and points[-1] == points[0]:
        points.pop()
    if len(points) < 3:
        return
    normals = _normals(points)
    previous_src = previous_dst = None
    # Neighbouring patches share vertices. The continuous displacement falls to
    # zero with a horizontal tangent where the curved shoulder meets the flat face.
    for fraction in (0., .14, .36, .65, 1.):
        distance = depth * fraction
        offset = depth * .53 * strength * (1 - fraction) ** 1.6
        dst = [point + normal * distance for point, normal in zip(points, normals)]
        src = [vertex + normal * offset for vertex, normal in zip(dst, normals)]
        if previous_dst is not None:
            for j in range(len(points)):
                i = j - 1
                target = QPolygonF([previous_dst[i], previous_dst[j], dst[j], dst[i]])
                sample = QPolygonF([previous_src[i], previous_src[j], src[j], src[i]])
                if not available.contains(sample.boundingRect()):
                    # A partially clipped capture has no neighbouring pixels on
                    # that side. Keep its aligned sample instead of tiling it.
                    continue
                transform = QTransform()
                if QTransform.quadToQuad(sample, target, transform):
                    yield transform, target
        previous_src, previous_dst = src, dst


def _mesh(path, rect, crop, ratio, strength):
    # A moving window reads new pixels but retains exactly the same optical mesh.
    key = (crop.getRect(), ratio, strength)
    for identity, contour, cells in _meshes:
        if identity == key and contour == path:
            return cells
    depth = min(8., .16 * min(rect.width(), rect.height())) * ratio
    to_crop = QTransform(ratio, 0, 0, ratio, -crop.x(), -crop.y())
    available = QRectF(0, 0, crop.width(), crop.height())
    cells = [cell for outline in path.toSubpathPolygons(to_crop)
             for cell in _contour_cells(outline, depth, strength, available)]
    if len(cells) <= _MESH_CELL_BUDGET:
        total = len(cells) + sum(len(entry[2]) for entry in _meshes)
        while total > _MESH_CELL_BUDGET:
            total -= len(_meshes.popleft()[2])
        _meshes.append((key, QPainterPath(path), cells))
    return cells


def _dock_shoulder(frame, path, crop, texture, depth, strength):
    # The Dock outline is clockwise. Batch neighbouring edges with similar
    # inward normals so Qt can texture a whole curved lip in one raster call.
    runs = [QPainterPath() for _ in _normals8]
    ratio = texture.devicePixelRatioF()
    for outline in path.toSubpathPolygons(QTransform.fromScale(ratio, ratio)):
        if outline.count() < 3:
            continue
        a = outline[0]
        previous = -1
        for b in list(outline)[1:]:
            dx, dy = b.x()-a.x(), b.y()-a.y()
            if abs(dx) + abs(dy) < .001:
                continue
            direction = round(atan2(dx, -dy) * (4/pi)) % 8
            run = runs[direction]
            if direction != previous:
                run.moveTo(a)
            run.lineTo(b)
            previous, a = direction, b
    warp = QPainter(frame)
    # Adjacent samples differ by less than a pixel through most of the lip;
    # sample the texture smoothly and antialias the final silhouette only.
    warp.setRenderHint(QPainter.SmoothPixmapTransform)
    warp.setCompositionMode(QPainter.CompositionMode_Source)
    warp.translate(-crop.x(), -crop.y())
    # Paint the low-displacement interior first. Each narrower stroke replaces
    # its outer edge with an aligned sample from farther along the same normal.
    # The caller clips the completed, opaque wallpaper once at device DPI.
    pen = QPen()
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    brush = QBrush(_physical_texture(texture))
    for reach, middle in ((.84,.72),(.60,.50),(.40,.315),(.23,.16),(.09,.045)):
        pen.setWidthF(2 * depth * reach)
        offset = depth * .53 * strength * (1-middle)**1.6
        for run, (nx, ny) in zip(runs, _normals8):
            if not run.isEmpty():
                brush.setTransform(QTransform.fromTranslate(-nx*offset, -ny*offset))
                pen.setBrush(brush)
                warp.strokePath(run, pen)
    warp.end()


def _physical_texture(texture):
    if texture.devicePixelRatioF() == 1.:
        return texture
    key = texture.cacheKey()
    for identity, cache in _dock_textures:
        if identity == key:
            cached = QPixmapCache.find(cache)
            if cached is not None:
                return cached
    pixels = QPixmap(texture)
    pixels.setDevicePixelRatio(1.)
    _dock_textures.append((key, QPixmapCache.insert(pixels)))
    return pixels


def draw_backdrop(painter, path, rect, texture, strength, *, dock_rim=False, cache_frame=True, sample_rect=None):
    """Draw one aligned sample, with only the narrow shoulder optically displaced."""
    ratio = texture.devicePixelRatioF()
    bounds = QRectF(rect.x()*ratio, rect.y()*ratio, rect.width()*ratio, rect.height()*ratio)
    crop = bounds.toAlignedRect().intersected(texture.rect())
    if crop.isEmpty():
        return
    depth = min(8., .16 * min(rect.width(), rect.height()))
    if sample_rect is not None and crop == bounds.toAlignedRect():
        visible = QRectF(sample_rect.x()*ratio, sample_rect.y()*ratio,
                         sample_rect.width()*ratio, sample_rect.height()*ratio).toAlignedRect().intersected(crop)
        if visible.isEmpty():
            return
        if visible.width()*visible.height() < .85*crop.width()*crop.height():
            # The kernel reads the complete source and silhouette. Limit only
            # its destination, including fractional-DPI samples on a patch seam.
            from dock_refraction import refracted_crop
            partial = refracted_crop(texture, visible, path, depth, strength)
            if partial is not None:
                partial.setDevicePixelRatio(ratio)
                painter.drawPixmap(QPointF(visible.x()/ratio, visible.y()/ratio), partial)
                return
    dest = QRectF(crop.x()/ratio, crop.y()/ratio, crop.width()/ratio, crop.height()/ratio)
    key = (texture.cacheKey(), crop.getRect(), ratio, strength, dock_rim)
    remember = False
    if cache_frame:
        for identity, contour, cache in _recent:
            if identity == key and contour == path:
                cached = QPixmapCache.find(cache)
                if cached is not None:
                    painter.drawPixmap(dest, cached, QRectF(cached.rect()))
                    return
                break
        # A moving contour is usually painted only once. Admit a frame after
        # its geometry and source actually repeat so it cannot evict static glass.
        remember = any(identity == key and contour == path for identity, contour in _candidates)
        if not remember:
            _candidates.append((key, QPainterPath(path)))

    frame = None
    if crop == bounds.toAlignedRect():
        from dock_refraction import refracted_crop
        frame = refracted_crop(texture, crop, path, depth, strength)
    if frame is None:
        if dock_rim and crop == bounds.toAlignedRect():
            frame = texture.copy(crop)
            frame.setDevicePixelRatio(1.)
            _dock_shoulder(frame, path, crop, texture, depth*ratio, strength)
        else:
            # Projective patches also handle compound paths and partially clipped captures.
            pixels = texture.copy(crop)
            pixels.setDevicePixelRatio(1.)
            frame = QPixmap(pixels)
            warp = QPainter(frame)
            warp.setRenderHint(QPainter.SmoothPixmapTransform)
            warp.setCompositionMode(QPainter.CompositionMode_Source)
            warp.setPen(Qt.NoPen)
            brush = QBrush(pixels)
            for transform, tile in _mesh(path, rect, crop, ratio, strength):
                brush.setTransform(transform)
                warp.setBrush(brush)
                warp.drawPolygon(tile)
            warp.end()
    frame.setDevicePixelRatio(ratio)
    if remember:
        if len(_recent) == _recent.maxlen:
            QPixmapCache.remove(_recent.popleft()[2])
        _recent.append((key, QPainterPath(path), QPixmapCache.insert(frame)))
    painter.drawPixmap(dest, frame, QRectF(frame.rect()))


def _dock_faces(path):
    # The Dock painter already clips to the true silhouette. Inside that clip,
    # the odd-even overlap cancels the interior and leaves only the optical lip.
    # Qt rasterizes these paths directly, without tessellating polygon booleans.
    def between(first, second):
        band = QPainterPath(first)
        band.addPath(second)
        band.setFillRule(Qt.OddEvenFill)
        return band
    return (between(path.translated(1.4, 0), path.translated(-1.4, 0)),
            between(path, path.translated(0, 1.25)), between(path, path.translated(0, -1.15)))


def _edge_faces(path, dock_rim):
    for dock, contour, faces in _faces:
        if dock == dock_rim and contour == path:
            return faces
    # A horizontal ray sees the sides, a vertical ray sees the upper/lower lip.
    # Each footprint narrows to zero as the curve turns away from that ray.
    if dock_rim:
        faces = _dock_faces(path)
    else:
        sides = path.subtracted(path.translated(1.40, 0)).united(path.subtracted(path.translated(-1.40, 0)))
        upper = path.subtracted(path.translated(0, 1.25))
        lower = path.subtracted(path.translated(0, -1.15))
        faces = sides, upper, lower
    _faces.append((dock_rim, QPainterPath(path), faces))
    return faces


def draw_reflections(painter, path, rect, accent, intensity, *, dock_rim=False):
    """Transmitted light on the two horizontal lips and a softer shade on the flanks."""
    if intensity <= 0 or min(rect.width(), rect.height()) < 2:
        return
    shine = QColor.fromRgbF(.83 + .17*accent.redF(), .86 + .14*accent.greenF(),
                            .88 + .12*accent.blueF())
    sides, upper, lower = _edge_faces(path, dock_rim)
    # Neutral absorption preserves the hue of the background on either flank.
    shade = QColor(0, 0, 0, round(intensity * .32))
    painter.fillPath(sides, shade)
    for face, stops in ((upper, ((0., .35), (.18, .94), (.48, .67), (.77, .32), (1., .58))),
                        (lower, ((0., .45), (.26, .32), (.55, .73), (.83, .94), (1., .41)))):
        light = QLinearGradient(rect.topLeft(), rect.topRight())
        for position, weight in stops:
            shine.setAlpha(round(intensity * weight))
            light.setColorAt(position, shine)
        painter.fillPath(face, light)


def pointer_glint(painter, path, rect, accent, intensity, point, amount, *, dock_rim=False):
    reach = max(16., min(84., min(rect.width(), rect.height()) * .86))
    if intensity <= 0 or not rect.adjusted(-reach,-reach,reach,reach).contains(point):
        return
    light = QRadialGradient(point, reach)
    shine = QColor.fromRgbF(.85+.15*accent.redF(), .88+.12*accent.greenF(), .90+.10*accent.blueF())
    for stop, weight in ((0., .95), (.38, .65), (.72, .16), (1., 0.)):
        shine.setAlpha(round(intensity * amount * weight))
        light.setColorAt(stop, shine)
    painter.save()
    painter.setClipRect(QRectF(point.x()-reach-1, point.y()-reach-1, 2*reach+2, 2*reach+2), Qt.IntersectClip)
    for face in _edge_faces(path, dock_rim):
        painter.fillPath(face, light)
    painter.restore()
