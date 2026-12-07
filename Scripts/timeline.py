"""Scrollable bone tracks with fixed row and frame headers."""

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableView

ROOT_INDEX = QModelIndex()


class FrameHeader(QHeaderView):
    def paintSection(self, painter, rect, section):
        super().paintSection(painter, rect, section)
        project = self.model().project
        if project and project.frame_selected and section + 1 == project.frame:
            painter.fillRect(rect.left(), rect.bottom() - 2, rect.width(), 3, QColor("#a46b16"))


class TrackModel(QAbstractTableModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.project = None
        self.tracks = []
        self.frame_count = 0

    def rowCount(self, parent=ROOT_INDEX):
        return 0 if parent.isValid() else len(self.tracks)

    def columnCount(self, parent=ROOT_INDEX):
        return 0 if parent.isValid() else self.frame_count

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal:
            if role == Qt.ItemDataRole.DisplayRole:
                return str(section + 1)
            if role == Qt.ItemDataRole.BackgroundRole and self.project.frame_selected and section + 1 == self.project.frame:
                return QBrush(QColor("#e8cb90"))
        elif role == Qt.ItemDataRole.DisplayRole:
            return self.tracks[section][2]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        bone_id, track, _ = self.tracks[index.row()]
        frame = index.column() + 1
        if role == Qt.ItemDataRole.BackgroundRole:
            if self.project.key_selection == (bone_id, track, frame):
                return QBrush(QColor("#e8cb90"))
            if self.project.frame == frame:
                return QBrush(QColor("#e8cb90" if self.project.frame_selected else "#f4ead5"))
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(Qt.AlignmentFlag.AlignCenter)
        if role == Qt.ItemDataRole.DisplayRole and str(frame) in self.project.bone(bone_id)[track]:
            return "●"
        return None

    def sync(self, project):
        tracks = [(bone["id"], track, f'{bone["name"]}  ·  {label}')
                  for bone in project.ordered_bones()
                  for track, label in (("pose_keys", "位置"), ("texture_keys", "贴图"))] if project else []
        count = project.data["frame_count"] if project else 0
        if (project, tracks, count) != (self.project, self.tracks, self.frame_count):
            self.beginResetModel()
            self.project, self.tracks, self.frame_count = project, tracks, count
            self.endResetModel()


class Timeline(QTableView):
    frame_clicked = Signal(int)
    track_clicked = Signal(str, str, int)
    key_dragged = Signal(str, str, int, int)

    def __init__(self):
        super().__init__()
        self.setObjectName("timeline")
        self.track_model = TrackModel(self)
        self.setHorizontalHeader(FrameHeader(Qt.Orientation.Horizontal, self))
        self.setModel(self.track_model)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setMinimumHeight(100)
        self.horizontalHeader().setDefaultSectionSize(41)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.horizontalHeader().setSectionsClickable(True)
        self.horizontalHeader().setHighlightSections(False)
        self.horizontalHeader().sectionClicked.connect(self.select_frame_header)
        self.verticalHeader().setDefaultSectionSize(24)
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.verticalHeader().setFixedWidth(140)
        self.verticalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.pressed = None
        self.pointer = None
        self.dragging = False
        self.auto_scroll = QTimer(self, interval=45)
        self.auto_scroll.timeout.connect(self.scroll_at_edge)
        self.track_model.modelAboutToBeReset.connect(self.cancel_drag)
        self.marker_columns = set()

    def select_frame_header(self, column):
        self.setFocus()
        self.frame_clicked.emit(column + 1)

    def cancel_drag(self):
        active = self.dragging
        self.auto_scroll.stop()
        self.pressed = None
        self.dragging = False
        self.viewport().update()
        return active

    def sync(self, project, reveal=False):
        self.track_model.sync(project)
        self.update_frame(project, reveal)

    def update_frame(self, project, reveal=False, markers_only=False):
        if project and reveal:
            header = self.horizontalHeader()
            start = header.sectionViewportPosition(project.frame - 1)
            end = start + header.sectionSize(project.frame - 1)
            scrollbar = self.horizontalScrollBar()
            if start < 0:
                scrollbar.setValue(scrollbar.value() + start)
            elif end > self.viewport().width():
                scrollbar.setValue(scrollbar.value() + end - self.viewport().width())
        columns = {project.frame - 1} if project else set()
        if project and project.key_selection:
            columns.add(project.key_selection[2] - 1)
        if markers_only:
            header = self.horizontalHeader()
            for column in self.marker_columns | columns:
                offset = header.sectionViewportPosition(column)
                width = header.sectionSize(column)
                self.viewport().update(offset, 0, width, self.viewport().height())
                header.viewport().update(offset, 0, width, header.height())
        else:
            self.viewport().update()
            self.horizontalHeader().viewport().update()
        self.marker_columns = columns

    def mousePressEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        if event.button() == Qt.MouseButton.LeftButton and index.isValid():
            self.setFocus()
            self.pressed = index.row(), index.column(), event.position().toPoint()
            self.dragging = False
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.pressed is None:
            return
        self.pointer = event.position().toPoint()
        row, column, origin = self.pressed
        bone_id, track, _ = self.track_model.tracks[row]
        bone = self.track_model.project.bone(bone_id)
        if (self.pointer - origin).manhattanLength() >= 6 and str(column + 1) in bone[track]:
            self.dragging = True
            if not self.auto_scroll.isActive():
                self.auto_scroll.start()
        if self.dragging:
            self.viewport().update()

    def scroll_at_edge(self):
        scrollbar = self.horizontalScrollBar()
        x = self.pointer.x()
        if x < 22:
            scrollbar.setValue(scrollbar.value() - 14)
        elif x > self.viewport().width() - 22:
            scrollbar.setValue(scrollbar.value() + 14)
        self.viewport().update()

    def target_column(self, point):
        rect = self.viewport().rect()
        x = max(rect.left(), min(rect.right(), point.x()))
        return self.columnAt(x)

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.dragging:
            return
        row, source, _ = self.pressed
        column = self.target_column(self.pointer)
        if column < 0:
            return
        bone_id, track, _ = self.track_model.tracks[row]
        valid = self.track_model.project.can_move_key(bone_id, track, source + 1, column + 1)
        source_rect = self.visualRect(self.track_model.index(row, source))
        target_rect = self.visualRect(self.track_model.index(row, column)).adjusted(1, 1, -1, -1)
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(source_rect, QColor(174, 154, 118, 68))
        color = QColor("#a46b16") if valid else QColor("#a2584b")
        painter.fillRect(target_rect, QColor(222, 171, 73, 95) if valid else QColor(181, 86, 72, 75))
        painter.setPen(QPen(color, 2, Qt.PenStyle.SolidLine if valid else Qt.PenStyle.DashLine))
        painter.drawRect(target_rect)
        if valid:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawEllipse(target_rect.center(), 3, 3)
        painter.end()

    def mouseReleaseEvent(self, event):
        if self.pressed is None or event.button() != Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(event)
            return
        row, column, _ = self.pressed
        bone_id, track, _ = self.track_model.tracks[row]
        if self.cancel_drag():
            target = self.target_column(event.position().toPoint())
            if target >= 0:
                self.key_dragged.emit(bone_id, track, column + 1, target + 1)
        else:
            self.track_clicked.emit(bone_id, track, column + 1)
