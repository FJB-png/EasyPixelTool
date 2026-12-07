import json
import math
import sys
from copy import deepcopy
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtCore import QPointF

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from exporting import export, render_frame
from project import Pose, Project, write_json
from scene import PixelPathCache, build_scene
from settings import Settings


@pytest.fixture
def project(tmp_path):
    return Project.create(16, 16, tmp_path / "角色.easypixel")


def test_normalized_bone_coordinates_and_shortest_interpolation(project):
    root = project.add_bone((0, 0), (20, 0), None)
    child = project.add_bone((10, 3), (15, 3), root)
    shape_id = project.add_shape("line", [(10, 2), (12, 2)], root, None)
    assert project.shape(shape_id)[1]["vertices"][0] == [0.5, 2]
    project.frame = 3
    project.set_pose(root, Pose(0, 0, 0, 40))
    poses = project.world_poses(3)
    assert poses[child] == Pose(20, 3, 0, 5)
    assert project.world_poses(2)[child].x == 15
    assert poses[root].to_world(*project.shape(shape_id)[1]["vertices"][0]) == (20, 2)
    project.set_pose(root, Pose(0, 0, -170, 40))
    project.frame = 1
    project.set_pose(root, Pose(0, 0, 170, 20))
    assert project.world_poses(2)[root].angle == 180


def test_hidden_keys_do_not_interpolate_and_survive_save(project):
    root = project.add_bone((0, 0), (4, 0), None)
    project.frame = 20
    project.set_pose(root, Pose(40, 0, 20, 4))
    project.data["frame_count"] = 10
    assert project.world_poses(10)[root].x == 0
    assert not project.delete_key(root, "pose_keys", 1)
    assert not project.move_key(root, "pose_keys", 1, 2)
    assert not project.move_key(root, "pose_keys", 20, 1)
    project.save()
    loaded = Project.open(project.path)
    loaded.data["frame_count"] = 24
    assert loaded.world_poses(20)[root].x == 40
    loaded.data["loop"] = True
    assert loaded.world_poses(24)[root].x == 8


def test_reparent_bone_preserves_world_pose_at_its_keys(project):
    first = project.add_bone((1, 1), (4, 1), None)
    second = project.add_bone((6, 1), (9, 1), None)
    child = project.add_bone((2, 3), (2, 8), first)
    project.frame = 9
    project.set_pose(second, Pose(7, 5, 70, 6))
    project.set_pose(child, Pose(0.7, 4, 45, 8))
    expected = {frame: project.world_poses(frame)[child] for frame in (1, 9)}
    project.reparent_bone(child, second)
    for frame, pose in expected.items():
        actual = project.world_poses(frame)[child]
        assert all(math.isclose(vars(actual)[field], value, abs_tol=1e-9) for field, value in vars(pose).items())
    with pytest.raises(ValueError):
        project.reparent_bone(second, child)


def test_sibling_order_keeps_subtrees_and_persists(project):
    first = project.add_bone((0, 0), (4, 0), None)
    second = project.add_bone((8, 1), (16, 1), None)
    child = project.add_bone((8, 1), (12, 1), second)
    line = project.add_shape("line", [(1, 1), (3, 2)], second, None)
    outside = project.add_shape("line", [(2, 2), (4, 3)], second, None)
    nested = project.add_shape("line", [(1, 1), (3, 2)], second, line)
    project.frame = 3
    before = project.checkpoint()
    project.order_bone(second, first)
    project.order_shape(outside, line)
    assert project.commit(before)
    assert [bone["id"] for bone in project.ordered_bones()] == [second, child, first]
    assert [shape["id"] for shape in project.textures(3)[second]] == [outside, line, nested]
    assert [shape["id"] for shape in project.textures(1)[second]] == [line, outside, nested]
    project.undo()
    assert [bone["id"] for bone in project.ordered_bones()] == [first, second, child]
    project.redo()
    project.save()
    assert [bone["id"] for bone in Project.open(project.path).ordered_bones()] == [second, child, first]


