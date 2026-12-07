"""EasyPixelTool desktop entry point."""

import os
import sys
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

import diagnostics
from editor import MainWindow

STYLE = """
QMainWindow, QDialog, QWidget { color: #2d2e2a; font-size: 13px; }
QMainWindow, QDialog, QTabBar, #noProject { background: #f4f4f0; }
QMenuBar { background: #f9f9f6; border-bottom: 1px solid #d2d2cc; padding: 2px 5px; }
QMenuBar::item { padding: 5px 10px; }
QMenuBar::item:selected, QMenu::item:selected { background: #f0e2c4; color: #292a26; }
QMenu { background: #fffefa; border: 1px solid #c9c9c3; }
QMenu::item { padding: 5px 22px 5px 24px; }
QMenu::item:disabled { color: #91928d; }
QSplitter::handle { background: #d1d1c9; }
QSplitter::handle:hover { background: #c3ab7b; }
#noProject { color: #64655f; padding-left: 13px; border-bottom: 1px solid #d1d1c9; }
QTabBar::tab { background: #eeeee9; border: 1px solid #d2d2ca; padding: 7px 12px; min-width: 84px; }
QTabBar::tab:selected { background: #fdfdfb; border-bottom: 2px solid #b98b44; }
QPushButton { background: #fdfdfb; border: 1px solid #b8b9b1; border-radius: 5px; padding: 4px 6px; }
QPushButton:hover { background: #f5f2e9; border-color: #988763; }
QPushButton:checked { background: #f1e2c3; border-color: #b48a47; }
QPushButton:disabled { background: #e8e8e3; color: #858681; border-color: #d1d1ca; }
QLineEdit, QSpinBox { background: white; border: 1px solid #30312e; border-radius: 5px; padding: 4px 6px;
                     selection-background-color: #edd6a4; selection-color: #2d2e2a; }
QSpinBox QLineEdit { border: none; padding: 0; }
QLineEdit:focus, QSpinBox:focus { border-color: #986d2a; }
QLineEdit:disabled, QSpinBox:disabled { color: #777871; border-color: #b8b9b1; }
QTreeWidget, QTableView { background: #fcfcf9; border: 0; show-decoration-selected: 1;
                         gridline-color: #ddded7; selection-background-color: #edddba; selection-color: #2d2e2a; }
QTreeWidget::item { min-height: 23px; }
QTreeWidget::item:hover:!selected { background: #f1f0e8; }
QHeaderView { background: #ebebe5; }
QHeaderView::section { background: #ebebe5; border: none; border-right: 1px solid #d7d8d0;
                       border-bottom: 1px solid #d7d8d0; padding: 3px 5px; }
QHeaderView::section:horizontal:hover { background: #eee0c4; }
QTableCornerButton::section { background: #ebebe5; border: 0; }
QStatusBar { background: #f2f2ed; border-top: 1px solid #d7d7d1; }
"""


def icon_path():
    if getattr(sys, "frozen", False):
        directory = Path(sys.executable).parent
    else:
        directory = Path(__file__).resolve().parent.parent
    return directory / "Icon" / "Icon.png"


def application(args):
    QLocale.setDefault(QLocale("zh_CN"))
    app = QApplication(args)
    app.setApplicationName("EasyPixelTool 简单像素工具")
    app.setWindowIcon(QIcon(str(icon_path())))
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    translations = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    for name in ("qtbase_zh_CN", "qt_zh_CN"):
        translator = QTranslator(app)
        if translator.load(name, translations):
            app.installTranslator(translator)
    return app


def settings_path():
    if getattr(sys, "frozen", False):
        directory = Path(sys.executable).parent
    else:
        directory = Path(__file__).resolve().parent.parent / "Release" / "Development"
    return directory / "AppData" / "data.json"


def main():
    app = application(sys.argv)
    # 卡死问题已定位；需要再次排查时设置 EASYPIXEL_DEBUG=1 启用日志。
    if os.environ.get("EASYPIXEL_DEBUG"):
        diagnostics.start(settings_path().parent / "stall.log")
    window = MainWindow(settings_path())
    window.show()
    for arg in sys.argv[1:]:
        path = Path(arg)
        if not arg.startswith("-") and path.suffix.lower() == ".easypixel":
            window.open_project(path)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
