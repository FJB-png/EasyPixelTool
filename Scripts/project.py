"""Editable project data, bone transforms, and timeline operations."""

import json
import math
import os
import re
import time
from bisect import bisect_right
from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

MIN_BONE_LENGTH = 0.000001
MAX_FRAMES = 100_000
MIN_LAYER = -2147483648
MAX_LAYER = 2147483647
BLACK = (0, 0, 0, 255)


def new_id():
    return uuid4().hex


def normalize_angle(degrees):
    angle = (degrees + 180) % 360 - 180
    return 180 if angle == -180 else angle


@dataclass(frozen=True)
class Pose:
    x: float
    y: float
    angle: float
    length: float

    @classmethod
    def from_data(cls, data):
        return cls(data["x"], data["y"], data["angle"], data["length"])

    def to_world(self, x, y):
        angle = math.radians(self.angle)
        cosine, sine = math.cos(angle), math.sin(angle)
        along = x * self.length
        return self.x + along * cosine - y * sine, self.y + along * sine + y * cosine

    def to_local(self, x, y):
        angle = math.radians(self.angle)
        cosine, sine = math.cos(angle), math.sin(angle)
        dx, dy = x - self.x, y - self.y
        return (dx * cosine + dy * sine) / self.length, -dx * sine + dy * cosine

    def relative_to(self, parent):
        if parent is None:
            return self
        x, y = parent.to_local(self.x, self.y)
        return Pose(x, y, normalize_angle(self.angle - parent.angle), self.length)

    def under(self, parent):
        if parent is None:
            return self
        x, y = parent.to_world(self.x, self.y)
        return Pose(x, y, normalize_angle(self.angle + parent.angle), self.length)

    def interpolate(self, other, fraction):
        return Pose(
            self.x + (other.x - self.x) * fraction,
            self.y + (other.y - self.y) * fraction,
            normalize_angle(self.angle + normalize_angle(other.angle - self.angle) * fraction),
            self.length + (other.length - self.length) * fraction,
        )


def write_json(path, data):
    """Write JSON to a sibling file, then atomically replace the destination."""
    path = Path(path)
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    temp_path = path.with_name(f".{path.name}.{uuid4().hex[:8]}.tmp")
    owned_temp = False
    try:
        # Opening once avoids tempfile's permission-error retry loop on Windows.
        with temp_path.open("x", encoding="utf-8", newline="\n") as stream:
            owned_temp = True
            stream.write(text)
        for delay in (0.04, 0.10, 0):
            try:
                os.replace(temp_path, path)
                owned_temp = False
                break
            except OSError as exc:
                # These Windows errors indicate a file lock, not an access policy.
                code = getattr(exc, "winerror", None)
                lock_error = None
                if code == 5 and os.name == "nt":
                    lock_error = windows_replace_lock(path) or windows_replace_lock(temp_path)
                if not delay and lock_error is not None:
                    raise lock_error from exc
                if not delay or (code not in (32, 33) and lock_error is None):
                    raise
                time.sleep(delay)
    finally:
        if owned_temp:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass


