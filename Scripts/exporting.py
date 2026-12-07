"""Render files at native pixel resolution with no editor overlays."""

import os
import shutil
from pathlib import Path

from PIL import GifImagePlugin, Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter, QTransform

from project import new_id, require
from scene import PixelPathCache, build_scene, paint_shapes


def check_image_size(width, height):
    require(1 <= width <= 32767 and 1 <= height <= 32767 and width * height <= 64_000_000, "导出的图像尺寸超出范围。")


def region_fits(project, region):
    x, y, width, height = region
    return (x >= 0 and y >= 0 and width >= 1 and height >= 1
            and x + width <= project.data["width"] and y + height <= project.data["height"])


def make_image(width, height):
    check_image_size(width, height)
    image = QImage(width, height, QImage.Format.Format_RGBA8888)
    require(not image.isNull(), "无法为导出分配图像内存。")
    image.fill(Qt.GlobalColor.transparent)
    return image


def render_frame(project, frame, x, y, width, height, pixel_cache=None):
    image = make_image(width, height)
    painter = QPainter(image)
    try:
        paint_frame(painter, project, frame, (x, y, width, height), pixel_cache)
    finally:
        painter.end()
    return image


def paint_frame(painter, project, frame, region, pixel_cache, offset=(0, 0)):
    x, y, width, height = region
    bounds = x, y, x + width, y + height
    _, shapes = build_scene(project, frame, True, bounds, pixel_cache=pixel_cache)
    left, top = offset
    painter.setWorldTransform(QTransform(1, 0, 0, -1, left - x, top + y + height))
    paint_shapes(painter, shapes)


def frame_paths(folder, name, count):
    return [Path(folder) / f"{name}{sequence}.png" for sequence in range(1, count + 1)]


def save_png(image, path):
    if not image.save(str(path), "PNG"):
        raise OSError("无法写入文件 " + str(path))


def export_frames(project, frames, region, paths, scale=1):
    _, _, width, height = region
    check_image_size(width * scale, height * scale)
    cache = PixelPathCache()
    for frame, path in zip(frames, paths):
        image = render_frame(project, frame, *region, pixel_cache=cache)
        if scale != 1:
            image = image.scaled(width * scale, height * scale, Qt.AspectRatioMode.IgnoreAspectRatio,
                                 Qt.TransformationMode.FastTransformation)
        save_png(image, path)


def export_sheet(project, frames, region, rows, columns, path):
    require(rows * columns >= len(frames), "精灵表的行列数不足以容纳全部帧。")
    _, _, width, height = region
    sheet = make_image(columns * width, rows * height)
    cache = PixelPathCache()
    painter = QPainter(sheet)
    try:
        for offset, frame in enumerate(frames):
            row, column = divmod(offset, columns)
            paint_frame(painter, project, frame, region, cache, (column * width, row * height))
    finally:
        painter.end()
    save_png(sheet, path)


def gif_frame(image, scale):
    frame = Image.frombuffer("RGBA", (image.width(), image.height()), image.constBits(), "raw",
                             "RGBA", image.bytesPerLine(), 1)
    alpha = frame.getchannel("A")
    mask = alpha.point(lambda component: 255 if component < 128 else 0)
    colors = frame.convert("RGB")
    colors.paste((0, 0, 0), mask=mask)
    indexed = colors.quantize(colors=255, method=Image.Quantize.MEDIANCUT)
    palette = indexed.getpalette()
    indexed.putpalette(palette + [0] * (768 - len(palette)))
    indexed.paste(255, mask=mask)
    if scale != 1:
        indexed = indexed.resize((frame.width * scale, frame.height * scale), Image.Resampling.NEAREST)
    return indexed


def export_gif(project, frames, region, scale, path):
    _, _, width, height = region
    check_image_size(width * scale, height * scale)
    fps = min(project.data["fps"], 100)
    cache = PixelPathCache()
    options = {"transparency": 255, "disposal": 2, "optimize": False}
    global_palette = None
    with Path(path).open("wb") as stream:
        for index, frame in enumerate(frames):
            image = gif_frame(render_frame(project, frame, *region, pixel_cache=cache), scale)
            if index == 0:
                header, _ = GifImagePlugin.getheader(image, info=dict(options, loop=0, background=255))
                stream.writelines(header)
                global_palette = image.getpalette()
            duration = 10 * (round((index + 1) * 100 / fps) - round(index * 100 / fps))
            stream.writelines(GifImagePlugin.getdata(image, duration=duration,
                                                    include_color_table=image.getpalette() != global_palette, **options))
        stream.write(b";")


def export(project, kind, frames, region, paths, options=(), *, overwrite=True):
    require(kind in ("frames", "sheet", "gif"), "未知的导出格式。")
    require(frames and all(1 <= frame <= project.data["frame_count"] for frame in frames), "导出帧超出项目范围。")
    require(region_fits(project, region), "导出区域超出画布范围。")
    require(len(paths) == (len(frames) if kind == "frames" else 1), "导出文件数量与帧范围不匹配。")
    if not overwrite:
        for path in paths:
            if os.path.lexists(path):
                raise FileExistsError(f"目标文件已存在：{path}。如需替换，请指定 --overwrite。")

    # Finish encoding every output before replacing any destination file.
    # mkdtemp retries TMP_MAX times when the folder refuses new files, so the
    # staging folder is created with one attempt and fails fast instead.
    stage = Path(paths[0].parent) / f".easypixel-{new_id()[:12]}"
    stage.mkdir()
    keep_backups = False
    try:
        output = stage / "output"
        output.mkdir()
        staged = [output / path.name for path in paths]
        if kind == "frames":
            export_frames(project, frames, region, staged, *options)
        elif kind == "sheet":
            export_sheet(project, frames, region, *options, staged[0])
        elif kind == "gif":
            export_gif(project, frames, region, *options, staged[0])

        if overwrite and len(paths) == 1:
            os.replace(staged[0], paths[0])
            return

        backup = stage / "backup"
        if overwrite:
            backup.mkdir()
        replaced, installed = [], []
        try:
            for source, target in zip(staged, paths):
                if overwrite:
                    if os.path.lexists(target):
                        if target.is_dir():
                            raise IsADirectoryError("导出目标已被同名目录占用 " + str(target))
                        previous = backup / target.name
                        os.replace(target, previous)
                        replaced.append((previous, target))
                    os.replace(source, target)
                elif os.name == "nt":
                    os.rename(source, target)
                else:
                    os.link(source, target)
                installed.append(target)
        except OSError as failure:
            backed_up = {target for _, target in replaced}
            try:
                for previous, target in reversed(replaced):
                    os.replace(previous, target)
                for path in reversed(installed):
                    if path not in backed_up:
                        path.unlink(missing_ok=True)
            except OSError as rollback_error:
                keep_backups = True
                raise OSError(f"{failure}\n回滚失败，剩余备份位于 {backup}\n{rollback_error}") from rollback_error
            raise
    finally:
        if not keep_backups:
            shutil.rmtree(stage, ignore_errors=True)
