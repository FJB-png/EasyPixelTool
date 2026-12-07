"""Chinese-language file, project, shortcut, and export dialogs."""

import math
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QKeySequenceEdit,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from colors import checkerboard, dialog_buttons, spin_box
from exporting import frame_paths, region_fits, render_frame
from project import filename_ok


def notify(parent, title, message):
    box = QMessageBox(QMessageBox.Icon.Warning, title, message, parent=parent)
    box.addButton("确认", QMessageBox.ButtonRole.AcceptRole)
    box.exec()


def confirm_overwrite(parent, paths):
    existing = [path for path in paths if path.exists()]
    if not existing:
        return True
    box = QMessageBox(QMessageBox.Icon.Question, "替换文件", f"有 {len(existing)} 个同名文件。是否替换？", parent=parent)
    accept = box.addButton("替换", QMessageBox.ButtonRole.AcceptRole)
    cancel = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(cancel)
    box.exec()
    return box.clickedButton() is accept


def choose_path(parent, title, location, mode):
    dialog = QFileDialog(parent, title, str(location))
    for label, caption in ((QFileDialog.DialogLabel.LookIn, "位置"), (QFileDialog.DialogLabel.FileName, "文件名"),
                           (QFileDialog.DialogLabel.FileType, "文件类型"), (QFileDialog.DialogLabel.Reject, "取消")):
        dialog.setLabelText(label, caption)
    if mode == "folder":
        dialog.setFileMode(QFileDialog.FileMode.Directory)
        dialog.setOption(QFileDialog.Option.ShowDirsOnly)
        dialog.setLabelText(QFileDialog.DialogLabel.Accept, "选择")
    else:
        dialog.setNameFilter("简单像素项目 (*.easypixel)")
        if mode == "save":
            dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
            dialog.setDefaultSuffix("easypixel")
            dialog.setOption(QFileDialog.Option.DontConfirmOverwrite)
            dialog.setLabelText(QFileDialog.DialogLabel.Accept, "保存")
        else:
            dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
            dialog.setLabelText(QFileDialog.DialogLabel.Accept, "打开")
    if dialog.exec() == QDialog.DialogCode.Accepted:
        return Path(dialog.selectedFiles()[0])
    return None


def project_name(text):
    name = text.strip()
    if name.lower().endswith(".easypixel"):
        name = name[: -len(".easypixel")]
    return name


class FolderField(QWidget):
    def __init__(self, folder, parent):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.field = QLineEdit(str(folder))
        layout.addWidget(self.field, 1)
        browse = QPushButton("浏览")
        browse.clicked.connect(self.browse)
        layout.addWidget(browse)

    def browse(self):
        path = choose_path(self, "选择文件夹", self.path, "folder")
        if path:
            self.field.setText(str(path))

    @property
    def path(self):
        return Path(self.field.text().strip()).expanduser()

    def is_valid(self):
        return bool(self.field.text().strip()) and self.path.is_absolute() and self.path.is_dir()


class NewProjectDialog(QDialog):
    def __init__(self, folder, parent):
        super().__init__(parent)
        self.setWindowTitle("新建项目")
        self.setMinimumWidth(435)
        layout = QFormLayout(self)
        self.name = QLineEdit()
        self.width_field = spin_box(1, 32767, 64)
        self.height_field = spin_box(1, 32767, 64)
        self.folder = FolderField(folder, self)
        layout.addRow("项目名称", self.name)
        layout.addRow("画布宽度", self.width_field)
        layout.addRow("画布高度", self.height_field)
        layout.addRow("项目文件夹", self.folder)
        layout.addRow(dialog_buttons(self, "新建"))
        self.name.setFocus()

    def accept(self):
        if not filename_ok(project_name(self.name.text())):
            notify(self, "名称无效", "请输入有效的项目名称。")
        elif not self.folder.is_valid():
            notify(self, "文件夹无效", "请选择一个现有文件夹。")
        else:
            super().accept()

    @property
    def values(self):
        name = project_name(self.name.text())
        return self.width_field.value(), self.height_field.value(), self.folder.path / (name + ".easypixel")


class ShortcutDialog(QDialog):
    def __init__(self, shortcuts, defaults, labels, parent):
        super().__init__(parent)
        self.setWindowTitle("设置快捷键")
        self.setMinimumSize(380, 520)
        self.defaults = defaults
        self.labels = labels
        self.fields = {}
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        contents = QWidget()
        form = QFormLayout(contents)
        for name, label in labels.items():
            field = QKeySequenceEdit(QKeySequence.fromString(shortcuts[name], QKeySequence.SequenceFormat.PortableText))
            field.setMaximumSequenceLength(1)
            field.setClearButtonEnabled(True)
            form.addRow(label, field)
            self.fields[name] = field
        scroll.setWidget(contents)
        outer.addWidget(scroll)
        bottom = QHBoxLayout()
        restore = QPushButton("恢复默认")
        restore.clicked.connect(self.restore)
        bottom.addWidget(restore)
        bottom.addWidget(dialog_buttons(self), 1)
        outer.addLayout(bottom)

    @property
    def shortcuts(self):
        return {name: field.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
                for name, field in self.fields.items()}

    def restore(self):
        for name, field in self.fields.items():
            field.setKeySequence(QKeySequence.fromString(self.defaults[name], QKeySequence.SequenceFormat.PortableText))

    def accept(self):
        used = {}
        for name, shortcut in self.shortcuts.items():
            if shortcut and shortcut in used:
                notify(self, "快捷键重复", f"{self.labels[used[shortcut]]}和{self.labels[name]}使用了相同的快捷键。")
                return
            if shortcut:
                used[shortcut] = name
        super().accept()


