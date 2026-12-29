"""Cross-platform OS shims for Windows, macOS, and Linux."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path

WINDOWS = sys.platform == "win32"
MAC = sys.platform == "darwin"

NO_KEYCHAIN = ("Pronto can't keep passwords or sign-ins on a Mac yet. On Windows the system encrypts them for your account, and Pronto never "
               "stores them readable. Nothing was saved.")
CODER_OFF = ("The Coder is not in the Mac version yet. It runs commands to test its work, and the check that keeps those commands safe is written for "
             "Windows. Nothing was changed. In my chat I can still read, write and edit files for you.")
# Where a full path begins in a sentence: "C:\\" on Windows, "/" or "~/" elsewhere, but not the slash in "and/or" or in an address.
PATH_START = r"[A-Za-z]:[\\/]" if WINDOWS else r"(?<![\w/:.~\\])(?:~\w*)?/(?=[^\s/])"


def off(what: str) -> str:
    """The answer of a part that is built on Windows and switched off elsewhere."""
    return f"{what} is not in the Mac version yet, so nothing was done. Tell the user that it needs Windows."


def here(text: str) -> str:
    """``text`` as it should read on this computer. Prompts and labels are written for Windows, and only a Mac needs other words."""
    if WINDOWS:
        return text
    text = re.sub(r"\bC:\\+(?:folder\\+)?([\w*.]+)", r"/Users/you/folder/\1", text)
    text = re.sub(r"\bWindows (?=apps?\b|processes\b)", "", re.sub(r"\bWindows PC\b", "Mac", text))
    # Only in the set phrases of Pronto's own texts, so that a file or a chat of the user with "PC" in its name keeps it.
    return re.sub(r"(?i)\b(this|the|your|own|another|new|any|every|full|on|for|control|benchmark|quick|weak|other)( |-)PC\b(?![\w/\\.-]*[/\\])", r"\1\2Mac", text)


def may_see_screen() -> bool:
    """macOS gives a program without the user's permission only an empty desktop, so ask for it instead of describing that picture."""
    if not MAC:
        return True
    try:
        import ctypes

        graphics = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        graphics.CGPreflightScreenCaptureAccess.restype = graphics.CGRequestScreenCaptureAccess.restype = ctypes.c_bool
        return graphics.CGPreflightScreenCaptureAccess() or graphics.CGRequestScreenCaptureAccess()
    except (OSError, AttributeError):
        return True


def platform_name() -> str:
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def open_target(target: str) -> bool:
    """Open a URL or local file/folder cross-platform."""
    t = (target or "").strip()
    if not t:
        return False
    if t.startswith(("http://", "https://")):
        return bool(webbrowser.open(t))
    p = Path(t).expanduser()
    if sys.platform.startswith("win"):
        os.startfile(str(p))  # type: ignore[attr-defined]
        return True
    if sys.platform == "darwin":
        return subprocess.run(["open", str(p)], check=False).returncode == 0
    return subprocess.run(["xdg-open", str(p)], check=False).returncode == 0


def clipboard_get() -> str:
    if sys.platform.startswith("win"):
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard"],
            capture_output=True, text=True, check=False,
        )
        return out.stdout.strip()
    if sys.platform == "darwin":
        return subprocess.run(["pbpaste"], capture_output=True, text=True, check=False).stdout
    for cmd in (["xclip", "-o", "-selection", "clipboard"], ["xsel", "-ob"], ["wl-paste"]):
        if shutil.which(cmd[0]):
            return subprocess.run(cmd, capture_output=True, text=True, check=False).stdout
    return ""


def clipboard_set(text: str) -> bool:
    if sys.platform.startswith("win"):
        p = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "$input | Set-Clipboard"],
            input=text, text=True, check=False,
        )
        return p.returncode == 0
    if sys.platform == "darwin":
        return subprocess.run(["pbcopy"], input=text, text=True, check=False).returncode == 0
    for cmd in (["xclip", "-i", "-selection", "clipboard"], ["xsel", "-ib"], ["wl-copy"]):
        if shutil.which(cmd[0]):
            return subprocess.run(cmd, input=text, text=True, check=False).returncode == 0
    return False


def set_window_capture_excluded(win_id: int, excluded: bool) -> bool:
    """Hide or show a native window to screen recorders/screenshots (WDA_EXCLUDEFROMCAPTURE on Windows)."""
    if not win_id:
        return False
    if sys.platform.startswith("win"):
        import ctypes
        from ctypes import wintypes
        WDA_NONE = 0x00000000
        WDA_EXCLUDEFROMCAPTURE = 0x00000011
        try:
            set_affinity = ctypes.windll.user32.SetWindowDisplayAffinity
            set_affinity.argtypes = (wintypes.HWND, wintypes.DWORD)
            set_affinity.restype = wintypes.BOOL
            res = set_affinity(int(win_id), WDA_EXCLUDEFROMCAPTURE if excluded else WDA_NONE)
            return bool(res)
        except Exception:
            return False
    if sys.platform == "darwin":
        try:
            from AppKit import NSApp, NSWindowSharingNone, NSWindowSharingReadOnly  # type: ignore
            for win in NSApp.windows():
                if win.windowNumber() == int(win_id):
                    win.setSharingType_(NSWindowSharingNone if excluded else NSWindowSharingReadOnly)
                    return True
        except Exception:
            return False
    return False
