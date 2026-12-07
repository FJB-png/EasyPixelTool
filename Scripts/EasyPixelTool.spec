# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path
import os

scripts = Path(SPECPATH)
editor_entry = scripts / "main.py"
export_entry = scripts / "export_cli.py"
icon = str(scripts.parent / "Icon" / "Icon.png")

analysis = Analysis(
    [str(editor_entry), str(export_entry)],
    excludes=["tkinter", "numpy"],
)
archive = PYZ(analysis.pure)
entries = {editor_entry, export_entry}
runtime_hooks = [script for script in analysis.scripts if Path(script[1]) not in entries]
editor_script = next(script for script in analysis.scripts if Path(script[1]) == editor_entry)
export_script = next(script for script in analysis.scripts if Path(script[1]) == export_entry)

editor = EXE(
    archive, runtime_hooks + [editor_script], exclude_binaries=True,
    name="EasyPixelTool", console=False, upx=False,
    icon=icon, version=str(scripts / "version_info.txt"),
)
exporter = EXE(
    archive, runtime_hooks + [export_script], exclude_binaries=True,
    name="EasyPixelExport", console=True, upx=False, icon=icon,
)

# These are the Qt libraries and Windows plugins used by the editor. The
# defaults in the PyInstaller Qt hooks also pull in optional add-ons.
qt_libraries = {
    "pyside6.abi3.dll", "qt6core.dll", "qt6gui.dll", "qt6network.dll",
    "qt6opengl.dll", "qt6openglwidgets.dll", "qt6widgets.dll",
    "qtcore.pyd", "qtgui.pyd", "qtnetwork.pyd", "qtopengl.pyd",
    "qtopenglwidgets.pyd", "qtwidgets.pyd",
    "plugins/platforms/qwindows.dll",
    "plugins/styles/qmodernwindowsstyle.dll",
}
crt_libraries = {
    "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll",
    "vcruntime140.dll", "vcruntime140_1.dll",
}


def include_binary(entry):
    name = entry[0].replace("\\", "/").lower()
    basename = name.rsplit("/", 1)[-1]
    if basename in crt_libraries or basename == "ucrtbase.dll" or basename.startswith("api-ms-win-"):
        return False
    if name.startswith("pyside6/"):
        return name.removeprefix("pyside6/") in qt_libraries
    return True


runtime = Path(os.environ["EASYPIXEL_CRT_DIR"])
binaries = [entry for entry in analysis.binaries if include_binary(entry)]
binaries.extend((name, str(runtime / name), "BINARY") for name in sorted(crt_libraries))
data = [
    entry for entry in analysis.datas
    if not entry[0].lower().endswith(".qm") or Path(entry[0]).name.lower() == "qtbase_zh_cn.qm"
]
package = COLLECT(editor, exporter, binaries, data, upx=False, name="EasyPixelTool")