def test_texture_transfer_preserves_later_snapshots_and_undo(project):
    first = project.add_bone((0, 0), (4, 0), None)
    second = project.add_bone((8, 1), (16, 1), None)
    parent = project.add_shape("polygon", [(1, 1), (4, 1), (4, 5)], first, None)
    child = project.add_shape("line", [(1, 1), (3, 2)], first, parent)
    project.add_key(first, "texture_keys", 10)
    old_later = deepcopy(project.bone(first)["texture_keys"]["10"])
    project.frame = 5
    before = project.checkpoint()
    project.reparent_shape(parent, second, None)
    project.commit(before)
    assert project.shape(child)[0] == second
    assert project.shape(child)[1]["parent"] == parent
    assert project.shape(child, 10)[0] == first
    assert not project.textures(10)[second]
    assert project.bone(first)["texture_keys"]["10"] == old_later
    project.undo()
    assert project.shape(child)[0] == first
    project.redo()
    assert project.shape(child)[0] == second


def test_caches_and_undo_do_not_share_mutable_edits(project):
    first = project.add_bone((0, 0), (4, 0), None)
    second = project.add_bone((8, 1), (16, 1), None)
    shape = project.add_shape("line", [(1, 2), (5, 3)], first, None)
    project.add_key(first, "texture_keys", 10)
    project.textures(6)
    project.frame = 5
    before = project.checkpoint()
    project.reparent_shape(shape, second, None)
    project.commit(before)
    assert project.shape(shape, 6)[0] == second
    assert project.shape(shape, 10)[0] == first
    assert project.move_key(first, "texture_keys", 10, 12)
    assert project.shape(shape, 10)[0] == second
    assert project.shape(shape, 12)[0] == first
    project.frame = 12
    before_color = project.checkpoint()
    project.edit_shape(shape, color=[255, 0, 0, 255])
    project.commit(before_color)
    assert project.shape(shape)[1]["color"] == [255, 0, 0, 255]
    project.undo()
    assert project.shape(shape)[1]["color"] == [0, 0, 0, 255]
    assert project.shape(shape)[0] == first
    project.redo()
    assert project.shape(shape)[1]["color"] == [255, 0, 0, 255]


def test_export_native_pixels_masks_order_and_transparency(project, tmp_path):
    bone = project.add_bone((0, 0), (8, 0), None)
    project.color = (255, 0, 0, 255)
    parent = project.add_shape("polygon", [(1, 1), (6, 1), (6, 6), (1, 6)], bone, None)
    project.color = (0, 255, 0, 255)
    line = project.add_shape("line", [(0, 2), (8, 2)], bone, parent)
    image = render_frame(project, 1, 0, 0, 8, 8)
    assert image.pixelColor(3, 5).getRgb() == (0, 255, 0, 255)
    assert image.pixelColor(3, 4).getRgb() == (255, 0, 0, 255)
    assert image.pixelColor(6, 5).alpha() == 0
    project.frame = 2
    project.edit_shape(line, color=[0, 0, 255, 255])
    region = (0, 0, 8, 8)
    frames = range(1, 3)
    still = [tmp_path / f"帧{i}.png" for i in (1, 2)]
    export(project, "frames", frames, region, still, ())
    with Image.open(still[1]) as png:
        assert png.getpixel((3, 5)) == (0, 0, 255, 255)
    sheet_path = tmp_path / "精灵表.png"
    export(project, "sheet", frames, region, [sheet_path], (2, 2))
    with Image.open(sheet_path) as sheet:
        assert sheet.size == (16, 16)
        assert sheet.getpixel((3, 5)) == (0, 255, 0, 255)
        assert sheet.getpixel((11, 5)) == (0, 0, 255, 255)
        assert sheet.getpixel((3, 13))[3] == 0
    gif_path = tmp_path / "预览.gif"
    export(project, "gif", frames, region, [gif_path], (2,))
    with Image.open(gif_path) as gif:
        assert gif.size == (16, 16)
        assert gif.info["loop"] == 0
        assert gif.n_frames == 2
        assert gif.convert("RGBA").getpixel((6, 10)) == (0, 255, 0, 255)
        gif.seek(1)
        assert gif.convert("RGBA").getpixel((6, 10)) == (0, 0, 255, 255)
        assert gif.convert("RGBA").getpixel((12, 10))[3] == 0


def test_cached_line_pixels_match_across_crop_bounds(project):
    bone = project.add_bone((0, 0), (8, 0), None)
    project.add_shape("line", [(0, 0), (6, 6)], bone, None)
    cache = PixelPathCache()
    full = render_frame(project, 1, 0, 0, 8, 8, pixel_cache=cache)
    cropped = render_frame(project, 1, 2, 2, 4, 4, pixel_cache=cache)
    for y in range(4):
        for x in range(4):
            assert cropped.pixelColor(x, y) == full.pixelColor(x + 2, y + 2)
            assert cropped.pixelColor(x, y).alpha() == (255 if x + y == 3 else 0)


