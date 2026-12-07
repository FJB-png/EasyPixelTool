"""Main window, project tabs, and commands shared by the editing panels."""

import json
from copy import deepcopy
from pathlib import Path

from PySide6.QtCore import (
    QByteArray,
    QElapsedTimer,
    QEvent,
    QMimeData,
    QPointF,
    QRectF,
    QSignalBlocker,
    Qt,
    QThread,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QIcon,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTabBar,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from canvas import Canvas
from colors import ColorDialog, Swatch, spin_box
from diagnostics import trace
from dialogs import (
    EXPORT_LABELS,
    ExportDialog,
    NewProjectDialog,
    ShortcutDialog,
    choose_path,
    confirm_overwrite,
    notify,
)
from exporting import export
from project import (
    BLACK,
    MAX_FRAMES,
    MAX_LAYER,
    MIN_LAYER,
    Project,
    clone_shapes,
    descendants,
    new_id,
    validate_pose,
    validate_project,
    validate_shapes,
)
from settings import DEFAULT_SHORTCUTS, SHORTCUT_LABELS, Settings
from timeline import Timeline

TOOLS = {"select": "选择", "bone": "骨骼笔", "line": "折线笔", "polygon": "多边形笔", "picker": "取色器", "bucket": "油漆桶"}
CLIPBOARD_TYPE = "application/x-easypixel-object+json"
USER_ROLE = Qt.ItemDataRole.UserRole


def object_icon(kind):
    """Small glyph so bones and shapes are told apart at a glance."""
    color = QColor("#4f5660") if kind == "bone" else QColor("#8b9099")
    pixmap = QPixmap(14, 14)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(color.darker(125), 1))
    painter.setBrush(color)
    if kind == "bone":
        painter.drawPolygon(QPolygonF([QPointF(1.5, 7), QPointF(5.5, 5.0),
                                       QPointF(12.5, 7), QPointF(5.5, 9.0)]))
    else:
        painter.drawRect(QRectF(2.5, 2.5, 9, 9))
    painter.end()
    return QIcon(pixmap)


class ObjectTree(QTreeWidget):
    move_requested = Signal(object, object, object)

    def __init__(self):
        super().__init__()
        self.setObjectName("objectTree")
        self.setHeaderHidden(True)
        self.setIndentation(17)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.icons = {kind: object_icon(kind) for kind in ("bone", "shape")}
        self.rows = {}
        self.signature = None
        self.project = None
        self.press = None
        self.target = None
        self.dragging = False
        self.scroll_timer = QTimer(self, interval=45)
        self.scroll_timer.timeout.connect(self.scroll_at_edge)

    def sync(self, project, reveal=False):
        bones = [(('bone', bone["id"]), ('bone', bone["parent"]) if bone["parent"] else None, bone["name"])
                 for bone in project.ordered_bones()] if project else []
        shapes = [(('shape', shape["id"]), ('shape', shape["parent"]) if shape["parent"] else ('bone', bone_id), shape["name"])
                  for bone_id, entries in project.textures(project.frame).items() for shape in entries] if project else []
        entries = bones + shapes
        children = {}
        for key, parent, name in entries:
            children.setdefault(parent, []).append((key, parent, name))
        if project:
            for bone in project.bones:
                parent = "bone", bone["id"]
                rows = children.get(parent)
                if rows and bone.get("child_order"):
                    by_id = {row[0][1]: row for row in rows}
                    saved = dict.fromkeys(object_id for object_id in bone["child_order"] if object_id in by_id)
                    # The persisted slots mix types. Each track supplies its own sibling order.
                    slots = [by_id[object_id][0][0] for object_id in saved]
                    slots.extend(row[0][0] for row in rows if row[0][1] not in saved)
                    by_type = {kind: iter([row for row in rows if row[0][0] == kind]) for kind in ("bone", "shape")}
                    children[parent] = [next(by_type[kind]) for kind in slots]
        signature = [row for rows in children.values() for row in rows]
        with QSignalBlocker(self):
            if self.project is not project or signature != self.signature:
                self.cancel_drag()
                expanded = {key: item.isExpanded() for key, item in self.rows.items()} if self.project is project else {}
                scroll = self.verticalScrollBar().value() if self.project is project else 0
                self.clear()
                self.rows = {}
                for key, _, name in signature:
                    row = QTreeWidgetItem([name])
                    row.setIcon(0, self.icons[key[0]])
                    row.setData(0, USER_ROLE, key)
                    self.rows[key] = row
                for key, parent, _ in signature:
                    row = self.rows[key]
                    if parent:
                        self.rows[parent].addChild(row)
                    else:
                        self.addTopLevelItem(row)
                for key, row in self.rows.items():
                    row.setExpanded(expanded.get(key, True))
                self.verticalScrollBar().setValue(scroll)
                self.project, self.signature = project, signature
            item = self.rows.get(project.selection) if project else None
            self.setCurrentItem(item)
            if item and reveal:
                self.scrollToItem(item)

    def cancel_drag(self):
        active = self.dragging
        self.scroll_timer.stop()
        self.press = self.target = None
        self.dragging = False
        self.viewport().unsetCursor()
        self.viewport().update()
        return active

    @staticmethod
    def object_ref(item):
        return tuple(item.data(0, USER_ROLE)) if item and item.data(0, USER_ROLE) else None

    def mousePressEvent(self, event):
        point = event.position().toPoint()
        item = self.itemAt(point)
        if (event.button() == Qt.MouseButton.LeftButton and item
                and point.x() >= self.visualItemRect(item).left()):
            self.press = item, point
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        point = event.position().toPoint()
        if self.press and (self.dragging or (point - self.press[1]).manhattanLength() >= QApplication.startDragDistance()):
            if not self.dragging:
                self.dragging = True
                self.scroll_timer.start()
            self.pointer = point
            self.update_drop_target()
        else:
            super().mouseMoveEvent(event)

    def drop_target(self, point):
        if not self.viewport().rect().contains(point):
            return None
        source = self.press[0]
        item = self.itemAt(point)
        parent = None
        placement = "root"
        if item:
            rect = self.visualItemRect(item)
            margin = max(4, rect.height() // 4)
            if point.y() < rect.top() + margin:
                placement = "before"
            elif point.y() > rect.bottom() - margin:
                placement = "after"
            else:
                placement = "inside"
            parent = item if placement == "inside" else item.parent()
        source_kind = self.object_ref(source)[0]
        parent_ref = self.object_ref(parent)
        if (source_kind == "bone" and parent_ref and parent_ref[0] != "bone") or (source_kind == "shape" and not parent_ref):
            return None
        ancestor = parent
        while ancestor:
            if ancestor is source:
                return None
            ancestor = ancestor.parent()
        if item is source:
            return None
        return parent, item, placement

    def update_drop_target(self):
        self.target = self.drop_target(self.pointer)
        self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor if self.target else Qt.CursorShape.ForbiddenCursor)
        self.viewport().update()

    def scroll_at_edge(self):
        scrollbar = self.verticalScrollBar()
        point = self.pointer
        if 0 <= point.x() < self.viewport().width():
            if 0 <= point.y() < 22:
                scrollbar.setValue(scrollbar.value() - 12)
            elif self.viewport().height() - 22 <= point.y() < self.viewport().height():
                scrollbar.setValue(scrollbar.value() + 12)
            self.update_drop_target()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or not self.dragging:
            self.press = None
            super().mouseReleaseEvent(event)
            return
        source = self.press[0]
        target = self.drop_target(event.position().toPoint())
        self.cancel_drag()
        self.setState(QAbstractItemView.State.NoState)
        if target:
            parent, item, placement = target
            container = parent or self.invisibleRootItem()
            siblings = [container.child(i) for i in range(container.childCount()) if container.child(i) is not source]
            index = siblings.index(item) + (placement == "after") if placement in ("before", "after") else len(siblings)
            siblings.insert(index, source)
            if parent:
                parent.setExpanded(True)
            self.move_requested.emit(self.object_ref(source), self.object_ref(parent),
                                     [self.object_ref(sibling) for sibling in siblings])
        event.accept()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.target:
            return
        _, item, placement = self.target
        painter = QPainter(self.viewport())
        painter.setPen(QPen(QColor("#9e6a17"), 2))
        if placement == "root":
            y = min(self.viewport().height() - 2, self.pointer.y())
            painter.drawLine(6, y, self.viewport().width() - 3, y)
        else:
            rect = self.visualItemRect(item)
            if placement == "inside":
                rect.setRight(self.viewport().width() - 3)
                painter.fillRect(rect, QColor(184, 132, 42, 42))
                painter.drawRect(rect.adjusted(1, 1, -1, -1))
            else:
                y = rect.top()
                if placement == "after":
                    last = item
                    while last.isExpanded() and last.childCount():
                        last = last.child(last.childCount() - 1)
                    y = min(self.visualItemRect(last).bottom(), self.viewport().height() - 2)
                painter.drawLine(rect.left(), y, self.viewport().width() - 3, y)
        painter.end()


