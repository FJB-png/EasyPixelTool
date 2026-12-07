"""OpenGL-backed workspace and direct manipulation of the active frame."""

import math
from copy import deepcopy
from itertools import pairwise

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QPixmap, QPolygonF, QTransform
from PySide6.QtOpenGLWidgets import QOpenGLWidget

from project import MIN_BONE_LENGTH, Pose, descendants, normalize_angle
from scene import PixelPathCache, build_scene, paint_shapes

GOLD = QColor("#ba842a")
HANDLE = QColor("#fffdfa")
PAPER = QColor("#fbfbf9")
PAPER_DARK = QColor("#e5e5de")
LEFT = Qt.MouseButton.LeftButton
RIGHT = Qt.MouseButton.RightButton
MIDDLE = Qt.MouseButton.MiddleButton
GRID_SIZE = 8


def segment_distance(point, start, end):
    axis = end - start
    squared = QPointF.dotProduct(axis, axis)
    along = QPointF.dotProduct(point - start, axis) / squared if squared else 0
    closest = start + axis * max(0.0, min(1.0, along))
    return math.hypot(point.x() - closest.x(), point.y() - closest.y())


def bounds_of(points):
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs), max(ys)


def bone_shape(start, end):
    """Kite outline: a short waist near the joint and a long taper to the tip."""
    axis = end - start
    length = math.hypot(axis.x(), axis.y())
    if length < 1e-6:
        return QPolygonF([start, start, start, start])
    ux, uy = axis.x() / length, axis.y() / length
    waist = min(max(length * 0.22, 4.0), 30.0, length * 0.8)
    half = min(max(length * 0.10, 2.5), 7.0, max(length * 0.5, 1.0))
    base = QPointF(start.x() + ux * waist, start.y() + uy * waist)
    return QPolygonF([start, QPointF(base.x() - uy * half, base.y() + ux * half), end,
                      QPointF(base.x() + uy * half, base.y() - ux * half)])


def direction(start, end):
    return math.degrees(math.atan2(end[1] - start[1], end[0] - start[0]))


