"""Instant commands: obvious requests run in ~0.1 s with no model call.

try_run(text) returns the reply to show/speak, or None when the request needs the model.
"""
from __future__ import annotations

import ctypes
import datetime as dt
import difflib
import json
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from urllib.parse import quote_plus

from openpronto.safety import net_policy

WIN = sys.platform == "win32"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_FILLER = re.compile(
    r"^(?:(?:hey|hi|ok|okay|yo)\s+)?(?:pronto|buddy|jarvis)?[\s,]*(?:please\s+|can you\s+|could you\s+|would you\s+)?", re.I)
_TRAIL = re.compile(r"[\s,]*(?:please|for me|now|thanks|thank you)?[\s.!?]*$", re.I)

SITES = {
    "youtube": "https://www.youtube.com", "gmail": "https://mail.google.com", "google": "https://www.google.com",
    "google calendar": "https://calendar.google.com", "calendar": "https://calendar.google.com",
    "google drive": "https://drive.google.com", "drive": "https://drive.google.com",
    "google maps": "https://www.google.com/maps", "maps": "https://www.google.com/maps",
    "netflix": "https://www.netflix.com", "twitch": "https://www.twitch.tv", "reddit": "https://www.reddit.com",
    "chatgpt": "https://chatgpt.com", "github": "https://github.com", "x": "https://x.com", "twitter": "https://x.com",
    "amazon": "https://www.amazon.com", "facebook": "https://www.facebook.com", "instagram": "https://www.instagram.com",
    "whatsapp web": "https://web.whatsapp.com", "outlook": "https://outlook.live.com",
}
BUILTIN_APPS = {
    "notepad": "notepad.exe", "calculator": "calc.exe", "calc": "calc.exe", "paint": "mspaint.exe",
    "file explorer": "explorer.exe", "explorer": "explorer.exe", "files": "explorer.exe",
    "task manager": "taskmgr.exe", "settings": "ms-settings:", "control panel": "control.exe",
    "command prompt": "cmd.exe", "cmd": "cmd.exe", "terminal": "wt.exe", "powershell": "powershell.exe",
    "snipping tool": "ms-screenclip:", "camera": "microsoft.windows.camera:", "clock": "ms-clock:",
}

# Windows' own names: these also work when the user moved the folder, for example to another drive or OneDrive.
FOLDERS = {
    "downloads": "shell:Downloads", "download": "shell:Downloads", "documents": "shell:Personal", "desktop": "shell:Desktop",
    "pictures": "shell:My Pictures", "photos": "shell:My Pictures", "music": "shell:My Music", "videos": "shell:My Video",
    "home": "shell:Profile", "recycle bin": "shell:RecycleBinFolder",
}
_ALSO_APPS = {"photos", "music", "videos", "home", "desktop"}      # "open photos" means the app, "open my photos folder" the folder

# The program behind a name, where the two differ.
PROGRAMS = {
    "google chrome": "chrome", "edge": "msedge", "microsoft edge": "msedge", "word": "winword", "microsoft word": "winword",
    "microsoft excel": "excel", "powerpoint": "powerpnt", "microsoft powerpoint": "powerpnt", "vs code": "code", "vscode": "code",
    "visual studio code": "code", "file explorer": "explorer", "files": "explorer", "terminal": "windowsterminal",
    "windows terminal": "windowsterminal", "teams": "ms-teams", "microsoft teams": "ms-teams", "paint": "mspaint", "obs": "obs64",
    "obs studio": "obs64", "new outlook": "olk", "command prompt": "cmd", "task manager": "taskmgr", "steam": "steamwebhelper",
}

# Known even when they aren't installed, so that "close Discord" gets a straight answer.
COMMON_APPS = {"spotify", "discord", "steam", "slack", "zoom", "whatsapp", "telegram", "signal", "firefox", "brave", "opera", "vlc", "skype", "netflix", "itunes"}

VK = {"vol_up": 0xAF, "vol_down": 0xAE, "mute": 0xAD, "next": 0xB0, "prev": 0xB1, "play_pause": 0xB3}


def _press(key: str, times: int = 1) -> None:
    for _ in range(times):
        ctypes.windll.user32.keybd_event(VK[key], 0, 0, 0)
        ctypes.windll.user32.keybd_event(VK[key], 0, 2, 0)


def _ps(command: str) -> str:
    r = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True,
                       timeout=10, creationflags=_NO_WINDOW)
    return (r.stdout or "").strip() if r.returncode == 0 else ""


# ---------------------------------------------------------------- app index
_index: dict[str, str] = {}
_index_lock = threading.Lock()
_index_ready = threading.Event()


