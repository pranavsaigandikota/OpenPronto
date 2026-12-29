"""What Pronto can see: an on-demand webcam and a perceptual-hash screen tracker.

Nothing here talks to the VLM. It produces cheap signals (active window,
breadcrumbs, "screen changed") plus on-demand JPEG captures.
The brain decides when a picture is worth sending to the model.
"""
from __future__ import annotations

import base64
import io
import logging
import os
import re
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field

import cv2
import imagehash
import mss
import numpy as np
import psutil
from PIL import Image

from openpronto.config import PERCEPTION
from openpronto.core import bus, settings
from openpronto.system.platform_utils import WINDOWS, may_see_screen

if sys.platform == "win32":
    import win32gui
    import win32process

log = logging.getLogger("jarvis.perception")
OWN_PID = os.getpid()

FRIENDLY_APPS = {
    "code.exe": "VS Code", "cursor.exe": "Cursor", "devenv.exe": "Visual Studio", "pycharm64.exe": "PyCharm",
    "idea64.exe": "IntelliJ", "chrome.exe": "Chrome", "msedge.exe": "Edge", "firefox.exe": "Firefox",
    "brave.exe": "Brave", "windowsterminal.exe": "Terminal", "wt.exe": "Terminal", "powershell.exe": "PowerShell",
    "pwsh.exe": "PowerShell", "cmd.exe": "Command Prompt", "explorer.exe": "File Explorer", "notepad.exe": "Notepad",
    "notepad++.exe": "Notepad++", "spotify.exe": "Spotify", "discord.exe": "Discord", "slack.exe": "Slack",
    "obsidian.exe": "Obsidian", "winword.exe": "Word", "excel.exe": "Excel", "powerpnt.exe": "PowerPoint",
    "blender.exe": "Blender", "kicad.exe": "KiCad", "arduino ide.exe": "Arduino IDE", "teams.exe": "Teams",
    "ms-teams.exe": "Teams", "steam.exe": "Steam", "obs64.exe": "OBS",
}
IGNORED_TITLES = {"", "Program Manager", "Task Switching", "Start", "Search", "Task View", "Notification Center"}
EDITOR_APPS = {"VS Code", "Cursor", "Visual Studio", "PyCharm", "IntelliJ", "Notepad++", "Notepad"}


def to_b64_jpeg(img: Image.Image | np.ndarray, quality: int = 80, max_side: int | None = None) -> str:
    if isinstance(img, np.ndarray):  # OpenCV BGR
        img = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    if max_side and max(img.size) > max_side:
        img = img.copy()
        img.thumbnail((max_side, max_side), Image.LANCZOS)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode("ascii")


@dataclass
class WindowInfo:
    """The window in front, as Windows describes it."""
    hwnd: int = 0
    title: str = ""
    process: str = ""
    app: str = ""
    pid: int = 0

    @property
    def document(self) -> str:
        """Best guess of the file/page in the window, parsed from the title."""
        t = re.sub(r"^[●•*]\s*", "", self.title)
        parts = [p.strip() for p in re.split(r"\s[-\u2014|]\s", t) if p.strip()]
        return parts[0] if parts else t

    def describe(self) -> str:
        if not self.hwnd:
            return "nothing in focus"
        if self.app in EDITOR_APPS:
            return f"editing {self.document} in {self.app}"
        if self.app in {"Terminal", "PowerShell", "Command Prompt"}:
            return f"using {self.app} ({self.title[:60]})"
        return f"{self.app}: {self.title[:80]}"


@dataclass
class Breadcrumb:
    """A short timed note about what the user did."""
    t: float
    text: str

    def fmt(self) -> str:
        return f"{time.strftime('%I:%M %p', time.localtime(self.t)).lstrip('0')}: {self.text}"


@dataclass
class WorkspaceState:
    """What Pronto knows about the desktop right now, and how it is told to the model."""
    window: WindowInfo
    window_since: float
    breadcrumbs: list[Breadcrumb]
    screen_note: str = ""
    screen_note_t: float = 0.0
    camera_on: bool = False
    extra: dict = field(default_factory=dict)

    def to_prompt(self) -> str:
        now = time.time()
        lines = [f"Time: {time.strftime('%A %I:%M %p')}"]
        mins = int((now - self.window_since) / 60)
        if self.window.hwnd or WINDOWS:             # only Windows says which window is in front
            lines.append(f"Active window: {self.window.describe()} (for {mins} min)" if self.window.hwnd else "Active window: none")
        if self.screen_note and now - self.screen_note_t < 600:
            lines.append(f"Screen glimpse ({int((now - self.screen_note_t) / 60)} min ago): {self.screen_note}")
        if self.breadcrumbs:
            lines.append("Recent activity: " + " -> ".join(b.fmt() for b in self.breadcrumbs))
        lines.append(f"Camera: {'on' if self.camera_on else 'off'}")
        return "\n".join(lines)