class Canvas(QOpenGLWidget):
    selection_requested = Signal(object)
    edited = Signal()
    color_changed = Signal()
    draft_changed = Signal()
    interacted = Signal()
    message = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("canvas")
        self.setMinimumSize(220, 180)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.project = None
        self.tool = "select"
        self.pixel = True
        self.show_bones = True
        self.show_shapes = True
        self.playing = False
        self.draft = []
        self.draft_parent = None
        self.cursor = None
        self.gesture = None
        self.pan_drag = None
        self.cached_scene = None
        self.scene_bounds = None
        self.pixel_cache = PixelPathCache()
        tile = QPixmap(2 * GRID_SIZE, 2 * GRID_SIZE)
        tile.fill(PAPER)
        painter = QPainter(tile)
        painter.fillRect(GRID_SIZE, 0, GRID_SIZE, GRID_SIZE, PAPER_DARK)
        painter.fillRect(0, GRID_SIZE, GRID_SIZE, GRID_SIZE, PAPER_DARK)
        painter.end()
        self.paper = QBrush(tile)

    def set_project(self, project):
        self.cancel()
        self.project = project
        self.refresh()

    def refresh(self):
        self.cached_scene = None
        self.update()

    def set_tool(self, tool):
        self.cancel()
        self.tool = tool
        cursors = {"select": Qt.CursorShape.ArrowCursor, "bucket": Qt.CursorShape.PointingHandCursor}
        self.setCursor(cursors.get(tool, Qt.CursorShape.CrossCursor))
        self.update()

    def camera(self):
        data = self.project.data
        if self.project.camera is None:
            zoom = min((self.width() - 40) / data["width"], (self.height() - 40) / data["height"], 32)
            self.project.camera = max(0.001, zoom), 0, 0
        return self.project.camera

    def transform(self):
        zoom, x, y = self.camera()
        data = self.project.data
        return QTransform(zoom, 0, 0, -zoom,
                          self.width() / 2 + x - data["width"] * zoom / 2,
                          self.height() / 2 + y + data["height"] * zoom / 2)

    def screen(self, point):
        return self.transform().map(QPointF(*point))

    def world(self, point):
        mapped = self.transform().inverted()[0].map(point)
        return mapped.x(), mapped.y()

    def artboard(self):
        data = self.project.data
        return QRectF(self.screen((0, data["height"])), self.screen((data["width"], 0))).normalized()

    def scene(self):
        data = self.project.data
        bounds = (0, 0, data["width"], data["height"])
        if self.pixel and self.show_shapes:
            left, bottom = self.world(QPointF(0, self.height()))
            right, top = self.world(QPointF(self.width(), 0))
            # Align the clip to blocks so small pans can reuse the paths.
            bounds = (max(0, math.floor(left / 64) * 64), max(0, math.floor(bottom / 64) * 64),
                      min(data["width"], math.ceil(right / 64) * 64), min(data["height"], math.ceil(top / 64) * 64))
        if self.cached_scene is None or bounds != self.scene_bounds:
            self.scene_bounds = bounds
            if self.show_shapes:
                self.cached_scene = build_scene(self.project, self.project.frame, self.pixel,
                                                bounds, self.camera()[0], self.pixel_cache)
            else:
                self.cached_scene = self.project.world_poses(self.project.frame), []
        return self.cached_scene

    def paintGL(self):
        painter = QPainter(self)
        if not painter.isActive():
            return
        try:
            painter.fillRect(self.rect(), QColor("#deded9"))
            if self.project is None:
                return
            artboard = self.artboard()
            self.paint_paper(painter, artboard)
            painter.setPen(QPen(QColor("#aaaaa2"), 1))
            painter.drawRect(artboard)
            poses, items = self.scene()
            selected = self.project.selection if not self.playing else None
            if self.show_shapes:
                painter.save()
                painter.setClipRect(artboard)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, not self.pixel)
                painter.setWorldTransform(self.transform())
                selected_shape = selected[1] if selected and selected[0] == "shape" else None
                paint_shapes(painter, items, selected_shape)
                painter.restore()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            if self.show_bones:
                selected_bone = selected[1] if selected and selected[0] == "bone" else None
                for object_id, pose in poses.items():
                    if object_id != selected_bone:
                        self.paint_bone(painter, pose, False, False)
                if selected_bone in poses:
                    self.paint_bone(painter, poses[selected_bone], True, self.tool == "select")
            if selected and selected[0] == "shape" and self.show_shapes and self.tool == "select":
                item = next((item for item in items if item.shape["id"] == selected[1]), None)
                if item:
                    self.paint_selection(painter, item)
            self.paint_draft(painter)
        finally:
            painter.end()

    def paint_paper(self, painter, artboard):
        if GRID_SIZE * self.camera()[0] < 4:
            painter.fillRect(artboard, PAPER)
            return
        data = self.project.data
        painter.save()
        painter.setWorldTransform(self.transform())
        painter.fillRect(QRectF(0, 0, data["width"], data["height"]), self.paper)
        painter.restore()

    def paint_bone(self, painter, pose, selected, show_handles):
        start, end = self.screen((pose.x, pose.y)), self.screen(pose.to_world(1, 0))
        color = GOLD if selected else QColor("#525963")
        if show_handles:
            painter.setPen(QPen(GOLD, 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self.bone_box(start, end))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(color.darker(135), 1))
        painter.setBrush(color)
        painter.drawPolygon(bone_shape(start, end))
        painter.setPen(QPen(HANDLE.darker(150), 1))
        painter.setBrush(HANDLE)
        painter.drawEllipse(start, 4, 4)
        painter.drawEllipse(end, 3, 3)
        if selected and show_handles:
            painter.drawEllipse((start + end) / 2, 3, 3)
        painter.setBrush(Qt.BrushStyle.NoBrush)

    @staticmethod
    def bone_box(start, end):
        return QRectF(start, end).normalized().adjusted(-10, -10, 10, 10)

    def selection_box(self, item):
        left, bottom, right, top = bounds_of(item.points)
        box = QRectF(self.screen((left, top)), self.screen((right, bottom))).normalized()
        return box.adjusted(-11, -11, 11, 11)

    def paint_selection(self, painter, item):
        box = self.selection_box(item)
        rotate = QPointF(box.center().x(), box.top() - 18)
        painter.setPen(QPen(GOLD, 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(box)
        painter.drawLine(rotate, QPointF(rotate.x(), box.top()))
        painter.setBrush(HANDLE)
        painter.drawEllipse(rotate, 4, 4)
        for point in (box.topLeft(), box.topRight(), box.bottomLeft(), box.bottomRight()):
            painter.drawRect(QRectF(point.x() - 3, point.y() - 3, 6, 6))
        for point in item.points:
            painter.drawEllipse(self.screen(point), 3, 3)

    def paint_draft(self, painter):
        if not self.draft:
            return
        painter.setPen(QPen(GOLD, 2))
        painter.setBrush(HANDLE)
        points = [self.screen(point) for point in self.draft]
        for start, end in pairwise(points):
            painter.drawLine(start, end)
        if self.cursor is not None:
            painter.drawLine(points[-1], self.cursor)
        for point in points:
            painter.drawEllipse(point, 3, 3)

    def cancel(self):
        had_draft = bool(self.draft)
        had_edit = bool(self.draft or self.gesture)
        self.draft.clear()
        self.draft_parent = None
        if self.gesture is not None:
            self.project.data = self.gesture["before"]
            self.gesture = None
            self.refresh()
        elif had_edit:
            self.update()
        if had_draft:
            self.draft_changed.emit()
        return had_edit

    def complete_draft(self):
        minimum = 2 if self.tool == "line" else 3
        if self.project is None or self.tool not in ("line", "polygon") or len(self.draft) < minimum:
            return False
        bone_id, shape_id = self.draft_parent
        before = self.project.checkpoint()
        self.project.add_shape(self.tool, self.draft, bone_id, shape_id)
        self.draft.clear()
        self.draft_parent = None
        self.draft_changed.emit()
        self.finish_edit(before)
        return True

    def parent_from_selection(self):
        selected = self.project.selection
        if selected is None:
            return None
        if selected[0] == "bone":
            return selected[1], None
        bone_id, _ = self.project.shape(selected[1])
        return (bone_id, selected[1]) if bone_id else None

    def pen_click(self, point):
        world = self.world(point)
        if self.tool == "bone":
            if not self.draft:
                self.draft.append(world)
                selection = self.project.selection
                self.draft_parent = selection[1] if selection and selection[0] == "bone" else None
                self.draft_changed.emit()
            else:
                before = self.project.checkpoint()
                try:
                    self.project.add_bone(self.draft[0], world, self.draft_parent)
                except ValueError as exc:
                    self.message.emit(str(exc))
                    return
                self.draft.clear()
                self.draft_parent = None
                self.draft_changed.emit()
                self.finish_edit(before)
        else:
            if not self.draft:
                self.draft_parent = self.parent_from_selection()
                if self.draft_parent is None:
                    self.message.emit("请先选中一个骨骼或图形。")
                    return
            if self.draft:
                closing = self.draft[-1] if self.tool == "line" else self.draft[0]
                if (point - self.screen(closing)).manhattanLength() <= 5 and self.complete_draft():
                    return
                if world == self.draft[-1]:
                    return
            starting = not self.draft
            self.draft.append(world)
            if starting:
                self.draft_changed.emit()
        self.update()

    def hit_shape(self, point):
        if not self.show_shapes or not self.artboard().contains(point):
            return None
        world = QPointF(*self.world(point))
        selected = self.project.selection
        for item in reversed(self.scene()[1]):
            full = selected == ("shape", item.shape["id"])
            path = item.path if full else item.visible_path
            if item.shape["color"][3] and path.contains(world):
                return item
        return None

    def hit_bone(self, point):
        if self.show_bones:
            for bone_id, pose in reversed(list(self.scene()[0].items())):
                start = self.screen((pose.x, pose.y))
                end = self.screen(pose.to_world(1, 0))
                if segment_distance(point, start, end) < 7:
                    return bone_id
        return None

    def finish_edit(self, before):
        if self.project.commit(before):
            self.refresh()
            self.edited.emit()

    def start_shape_gesture(self, item, mode, point, **kwargs):
        shape_id = item.shape["id"]
        shapes = self.project.textures(self.project.frame)[item.bone_id]
        self.gesture = dict(mode=mode, screen=point, start=self.world(point), before=self.project.checkpoint(),
                            item=item, shapes=shapes, id=shape_id, bounds=bounds_of(item.points), moved=False,
                            pose=self.scene()[0][item.bone_id], affected=descendants(shapes, shape_id), **kwargs)

    def start_bone_gesture(self, object_id, pose, mode, point):
        parent = self.project.bone(object_id)["parent"]
        self.gesture = {"mode": mode, "screen": point, "start": self.world(point), "before": self.project.checkpoint(),
                            "pose": pose, "parent": self.scene()[0].get(parent), "id": object_id, "moved": False}

    def selected_handles(self, point):
        selected = self.project.selection
        if selected is None:
            return False
        kind, object_id = selected
        poses, items = self.scene()
        if kind == "bone" and self.show_bones and object_id in poses:
            pose = poses[object_id]
            start, end = self.screen((pose.x, pose.y)), self.screen(pose.to_world(1, 0))
            if (point - start).manhattanLength() <= 8:
                mode = "bone-move"
            elif (point - end).manhattanLength() <= 8:
                mode = "bone-length"
            elif segment_distance(point, start, end) <= 7:
                mode = "bone-angle"
            else:
                return self.bone_box(start, end).contains(point)
            self.start_bone_gesture(object_id, pose, mode, point)
            return True
        if kind != "shape" or not self.show_shapes:
            return False
        item = next((item for item in items if item.shape["id"] == object_id), None)
        if item is None:
            return False
        box = self.selection_box(item)
        rotate = QPointF(box.center().x(), box.top() - 18)
        if (point - rotate).manhattanLength() <= 9:
            self.start_shape_gesture(item, "rotate", point)
            return True
        for name, corner in (("lt", box.topLeft()), ("rt", box.topRight()),
                             ("lb", box.bottomLeft()), ("rb", box.bottomRight())):
            if (point - corner).manhattanLength() <= 9:
                self.start_shape_gesture(item, "scale", point, handle=name)
                return True
        expanded = box.adjusted(-5, -5, 5, 5)
        if not expanded.contains(point):
            return False
        for name, distance in (("l", point.x() - box.left()), ("r", point.x() - box.right()),
                               ("t", point.y() - box.top()), ("b", point.y() - box.bottom())):
            if abs(distance) <= 5:
                self.start_shape_gesture(item, "scale", point, handle=name)
                return True
        points = [self.screen(position) for position in item.points]
        for index, vertex in enumerate(points):
            if (point - vertex).manhattanLength() <= 8:
                self.start_shape_gesture(item, "vertex", point, index=index)
                return True
        ends = points[1:] + (points[:1] if item.shape["kind"] == "polygon" else [])
        for index, (start, end) in enumerate(zip(points, ends)):
            if segment_distance(point, start, end) <= 5:
                self.start_shape_gesture(item, "insert", point, index=index + 1)
                self.preview_edit(point)
                return True
        if box.contains(point):
            self.start_shape_gesture(item, "translate", point)
        return True

    def delete_vertex(self, point):
        selected = self.project.selection
        if not self.show_shapes or not selected or selected[0] != "shape" or self.tool != "select":
            return
        item = next((item for item in self.scene()[1] if item.shape["id"] == selected[1]), None)
        if item is None:
            return
        minimum = 2 if item.shape["kind"] == "line" else 3
        if len(item.points) <= minimum:
            return
        for index, position in enumerate(item.points):
            if (point - self.screen(position)).manhattanLength() <= 8:
                before = self.project.checkpoint()
                vertices = deepcopy(item.shape["vertices"])
                del vertices[index]
                self.project.edit_shape(selected[1], vertices=vertices)
                self.finish_edit(before)
                break

    def preview_edit(self, point):
        gesture = self.gesture
        mode = gesture["mode"]
        if not gesture["moved"] and mode != "insert" and (point - gesture["screen"]).manhattanLength() < 2:
            return
        gesture["moved"] = True
        world = self.world(point)
        start = gesture["start"]
        dx, dy = world[0] - start[0], world[1] - start[1]
        if mode.startswith("bone-"):
            pose = gesture["pose"]
            x, y, angle, length = pose.x, pose.y, pose.angle, pose.length
            if mode == "bone-move":
                x, y = x + dx, y + dy
            elif mode == "bone-angle":
                angle = normalize_angle(angle + direction((x, y), world) - direction((x, y), start))
            else:
                radians = math.radians(angle)
                length = max(MIN_BONE_LENGTH, length + dx * math.cos(radians) + dy * math.sin(radians))
            self.project.set_pose(gesture["id"], Pose(x, y, angle, length).relative_to(gesture["parent"]))
        else:
            self.preview_shape(gesture, world, dx, dy)
        self.refresh()

    def preview_shape(self, gesture, world, dx, dy):
        item = gesture["item"]
        shapes = gesture["shapes"]
        pose = gesture["pose"]
        mode = gesture["mode"]
        if mode in ("vertex", "insert"):
            vertices = item.shape["vertices"].copy()
            vertex = list(pose.to_local(*world))
            if mode == "vertex":
                original = item.points[gesture["index"]]
                vertex = list(pose.to_local(original[0] + dx, original[1] + dy))
                vertices[gesture["index"]] = vertex
            else:
                vertices.insert(gesture["index"], vertex)
            updated = [dict(shape, vertices=vertices) if shape is item.shape else shape for shape in shapes]
        else:
            left, bottom, right, top = gesture["bounds"]
            center = (left + right) / 2, (bottom + top) / 2
            scale_x = scale_y = 1
            angle = 0
            anchor_x, anchor_y = center
            if mode == "rotate":
                angle = math.radians(direction(center, world) - direction(center, gesture["start"]))
            elif mode == "scale":
                handle = gesture["handle"]
                anchor_x = right if "l" in handle else left
                anchor_y = bottom if "t" in handle else top
                span_x = (left - right if "l" in handle else right - left) if "l" in handle or "r" in handle else 0
                span_y = (top - bottom if "t" in handle else bottom - top) if "t" in handle or "b" in handle else 0
                if len(handle) == 2:
                    length_squared = span_x ** 2 + span_y ** 2
                    gain = (dx * span_x + dy * span_y) / length_squared if length_squared else 0
                    scale_x = scale_y = max(0.01, 1 + gain)
                else:
                    scale_x = max(0.01, 1 + dx / span_x) if span_x else 1
                    scale_y = max(0.01, 1 + dy / span_y) if span_y else 1
            shift_x, shift_y = (dx, dy) if mode == "translate" else (0, 0)
            cosine, sine = math.cos(angle), math.sin(angle)
            updated = []
            for current in shapes:
                if current["id"] not in gesture["affected"]:
                    updated.append(current)
                    continue
                points = []
                for vertex in current["vertices"]:
                    x, y = pose.to_world(*vertex)
                    x, y = (x - anchor_x) * scale_x, (y - anchor_y) * scale_y
                    points.append(list(pose.to_local(anchor_x + shift_x + x * cosine - y * sine,
                                                     anchor_y + shift_y + x * sine + y * cosine)))
                updated.append(dict(current, vertices=points))
        self.project.set_texture(item.bone_id, updated)

    def mousePressEvent(self, event):
        if self.project is None:
            return
        point = event.position()
        self.cursor = point
        if event.button() == MIDDLE:
            self.pan_drag = point, self.camera()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        if self.playing:
            return
        self.setFocus()
        if event.button() == RIGHT:
            if not self.cancel():
                self.delete_vertex(point)
            return
        if event.button() != LEFT:
            return
        if self.tool in ("bone", "line", "polygon"):
            self.interacted.emit()
            self.pen_click(point)
            return
        if self.tool == "select":
            if self.selected_handles(point):
                self.selection_requested.emit(self.project.selection)
                return
            bone_id = self.hit_bone(point)
            hit = None if bone_id else self.hit_shape(point)
            selected = ("bone", bone_id) if bone_id else ("shape", hit.shape["id"]) if hit else None
            self.selection_requested.emit(selected)
        else:
            self.interacted.emit()
            hit = self.hit_shape(point)
            if hit is None:
                return
            if self.tool == "picker":
                self.project.color = tuple(hit.shape["color"])
                self.color_changed.emit()
            else:
                before = self.project.checkpoint()
                self.project.edit_shape(hit.shape["id"], color=list(self.project.color))
                self.finish_edit(before)

    def mouseMoveEvent(self, event):
        self.cursor = event.position()
        if self.pan_drag:
            start, (zoom, x, y) = self.pan_drag
            delta = self.cursor - start
            self.project.camera = zoom, x + delta.x(), y + delta.y()
            self.update()
        elif self.gesture is not None:
            self.preview_edit(self.cursor)
        elif self.draft:
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == MIDDLE and self.pan_drag is not None:
            self.pan_drag = None
            self.setCursor(Qt.CursorShape.ArrowCursor if self.tool == "select" else Qt.CursorShape.CrossCursor)
        elif event.button() == LEFT and self.gesture is not None:
            gesture = self.gesture
            if gesture["moved"] and gesture["mode"] != "insert" and event.position() == gesture["screen"]:
                self.project.data = gesture["before"]
                self.refresh()
            else:
                self.preview_edit(event.position())
            self.gesture = None
            self.finish_edit(gesture["before"])

    def mouseDoubleClickEvent(self, event):
        if self.project is not None and event.button() == MIDDLE:
            self.project.camera = None
            self.pan_drag = None
            self.setCursor(Qt.CursorShape.ArrowCursor if self.tool == "select" else Qt.CursorShape.CrossCursor)
            self.refresh()
        else:
            self.mousePressEvent(event)

    def wheelEvent(self, event):
        if self.project is None or self.gesture is not None:
            return
        delta = event.angleDelta().y()
        if not delta:
            return
        point = event.position()
        world = self.world(point)
        zoom, x, y = self.camera()
        self.project.camera = max(0.001, min(128, zoom * 1.18 ** (delta / 120))), x, y
        mapped = self.screen(world)
        self.project.camera = self.project.camera[0], x + point.x() - mapped.x(), y + point.y() - mapped.y()
        self.refresh()
