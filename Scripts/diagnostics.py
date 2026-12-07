"""Stall and crash logging used to diagnose interface freezes."""

import faulthandler
import sys
import threading
import time
import traceback

from PySide6.QtCore import QTimer

_state = {"path": None, "tick": time.monotonic(), "reported": 0.0}
_streams = []
_timer = None


def trace(message):
    """Append one line to the diagnostics log; harmless when logging is off."""
    path = _state["path"]
    if path is None:
        return
    try:
        with path.open("a", encoding="utf-8") as stream:
            stream.write(f"[{time.strftime('%H:%M:%S')}] {message}\n")
    except OSError:
        pass


def start(path, threshold=3.0):
    """Watch the interface thread and record stacks while it stays blocked."""
    global _timer
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as stream:
            stream.write(f"诊断日志 {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
        crash_stream = path.open("ab")
    except OSError:
        return False
    _state["path"] = path
    _state["tick"] = time.monotonic()
    _streams.append(crash_stream)
    faulthandler.enable(crash_stream)

    # The timer must outlive this function, otherwise its ticks stop and every
    # later check looks like a stall.
    _timer = QTimer()
    _timer.setInterval(200)
    _timer.timeout.connect(lambda: _state.__setitem__("tick", time.monotonic()))
    _timer.start()

    def watch():
        while True:
            time.sleep(0.5)
            now = time.monotonic()
            stalled = now - _state["tick"]
            if stalled > threshold and now - _state["reported"] > threshold:
                _state["reported"] = now
                frames = sys._current_frames()
                with path.open("a", encoding="utf-8") as stream:
                    stream.write(f"\n===== 界面卡顿 {stalled:.1f} 秒 · {time.strftime('%H:%M:%S')} =====\n")
                    for thread in threading.enumerate():
                        frame = frames.get(thread.ident)
                        if frame is not None:
                            stream.write(f"--- {thread.name} ---\n")
                            traceback.print_stack(frame, file=stream)

    threading.Thread(target=watch, name="stall-watchdog", daemon=True).start()
    return True