# ============================================================================ camera
class Camera:
    """The webcam, opened for one picture and released right after, so its light is off in between."""

    def __init__(self) -> None:
        self._cap_lock = threading.Lock()
        self.opened = False
        self.index: int | None = None

    def _open(self) -> cv2.VideoCapture | None:
        """Try the configured camera first, then any other attached camera."""
        order = [PERCEPTION.camera_index] + [i for i in range(4) if i != PERCEPTION.camera_index]
        if self.index is not None:
            order.remove(self.index)
            order.insert(0, self.index)
        for idx in order:
            cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW if WINDOWS else cv2.CAP_ANY)
            if cap.isOpened():
                ok, _ = cap.read()
                if ok:
                    if idx != PERCEPTION.camera_index:
                        log.info("camera %s unavailable; using camera %s", PERCEPTION.camera_index, idx)
                    self.index = idx
                    return cap
            cap.release()
        return None

    def grab_once(self) -> np.ndarray | None:
        """Open the camera on demand, grab one exposed frame, and release it immediately."""
        with self._cap_lock:
            cap = self._open()
            if cap is None:
                log.warning("no camera available for on-demand capture")
                return None
            try:
                w, h = PERCEPTION.camera_size
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, w)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
                self.opened = True
                frame = None
                for _ in range(4):  # let auto-exposure settle
                    ok, f = cap.read()
                    if ok:
                        frame = f
                    time.sleep(0.03)
                return frame
            finally:
                cap.release()  # releasing turns the webcam LED off
                self.opened = False

    def jpeg_b64(self, max_side: int | None = None) -> str | None:
        f = self.grab_once()
        return None if f is None else to_b64_jpeg(f, PERCEPTION.camera_jpeg_quality, max_side)