def _build_index() -> None:
    found: dict[str, str] = {}
    roots = [Path(os.environ.get("ProgramData", r"C:\ProgramData")) / r"Microsoft\Windows\Start Menu\Programs",
             Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs"]
    for root in roots:
        if root.is_dir():
            for lnk in root.rglob("*.lnk"):
                name = lnk.stem.lower()
                if "uninstall" not in name and "readme" not in name:
                    found.setdefault(name, str(lnk))
    try:
        apps = json.loads(_ps("Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress") or "[]")
        for a in apps if isinstance(apps, list) else [apps]:
            name = (a.get("Name") or "").lower()
            if name and "uninstall" not in name:
                found.setdefault(name, f"shell:AppsFolder\\{a.get('AppID')}")
    except (ValueError, subprocess.TimeoutExpired, OSError):
        pass
    with _index_lock:
        _index.clear()
        _index.update(found)
    _index_ready.set()


def warm() -> None:
    """Build the app index in the background so the first "open X" is instant."""
    if WIN and not _index_ready.is_set():
        threading.Thread(target=_build_index, name="app-index", daemon=True).start()


def _find_app(name: str) -> str:
    if not _index_ready.wait(timeout=8):
        return ""
    with _index_lock:
        names = list(_index)
        if name in _index:
            return _index[name]
        starts = sorted((n for n in names if n.startswith(name)), key=len)
        if starts:
            return _index[starts[0]]
        word = re.compile(rf"\b{re.escape(name)}\b")
        within = sorted((n for n in names if word.search(n)), key=len)
        if within:
            return _index[within[0]]
        close = difflib.get_close_matches(name, names, n=1, cutoff=0.82)
        return _index[close[0]] if close else ""


def _open(target: str) -> str:
    """Open a folder, site or app by the name the user gave."""
    t = target.strip().lower()
    folder = folder_named(t)
    if folder:
        os.startfile(folder)
        return f"Opening {re.sub(r'^(?:up |the |my )+', '', t)}."
    t = re.sub(r"^(?:the|my)\s+", "", t)
    t = re.sub(r"\s+(?:app|application|program|website|site)$", "", t)
    if not t or len(t.split()) > 4 or re.search(r"[\\/:]|\b(?:and|then|with|file|folder|document)\b", t):
        return ""
    if t in SITES:
        if net_policy.offline():
            return net_policy.refuse("opening a web page", SITES[t])
        webbrowser.open(SITES[t])
        return f"Opening {target.strip()}."
    builtin = BUILTIN_APPS.get(t)
    if builtin:
        os.startfile(builtin) if ":" in builtin else subprocess.Popen(builtin, creationflags=_NO_WINDOW)
        return f"Opening {target.strip()}."
    found = _find_app(t)
    if not found:
        return ""
    if found.startswith("shell:"):
        subprocess.Popen(["explorer.exe", found], creationflags=_NO_WINDOW)
    else:
        os.startfile(found)
    return f"Opening {Path(found).stem if not found.startswith('shell:') else target.strip()}."


def folder_named(name: str) -> str:
    """The Windows folder behind "my downloads folder", or "" when it isn't one of the standard ones."""
    t = re.sub(r"\s+in (?:the )?(?:windows |file )?explorer$", "", (name or "").strip().lower())
    m = re.fullmatch(r"(?:(?:up|the|my) )*(.+?)( folder| directory)?", t)
    if not m or (m.group(1) in _ALSO_APPS and not m.group(2)):
        return ""
    return FOLDERS.get(m.group(1), "")


def close_app(name: str) -> str:
    """Ask an app's windows to close, as its X button does, and say what came of it. "" when no app by that name is known."""
    import psutil
    import win32con
    import win32gui

    from openpronto.tools import actions_mcp

    shown = re.sub(r"^(?:the|my)\s+|\s+(?:app|application|program|windows?)$", "", (name or "").strip(), flags=re.I)
    t = shown.lower()
    if not t or t in {"it", "this", "that", "them", "everything", "all", "window", "tab", "app", "pc", "computer", "laptop", "system", "windows"}:
        return ""
    program = PROGRAMS.get(t, t.replace(" ", ""))

    def is_program(process: str) -> bool:
        return process.lower().removesuffix(".exe").replace(" ", "") == program

    def belongs(hwnd: int, title: str, process: str) -> bool:
        if program == "explorer":       # the desktop and the taskbar are Explorer too
            return is_program(process) and win32gui.GetClassName(hwnd) in {"CabinetWClass", "ExploreWClass"}
        # Not "somewhere in the title": a browser tab about Spotify is not Spotify.
        return is_program(process) or re.split(r"\s[-\u2013\u2014|]\s", title)[-1].strip().lower() == t

    def running() -> bool:
        return program != "explorer" and any(is_program(p.info["name"] or "") for p in psutil.process_iter(["name"]))

    shown = shown if shown != t else shown.title() if len(shown) > 3 else shown.upper()
    windows = [w[0] for w in actions_mcp._visible_windows() if belongs(*w)]
    if not windows:
        if running():
            return f"{shown} has no open window, so there was nothing to close. It is still running in the background."
        return f"{shown} isn't open." if t in PROGRAMS or t in PROGRAMS.values() or t in BUILTIN_APPS or t in COMMON_APPS or t in _index else ""      # "the file" is not File Explorer
    for hwnd in windows:
        try:
            win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
        except win32gui.error:
            pass                        # gone already, or it runs as administrator: the check below tells
    left = windows
    for _ in range(30):
        left = [h for h in left if win32gui.IsWindow(h) and win32gui.IsWindowVisible(h)]
        if not left:
            break
        time.sleep(0.1)
    if left:
        return f"Couldn't close {shown}: it is still open. It may be asking you something, for example whether to save."
    for _ in range(15):
        if not running():
            return f"Closed {shown}." if len(windows) == 1 else f"Closed {shown} ({len(windows)} windows)."
        time.sleep(0.1)
    return f"Closed the {shown} window. {shown} is still running in the background."


_SEARCHES = {"google": "https://www.google.com/search?q=", "youtube": "https://www.youtube.com/results?search_query=",
             "amazon": "https://www.amazon.com/s?k=", "github": "https://github.com/search?q=", "reddit": "https://www.reddit.com/search/?q="}
_MORE_TO_DO = re.compile(r"\b(?:and|then)\s+(?:then\s+)?(?:tell|give|open|click|find|show|summari[sz]e|compare|pick|play|read|send|write|save|list|buy|book|"
                         r"order|download|copy|make|create|put|let|set|turn|close|start|run|remind|check|search|google|email)\b", re.I)


def _web_search(text: str) -> str:
    """Open the results for "google ramen near me" or "search youtube for lofi". "" when it's something else."""
    site = "google"
    plays = re.fullmatch(r"(?:play|put on) (.+) on (youtube)", text)
    m = re.fullmatch(r"search (?:on |in |the |up )*(google|youtube|amazon|github|reddit|web|internet|online) for (.+)", text)
    if m:
        site, query = m.groups()
    else:
        m = plays or re.fullmatch(r"search (?:for |up )?(.+) (?:on|in) (?:the )?(google|youtube|amazon|github|reddit|web|internet)", text)
        if m:
            query, site = m.groups()
        else:
            m = re.fullmatch(r"google (?!(?:chrome|maps|drive|docs|sheets|calendar|photos|it|this|that|is|was|has|are|isn't|just|keeps|won't|"
                             r"doesn't|can't|does|did|and|or)\b)(.+)", text)
            if not m:
                return ""
            query = m.group(1)
    query = query.strip(" '\"\u201c\u201d")
    if not query or _MORE_TO_DO.search(query):
        return ""
    if plays:
        query = re.sub(r"^(?:some|the|a|me)\s+", "", query)
    site = site if site in _SEARCHES else "google"
    url = _SEARCHES[site] + quote_plus(query)
    if net_policy.offline():
        return net_policy.refuse("a web search", url)
    if not webbrowser.open(url):
        return "Couldn't open a browser, so nothing was searched."
    return f"Here's {'YouTube' if site == 'youtube' else 'GitHub' if site == 'github' else site.title()} for \u201c{query}\u201d." + (" Pick one to play." if plays else "")


_REMEMBER = re.compile(r"(?:(?:now|also|and|oh|so|actually|btw|by the way|well|no|wait|but|then|please|just|always)[\s,]+)*(?:remember|don'?t forget|keep in mind|make a note|note(?: down)?|save(?: it)? (?:to|in) (?:your )?memory)\b[\s,:]*(that\b|this\b)?[\s,:]*(.+)", re.I | re.S)
_A_FACT = re.compile(r"(?:i|i'm|im|i've|ive|i'll|i'd|my|we|we're|our|he|she|they|it's|[\w' ]{2,40}? (?:is|are|was|likes?|loves?|hates?|prefers?|has|lives?|works?))\b", re.I)


def to_remember(text: str) -> str:
    """What the user wants kept: "remember that I prefer dark mode" gives "I prefer dark mode".

    "" for questions ("remember when...?"), reminders ("remember to...") and requests with another job in them.
    """
    t = re.sub(r"\s*(?:,?\s*(?:please|okay|ok|thanks|thank you))?[\s.!]*$", "", _FILLER.sub("", (text or "").strip()), flags=re.I)
    m = _REMEMBER.fullmatch(t)
    if not m or "?" in t or len(t) > 400 or "\n" in t or _MORE_TO_DO.search(t):
        return ""
    fact = m.group(2).strip()
    if re.match(r"(?:to|when|what|how|who|why|where|which|if|the time|about|me)\b", fact, re.I) or len(fact.split()) < 2:
        return ""
    return fact if m.group(1) or _A_FACT.match(fact) else ""


# ---------------------------------------------------------------- brightness
def _brightness(level: int | None = None, delta: int = 0) -> str:
    cur = _ps("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness).CurrentBrightness")
    if not cur.strip().isdigit():
        return "This screen doesn't support brightness control from Windows."
    new = max(0, min(100, level if level is not None else int(cur.split()[0]) + delta))
    _ps(f"(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods)"
        f" | Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Brightness={new}; Timeout=0}}")
    return f"Brightness {new}%."


# ---------------------------------------------------------------- dispatch
def _normalize(text: str) -> str:
    t = _FILLER.sub("", (text or "").strip())
    return _TRAIL.sub("", t).strip().lower()


def try_run(text: str) -> str | None:
    t = _normalize(text)
    if WIN and t and len(t) <= 200:
        found = _web_search(t)
        if found:
            return found
    if not t or len(t) > 60:
        return None
    now = dt.datetime.now()
    if re.fullmatch(r"(?:what(?:'s| is) the )?time(?: is it)?|what time is it", t):
        return f"It's {now.strftime('%I:%M %p').lstrip('0')}."
    if re.fullmatch(r"(?:what(?:'s| is) )?(?:the |today'?s )?date(?: today)?|what day is (?:it|today)", t):
        return f"It's {now.strftime('%A, %B')} {now.day}."
    if not WIN:
        return None

    if re.fullmatch(r"(?:turn (?:the )?volume up|volume up|louder|turn it up)", t):
        _press("vol_up", 5)
        return "Volume up."
    if re.fullmatch(r"(?:turn (?:the )?volume down|volume down|quieter|turn it down)", t):
        _press("vol_down", 5)
        return "Volume down."
    if re.fullmatch(r"(?:un)?mute(?: (?:the )?(?:volume|sound|audio))?", t):
        _press("mute")
        return "Done."
    m = re.fullmatch(r"(?:set |turn )?(?:the )?volume (?:to |at )?(\d{1,3})(?: ?%| percent)?", t)
    if m:
        level = max(0, min(100, int(m.group(1))))
        _press("vol_down", 50)
        _press("vol_up", round(level / 2))
        return f"Volume {level}%."

    # Bare "stop" is left alone: it means "stop talking" to Pronto.
    if re.fullmatch(r"(?:pause|play|resume)(?: (?:the )?(?:music|song|video|track|media|playback))?"
                    r"|stop (?:the )?(?:music|song|video|playback)", t):
        _press("play_pause")
        return "Done."
    if re.fullmatch(r"(?:next|skip)(?: (?:the |this )?(?:song|track|video))?", t):
        _press("next")
        return "Next track."
    if re.fullmatch(r"(?:previous|last) (?:song|track|video)|previous", t):
        _press("prev")
        return "Previous track."

    m = re.fullmatch(r"(?:set |turn )?(?:the )?(?:screen )?brightness (?:to |at )?(\d{1,3})(?: ?%| percent)?", t)
    if m:
        return _brightness(level=int(m.group(1)))
    if re.fullmatch(r"(?:turn )?(?:the )?(?:screen )?brightness up|brighter", t):
        return _brightness(delta=20)
    if re.fullmatch(r"(?:turn )?(?:the )?(?:screen )?brightness down|dimmer|dim (?:the )?screen", t):
        return _brightness(delta=-20)

    if re.fullmatch(r"lock (?:the |my )?(?:pc|computer|screen|laptop)", t):
        ctypes.windll.user32.LockWorkStation()
        return "Locked."

    m = re.fullmatch(r"(?:open|launch|start|run|bring up|pull up)\s+(.+)", t)
    if m:
        return _open(m.group(1)) or None
    m = re.fullmatch(r"(?:close|quit|exit|kill|shut)\s+(?:out of\s+|down\s+)?(.+?)(?:\s+down)?", t)
    if m:
        return close_app(m.group(1)) or None
    return None
