"""Shared runtime state: persisted toggles, status, and a tiny thread-safe event bus.

Modules publish events (``bus.emit("status", "thinking")``); the HUD subscribes and
re-dispatches onto the Qt thread. Keeping this independent of Qt lets every module
run headless (tests, CLI) as well.
"""
from __future__ import annotations

import json
import logging
import threading
from dataclasses import asdict, dataclass
from logging.handlers import RotatingFileHandler
from typing import Any, Callable

from openpronto.config import AUDIO, DATA_DIR, LOG_DIR, PERCEPTION

log = logging.getLogger("jarvis")


def setup_logging(level: int = logging.INFO) -> None:
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S")
    root = logging.getLogger()
    root.setLevel(level)
    if not any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        fh = RotatingFileHandler(LOG_DIR / "jarvis.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        root.addHandler(sh)
    for noisy in ("httpx", "httpcore", "urllib3", "faster_whisper", "PIL", "numba", "matplotlib"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


class Status:
    """What Pronto is doing now, as shown in the panel and on the lights."""
    BOOTING = "booting"
    IDLE = "idle"              # waiting for wake word
    LISTENING = "listening"    # recording an utterance
    TRANSCRIBING = "transcribing"
    THINKING = "thinking"
    ACTING = "acting"          # running a tool
    SPEAKING = "speaking"
    ERROR = "error"


class EventBus:
    """Publish and subscribe across threads. Listeners run on the emitting thread."""

    def __init__(self) -> None:
        self._subs: dict[str, list[Callable[[Any], None]]] = {}
        self._lock = threading.Lock()

    def on(self, event: str, fn: Callable[[Any], None]) -> None:
        with self._lock:
            self._subs.setdefault(event, []).append(fn)

    def emit(self, event: str, payload: Any = None) -> None:
        with self._lock:
            subs = [(fn, payload) for fn in self._subs.get(event, ())]
            subs += [(fn, (event, payload)) for fn in self._subs.get("*", ())]
        for fn, arg in subs:
            try:
                fn(arg)
            except Exception:  # a broken listener must never break the pipeline
                log.exception("event listener failed for %s", event)


bus = EventBus()


@dataclass
class Settings:
    """The user's switches with their defaults, saved in ``data/settings.json``."""
    mic_enabled: bool = True
    camera_enabled: bool = True
    screen_enabled: bool = True
    tts_enabled: bool = True
    wake_word_required: bool = True
    reply_style: str = "balanced"
    remember_chats: bool = True             # notes from one chat may be used in a later one
    look_up_facts: bool = False             # send the words of a fact question to Wikipedia before answering it
    add_skills: str = "ask"                 # ask | auto | off: a library skill that would help with a request
    compute: str = "auto"                   # auto | cpu: "cpu" keeps AI work off the graphics card, see models/compute.py
    updates: str = "install"                # off | tell | install, see system/updates.py
    autopilot: bool = False                 # yes to file changes, deletes and commands without asking. Dangerous
    app_palette: str = "black"
    animations: bool = True                 # Windows' own "Animation effects" setting counts too
    wake_phrase: str = ""
    microphone: str = ""          # "" = automatic; otherwise a name from microphones.available()
    sfx_enabled: bool = True
    voice: str = "pronto"          # assets/voices/<voice>.wav
    agent_browser_visible: bool = False  # on = show the agents' browser (to sign in); off = agents run invisibly
    agents_watch: bool = True      # agents work in tiled on-screen windows, each with its own coloured cursor
    light_enabled: bool = True     # Govee bulb shows listening/thinking/speaking, synced to the voice
    light_screen_sync: bool = False  # while idle the bulb follows the screen's colours
    ambient_enabled: bool = PERCEPTION.ambient_enabled  # a local model describes the active window while idle
    preview: str = "off"          # off | screen
    hide_from_capture: bool = False  # hide OpenPronto windows from screen recorders (OBS/Zoom/Teams/screenshots)
    shortcuts_enabled: bool = True   # global & in-app keyboard shortcuts
    hud_visible: bool = False     # runs in the tray; Ctrl+Alt+J shows the panel
    hud_collapsed: bool = False
    hud_x: int = -1
    hud_y: int = -1


class SettingsStore:
    """Persisted toggles. ``set`` emits ``setting:<name>`` so modules react live."""

    path = DATA_DIR / "settings.json"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.data = Settings()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            for k, v in raw.items():
                if hasattr(self.data, k):
                    setattr(self.data, k, v)
            if self.data.preview not in ("off", "screen"):      # the camera preview of older versions
                self.data.preview = "off"
            if self.data.voice == "buddy":                       # the demo voice, under the app's old name
                self.data.voice = "pronto"
            if self.data.app_palette == "olive":                 # the look every older version started with; it is "green" now
                self.data.app_palette = "black"
        except FileNotFoundError:
            pass
        except Exception:
            log.warning("settings.json unreadable; using defaults")

    def __getattr__(self, name: str) -> Any:
        if name in Settings.__dataclass_fields__:
            return getattr(self.data, name)
        raise AttributeError(name)

    def set(self, name: str, value: Any) -> None:
        with self._lock:
            if getattr(self.data, name) == value:
                return
            setattr(self.data, name, value)
            self.path.write_text(json.dumps(asdict(self.data), indent=2), encoding="utf-8")
        bus.emit(f"setting:{name}", value)
        bus.emit("settings", asdict(self.data))


settings = SettingsStore()


def wake_phrase() -> str:
    return getattr(settings, "wake_phrase", "") or AUDIO.wake_word


class RuntimeState:
    """Volatile, cross-module state (who is talking, what we are doing)."""

    def __init__(self) -> None:
        self._status = Status.BOOTING
        self.last_interaction = 0.0
        self.lock = threading.Lock()

    @property
    def status(self) -> str:
        return self._status

    def set_status(self, status: str, detail: str = "") -> None:
        self._status = status
        bus.emit("status", {"status": status, "detail": detail})


state = RuntimeState()