# ============================================================================ screen
class ScreenTracker(threading.Thread):
    """Polls the foreground window + a perceptual hash of its monitor every ~1.5 s."""

    def __init__(self) -> None:
        super().__init__(name="screen", daemon=True)
        self.enabled = threading.Event()
        if settings.screen_enabled:
            self.enabled.set()
        self._stop = threading.Event()
        self.window = WindowInfo()
        self.window_since = time.time()
        self.breadcrumbs: deque[Breadcrumb] = deque(maxlen=PERCEPTION.breadcrumb_len)
        self.last_change = 0.0
        self.changed_since_note = True
        self.thumbnail: np.ndarray | None = None   # RGB preview for the HUD
        self._hash = None
        self._pending: tuple[WindowInfo, float] | None = None
        self._lock = threading.Lock()
        bus.on("setting:screen_enabled", lambda v: self.enabled.set() if v else self.enabled.clear())

    def stop(self) -> None:
        self._stop.set()
        self.enabled.set()

    def add_breadcrumb(self, text: str) -> None:
        with self._lock:
            if self.breadcrumbs and self.breadcrumbs[-1].text == text:
                return
            self.breadcrumbs.append(Breadcrumb(time.time(), text))
            crumbs = [b.fmt() for b in self.breadcrumbs]
        bus.emit("breadcrumbs", crumbs)

    @staticmethod
    def foreground() -> WindowInfo:
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return WindowInfo()
        title = win32gui.GetWindowText(hwnd)
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            proc = psutil.Process(pid).name()
        except Exception:
            pid, proc = 0, ""
        app = FRIENDLY_APPS.get(proc.lower(), proc.removesuffix(".exe").removesuffix(".EXE") or "Unknown")
        if app == "Unknown" and title:
            app = title.split(" - ")[-1][:30]
        return WindowInfo(hwnd=hwnd, title=title, process=proc, app=app, pid=pid)

    def run(self) -> None:
        if not WINDOWS:
            return                      # looking all the time would ask a Mac user for screen recording at every start. A question still can.
        while not self._stop.is_set():
            self.enabled.wait()
            if self._stop.is_set():
                break
            try:
                self._tick()
            except Exception:
                log.exception("screen tick failed")
            self._stop.wait(PERCEPTION.screen_poll_s)

    def _tick(self) -> None:
        """One poll: follow window changes and compare the screen with the last look."""
        now = time.time()
        win = self.foreground()
        own = win.pid == OWN_PID or win.title in IGNORED_TITLES
        if not own and (win.hwnd != self.window.hwnd or win.title != self.window.title):
            # Debounce: a window must stay focused for window_dwell_s to count as a transition.
            if self._pending and self._pending[0].hwnd == win.hwnd and self._pending[0].title == win.title:
                if now - self._pending[1] >= PERCEPTION.window_dwell_s:
                    changed_app = win.hwnd != self.window.hwnd or win.document != self.window.document
                    self.window, self.window_since = win, self._pending[1]
                    self._pending = None
                    if changed_app:
                        self.add_breadcrumb(win.describe())
                    bus.emit("activity", win.describe())
            else:
                self._pending = (win, now)
        elif own:
            self._pending = None

        try:
            img = self._grab(region="monitor", max_side=480)
        except Exception as exc:
            if not getattr(self, "_capture_failed", False):
                log.warning("screen capture temporarily unavailable (%s); suppressing repeated errors until recovered", exc)
                self._capture_failed = True
            return
        if getattr(self, "_capture_failed", False):
            log.info("screen capture recovered")
            self._capture_failed = False
        if img is None:
            return
        self.thumbnail = np.asarray(img.convert("RGB"))
        h = imagehash.phash(img.convert("L").resize((256, int(256 * img.height / img.width))))
        if self._hash is None or (h - self._hash) > PERCEPTION.screen_hash_threshold:
            self._hash = h
            self.last_change = now
            self.changed_since_note = True
            bus.emit("screen_changed", now)

    def _target_rect(self, hwnd: int) -> tuple[int, int, int, int] | None:
        try:
            l, t, r, b = win32gui.GetWindowRect(hwnd)
            if r - l > 50 and b - t > 50:
                return l, t, r, b
        except Exception:
            pass
        return None

    def _grab(self, region: str = "monitor", max_side: int | None = None) -> Image.Image | None:
        """region: monitor | active_window | all | top_half | bottom_half | left_half | right_half | center"""
        with mss.mss() as sct:
            mons = sct.monitors
            rect = self._target_rect(self.window.hwnd) if self.window.hwnd else None
            mon = mons[1]
            if rect:
                cx, cy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
                for m in mons[1:]:
                    if m["left"] <= cx < m["left"] + m["width"] and m["top"] <= cy < m["top"] + m["height"]:
                        mon = m
                        break
            box = dict(mon)
            if region == "all":
                box = mons[0]
            elif region == "active_window" and rect:
                l, t, r, b = rect
                l, t = max(l, mon["left"]), max(t, mon["top"])
                r, b = min(r, mon["left"] + mon["width"]), min(b, mon["top"] + mon["height"])
                if r - l > 50 and b - t > 50:
                    box = {"left": l, "top": t, "width": r - l, "height": b - t}
            elif region in {"top_half", "bottom_half", "left_half", "right_half", "center"}:
                L, T, W, H = mon["left"], mon["top"], mon["width"], mon["height"]
                box = {
                    "top_half": {"left": L, "top": T, "width": W, "height": H // 2},
                    "bottom_half": {"left": L, "top": T + H // 2, "width": W, "height": H // 2},
                    "left_half": {"left": L, "top": T, "width": W // 2, "height": H},
                    "right_half": {"left": L + W // 2, "top": T, "width": W // 2, "height": H},
                    "center": {"left": L + W // 4, "top": T + H // 4, "width": W // 2, "height": H // 2},
                }[region]
            try:
                shot = sct.grab(box)
                img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
            except Exception:
                # BitBlt fails on locked/UAC/protected desktops; try PIL ImageGrab once before giving up.
                from PIL import ImageGrab

                bbox = (box["left"], box["top"], box["left"] + box["width"], box["top"] + box["height"])
                img = ImageGrab.grab(bbox=bbox, all_screens=(region == "all")).convert("RGB")
        if max_side and max(img.size) > max_side:
            img.thumbnail((max_side, max_side), Image.BILINEAR)
        return img

    def capture_b64(self, region: str = "active_window", max_side: int = PERCEPTION.screen_capture_max_side) -> str | None:
        if not may_see_screen():
            return None
        try:
            img = self._grab(region, max_side)
        except Exception as exc:
            if not getattr(self, "_capture_failed", False):
                log.warning("screen capture failed: %s", exc)
                self._capture_failed = True
            return None
        return None if img is None else to_b64_jpeg(img, 85)


# ============================================================================ facade
class Perception:
    """The camera and the screen tracker behind one interface."""

    def __init__(self) -> None:
        self.camera = Camera()
        self.screen = ScreenTracker()
        self.screen_note = ""
        self.screen_note_t = 0.0

    def start(self) -> None:
        self.screen.start()

    def stop(self) -> None:
        self.screen.stop()

    @property
    def work_window(self) -> WindowInfo:
        """Last focused window that isn't Pronto itself (where edits/typing should go)."""
        return self.screen.window

    def set_screen_note(self, note: str) -> None:
        self.screen_note, self.screen_note_t = note, time.time()
        self.screen.changed_since_note = False
        bus.emit("screen_note", note)

    def snapshot(self) -> WorkspaceState:
        with self.screen._lock:
            crumbs = list(self.screen.breadcrumbs)
        return WorkspaceState(
            window=self.screen.window,
            window_since=self.screen.window_since,
            breadcrumbs=crumbs,
            screen_note=self.screen_note,
            screen_note_t=self.screen_note_t,
            camera_on=self.camera.opened,
        )

    def screen_b64(self, region: str = "active_window", max_side: int = PERCEPTION.screen_capture_max_side) -> str | None:
        return self.screen.capture_b64(region, max_side) if settings.screen_enabled else None

    def camera_b64(self, max_side: int | None = None) -> str | None:
        return self.camera.jpeg_b64(max_side) if settings.camera_enabled else None


if __name__ == "__main__":  # quick manual check: python -m openpronto.agents.perception
    import ctypes

    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    p = Perception()
    p.start()
    for _ in range(6):
        time.sleep(1.5)
        print(p.snapshot().to_prompt(), "\n---")
    p.stop()