class ExportWorker(QThread):
    def __init__(self, project, kind, settings, parent):
        super().__init__(parent)
        self.project = Project(project.checkpoint(), project.path)
        self.kind = kind
        self.settings = settings
        self.error = ""

    def run(self):
        try:
            export(self.project, self.kind, *self.settings)
        except (OSError, ValueError, RuntimeError, OverflowError, MemoryError) as exc:
            self.error = str(exc) or type(exc).__name__


class MainWindow(QMainWindow):
    def __init__(self, settings_path):
        super().__init__()
        self.setWindowTitle("EasyPixelTool 简单像素工具")
        self.setMinimumSize(850, 590)
        self.resize(1230, 820)
        self.settings = Settings(settings_path)
        self.projects = []
        self.project = None
        self.tool = "select"
        self.recent_target = None
        self.recent_signature = None
        self.actions = {}
        self.export_worker = None
        self.playback = QTimer(self, timerType=Qt.TimerType.PreciseTimer, singleShot=True)
        self.playback.timeout.connect(self.tick)
        self.clock = QElapsedTimer()
        self.play_start = 1
        self.statusBar().setSizeGripEnabled(False)
        self.create_layout()
        self.create_menus()
        self.apply_shortcuts()
        self.refresh()
        QApplication.instance().installEventFilter(self)
        if self.settings.remove_missing():
            self.save_settings()

    @property
    def playing(self):
        return self.canvas.playing

    def create_layout(self):
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.tabs = QTabBar()
        self.tabs.setObjectName("projectTabs")
        self.tabs.setTabsClosable(True)
        self.tabs.setExpanding(False)
        self.tabs.setElideMode(Qt.TextElideMode.ElideRight)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.currentChanged.connect(self.activate_tab)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.no_tab = QLabel("无打开项目")
        self.no_tab.setObjectName("noProject")
        self.no_tab.setMinimumHeight(34)
        layout.addWidget(self.tabs)
        layout.addWidget(self.no_tab)

        self.canvas = Canvas()
        self.canvas.selection_requested.connect(self.select_object)
        self.canvas.edited.connect(self.refresh)
        self.canvas.color_changed.connect(self.update_colors)
        self.canvas.draft_changed.connect(self.refresh_undo)
        self.canvas.interacted.connect(self.clear_secondary_targets)
        self.canvas.message.connect(self.status)
        middle = QSplitter(Qt.Orientation.Horizontal)
        middle.addWidget(self.create_tools())
        middle.addWidget(self.canvas)
        middle.addWidget(self.create_objects())
        middle.setChildrenCollapsible(False)
        middle.setStretchFactor(1, 1)
        middle.setSizes([155, 825, 245])

        vertical = QSplitter(Qt.Orientation.Vertical)
        vertical.setChildrenCollapsible(False)
        vertical.addWidget(middle)
        vertical.addWidget(self.create_timeline())
        vertical.setStretchFactor(0, 1)
        vertical.setSizes([550, 215])
        layout.addWidget(vertical, 1)
        self.setCentralWidget(root)

    def create_tools(self):
        self.tools_panel = QWidget()
        self.tools_panel.setMinimumWidth(146)
        self.tools_panel.setMaximumWidth(226)
        layout = QVBoxLayout(self.tools_panel)
        layout.setContentsMargins(10, 12, 10, 10)
        layout.setSpacing(9)
        grid = QGridLayout()
        grid.setSpacing(4)
        self.tools_group = QButtonGroup(self)
        self.tool_buttons = {}
        for i, (tool, label) in enumerate(TOOLS.items()):
            button = QPushButton(label)
            button.setCheckable(True)
            button.setChecked(tool == self.tool)
            button.setMinimumHeight(32)
            self.tools_group.addButton(button)
            button.clicked.connect(lambda checked=False, tool=tool: self.set_tool(tool))
            self.tool_buttons[tool] = button
            grid.addWidget(button, i // 2, i % 2)
        layout.addLayout(grid)
        layout.addWidget(QLabel("当前颜色"))
        self.current_swatch = Swatch(BLACK)
        self.current_swatch.setAccessibleName("当前颜色")
        self.current_swatch.setMinimumHeight(30)
        self.current_swatch.clicked.connect(self.pick_brush_color)
        layout.addWidget(self.current_swatch)
        layout.addWidget(QLabel("最近颜色"))
        self.color_scroll = QScrollArea()
        self.color_scroll.setObjectName("palette")
        self.color_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.color_scroll.setWidgetResizable(True)
        self.color_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.color_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.colors_content = QWidget()
        self.color_grid = QGridLayout(self.colors_content)
        self.color_grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.color_grid.setSpacing(2)
        self.color_grid.setContentsMargins(0, 0, 0, 0)
        self.color_scroll.setWidget(self.colors_content)
        layout.addWidget(self.color_scroll, 1)
        return self.tools_panel

    def create_objects(self):
        self.object_panel = QSplitter(Qt.Orientation.Vertical)
        self.object_panel.setChildrenCollapsible(False)
        self.object_panel.setMinimumWidth(190)
        self.object_tree = ObjectTree()
        self.object_tree.setMinimumHeight(95)
        self.object_tree.currentItemChanged.connect(lambda item, previous: self.select_tree_item(item))
        self.object_tree.itemClicked.connect(lambda item, column: self.select_tree_item(item))
        self.object_tree.move_requested.connect(self.move_object)
        self.object_panel.addWidget(self.object_tree)
        properties = QWidget()
        form = QFormLayout(properties)
        form.setContentsMargins(10, 10, 10, 10)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
        self.object_name = QLineEdit()
        self.object_name.editingFinished.connect(self.rename_object)
        self.object_color = Swatch(BLACK)
        self.object_color.setAccessibleName("图形颜色")
        self.object_color.clicked.connect(self.pick_object_color)
        self.object_layer = spin_box(MIN_LAYER, MAX_LAYER, 0)
        self.object_layer.valueChanged.connect(lambda value: self.update_shape(layer=value))
        form.addRow("名称", self.object_name)
        form.addRow("颜色", self.object_color)
        form.addRow("层级", self.object_layer)
        self.property_form = form
        self.object_panel.addWidget(properties)
        self.object_panel.setStretchFactor(0, 1)
        self.object_panel.setSizes([360, 115])
        return self.object_panel

    def create_timeline(self):
        self.timeline_panel = QWidget()
        self.timeline_panel.setMinimumHeight(174)
        layout = QHBoxLayout(self.timeline_panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.timeline = Timeline()
        self.timeline.frame_clicked.connect(lambda frame: self.select_frame(frame, whole_frame=True))
        self.timeline.track_clicked.connect(self.select_track)
        self.timeline.key_dragged.connect(self.move_key)
        layout.addWidget(self.timeline, 1)
        self.timeline_settings = QWidget()
        self.timeline_settings.setFixedWidth(160)
        form = QFormLayout(self.timeline_settings)
        form.setContentsMargins(8, 8, 10, 5)
        form.setVerticalSpacing(4)
        self.play_button = QPushButton("播放")
        self.play_button.clicked.connect(self.toggle_playback)
        self.loop_box = QCheckBox("循环")
        self.loop_box.toggled.connect(lambda value: self.update_timing("loop", value))
        self.frames_box = spin_box(1, MAX_FRAMES, 24)
        self.frames_box.valueChanged.connect(lambda value: self.update_timing("frame_count", value))
        self.fps_box = spin_box(1, 1000, 12)
        self.fps_box.valueChanged.connect(lambda value: self.update_timing("fps", value))
        form.addRow(self.play_button, self.loop_box)
        form.addRow("总帧数", self.frames_box)
        form.addRow("帧率", self.fps_box)
        self.add_key_button = QPushButton("新建关键帧")
        self.add_key_button.clicked.connect(self.add_key)
        form.addRow(self.add_key_button)
        self.insert_frame_button = QPushButton("新建帧")
        self.insert_frame_button.clicked.connect(lambda: self.edit_frame(insert=True))
        self.delete_frame_button = QPushButton("删除帧")
        self.delete_frame_button.clicked.connect(lambda: self.edit_frame(insert=False))
        form.addRow(self.insert_frame_button, self.delete_frame_button)
        layout.addWidget(self.timeline_settings)
        return self.timeline_panel

    def action(self, menu, key, caption, callback, checkable=False):
        action = QAction(caption, self, checkable=checkable)
        if checkable:
            action.setChecked(True)
            action.toggled.connect(callback)
        else:
            action.triggered.connect(callback)
        menu.addAction(action)
        self.actions[key] = action, caption
        return action

    def create_menus(self):
        menu = self.menuBar()
        files = menu.addMenu("文件")
        self.action(files, "new", "新建", self.new_project)
        self.action(files, "open", "打开", self.open_dialog)
        self.recent_menu = files.addMenu("最近")
        self.recent_menu.aboutToShow.connect(self.populate_recent)
        files.addSeparator()
        self.action(files, "save", "保存", self.save_project)
        self.action(files, "save_as", "另存为", self.save_as)
        exports = menu.addMenu("导出")
        for kind, label in EXPORT_LABELS.items():
            self.action(exports, kind, label, lambda checked=False, kind=kind: self.export_project(kind))
        edit = menu.addMenu("编辑")
        self.action(edit, "undo", "撤销", self.undo)
        self.action(edit, "redo", "重做", self.redo)
        view = menu.addMenu("视图")
        for key, label, attr in (("pixel", "显示像素", "pixel"), ("bones", "显示骨骼", "show_bones"),
                                 ("shapes", "显示图形", "show_shapes")):
            self.action(view, key, label, lambda checked, attr=attr: self.change_view(attr, checked), checkable=True)
        settings = menu.addMenu("设置")
        self.action(settings, "shortcuts", "设置快捷键", self.edit_shortcuts)
        help_menu = menu.addMenu("帮助")
        help_menu.addAction("帮助").setEnabled(False)

    def apply_shortcuts(self):
        self.shortcut_commands = {}
        for command, shortcut in self.settings.shortcuts.items():
            sequence = QKeySequence.fromString(shortcut, QKeySequence.SequenceFormat.PortableText)
            if sequence.count() == 1:
                self.shortcut_commands[sequence[0].toCombined()] = command
            if command in self.actions:
                action, caption = self.actions[command]
                native = sequence.toString(QKeySequence.SequenceFormat.NativeText)
                action.setText(caption + ("\t" + native if native else ""))

    def eventFilter(self, target, event):
        if event.type() != QEvent.Type.KeyPress or QApplication.activeModalWidget() is not None:
            return False
        if not isinstance(target, QWidget) or target.window() is not self:
            return False
        combo = event.keyCombination()
        command = self.shortcut_commands.get(combo.toCombined())
        if command is None and combo.key() == Qt.Key.Key_Enter:
            command = self.shortcut_commands.get(int(Qt.Key.Key_Return))
        if command is None:
            return False
        if isinstance(target, (QLineEdit, QAbstractSpinBox, QTextEdit, QPlainTextEdit)) and command != "save":
            return False
        if event.isAutoRepeat() and command not in ("next", "previous"):
            return True
        if command in self.actions:
            action = self.actions[command][0]
            if not action.isEnabled():
                return False
            if command == "save":
                if target is self.object_name:
                    self.rename_object()
                elif isinstance(target, QAbstractSpinBox):
                    target.interpretText()
                elif isinstance(target.parentWidget(), QAbstractSpinBox):
                    target.parentWidget().interpretText()
            action.trigger()
        elif self.project is None or self.playing:
            return False
        elif command in TOOLS:
            self.set_tool(command)
        elif command in ("next", "previous"):
            offset = 1 if command == "next" else -1
            self.select_frame(1 + (self.project.frame - 1 + offset) % self.project.data["frame_count"],
                              whole_frame=self.project.frame_selected)
        elif command == "copy":
            self.copy()
        elif command == "paste":
            self.paste()
        elif command == "delete":
            self.delete()
        elif command == "add_key":
            self.add_key()
        elif command == "insert_frame":
            self.edit_frame(insert=True)
        elif command == "confirm":
            return self.canvas.complete_draft()
        elif command == "cancel" and not (self.object_tree.cancel_drag() or self.timeline.cancel_drag() or self.canvas.cancel()):
            self.select_object(None)
        return True

    def status(self, message):
        self.statusBar().showMessage(message, 3500)

    def save_settings(self):
        try:
            self.settings.save()
        except OSError as exc:
            trace(f"软件设置写入失败 {exc}")
            self.status("无法写入软件设置（快捷键和最近项目）。")

    def edit_shortcuts(self):
        dialog = ShortcutDialog(self.settings.shortcuts, DEFAULT_SHORTCUTS, SHORTCUT_LABELS, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.settings.shortcuts = dialog.shortcuts
            self.apply_shortcuts()
            self.save_settings()

    def set_tool(self, tool):
        if self.playing or self.project is None:
            return
        self.tool = tool
        self.tool_buttons[tool].setChecked(True)
        self.canvas.set_tool(tool)
        self.clear_secondary_targets()
        self.refresh_properties()
        self.canvas.setFocus()

    def change_view(self, attr, checked):
        setattr(self.canvas, attr, checked)
        self.canvas.refresh()

    def select_tree_item(self, item):
        self.select_object(tuple(item.data(0, USER_ROLE)) if item else None, reveal=False)

    def clear_secondary_targets(self):
        if self.project and (self.project.key_selection or self.project.frame_selected or self.recent_target):
            self.project.key_selection = None
            self.project.frame_selected = False
            self.recent_target = None
            self.refresh_timeline_buttons()
            self.timeline.sync(self.project)
            self.update_colors()

    def select_object(self, selected, reveal=True):
        if not self.project or self.playing:
            return
        self.project.selection = selected
        self.project.key_selection = None
        self.project.frame_selected = False
        self.recent_target = None
        self.refresh_timeline_buttons()
        self.object_tree.sync(self.project, reveal=reveal)
        self.refresh_properties()
        self.update_colors()
        self.timeline.sync(self.project)
        self.canvas.update()

    def select_frame(self, frame, whole_frame=False):
        if not self.project or self.playing:
            return
        if frame != self.project.frame or whole_frame:
            self.canvas.cancel()
        self.project.frame = frame
        self.project.frame_selected = whole_frame
        self.project.key_selection = None
        self.recent_target = None
        self.refresh(reveal=True)

    def select_track(self, bone_id, track, frame):
        project = self.project
        if not project or self.playing:
            return
        if frame != project.frame:
            self.canvas.cancel()
        project.frame = frame
        project.frame_selected = False
        project.selection = "bone", bone_id
        project.key_selection = bone_id, track, frame
        self.recent_target = None
        self.refresh(reveal=True)

    def add_key(self):
        if not self.add_key_button.isEnabled():
            return
        project = self.project
        self.canvas.cancel()
        before = project.checkpoint()
        project.add_key(*project.key_selection)
        project.commit(before)
        self.refresh(reveal=True)

    def refresh_timeline_buttons(self):
        project = self.project
        enabled = False
        if project and not self.playing and project.key_selection:
            bone_id, track, frame = project.key_selection
            enabled = str(frame) not in project.bone(bone_id)[track]
        self.add_key_button.setEnabled(enabled)
        whole_frame = bool(project and not self.playing and project.frame_selected)
        self.insert_frame_button.setEnabled(whole_frame and project.data["frame_count"] < MAX_FRAMES)
        self.delete_frame_button.setEnabled(whole_frame and project.data["frame_count"] > 1)

    def edit_frame(self, insert):
        button = self.insert_frame_button if insert else self.delete_frame_button
        if not button.isEnabled():
            return
        project = self.project
        self.canvas.cancel()
        before = project.checkpoint()
        try:
            if insert:
                project.insert_frame(project.frame)
                project.frame += 1
            else:
                project.delete_frame(project.frame)
        except ValueError as exc:
            self.status(str(exc))
            return
        project.commit(before)
        self.refresh(reveal=True)

    def move_key(self, bone_id, track, frame, target):
        if self.project is None or self.playing:
            return
        self.canvas.cancel()
        before = self.project.checkpoint()
        moved = self.project.move_key(bone_id, track, frame, target)
        current = target if moved else frame
        self.project.commit(before)
        self.project.frame = current
        self.project.frame_selected = False
        self.project.selection = "bone", bone_id
        self.project.key_selection = bone_id, track, current
        self.recent_target = None
        self.refresh(reveal=True)

    def update_timing(self, field, value):
        project = self.project
        if not project or self.playing or project.data[field] == value:
            return
        self.canvas.cancel()
        before = project.checkpoint()
        project.data[field] = value
        project.commit(before)
        self.refresh(reveal=True)

    def toggle_playback(self):
        if not self.project:
            return
        if self.playing:
            self.stop_playback()
            return
        self.canvas.cancel()
        self.project.selection = self.project.key_selection = None
        self.project.frame_selected = False
        self.object_tree.cancel_drag()
        self.timeline.cancel_drag()
        self.recent_target = None
        self.play_start = self.project.frame
        self.clock.start()
        self.canvas.playing = True
        self.schedule_playback(0)
        self.refresh()

    def schedule_playback(self, step):
        fps = self.project.data["fps"]
        if self.project.data["frame_count"] > 1:
            next_frame = ((step + 1) * 1000 + fps - 1) // fps
            self.playback.start(max(16, next_frame - self.clock.elapsed()))

    def tick(self):
        project = self.project
        step = self.clock.elapsed() * project.data["fps"] // 1000
        frame = 1 + (self.play_start - 1 + step) % project.data["frame_count"]
        if project.frame != frame:
            textures = project.textures(project.frame)
            project.frame = frame
            self.canvas.refresh()
            self.timeline.update_frame(project, reveal=True, markers_only=True)
            if project.textures(frame) is not textures:
                self.object_tree.sync(project)
        self.schedule_playback(step)

    def stop_playback(self):
        if self.playing:
            self.playback.stop()
            self.canvas.playing = False
            self.refresh()

    def refresh(self, reveal=False):
        project = self.project
        count = len(self.projects)
        self.tabs.setVisible(bool(count))
        self.no_tab.setVisible(not count)
        if project:
            project.frame = min(project.frame, project.data["frame_count"])
            if project.selection:
                kind, object_id = project.selection
                if (kind == "bone" and not project.bone(object_id)) or (kind == "shape" and not project.shape(object_id)[1]):
                    project.selection = None
            if project.key_selection:
                bone_id, _, frame = project.key_selection
                bone = project.bone(bone_id)
                if not bone or frame > project.data["frame_count"]:
                    project.key_selection = None
            current_tab = self.tabs.currentIndex()
            self.tabs.setTabText(current_tab, project.name + (" *" if project.dirty else ""))
            for field, key in ((self.loop_box, "loop"), (self.frames_box, "frame_count"), (self.fps_box, "fps")):
                with QSignalBlocker(field):
                    if key == "loop":
                        field.setChecked(project.data[key])
                    else:
                        field.setValue(project.data[key])
        editing = bool(project and not self.playing)
        self.tools_panel.setEnabled(editing)
        self.object_panel.setEnabled(editing)
        self.timeline.setEnabled(editing)
        self.timeline_settings.setEnabled(bool(project))
        for field in (self.loop_box, self.frames_box, self.fps_box):
            field.setEnabled(editing)
        self.play_button.setText("停止" if self.playing else "播放")
        for name in ("save", "save_as", *EXPORT_LABELS):
            self.actions[name][0].setEnabled(bool(project))
        self.refresh_undo()
        self.refresh_timeline_buttons()
        self.timeline.sync(project, reveal=reveal)
        self.object_tree.sync(project)
        self.refresh_properties()
        self.update_colors()
        self.canvas.refresh()

    def refresh_undo(self):
        project = self.project
        editing = bool(project and not self.playing)
        self.actions["undo"][0].setEnabled(editing and (bool(self.canvas.draft) or bool(project.undo_stack)))
        self.actions["redo"][0].setEnabled(editing and bool(project.redo_stack))

    def refresh_properties(self):
        project = self.project
        selected = project.selection if project else None
        enabled = bool(selected and not self.playing)
        shape = None
        if not selected:
            name = ""
        elif selected[0] == "bone":
            name = project.bone(selected[1])["name"]
        else:
            _, shape = project.shape(selected[1])
            name = shape["name"] if shape else ""
        self.object_name.setText(name)
        self.object_name.setEnabled(enabled)
        self.property_form.setRowVisible(self.object_name, bool(selected))
        self.property_form.setRowVisible(self.object_color, bool(shape))
        self.property_form.setRowVisible(self.object_layer, bool(shape))
        self.object_color.setEnabled(enabled)
        self.object_layer.setEnabled(enabled)
        if shape:
            self.object_color.color = tuple(shape["color"])
            self.object_color.update()
            with QSignalBlocker(self.object_layer):
                self.object_layer.setValue(shape["layer"])

    def update_colors(self):
        project = self.project
        self.current_swatch.color = project.color if project else BLACK
        self.current_swatch.update()
        signature = tuple(tuple(color) for color in project.data["recent_colors"]) if project else ()
        if signature != self.recent_signature:
            while self.color_grid.count():
                entry = self.color_grid.takeAt(0)
                entry.widget().deleteLater()
            for index, color in enumerate(signature):
                button = Swatch(color)
                button.setObjectName("recentColor")
                button.setAccessibleName(f"最近颜色 {index + 1}")
                button.setCheckable(True)
                button.clicked.connect(lambda checked=False, color=color: self.select_color(color))
                self.color_grid.addWidget(button, index // 4, index % 4)
            self.recent_signature = signature
        for i in range(self.color_grid.count()):
            button = self.color_grid.itemAt(i).widget()
            button.setChecked(button.color == self.recent_target)
            button.update()

    def select_color(self, color):
        self.project.color = color
        self.project.key_selection = None
        self.project.frame_selected = False
        self.refresh_timeline_buttons()
        self.recent_target = color
        self.timeline.sync(self.project)
        self.update_colors()

    def pick_brush_color(self):
        self.recent_target = None
        dialog = ColorDialog(self.project.color, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.project.color = tuple(dialog.rgba)
        self.update_colors()

    def pick_object_color(self):
        _, shape = self.project.shape(self.project.selection[1])
        dialog = ColorDialog(shape["color"], self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.update_shape(color=dialog.rgba)

    def update_shape(self, **fields):
        project = self.project
        if not project or self.playing or not project.selection or project.selection[0] != "shape":
            return
        self.canvas.cancel()
        before = project.checkpoint()
        project.edit_shape(project.selection[1], **fields)
        project.commit(before)
        self.refresh()

    def rename_object(self):
        project = self.project
        if not project or not project.selection or not self.object_name.isEnabled():
            return
        value = self.object_name.text().strip()
        if not value:
            self.refresh_properties()
            return
        kind, object_id = project.selection
        if kind == "shape":
            self.update_shape(name=value)
        else:
            before = project.checkpoint()
            project.bone(object_id)["name"] = value
            project.commit(before)
            self.refresh()

    def move_object(self, source, parent, siblings):
        project = self.project
        if not project or self.playing:
            return
        self.canvas.cancel()
        kind, object_id = source
        parent_id = parent[1] if parent else None
        following = siblings[siblings.index(source) + 1:]
        next_id = next((sibling_id for sibling_kind, sibling_id in following if sibling_kind == kind), None)
        before = project.checkpoint()
        try:
            if kind == "bone":
                project.reparent_bone(object_id, parent_id)
                project.order_bone(object_id, next_id)
            else:
                if parent[0] == "bone":
                    project.reparent_shape(object_id, parent_id, None)
                else:
                    bone_id, _ = project.shape(parent_id)
                    project.reparent_shape(object_id, bone_id, parent_id)
                project.order_shape(object_id, next_id)
        except ValueError as exc:
            self.status(str(exc))
            return
        if parent and parent[0] == "bone":
            bone = project.bone(parent_id)
            kinds = [sibling_kind for sibling_kind, _ in siblings]
            if kinds == sorted(kinds):
                bone.pop("child_order", None)
            else:
                bone["child_order"] = [sibling_id for _, sibling_id in siblings]
        project.commit(before)
        self.select_object(source)
        self.refresh()

    def undo(self):
        if self.project is None or self.playing:
            return
        if not self.canvas.cancel():
            self.project.undo()
        self.refresh(reveal=True)

    def redo(self):
        if self.project is not None and not self.playing:
            self.canvas.cancel()
            self.project.redo()
            self.refresh(reveal=True)

    def delete(self):
        project = self.project
        if not project or self.playing or self.canvas.draft:
            return
        if project.frame_selected:
            self.edit_frame(insert=False)
            return
        before = project.checkpoint()
        focus = QApplication.focusWidget()
        if self.recent_target is not None and focus is not None and focus.objectName() == "recentColor":
            color = list(self.recent_target)
            if color in project.data["recent_colors"]:
                project.data["recent_colors"].remove(color)
            self.recent_target = None
        elif project.key_selection:
            bone_id, track, frame = project.key_selection
            if track == "pose_keys" and frame == 1:
                self.status("第一帧的位置关键帧必须保留。")
            else:
                project.delete_key(bone_id, track, frame)
        elif project.selection:
            project.delete_object(*project.selection)
            project.selection = None
        project.commit(before)
        self.refresh()

    def copy(self):
        project = self.project
        if project is None or project.frame_selected:
            return
        if project.key_selection:
            bone_id, track, frame = project.key_selection
            value = project.bone(bone_id)[track].get(str(frame))
            if value is None:
                return
            payload = {"kind": "key", "bone": bone_id, "project": project.clipboard_id, "track": track, "value": value}
        elif project.selection:
            kind, object_id = project.selection
            if kind == "bone":
                subtree = descendants(project.bones, object_id)
                value = deepcopy([bone for bone in project.bones if bone["id"] in subtree])
                root = next(bone for bone in value if bone["id"] == object_id)
                world_keys = None
                if root["parent"] is not None:
                    world_keys = {key: vars(project.world_poses(int(key), int(key) > project.data["frame_count"])[object_id])
                                  for key in root["pose_keys"]}
                    root["parent"] = None
                payload = {"kind": kind, "root": object_id, "value": value, "world_keys": world_keys}
            else:
                _, shape = project.shape(object_id)
                payload = {"kind": kind, "value": dict(shape, parent=None)}
        else:
            return
        mime = QMimeData()
        mime.setData(CLIPBOARD_TYPE, QByteArray(json.dumps(payload, ensure_ascii=False).encode("utf-8")))
        QApplication.clipboard().setMimeData(mime)

    def paste(self):
        clipboard = QApplication.clipboard().mimeData()
        if not clipboard or not clipboard.hasFormat(CLIPBOARD_TYPE) or self.canvas.draft:
            return
        project = self.project
        before = project.checkpoint()
        try:
            payload = json.loads(bytes(clipboard.data(CLIPBOARD_TYPE)))
            kind, value = payload["kind"], payload["value"]
            selected = project.selection
            if kind == "key":
                self.paste_key(project, payload)
            elif kind == "bone":
                self.paste_bone(project, payload["root"], value, selected, payload.get("world_keys"))
            elif kind == "shape":
                parent = self.canvas.parent_from_selection()
                if parent is None:
                    raise ValueError("请选择一个骨骼或图形作为父级。")
                validate_shapes([value])
                bone_id, parent_id = parent
                shape = clone_shapes([value], {})[0]
                shape["parent"] = parent_id
                project.set_texture(bone_id, project.textures(project.frame)[bone_id] + [shape])
                project.selection = "shape", shape["id"]
                project.key_selection = None
        except (KeyError, ValueError, TypeError, AttributeError, OverflowError) as exc:
            self.status(str(exc) if type(exc) is ValueError and not isinstance(exc, json.JSONDecodeError) else "剪贴板数据无效。")
            return
        project.commit(before)
        project.frame_selected = False
        self.refresh()

    def paste_key(self, project, payload):
        track, value = payload["track"], payload["value"]
        selected = project.selection
        if not selected or selected[0] != "bone":
            raise ValueError("请选择目标骨骼或对应的关键帧轨道。")
        bone_id = selected[1]
        if project.key_selection and project.key_selection[1] != track:
            raise ValueError("关键帧类型与目标轨道不同。")
        if track == "pose_keys":
            validate_pose(value)
        elif track == "texture_keys":
            validate_shapes(value)
            if payload.get("project") != project.clipboard_id or payload.get("bone") != bone_id:
                value = clone_shapes(value, {})
        else:
            raise ValueError("关键帧类型无效。")
        project.set_key(bone_id, track, project.frame, value)
        project.key_selection = bone_id, track, project.frame

    def paste_bone(self, project, root, bones, selected, world_keys):
        validate_project(dict(project.data, bones=bones))
        by_id = {bone["id"]: bone for bone in bones}
        if root not in by_id or by_id[root]["parent"] is not None or len(descendants(bones, root)) != len(bones):
            raise ValueError("剪贴板中的骨骼结构无效。")
        parent = selected[1] if selected and selected[0] == "bone" else None
        if world_keys is not None:
            for pose in world_keys.values():
                validate_pose(pose)
        by_id[root]["pose_keys"] = project.place_pose_keys(by_id[root]["pose_keys"], parent, world_keys)
        bone_ids = {bone_id: new_id() for bone_id in by_id}
        shape_ids = {}
        for bone in bones:
            original = bone["id"]
            bone["id"] = bone_ids[original]
            bone["parent"] = parent if original == root else bone_ids[bone["parent"]]
            bone["texture_keys"] = {frame: clone_shapes(shapes, shape_ids) for frame, shapes in bone["texture_keys"].items()}
        if any("child_order" in bone for bone in bones):
            copied_ids = {**shape_ids, **bone_ids}
            for bone in bones:
                if "child_order" in bone:
                    bone["child_order"] = [copied_ids[item] for item in bone["child_order"] if item in copied_ids]
        project.append_bones(bones)
        project.selection = "bone", bone_ids[root]
        project.key_selection = None

    def folder(self):
        return self.settings.folder if self.settings.folder.is_dir() else Path.home()

    def new_project(self):
        dialog = NewProjectDialog(self.folder(), self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        width, height, path = dialog.values
        resolved = path.resolve()
        if any(project.path == resolved for project in self.projects):
            notify(self, "项目已打开", "此路径上的项目已打开，请使用其他文件名。")
        elif confirm_overwrite(self, [path]):
            try:
                self.add_tab(Project.create(width, height, path))
            except (OSError, ValueError) as exc:
                notify(self, "新建失败", str(exc))

    def open_dialog(self):
        path = choose_path(self, "打开项目", self.folder(), "open")
        if path:
            self.open_project(path)

    def open_project(self, path):
        resolved = Path(path).resolve()
        for index, project in enumerate(self.projects):
            if project.path == resolved:
                self.tabs.setCurrentIndex(index)
                self.record_path(project)
                return
        try:
            self.add_tab(Project.open(resolved))
        except (OSError, ValueError) as exc:
            if self.settings.remove_missing():
                self.save_settings()
            notify(self, "打开失败", str(exc))

    def populate_recent(self):
        if self.settings.remove_missing():
            self.save_settings()
        self.recent_menu.clear()
        if not self.settings.recent:
            self.recent_menu.addAction("无最近项目").setEnabled(False)
        for path in self.settings.recent:
            action = self.recent_menu.addAction(str(path).replace("&", "&&"))
            action.triggered.connect(lambda checked=False, path=path: self.open_project(path))

    def record_path(self, project):
        self.settings.remember(project.path)
        self.save_settings()

    def add_tab(self, project):
        self.projects.append(project)
        with QSignalBlocker(self.tabs):
            index = self.tabs.addTab(project.name)
            self.tabs.setCurrentIndex(index)
        self.activate_tab(index)
        self.record_path(project)

    def activate_tab(self, index):
        self.stop_playback()
        self.project = self.projects[index] if 0 <= index < len(self.projects) else None
        self.recent_target = None
        self.canvas.set_project(self.project)
        self.refresh(reveal=True)

    def save_project(self):
        if self.project is not None:
            self.save_document(self.project)

    def save_document(self, project, destination=None, offer_save_as=True):
        target = destination if destination is not None else project.path
        trace(f"保存：开始写入 {target}")
        try:
            project.save(destination)
        except OSError as exc:
            trace(f"保存：失败 {exc}")
            code = getattr(exc, "winerror", None)
            reason = str(exc)
            if code in (32, 33):
                reason = "文件正在被其他程序占用。关闭占用文件的程序后可重试。"
            elif isinstance(exc, PermissionError):
                reason = "Windows 拒绝写入或替换文件。请检查该位置的写入权限和安全软件的拦截记录。"
            box = QMessageBox(QMessageBox.Icon.Warning, "项目保存失败",
                              f"无法保存项目。当前修改仍保留在编辑器中。\n\n{reason}", parent=self)
            box.setTextFormat(Qt.TextFormat.PlainText)
            detail = f"目标路径：{target}\n系统错误：{exc}"
            if exc.__cause__ is not None:
                detail += f"\n原始错误：{exc.__cause__}"
            box.setDetailedText(detail)
            alternative = box.addButton("另存为…", QMessageBox.ButtonRole.ActionRole) if offer_save_as else None
            cancel = box.addButton("关闭", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(cancel)
            box.exec()
            return alternative is not None and box.clickedButton() is alternative and self.save_as_project(project)
        except ValueError as exc:
            trace(f"保存：失败 {exc}")
            notify(self, "项目保存失败", str(exc))
            return False
        trace("保存：文件已写入")
        self.record_path(project)
        trace("保存：设置已记录")
        self.refresh()
        trace("保存：界面已刷新")
        return True

    def save_as(self):
        if self.project is not None:
            self.save_as_project(self.project)

    def save_as_project(self, project):
        path = choose_path(self, "另存为", project.path, "save")
        if path is None:
            return False
        if path.suffix.lower() != ".easypixel":
            path = path.with_name(path.name + ".easypixel")
        destination = path.resolve()
        if any(item is not project and item.path == destination for item in self.projects):
            notify(self, "项目已打开", "另一个已打开的项目正在使用此文件。")
        elif destination == project.path or confirm_overwrite(self, [destination]):
            return self.save_document(project, destination, offer_save_as=False)
        return False

    def confirm_close(self, project):
        if not project.dirty:
            return True
        trace(f"询问保存「{project.name}」")
        box = QMessageBox(QMessageBox.Icon.Question, "项目有未保存的更改", f'保存「{project.name}」的更改？', parent=self)
        save = box.addButton("保存", QMessageBox.ButtonRole.AcceptRole)
        discard = box.addButton("不保存", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(save)
        box.setEscapeButton(cancel)
        box.exec()
        choice = box.clickedButton()
        trace(f"保存询问结果：{'保存' if choice is save else '不保存' if choice is discard else '取消'}")
        return choice is discard or (choice is save and self.save_document(project))

    def close_tab(self, index):
        project = self.projects[index]
        if project is self.project:
            self.canvas.cancel()
        if not self.confirm_close(project):
            return
        self.stop_playback()
        self.projects.pop(index)
        with QSignalBlocker(self.tabs):
            self.tabs.removeTab(index)
        self.activate_tab(self.tabs.currentIndex())

    def closeEvent(self, event):
        trace("关闭窗口：开始")
        if self.export_worker is not None:
            trace("关闭窗口：导出任务仍在进行，已取消关闭")
            event.ignore()
            return
        self.stop_playback()
        self.canvas.cancel()
        for project in self.projects:
            if not self.confirm_close(project):
                trace("关闭窗口：用户取消")
                event.ignore()
                return
        trace("关闭窗口：接受")
        event.accept()

    def export_project(self, kind):
        project = self.project
        if not project or self.export_worker is not None:
            return
        self.stop_playback()
        dialog = ExportDialog(project, kind, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.progress = QProgressDialog("正在导出…", "", 0, 0, self)
        self.progress.setWindowTitle(EXPORT_LABELS[kind])
        self.progress.setCancelButton(None)
        self.progress.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        self.progress.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.progress.setMinimumDuration(0)
        self.progress.show()
        self.export_worker = ExportWorker(project, kind, dialog.settings, self)
        self.export_worker.finished.connect(self.finish_export)
        self.export_worker.start()

    def finish_export(self):
        worker = self.export_worker
        self.export_worker = None
        self.progress.close()
        self.progress.deleteLater()
        if worker.error:
            notify(self, "导出失败", worker.error)
        else:
            self.status("导出完成。")
        worker.deleteLater()