@pytest.mark.parametrize("zoom", [2, 8])
def test_vector_preview_keeps_line_width_and_nested_masks(project, zoom):
    bone = project.add_bone((0, 0), (8, 0), None)
    mask = project.add_shape("polygon", [(2, 2), (8, 2), (8, 8), (2, 8)], bone, None)
    line = project.add_shape("line", [(1, 4.25), (10, 4.25)], bone, mask)
    child = project.add_shape("polygon", [(3, 3), (9, 3), (9, 6), (3, 6)], bone, line)
    _, scene = build_scene(project, 1, False, (0, 0, 16, 16), zoom)
    items = {item.shape["id"]: item for item in scene}

    assert items[mask].path.contains(QPointF(3, 3))
    assert items[line].path.boundingRect().height() * zoom == pytest.approx(3)
    assert items[line].visible_path.contains(QPointF(4, 4.25))
    assert not items[line].visible_path.contains(QPointF(1.5, 4.25))
    assert items[child].visible_path.contains(QPointF(4, 4.25))
    assert not items[child].visible_path.contains(QPointF(4, 5.5))
    assert not items[child].visible_path.contains(QPointF(8.5, 4.25))


def test_export_restores_previous_file_on_partial_install(project, tmp_path):
    target = tmp_path / "existing.png"
    target.write_bytes(b"previous")
    directory = tmp_path / "occupied.png"
    directory.mkdir()
    with pytest.raises(OSError):
        export(project, "frames", range(1, 3), (0, 0, 8, 8), [target, directory], ())
    assert target.read_bytes() == b"previous"
    assert directory.is_dir()


def test_insert_and_delete_frame_shift_all_tracks_and_hidden_keys(project):
    first = project.add_bone((0, 0), (4, 0), None)
    second = project.add_bone((6, 0), (8, 0), None)
    project.frame = 5
    project.set_pose(first, Pose(6, 0, 0, 4))
    project.add_shape("line", [(1, 2), (4, 2)], second, None)
    project.add_key(first, "texture_keys", 29)
    original = project.checkpoint()
    project.insert_frame(4)
    project.commit(original)
    assert project.data["frame_count"] == 25
    assert set(project.bone(first)["pose_keys"]) == {"1", "6"}
    assert set(project.bone(first)["texture_keys"]) == {"30"}
    assert set(project.bone(second)["texture_keys"]) == {"6"}
    project.undo()
    assert project.data == original
    project.redo()
    project.delete_frame(6)
    assert project.data["frame_count"] == 24
    assert set(project.bone(first)["pose_keys"]) == {"1"}
    assert set(project.bone(first)["texture_keys"]) == {"29"}
    assert not project.bone(second)["texture_keys"]


def test_delete_first_frame_preserves_required_pose_and_discards_texture(project):
    bone = project.add_bone((0, 0), (4, 0), None)
    project.add_shape("line", [(1, 2), (4, 2)], bone, None)
    project.frame = 3
    project.set_pose(bone, Pose(6, 0, 0, 4))
    second = project.world_poses(2)[bone]
    project.delete_frame(1)
    assert project.world_poses(1)[bone] == second
    assert not project.textures(1)[bone]
    project.save()
    assert Project.open(project.path).world_poses(1)[bone] == second
    project.data["frame_count"] = 1
    with pytest.raises(ValueError):
        project.delete_frame(1)


def test_streamed_gif_keeps_frame_delays_and_clears_previous_pixels(project, tmp_path):
    bone = project.add_bone((0, 0), (4, 0), None)
    project.color = (255, 0, 0, 255)
    first = project.add_shape("line", [(0, 0), (2, 0)], bone, None)
    project.frame = 2
    project.delete_object("shape", first)
    project.color = (0, 255, 0, 255)
    project.add_shape("line", [(3, 3), (5, 3)], bone, None)
    path = tmp_path / "palette-and-timing.gif"
    export(project, "gif", range(1, 4), (0, 0, 8, 8), [path], (1,))
    with Image.open(path) as animation:
        assert animation.n_frames == 3
        assert animation.info["duration"] == 80
        assert animation.convert("RGBA").getpixel((1, 7)) == (255, 0, 0, 255)
        animation.seek(1)
        assert animation.info["duration"] == 90
        assert animation.convert("RGBA").getpixel((1, 7))[3] == 0
        assert animation.convert("RGBA").getpixel((4, 4)) == (0, 255, 0, 255)


