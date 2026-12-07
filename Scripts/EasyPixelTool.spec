# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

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
package = COLLECT(editor, exporter, analysis.binaries, analysis.datas, upx=False, name="EasyPixelTool")
