import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

from exporting import render_frame
from project import Pose, Project


@pytest.fixture
def project(tmp_path):
    project = Project.create(12, 10, tmp_path / "角色 预览.easypixel")
    project.data["frame_count"] = 3
    bone = project.add_bone((0, 0), (4, 0), None)
    project.color = (210, 44, 17, 255)
    mask = project.add_shape("polygon", [(2, 2), (8, 2), (8, 8), (2, 8)], bone, None)
    project.color = (12, 130, 248, 255)
    shape = project.add_shape("line", [(0, 4), (10, 4)], bone, mask)
    project.frame = 3
    project.set_pose(bone, Pose(2, 0, 0, 4))
    project.edit_shape(shape, color=[0, 200, 80, 255])
    project.save()
    return project


def run_cli(*args, cwd):
    return subprocess.run([sys.executable, str(SCRIPTS / "export_cli.py"), *map(str, args)], cwd=cwd,
                          env=dict(os.environ, QT_QPA_PLATFORM="offscreen"), encoding="utf-8",
                          capture_output=True, timeout=20, check=False)


def export_files(project, *args):
    result = run_cli(*args, cwd=project.path.parent)
    assert result.returncode == 0, result.stderr
    assert not result.stderr
    return json.loads(result.stdout)


def test_cli_exports_png_sequence_single_frame_and_gif(project, tmp_path):
    before = project.path.read_bytes()
    input_file = project.path.name
    still = export_files(project, "frame", input_file, "--frame", 2, "--output", "单帧/预览.png",
                         "--crop", 1, 2, 8, 6, "--scale", 2)
    assert still["mode"] == "frame" and still["start_frame"] == still["end_frame"] == 2
    assert still["source"] == str(project.path)
    assert (still["width"], still["height"]) == (16, 12)
    assert still["files"] == [str(tmp_path / "单帧" / "预览.png")]
    with Image.open(still["files"][0]) as png:
        native = render_frame(project, 2, 1, 2, 8, 6)
        expected = Image.frombytes("RGBA", (8, 6), bytes(native.constBits())).resize((16, 12), Image.Resampling.NEAREST)
        assert png.tobytes() == expected.tobytes()

    sequence = export_files(project, "frames", input_file, "-o", "逐帧", "--start", 2, "--end", 3, "--prefix", "角色_")
    assert [Path(path).name for path in sequence["files"]] == ["角色_1.png", "角色_2.png"]
    with Image.open(sequence["files"][1]) as png:
        assert png.getpixel((7, 5)) == (0, 200, 80, 255)
        assert png.getpixel((0, 5))[3] == 0
    animation = export_files(project, "gif", input_file, "--output", "预览.gif", "--scale", 3)
    with Image.open(animation["files"][0]) as gif:
        assert gif.n_frames == 3
        assert gif.info["loop"] == 0
        assert gif.size == (36, 30)
        gif.seek(2)
        assert gif.convert("RGBA").getpixel((21, 15)) == (0, 200, 80, 255)
    assert project.path.read_bytes() == before


def test_cli_rejects_existing_output_without_overwrite(project, tmp_path):
    output = tmp_path / "现有.png"
    output.write_bytes(b"existing")
    arguments = ("frame", project.path, "--frame", 1, "-o", output)
    failure = run_cli(*arguments, cwd=tmp_path)
    assert failure.returncode == 1 and "--overwrite" in failure.stderr
    assert not failure.stdout and output.read_bytes() == b"existing"
    export_files(project, *arguments, "--overwrite")
    with Image.open(output) as image:
        assert image.size == (12, 10)


@pytest.mark.parametrize("options", [("--frame", 0), ("--frame", 4), ("--frame", 1, "--crop", 0, 0, 13, 5)])
def test_cli_reports_invalid_frame_or_crop(project, tmp_path, options):
    destination = tmp_path / "未创建" / "无效.png"
    failure = run_cli("frame", project.path, "-o", destination, *options, cwd=tmp_path)
    assert failure.returncode == 2
    assert not failure.stdout and not destination.parent.exists()