class CropPreview(QWidget):
    def __init__(self, image, region):
        super().__init__()
        self.image = image
        self.region = region
        self.anchor = None
        self.setMinimumSize(380, 270)

    def target(self):
        ratio = min((self.width() - 24) / self.image.width(), (self.height() - 24) / self.image.height())
        width, height = self.image.width() * ratio, self.image.height() * ratio
        return QRectF((self.width() - width) / 2, (self.height() - height) / 2, width, height)

    def paintEvent(self, event):
        painter = QPainter(self)
        target = self.target()
        checkerboard(painter, target, 10)
        painter.drawImage(target, self.image)
        x, y, width, height = self.region
        scale = target.width() / self.image.width()
        rect = QRectF(target.x() + x * scale, target.bottom() - (y + height) * scale, width * scale, height * scale)
        painter.setPen(QPen(QColor("#a26b13"), 2))
        painter.setBrush(QColor(188, 135, 42, 40))
        painter.drawRect(rect)
        painter.end()

    def pixel_at(self, point):
        target = self.target()
        width, height = self.image.width(), self.image.height()
        x = math.floor((point.x() - target.left()) * width / target.width())
        top = math.floor((point.y() - target.top()) * height / target.height())
        return max(0, min(width - 1, x)), height - 1 - max(0, min(height - 1, top))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.target().contains(event.position()):
            self.anchor = self.pixel_at(event.position())
            self.update_region(event.position())

    def mouseMoveEvent(self, event):
        if self.anchor is not None:
            self.update_region(event.position())

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.anchor is not None:
            self.update_region(event.position())
            self.anchor = None

    def update_region(self, point):
        x, y = self.pixel_at(point)
        left, bottom = self.anchor
        self.region = min(x, left), min(y, bottom), abs(x - left) + 1, abs(y - bottom) + 1
        self.update()


EXPORT_LABELS = {"frames": "逐帧导出", "sheet": "导出精灵表", "gif": "导出动画"}


class ExportDialog(QDialog):
    def __init__(self, project, kind, parent):
        super().__init__(parent)
        self.project, self.kind = project, kind
        self.setWindowTitle(EXPORT_LABELS[kind])
        self.setMinimumWidth(455)
        form = QFormLayout(self)
        data = project.data
        width, height, frame_count = data["width"], data["height"], data["frame_count"]
        self.folder = FolderField(project.path.parent, self)
        self.name = QLineEdit(project.path.stem)
        self.x, self.y = spin_box(0, width - 1, 0), spin_box(0, height - 1, 0)
        self.width_field, self.height_field = spin_box(1, width, width), spin_box(1, height, height)
        self.first, self.last = spin_box(1, frame_count, 1), spin_box(1, frame_count, frame_count)
        form.addRow("目标文件夹", self.folder)
        form.addRow("文件名", self.name)
        form.addRow("区域左下角 X", self.x)
        form.addRow("区域左下角 Y", self.y)
        form.addRow("区域宽度", self.width_field)
        form.addRow("区域高度", self.height_field)
        choose = QPushButton("在画布上选区")
        choose.clicked.connect(self.select_region)
        form.addRow("", choose)
        form.addRow("起始帧", self.first)
        form.addRow("结束帧", self.last)
        if kind == "sheet":
            columns = math.ceil(math.sqrt(frame_count))
            self.rows = spin_box(1, 32767, math.ceil(frame_count / columns))
            self.columns = spin_box(1, 32767, columns)
            form.addRow("行数", self.rows)
            form.addRow("列数", self.columns)
        elif kind == "gif":
            self.scale = spin_box(1, 32767, 1)
            form.addRow("放大倍数", self.scale)
        form.addRow(dialog_buttons(self, "导出"))

    @property
    def region(self):
        return self.x.value(), self.y.value(), self.width_field.value(), self.height_field.value()

    @property
    def frames(self):
        return range(self.first.value(), self.last.value() + 1)

    def select_region(self):
        data = self.project.data
        try:
            image = render_frame(self.project, self.project.frame, 0, 0, data["width"], data["height"])
        except ValueError as exc:
            notify(self, "无法预览", str(exc))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("选择导出区域")
        layout = QVBoxLayout(dialog)
        preview = CropPreview(image, self.region)
        layout.addWidget(preview, 1)
        layout.addWidget(dialog_buttons(dialog))
        dialog.resize(560, 460)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            for control, value in zip((self.x, self.y, self.width_field, self.height_field), preview.region):
                control.setValue(value)

    def accept(self):
        name = self.name.text().strip()
        suffix = ".gif" if self.kind == "gif" else ".png"
        base = name[:-len(suffix)] if name.lower().endswith(suffix) else name
        if not self.folder.is_valid() or not filename_ok(base):
            notify(self, "文件名或文件夹无效", "请选择现有文件夹并输入有效的文件名。")
            return
        if not region_fits(self.project, self.region) or not self.frames:
            notify(self, "范围无效", "请检查区域是否在画布内，以及起始帧是否早于或等于结束帧。")
            return
        options = ()
        if self.kind == "frames":
            paths = frame_paths(self.folder.path, base, len(self.frames))
        else:
            paths = [self.folder.path / (base + suffix)]
            if self.kind == "sheet":
                options = self.rows.value(), self.columns.value()
                if options[0] * options[1] < len(self.frames):
                    notify(self, "精灵表容量不足", "请增加行数或列数。")
                    return
            else:
                options = (self.scale.value(),)
        if any(path.is_dir() for path in paths):
            notify(self, "目标无效", "导出文件名与文件夹同名。")
            return
        if confirm_overwrite(self, paths):
            self.settings = self.frames, self.region, paths, options
            super().accept()