def windows_replace_lock(path):
    """Distinguish a sharing conflict reported by MoveFileEx as access denied."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    open_file = kernel.CreateFileW
    open_file.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                          wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    open_file.restype = wintypes.HANDLE
    delete_access = 0x00010000
    share_read_write_delete = 0x7
    open_existing = 3
    handle = open_file(str(path), delete_access, share_read_write_delete, None, open_existing, 0, None)
    if handle == ctypes.c_void_p(-1).value:
        code = ctypes.get_last_error()
        return ctypes.WinError(code) if code in (32, 33) else None
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle(handle)
    return None


def require(condition, message):
    if not condition:
        raise ValueError(message)


def positive_integer(value, maximum):
    return type(value) is int and 1 <= value <= maximum


def finite_number(value):
    return type(value) in (float, int) and math.isfinite(value)


def valid_name(value):
    return isinstance(value, str) and bool(value.strip())


def filename_ok(name):
    reserved = re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]", name.split(".")[0], re.IGNORECASE)
    return bool(name and not name.endswith((".", " ")) and not reserved and not re.search(r'[<>:"/\\|?*\x00-\x1f]', name))


def validate_color(color):
    require(isinstance(color, list) and len(color) == 4, "颜色必须有四个分量。")
    require(all(type(value) is int and 0 <= value <= 255 for value in color), "颜色分量必须介于 0 和 255 之间。")


def validate_hierarchy(items, message):
    for item in items.values():
        require(item["parent"] is None or item["parent"] in items, message)
    visited = set()
    for object_id in items:
        chain = set()
        cursor = object_id
        while cursor is not None and cursor not in visited:
            require(cursor not in chain, message)
            chain.add(cursor)
            cursor = items[cursor]["parent"]
        visited.update(chain)


def validate_shapes(shapes):
    require(isinstance(shapes, list), "图形数据必须是列表。")
    indexed = {}
    for shape in shapes:
        shape_id = shape["id"]
        require(valid_name(shape_id) and shape_id not in indexed, "贴图内的图形标识无效或重复。")
        require(valid_name(shape["name"]) and shape["kind"] in ("line", "polygon"), "图形名称或类型无效。")
        require(type(shape["layer"]) is int and MIN_LAYER <= shape["layer"] <= MAX_LAYER, "图形层级超出整数范围。")
        validate_color(shape["color"])
        points = shape["vertices"]
        minimum = 2 if shape["kind"] == "line" else 3
        require(isinstance(points, list) and len(points) >= minimum, "图形顶点数量不足。")
        for point in points:
            require(isinstance(point, list) and len(point) == 2 and all(map(finite_number, point)), "顶点坐标无效。")
        indexed[shape_id] = shape
    validate_hierarchy(indexed, "图形父子关系无效。")


def validate_track(track):
    require(isinstance(track, dict), "关键帧数据必须是对象。")
    for key in track:
        require(key.isascii() and key.isdecimal() and len(key) <= len(str(MAX_FRAMES)), "关键帧编号无效。")
        frame = int(key)
        require(positive_integer(frame, MAX_FRAMES) and str(frame) == key, "关键帧编号超出范围。")


def validate_pose(pose):
    require(all(finite_number(pose[field]) for field in ("x", "y", "angle", "length")), "骨骼位置或长度无效。")
    require(pose["length"] >= MIN_BONE_LENGTH and -180 < pose["angle"] <= 180, "骨骼角度或长度超出范围。")


def validate_project(data):
    require(isinstance(data, dict) and data.get("version") == 1, "项目文件格式或版本不受支持。")
    require(all(positive_integer(data[key], 32767) for key in ("width", "height")), "画布尺寸超出范围。")
    require(positive_integer(data["frame_count"], MAX_FRAMES), "总帧数超出范围。")
    require(positive_integer(data["fps"], 1000), "帧率超出范围。")
    require(type(data["loop"]) is bool, "循环设置无效。")
    require(isinstance(data["recent_colors"], list), "最近颜色必须是列表。")
    for color in data["recent_colors"]:
        validate_color(color)
    require(isinstance(data["bones"], list), "骨骼数据必须是列表。")
    bones = {}
    for bone in data["bones"]:
        bone_id = bone["id"]
        require(valid_name(bone_id) and bone_id not in bones and valid_name(bone["name"]), "骨骼标识或名称无效。")
        order = bone.get("child_order", [])
        require(isinstance(order, list) and all(map(valid_name, order)), "对象显示顺序无效。")
        validate_track(bone["pose_keys"])
        require("1" in bone["pose_keys"], "每根骨骼的第一帧都需要位置关键帧。")
        for pose in bone["pose_keys"].values():
            validate_pose(pose)
        validate_track(bone["texture_keys"])
        for shapes in bone["texture_keys"].values():
            validate_shapes(shapes)
        bones[bone_id] = bone
    validate_hierarchy(bones, "骨骼父子关系无效。")


def descendants(items, object_id):
    children = defaultdict(list)
    for item in items:
        children[item["parent"]].append(item["id"])
    result = set()
    pending = [object_id]
    while pending:
        current = pending.pop()
        result.add(current)
        pending.extend(children[current])
    return result


class Project:
    def __init__(self, data, path):
        self.data = data
        self.path = Path(path).resolve()
        self.saved = self.checkpoint()
        self.undo_stack = []
        self.redo_stack = []
        self.frame = 1
        self.selection = None
        self.key_selection = None
        self.frame_selected = False
        self.color = BLACK
        self.camera = None
        self.clipboard_id = new_id()

    @property
    def data(self):
        return self._data

    @data.setter
    def data(self, data):
        self._data = dict(data, bones=[dict(bone, pose_keys=bone["pose_keys"].copy(),
                                               texture_keys=bone["texture_keys"].copy()) for bone in data["bones"]],
                          recent_colors=data["recent_colors"].copy())
        self._reset_structure()

    def _reset_structure(self):
        self._bones_by_id = {bone["id"]: bone for bone in self.bones}
        self._ordered_bones = None
        self._pose_frames = {}
        self._texture_indexes = {}
        self._transfers = None
        self._active_textures = None
        self._checkpoint_tracks = {}

    @classmethod
    def create(cls, width, height, path):
        data = {"version": 1, "width": width, "height": height, "frame_count": 24,
                    "fps": 12, "loop": False, "bones": [], "recent_colors": []}
        project = cls(data, path)
        project.save()
        return project

    @classmethod
    def open(cls, path):
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
            data.pop("name", None)
            validate_project(data)
        except (KeyError, TypeError, AttributeError, OverflowError) as exc:
            raise ValueError("项目包含缺失或无效的字段。") from exc
        return cls(data, path)

    def save(self, path=None):
        target = Path(path).resolve() if path is not None else self.path
        write_json(target, self.data)
        self.path = target
        self.saved = self.checkpoint()

    @property
    def dirty(self):
        return self.data != self.saved

    def checkpoint(self):
        # Earlier snapshots can reuse a track until an edit changes its mapping.
        bones = []
        for bone in self.bones:
            snapshot = bone.copy()
            for name in ("pose_keys", "texture_keys"):
                key = bone["id"], name
                track = bone[name]
                cached = self._checkpoint_tracks.get(key)
                if cached is None or cached[0] is not track:
                    cached = self._checkpoint_tracks[key] = track, track.copy()
                snapshot[name] = cached[1]
            bones.append(snapshot)
        return dict(self.data, bones=bones, recent_colors=self.data["recent_colors"].copy())

    def commit(self, before):
        if before == self.data:
            return False
        self.undo_stack.append(before)
        if len(self.undo_stack) > 100:
            del self.undo_stack[0]
        self.redo_stack.clear()
        return True

    def undo(self):
        if self.undo_stack:
            self.redo_stack.append(self.checkpoint())
            self.data = self.undo_stack.pop()

    def redo(self):
        if self.redo_stack:
            self.undo_stack.append(self.checkpoint())
            self.data = self.redo_stack.pop()

    @property
    def name(self):
        """Projects are named after their file, so no name is stored inside."""
        return self.path.stem

    @property
    def bones(self):
        return self.data["bones"]

    def bone(self, bone_id):
        return self._bones_by_id.get(bone_id)

    def ordered_bones(self):
        if self._ordered_bones is None:
            children = defaultdict(list)
            for bone in self.bones:
                children[bone["parent"]].append(bone)
            pending = children[None][::-1]
            self._ordered_bones = []
            while pending:
                bone = pending.pop()
                self._ordered_bones.append(bone)
                pending.extend(reversed(children[bone["id"]]))
        return self._ordered_bones

    def append_bones(self, bones):
        self.bones.extend(bones)
        self._bones_by_id.update((bone["id"], bone) for bone in bones)
        self._ordered_bones = None
        self._transfers = None
        self._active_textures = None

    def local_pose(self, bone, frame, include_hidden=False):
        track = bone["pose_keys"]
        count = self.data["frame_count"]
        bone_id = bone["id"]
        keys = self._pose_frames.get(bone_id)
        if keys is None:
            keys = sorted(map(int, track))
            self._pose_frames[bone_id] = keys
        # Converting an out-of-range key during reparenting uses the full saved track.
        end = len(keys) if include_hidden else bisect_right(keys, count)
        index = bisect_right(keys, frame, hi=end)
        first = keys[index - 1]
        previous = Pose.from_data(track[str(first)])
        if first == frame:
            return previous
        if index < end:
            following = keys[index]
            next_pose = Pose.from_data(track[str(following)])
        elif self.data["loop"] and not include_hidden:
            following, next_pose = count + 1, Pose.from_data(track["1"])
        else:
            return previous
        return previous.interpolate(next_pose, (frame - first) / (following - first))

    def world_poses(self, frame, include_hidden=False):
        poses = {}
        for bone in self.ordered_bones():
            local = self.local_pose(bone, frame, include_hidden)
            poses[bone["id"]] = local.under(poses.get(bone["parent"]))
        return poses

    def _texture_index(self, bone):
        bone_id = bone["id"]
        index = self._texture_indexes.get(bone_id)
        if index is None:
            track = bone["texture_keys"]
            keys = sorted(map(int, track))
            appearances = defaultdict(list)
            for number in keys:
                for shape in track[str(number)]:
                    appearances[shape["id"]].append(number)
            index = self._texture_indexes[bone_id] = keys, appearances
        return index

    def _ownership_history(self):
        if self._transfers is None:
            owners = defaultdict(list)
            for order, bone in enumerate(self.bones):
                for shape_id, frames in self._texture_index(bone)[1].items():
                    owners[shape_id].append((order, bone["id"], frames))
            self._transfers = {
                shape_id: sorted((frame, order, bone_id) for order, bone_id, frames in entries for frame in frames)
                for shape_id, entries in owners.items() if len(entries) > 1
            }
        return self._transfers

    def textures(self, frame):
        if self._active_textures is not None and self._active_textures[0] == frame:
            return self._active_textures[2]

        transfers = self._ownership_history()
        keys_by_bone = []
        for bone in self.bones:
            keys = self._texture_index(bone)[0]
            index = bisect_right(keys, frame)
            keys_by_bone.append(keys[index - 1] if index else 0)
        if self._active_textures is not None and self._active_textures[1] == keys_by_bone:
            active = self._active_textures[2]
            self._active_textures = frame, keys_by_bone, active
            return active
        active = {bone["id"]: bone["texture_keys"][str(key)] if key else []
                  for bone, key in zip(self.bones, keys_by_bone)}

        # A later snapshot can restore a shape to its previous bone after a transfer.
        def belongs_to(shape_id, bone_id):
            history = transfers.get(shape_id)
            if history is None:
                return True
            index = bisect_right(history, frame, key=lambda entry: entry[0])
            return history[index - 1][2] == bone_id

        for bone_id, shapes in active.items() if transfers else ():
            retained = {shape["id"]: shape for shape in shapes if belongs_to(shape["id"], bone_id)}
            if len(retained) == len(shapes):
                continue
            valid = {}
            for shape_id in retained:
                chain = []
                cursor = shape_id
                while cursor is not None and cursor in retained and cursor not in valid:
                    chain.append(cursor)
                    cursor = retained[cursor]["parent"]
                is_visible = cursor is None or valid.get(cursor, False)
                valid.update((member, is_visible) for member in chain)
            active[bone_id] = [shape for shape_id, shape in retained.items() if valid[shape_id]]
        self._active_textures = frame, keys_by_bone, active
        return active

    def shape(self, shape_id, frame=None):
        for bone_id, shapes in self.textures(self.frame if frame is None else frame).items():
            for shape in shapes:
                if shape["id"] == shape_id:
                    return bone_id, shape
        return None, None

    def set_pose(self, bone_id, pose):
        self.set_key(bone_id, "pose_keys", self.frame, vars(pose).copy())

    def set_texture(self, bone_id, shapes):
        self.set_key(bone_id, "texture_keys", self.frame, shapes)

    def set_key(self, bone_id, track, frame, value):
        keys = self.bone(bone_id)[track]
        previous = keys.get(str(frame))
        keys[str(frame)] = value
        self._checkpoint_tracks.pop((bone_id, track), None)
        if track == "pose_keys":
            if previous is None:
                self._pose_frames.pop(bone_id, None)
        else:
            self._active_textures = None
            if previous is None or len(previous) != len(value) or any(
                old["id"] != new["id"] for old, new in zip(previous, value)
            ):
                self._invalidate_track(bone_id, track)

    def _invalidate_track(self, bone_id, track):
        self._checkpoint_tracks.pop((bone_id, track), None)
        if track == "pose_keys":
            self._pose_frames.pop(bone_id, None)
        else:
            self._texture_indexes.pop(bone_id, None)
            self._transfers = None
            self._active_textures = None

    def add_bone(self, start, end, parent_id):
        x, y = start
        dx, dy = end[0] - x, end[1] - y
        length = math.hypot(dx, dy)
        require(length >= MIN_BONE_LENGTH, "骨骼的起点和终点不能重合。")
        world = Pose(x, y, normalize_angle(math.degrees(math.atan2(dy, dx))), length)
        parent_pose = self.world_poses(self.frame).get(parent_id)
        local = world.relative_to(parent_pose)
        bone_id = new_id()
        name = self.next_name("骨骼", (bone["name"] for bone in self.bones))
        self.append_bones([{"id": bone_id, "name": name, "parent": parent_id,
                                "pose_keys": {"1": vars(local).copy()}, "texture_keys": {}}])
        return bone_id

    @staticmethod
    def next_name(prefix, existing):
        names = set(existing)
        index = 1
        while f"{prefix}{index}" in names:
            index += 1
        return f"{prefix}{index}"

    def add_shape(self, kind, points, bone_id, parent_id):
        pose = self.world_poses(self.frame)[bone_id]
        shapes = self.textures(self.frame)[bone_id].copy()
        prefix = "折线" if kind == "line" else "多边形"
        shape_id = new_id()
        name = self.next_name(prefix, (shape["name"] for shape in shapes))
        layer = min(MAX_LAYER, max((shape["layer"] for shape in shapes), default=-1) + 1)
        shapes.append({"id": shape_id, "name": name, "parent": parent_id, "kind": kind, "layer": layer,
                           "color": list(self.color), "vertices": [list(pose.to_local(*point)) for point in points]})
        self.set_texture(bone_id, shapes)
        self.remember_color(self.color)
        return shape_id

    def remember_color(self, color):
        colors = self.data["recent_colors"]
        value = list(color)
        if value in colors:
            colors.remove(value)
        colors.insert(0, value)

    def edit_shape(self, shape_id, **fields):
        bone_id, shape = self.shape(shape_id)
        if any(shape[field] != value for field, value in fields.items()):
            updated = dict(shape, **fields)
            shapes = [updated if item is shape else item for item in self.textures(self.frame)[bone_id]]
            self.set_texture(bone_id, shapes)
            if "color" in fields:
                self.remember_color(fields["color"])

    def delete_object(self, kind, object_id):
        if kind == "bone":
            subtree = descendants(self.bones, object_id)
            self.bones[:] = [bone for bone in self.bones if bone["id"] not in subtree]
            self._reset_structure()
            return
        bone_id, _ = self.shape(object_id)
        shapes = self.textures(self.frame)[bone_id]
        subtree = descendants(shapes, object_id)
        self.set_texture(bone_id, [shape for shape in shapes if shape["id"] not in subtree])

    def reparent_bone(self, bone_id, parent_id):
        bone = self.bone(bone_id)
        if bone["parent"] == parent_id:
            return
        require(parent_id not in descendants(self.bones, bone_id), "骨骼不能成为自身或其后代的子物体。")
        keys = {}
        for key in bone["pose_keys"]:
            frame = int(key)
            poses = self.world_poses(frame, include_hidden=frame > self.data["frame_count"])
            keys[key] = vars(poses[bone_id].relative_to(poses.get(parent_id))).copy()
        bone["parent"] = parent_id
        bone["pose_keys"] = keys
        self._ordered_bones = None

    def place_pose_keys(self, keys, parent_id, world_keys=None):
        """Express pose keys relative to parent_id while keeping their world pose."""
        if world_keys is not None:
            require(keys.keys() == world_keys.keys(), "位置关键帧不完整。")
            keys = world_keys
        if parent_id is None:
            return keys
        return {key: vars(Pose.from_data(pose).relative_to(
                    self.world_poses(int(key), int(key) > self.data["frame_count"])[parent_id]))
                for key, pose in keys.items()}

    def order_bone(self, bone_id, next_id):
        bone = self.bone(bone_id)
        siblings = [item for item in self.bones if item["parent"] == bone["parent"]]
        ordered = insert_before(siblings, bone, next_id)
        if siblings != ordered:
            positions = iter(ordered)
            self.bones[:] = [next(positions) if item["parent"] == bone["parent"] else item
                             for item in self.bones]
            self._ordered_bones = None
            self._transfers = None
            self._active_textures = None

    def reparent_shape(self, shape_id, target_bone_id, parent_id):
        bone_id, selected = self.shape(shape_id)
        if bone_id == target_bone_id and selected["parent"] == parent_id:
            return
        textures = self.textures(self.frame)
        shapes = textures[bone_id]
        subtree = descendants(shapes, shape_id)
        require(parent_id not in subtree, "图形不能成为自身或其后代的子物体。")
        moved = [dict(shape, parent=parent_id) if shape is selected else shape
                 for shape in shapes if shape["id"] in subtree]
        remaining = [shape for shape in shapes if shape["id"] not in subtree]
        if bone_id == target_bone_id:
            by_id = {shape["id"]: shape for shape in (*remaining, *moved)}
            self.set_texture(bone_id, [by_id[shape["id"]] for shape in shapes])
        else:
            self.set_texture(bone_id, remaining)
            self.set_texture(target_bone_id, textures[target_bone_id] + moved)

    def order_shape(self, shape_id, next_id):
        bone_id, shape = self.shape(shape_id)
        shapes = self.textures(self.frame)[bone_id]
        siblings = [item for item in shapes if item["parent"] == shape["parent"]]
        ordered = insert_before(siblings, shape, next_id)
        if siblings != ordered:
            positions = iter(ordered)
            self.set_texture(bone_id, [next(positions) if item["parent"] == shape["parent"] else item
                                       for item in shapes])

    def add_key(self, bone_id, track, frame):
        bone = self.bone(bone_id)
        if str(frame) in bone[track]:
            return
        if track == "pose_keys":
            value = vars(self.local_pose(bone, frame)).copy()
        else:
            value = self.textures(frame)[bone_id]
        self.set_key(bone_id, track, frame, value)

    def move_key(self, bone_id, track, source, target):
        if not self.can_move_key(bone_id, track, source, target):
            return False
        keys = self.bone(bone_id)[track]
        keys[str(target)] = keys.pop(str(source))
        self._invalidate_track(bone_id, track)
        return True

    def can_move_key(self, bone_id, track, source, target):
        keys = self.bone(bone_id)[track]
        return (1 <= target <= self.data["frame_count"] and str(source) in keys
                and str(target) not in keys and not (track == "pose_keys" and source == 1))

    def delete_key(self, bone_id, track, frame):
        if track == "pose_keys" and frame == 1:
            return False
        if self.bone(bone_id)[track].pop(str(frame), None) is None:
            return False
        self._invalidate_track(bone_id, track)
        return True

    def insert_frame(self, after):
        count = self.data["frame_count"]
        require(1 <= after <= count, "请选择时间轴上的一帧。")
        require(count < MAX_FRAMES, "已达到总帧数上限。")
        require(not any(str(MAX_FRAMES) in bone[track] for bone in self.bones
                        for track in ("pose_keys", "texture_keys")),
                "无法插入帧，超出范围的关键帧已位于可保存的最大帧号。")
        self._shift_frame(after + 1, insert=True)

    def delete_frame(self, frame):
        count = self.data["frame_count"]
        require(1 <= frame <= count, "请选择时间轴上的一帧。")
        require(count > 1, "动画至少需要保留一帧。")
        self._shift_frame(frame, insert=False)

    def _shift_frame(self, frame, insert):
        delta = 1 if insert else -1
        for bone in self.bones:
            for name in ("pose_keys", "texture_keys"):
                track = bone[name]
                new = {}
                if not insert and frame == 1 and name == "pose_keys" and "2" not in track:
                    # The new first frame needs a starting pose even if it was interpolated.
                    new["1"] = vars(self.local_pose(bone, 2)).copy()
                for key, value in track.items():
                    number = int(key)
                    if insert or number != frame:
                        new[str(number + delta) if number >= frame else key] = value
                if new != track:
                    bone[name] = new
                    self._invalidate_track(bone["id"], name)
        self.data["frame_count"] += delta


def insert_before(siblings, item, next_id):
    ordered = [sibling for sibling in siblings if sibling is not item]
    index = next((index for index, sibling in enumerate(ordered) if sibling["id"] == next_id), len(ordered))
    ordered.insert(index, item)
    return ordered


def clone_shapes(shapes, id_map):
    result = deepcopy(shapes)
    for shape in result:
        old_id = shape["id"]
        if old_id not in id_map:
            id_map[old_id] = new_id()
        shape["id"] = id_map[old_id]
    for shape in result:
        shape["parent"] = id_map.get(shape["parent"])
    return result
