"""Export pixel previews from a saved project without starting the editor."""

import argparse
import json
import sys
from pathlib import Path

from exporting import check_image_size, export, frame_paths, region_fits
from project import Project, filename_ok


def create_parser():
    parser = argparse.ArgumentParser(prog="EasyPixelExport", description="从 .easypixel 项目导出像素动画或单帧预览。",
                                     allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True, metavar="{gif,frames,frame}")
    descriptions = {"gif": "导出 GIF 动画", "frames": "逐帧导出 PNG 图片", "frame": "导出指定帧的 PNG 图片"}
    for command, description in descriptions.items():
        sub = commands.add_parser(command, help=description, description=description, allow_abbrev=False)
        sub.add_argument("project", type=Path, help="输入 .easypixel 文件")
        output_help = "输出目录" if command == "frames" else "输出 .gif 文件" if command == "gif" else "输出 .png 文件"
        sub.add_argument("-o", "--output", type=Path, required=True, help=output_help)
        sub.add_argument("--crop", type=int, nargs=4, metavar=("X", "Y", "WIDTH", "HEIGHT"),
                         help="裁剪到指定区域，坐标从画布左下角起算，默认整张画布")
        sub.add_argument("--scale", type=int, default=1, metavar="N", help="最近邻整数放大倍数，默认 1")
        sub.add_argument("--overwrite", action="store_true", help="允许替换同名输出文件")
        if command == "frame":
            sub.add_argument("--frame", type=int, required=True, metavar="N", help="要导出的帧号，从 1 开始")
        else:
            sub.add_argument("--start", type=int, default=1, metavar="N", help="起始帧，包含该帧，默认 1")
            sub.add_argument("--end", type=int, metavar="N", help="结束帧，包含该帧，默认项目最后一帧")
        if command == "frames":
            sub.add_argument("--prefix", help="输出文件名前缀，默认项目文件名，编号从 1 开始")
    return parser


def export_preview(parser, args):
    project_file = args.project.expanduser()
    if project_file.suffix.casefold() != ".easypixel":
        parser.error("输入文件必须使用 .easypixel 后缀。")
    project = Project.open(project_file)
    data = project.data
    if args.command == "frame":
        first = last = args.frame
    else:
        first = args.start
        last = data["frame_count"] if args.end is None else args.end
    if not 1 <= first <= last <= data["frame_count"]:
        parser.error(f"帧范围必须介于 1 和 {data['frame_count']} 之间，结束帧不能早于起始帧。")
    frames = range(first, last + 1)
    region = args.crop or (0, 0, data["width"], data["height"])
    if not region_fits(project, region):
        parser.error("裁剪区域必须在画布内，宽度和高度必须为正数。")
    if args.scale < 1:
        parser.error("放大倍数必须为正整数。")
    _, _, width, height = region
    width *= args.scale
    height *= args.scale
    check_image_size(width, height)

    output = args.output.expanduser()
    if args.command == "frames":
        prefix = project.name if args.prefix is None else args.prefix
        if not filename_ok(prefix):
            parser.error("逐帧输出的文件名前缀无效。")
        folder = output.resolve()
        paths = frame_paths(folder, prefix, len(frames))
    else:
        suffix = ".gif" if args.command == "gif" else ".png"
        if output.suffix.casefold() != suffix or not filename_ok(output.name):
            parser.error(f"输出文件名无效或缺少 {suffix} 后缀。")
        folder = output.parent.resolve()
        paths = [folder / output.name]
    folder.mkdir(parents=True, exist_ok=True)
    kind = "gif" if args.command == "gif" else "frames"
    export(project, kind, frames, region, paths, (args.scale,), overwrite=args.overwrite)
    print(json.dumps({"mode": args.command, "source": str(project.path), "start_frame": first, "end_frame": last,
                      "width": width, "height": height, "files": [str(path) for path in paths]}))


def main(argv=None):
    parser = create_parser()
    args = parser.parse_args(argv)
    try:
        export_preview(parser, args)
    except (OSError, ValueError, OverflowError, RuntimeError, MemoryError) as exc:
        print(f"{parser.prog}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.exit(main())
