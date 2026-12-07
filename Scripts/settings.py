"""Portable preferences stored next to the distributed executable."""

import json
from pathlib import Path

from project import write_json

SHORTCUT_LABELS = {
    "copy": "复制", "paste": "粘贴", "undo": "撤销", "redo": "重做", "save": "保存",
    "select": "选择工具", "bone": "骨骼笔", "line": "折线笔", "polygon": "多边形笔",
    "picker": "取色器", "bucket": "油漆桶", "next": "下一帧", "previous": "上一帧",
    "delete": "删除", "bones": "显示骨骼", "shapes": "显示图形", "pixel": "显示像素",
    "confirm": "确认", "cancel": "取消",
    "add_key": "新建关键帧",
    "insert_frame": "新建帧",
}

DEFAULT_SHORTCUTS = {
    "copy": "Ctrl+C", "paste": "Ctrl+V", "undo": "Ctrl+Z", "redo": "Ctrl+Y", "save": "Ctrl+S",
    "select": "V", "bone": "B", "line": "L", "polygon": "P", "picker": "I", "bucket": "G",
    "next": "Right", "previous": "Left", "delete": "Del", "bones": "Alt+2", "shapes": "Alt+3",
    "pixel": "Alt+1", "confirm": "Return", "cancel": "Esc",
    "add_key": "K",
    "insert_frame": "Insert",
}


class Settings:
    def __init__(self, path):
        self.path = Path(path)
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            saved = {}
        if not isinstance(saved, dict):
            saved = {}
        self.shortcuts = DEFAULT_SHORTCUTS.copy()
        stored_shortcuts = saved.get("shortcuts")
        if isinstance(stored_shortcuts, dict):
            for key in self.shortcuts.keys() & stored_shortcuts.keys():
                if isinstance(stored_shortcuts[key], str):
                    self.shortcuts[key] = stored_shortcuts[key]
            for command in ("add_key", "insert_frame"):
                if command not in stored_shortcuts and any(
                    key != command and shortcut.casefold() == DEFAULT_SHORTCUTS[command].casefold()
                    for key, shortcut in self.shortcuts.items()
                ):
                    self.shortcuts[command] = ""
        recent = saved.get("recent_projects")
        self.recent = [Path(path) for path in recent if isinstance(path, str)] if isinstance(recent, list) else []
        location = saved.get("last_project_folder")
        self.folder = Path(location) if isinstance(location, str) and location else Path.home()
        self._saved_state = self._state()

    def remove_missing(self):
        kept = [path for path in self.recent if path.is_file()]
        changed = self.recent != kept
        self.recent = kept
        return changed

    def remember(self, path):
        self.folder = path.parent
        self.recent = [path] + [entry for entry in self.recent if entry != path][:19]

    def _state(self):
        return {"shortcuts": self.shortcuts.copy(), "recent_projects": [str(path) for path in self.recent],
                "last_project_folder": str(self.folder)}

    def save(self):
        state = self._state()
        if state == self._saved_state:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_json(self.path, state)
        self._saved_state = state