def test_history_reuses_unedited_tracks_and_invalidates_changed_track(project):
    first = project.add_bone((0, 0), (4, 0), None)
    project.add_bone((6, 0), (8, 0), None)
    before = project.checkpoint()
    project.frame = 3
    project.set_pose(first, Pose(6, 0, 0, 4))
    saved = project.checkpoint()
    assert before["bones"][0]["pose_keys"] is not saved["bones"][0]["pose_keys"]
    assert before["bones"][1]["pose_keys"] is saved["bones"][1]["pose_keys"]
    project.commit(before)
    project.undo()
    project.set_pose(first, Pose(9, 0, 0, 4))
    assert "3" not in before["bones"][0]["pose_keys"]
    assert saved["bones"][0]["pose_keys"]["3"]["x"] == 6


def test_pasted_bone_keeps_its_world_pose_under_a_new_parent(project):
    first = project.add_bone((0, 0), (10, 0), None)
    child = project.add_bone((5, 0), (5, 5), first)
    project.frame = 7
    project.set_pose(first, Pose(20, 30, 90, 10))
    other = project.add_bone((100, 100), (140, 100), None)
    keys = project.bone(child)["pose_keys"]
    world = {key: vars(project.world_poses(int(key), int(key) > project.data["frame_count"])[child])
             for key in keys}
    placed = project.place_pose_keys(keys, other, world)
    assert placed.keys() == keys.keys()
    for key, pose in placed.items():
        frame = int(key)
        rebuilt = Pose.from_data(pose).under(project.world_poses(frame)[other])
        expected = Pose.from_data(world[key])
        assert (rebuilt.x, rebuilt.y) == pytest.approx((expected.x, expected.y))
        assert rebuilt.angle == pytest.approx(expected.angle)
        assert rebuilt.length == pytest.approx(expected.length)
    naive = Pose.from_data(keys["1"]).under(project.world_poses(1)[other])
    original = Pose.from_data(world["1"])
    assert (naive.x, naive.y) != pytest.approx((original.x, original.y))


def test_project_name_follows_its_file_name(project, tmp_path):
    assert project.name == "角色"
    assert "name" not in project.data

    renamed = tmp_path / "新名字.easypixel"
    project.save(renamed)
    assert project.name == "新名字"
    assert "name" not in json.loads(renamed.read_text(encoding="utf-8"))


def test_write_json_keeps_the_original_when_replacing_is_refused(tmp_path, monkeypatch):
    import project as project_module

    target = tmp_path / "角色.easypixel"
    target.write_text("旧内容", encoding="utf-8")

    def refuse_replace(source, destination):
        raise PermissionError(13, "拒绝访问")

    def unexpected_retry(delay):
        pytest.fail("Permanent access errors must not be retried")

    monkeypatch.setattr(project_module.time, "sleep", unexpected_retry)
    monkeypatch.setattr(project_module.os, "replace", refuse_replace)
    with pytest.raises(PermissionError):
        write_json(target, {"version": 1, "width": 16})
    assert target.read_text(encoding="utf-8") == "旧内容"
    assert not list(tmp_path.glob(".*.tmp"))


def test_write_json_retries_a_temporary_windows_lock(tmp_path, monkeypatch):
    import project as project_module

    target = tmp_path / "角色.easypixel"
    target.write_text("旧内容", encoding="utf-8")
    original_replace = project_module.os.replace
    waits = []

    def replace_after_lock(source, destination):
        if not waits:
            error = PermissionError(13, "文件正在使用")
            error.winerror = 32
            raise error
        original_replace(source, destination)

    monkeypatch.setattr(project_module.time, "sleep", waits.append)
    monkeypatch.setattr(project_module.os, "replace", replace_after_lock)
    write_json(target, {"version": 1})
    assert waits == [0.04]
    assert json.loads(target.read_text(encoding="utf-8")) == {"version": 1}


def test_repeated_project_save_does_not_rewrite_unchanged_preferences(tmp_path, monkeypatch):
    import settings as settings_module

    calls = []
    original_write = settings_module.write_json

    def record_write(path, data):
        calls.append(path)
        original_write(path, data)

    monkeypatch.setattr(settings_module, "write_json", record_write)
    location = tmp_path / "AppData" / "data.json"
    target = tmp_path / "角色.easypixel"
    settings = Settings(location)
    settings.remember(target)
    settings.save()
    settings.remember(target)
    settings.save()
    assert calls == [location]
    assert Settings(location).recent == [target]
