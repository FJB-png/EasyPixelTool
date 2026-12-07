"""Build paint paths shared by the OpenGL viewport and file exports."""

import math
from collections import OrderedDict, defaultdict
from dataclasses import dataclass
from itertools import pairwise

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainterPath, QPainterPathStroker

VECTOR_LINE_WIDTH = 3


@dataclass
class ShapeOnCanvas:
    bone_id: str
    shape: dict
    points: list
    path: QPainterPath
    visible_path: QPainterPath


def snap_pixel_boundary(value):
    if abs(value) < 1e10:
        nearby = round(value * 2) / 2
        if abs(value - nearby) < 1e-9:
            return nearby
    return value


def vector_path(points, kind, line_width):
    path = QPainterPath(QPointF(*points[0]))
    for point in points[1:]:
        path.lineTo(QPointF(*point))
    if kind == "polygon":
        path.closeSubpath()
        return path
    stroker = QPainterPathStroker()
    stroker.setWidth(line_width)
    stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
    stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return stroker.createStroke(path)


def line_runs(points, bounds):
    left, bottom, right, top = bounds
    pixels = defaultdict(set)
    for first, second in pairwise(points):
        x0, y0 = map(math.floor, first)
        x1, y1 = map(math.floor, second)
        if x0 == x1 and y0 == y1:
            if left <= x0 < right and bottom <= y0 < top:
                pixels[y0].add(x0)
            continue
        steep = abs(y1 - y0) > abs(x1 - x0)
        if steep:
            x0, y0, x1, y1 = y0, x0, y1, x1
        if x0 > x1:
            x0, y0, x1, y1 = x1, y1, x0, y0
        extent = x1 - x0
        rise = abs(y1 - y0)
        direction = 1 if y1 >= y0 else -1
        start, end = (bottom, top) if steep else (left, right)
        for x in range(max(start, x0), min(end, x1 + 1)):
            y = y0 + direction * (((x - x0) * rise + extent // 2) // extent)
            if steep and left <= y < right:
                pixels[x].add(y)
            elif not steep and bottom <= y < top:
                pixels[y].add(x)
    for y, columns in sorted(pixels.items()):
        ordered = sorted(columns)
        start = previous = ordered[0]
        for x in ordered[1:]:
            if x != previous + 1:
                yield y, start, previous + 1
                start = x
            previous = x
        yield y, start, previous + 1


def polygon_runs(points, bounds):
    left, bottom, right, top = bounds
    start = max(bottom, math.ceil(min(y for x, y in points) - 0.5))
    end = min(top, math.ceil(max(y for x, y in points) - 0.5))
    edges = []
    for (x0, y0), (x1, y1) in pairwise([*points, points[0]]):
        if y0 > y1:
            x0, y0, x1, y1 = x1, y1, x0, y0
        if y0 < y1:
            edges.append((y0, y1, x0, (x1 - x0) / (y1 - y0)))
    for y in range(start, end):
        center = y + 0.5
        crossings = sorted(x0 + (center - y0) * slope for y0, y1, x0, slope in edges if y0 <= center < y1)
        for x0, x1 in zip(crossings[::2], crossings[1::2]):
            first = max(left, math.ceil(snap_pixel_boundary(x0) - 0.5))
            last = min(right, math.ceil(snap_pixel_boundary(x1) - 0.5))
            if first < last:
                yield y, first, last


def pixel_path(points, kind, bounds):
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)
    left, bottom, right, top = bounds
    if left >= right or bottom >= top:
        return path
    points = [tuple(map(snap_pixel_boundary, point)) for point in points]
    if kind == "polygon" and len(points) == 4:
        x, y = zip(*points)
        xs, ys = sorted(set(x)), sorted(set(y))
        if len(xs) == 2 and len(ys) == 2 and all(
            (x1 == x2) != (y1 == y2) for (x1, y1), (x2, y2) in pairwise([*points, points[0]])
        ):
            x0, x1 = (math.ceil(value - 0.5) for value in xs)
            y0, y1 = (math.ceil(value - 0.5) for value in ys)
            box = QRectF(x0, y0, x1 - x0, y1 - y0).intersected(QRectF(left, bottom, right - left, top - bottom))
            if not box.isEmpty():
                path.addRect(box)
            return path
    runs = line_runs(points, bounds) if kind == "line" else polygon_runs(points, bounds)
    active = {}
    previous = None
    for y, start, stop in runs:
        if y != previous:
            if previous is not None:
                for (left, right), (bottom, last_row) in list(active.items()):
                    if last_row < y - 1:
                        path.addRect(QRectF(left, bottom, right - left, last_row - bottom + 1))
                        del active[left, right]
            previous = y
        left_right = start, stop
        bottom = active.get(left_right, (y, y))[0]
        active[left_right] = bottom, y
    for (left, right), (bottom, last_row) in active.items():
        path.addRect(QRectF(left, bottom, right - left, last_row - bottom + 1))
    return path


class PixelPathCache:
    """Reuse small unchanged paths within a viewport or one export job."""

    def __init__(self):
        self.paths = OrderedDict()

    def path(self, points, kind, bounds):
        if len(points) > 32:
            return pixel_path(points, kind, bounds)
        key = kind, tuple(points), bounds
        path = self.paths.get(key)
        if path is not None:
            self.paths.move_to_end(key)
            return path
        path = pixel_path(points, kind, bounds)
        if path.elementCount() <= 256:
            self.paths[key] = path
            if len(self.paths) > 2048:
                self.paths.popitem(last=False)
        return path


def build_scene(project, frame, pixel, bounds, zoom=1, pixel_cache=None):
    poses = project.world_poses(frame)
    items = {}
    rasterize = pixel_cache.path if pixel_cache is not None else pixel_path
    for bone_id, shapes in project.textures(frame).items():
        pose = poses[bone_id]
        radians = math.radians(pose.angle)
        cosine, sine = math.cos(radians), math.sin(radians)
        along_x, along_y = pose.length * cosine, pose.length * sine
        for shape in shapes:
            points = [(pose.x + x * along_x - y * sine, pose.y + x * along_y + y * cosine)
                      for x, y in shape["vertices"]]
            path = (rasterize(points, shape["kind"], bounds) if pixel else
                    vector_path(points, shape["kind"], VECTOR_LINE_WIDTH / zoom))
            items[shape["id"]] = ShapeOnCanvas(bone_id, shape, points, path, path)

    clipped = set()
    for item_id in items:
        pending = []
        ancestor = item_id
        while ancestor is not None and ancestor not in clipped:
            pending.append(ancestor)
            ancestor = items[ancestor].shape["parent"]
        mask = items[ancestor].visible_path if ancestor is not None else None
        for object_id in reversed(pending):
            item = items[object_id]
            if mask is not None:
                item.visible_path = item.path.intersected(mask)
            mask = item.visible_path
            clipped.add(object_id)
    return poses, sorted(items.values(), key=lambda item: item.shape["layer"])


def paint_shapes(painter, items, selected_id=None):
    for item in items:
        path = item.path if item.shape["id"] == selected_id else item.visible_path
        painter.fillPath(path, QColor(*item.shape["color"]))
