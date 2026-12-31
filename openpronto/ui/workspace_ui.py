"""Pronto app window: agents, group chats, routines, computer and pages in one desktop workspace.

Opened from the Pronto HUD, the tray menu, or `main.py --workspace`. The Pronto agent runs on the
live OpenPronto runtime (voice, memory, screen, browser research, desktop control), so typed and
spoken turns land in the same conversation. Other agents chat, see attached screenshots and files, work
together in group chats, and use PC, web and MCP tools, asking before they change something.
"""
from __future__ import annotations

import asyncio
import base64
import concurrent.futures
import copy
import ctypes
import html
import importlib.util
import io
import itertools
import json
import logging
import math
import os
import random
import re
import string
import subprocess
import sys
import shutil
import tempfile
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

from PyQt6.QtCore import QMimeData, QObject, QPointF, QRectF, QSize, QStandardPaths, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor, QCursor, QFont, QIcon, QImage, QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QShortcut, QTextCursor,
)
from PyQt6.QtWidgets import (
    QAbstractButton, QApplication, QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame,
    QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMenu, QPlainTextEdit, QProgressBar, QPushButton, QRadioButton, QScrollArea, QSizePolicy, QStackedWidget, QTextBrowser, QVBoxLayout, QWidget,
)

from openpronto.safety import audit, sealed
from openpronto.config import ASSISTANT_NAME, AUDIO, DATA_DIR, LLM, VOICE
from openpronto.core import Status, bus, settings, wake_phrase
from openpronto.chat import activity as activity_module
from openpronto.models import cloud_brain
from openpronto.coder import coder
from openpronto.safety import file_guard
from openpronto.models import fit
from openpronto.coder import git_info
from openpronto.agents import howto
from openpronto.chat import instant
from openpronto.chat import ledger_check
from openpronto.memory import cut_off, library
from openpronto.ui.dialogs import Ask, Box, Sheet
from openpronto.ui import look
from openpronto.tools import mcp_catalog
from openpronto.chat import chat_context
from openpronto.chat import recall
from openpronto.models import tune
from openpronto.tools import mcp_client
from openpronto.tools import mcp_oauth
from openpronto.ui import motion, waiting
from openpronto.chat import work_loop
from openpronto.safety import net_policy
from openpronto.tools import pc_tools
from openpronto.system import features, resource_monitor
from openpronto.coder import sandbox
from openpronto.tools import skill_library
from openpronto.tools import skills
from openpronto.safety import vault
from openpronto.chat.activity import Turn, activity
from openpronto.memory.past_jobs import lessons as past_job_lessons, past_jobs
from openpronto.ui.mascot import OLD_PRONTO_LOOK, PRONTO_LOOK, WORKING, GroupMascot, Mascot, mascot_pixmap, resolve_color_mix

BOTS_FILE = DATA_DIR / "workspace_bots.json"
GROUPS_FILE = DATA_DIR / "workspace_groups.json"
PAGES_DIR = DATA_DIR / "pages"
ROUTINES_FILE = DATA_DIR / "routines.json"
CHAT_BACKUPS_FILE = DATA_DIR / "conversation_backups.json"
MAX_STORED = 20_000
MAX_RENDERED = 150
MORE_ROUNDS = 24         # steps a job may take beyond its limit, as long as they get it further
JARVIS_ID = "jarvis-main"
JARVIS_KEY = f"bot:{JARVIS_ID}"
_made: dict[str, list[str]] = {}  # chat -> the file changes that really happened in it, newest last
_turns: dict[str, list[str]] = {}  # chat -> the ids of the runs behind the answer that is being written, for taking their file changes back
_private: set[str] = set()       # chats whose running request holds text from files, mail, the screen or a service
_typed: dict[str, str] = {}  # a message as it was sent -> the user's own words in it, without attached files
COLUMN_WIDTH = 760
BOT_PALETTE = ["#3B82F6", "#3EC5A8", "#F5A03C", "#6A6BF5", "#9B5CF6", "#F2622A", "#D9508A", "#F5F5F5"]
USER_BUBBLE = GROUP_BUBBLE = "#262628"
IDLE_STATES = {Status.IDLE, Status.LISTENING, Status.ERROR}
TEXT_SUFFIXES = {".txt", ".md", ".py", ".json", ".csv", ".log", ".js", ".ts", ".html", ".css", ".yaml", ".yml", ".ini"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
STATUS_LOOK = {
    Status.BOOTING: ("Starting", "#8E8E93", True),
    Status.IDLE: ("Ready", "#30D158", False),
    Status.LISTENING: ("Listening", "#30D158", True),
    Status.TRANSCRIBING: ("Transcribing", "#FFD60A", True),
    Status.THINKING: ("Thinking", "#BF5AF2", True),
    Status.ACTING: ("Working", "#FF9F0A", True),
    Status.SPEAKING: ("Speaking", "#0A84FF", True),
    Status.ERROR: ("Needs attention", "#FF453A", False),
}

G = {
    "keyboard": "\ue765", "pause": "\ue769", "camera": "\ue722",
    "add": "\ue710", "search": "\ue721", "mic": "\ue720", "stop": "\ue71a", "screen": "\ue7f4", "copy": "\ue8c8",
    "info": "\ue946", "routines": "\ue823", "pages": "\ue8a5", "compose": "\ue70f", "people": "\ue716",
    "globe": "\ue774", "calendar": "\ue787", "robot": "\ue99a", "play": "\ue768", "chat": "\ue8bd",
    "attach": "\ue723", "close": "\ue711", "shuffle": "\ue8b1", "voice": "\ue767", "study": "\ue82d", "skills": "\uecaa",
    "shield": "\uea18", "folder": "\ue8b7", "memory": "\ue7c3", "clock": "\ue81c", "code": "\ue943", "settings": "\ue713",
    "rewind": "\ue7a7", "fork": "\uf003", "database": "\ue964", "mail": "\ue715", "terminal": "\ue756", "browser": "\ue774", "github": "\ue943",
}

CODER_ID = "coder"


def is_coder(bot: dict | None) -> bool:
    """The Coder's own chat, or a fork of it."""
    return CODER_ID in ((bot or {}).get("id"), (bot or {}).get("forked_from"))


DEFAULT_BOTS = [
    {"id": JARVIS_ID, "kind": "jarvis", "name": ASSISTANT_NAME, "color": PRONTO_LOOK, "messages": []},
    {
        "id": "decision-helper", "kind": "persona", "name": "Decision Helper", "color": "#9B5CF6",
        "model": LLM.model, "messages": [],
        "instructions": (
            "You help the user make decisions. Ask what matters to them, lay the options side by side with "
            "pros, cons, costs and risks, then give a clear recommendation and what would change it. "
            "Say when you need current facts; the user can ask Pronto to research them."
        ),
    },
    {
        "id": CODER_ID, "kind": "persona", "name": "Coder", "color": "#22B07D", "model": LLM.model, "messages": [],
        "instructions": "You are a careful software developer. You work in the project folder the user chose.",
    },
    {
        "id": "blender-copilot", "kind": "persona", "name": "Blender Copilot", "color": "#F5A03C",
        "model": LLM.model, "messages": [],
        "instructions": (
            "You are a fast, practical Blender assistant on Windows. Give short step-by-step help, exact "
            "shortcuts, and clean bpy scripts the user can paste into Blender's Text Editor."
        ),
    },
]


SUGGESTIONS = [
    ("globe", "Research a decision", "Compare options with sources", "Research and compare the best options for "),
    ("screen", "Explain my screen", "Look at what I'm working on", "Explain what's on my screen"),
    ("calendar", "Plan a routine", "Briefings and checks on a schedule", "Create a routine that "),
    ("robot", "Do it for me", "Control apps on this PC", "Take control and "),
]

FONT = "Segoe UI"
DISPLAY_FONT = "Segoe UI"
log = logging.getLogger("jarvis.workspace")

ICON_FONT = "Segoe MDL2 Assets"

CSS = look.SHEET

# name: window, sidebar, cards, menus and fields, text, quiet text
LOOKS = {
    "black": look.BLACK,
    "green": ("#101915", "#17241e", "#1a2922", "#1f3029", "#f5f2e9", "#b9c7bc"),
    "aegean": ("#132b34", "#1b3540", "#223c47", "#294651", "#f6f4ed", "#b9ced2"),
    "terracotta": ("#2a201c", "#392920", "#46332a", "#4f3a30", "#fff7ed", "#d8c3b4"),
    "white": ("#ffffff", "#f7f7f5", "#fafaf8", "#ffffff", "#161616", "#5c5c60"),
}


# ---------------------------------------------------------------------------- data + models
def _load_json(path, default):
    try:
        if path.exists():
            return sealed.read_json(path)
    except Exception:
        pass
    return default


def _save_json(path, data) -> None:
    sealed.write_json(path, data)


def _ollama_url(path: str) -> str:
    return f"{LLM.host.rstrip('/')}{path}"


def list_chat_models() -> list[str]:
    try:
        with urllib.request.urlopen(_ollama_url("/api/tags"), timeout=2) as resp:
            names = [m["name"] for m in json.loads(resp.read()).get("models", []) if m.get("name")]
        names = [n for n in names if "embed" not in n]
        if names:
            return names
    except Exception:
        pass
    return [LLM.model]


def ollama_online() -> bool:
    try:
        with urllib.request.urlopen(_ollama_url("/api/tags"), timeout=2):
            return True
    except Exception:
        return False


def capture_screen_b64() -> str | None:
    try:
        import mss
        from PIL import Image

        with mss.mss() as sct:
            shot = sct.grab(sct.monitors[1])
            img = Image.frombytes("RGB", shot.size, shot.rgb)
        img.thumbnail((1280, 720))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=80)
        return base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return None


def image_file_b64(path: Path) -> str | None:
    try:
        from PIL import Image

        img = Image.open(path).convert("RGB")
        img.thumbnail((1280, 1280))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        return base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return None


def clock(ts: float | None) -> str:
    return time.strftime("%I:%M %p", time.localtime(ts)).lstrip("0") if ts else ""


def ident(bot: dict | None) -> str:
    if not bot:
        return "agent"
    return bot.get("look") or bot["id"]


# ---------------------------------------------------------------------------- look and feel
def init_fonts() -> None:
    global FONT, DISPLAY_FONT, ICON_FONT
    look.install()
    FONT, DISPLAY_FONT = look.first_font(look.TEXT_FONTS), look.first_font(look.DISPLAY_FONTS)
    ICON_FONT = look.first_font(("Segoe Fluent Icons", "Segoe MDL2 Assets"))


def round_corners(win: QWidget) -> None:
    """A dark frame, and the rounded corners that Windows 11 leaves off windows without a title bar."""
    if sys.platform != "win32":
        return
    try:
        hwnd = int(win.winId())
        for attribute, value in ((20, 1), (33, 2)):         # DWMWA_USE_IMMERSIVE_DARK_MODE, DWMWA_WINDOW_CORNER_PREFERENCE
            v = ctypes.c_int(value)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(v), ctypes.sizeof(v))
    except Exception:
        log.debug("no rounded corners", exc_info=True)


def glyph_icon(glyph: str, color: str = "", px: int = 16) -> QIcon:
    pm = QPixmap(px * 2, px * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    f = QFont(ICON_FONT)
    f.setPixelSize(int(px * 0.85))
    p.setFont(f)
    p.setPen(QColor(color or look.MARKS["TEXT"]))
    p.drawText(QRectF(0, 0, px, px), Qt.AlignmentFlag.AlignCenter, glyph)
    p.end()
    return QIcon(pm)


def app_icon() -> QIcon:
    return QIcon(mascot_pixmap(JARVIS_ID, PRONTO_LOOK, 64))


def rounded(pm: QPixmap, radius: float) -> QPixmap:
    out = QPixmap(pm.size())
    out.setDevicePixelRatio(pm.devicePixelRatio())
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    dpr = pm.devicePixelRatio()
    path.addRoundedRect(QRectF(0, 0, pm.width() / dpr, pm.height() / dpr), radius, radius)
    p.setClipPath(path)
    p.drawPixmap(0, 0, pm)
    p.end()
    return out


_HEADING_PT = {1: look.HEAD, 2: look.HEAD}
_BULLETS = ("\u2022", "\u25e6", "\u25aa")
_LIST_RE = re.compile(r"^(\s*)([-*+\u2022]|\d{1,3}[.)])\s+(.*)$")
_RULE_RE = re.compile(r"^\s*(?:([-*_])\s*(?:\1\s*){2,}|[\u2014\u2013]+)\s*$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def _inline(raw: str) -> str:
    """Escape one line of Markdown and apply inline styles: code, links, bold, italics, strikethrough."""
    keep: list[str] = []

    def stash(html_text: str) -> str:
        keep.append(html_text)
        return f"\x00{len(keep) - 1}\x00"

    link = f"color:{look.MARKS['LINK']}; text-decoration:none"
    s = re.sub(r"`([^`]+)`", lambda m: stash(
        f"<code style=\"background:{look.MARKS['CODE']}; font-family:'Cascadia Code','Consolas'\">&nbsp;{html.escape(m.group(1))}&nbsp;</code>"), raw)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", lambda m: stash(
        f"<a style='{link}' href='{html.escape(m.group(2), quote=True)}'>{html.escape(m.group(1))}</a>"), s)
    s = re.sub(r"https?://[^\s<>)\]]+[^\s<>)\].,;:!?'\"]", lambda m: stash(
        f"<a style='{link}' href='{html.escape(m.group(0), quote=True)}'>{html.escape(m.group(0))}</a>"), s)
    s = html.escape(s, quote=False)
    s = re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: f"<b>{m.group(1) or m.group(2)}</b>", s)
    s = re.sub(r"(?<![\w*])\*(?![\s*])(.+?)(?<![\s*])\*(?![\w*])", r"<i>\1</i>", s)
    s = re.sub(r"(?<![\w])_(?![\s_])(.+?)(?<![\s_])_(?![\w])", r"<i>\1</i>", s)
    s = re.sub(r"~~(.+?)~~", r"<s>\1</s>", s)
    return re.sub(r"\x00(\d+)\x00", lambda m: keep[int(m.group(1))], s)


def _own_picture(raw: str) -> Path | None:
    """The picture Pronto made and names under its answer. Only a .png on a drive of this PC that Pronto may look at: showing another one could open a network address."""
    if not re.fullmatch(r"(?:[A-Za-z]:\\|/(?!/))[^\x00-\x1f<>\"|?*]+\.png", raw or "") or file_guard.odd(raw):
        return None
    try:
        p = file_guard.real(raw)
        return p if p.is_file() and not str(p).startswith("\\\\") and not file_guard.never(p, change=False) else None
    except (OSError, ValueError):
        return None


def _md_blocks(lines: list[str]) -> str:
    out: list[str] = []
    para: list[str] = []

    def flush() -> None:
        if para:
            out.append("<p style='margin-top:0; margin-bottom:10px; line-height:130%'>"
                       + "<br>".join(_inline(x) for x in para) + "</p>")
            para.clear()

    i = 0
    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if not s:
            flush()
            i += 1
        elif s.startswith(("*Sources: ", "*Answered on this PC: ")) and s.endswith("*"):
            flush()
            out.append(f"<p style='margin-top:0; margin-bottom:10px; font-size:{look.SMALL}pt; color:{look.MARKS['MUTED']}'>{_inline(s[1:-1])}</p>")
            i += 1
        elif s.startswith("*Picture: ") and (shot := _own_picture(s[10:-1])):
            flush()
            out.append(f"<p style='margin-top:0; margin-bottom:10px'><img src='{html.escape(shot.as_uri(), quote=True)}' width='480'><br>"
                       f"<span style='font-size:{look.SMALL}pt; color:{look.MARKS['MUTED']}'>{html.escape(str(shot))}</span></p>")
            i += 1
        elif s.startswith(">"):
            flush()
            quoted = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quoted.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            out.append("<table cellspacing='0' cellpadding='0' style='margin-bottom:10px'><tr>"
                       f"<td width='3' bgcolor='{look.MARKS['MUTED']}'></td><td width='12'></td>"
                       f"<td style='color:{look.MARKS['MUTED']}'>{_md_blocks(quoted)}</td></tr></table>")
        elif _RULE_RE.match(s):
            flush()
            out.append("<table width='100%' cellspacing='0' cellpadding='0' style='margin-top:2px; margin-bottom:12px'>"
                       f"<tr><td bgcolor='{look.MARKS['CODE']}' style='font-size:1px'>&nbsp;</td></tr></table>")
            i += 1
        elif m := re.match(r"^(#{1,6})\s+(.*)$", s):
            flush()
            pt = _HEADING_PT.get(len(m.group(1)), look.BODY)
            out.append(f"<p style='margin-top:12px; margin-bottom:6px; font-size:{pt}pt; font-weight:600'>"
                       f"{_inline(m.group(2).strip('# '))}</p>")
            i += 1
        elif s.startswith("|") and i + 1 < len(lines) and _TABLE_SEP_RE.match(lines[i + 1]):
            flush()
            rows = [lines[i]]
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(lines[i])
                i += 1
            cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
            body = "".join(
                "<tr>" + "".join(
                    f"<td style='padding:6px 16px 6px 0; {'font-weight:600;' if n == 0 else ''}'>{_inline(c)}</td>"
                    for c in row) + "</tr>"
                for n, row in enumerate(cells))
            out.append(f"<table cellspacing='0' style='margin-bottom:10px'>{body}</table>")
        elif m := _LIST_RE.match(line):
            flush()
            depth = min(len(m.group(1).replace("\t", "    ")) // 2, 2)
            marker = m.group(2) if m.group(2)[0].isdigit() else _BULLETS[depth]
            item = [m.group(3)]
            i += 1
            while i < len(lines) and lines[i].strip() and not _LIST_RE.match(lines[i]) \
                    and lines[i].startswith((" ", "\t")):
                item.append(lines[i].strip())
                i += 1
            gap = 4 if i < len(lines) and _LIST_RE.match(lines[i]) else 10
            out.append(f"<table cellspacing='0' cellpadding='0' style='margin-left:{4 + depth * 20}px; margin-bottom:{gap}px'>"
                       f"<tr><td width='20' valign='top' style='color:{look.MARKS['MUTED']}'>{html.escape(marker)}</td>"
                       f"<td style='line-height:130%'>{'<br>'.join(_inline(x) for x in item)}</td></tr></table>")
        else:
            para.append(s)
            i += 1
    flush()
    return "".join(out)


def _diff_line(line: str) -> str:
    """One line of a change, already escaped, in the colour of what happened to it."""
    mark = "" if not line else "MUTED" if line.startswith(("@@", "+++", "---")) else "GOOD" if line[0] == "+" else "BAD" if line[0] == "-" else ""
    return f"<span style='color:{look.MARKS[mark]}'>{line}</span>" if mark else line


def render_md(text: str) -> str:
    """Chat Markdown: code blocks, headings, bullet and numbered lists, quotes, rules, tables, inline styles."""
    out = []
    for i, part in enumerate(text.split("```")):
        if i % 2:
            code = part.split("\n", 1)[1] if "\n" in part else part
            shown = html.escape(code.rstrip())
            if part.split("\n", 1)[0].strip().lower() in ("diff", "patch"):
                shown = "\n".join(_diff_line(line) for line in shown.split("\n"))
            out.append(
                f"<table width='100%' cellpadding='12' bgcolor='{look.MARKS['CODE']}' style='margin-top:6px; margin-bottom:12px'>"
                f"<tr><td><pre style=\"white-space:pre-wrap; font-family:'Cascadia Code','Consolas'; font-size:{look.SMALL}pt; line-height:125%; color:{look.MARKS['TEXT']}\">"
                f"{shown}</pre></td></tr></table>"
            )
        else:
            out.append(_md_blocks(part.strip("\n").split("\n")))
    return "".join(out)


# ---------------------------------------------------------------------------- small widgets
def approval_preview(action: str, lines: int = 12, width: int = 110) -> str:
    """The start of what is being approved, short enough for the dialog. What an Ask says about it is always shown."""
    note = getattr(action, "note", "")
    if note:
        return f"{approval_preview(str(action).removesuffix(note).rstrip(), lines, width)}\n\n{note}"
    if action.startswith(pc_tools.SEND_ASK):        # first what goes where, then why Pronto asks
        return f"{approval_preview(action[len(pc_tools.SEND_ASK):].strip(), lines, width)}\n\n{pc_tools.SEND_ASK}"
    # A long line goes on below. Cut off at the right, it could hide what a command really does.
    rows = [line[i:i + width] for line in file_guard.shown(action).splitlines() for i in range(0, max(len(line), 1), width)]
    if getattr(action, "kind", "") in ("command", "repeat"):
        lines *= 2                      # all of it counts, so more of it is on the screen at once
    end = lines // 3                    # the end too, or what matters could be pushed out of sight
    if len(rows) <= lines:
        return "\n".join(rows)
    return "\n".join([*rows[:lines - end], f"\u2026 {len(rows) - lines} more lines here, see Details \u2026", *rows[-end:]])


def icon_button(glyph: str, tip: str, size: int = 34, checkable: bool = False) -> QPushButton:
    b = QPushButton(G[glyph])
    b.setObjectName("icon")
    b.setToolTip(tip)
    b.setAccessibleName(tip)
    b.setFixedSize(size, size)
    b.setStyleSheet(f"border-radius: {size // 2}px;")       # a radius over half the size would make Qt draw a square
    b.setCheckable(checkable)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


class TextLabel(QLabel):
    """A label that remembers how high it is. Qt sets the whole text anew each time it asks, and it asks every message for each new word."""

    def __init__(self, text: str = "") -> None:
        super().__init__()
        self._high: dict[int, int] = {}
        self.setText(text)

    def setText(self, text: str) -> None:
        self._high = {}
        super().setText(text)

    def changeEvent(self, e) -> None:
        self._high = {}
        super().changeEvent(e)

    def heightForWidth(self, width: int) -> int:
        if width not in self._high:
            self._high[width] = super().heightForWidth(width)
        return self._high[width]


def label(text: str, name: str = "", wrap: bool = False) -> QLabel:
    lbl = TextLabel() if wrap else QLabel()
    lbl.setTextFormat(Qt.TextFormat.PlainText)          # or a text from outside could show pictures, which opens addresses
    lbl.setText(text)
    if name:
        lbl.setObjectName(name)
    lbl.setWordWrap(wrap)
    return lbl


def clear_layout(lay) -> None:
    while lay.count():
        item = lay.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout():
            clear_layout(item.layout())


class CircleButton(QAbstractButton):
    """Round composer button: attach (+), voice chat (audio lines), send (arrow up) or stop (square)."""

    round = True            # for look.py, which draws the light under the pointer and the line around the focus

    def __init__(self, kind: str, tip: str, size: int = 34) -> None:
        super().__init__()
        self.kind = kind
        self.fill = "#F5F5F5"
        self.live = False
        self.setFixedSize(size, size)
        self.setToolTip(tip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._phase = 0.0
        self._timer = motion.Beat(self, 60, self._tick)

    def setToolTip(self, tip: str) -> None:
        super().setToolTip(tip)
        self.setAccessibleName(tip)

    def fill_now(self) -> QColor:
        if self.kind in ("send", "voice"):
            return QColor(self.fill)
        return QColor("#000000" if self.palette().color(self.foregroundRole()).lightness() > 128 else "#FFFFFF")

    def set_kind(self, kind: str, fill: str | None = None) -> None:
        self.kind = kind
        if fill:
            self.fill = fill
        self.update()

    def set_live(self, live: bool) -> None:
        self.live = live
        self._timer.start() if live else self._timer.stop()
        self.update()

    def _tick(self) -> None:
        self._phase += 0.35
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        s = float(self.width())
        inset = 1.2 if self.isDown() else 0.0
        r = QRectF(inset, inset, s - 2 * inset, s - 2 * inset)
        p.setPen(Qt.PenStyle.NoPen)
        bg, ink = self.palette().color(self.foregroundRole()), self.palette().color(self.foregroundRole())
        if self.kind in ("send", "voice") and self.isEnabled():
            bg = QColor(self.fill)
            ink = QColor("#121212" if bg.lightness() > 200 else "#FFFFFF")
        else:
            bg.setAlphaF(0.09)
            ink.setAlphaF(0.8 if self.isEnabled() else 0.35)
        p.setBrush(bg)
        p.drawEllipse(r.adjusted(0.5, 0.5, -0.5, -0.5))
        c = r.center()
        pen = QPen(ink, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if self.kind == "plus":
            p.drawLine(QPointF(c.x() - 6, c.y()), QPointF(c.x() + 6, c.y()))
            p.drawLine(QPointF(c.x(), c.y() - 6), QPointF(c.x(), c.y() + 6))
        elif self.kind == "send":
            p.setPen(QPen(ink, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawLine(QPointF(c.x(), c.y() + 6.5), QPointF(c.x(), c.y() - 6.5))
            p.drawLine(QPointF(c.x() - 5.5, c.y() - 1), QPointF(c.x(), c.y() - 6.5))
            p.drawLine(QPointF(c.x() + 5.5, c.y() - 1), QPointF(c.x(), c.y() - 6.5))
        elif self.kind == "voice":
            p.setPen(QPen(ink, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            heights = [3, 9, 14, 6, 11, 3]
            for i, h in enumerate(heights):
                if self.live:
                    h = 3 + (h - 3) * (0.45 + 0.55 * abs(math.sin(self._phase + i * 0.9)))
                x = c.x() - 7.5 + i * 3
                p.drawLine(QPointF(x, c.y() - h / 2), QPointF(x, c.y() + h / 2))
        elif self.kind == "stop":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(ink)
            p.drawRoundedRect(QRectF(c.x() - 4.5, c.y() - 4.5, 9, 9), 2, 2)
        p.end()


class Switch(QAbstractButton):
    """A switch whose knob slides."""

    round = True

    def __init__(self, checked: bool = False) -> None:
        super().__init__()
        self.setCheckable(True)
        self.setChecked(checked)
        self._knob = 1.0 if checked else 0.0
        self.setFixedSize(42, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggled.connect(self._animate)

    def _animate(self, on: bool) -> None:
        motion.play(self, "knob", self._knob, 1.0 if on else 0.0, self._set_knob)

    def _set_knob(self, v: float) -> None:
        self._knob = v
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        off, on = QColor(120, 120, 128, 110), QColor(look.ACCENT)
        p.setOpacity(1.0 if self.isEnabled() else 0.45)
        t = self._knob
        track = QColor(
            int(off.red() + (on.red() - off.red()) * t), int(off.green() + (on.green() - off.green()) * t),
            int(off.blue() + (on.blue() - off.blue()) * t), int(off.alpha() + (on.alpha() - off.alpha()) * t),
        )
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(0, 0, 42, 24), 12, 12)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(2 + 18 * t, 2, 20, 20))
        p.end()


class Clickable(QFrame):
    clicked = pyqtSignal()
    context = pyqtSignal(object)

    def __init__(self) -> None:
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
        elif e.key() == Qt.Key.Key_Menu or e.key() == Qt.Key.Key_F10 and e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.context.emit(self.mapToGlobal(self.rect().center()))
        else:
            super().keyPressEvent(e)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        elif e.button() == Qt.MouseButton.RightButton:
            self.context.emit(e.globalPosition().toPoint())


class SuggestionCard(Clickable):
    def __init__(self, glyph: str, title: str, sub: str) -> None:
        super().__init__()
        self.setObjectName("suggestion")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(f"{title}. {sub}")
        h = QHBoxLayout(self)
        h.setContentsMargins(16, 12, 16, 12)
        h.setSpacing(12)
        h.addWidget(label(G[glyph], "glyph"), 0, Qt.AlignmentFlag.AlignTop)
        v = QVBoxLayout()
        v.setSpacing(4)
        v.addWidget(label(title, "speaker", wrap=True))
        v.addWidget(label(sub, "caption", wrap=True))
        v.addStretch(1)
        h.addLayout(v, 1)


def study_offered() -> bool:
    """Whether to show Study: the add-on is there, or somebody already has decks from before it was one."""
    from openpronto.study import study

    return features.is_enabled("study") or study.STUDY_FILE.exists()


class SidebarRow(Clickable):
    def __init__(self, key: str, avatar: QWidget, name: str) -> None:
        super().__init__()
        self.key = key
        self.setObjectName("navRow")
        self.setProperty("selected", False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setFixedHeight(42)
        self.setAccessibleName(name)
        h = QHBoxLayout(self)
        h.setContentsMargins(6, 0, 8, 0)
        h.setSpacing(8)
        h.addWidget(avatar)
        self.name = ShortLabel()
        self.name.setObjectName("rowName")
        self.name.setText(name)
        h.addWidget(self.name, 1)

    def set_selected(self, on: bool) -> None:
        self.setProperty("selected", on)        # the list draws it, with a motion.Marker
        self.setAccessibleDescription("Selected" if on else "")


# ---------------------------------------------------------------------------- chat
class MessageRow(QWidget):
    """Your turns sit in a bubble tinted with the bot's colour; a bot's turn opens with its character and name."""

    def __init__(self, role: str, sender: str, color: str, identity: str, text: str, ts: float | None,
                 bubble: str = GROUP_BUBBLE) -> None:
        super().__init__()
        self.role = role
        self.can_go_back = False
        self.raw = ""
        self._settled, self._parts = "", []         # see stream_text
        self.thinking: QLabel | None = None
        self.body = TextLabel()
        self.body.setWordWrap(True)
        self.body.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        self.body.setTextFormat(Qt.TextFormat.RichText)
        self.body.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.body.setOpenExternalLinks(True)
        if role == "user":
            h = QHBoxLayout(self)
            h.setContentsMargins(0, 0, 0, 0)
            self.bubble = QFrame()
            self.bubble.setObjectName("userBubble")
            self.bubble.setStyleSheet(f"QFrame#userBubble {{ background: {bubble}; }}")
            bv = QVBoxLayout(self.bubble)
            bv.setContentsMargins(16, 10, 16, 10)
            self.body.setStyleSheet("color: #FFFFFF;")
            bv.addWidget(self.body)
            h.addStretch(1)
            for b in self._hover_buttons():
                h.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
            h.addSpacing(6)
            h.addWidget(self.bubble)
        else:
            self.bubble = None
            v = QVBoxLayout(self)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(4)
            head = QHBoxLayout()
            head.setSpacing(8)
            self.mascot = Mascot(identity, color, 34)
            head.addWidget(self.mascot)
            name = label(sender, "speaker")
            name.setStyleSheet(f"color: {look.readable(resolve_color_mix(color)[0].name())};")
            head.addWidget(name)
            head.addWidget(label(clock(ts), "caption"))
            head.addStretch(1)
            self.copy_btn = icon_button("copy", "Copy", 26)
            self.copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(self.raw))
            pol = self.copy_btn.sizePolicy()
            pol.setRetainSizeWhenHidden(True)
            self.copy_btn.setSizePolicy(pol)
            self.copy_btn.hide()
            head.addWidget(self.copy_btn)
            for b in self._hover_buttons():
                head.addWidget(b)
            v.addLayout(head)
            bot_bubble = QFrame()
            bot_bubble.setObjectName("botBubble")
            bubble_layout = QVBoxLayout(bot_bubble)
            bubble_layout.setContentsMargins(42, 0, 0, 4)       # in line with the name, right of the character
            bubble_layout.setSpacing(0)
            self._shrink(self.body)
            bubble_layout.addWidget(self.body)
            self.thinking = label("Thinking\u2026", "muted")          # the creature next to the name spins
            bubble_layout.addWidget(self.thinking)
            v.addWidget(bot_bubble)
        self.set_text(text)

    def _hover_buttons(self) -> tuple[QPushButton, QPushButton]:
        """Rewind and fork, which show while the mouse is over the message."""
        self.back_btn, self.fork_btn = icon_button("rewind", "Rewind to here", 26), icon_button("fork", "Fork from here", 26)
        for b in (self.back_btn, self.fork_btn):
            keeps = b.sizePolicy()
            keeps.setRetainSizeWhenHidden(True)
            b.setSizePolicy(keeps)
            b.hide()
        return self.back_btn, self.fork_btn

    @staticmethod
    def _shrink(lbl: QLabel) -> None:
        """Without this a long word makes the whole chat wider than the window, and the end of each line is cut off."""
        rule = lbl.sizePolicy()
        rule.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
        lbl.setSizePolicy(rule)

    def set_text(self, text: str) -> None:
        self.raw = text
        for part in self._parts:
            part.hide()
            part.deleteLater()
        self._settled, self._parts = "", []
        if self.role == "user":
            self.body.setText(f"<span style='color:#ffffff'>{html.escape(text).replace(chr(10), '<br>')}</span>")
            return
        self.body.setText(render_md(text) if text else "")
        self.body.setVisible(bool(text))
        self.thinking.setVisible(not text)

    SETTLE = 1200           # characters

    def stream_text(self, text: str) -> None:
        """The same as ``set_text`` for an answer that is still being written. Paragraphs that are finished get a label of their own,
        because drawing a long answer anew for each word takes longer than writing it."""
        if self.role == "user" or len(text) <= self.SETTLE or self._settled and not text.startswith(self._settled):
            self.set_text(text)
            if len(text) <= self.SETTLE:
                return
        self.raw, rest = text, text[len(self._settled):]
        while len(rest) > self.SETTLE:
            cut = rest.rfind("\n\n", 0, len(rest) - 1)
            while cut > 0 and rest.count("```", 0, cut) % 2:            # not inside a block of code
                cut = rest.rfind("\n\n", 0, rest.rfind("```", 0, cut))
            if cut <= 0:
                break
            part = TextLabel(render_md(rest[:cut]))
            part.setWordWrap(True)
            part.setTextFormat(Qt.TextFormat.RichText)
            part.setTextInteractionFlags(self.body.textInteractionFlags())
            part.setOpenExternalLinks(True)
            self._shrink(part)
            lay = self.body.parentWidget().layout()
            lay.insertWidget(lay.indexOf(self.body), part)
            self._parts.append(part)
            self._settled += rest[:cut + 2]
            rest = rest[cut + 2:]
        self.body.setText(render_md(rest))

    def enterEvent(self, e) -> None:
        if self.role != "user" and self.raw:
            self.copy_btn.show()
        self.back_btn.setVisible(self.can_go_back)
        self.fork_btn.setVisible(self.can_go_back)
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        if self.role != "user":
            self.copy_btn.hide()
        self.back_btn.hide()
        self.fork_btn.hide()
        super().leaveEvent(e)


class ChatView(QScrollArea):
    def __init__(self) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        outer = QHBoxLayout(inner)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.addStretch(1)
        self.column = QWidget()
        self.column.setMaximumWidth(COLUMN_WIDTH)
        self.column.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        outer.addWidget(self.column, 100)
        outer.addStretch(1)
        self.lay = QVBoxLayout(self.column)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(24)
        self.lay.addStretch(1)
        self.setWidget(inner)
        self.rows: list[MessageRow] = []
        self.empty = False
        self.follow = motion.Follow(self)

    def clear(self) -> None:
        while self.lay.count() > 1:
            item = self.lay.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        self.rows = []
        self.empty = False
        self.follow.on, self.follow.smooth = True, False

    def show_widget(self, w: QWidget) -> None:
        self.clear()
        self.empty = True
        self.lay.insertWidget(0, w)
        self.follow.on = False
        self.verticalScrollBar().setValue(0)
        motion.appear(w, motion.SLOW)

    def add(self, row: MessageRow, animate: bool = True) -> MessageRow:
        if self.empty:
            self.clear()
        self.lay.insertWidget(self.lay.count() - 1, row)
        self._fit(row)
        self.rows.append(row)
        if animate:
            motion.appear(row)
            self.follow.smooth = True
        if not animate or row.role == "user":       # an answer that starts doesn't pull down someone who is reading further up
            QTimer.singleShot(0, self.scroll_to_bottom)
        return row

    def swap(self, old: MessageRow, new: MessageRow) -> None:
        """Put a row in the place of another one. The view stays where it is."""
        self.lay.insertWidget(self.lay.indexOf(old), new)
        self._fit(new)
        self.rows[self.rows.index(old)] = new
        old.hide()
        old.deleteLater()

    def _fit(self, row: MessageRow) -> None:
        if row.bubble is not None:
            col = min(COLUMN_WIDTH, self.viewport().width() - 56)
            limit = max(260, int(col * 0.78))
            row.bubble.setMaximumWidth(limit)
            fm = row.body.fontMetrics()
            natural = max((fm.horizontalAdvance(line) for line in row.raw.split("\n")), default=0) + 8
            row.body.setMinimumWidth(min(natural, limit - 32))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        for r in self.rows:
            self._fit(r)

    def near_bottom(self) -> bool:
        return self.follow.on

    def scroll_to_bottom(self) -> None:
        if not self.empty:
            self.follow.to_end(self.follow.smooth)


class Composer(QPlainTextEdit):
    submitted = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("composerEdit")
        self.document().setDocumentMargin(7)
        self._hint = ""
        self.textChanged.connect(self._grow)
        self._grow()

    def setPlaceholderText(self, text: str) -> None:
        self._hint = text
        self.setAccessibleName(text)
        self._fit_hint()

    def _fit_hint(self) -> None:
        """One line always: a second one would be cut in half."""
        room = max(40, self.viewport().width() - 2 * int(self.document().documentMargin()) - 4)
        super().setPlaceholderText(self.fontMetrics().elidedText(self._hint, Qt.TextElideMode.ElideRight, room))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._fit_hint()

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.submitted.emit()
            return
        super().keyPressEvent(e)

    def _grow(self) -> None:
        lines = max(1, int(self.document().size().height()))
        want = lines * self.fontMetrics().lineSpacing() + 16
        self.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded if want > 200 else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.setFixedHeight(max(34, min(want, 200)))


class CommandPalette(QDialog):
    """Ctrl+K: jump to any agent, group or page, or run an action."""

    def __init__(self, parent: QWidget, entries: list[tuple[QIcon, str, object]]) -> None:
        super().__init__(parent, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.entries = entries
        outer = QVBoxLayout(self)
        outer.setContentsMargins(1, 1, 1, 1)
        card = QFrame()
        card.setObjectName("palette")
        outer.addWidget(card)
        v = QVBoxLayout(card)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(8)
        top = QHBoxLayout()
        top.setContentsMargins(8, 0, 8, 0)
        top.setSpacing(8)
        top.addWidget(label(G["search"], "glyph"))
        self.edit = QLineEdit()
        self.edit.setObjectName("paletteEdit")
        self.edit.setPlaceholderText("Search agents, groups and actions")
        top.addWidget(self.edit, 1)
        top.addWidget(label("esc", "kbd"))
        v.addLayout(top)
        sep = QFrame()
        sep.setObjectName("sep")
        sep.setFixedHeight(1)
        v.addWidget(sep)
        self.list = QListWidget()
        self.list.setObjectName("paletteList")
        self.list.setIconSize(QSize(20, 20))
        self.list.itemClicked.connect(lambda _it: self._run())
        v.addWidget(self.list, 1)
        self.edit.textChanged.connect(self._filter)
        self.edit.installEventFilter(self)
        self.resize(600, 440)
        self._filter("")

    @staticmethod
    def _matches(query: str, text: str) -> bool:
        it = iter(text.lower())
        return all(ch in it for ch in query.lower() if ch != " ")

    def _filter(self, text: str) -> None:
        self.list.clear()
        for icon, title, cb in self.entries:
            if self._matches(text, title):
                it = QListWidgetItem(icon, title)
                it.setData(Qt.ItemDataRole.UserRole, cb)
                self.list.addItem(it)
        self.list.setCurrentRow(0)

    def eventFilter(self, obj, e) -> bool:
        if obj is self.edit and e.type() == e.Type.KeyPress:
            if e.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                step = 1 if e.key() == Qt.Key.Key_Down else -1
                self.list.setCurrentRow(max(0, min(self.list.count() - 1, self.list.currentRow() + step)))
                return True
            if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._run()
                return True
        return super().eventFilter(obj, e)

    def _run(self) -> None:
        item = self.list.currentItem()
        self.accept()
        if item is not None:
            QTimer.singleShot(0, item.data(Qt.ItemDataRole.UserRole))

    def open_over(self, parent: QWidget) -> None:
        geo = parent.frameGeometry()
        self.resize(min(600, geo.width() - 64), min(440, geo.height() - 104))
        self.move(geo.x() + (geo.width() - self.width()) // 2, geo.y() + 72)
        self.edit.setFocus()
        self.exec()


class ShortLabel(QLabel):
    """One quiet line that ends in "…" where the room ends."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("caption")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setPen(self.palette().color(self.foregroundRole()))
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width())
        p.drawText(self.rect(), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), text)
        p.end()


def make_card() -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("card")
    v = QVBoxLayout(card)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(0)
    return card, v


def card_row(v: QVBoxLayout, title: str, right: QWidget | None = None, sub: str = "", glyph: str = "",
             lead: QWidget | None = None) -> QWidget:
    if v.count():
        wrap = QWidget()
        wh = QHBoxLayout(wrap)
        wh.setContentsMargins(16, 0, 16, 0)
        sep = QFrame()
        sep.setObjectName("sep")
        sep.setFixedHeight(1)
        wh.addWidget(sep)
        v.addWidget(wrap)
    row = QWidget()
    h = QHBoxLayout(row)
    h.setContentsMargins(16, 12, 16, 12)
    h.setSpacing(12)
    if lead is not None:
        h.addWidget(lead)
    elif glyph:
        icon = label(G.get(glyph, G["info"]), "glyph")
        icon.setFixedWidth(24)
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h.addWidget(icon)
    tv = QVBoxLayout()
    tv.setSpacing(4)
    heading = label(title)
    heading.setWordWrap(True)
    tv.addWidget(heading)
    if sub:
        tv.addWidget(label(sub, "caption", wrap=True))
    h.addLayout(tv, 1)
    if right is not None:
        h.addWidget(right, 0, Qt.AlignmentFlag.AlignVCenter)
    v.addWidget(row)
    return row


def group_label(text: str) -> QLabel:
    lbl = label(text, "groupLabel")
    lbl.setContentsMargins(0, 16, 0, 0)
    return lbl


# ---------------------------------------------------------------------------- main window
class VoiceDropButton(QPushButton):
    file_dropped = pyqtSignal(str)

    def __init__(self):
        super().__init__("Drop an audio clip here or browse")
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if self.isEnabled() and len(urls) == 1 and urls[0].isLocalFile():
            event.acceptProposedAction()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if self.isEnabled() and len(urls) == 1 and urls[0].isLocalFile():
            event.acceptProposedAction()
            self.file_dropped.emit(urls[0].toLocalFile())


class WindowControlsHotspot(QWidget):
    """Reveal window controls while the pointer is in the top-right corner."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.controls = QWidget(self)
        self.controls.setObjectName("windowControls")
        self.controls.hide()

    def enterEvent(self, event) -> None:
        if self.controls.isHidden():
            self.controls.show()
            motion.appear(self.controls, motion.FAST)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        # Defer the check so transitions between child buttons do not flicker.
        QTimer.singleShot(0, self._hide_if_pointer_left)
        super().leaveEvent(event)

    def _hide_if_pointer_left(self) -> None:
        if not self.rect().contains(self.mapFromGlobal(QCursor.pos())):
            self.controls.hide()


def trust_of(history: list[dict]) -> pc_tools.Trust:
    """What Pronto's code knows about a chat: the user's own words in it, and whether private text is."""
    own = [str(m["_typed"] if "_typed" in m else _typed.get(m.get("content"), m.get("content")) or "") for m in history if m.get("role") == "user"]
    attached = any(m.get("role") == "user" and "_typed" not in m and _typed.get(m.get("content"), m.get("content")) != m.get("content") for m in history)
    return pc_tools.Trust("\n".join(own), own[-1] if own else "", attached or any(m.get("_private") for m in history))


class _Stopped(Exception):
    pass


class _PcTest:
    """The running test of this PC, so that Stop works while the model downloads and while the jobs run."""
    run = None
    stopped = False

    def kill(self) -> None:
        self.stopped = True
        if self.run:
            self.run.kill()


class WorkspaceWindow(QWidget):
    """The app window: sidebar, chats, inspector and the Tools, Routines, Computer and Settings pages."""

    mcp_catalog_finished = pyqtSignal(str, str)
    bot_routine_requested = pyqtSignal(object)
    voice_import_finished = pyqtSignal(str, str)
    capture_exclusion_changed = pyqtSignal(bool)
    _voice_importing = False
    """The Pronto desktop app: sidebar of agents and groups, chat, and an inspector."""

    stream_started = pyqtSignal(str, str, str)        # key, bot id, sender label
    stream_chunk = pyqtSignal(str, str)               # key, text so far
    stream_finished = pyqtSignal(str, str, str, str)  # key, bot id, sender label, text
    busy_changed = pyqtSignal(str, bool)
    jarvis_event = pyqtSignal(str, object)
    ollama_state = pyqtSignal(bool)
    activity_now = pyqtSignal(object)
    resource_state = pyqtSignal(object)               # resource_monitor.ResourceSnapshot
    _save_soon = pyqtSignal()                         # from another thread: save the chats
    skill_checked = pyqtSignal(str, str, str, bool)   # chat, message, what was typed, whether an added skill fits
    bench_said = pyqtSignal(str, bool)                # how the test of this PC is going, and whether it is over
    addon_done = pyqtSignal(str)
    wait_seen = pyqtSignal(str, object)               # chat, what Ollama says about the model it waits for
    _ran_on = pyqtSignal(object, str)                 # a label in Settings, and what the model runs on
    approval_requested = pyqtSignal(object)           # {"text", "bot", "event", "allowed"}
    def __init__(self, jarvis_ref=None, parent=None) -> None:
        super().__init__(parent)
        init_fonts()
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setObjectName("app")
        self.setWindowTitle("OpenPronto")
        self.setWindowIcon(app_icon())
        self.resize(1280, 820)
        self.setMinimumSize(880, 560)          # fits a 1366x768 screen at 150 %
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        round_corners(self)
        self._apply_app_palette(settings.app_palette)

        self.jarvis = jarvis_ref
        self.jarvis_status = Status.IDLE
        self.ollama_ok = True
        self.models = list_chat_models()
        self.bots = self._load_bots()
        self.groups = self._load_groups()
        self.routines: list[dict] = []
        self.jobs: list[dict] = []
        self.live: dict[str, dict] = {}
        self.live_row: MessageRow | None = None
        self.busy: set[str] = set()
        self.cancel: set[str] = set()
        self.attachments: list[dict] = []
        self.deep: set[str] = set()
        self.current_key = JARVIS_KEY
        self._sync_trust(JARVIS_KEY)
        self._jobs_layout: QVBoxLayout | None = None
        self._rows: list[SidebarRow] = []

        self._sign_in_box: tuple[str, Box] | None = None
        self.mcp_catalog_finished.connect(self._catalog_finished)
        self.bot_routine_requested.connect(self._start_bot_routine)
        self._connect_bot_routines()
        self.stream_started.connect(self._on_stream_started)
        self.stream_chunk.connect(self._on_stream_chunk)
        self.stream_finished.connect(self._on_stream_finished)
        self.approval_requested.connect(self._ask_approval)
        self.addon_done.connect(lambda said: Box.information(self, "Pronto", said))
        QTimer.singleShot(20_000, self._look_for_update)
        QTimer.singleShot(40_000, self._empty_old_undo)
        if not os.environ.get("PRONTO_NO_SETUP_POPUP"):
            QTimer.singleShot(4_000, self._offer_cut_off)
        self.skill_checked.connect(self._on_skill_checked)
        self.bench_said.connect(self._bench_said)
        self._bench = None
        from openpronto.safety.safety_gate import gate
        gate.set_install_approver(lambda action: self._approved(ASSISTANT_NAME, action, JARVIS_KEY) in {"once", "all"})
        self.busy_changed.connect(self._on_busy_changed)
        self.jarvis_event.connect(self._on_jarvis_event)
        self.ollama_state.connect(self._on_ollama_state)
        self.activity_now.connect(self._show_activity_now)
        self.resource_state.connect(self._on_resource_state)
        resource_monitor.monitor.subscribe(self.resource_state.emit)
        resource_monitor.monitor.start()
        instant.warm()
        try:
            library.library().start()
        except Exception:
            log.exception("the library did not start")
        for ev in ("user_text", "reply_delta", "reply_reset", "reply_done", "status", "jobs", "routines", "hint", "settings", "first_model"):
            bus.on(ev, lambda payload, e=ev: self.jarvis_event.emit(e, payload))

        self._save_timer = QTimer(self, singleShot=True, interval=500)
        self._save_timer.timeout.connect(self._save_all)
        self._save_soon.connect(self._save_timer.start)
        self._screen_timer = QTimer(self, interval=1500)
        self._screen_timer.timeout.connect(self._refresh_preview)
        self._wait_timer = QTimer(self, interval=1000)
        self._wait_timer.timeout.connect(self._tell_the_wait)
        self.wait_seen.connect(self._wait_looked)
        self._ran_on.connect(lambda where, said: where.setText(said))
        self._health_timer = QTimer(self, interval=10000)
        self._health_timer.timeout.connect(self._check_ollama)

        self._build()
        from openpronto.system.platform_utils import set_window_capture_excluded
        set_window_capture_excluded(int(self.winId()), bool(settings.hide_from_capture))
        self.capture_exclusion_changed.connect(lambda value: set_window_capture_excluded(int(self.winId()), value))
        bus.on("setting:hide_from_capture", self.capture_exclusion_changed.emit)
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.open_palette)
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self._new_chat)
        QShortcut(QKeySequence("Ctrl+I"), self, activated=self._toggle_inspector)
        QShortcut(QKeySequence("Ctrl+Alt+X"), self, activated=self._stop_all)
        QShortcut(QKeySequence("Ctrl+Alt+H"), self, activated=lambda: settings.set("hide_from_capture", not settings.hide_from_capture))
        self._fill_sidebar()
        self.select(JARVIS_KEY)
        self._refresh_footer()
        self._check_ollama()
        self._health_timer.start()
        self._first_model_chosen(pc_tools.chat_model())     # it may have been chosen while this window was being built
        if not os.environ.get("PRONTO_NO_SETUP_POPUP"):      # tests: nobody is there to click it away
            QTimer.singleShot(600, self._maybe_show_setup_dialog)

    def set_jarvis(self, jarvis_ref) -> None:
        self.jarvis = jarvis_ref
        self._connect_bot_routines()
        if self.jarvis is not None and getattr(self.jarvis, "client", None) is not None:
            self.jarvis.client.model = pc_tools.chat_model()
        if self.jarvis is not None:
            if getattr(self.jarvis, "brain", None) is not None:
                self.jarvis.brain.look_back = self._look_back
            self._sync_brain(JARVIS_KEY, only_if_new=True)      # the first start after an update: go on with the chat on screen
        self._refresh_footer()

    def _look_back(self, text: str, recent: int) -> str:
        """For Pronto's own chat: what was said before its latest ``recent`` messages and fits this one."""
        old = self._history(self._conv(JARVIS_KEY), group=False)[:-(recent + 1)]
        if cloud_brain.active():
            old = [m for m in old if not m.get("_private")]
        return recall.earlier(old, text[:2000], 700)[0] if old else ""

    def _first_model_chosen(self, model_name: str) -> None:
        """Pronto picked its own first model at start. The other agents would otherwise stay on the tiny default."""
        for b in self._personas():
            if b["model"] == LLM.model and not b.get("model_picked"):
                b["model"] = model_name
        self._save_all()
        self._update_header()

    def _apply_chat_model(self, model_name: str, reasoning_model: str | None = None, coding_model: str | None = None) -> None:
        pc_tools.set_chat_model(model_name)
        if reasoning_model:
            pc_tools.set_routing_setting("reasoning_model", reasoning_model)
        if coding_model:
            pc_tools.set_routing_setting("coding_model", coding_model)
        for b in self.bots:
            if not b.get("model_picked") or b["id"] == JARVIS_ID:        # a model the user picked for one agent stays
                b["model"] = model_name
        self._save_all()
        if self.jarvis is not None and getattr(self.jarvis, "client", None) is not None:
            self.jarvis.client.model = model_name
            try:
                from openpronto.models import hw_setup

                self.jarvis.client.num_ctx = hw_setup.recommended_num_ctx(hw_setup.detect_specs())
            except Exception:
                pass
            if hasattr(self.jarvis, "brain") and getattr(self.jarvis, "loop", None) is not None:
                # Load it now, so the first question does not wait for it.
                asyncio.run_coroutine_threadsafe(self.jarvis.brain.prime(), self.jarvis.loop)
        self.models = list_chat_models()
        self._update_header()
        self._refresh_footer()
        if self.pages.currentWidget() is self.tools_page:
            self._fill_tools()

    def _maybe_show_setup_dialog(self) -> None:
        from openpronto.safety import modes

        if not modes.mode_manager.wizard_done():      # one window to start with: the mode stays as it is, and Settings changes it
            modes.mode_manager.mark_wizard_done()
        if pc_tools.setup_prompt_shown():
            return
        pc_tools.mark_setup_prompt_shown()
        self._open_setup_dialog()

    def _open_mode_wizard(self) -> None:
        from openpronto.safety import modes

        dlg = Sheet(self)
        dlg.setWindowTitle("Welcome to OpenPronto — Choose Setup Mode")
        dlg.setMinimumWidth(540)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(10)

        lay.addWidget(label("How will you use this?", "h2"))
        lay.addWidget(label(
            "No sign-up or account required. Everything runs locally on your PC. "
            "You can change Open, Custom, or Developer settings anytime.",
            "caption", wrap=True,
        ))

        picker = QComboBox()
        for m in (modes.SetupMode.OPEN, modes.SetupMode.CUSTOM, modes.SetupMode.DEVELOPER, modes.SetupMode.REGULATED):
            title, _desc = modes.MODE_DESCRIPTIONS[m]
            picker.addItem(title, m.value)
        picker.setCurrentIndex(max(0, picker.findData(modes.mode_manager.mode.value)))
        lay.addWidget(picker)

        desc_lbl = label("", "caption", wrap=True)
        lay.addWidget(desc_lbl)

        def _update_desc() -> None:
            m = modes.SetupMode(picker.currentData())
            _, desc = modes.MODE_DESCRIPTIONS[m]
            pol = modes.preset_for(m)
            details = (
                f"{desc}\n\n"
                f"Internet and cloud: {'allowed, if you choose to use them' if pol.network_cloud_allowed else 'blocked'}"
            )
            desc_lbl.setText(details)

        picker.currentIndexChanged.connect(lambda _: _update_desc())
        _update_desc()

        legal_lbl = label(
            "Privacy & License: OpenPronto collects zero telemetry and requires no account. "
            "Provided under the MIT License without warranty. No mode makes Pronto certified for medical, "
            "legal or other regulated work.",
            "caption", wrap=True,
        )
        lay.addWidget(legal_lbl)
        lay.addStretch(1)

        btns = QHBoxLayout()
        privacy_btn = QPushButton("Privacy && Disclaimers")
        privacy_btn.clicked.connect(self._open_privacy_dialog)
        btns.addWidget(privacy_btn)
        btns.addStretch(1)
        ok_btn = QPushButton("Continue")
        ok_btn.setProperty("accent", True)
        btns.addWidget(ok_btn)
        lay.addLayout(btns)

        def _apply() -> None:
            chosen = modes.SetupMode(picker.currentData())
            ok, msg = modes.mode_manager.set_mode(chosen)
            if not ok:
                Box.warning(dlg, "Setup Mode", msg)
                return
            self._refresh_mode_badge()
            dlg.accept()

        ok_btn.clicked.connect(_apply)
        dlg.exec()

    def _open_privacy_dialog(self) -> None:
        from openpronto import config

        docs = config.RESOURCES / "docs"
        licence = next(config.PACKAGE.parent.glob("openpronto-*.dist-info/**/LICENSE"), None) if config.FROM_PIP else config.ROOT / "LICENSE"
        files = [f for f in (docs / "PRIVACY_POLICY.md", licence, docs / "THIRD_PARTY_NOTICES.md") if f]
        text = "\n\n---\n\n".join(f.read_text(encoding="utf-8") for f in files if f.is_file())
        dlg = Sheet(self)
        dlg.setWindowTitle("OpenPronto Privacy Policy, License & Disclaimers")
        dlg.setMinimumSize(560, 440)
        lay = QVBoxLayout(dlg)
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setPlainText(text or "Local-first, zero-telemetry MIT-licensed assistant.")
        lay.addWidget(view)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        lay.addWidget(close_btn, 0, Qt.AlignmentFlag.AlignRight)
        dlg.exec()

    def _refresh_mode_badge(self) -> None:
        from openpronto.safety import modes

        m = modes.mode_manager.mode
        title, _ = modes.MODE_DESCRIPTIONS[m]
        if hasattr(self, "mode_badge"):
            self.mode_badge.setText("Mode: " + title.replace(" (Default)", ""))
            if m == modes.SetupMode.REGULATED:
                self.mode_badge.setStyleSheet(
                    "QPushButton { font-weight: 600; "
                    "background: rgba(239,68,68,0.22); border: 1px solid rgba(239,68,68,0.65); color: #FCA5A5; }"
                )
            else:
                self.mode_badge.setStyleSheet("")

    def _open_setup_dialog(self) -> None:
        from openpronto.models import hw_setup

        specs = hw_setup.detect_specs(fresh=True)
        rec = hw_setup.recommend_model(specs)
        installed = pc_tools.installed_models()

        dlg = Sheet(self)
        dlg.setWindowTitle("OpenPronto Hardware Benchmark & Model Setup")
        dlg.setMinimumWidth(520)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(10)

        lay.addWidget(label(
            f"Detected: {specs.gpu_name} ({specs.vram_gb:.1f} GB VRAM) · "
            f"{specs.ram_gb:.0f} GB RAM · {specs.cpu_cores} CPU threads · ctx {rec.num_ctx}",
            "caption", wrap=True,
        ))
        lay.addWidget(label(f"Recommended tier: {rec.tier}", "h2"))
        bench_lbl = label("Running quick PC benchmark…", "caption", wrap=True)
        lay.addWidget(bench_lbl)
        reason_lbl = label(rec.reason + (f"\n{rec.note}" if rec.note else ""), "caption", wrap=True)
        lay.addWidget(reason_lbl)
        lay.addWidget(label(
            f"Universal safe default: {hw_setup.DEFAULT_UNIVERSAL_MODEL} (runs on any PC). "
            f"Thinking model (only when needed): {rec.reasoning_model}.",
            "caption", wrap=True,
        ))
        if specs.vram_gb < 6 and not cloud_brain.active():
            tip = label("Tip: this PC can also use a free cloud brain for smarter, faster answers. "
                        "Turn it on later in Tools & MCP.", "caption", wrap=True)
            lay.addWidget(tip)

        picker = QComboBox()
        seen: set[str] = set()
        choices: list[tuple[str, str]] = [
            (rec.chat_model, f"{rec.chat_model}  (Suggested fast model for your PC)"),
        ]
        seen.add(rec.chat_model)
        if hw_setup.DEFAULT_UNIVERSAL_MODEL not in seen:
            choices.append((
                hw_setup.DEFAULT_UNIVERSAL_MODEL,
                f"{hw_setup.DEFAULT_UNIVERSAL_MODEL}  (Chat only — runs on every PC)",
            ))
            seen.add(hw_setup.DEFAULT_UNIVERSAL_MODEL)
        for name, desc in hw_setup.MODEL_CATALOG:
            if name not in seen:
                choices.append((name, f"{name}  — {desc}"))
                seen.add(name)
        for name in sorted(installed):
            if name not in seen and "embed" not in name.lower():
                choices.append((name, f"{name}  (Installed)"))
                seen.add(name)
        for model_id, text in choices:
            picker.addItem(text, model_id)
        lay.addWidget(label("Press Install & use to start. Everything runs on your PC, with no account and no telemetry. MIT licence, no warranty.", "caption", wrap=True))
        lay.addWidget(label("Choose your default fast chat model:", "caption"))
        lay.addWidget(picker)
        preset_models = list(dict.fromkeys([rec.chat_model, rec.reasoning_model, rec.coding_model]))
        presets = QCheckBox("Also install the bigger thinking and coding models")
        presets.setChecked(False)      # one model is enough to start, the set is many gigabytes more
        presets.setToolTip("Download the recommended chat, reasoning, and coding models for this PC. Models can be large.")
        lay.addWidget(presets)
        lay.addWidget(label("Recommended set: " + ", ".join(preset_models) + ". Downloads may require substantial disk space.", "caption", wrap=True))

        vram_warn = label("", "warning", wrap=True)
        lay.addWidget(vram_warn)

        status_lbl = label("", "caption", wrap=True)
        lay.addWidget(status_lbl)

        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.hide()
        lay.addWidget(bar)

        def _update_note() -> None:
            m = picker.currentData()
            est = hw_setup.estimated_model_vram_gb(m)
            if specs.vram_gb >= hw_setup.MIN_VRAM_GB and not hw_setup.model_fits_vram(m, specs):
                vram_warn.setText(
                    f"Heads up: {m} needs ~{est:.1f} GB VRAM, which exceeds your {specs.vram_gb:.1f} GB GPU. "
                    "It will spill into system RAM and respond slowly."
                )
                vram_warn.show()
            else:
                vram_warn.hide()
            if m in installed or f"{m}:latest" in installed:
                status_lbl.setText(f"{m} is already installed (~{est:.1f} GB VRAM). Click Use model to activate it.")
            else:
                status_lbl.setText(f"{m} (~{est:.1f} GB VRAM) will be downloaded via Ollama when you click Install & use.")

        picker.currentIndexChanged.connect(lambda _: _update_note())
        _update_note()

        from openpronto.models import auto_runtime
        where_row = QHBoxLayout()
        where_lbl = label("", "caption", wrap=True)
        where_btn = QPushButton("Change…")

        def _show_where() -> None:
            folder = auto_runtime.managed_models_dir()
            free = auto_runtime.detect_free_disk_gb(folder if folder.exists() else Path(folder.anchor))
            where_lbl.setText(f"Installs to {folder} ({free:,.0f} GB free)")

        def _change_where() -> None:
            if self._choose_model_folder(dlg):
                installed.clear()
                installed.update(m["name"] for m in auto_runtime.list_models_detailed())
                _show_where()
                _update_note()
                _sync_ok_label()

        where_btn.clicked.connect(_change_where)
        _show_where()
        where_row.addWidget(where_lbl, 1)
        where_row.addWidget(where_btn)
        lay.addLayout(where_row)

        btns = QHBoxLayout()
        btns.addStretch(1)
        skip_btn = QPushButton("Skip")
        ok_btn = QPushButton("Install && use")
        ok_btn.setProperty("accent", True)
        btns.addWidget(skip_btn)
        btns.addWidget(ok_btn)
        lay.addLayout(btns)

        def _sync_ok_label() -> None:
            m = picker.currentData()
            ok_btn.setText("Use model" if (m in installed or f"{m}:latest" in installed) else "Install && use")

        picker.currentIndexChanged.connect(lambda _: _sync_ok_label())
        _sync_ok_label()
        skip_btn.clicked.connect(dlg.reject)

        class _PullSignals(QObject):
            prog = pyqtSignal(int, str)
            done = pyqtSignal(bool, str)
            bench = pyqtSignal(object)

        sig = _PullSignals(dlg)

        def _on_bench(res: dict) -> None:
            mode_lbl = "live Ollama" if res.get("mode") == "ollama_live" else "hardware micro-benchmark"
            bench_lbl.setText(
                f"Benchmark ({mode_lbl}): {res.get('measured_tier', rec.profile_tier)} tier · "
                f"~{res.get('tokens_per_sec', 0):.1f} tok/s estimated · VRAM-safe ctx {res.get('recommended_num_ctx', rec.num_ctx)}"
            )

        sig.bench.connect(_on_bench)

        def _run_bench() -> None:
            try:
                target = rec.chat_model if (rec.chat_model in installed or f"{rec.chat_model}:latest" in installed) else None
                res = hw_setup.run_install_benchmark(model_name=target, save=True)
                sig.bench.emit(res)
            except Exception as exc:
                sig.bench.emit({"mode": "error", "measured_tier": rec.profile_tier, "tokens_per_sec": 0.0,
                                "recommended_num_ctx": rec.num_ctx, "error": str(exc)})

        threading.Thread(target=_run_bench, daemon=True).start()

        def _on_prog(pct: int, text: str) -> None:
            if pct < 0:
                bar.setRange(0, 0)
            else:
                bar.setRange(0, 100)
                bar.setValue(pct)
            status_lbl.setText(text)

        def _on_done(ok: bool, err: str) -> None:
            if ok:
                chosen = picker.currentData()
                self._apply_chat_model(chosen, rec.reasoning_model, rec.coding_model)
                dlg.accept()
            else:
                bar.hide()
                if picker.currentData() in installed:       # only a later one of the set failed, so use this one now
                    self._apply_chat_model(picker.currentData())
                    _sync_ok_label()
                ok_btn.setEnabled(True)
                skip_btn.setEnabled(True)
                picker.setEnabled(True)
                presets.setEnabled(True)
                where_btn.setEnabled(True)
                status_lbl.setText(f"Install failed: {err}")

        sig.prog.connect(_on_prog)
        sig.done.connect(_on_done)

        def _on_ok() -> None:
            chosen = picker.currentData()
            wanted = list(dict.fromkeys([chosen] + (preset_models if presets.isChecked() else [])))
            missing = [m for m in wanted if m not in installed and f"{m}:latest" not in installed]
            if not missing:
                _on_done(True, "")
                return
            folder = auto_runtime.managed_models_dir()
            free = auto_runtime.detect_free_disk_gb(folder if folder.exists() else Path(folder.anchor))
            needed = sum(hw_setup.estimated_model_vram_gb(m) for m in missing) + 1
            if 0 < free < needed:
                status_lbl.setText(f"Not enough disk space: this needs about {needed:.0f} GB and {free:.0f} GB is free. Untick the recommended set, "
                                   "choose a smaller model, or press Change\u2026 to use another drive.")
                return
            ok_btn.setEnabled(False)
            skip_btn.setEnabled(False)
            picker.setEnabled(False)
            presets.setEnabled(False)
            where_btn.setEnabled(False)
            bar.setRange(0, 0)
            bar.show()
            status_lbl.setText(f"Downloading {chosen}…")

            def _worker() -> None:
                try:
                    for model_name in missing:
                        hw_setup.pull_model(model_name, on_progress=lambda p, s, m=model_name: sig.prog.emit(p, f"{m}: {s}"))
                        installed.add(model_name)
                    sig.done.emit(True, "")
                except Exception as exc:
                    sig.done.emit(False, str(exc))

            threading.Thread(target=_worker, daemon=True).start()

        ok_btn.clicked.connect(_on_ok)
        dlg.exec()

    def _choose_model_folder(self, parent: QWidget) -> bool:
        """Pick the drive or folder models are installed to. True when it was changed."""
        from openpronto.models import auto_runtime
        from openpronto.models import model_store

        current = auto_runtime.managed_models_dir()
        have_gb = model_store.size_gb(current) if current.exists() else 0.0
        dlg = Sheet(parent)
        dlg.setWindowTitle("Where models are installed")
        dlg.setMinimumWidth(520)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(10)
        lay.addWidget(label("Where should models be installed?", "h2"))
        lay.addWidget(label(f"Now: {current}. Ollama keeps all models in one folder, so this is for every model, in Pronto and in other programs "
                            "that use Ollama.", "caption", wrap=True))
        picks: list[tuple[QRadioButton, Path]] = []
        drive_group = QButtonGroup(dlg)
        for d in model_store.drives():
            here = Path(d["root"]) == Path(current.anchor)
            text = f"{d['root']}  {d['free_gb']:,.0f} GB free of {d['total_gb']:,.0f} GB"
            if d["external"]:
                text += "\nExternal drive: models load more slowly, and it must be plugged in when you use them."
            pick = QRadioButton(text + ("  (in use now)" if here else ""))
            pick.setEnabled(not here)
            drive_group.addButton(pick)
            picks.append((pick, Path(d["root"]) / "OpenPronto models"))
            lay.addWidget(pick)
        other = QRadioButton("Another folder…")
        drive_group.addButton(other)
        lay.addWidget(other)
        chosen_dir: dict[str, Path | None] = {"path": None}
        copy_box = QCheckBox(f"Copy the models I have ({have_gb:,.0f} GB) so I don't download them again")
        copy_box.setChecked(have_gb > 0)
        copy_box.setVisible(have_gb > 0)
        lay.addWidget(copy_box)
        note = label("", "caption", wrap=True)
        lay.addWidget(note)
        bar = QProgressBar()
        bar.hide()
        lay.addWidget(bar)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel_btn, go_btn = QPushButton("Cancel"), QPushButton("Use this folder")
        go_btn.setProperty("accent", True)
        row.addWidget(cancel_btn)
        row.addWidget(go_btn)
        lay.addLayout(row)
        stop, result = threading.Event(), {"changed": False, "working": False}

        class _Signals(QObject):
            prog = pyqtSignal(int, str)
            done = pyqtSignal(bool, str)

        sig = _Signals(dlg)

        def target() -> Path | None:
            return chosen_dir["path"] if other.isChecked() else next((p for b, p in picks if b.isChecked()), None)

        def refresh() -> None:
            folder = target()
            if folder is None:
                note.setText("Nothing is deleted: your old folder stays as it is.")
                go_btn.setEnabled(False)
                return
            problem = model_store.problem_with(folder, current, have_gb if copy_box.isChecked() else 0.0)
            go_btn.setEnabled(not problem)
            left = "" if copy_box.isChecked() or not have_gb else " The models you have now won't show up until you copy them or change back."
            note.setText(problem or f"New folder: {folder}. Ollama restarts, so a chat that is running in any program stops. "
                                    f"Nothing is deleted: your old folder stays as it is.{left}")

        def browse(on: bool) -> None:
            if on:
                picked = QFileDialog.getExistingDirectory(dlg, "Choose a folder for models", str(Path.home()))
                chosen_dir["path"] = Path(picked) if picked else None
            refresh()

        other.toggled.connect(browse)
        for pick, _p in picks:
            pick.toggled.connect(lambda _on: refresh())
        copy_box.toggled.connect(lambda _on: refresh())
        refresh()

        def on_prog(pct: int, text: str) -> None:
            bar.setRange(0, 0 if pct < 0 else 100)
            bar.setValue(max(pct, 0))
            note.setText(text)
            cancel_btn.setEnabled(pct >= 0)         # copying can be stopped, restarting Ollama can't

        def on_done(ok: bool, text: str) -> None:
            result["working"] = False
            bar.hide()
            note.setText(text)
            cancel_btn.setEnabled(True)
            cancel_btn.setText("Close")
            result["changed"] = ok
            if not ok:
                go_btn.setEnabled(True)

        sig.prog.connect(on_prog)
        sig.done.connect(on_done)

        def go() -> None:
            folder, copy = target(), copy_box.isChecked()
            if folder is None:
                return
            result["working"] = True
            stop.clear()
            for w in (go_btn, copy_box, other, *(b for b, _p in picks)):
                w.setEnabled(False)
            cancel_btn.setText("Stop")
            bar.show()

            def work() -> None:
                try:
                    sig.done.emit(True, model_store.change_folder(folder, current, copy, sig.prog.emit, stop))
                except Exception as e:
                    sig.done.emit(False, str(e))

            threading.Thread(target=work, daemon=True).start()

        def close() -> None:
            if result["working"]:
                stop.set()
            else:
                dlg.accept()

        go_btn.clicked.connect(go)
        cancel_btn.clicked.connect(close)
        dlg.reject = close          # Esc and the X stop a copy first, they don't leave it running unseen
        dlg.exec()
        return result["changed"]

    # ------------------------------------------------------------------ storage
    def _load_bots(self) -> list[dict]:
        bots = _load_json(BOTS_FILE, None) or [dict(b) for b in DEFAULT_BOTS]
        came = DATA_DIR / "coder-added"             # once: someone who removes the Coder doesn't get it back
        if not came.exists():
            if not any(b.get("id") == CODER_ID for b in bots):
                bots.insert(1, dict(next(b for b in DEFAULT_BOTS if b["id"] == CODER_ID)))
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            came.touch()
        if not any(b.get("id") == JARVIS_ID for b in bots):
            bots.insert(0, dict(DEFAULT_BOTS[0]))
        old_palette = {"#4cc9ff", "#0a84ff", "#8f7cff", "#bf5af2", "#36e07a", "#30d158", "#ff9f43", "#ff9f0a",
                       "#ff6b9a", "#ff375f", "#e6c84a", "#64d2ff"}
        for i, b in enumerate(bots):
            b["kind"] = "jarvis" if b["id"] == JARVIS_ID else "persona"
            if b["kind"] == "jarvis" and b.get("name") in ("JARVIS", "Buddy"):
                b["name"] = ASSISTANT_NAME          # saved under one of its old names
            if b["id"] == "decision-helper" and b.get("instructions"):
                b["instructions"] = b["instructions"].replace("ask JARVIS to", "ask Pronto to").replace("ask Buddy to", "ask Pronto to")
            if b["id"] == JARVIS_ID and not b.get("tan"):         # once, so that somebody may still choose the blue
                b["tan"] = True
                if (b.get("color") or "").upper() == OLD_PRONTO_LOOK:
                    b["color"] = PRONTO_LOOK
            if not b.get("color") or b["color"].lower() in old_palette:
                default = next((d["color"] for d in DEFAULT_BOTS if d["id"] == b["id"]), None)
                b["color"] = default or BOT_PALETTE[i % len(BOT_PALETTE)]
            b.setdefault("messages", [])
            if b["kind"] == "persona":
                b.setdefault("model", LLM.model)
                if (b["model"] == LLM.model or not is_coder(b)) and not b.get("model_picked"):   # nobody chose it, so use what Pronto uses
                    b["model"] = pc_tools.chat_model() or LLM.model
                b.setdefault("instructions", f"You are {b['name']}, a helpful assistant.")
        return bots

    def _load_groups(self) -> list[dict]:
        groups = _load_json(GROUPS_FILE, None)
        if groups is None:
            groups = [{
                "id": "group-team", "name": "Team", "coordinator": True, "messages": [],
                "members": [b["id"] for b in self.bots if b["kind"] == "persona" and not b.get("forked_from") and b["id"] != CODER_ID],
            }]
        for g in groups:
            g.setdefault("messages", [])
            g.setdefault("coordinator", True)
            g["members"] = [m for m in g.get("members", []) if m != JARVIS_ID]
        return groups

    def _save_all(self) -> None:
        for conv in self.bots + self.groups:
            conv["messages"] = conv["messages"][-MAX_STORED:]
        _save_json(BOTS_FILE, [self._for_disk(b) for b in self.bots])
        _save_json(GROUPS_FILE, [self._for_disk(g) for g in self.groups])

    @staticmethod
    def _for_disk(conv: dict) -> dict:
        """The chat as it is stored: a password that someone typed into a message stays on the screen only."""
        return {**conv, "messages": [{**m, "content": vault.masked(m["content"])} | ({"typed": vault.masked(m["typed"])} if "typed" in m else {}) if m.get("role") == "user" and vault.holds_password(m.get("content")) else m
                                     for m in conv["messages"]]}

    def _conv(self, key: str) -> dict | None:
        kind, _, cid = key.partition(":")
        pool = self.bots if kind == "bot" else self.groups
        return next((c for c in pool if c["id"] == cid), None)

    def _bot(self, bot_id: str | None) -> dict | None:
        return next((b for b in self.bots if b["id"] == bot_id), None)

    def _personas(self) -> list[dict]:
        return [b for b in self.bots if b["kind"] == "persona"]

    def _group_members(self, group: dict) -> list[dict]:
        by_id = {b["id"]: b for b in self._personas()}
        return [by_id[m] for m in group["members"] if m in by_id]

    def _avatar(self, key: str, size: int) -> QWidget:
        conv = self._conv(key)
        if key.startswith("group:"):
            return GroupMascot([(ident(b), b["color"]) for b in self._group_members(conv)], size)
        return Mascot(ident(conv), conv["color"], size)

    def _bubble_for(self, key: str) -> str:
        if key.startswith("group:"):
            return GROUP_BUBBLE
        return USER_BUBBLE

    # ------------------------------------------------------------------ layout
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() <= 50:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton and hasattr(self, "_drag_offset"):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if hasattr(self, "_drag_offset"):
            del self._drag_offset
        super().mouseReleaseEvent(event)

    def _build(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_sidebar())

        self.pages = QStackedWidget()
        self.chat_page = self._build_chat_page()
        from openpronto.ui.skill_library_ui import SkillsPage
        from openpronto.study.study_ui import StudyPage

        self.routines_page, self.routines_body = self._page_shell("Routines", self._routine_header_buttons())
        self.computer_page, self.computer_body = self._page_shell("Computer", [])
        self.study_page = StudyPage()
        self.skills_page = SkillsPage()
        self.tools_page, self.tools_body = self._page_shell("Tools & MCP", self._tools_header_buttons())
        self.activity_page, self.activity_body = self._page_shell("Activity", self._activity_header_buttons())
        self.settings_page, self.settings_body = self._page_shell("Settings", [])
        self.pages_page, self.pages_body = self._page_shell("Pages", self._pages_header_buttons())
        for w in (self.chat_page, self.routines_page, self.computer_page, self.study_page, self.skills_page, self.tools_page, self.settings_page, self.pages_page, self.activity_page):
            self.pages.addWidget(w)
        main = QWidget()
        main.setObjectName("main")
        mv = QVBoxLayout(main)
        mv.setContentsMargins(0, 0, 0, 0)
        mv.addWidget(self.pages)
        root.addWidget(main, 1)

        self.inspector = QScrollArea()
        self.inspector.setObjectName("inspector")
        self.inspector.setWidgetResizable(True)
        self.inspector.setFixedWidth(312)
        self.inspector.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.inspector.hide()
        root.addWidget(self.inspector)

        self.window_controls_hotspot = WindowControlsHotspot(self)
        controls = self.window_controls_hotspot.controls
        self.window_controls = controls
        row = QHBoxLayout(controls)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        for text, tip, callback in (
            ("−", "Minimize", self.showMinimized),
            ("□", "Maximize or restore", self._toggle_maximized),
            ("×", "Hide Pronto (Ctrl+Alt+J to reopen)", self.close),
            ("Quit", "Quit Pronto completely", self._quit_pronto),
        ):
            button = QPushButton(text)
            button.setToolTip(tip)
            button.setAccessibleName(tip)
            button.setFixedHeight(32)
            button.setMinimumWidth(38 if text != "Quit" else 56)
            button.clicked.connect(callback)
            row.addWidget(button)
        controls.adjustSize()
        self.window_controls_hotspot.setFixedSize(controls.width() + 16, controls.height() + 12)
        controls.move(8, 6)
        self._place_window_controls()

    def _apply_app_palette(self, name: str) -> None:
        look.dress(*LOOKS.get(name, LOOKS["black"]))
        self.setStyleSheet(look.css(CSS))

    def _place_window_controls(self):
        if hasattr(self, "window_controls"):
            self.window_controls_hotspot.move(self.width() - self.window_controls_hotspot.width(), 0)
            self.window_controls_hotspot.raise_()
            self._fit_header()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_window_controls()

    def _toggle_maximized(self):
        self.showNormal() if self.isMaximized() else self.showMaximized()

    def _quit_pronto(self):
        self._install_waiting_update()
        self.close()
        QApplication.instance().quit()

    def _section(self, text: str, on_add=None) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setContentsMargins(10, 16, 2, 4)
        row.addWidget(label(text, "section"), 1)
        if on_add:
            b = icon_button("add", f"New {text.lower().rstrip('s')}", 24)
            b.clicked.connect(on_add)
            row.addWidget(b)
        return row

    def _build_sidebar(self) -> QWidget:
        side = QWidget()
        side.setObjectName("sidebar")
        side.setFixedWidth(248)
        whole = QVBoxLayout(side)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.setSpacing(0)
        v = QVBoxLayout()
        v.setContentsMargins(12, 12, 12, 8)
        v.setSpacing(12)
        whole.addLayout(v)

        brand = QHBoxLayout()
        brand.setContentsMargins(6, 0, 0, 0)
        brand.setSpacing(8)
        self.brand_mascot = Mascot(JARVIS_ID, PRONTO_LOOK, 36)
        brand.addWidget(self.brand_mascot)
        brand.addWidget(label("OpenPronto", "brand"), 1)
        compose = icon_button("compose", "New chat (Ctrl+N)", 32)
        compose.clicked.connect(self._new_chat)
        brand.addWidget(compose)
        v.addLayout(brand)

        search = QPushButton()
        search.setObjectName("search")
        search.setFixedHeight(look.CONTROL)
        search.setAccessibleName("Search")
        search.setCursor(Qt.CursorShape.PointingHandCursor)
        sh = QHBoxLayout(search)
        sh.setContentsMargins(10, 0, 10, 0)
        g = label(G["search"], "smallGlyph")
        sh.addWidget(g)
        sh.addWidget(label("Search", "muted"), 1)
        sh.addWidget(label("Ctrl K", "kbd"))
        for child in search.findChildren(QLabel):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        search.clicked.connect(self.open_palette)
        v.addWidget(search)

        # Everything between the search and the settings scrolls together, so that a low window cuts nothing off.
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        holder.setObjectName("marked")
        hv = QVBoxLayout(holder)
        hv.setContentsMargins(0, 0, 10, 0)
        hv.setSpacing(2)
        # The scroll bar lies in the margin, so the rows keep their width when it comes and goes.
        scroll.verticalScrollBar().rangeChanged.connect(lambda _a, most: hv.setContentsMargins(0, 0, 0 if most else 10, 0))
        self.side_scroll, self.side_marker = scroll, motion.Marker(holder, look.CORNER)

        self.nav: dict[str, QPushButton] = {}
        for key, glyph, text in (("routines", "routines", "Routines"), ("computer", "screen", "Computer"),
                                 ("study", "study", "Study"), ("skills", "skills", "Skills"), ("tools", "robot", "Tools && MCP"),
                                 ("activity", "clock", "Activity"), ("pages", "pages", "Pages")):
            self.nav[key] = self._nav_button(key, glyph, text)
            hv.addWidget(self.nav[key])
        self.nav["study"].setVisible(study_offered())
        hv.addLayout(self._section("Agents", self._create_agent))
        self.agent_box = QVBoxLayout()
        self.agent_box.setSpacing(2)
        hv.addLayout(self.agent_box)
        hv.addLayout(self._section("Group chats", self._create_group))
        self.group_box = QVBoxLayout()
        self.group_box.setSpacing(2)
        hv.addLayout(self.group_box)
        hv.addStretch(1)
        scroll.setWidget(holder)
        middle = QHBoxLayout()
        middle.setContentsMargins(12, 0, 2, 0)
        middle.addWidget(scroll)
        whole.addLayout(middle, 1)

        v = QVBoxLayout()
        v.setContentsMargins(12, 8, 12, 12)
        v.setSpacing(4)
        whole.addLayout(v)
        res_row = QHBoxLayout()
        res_row.setContentsMargins(10, 0, 0, 0)
        res_row.setSpacing(0)
        self.res_label = label("Checking memory\u2026", "caption", wrap=True)
        res_row.addWidget(self.res_label, 1)
        self.pause_btn = icon_button("pause", "Pause: unload the models", look.SMALL_CONTROL)
        self.pause_btn.clicked.connect(self._toggle_pause)
        res_row.addWidget(self.pause_btn)
        self.stop_all_btn = icon_button("stop", "Stop all running tasks (Ctrl+Alt+X)", look.SMALL_CONTROL)
        self.stop_all_btn.clicked.connect(self._stop_all)
        res_row.addWidget(self.stop_all_btn)
        v.addLayout(res_row)

        self.res_banner = QWidget()
        self.res_banner.setVisible(False)
        rb = QVBoxLayout(self.res_banner)
        rb.setContentsMargins(10, 0, 0, 4)
        rb.setSpacing(8)
        self.res_reason = label("", "caption", wrap=True)
        rb.addWidget(self.res_reason)
        self.res_override_btn = QPushButton("Override")
        self.res_override_btn.clicked.connect(self._toggle_override)
        rb.addWidget(self.res_override_btn, 0, Qt.AlignmentFlag.AlignLeft)
        v.addWidget(self.res_banner)

        self.nav["settings"] = self._nav_button("settings", "settings", "Settings")
        v.addWidget(self.nav["settings"])

        foot = QHBoxLayout()
        foot.setContentsMargins(6, 4, 6, 0)
        foot.setSpacing(8)
        pronto = self._conv(JARVIS_KEY)
        self.foot_mascot = Mascot(ident(pronto), pronto["color"], 26)      # it spins while Pronto works
        foot.addWidget(self.foot_mascot)
        fv = QVBoxLayout()
        fv.setSpacing(0)
        self.foot_title = label("", "")
        self.foot_sub = label("", "caption")
        fv.addWidget(self.foot_title)
        fv.addWidget(self.foot_sub)
        foot.addLayout(fv, 1)
        v.addLayout(foot)
        return side

    def _nav_button(self, page: str, glyph: str, text: str) -> QPushButton:
        b = QPushButton("  " + text)
        b.setObjectName("nav")
        b.setIcon(glyph_icon(G[glyph], look.MARKS["MUTED"], 18))
        b.setIconSize(QSize(18, 18))
        b.setCheckable(True)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(lambda: self.show_page(page))
        return b

    @staticmethod
    def _offered(bot: dict) -> bool:
        """The Coder is an add-on. Without it its chat is kept, but not shown."""
        return not is_coder(bot) or features.is_enabled("coding")

    def _fill_sidebar(self) -> None:
        clear_layout(self.agent_box)
        clear_layout(self.group_box)
        self._rows = []
        for b in filter(self._offered, self.bots):
            self._add_row(self.agent_box, f"bot:{b['id']}", b["name"])
        for g in self.groups:
            self._add_row(self.group_box, f"group:{g['id']}", g["name"])
        self._mark_selection()

    def _add_row(self, box: QVBoxLayout, key: str, name: str) -> None:
        row = SidebarRow(key, self._avatar(key, 32), name)
        row.clicked.connect(lambda k=key: self.select(k))
        row.context.connect(lambda pos, k=key: self._row_menu(k, pos))
        box.addWidget(row)
        self._rows.append(row)

    def _row_menu(self, key: str, pos) -> None:
        menu = QMenu(self)
        menu.addAction("Open", lambda: self.select(key))
        menu.addAction("Clear conversation", lambda: (self.select(key), self._new_chat()))
        if key != JARVIS_KEY:
            menu.addSeparator()
            menu.addAction("Delete", lambda: (self.select(key), self._delete_current()))
        menu.exec(pos)

    def _mark_selection(self) -> None:
        on_chat = self.pages.currentWidget() is self.chat_page
        for row in self._rows:
            row.set_selected(on_chat and row.key == self.current_key)
        chosen = next((w for w in (*self._rows, *(b for k, b in self.nav.items() if k != "settings"))
                       if w.property("selected") is True or isinstance(w, QPushButton) and w.isChecked()), None)
        self.side_marker.to(chosen)
        if chosen is not None:
            QTimer.singleShot(0, self._show_chosen)

    def _show_chosen(self) -> None:
        if self.side_marker.target in (*self._rows, *self.nav.values()):
            self.side_scroll.ensureWidgetVisible(self.side_marker.target, 0, 8)

    def _build_chat_page(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        top = QWidget()
        top.setObjectName("topbar")
        th = self.head_layout = QHBoxLayout(top)
        th.setContentsMargins(24, 12, 240, 8)
        th.setSpacing(8)
        self.head_avatar_slot = QHBoxLayout()
        th.addLayout(self.head_avatar_slot)
        tv = QVBoxLayout()
        tv.setSpacing(0)
        self.head_title = label("", "title")
        sub = QHBoxLayout()
        sub.setSpacing(2)
        self.head_sub = ShortLabel()
        sub.addWidget(self.head_sub, 1)
        tv.addWidget(self.head_title)
        tv.addLayout(sub)
        th.addLayout(tv, 1)
        self.mode_badge = QPushButton("Mode: Open")
        self.mode_badge.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mode_badge.setToolTip("Current OpenPronto setup mode (click to view or switch)")
        self.mode_badge.clicked.connect(self._open_mode_wizard)
        self._refresh_mode_badge()
        th.addWidget(self.mode_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self.btn_project = QPushButton("Choose project")
        self.btn_project.setMaximumWidth(180)
        self.btn_project.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_project.clicked.connect(self._choose_project)
        th.addWidget(self.btn_project)
        history_btn = icon_button("clock", "History: restore a conversation backup or undo recorded file changes", 32)
        history_btn.clicked.connect(self._history_menu)
        th.addWidget(history_btn)
        self.btn_inspector = icon_button("info", "Details (Ctrl+I)", 32, checkable=True)
        self.btn_inspector.clicked.connect(self._toggle_inspector)
        th.addWidget(self.btn_inspector)
        v.addWidget(top)

        self.chat = ChatView()
        v.addWidget(self.chat, 1)

        self.hint_lbl = motion.Toast(self)
        self.hint_lbl.left = 248                # centred beside the sidebar

        vw = QHBoxLayout()
        vw.setContentsMargins(24, 0, 24, 0)
        vw.addStretch(1)
        self.voice_bar = QFrame()
        self.voice_bar.setObjectName("voiceBar")
        self.voice_bar.setMaximumWidth(COLUMN_WIDTH)
        self.voice_bar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        vh = QHBoxLayout(self.voice_bar)
        vh.setContentsMargins(12, 8, 12, 8)
        vh.setSpacing(12)
        jarvis = self._conv(JARVIS_KEY)
        self.voice_mascot = Mascot(ident(jarvis), jarvis["color"], 44)
        vh.addWidget(self.voice_mascot)
        vt = QVBoxLayout()
        vt.setSpacing(0)
        self.voice_title = label("Voice chat", "speaker")
        self.voice_status = label("Listening", "caption")
        vt.addWidget(self.voice_title)
        vt.addWidget(self.voice_status)
        vh.addLayout(vt, 1)
        interrupt = QPushButton("Interrupt")
        interrupt.clicked.connect(lambda: self.jarvis and self.jarvis.stop())
        vh.addWidget(interrupt)
        end = QPushButton("End")
        end.setObjectName("endCall")
        end.clicked.connect(lambda: self._set_voice_chat(False))
        vh.addWidget(end)
        self.voice_bar.hide()
        vw.addWidget(self.voice_bar, 100)
        vw.addStretch(1)
        v.addLayout(vw)

        wrap = QHBoxLayout()
        wrap.setContentsMargins(24, 8, 24, 16)
        wrap.addStretch(1)
        card = QFrame()
        card.setObjectName("composer")
        card.setMaximumWidth(COLUMN_WIDTH)
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        cv = QVBoxLayout(card)
        cv.setContentsMargins(8, 8, 8, 8)
        cv.setSpacing(8)
        self.chips_row = QHBoxLayout()
        self.chips_row.setContentsMargins(4, 2, 4, 0)
        self.chips_row.setSpacing(6)
        cv.addLayout(self.chips_row)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_plus = CircleButton("plus", "Attach")
        self.btn_plus.clicked.connect(self._attach_menu)
        self.composer = Composer()
        self.composer.submitted.connect(self._send)
        self.composer.textChanged.connect(self._update_send_button)
        self.btn_mic = icon_button("mic", "Talk (push to talk)")
        self.btn_mic.clicked.connect(lambda: self.jarvis and self.jarvis.push_to_talk())
        self.btn_think = QPushButton("Think")
        self.btn_think.setCheckable(True)
        self.btn_think.setToolTip("Use deeper reasoning (loads your larger thinking model when needed)")
        self.btn_think.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_think.setFixedHeight(look.CONTROL)
        self.btn_think.setObjectName("pill")
        self.btn_think.toggled.connect(self._toggle_think)
        self.btn_primary = CircleButton("voice", "Start voice chat")
        self.btn_primary.clicked.connect(self._primary_clicked)
        self.btn_stop = CircleButton("stop", "Stop")
        self.btn_stop.clicked.connect(self._stop_current)
        self.btn_stop.hide()
        bottom = Qt.AlignmentFlag.AlignBottom
        row.addWidget(self.btn_plus, 0, bottom)
        row.addWidget(self.composer, 1)
        row.addWidget(self.btn_think, 0, bottom)
        row.addWidget(self.btn_mic, 0, bottom)
        row.addWidget(self.btn_primary, 0, bottom)
        row.addWidget(self.btn_stop, 0, bottom)
        cv.addLayout(row)
        wrap.addWidget(card, 100)
        wrap.addStretch(1)
        v.addLayout(wrap)
        return page

    def _page_shell(self, title: str, buttons: list[QPushButton]) -> tuple[QWidget, QVBoxLayout]:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        outer = QHBoxLayout(inner)
        outer.setContentsMargins(24, 48, 24, 32)         # below the window buttons
        outer.addStretch(1)
        col = QWidget()
        col.setMaximumWidth(COLUMN_WIDTH)
        col.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        outer.addWidget(col, 100)
        outer.addStretch(1)
        v = QVBoxLayout(col)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(label(title, "largeTitle"), 1)
        for b in buttons:
            head.addWidget(b)
        v.addLayout(head)
        v.addSpacing(8)
        body = QVBoxLayout()
        body.setSpacing(8)
        v.addLayout(body)
        v.addStretch(1)
        scroll.setWidget(inner)
        return scroll, body

    def _routine_header_buttons(self) -> list[QPushButton]:
        new = QPushButton("New routine")
        new.setObjectName("primary")
        new.clicked.connect(self._new_routine_dialog)
        return [new]

    def _pages_header_buttons(self) -> list[QPushButton]:
        folder = QPushButton("Open folder")
        folder.clicked.connect(lambda: (PAGES_DIR.mkdir(parents=True, exist_ok=True), pc_tools.open_app_or_url(str(PAGES_DIR))))
        new = QPushButton("New page")
        new.setObjectName("primary")
        new.clicked.connect(self._create_page)
        return [folder, new]

    def _tools_header_buttons(self) -> list[QPushButton]:
        imp = QPushButton("Import JSON")
        imp.clicked.connect(self._import_mcp_dialog)
        add = QPushButton("Add MCP server")
        add.setObjectName("primary")
        add.clicked.connect(self._add_mcp_dialog)
        return [imp, add]

    # ------------------------------------------------------------------ navigation
    def show_page(self, name: str) -> None:
        target = {"routines": self.routines_page, "computer": self.computer_page, "study": self.study_page, "skills": self.skills_page,
                  "tools": self.tools_page, "settings": self.settings_page, "pages": self.pages_page, "activity": self.activity_page}[name]
        self.pages.setCurrentWidget(target)
        for k, b in self.nav.items():
            b.setChecked(k == name)
        self.inspector.hide()
        self.btn_inspector.setChecked(False)
        self._fit_header()
        self._mark_selection()
        self._screen_timer.stop()
        {"routines": self._fill_routines, "computer": self._fill_computer, "study": self.study_page.refresh, "skills": self.skills_page.refresh,
         "tools": self._fill_tools, "settings": self._fill_settings, "pages": self._fill_pages, "activity": self._fill_activity}[name]()
        motion.page(target)

    def select(self, key: str) -> None:
        conv = self._conv(key)
        if conv is None:
            key, conv = JARVIS_KEY, self._conv(JARVIS_KEY)
        moved = key != self.current_key or self.pages.currentWidget() is not self.chat_page
        whole = self.pages.currentWidget() is not self.chat_page
        if key != self.current_key:
            self.attachments = []
        self.current_key = key
        self._update_think_button()
        self._fill_chips()
        self._screen_timer.stop()
        self.pages.setCurrentWidget(self.chat_page)
        for b in self.nav.values():
            b.setChecked(False)
        self._mark_selection()

        clear_layout(self.head_avatar_slot)
        self.head_avatar_slot.addWidget(self._avatar(key, 40))
        self.head_title.setText(conv["name"])
        is_group = key.startswith("group:")
        is_jarvis = conv.get("kind") == "jarvis"
        self.btn_mic.setVisible(is_jarvis)
        self.composer.setPlaceholderText(
            "Message the group \u2014 @name asks one member" if is_group else f"Message {conv['name']}"
        )
        jarvis = self._conv(JARVIS_KEY)
        self.voice_mascot.set_identity(ident(jarvis), jarvis["color"])
        self._update_header()
        self._render()
        if self.inspector.isVisible():
            self._build_inspector()
        self._update_send_button()
        self._sync_voice_chat()
        self.composer.setFocus()
        if moved:
            motion.page(self.chat_page if whole else self.chat)

    def _toggle_inspector(self) -> None:
        if self.pages.currentWidget() is not self.chat_page:
            return
        show = not self.inspector.isVisible()
        if show:
            self._build_inspector()
        self.inspector.setVisible(show)
        self.btn_inspector.setChecked(show)
        self._fit_header()
        if show:
            motion.page(self.inspector)

    def _fit_header(self) -> None:
        """The buttons above the chat stay clear of the window buttons, and the mode makes room when the details are open in a narrow window."""
        side_open = not self.inspector.isHidden()
        self.head_layout.setContentsMargins(24, 12, 16 if side_open else self.window_controls_hotspot.width() + 8, 8)
        self.mode_badge.setVisible(self.width() - (self.inspector.width() if side_open else 0) > 800)

    def _update_header(self) -> None:
        conv = self._conv(self.current_key)
        self.btn_project.setVisible(is_coder(conv))
        if is_coder(conv):
            folder = conv.get("project") or ""
            self.btn_project.setText(Path(folder).name if folder else "Choose project")
            self.btn_project.setToolTip(f"{folder}\nClick to work in another folder" if folder else "The folder the Coder works in")
        if self.current_key.startswith("group:"):
            names = [b["name"] for b in self._group_members(conv)]
            self.head_sub.setText(", ".join(names) or "No members yet")
        elif conv.get("kind") == "jarvis":
            self.head_sub.setText(self._jarvis_look()[0])
        else:
            busy = self.current_key in self.busy
            reach = "Uses this PC and the web" if conv.get("pc_access", True) else "Chat only"
            model = conv.get("model", LLM.model)
            if is_coder(conv):
                reach = "Works in one project folder"
                model = coder.pick_model(model if conv.get("model_picked") else "", self.models)[0]
            self.head_sub.setText(f"{model} \u00b7 {'Working' if busy else reach if self.ollama_ok else 'Ollama offline'}")

    def pronto_look(self) -> tuple[str, str]:
        """The creature on the dialogs."""
        pronto = self._conv(JARVIS_KEY)
        return ident(pronto), pronto["color"]

    def _jarvis_look(self) -> tuple[str, str, bool]:
        if self.jarvis is None:
            return "Not running", "#8E8E93", False
        return STATUS_LOOK.get(self.jarvis_status, (str(self.jarvis_status).title(), "#8E8E93", False))

    def _refresh_footer(self) -> None:
        text, _color, busy = self._jarvis_look()
        pronto = self._conv(JARVIS_KEY)
        self.foot_mascot.force_working = busy
        self.foot_mascot.set_identity(ident(pronto), pronto["color"])
        self.foot_title.setText(f"{self._conv(JARVIS_KEY)['name']} \u00b7 {text}")
        if cloud_brain.active():
            self.foot_sub.setText(f"{cloud_brain.label()} \u00b7 {pc_tools.chat_model()} offline")
        else:
            self.foot_sub.setText(f"{pc_tools.chat_model()} \u00b7 {'on this PC' if self.ollama_ok else 'Ollama offline'}")

    def _on_resource_state(self, snap: resource_monitor.ResourceSnapshot) -> None:
        if snap.vram_total_mib > 0:
            v_used = snap.vram_used_mib / 1024.0
            v_tot = snap.vram_total_mib / 1024.0
            self.res_label.setText(f"VRAM {v_used:.1f}/{v_tot:.0f} GB \u00b7 RAM {snap.ram_pct:.0f}%")
        else:
            self.res_label.setText(f"RAM {snap.ram_used_gb:.1f}/{snap.ram_total_gb:.0f} GB ({snap.ram_pct:.0f}%)")
        tip = "Resume" if snap.paused else "Pause: unload the models"
        self.pause_btn.setText(G["play" if snap.paused else "pause"])
        self.pause_btn.setToolTip(tip)
        self.pause_btn.setAccessibleName(tip)
        was_shown = bool(self.res_banner.property("unfolded"))
        if snap.paused:
            self.res_reason.setText("Paused \u00b7 models unloaded")
            self.res_override_btn.setVisible(False)
            banner = True
        elif snap.override:
            self.res_reason.setText("Override on \u00b7 keeping full model")
            self.res_override_btn.setText("Auto")
            self.res_override_btn.setVisible(True)
            banner = True
        elif snap.downshifted and snap.reason:
            self.res_reason.setText(snap.reason)
            self.res_override_btn.setText("Override")
            self.res_override_btn.setVisible(True)
            banner = True
        elif snap.bg_paused and snap.ram_pct >= resource_monitor.HIGH_RAM_PCT:
            self.res_reason.setText("RAM nearly full \u00b7 background jobs paused")
            self.res_override_btn.setVisible(False)
            banner = True
        else:
            banner = False
        if banner != was_shown:
            motion.unfold(self.res_banner, banner)

    def _toggle_pause(self) -> None:
        resource_monitor.monitor.set_paused(not resource_monitor.monitor.paused)

    def _toggle_override(self) -> None:
        snap = resource_monitor.monitor.snapshot
        resource_monitor.monitor.set_override(not snap.override)

    def _stop_all(self) -> None:
        """Stop all active streams and agent jobs (Ctrl+Alt+X or sidebar Stop button)."""
        for k in list(self.busy):
            self.cancel.add(k)
        if self.jarvis is not None:
            self.jarvis.stop()

    # ------------------------------------------------------------------ voice chat
    def _voice_active(self) -> bool:
        return bool(settings.mic_enabled and not settings.wake_word_required)

    def _set_voice_chat(self, on: bool) -> None:
        if on:
            settings.set("mic_enabled", True)
            settings.set("tts_enabled", True)
            settings.set("wake_word_required", False)
            if self.jarvis is not None:
                self.jarvis.push_to_talk()
        else:
            settings.set("wake_word_required", True)
            if self.jarvis is not None:
                self.jarvis.stop()
        self._sync_voice_chat()
        self._update_send_button()

    def _sync_voice_chat(self) -> None:
        active = self._voice_active()
        show = active and self.current_key == JARVIS_KEY
        if bool(self.voice_bar.property("unfolded")) != show:
            motion.unfold(self.voice_bar, show)
        if show:
            text, _color, _pulse = self._jarvis_look()
            listening = self.jarvis_status in (Status.IDLE, Status.LISTENING)
            self.voice_status.setText("Listening \u2014 just talk" if listening else text)

    # ------------------------------------------------------------------ inspector
    def _build_inspector(self) -> None:
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(16, 24, 16, 24)
        v.setSpacing(8)
        key = self.current_key
        conv = self._conv(key)
        self._jobs_layout = None

        head = QVBoxLayout()
        head.setSpacing(6)
        av_row = QHBoxLayout()
        av_row.addStretch(1)
        av_row.addWidget(self._avatar(key, 76))
        av_row.addStretch(1)
        head.addLayout(av_row)
        head.addSpacing(4)
        name = QLineEdit(conv["name"])
        name.setObjectName("flatTitle")
        name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        name.editingFinished.connect(lambda: self._rename(key, name.text()))
        head.addWidget(name)
        is_group = key.startswith("group:")
        kind = "Group chat" if is_group else ("Your agent" if conv.get("kind") == "jarvis" else "Chat agent")
        k = label(kind, "caption")
        k.setAlignment(Qt.AlignmentFlag.AlignCenter)
        head.addWidget(k)
        v.addLayout(head)
        v.addSpacing(6)

        if not is_group:
            edit_look = QPushButton("Edit avatar")
            edit_look.setToolTip("Show or hide avatar colors and character options")
            edit_look.setCheckable(True)
            look_options = QWidget()
            look_layout = QVBoxLayout(look_options)
            look_layout.setContentsMargins(0, 0, 0, 0)
            self._inspector_look(look_layout, conv)
            look_options.hide()
            edit_look.setChecked(bool(getattr(self, "_avatar_edit_open", False)))
            look_options.setVisible(edit_look.isChecked())
            edit_look.toggled.connect(lambda on: motion.unfold(look_options, on))
            edit_look.toggled.connect(lambda on: setattr(self, "_avatar_edit_open", on))
            v.addWidget(edit_look, 0, Qt.AlignmentFlag.AlignHCenter)
            v.addWidget(look_options)
        if conv.get("kind") == "jarvis":
            self._inspector_jarvis(v)
        elif is_group:
            self._inspector_group(v, conv)
        else:
            self._inspector_persona(v, conv)
        v.addStretch(1)
        self.inspector.setWidget(body)

    def _inspector_look(self, v: QVBoxLayout, conv: dict) -> None:
        from openpronto.ui.mascot import COLOR_MIXES

        v.addWidget(group_label("Look"))
        sw = QHBoxLayout()
        sw.setSpacing(8)
        for c in BOT_PALETTE:
            b = QPushButton()
            b.setObjectName("swatch")
            b.setFixedSize(24, 24)
            ring = look.MARKS["TEXT"] if c.lower() == conv["color"].lower() else "transparent"
            b.setStyleSheet(f"background: {c}; border: 2px solid {ring};")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, col=c: self._recolor(col))
            sw.addWidget(b)
        sw.addStretch(1)
        v.addLayout(sw)

        v.addWidget(group_label("Color mixes"))
        mix_row_1 = QHBoxLayout()
        mix_row_2 = QHBoxLayout()
        mix_row_1.setSpacing(8)
        mix_row_2.setSpacing(8)
        for idx, (mname, c1, c2, c3) in enumerate(COLOR_MIXES):
            mix_spec = f"{c1}|{c2}|{c3}"
            mb = QPushButton()
            mb.setObjectName("swatch")
            mb.setFixedSize(24, 24)
            mb.setToolTip(mname)
            active = conv["color"].lower() in (mname.lower(), mix_spec.lower())
            ring = look.MARKS["TEXT"] if active else "transparent"
            mb.setStyleSheet(
                f"background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {c1}, stop:0.55 {c2}, stop:1 {c3}); "
                f"border: 2px solid {ring};"
            )
            mb.setCursor(Qt.CursorShape.PointingHandCursor)
            mb.clicked.connect(lambda _c=False, m=mix_spec: self._recolor(m))
            (mix_row_1 if idx < 5 else mix_row_2).addWidget(mb)
        mix_row_1.addStretch(1)
        mix_row_2.addStretch(1)
        v.addLayout(mix_row_1)
        v.addLayout(mix_row_2)

        custom_mix = QPushButton("Custom color mix…")

        def _pick_custom_mix():
            c1 = QColorDialog.getColor(QColor("#60A5FA"), self, "Pick primary creature color")
            if not c1.isValid():
                return
            c2 = QColorDialog.getColor(c1.lighter(130), self, "Pick secondary/accent color")
            if not c2.isValid():
                return
            c3 = c1.darker(160)
            self._recolor(f"{c1.name()}|{c2.name()}|{c3.name()}")

        custom_mix.clicked.connect(_pick_custom_mix)
        v.addWidget(custom_mix)

        shuffle = QPushButton("New character")
        shuffle.setIcon(glyph_icon(G["shuffle"], look.MARKS["TEXT"]))
        shuffle.clicked.connect(self._shuffle_look)
        v.addWidget(shuffle)

    def _inspector_jarvis(self, v: QVBoxLayout) -> None:
        v.addWidget(group_label("Abilities"))
        card, cv = make_card()
        for glyph, title in (("mic", "Voice and wake word"), ("screen", "Sees your screen"),
                             ("globe", "Researches the web"), ("robot", "Controls apps on this PC"),
                             ("calendar", "Runs routines"), ("chat", "Remembers you")):
            card_row(cv, title, glyph=glyph)
        v.addWidget(card)
        v.addWidget(group_label("Agent jobs"))
        jobs_card, self._jobs_layout = make_card()
        v.addWidget(jobs_card)
        self._fill_jobs()

    def _fill_jobs(self) -> None:
        lay = self._jobs_layout
        if lay is None:
            return
        try:
            clear_layout(lay)
        except RuntimeError:
            self._jobs_layout = None
            return
        if not self.jobs:
            card_row(lay, "No jobs running", sub="Ask for something that takes a while and it shows up here.")
            return
        for j in self.jobs:
            status = str(j.get("status") or j.get("state") or "running").title()
            stop = icon_button("stop", "Stop this job", 28)
            jid = j.get("id")
            stop.clicked.connect(lambda _c=False, i=jid: self.jarvis and self.jarvis.stop_job(i))
            card_row(lay, str(j.get("goal", ""))[:90], stop, sub=f"Job {jid} \u00b7 {status}")

    def _inspector_persona(self, v: QVBoxLayout, conv: dict) -> None:
        v.addWidget(group_label("Model"))
        model = QComboBox()
        model.addItems(self.models)
        if model.findText(conv["model"]) < 0:
            model.addItem(conv["model"])
        model.setCurrentText(conv["model"])
        model.currentTextChanged.connect(lambda m: self._persona_changed(model=m, model_picked=True))
        v.addWidget(model)
        v.addWidget(group_label("Access"))
        card, cv = make_card()
        pc = Switch(bool(conv.get("pc_access", True)))
        pc.toggled.connect(lambda on: self._persona_changed(pc_access=on))
        card_row(cv, "Full PC, web & MCP access", pc, glyph="screen",
                 sub="Read/write/edit files, run PowerShell, open apps, search the web, and use connected MCP servers.")
        v.addWidget(card)
        v.addWidget(group_label("Instructions"))
        instr = QPlainTextEdit(conv.get("instructions", ""))
        instr.setMinimumHeight(200)
        instr.textChanged.connect(lambda: self._persona_changed(instructions=instr.toPlainText()))
        v.addWidget(instr)
        v.addSpacing(10)
        delete = QPushButton("Delete agent")
        delete.setObjectName("destructive")
        delete.clicked.connect(self._delete_current)
        v.addWidget(delete)

    def _inspector_group(self, v: QVBoxLayout, conv: dict) -> None:
        v.addWidget(group_label("Members"))
        card, cv = make_card()
        for b in self._personas():
            sw = Switch(b["id"] in conv["members"])
            sw.toggled.connect(lambda on, bid=b["id"]: self._toggle_member(bid, on))
            card_row(cv, b["name"], sw, sub=b.get("model", ""), lead=Mascot(ident(b), b["color"], 26))
        if not self._personas():
            card_row(cv, "No chat agents yet", sub="Create one with + next to Agents.")
        v.addWidget(card)
        v.addWidget(group_label("Teamwork"))
        card2, cv2 = make_card()
        coord = Switch(bool(conv.get("coordinator", True)))
        coord.toggled.connect(self._group_changed)
        card_row(cv2, "Lead plans and sums up", coord, sub="The first member splits the work, then combines the answers.")
        v.addWidget(card2)
        v.addSpacing(10)
        delete = QPushButton("Delete group")
        delete.setObjectName("destructive")
        delete.clicked.connect(self._delete_current)
        v.addWidget(delete)

    # ------------------------------------------------------------------ chat rendering
    def _speaker(self, conv: dict, m: dict) -> tuple[str, str, str]:
        """Name, colour and character identity of the bot that wrote a message."""
        sent_by = m.get("sender") or ""
        bot = self._bot(m.get("bot_id")) or next(
            (b for b in sorted(self.bots, key=lambda b: -len(b["name"])) if sent_by.startswith(b["name"])), None
        )
        if bot is None and conv.get("kind") in ("jarvis", "persona"):
            bot = conv
        sender = m.get("sender") or (bot["name"] if bot else conv["name"])
        if bot is None:
            return sender, m.get("color") or "#8E8E93", sender
        if m.get("sender") and m["sender"].startswith(bot["name"]):
            sender = bot["name"] + m["sender"][len(bot["name"]):]
        else:
            sender = bot["name"]
        return sender, bot["color"], ident(bot)

    def _make_row(self, key: str, conv: dict, m: dict, text: str | None = None) -> MessageRow:
        content = m.get("content", "") if text is None else text
        if m.get("role") == "user":
            row = MessageRow("user", "You", "", "", content, m.get("ts"), self._bubble_for(key))
        else:
            sender, color, identity = self._speaker(conv, m)
            row = MessageRow("assistant", sender, color, identity, content, m.get("ts") or time.time())
        # Live streaming rows are not stored messages and cannot be edited or rewound.
        if any(item is m for item in conv.get("messages", [])):
            for widget in (row, row.body):
                widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                widget.customContextMenuRequested.connect(lambda pos, w=widget: self._message_menu(key, m, w.mapToGlobal(pos)))
            row.can_go_back = True
            row.back_btn.clicked.connect(lambda: self._rewind_chat(key, m))
            row.fork_btn.clicked.connect(lambda: self._fork_chat(key, m))
        return row

    def _archive_chat(self, key: str, conv: dict, reason: str) -> None:
        backups = _load_json(CHAT_BACKUPS_FILE, [])
        if not isinstance(backups, list):
            raise ValueError("Conversation backup file is not valid.")
        backups.append({"key": key, "name": conv.get("name", "Chat"), "time": time.time(),
                        "reason": reason, "messages": conv.get("messages", [])})
        _save_json(CHAT_BACKUPS_FILE, backups)

    def _message_menu(self, key: str, message: dict, pos) -> None:
        menu = QMenu(self)
        menu.addAction("Rewind to here…", lambda: self._rewind_chat(key, message))
        menu.addAction("Fork from here", lambda: self._fork_chat(key, message))
        menu.addAction("Edit message…", lambda: self._edit_message(key, message))
        menu.exec(pos)

    def _edit_message(self, key: str, message: dict) -> None:
        conv = self._conv(key)
        if not conv or key in self.busy or not any(m is message for m in conv["messages"]):
            self._show_hint("Wait for this conversation to finish before editing it.")
            return
        value, ok = Ask.getMultiLineText(self, "Edit message", "Edit the saved text (this does not rerun the bot):", message.get("content", ""))
        if not ok or value == message.get("content", ""):
            return
        try:
            self._archive_chat(key, conv, "Before message edit")
            message["content"] = value
            message["edited"] = True
            self._save_all()
            self._sync_brain(key)
            self._render()
        except (OSError, ValueError) as exc:
            Box.warning(self, "Edit message", f"Could not save a backup: {exc}")

    def _rewind_chat(self, key: str, message: dict) -> None:
        """Take the chat back to a message. One of the user's own leaves the chat too, and its words go back into the box to be changed."""
        from openpronto.safety.safety_gate import gate

        conv = self._conv(key)
        if not conv or key in self.busy:
            self._show_hint("Wait for this conversation to finish before rewinding it.")
            return
        index = next((i for i, m in enumerate(conv["messages"]) if m is message), -1)
        if index < 0:
            return
        own = message.get("role") == "user"
        later = conv["messages"][index + 1:]
        if not later and not own:
            self._show_hint("This is already the latest message.")
            return
        runs = [t for m in later for t in m.get("turns") or []]
        changed = [c for t in runs for c in gate.undo_mgr.changes_of(t) if not c["undone"]]
        box = Box(self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowTitle("Rewind to this message?")
        n = len(later)
        box.setText(" ".join(p for p in (f"The {n} later messages leave the chat." if n > 1 else "The message after it leaves the chat." if n else "",
                                         "Your message goes back into the box, where you can change it and send it again." if own else "") if p))
        about = "A backup of the chat is saved first. The History button brings it back."
        if changed:
            about += f"\n\nPronto changed files {len(changed)} time{'s' if len(changed) != 1 else ''} since then. Mail, web pages and commands can't be taken back."
        box.setInformativeText(about)
        both = box.addButton("Rewind and undo files", Box.ButtonRole.AcceptRole) if changed else None
        only = box.addButton("Rewind, keep files" if changed else "Rewind", Box.ButtonRole.AcceptRole)
        box.setDefaultButton(box.addButton("Cancel", Box.ButtonRole.RejectRole))
        box.exec()
        clicked = box.clickedButton()
        if clicked is None or clicked not in (both, only) or key in self.busy:
            return
        try:
            self._archive_chat(key, conv, "Before chat rewind")
            conv["messages"] = conv["messages"][:index if own else index + 1]
            self._save_all()
        except (OSError, ValueError) as exc:
            Box.warning(self, "Rewind conversation", f"Could not save a backup: {exc}")
            return
        _made.pop(key, None)            # what a file job is told about earlier changes; those may be gone now
        self._sync_brain(key)
        self._render()
        if own:
            self._words_back(message)
        if clicked is both:
            left = [one for t in reversed(runs) for one in gate.undo_mgr.undo_turn(t)[1]]
            if left:
                Box.information(self, "Some files were not undone", "These changed again later or can't be taken back:\n\n" + "\n".join(left[:12]))
            else:
                self._show_hint("The files are back as they were.")

    def _words_back(self, message: dict) -> None:
        self.composer.setPlainText(message.get("typed") or message.get("content") or "")
        self.composer.moveCursor(QTextCursor.MoveOperation.End)
        self.composer.setFocus()

    def _fork_chat(self, key: str, message: dict) -> None:
        """A new chat with everything up to a message. The one it comes from stays as it is, and files are not touched."""
        conv = self._conv(key)
        index = next((i for i, m in enumerate((conv or {}).get("messages", [])) if m is message), -1)
        if index < 0:
            return
        own = message.get("role") == "user"
        kept = copy.deepcopy(conv["messages"][:index if own else index + 1])
        for m in kept:
            m.pop("turns", None)            # the files those answers changed belong to the first chat
        group = key.startswith("group:")
        pool = self.groups if group else self.bots
        base = re.sub(r" \(fork(?: \d+)?\)$", "", conv["name"])
        names = {c["name"] for c in pool}
        name = next(n for i in itertools.count(1) if (n := f"{base} (fork{f' {i}' if i > 1 else ''})") not in names)
        fork = {k: copy.deepcopy(v) for k, v in conv.items() if k not in ("messages", "recall", "last_job", "id", "name")}
        fork |= {"id": f"{'group' if group else 'bot'}-{time.time_ns() // 1_000_000}", "name": name, "messages": kept}
        if not group:
            fork |= {"kind": "persona", "forked_from": conv.get("forked_from") or conv["id"], "look": ident(conv)}
            fork.setdefault("model", self._main_model() or (self.models[0] if self.models else LLM.model))
            fork.setdefault("instructions", f"You are {base}, a helpful assistant.")
        pool.insert(pool.index(conv) + 1, fork)
        self._save_all()
        self._fill_sidebar()
        self.select(f"{'group' if group else 'bot'}:{fork['id']}")
        self._sync_trust(self.current_key)
        if own:
            self._words_back(message)
        self._show_hint(f"This is a new chat, {name}. The first one is unchanged.")

    def _history_menu(self) -> None:
        menu = QMenu(self)
        menu.addAction("Restore conversation backup…", self._restore_chat_backup)
        menu.addAction("Undo recorded file changes…", self._file_history)
        menu.exec(QCursor.pos())

    def _restore_chat_backup(self) -> None:
        key = self.current_key
        conv = self._conv(key)
        backups = _load_json(CHAT_BACKUPS_FILE, [])
        choices = [b for b in backups if isinstance(b, dict) and b.get("key") == key]
        if not choices:
            Box.information(self, "Conversation history", "No saved backups for this chat. Point at a message to rewind or fork the chat there.")
            return
        labels = [f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(b['time']))} — {b['reason']} ({i + 1})" for i, b in enumerate(choices)]
        selected, ok = Ask.getItem(self, "Conversation history", "Choose a backup:", labels, len(labels) - 1, False)
        if not ok or not conv:
            return
        if key in self.busy:
            self._show_hint("Wait for the conversation to finish before restoring it.")
            return
        if not Box.question(self, "Restore conversation", "Replace the current chat with this backup? The current chat will be saved first. Files and web actions are unaffected.", yes="Restore"):
            return
        try:
            self._archive_chat(key, conv, "Before backup restore")
            conv["messages"] = choices[labels.index(selected)]["messages"]
            self._save_all()
            self._sync_brain(key)
            self._render()
        except (OSError, ValueError) as exc:
            Box.warning(self, "Restore conversation", str(exc))

    def _file_history(self) -> None:
        from openpronto.safety.safety_gate import gate
        records = gate.undo_mgr.list_undo(limit=100)
        if not records:
            Box.information(self, "File history", "No recorded file changes are available to undo.")
            return
        labels = [f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(r['created_at']))} — {r['action']} — {r['path']} ({i + 1})" for i, r in enumerate(records)]
        chosen, ok = Ask.getItem(self, "File history", "Undo this change and all newer recorded file changes:", labels, 0, False)
        if not ok:
            return
        target = labels.index(chosen)
        selected = records[:target + 1]
        preview = "\n".join(f"• {r['action']}: {r['path']}" + (f" → {r['dest_path']}" if r.get('dest_path') else "") for r in selected)
        if not Box.question(self, "Confirm file undo", f"Undo these {len(selected)} recorded change(s), newest first?\n\n{preview}\n\nUndo stops if a file changed later. Unrecorded changes, browser actions and shell commands cannot be rewound. Earlier undos may already have applied if a later one fails.", yes="Undo them"):
            return
        current = gate.undo_mgr.list_undo(limit=100)
        if [r['op_id'] for r in current[:len(selected)]] != [r['op_id'] for r in selected]:
            Box.warning(self, "File history", "File history changed. Open it again to review the latest changes.")
            return
        results = []
        for r in selected:
            outcome = gate.undo_mgr.undo(r["op_id"])
            results.append(outcome)
            if not outcome.startswith("Undid "):
                break
        Box.information(self, "File undo results", "\n".join(results))

    def _hero(self, key: str, conv: dict) -> QWidget:
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 48, 0, 0)
        v.setSpacing(8)
        av_row = QHBoxLayout()
        av_row.addStretch(1)
        av_row.addWidget(self._avatar(key, 84))
        av_row.addStretch(1)
        v.addLayout(av_row)
        v.addSpacing(8)
        is_group = key.startswith("group:")
        if conv.get("kind") == "jarvis":
            hour = time.localtime().tm_hour
            greet = "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening"
            title, sub = greet, "What should we work on?"
        elif is_group:
            title, sub = conv["name"], ", ".join(b["name"] for b in self._group_members(conv)) or "No members yet"
        else:
            title, sub = conv["name"], conv.get("model", LLM.model)
        if is_coder(conv):
            sub = ("Describe what to build, change or fix. It plans, edits, runs the tests and fixes what fails." if conv.get("project") else
                   "Choose a project folder, then describe what to build, change or fix.")
            tip = coder.advice(coder.pick_model(conv.get("model", "") if conv.get("model_picked") else "", self.models)[0], self.models) if self.models else ""
            sub += f"\n\n{tip}" if tip else ""
        t = label(title, "hero")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        s = label(sub, "heroSub")
        s.setAlignment(Qt.AlignmentFlag.AlignCenter)
        s.setWordWrap(True)
        v.addWidget(t)
        v.addWidget(s)
        if conv.get("kind") == "jarvis":
            v.addSpacing(24)
            grid = QGridLayout()
            grid.setSpacing(12)
            for i, (glyph, title, sub, prompt) in enumerate(SUGGESTIONS):
                card = SuggestionCard(glyph, title, sub)
                card.clicked.connect(lambda p=prompt: self._prefill_jarvis(p))
                grid.addWidget(card, i // 2, i % 2)
            v.addLayout(grid)
        return box

    def _render(self) -> None:
        key = self.current_key
        conv = self._conv(key)
        self.live_row = None
        if not conv["messages"] and key not in self.live:
            self.chat.show_widget(self._hero(key, conv))
            return
        self.chat.clear()
        for m in conv["messages"][-MAX_RENDERED:]:
            self.chat.add(self._make_row(key, conv, m), animate=False)
        live = self.live.get(key)
        if live:
            self.live_row = self.chat.add(self._make_row(key, conv, {"role": "assistant", **live}, live["text"]), animate=False)

    def _append(self, key: str, msg: dict) -> None:
        conv = self._conv(key)
        if conv is None:
            return
        msg.setdefault("ts", time.time())
        conv["messages"].append(msg)
        self._sync_trust(key)
        self._save_timer.start()
        if key == self.current_key and self.pages.currentWidget() is self.chat_page:
            self.chat.add(self._make_row(key, conv, msg))

    def _prefill_jarvis(self, text: str) -> None:
        self.select(JARVIS_KEY)
        self.composer.setPlainText(text)
        cursor = self.composer.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self.composer.setTextCursor(cursor)
        self.composer.setFocus()

    def _show_hint(self, text: str, ms: int = 6000) -> None:
        self.hint_lbl.say(text, ms)

    # ------------------------------------------------------------------ attachments
    def _attach_menu(self) -> None:
        menu = QMenu(self)
        if self.current_key != JARVIS_KEY:
            menu.addAction(glyph_icon(G["screen"]), "Screenshot of my screen", self._attach_screenshot)
            menu.addAction(glyph_icon(G["attach"]), "Photo or file\u2026", lambda: self._attach_file(images=True))
        else:
            menu.addAction(glyph_icon(G["attach"]), "File\u2026", lambda: self._attach_file(images=False))
            menu.addAction(glyph_icon(G["screen"]), "Ask about my screen",
                           lambda: self._prefill_jarvis("Look at my screen and "))
        menu.addSeparator()
        deep = menu.addAction(glyph_icon(G["globe"]), "Deep research", self._toggle_deep)
        deep.setCheckable(True)
        deep.setChecked(self.current_key in self.deep)
        pos = self.btn_plus.mapToGlobal(self.btn_plus.rect().topLeft())
        pos.setY(pos.y() - menu.sizeHint().height() - 6)
        menu.exec(pos)

    def _attach_screenshot(self) -> None:
        if not any(a["kind"] == "screen" for a in self.attachments):
            self.attachments.append({"kind": "screen", "name": "Screenshot"})
        self._fill_chips()

    def _attach_file(self, images: bool) -> None:
        patterns = "Text files (*.txt *.md *.py *.json *.csv *.log *.js *.ts *.html *.css *.yaml *.yml *.ini)"
        if images:
            patterns = "Images and text (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.txt *.md *.py *.json *.csv *.log *.js *.ts *.html *.css *.yaml *.yml *.ini)"
        paths, _ = QFileDialog.getOpenFileNames(self, "Attach", str(Path.home()), patterns)
        for p in map(Path, paths):
            suffix = p.suffix.lower()
            if suffix in IMAGE_SUFFIXES and images:
                data = image_file_b64(p)
                if data:
                    self.attachments.append({"kind": "image", "name": p.name, "data": data})
            elif suffix in TEXT_SUFFIXES:
                text = library.text_of(p)
                if not text.strip():
                    self._show_hint(f"{p.name} has no text that Pronto can read.")
                    continue
                self.attachments.append({"kind": "text", "name": p.name, "data": text, "path": str(p)})
        self._fill_chips()

    def _toggle_deep(self) -> None:
        self.deep ^= {self.current_key}
        self._fill_chips()
        self.composer.setFocus()

    def _fill_chips(self) -> None:
        clear_layout(self.chips_row)
        if self.current_key in self.deep:
            chip = QFrame()
            chip.setObjectName("chip")
            chip.setToolTip("Takes its time: reads your files, searches the web several times, then writes a full report.")
            h = QHBoxLayout(chip)
            h.setContentsMargins(10, 4, 4, 4)
            h.setSpacing(8)
            g = label(G["globe"], "smallGlyph")
            h.addWidget(g)
            h.addWidget(label("Deep research"))
            x = icon_button("close", "Turn off deep research", 22)
            x.setStyleSheet("font-size: 7pt; border-radius: 11px;")
            x.clicked.connect(self._toggle_deep)
            h.addWidget(x)
            self.chips_row.addWidget(chip)
        for a in self.attachments:
            chip = QFrame()
            chip.setObjectName("chip")
            h = QHBoxLayout(chip)
            h.setContentsMargins(10, 4, 4, 4)
            h.setSpacing(8)
            g = label(G["screen"] if a["kind"] == "screen" else G["attach"], "smallGlyph")
            h.addWidget(g)
            h.addWidget(label(a["name"][:28]))
            x = icon_button("close", f"Remove {a['name']}", 22)
            x.setStyleSheet("font-size: 7pt; border-radius: 11px;")
            x.clicked.connect(lambda _c=False, item=a: self._remove_attachment(item))
            h.addWidget(x)
            self.chips_row.addWidget(chip)
        if self.attachments or self.current_key in self.deep:
            self.chips_row.addStretch(1)
        self._update_send_button()

    def _remove_attachment(self, item: dict) -> None:
        self.attachments = [a for a in self.attachments if a is not item]
        self._fill_chips()

    # ------------------------------------------------------------------ command palette
    def open_palette(self) -> None:
        entries: list[tuple[QIcon, str, object]] = [(glyph_icon(G["compose"]), "New chat", self._new_chat)]
        for b in filter(self._offered, self.bots):
            entries.append((QIcon(mascot_pixmap(ident(b), b["color"], 20)), b["name"],
                            lambda k=f"bot:{b['id']}": self.select(k)))
        for g in self.groups:
            entries.append((glyph_icon(G["people"]), g["name"], lambda k=f"group:{g['id']}": self.select(k)))
        voice_on = self._voice_active()
        entries += [
            (glyph_icon(G["voice"]), "End voice chat" if voice_on else "Start voice chat",
             lambda: (self.select(JARVIS_KEY), self._set_voice_chat(not voice_on))),
            (glyph_icon(G["routines"]), "Routines", lambda: self.show_page("routines")),
            (glyph_icon(G["screen"]), "Computer", lambda: self.show_page("computer")),
            *([(glyph_icon(G["study"]), "Study", lambda: self.show_page("study"))] if study_offered() else []),
            (glyph_icon(G["skills"]), "Skill library", lambda: self.show_page("skills")),
            (glyph_icon(G["robot"]), "Tools & MCP", lambda: self.show_page("tools")),
            (glyph_icon(G["pages"]), "Pages", lambda: self.show_page("pages")),
            (glyph_icon(G["add"]), "New agent", self._create_agent),
            (glyph_icon(G["people"]), "New group chat", self._create_group),
            (glyph_icon(G["mic"]), f"Talk to {self._conv(JARVIS_KEY)['name']}",
             lambda: self.jarvis and self.jarvis.push_to_talk()),
            (glyph_icon(G["stop"]), "Stop everything", lambda: self.jarvis and self.jarvis.stop()),
            (glyph_icon(G["mic"]), f"Turn microphone {'off' if settings.mic_enabled else 'on'}",
             lambda: settings.set("mic_enabled", not settings.mic_enabled)),
            (glyph_icon(G["screen"]), f"Turn screen awareness {'off' if settings.screen_enabled else 'on'}",
             lambda: settings.set("screen_enabled", not settings.screen_enabled)),
            (glyph_icon(G["info"]), "Show or hide details", self._toggle_inspector),
        ]
        CommandPalette(self, entries).open_over(self)

    # ------------------------------------------------------------------ sending
    def _is_busy(self) -> bool:
        if self.current_key in self.busy:
            return True
        return self.current_key == JARVIS_KEY and self.jarvis is not None and self.jarvis_status not in IDLE_STATES

    def _update_send_button(self) -> None:
        has_text = bool(self.composer.toPlainText().strip()) or bool(self.attachments)
        is_jarvis = self.current_key == JARVIS_KEY
        fill = LOOKS.get(settings.app_palette, LOOKS["black"])[4]
        if is_jarvis and not has_text:
            voice_on = self._voice_active()
            self.btn_primary.set_kind("voice", fill)
            self.btn_primary.set_live(voice_on)
            self.btn_primary.setToolTip("End voice chat" if voice_on else "Start voice chat")
            self.btn_primary.setEnabled(True)
        else:
            self.btn_primary.set_kind("send", fill)
            self.btn_primary.set_live(False)
            self.btn_primary.setToolTip("Send")
            self.btn_primary.setEnabled(has_text and self.current_key not in self.busy)
        self.btn_stop.setVisible(self._is_busy())

    def _primary_clicked(self) -> None:
        if self.btn_primary.kind == "voice":
            self._set_voice_chat(not self._voice_active())
        else:
            self._send()

    def _stop_current(self) -> None:
        if self.current_key in self.busy:
            self.cancel.add(self.current_key)
        elif self.current_key == JARVIS_KEY:
            self.jarvis and self.jarvis.stop()

    def _toggle_think(self, on: bool) -> None:
        key = self.current_key
        if on:
            self.deep.add(key)
        else:
            self.deep.discard(key)
        self._update_think_button()

    def _update_think_button(self) -> None:
        if hasattr(self, "btn_think"):
            on = self.current_key in self.deep
            self.btn_think.blockSignals(True)
            self.btn_think.setChecked(on)
            self.btn_think.blockSignals(False)

    _last_was_file_job = False
    _to_remember = ""        # a request the agent loop is answering in Pronto's own chat

    def _about_a_password(self, key: str, text: str) -> bool:
        """Passwords are handled here, before anything reaches a model, the chat file or Pronto's memory."""
        def say(asked: str, answer: str) -> None:
            self.composer.clear()
            self._append(key, {"role": "user", "content": asked})
            self._append(key, {"role": "assistant", "content": answer})

        # "Add a login page" is work for the Coder, not a login to remember.
        if vault.wants_to_keep(text) and (not is_coder(self._conv(key)) or vault.holds_password(text)):
            found = vault.parts_of(text)
            site = self._login_dialog(**found)
            if site:
                say(f"Remember my login for {site}.", f"Saved. Your {site} login is encrypted on this PC, and I never put it in a chat or show it to the model. "
                                                      f"Ask \u201ccopy my {site} password\u201d when you need it.")
            return True
        login = vault.asks_for_password(text)
        if login is None:
            return False
        try:
            self._copy_secret(vault.password(login["id"]))
        except (OSError, ValueError):
            say(text, f"Windows can't open your {login['site']} login. It was probably saved on another PC or under another Windows account, so save it again.")
            return True
        who = f" for {login['user']}" if login["user"] else ""
        say(text, f"Your {login['site']} password{who} is on the clipboard. Paste it where you need it; I clear it in 30 seconds.")
        return True

    @staticmethod
    def _copy_secret(secret: str) -> None:
        """Copy without leaving it in Windows' clipboard history or sending it to other devices, and clear it again."""
        board, data = QApplication.clipboard(), QMimeData()
        data.setText(secret)
        for name in ("ExcludeClipboardContentFromMonitorProcessing", "CanIncludeInClipboardHistory", "CanUploadToCloudClipboard"):
            data.setData(f'application/x-qt-windows-mime;value="{name}"', b"\0\0\0\0")
        board.setMimeData(data)
        QTimer.singleShot(30_000, lambda: board.clear() if board.text() == secret else None)

    def _login_dialog(self, site: str = "", user: str = "", password: str = "") -> str:
        """The form for a saved login. Returns the site when it was saved."""
        dlg = Sheet(self)
        dlg.setWindowTitle("Save a login")
        dlg.setMinimumWidth(440)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(8)
        lay.addWidget(label("Save a login", "h2"))
        lay.addWidget(label("Encrypted with your Windows account and kept on this PC. Use the website address, such as netflix.com, if Pronto should be able to sign in there.",
                            "caption", wrap=True))
        fields = []
        for title, value in (("Website or name", site), ("User name or email", user), ("Password", password)):
            box = QLineEdit(value)
            lay.addWidget(QLabel(title))
            lay.addWidget(box)
            fields.append(box)
        fields[2].setEchoMode(QLineEdit.EchoMode.Password)
        peek = QCheckBox("Show the password")
        peek.toggled.connect(lambda on: fields[2].setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password))
        lay.addWidget(peek)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel, ok = QPushButton("Cancel"), QPushButton("Save login")
        ok.setObjectName("primary")
        ok.setDefault(True)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)
        cancel.clicked.connect(dlg.reject)
        saved: list[str] = []

        def submit() -> None:
            try:
                vault.save(fields[0].text(), fields[1].text(), fields[2].text())
            except (OSError, ValueError) as e:
                Box.warning(dlg, "Save a login", str(e))
                return
            saved.append(vault.clean_site(fields[0].text()))
            dlg.accept()

        ok.clicked.connect(submit)
        dlg.exec()
        return saved[0] if saved else ""

    def _send(self) -> None:
        text = self.composer.toPlainText().strip()
        key = self.current_key
        if not text and not self.attachments:
            return
        if key in self.busy:
            return
        if text and self._about_a_password(key, text):
            return
        if is_coder(self._conv(key)) and coder.not_a_project(self._conv(key).get("project") or "?") and not self._choose_project():
            return
        mine = self._conv(key)
        if is_coder(mine) and any(is_coder(b) and b is not mine and f"bot:{b['id']}" in self.busy and b.get("project") == mine.get("project") for b in self.bots):
            self._show_hint("Another Coder chat is working in this project. Wait until it is done, or two jobs would change the same files.")
            return
        if is_coder(self._conv(key)) and any(a["kind"] != "text" for a in self.attachments):
            self._show_hint("The Coder reads text files, not pictures. Describe what you want instead.")
            return
        typed = text
        files = [a for a in self.attachments if a["kind"] == "text"]
        # A long file stays where it is, and each answer reads what it needs from it. In the chat it would be hundreds of pages.
        long_files = [a["path"] for a in files if len(a["data"]) > 12_000 and a.get("path")] if not is_coder(self._conv(key)) else []
        files = [a for a in files if a.get("path") not in long_files]
        if long_files:
            text = (text or "Read this file and tell me what is in it.") + "\n\n" + "\n".join(f"\U0001f4ce {Path(f).name}" for f in long_files)
            typed = typed or "Summarize this file."
        if files:
            text = (text + "\n\n" if text else "") + "\n\n".join(f"{a['name']}:\n```\n{a['data']}\n```" for a in files)
        deep = key in self.deep
        # A typed file job goes to the agent loop, which checks every change on disk; chat, voice and pictures stay with the runtime.
        file_job = key == JARVIS_KEY and bool(typed) and not any(a["kind"] in ("image", "screen") for a in self.attachments) and (pc_tools.is_file_job(
            typed, after_file_job=self._last_was_file_job) or mcp_client.manager.about(typed) or pc_tools.needs_agent(typed) or bool(long_files))
        if key == JARVIS_KEY:
            self._last_was_file_job = file_job
        if key == JARVIS_KEY and not deep and not file_job:
            if self.jarvis is None:
                self._show_hint(f"{self._conv(key)['name']} isn't running. Open Pronto from its shortcut.")
                return
            pictures = [a["data"] for a in self.attachments if a["kind"] == "image"]
            if any(a["kind"] == "screen" for a in self.attachments):
                shot = capture_screen_b64()
                if shot:
                    pictures.append(shot)
            if pictures:
                from openpronto.phone import phone_share

                phone_share.add_pending_images(pictures)
                text = text or "What is in this picture?"
            self.composer.clear()
            self.attachments = []
            self._fill_chips()
            if pictures or not skills.added():
                self.jarvis.send_text(text)  # the runtime echoes it back as a user_text event
                return
            # Whether one of the user's skills fits is asked of a model, so not in the window's own thread.
            threading.Thread(target=lambda: self.skill_checked.emit(key, text, typed, bool(skills.fitting(typed, closer=skills.CLEARLY))), daemon=True).start()
            return
        images = [a["data"] for a in self.attachments if a["kind"] == "image"]
        wants_screen = any(a["kind"] == "screen" for a in self.attachments)
        names = [a["name"] for a in self.attachments if a["kind"] != "text"]
        shown = text or "(attachment)"
        if names:
            shown += "\n\n" + " \u00b7 ".join(f"\U0001f4ce {n}" for n in names)
        self.composer.clear()
        self.attachments = []
        self._fill_chips()
        self._append(key, {"role": "user", "content": shown} | ({"typed": typed, "private": True} if shown != typed else {}) | ({"files": long_files} if long_files else {}))
        _typed[shown] = typed  # an attached file can't approve anything
        if key == JARVIS_KEY:
            self._to_remember = text
        target = self._run_group if key.startswith("group:") else self._run_persona

        def run() -> None:
            imgs = list(images)
            if wants_screen:
                shot = capture_screen_b64()
                if shot:
                    imgs.append(shot)
            target(key, text, imgs, deep)

        threading.Thread(target=run, daemon=True).start()

    def _on_skill_checked(self, key: str, text: str, typed: str, fits: bool) -> None:
        if not fits or key in self.busy:
            self.jarvis.send_text(text)
            return
        self._last_was_file_job = True
        self._append(key, {"role": "user", "content": text})
        _typed[text] = typed
        self._to_remember = text
        threading.Thread(target=self._run_persona, args=(key, text, []), daemon=True).start()

    def _history(self, conv: dict, group: bool, limit: int = 0) -> list[dict]:
        """The messages for a model, all of them or the latest ``limit``. What starts with "_" is for Pronto's own code and is not sent."""
        out = []
        for m in conv["messages"][-limit:]:
            content = pc_tools.without_footers(m["content"]) if m["role"] == "assistant" else m["content"]
            out.append({"role": "assistant" if group and m["role"] != "user" else m["role"], "content": f"{m.get('sender', '')}: {content}" if group and m["role"] != "user" else content}
                       | ({"_private": True} if m.get("private") else {}) | ({"_typed": m["typed"]} if "typed" in m else {})
                       | {f"_{k}": m[k] for k in ("files", "ts") if k in m})
        return out

    def _stream(self, key: str, bot: dict, system: str, history: list[dict], images: list[str],
                sender_label: str | None = None, deep: bool = False, routine_state: dict | None = None) -> str:
        """Answer one request with the strategy in the active agent profile."""
        from openpronto.chat import agent_profile

        profile = agent_profile.active()
        # The newest messages go to the model as they are. Of the ones before it gets notes, and the passages that fit this request.
        everything = history
        old, history = recall.window(history, recall.room_for(pc_tools.effective_ctx()))
        said_before, looked_at = "", []
        if old:
            wanted = next((str(m.get("_typed", m.get("content")) or "") for m in reversed(history) if m.get("role") == "user"), "")
            said_before, looked_at = recall.earlier(old, _typed.get(wanted, wanted)[:2000], max(300, pc_tools.effective_ctx() // 16), str(history[-2].get("content") or "") if len(history) > 1 else "")
            conv = self._conv(key) if key.startswith("group:") else bot
            bot = {**bot, "_before": {"said": said_before, "notes": recall.notes_text(conv) if recall.noted(conv, everything) else "",
                                     "all": recall.transcript(old) if recall.about_the_whole_chat(_typed.get(wanted, wanted)) else ""}}
        trust = trust_of([*looked_at, *history])           # one for all passes: a later pass also sees what an earlier one wrote
        trust.private = trust.private or key in _private

        def turn(turn_bot: dict, turn_history: list[dict], label: str | None = None) -> str:
            return self._stream_once(key, turn_bot, system, turn_history, images if turn_history is history else [],
                                     label or sender_label, deep, routine_state, profile, trust)

        last_user = next((m.get("content", "") for m in reversed(history) if m.get("role") == "user"), "")
        checked = profile["strategy"] == "verified" or (profile["strategy"] == "single" and pc_tools.routing_settings()["check_work"])
        if (checked and bot.get("pc_access", True) and not deep and not images and not key.startswith("group:")
                and not cloud_brain.active() and not resource_monitor.monitor.paused and (folders := work_loop.fits(_typed.get(last_user, last_user)))):
            model, _label, offload = pc_tools.pick_model(last_user, bot.get("model") or pc_tools.chat_model())
            ctx = pc_tools.effective_ctx()
            if not offload:
                model, ctx, _note = resource_monitor.monitor.effective_model(model)
            sender = sender_label or bot["name"]
            self.stream_started.emit(key, bot["id"], sender)
            stopped = lambda: key in self.cancel  # noqa: E731
            answer, shown, _report = agent_profile.run_verified(
                bot, history, turn, folders, work_loop.asker(model, ctx, stopped), stopped, lambda text: self.stream_chunk.emit(key, f"*{text}\u2026*"))
            self.stream_finished.emit(key, bot["id"], sender, shown)
            return answer
        return agent_profile.run_strategy(profile["strategy"] if bot.get("pc_access", True) and not deep else "single",
                                          bot, history, turn, stopped=lambda: key in self.cancel)

    def _stream_once(self, key: str, bot: dict, system: str, history: list[dict], images: list[str],
                     sender_label: str | None, deep: bool, routine_state: dict | None, profile: dict, trust: pc_tools.Trust | None = None) -> str:
        """One agent turn: the model may call PC and web tools (many times in deep research) before it answers."""
        sender = sender_label or bot["name"]
        # Set when this turn is one pass of a longer check-and-repair run (see agent_profile.run_verified).
        stage = bot.get("_stage")

        def start() -> None:
            if stage is None or not stage.get("started"):
                self.stream_started.emit(key, bot["id"], sender)
            if stage is not None:
                stage["started"] = True

        def finish(message: str) -> None:
            if stage is None:
                self.stream_finished.emit(key, bot["id"], sender, message)
            else:
                stage["shown"] = message        # the run shows one answer, after its last pass

        if resource_monitor.monitor.paused:
            msg = "Pronto is paused. Click **Resume** in the sidebar to continue."
            start()
            finish(msg)
            return msg
        default_model = bot.get("model") or pc_tools.chat_model()
        last_user = next((m.get("content", "") for m in reversed(history) if m.get("role") == "user"), "")
        typed = _typed.get(last_user, last_user)
        trust = trust or trust_of(history)
        trust.private = trust.private or bool(images)
        from openpronto.safety.safety_gate import gate

        gate.new_turn()
        if stage is not None and stage.get("request"):
            stage["request"].resume()
        else:
            asked = file_guard.start_request([_typed.get(m.get("content", ""), "") for m in history if m.get("role") == "user"] + [typed], unattended=bool((routine_state or {}).get("routine")))
            asked.looked += [Path(f) for f in (routine_state or {}).get("files", [])]
            asked.looked += [Path(f) for m in history for f in m.get("_files") or []]        # attached by the user: reading it again needs no question
            if stage is not None:
                stage["request"] = asked
        use_cloud = cloud_brain.active() and not images
        stays = use_cloud and cloud_brain.keeps_private()       # then private text goes to the model on this PC
        if stays and trust.private:
            use_cloud = False
        if use_cloud:
            model, task_label, should_offload = default_model, "", False
        else:
            model, task_label, should_offload = pc_tools.pick_model(last_user, default_model, deep=deep)
            if images:
                seeing = pc_tools.model_that_can_see(model)
                if seeing is None:
                    msg = ("None of your installed models can see images. Install one, such as qwen2.5vl:3b (about 3 GB), "
                           "in Tools & MCP, and I'll use it by myself.")
                    start()
                    finish(msg)
                    return msg
                model = seeing
        eff_ctx = pc_tools.effective_ctx()
        res_note = ""
        if not use_cloud and not deep and not should_offload:
            model, eff_ctx, res_note = resource_monitor.monitor.effective_model(model)
        start()
        capabilities = None
        if not use_cloud:
            try:
                capabilities = pc_tools._ollama("/api/show", {"model": model}).get("capabilities")
            except Exception:
                pass
        if (not use_cloud and bot.get("pc_access", True) and isinstance(capabilities, list)
                and "tools" not in capabilities):
            try:
                available = pc_tools._ollama("/api/tags").get("models", [])
                candidates = sorted((m for m in available if m.get("name") and "embed" not in m["name"].lower()
                                     and not net_policy.is_remote_model(m)),
                                    key=lambda m: int(m.get("size") or float("inf")))
                for candidate in candidates:
                    name = candidate["name"]
                    caps = pc_tools._ollama("/api/show", {"model": name}).get("capabilities")
                    if isinstance(caps, list) and "tools" in caps and (not images or "vision" in caps):
                        model, capabilities = name, caps
                        res_note = f"Using {name} for tool support"
                        break
            except Exception:
                pass
        if images and (not isinstance(capabilities, list) or "vision" not in capabilities):
            msg = ("I can't verify this model supports images." if capabilities is None else
                   "This model can't interpret images. Choose a vision-capable model in Settings.")
            finish(msg)
            return msg
        if isinstance(capabilities, list) and "tools" not in capabilities and bot.get("pc_access", True):
            from openpronto.tools.actions_mcp import explicit_action_request
            if explicit_action_request(typed):
                msg = "This model can chat, but it can't use tools. Choose a tool-capable model in Settings for that task."
                finish(msg)
                return msg
        steps: list[str] = []
        record = Turn(bot.get("name", "Pronto"), vault.masked(typed), model)
        if res_note:
            steps.append(res_note)
            self.stream_chunk.emit(key, f"*{res_note}\u2026*")
        if should_offload:
            steps.append(f"Loading {model} ({task_label})")
            self.stream_chunk.emit(key, f"*{steps[-1]}\u2026*")
            pc_tools.make_room_for_research(model)
        from openpronto.models import hw_setup
        weak_pc = hw_setup.is_weak_pc()
        use_tools = bot.get("pc_access", True) and (not isinstance(capabilities, list) or "tools" in capabilities)
        parts = [system.strip()]
        if use_tools:
            parts.append(pc_tools.TOOLS_PROMPT.format(home=Path.home(), workspace=pc_tools.DEFAULT_WORK_DIR))
            if self.jarvis is not None:
                parts.append("Use computer_task only if the user asks you to control their computer or the task actually requires visible desktop interaction. Prefer your ordinary tools when they can do the job. This operates the user's shared PC, not a separate computer, and runs in the background; do not claim it finished before its result is reported.")
            if weak_pc:
                parts.append(pc_tools.WEAK_PC_CONTROL_PROMPT)
            if deep:
                parts.append(pc_tools.DEEP_RESEARCH_PROMPT)
        from openpronto.chat.brain import wants_detail
        detail = wants_detail(typed, settings.reply_style)
        # The way of talking is for talking. With it in a job, the model wrote mail replies into the chat instead of saving drafts (15 of 20 done, against 20 of 20).
        job = use_tools and ((key == JARVIS_KEY and not deep) or pc_tools.is_file_job(typed) or bool(mcp_client.manager.about(typed)))
        parts.append("Answer completely with runnable code and explanation when requested. Avoid filler." if detail else
                     "Keep everyday replies concise. Use Markdown when it helps." if job else chat_context.TALK_IN_CHAT)
        if not job and chat_context.is_serious(typed):
            parts.append(chat_context.SERIOUS)
        if key == JARVIS_KEY and (deep or chat_context.asks_about_before(typed)):
            known = self._chat_background(typed)
            if known:
                trust.private = True
                parts.append("From earlier in this chat and from past chats (background, use it only if it fits):\n" + known)
        learned = past_jobs().like(typed) if job and settings.remember_chats and stage is None else []
        if learned:
            parts.append("From earlier jobs like this one on this PC (background; the request decides what to do):\n" + "\n".join(f"- {one}" for one in learned))
            record.step("check", "Remembered from earlier jobs", "\n".join(learned))
        before = bot.get("_before") or {}
        if before.get("notes"):
            parts.append(before["notes"])
        skill, picked = skill_library.asked_for(typed) if stage is None or not stage["more"] else None, False
        if skill is None and stage is None and use_tools and not use_cloud:
            skill = skill_library.choose(typed, model, eff_ctx)
            if skill and (tried := past_jobs().retired().get(f"skill:{skill['name']}")):
                record.step("check", f"Left out the skill {skill['name']}", f"It was used for {tried[0]} jobs and {tried[1]} of them got finished. Name it in your request to use it anyway.")
                skill = None
            picked = bool(skill)
        if skill is None and stage is None and use_tools and not use_cloud and not (routine_state or {}).get("routine"):
            offer = getattr(self, "_offer_skill", None)           # a stand-in for the window may not have it
            skill = offer(bot, key, typed, model, eff_ctx, record) if offer else None
        if skill:
            parts.append(skill_library.guide(skill, int(eff_ctx * 1.4), typed))
            steps.append(f"Using the skill {skill['name']}")
            record.step("check", steps[-1])
        idea = use_tools and pc_tools.is_idea(typed)
        if idea:
            parts.append(pc_tools.IDEA_PROMPT)
        parts.append(chat_context.today())
        msgs = [{"role": "system", "content": "\n\n".join(p for p in parts if p)}]
        text_room = 60_000 if use_cloud else int(eff_ctx * 0.4)
        wish = typed if len(typed) < 2000 else f"{typed[:600]}\n{typed[-900:]}"        # a long text pasted with the question before or after it

        def ask_once(question: str) -> str:
            body = {"model": model, "messages": [{"role": "user", "content": question}], "stream": False, "think": False, "options": {"num_ctx": eff_ctx, "num_predict": 900, "temperature": 0}}
            return "".join(c.get("message", {}).get("content", "") for c in cloud_brain.chat_stream(body, False))

        def in_room(long: str, room: int, now: bool, what: str = "text") -> str:
            """A text that is too long for the model: read part by part when the request is about all of it, else what fits the request."""
            if pc_tools.rough_tokens(long) <= room:
                return long
            if now and not use_cloud and recall.about_all_of_it(wish):
                steps.append(f"Reading all of a long {what}")

                def progress(line: str) -> None:
                    self.stream_chunk.emit(key, f"*{line}\u2026*")

                got = recall.read_through(long, wish, ask_once, int(eff_ctx * 0.6), progress, lambda: key in self.cancel)
                record.step("check", steps[-1], got)
                if pc_tools.rough_tokens(got) > room:
                    got = recall.fit(got, wish, room, "set of notes")
                return f"[Notes from reading the whole {what} part by part]\n{got}"
            return recall.fit(long, wish, room, what)

        for i, m in enumerate(history):
            entry = {k: v for k, v in m.items() if not k.startswith("_")}
            newest = i == len(history) - 1
            if pc_tools.rough_tokens(str(entry.get("content") or "")) > text_room // (1 if newest else 3):
                entry["content"] = in_room(str(entry["content"]), text_room // (1 if newest else 3), newest, "message")
            for f in m.get("_files") or []:
                words_in = library.text_of(Path(f)) or "(This file can't be read: it was moved or deleted, or it has no text in it. Say that to the user. Don't guess what was in it.)"
                entry["content"] += f"\n\n{Path(f).name} ({f}):\n" + in_room(words_in, max(400, text_room // len(m["_files"]) // (1 if newest else 3)), newest, "file")
            if images and i == len(history) - 1 and m["role"] == "user":
                entry["images"] = images
            msgs.append(entry)
        if use_tools and not images and not key.startswith("group:") and pc_tools.wants_change(typed):
            msgs[1:] = pc_tools.clean_start(msgs[1:], _made.get(key, []))
        where = pc_tools.known_folders(last_user) if use_tools else ""
        if use_tools and (git_info.ASKS.search(typed) or pc_tools.classify_task(typed) == "coding"):
            for place in pc_tools._existing_paths(typed)[:1]:
                state_now = git_info.one_line(place)
                trust.private = trust.private or bool(state_now)
                where = "\n".join(p for p in (where, f"({state_now})" if state_now else "") if p)
            project = (self._bot(CODER_ID) or {}).get("project") or ""
            if git_info.about_project(typed) and project and not pc_tools._existing_paths(typed):
                where = "\n".join(p for p in (where, f"(My project folder is {project})") if p)
        if use_tools and pc_tools.wants_code_run(typed) and not pc_tools.names_existing_path(typed):
            # The 8B model saved a script and ran it with PowerShell instead, which asked for approval eight times.
            where = "\n".join(p for p in (where, "(Give the code you write straight to run_code. It needs no file and no approval.)") if p)
        if settings.look_up_facts and not deep and not images and (stage is None or not stage["more"]) and howto.fact_question(typed) and howto.may_look_up():
            steps.append("Looking it up on Wikipedia")
            self.stream_chunk.emit(key, f"*{steps[-1]}\u2026*")
            known, source = asyncio.run(howto.facts_for(typed))
            record.step("tool", "Wikipedia", source or "Nothing found", ok=bool(source))
            where = "\n".join(p for p in (where, known) if p)
        where = "\n".join(p for p in (where, chat_context.the_time(typed)) if p)
        if before and not before.get("said") and not before.get("all") and chat_context.asks_about_self(typed):
            where = "\n".join(p for p in (where, chat_context.NEVER_SAID) if p)
        if before.get("all"):
            told = in_room(before["all"], int(eff_ctx * 0.3), True, "chat")
            where = "\n\n".join(p for p in (where, f"(The earlier part of this chat, which you can't see any more:\n{told})") if p)
        elif before.get("said"):
            where = "\n\n".join(p for p in (where, f"(Background, word for word from earlier in this chat:\n{before['said']})") if p)
            if stage is None or not stage["more"]:
                record.step("check", "Looked back in this chat", before["said"])
        if where and msgs[-1].get("role") == "user":
            msgs[-1] = {**msgs[-1], "content": f"{msgs[-1]['content']}\n\n{where}"}
        long_task = use_tools and not deep and pc_tools.is_long_task(typed)
        # Where figures about files may come from. Earlier answers don't count: one of them may have been wrong.
        seen_text = [str(m.get("content") or "") for m in msgs if m.get("role") == "user"]
        asked = len(msgs) - 1
        repairing = bool(stage and stage["more"])
        msgs += stage["more"] if repairing else []
        sent_to_read = did_read = stiff_told = left_told = False
        budget = 40 if deep else pc_tools.LONG_TASK_ROUNDS if long_task else min(8, profile["max_rounds"]) if repairing else profile["max_rounds"]
        web_results: list[str] = []
        files_read: list[str] = []
        reminders, still_missing, prompt_tokens, reply_errors, length_reminders = 0, None, 0, 0, 0
        allowed = bot.get("tools")         # a bot can be limited to some tools; None means all
        if idea:
            allowed = [t for t in pc_tools.IDEA_TOOLS if allowed is None or t in allowed]
        recent = "\n".join(str(m.get("content") or "")[:300] for m in [m for m in history if m.get("role") == "user"][-3:-1])
        tools = [t for t in pc_tools.tools_for(last_user, "lean" if eff_ctx < 4096 else profile["tools"], recent)
                 if allowed is None or t["function"]["name"] in allowed]

        def shown(answer: str) -> str:
            if not steps:
                return answer
            trail = steps[-4:] if answer else steps[-6:]
            head = "\n".join(f"*{s}\u2026*" for s in trail)
            return f"{head}\n\n{answer}" if answer else head

        full, nudges = "", 0
        service = use_tools and any(t["function"]["name"].startswith("mcp__") for t in tools) and mcp_client.manager.about(typed)
        tool_nudge = use_tools and bool(tools) and (service or pc_tools.names_existing_path(last_user))
        recovering = False
        attempted_actions = set()
        outcomes: dict[tuple, int] = {}
        misses: dict[str, int] = {}    # searches of one folder that found nothing
        ran_out = False
        before: dict[Path, str] = {}    # the files this job changed, as they were
        off_told, same_again = 0, 0
        kept_answer = ""              # the answer it had written when the disk was checked: "OK" after that means it stands
        sure_of, doubted = "", None         # what it said when its moves were done and looked right, and the round in which it was asked about more of them
        approve_all = (stage or {}).get("approve_all") or file_guard.ApproveAll()
        changes: list[tuple[str, str, str]] = []     # every step meant to change something: (tool, what, why it failed or "")
        began = time.time()
        checked_claims = False
        unapproved: list[str] = []       # steps that needed a yes and got none
        flown: list[str] = []            # steps Autopilot said yes to
        strangers = False                # text from the web, mail or a service was read for this answer
        asked_new = pc_tools.files_to_create(typed) if use_tools and not long_task and not deep else []
        asked_reminded = False
        new_things = 0                # steps in a row that worked and brought something not seen before
        went_quiet = 0                # empty replies in the middle of a job
        places: list[Path] = []        # where this turn changed something
        opened: set[Path] = set()      # files this turn read
        points_asked = links_asked = looked_back = sum_checked = used_calculate = ran_command = told_denied = step_named = False
        asked_to_act = repairing        # a repair may find that nothing is wrong after all
        looks, seen_at_look = 0, (0, 0)
        gone: set[Path] = set()        # moved or deleted this turn, so missing there is right
        wants_change = pc_tools.wants_change(typed)

        noted = len(msgs)
        used: list[str] = []            # the tools of this turn, in order
        skill_library.begin(skill, stage, lambda: key in self.cancel)       # from here on, only what the skill in use may do

        given: dict[int, dict] = {}     # what each change in a connected service was called with

        def unfinished() -> list[tuple[str, str, str]]:
            """Failed changes that no later working step of the same kind made up for."""
            last_ok = {tool: i for i, (tool, _what, why) in enumerate(changes) if not why}
            # One saved draft doesn't make up for a failed one to somebody else, so in a service the two must be about the same thing.
            left = [(i, c) for i, c in enumerate(changes) if c[2] and i > last_ok.get(c[0], -1)
                    or c[2] and i in given and not any(not later[2] and later[0] == c[0] and pc_tools.same_step(given[i], given.get(j, {})) for j, later in enumerate(changes) if j > i)]
            # A refused overwrite, then the line added to the same file: that is done
            return [c for i, c in left if not (c[0] == "write_file" and any(
                tool in ("append_text", "edit_file") and not why and what.split(" ")[-1] == c[1].split(" ")[-1] for tool, what, why in changes[i + 1:]))]
        try:
            extra_rounds, reviews_code = 0, False
            rethink = False                 # something is visibly wrong with the result: without a thought, the model writes the same again
            ahead = work_loop.look_ahead(typed) if use_tools and not (repairing or use_cloud or deep or images or long_task or skill) and (stage is not None or pc_tools.is_file_job(typed)) else []
            ahead = [c for c in ahead if any(t["function"]["name"] == c["function"]["name"] for t in tools)]
            for round_no in range(budget + 2 + MORE_ROUNDS):
                if round_no >= budget + 2:
                    break
                # What Pronto's own checks told the model since the last reply, and the draft they were about.
                for m in msgs[noted:]:
                    if m.get("role") == "user":
                        record.step("check", str(m.get("content") or ""))
                    elif m.get("role") == "assistant" and not m.get("tool_calls"):
                        record.step("thought", str(m.get("content") or ""), "A draft, not shown as the answer")
                noted = len(msgs)
                if not use_cloud:
                    pc_tools.enforce_vram_budget(model)
                if prompt_tokens > 0.6 * eff_ctx and pc_tools.trim_old_results(msgs):
                    prompt_tokens = 0
                if stays and use_cloud and (trust.private or learned):
                    use_cloud = False
                    model, task_label, should_offload = pc_tools.pick_model(last_user, default_model, deep=deep)
                    if should_offload:
                        pc_tools.make_room_for_research(model)
                    elif not deep:
                        model, eff_ctx, res_note = resource_monitor.monitor.effective_model(model)
                    try:
                        capabilities = pc_tools._ollama("/api/show", {"model": model}).get("capabilities")
                    except Exception:
                        capabilities = None
                    use_tools = use_tools and (not isinstance(capabilities, list) or "tools" in capabilities)
                    pc_tools.enforce_vram_budget(model)
                body = {"model": model, "messages": msgs, "stream": True,
                        "options": {"num_ctx": eff_ctx}}
                if not use_cloud and not deep and "thinking" in (capabilities or []) and (profile["think"] == "off" or profile["think"] == "auto" and pc_tools.acts_first(
                        model, typed, use_tools, repairing or reviews_code or rethink or bool(unfinished()) or str(msgs[-1].get("content") or "").startswith("The code failed"))):
                    body["think"] = False
                elif (profile["think"] == "low" or fit.tested(model).get("think") == "low") and not use_cloud and not deep and model.lower().startswith("gpt-oss"):
                    body["think"] = "low"        # the only family here with levels; others think or don't
                if profile["temperature"] is not None:
                    body["options"]["temperature"] = profile["temperature"]
                if detail:
                    body["options"]["num_predict"] = 4096 if use_cloud else -1
                else:
                    # Small models sometimes never stop. Thinking counts too, so models that think get more room.
                    body["options"]["num_predict"] = 8192 if long_task else 4096 if use_cloud or "thinking" in (capabilities or []) else 2048
                if deep or should_offload:
                    body["keep_alive"] = "10m"
                if recovering and not use_cloud and model.lower().startswith("gpt-oss"):
                    body["think"] = "low"
                    if not detail:
                        body["options"]["num_predict"] = 1024
                if use_tools and round_no < budget and not recovering:
                    body["tools"] = skill_library.offered(tools, allowed)
                    if self.jarvis is not None and allowed is None and not skill_library.refusal("computer_task"):
                        body["tools"] = list(body["tools"]) + [pc_tools._fn(
                            "computer_task", "Start a visible desktop task using Pronto's shared computer operator. The task runs in the background.",
                            {"goal": {"type": "string"}}, ["goal"])]
                if use_cloud:
                    body["_held"] = [kind for kind, there in (("text from files, mail or services", trust.private), ("notes", learned)) if there]
                else:
                    pc_tools.keep_request_in_room(msgs, asked, eff_ctx, body.get("tools") or [], wish)
                text, thinking, calls, last, done_reason = "", "", [], 0.0, ""
                reviews_code = rethink = False  # thought about once, right after it was written
                try:
                    for chunk in [{"message": {"tool_calls": ahead}}] if ahead and round_no == 0 else cloud_brain.chat_stream(body, use_cloud):
                        if key in self.cancel:
                            break
                        if "fallback" in chunk:
                            use_cloud = False
                            steps.append(f"{chunk['fallback']} Answering on this PC")
                            self.stream_chunk.emit(key, shown(""))
                            continue
                        msg = chunk.get("message") or {}
                        done_reason = chunk.get("done_reason") or done_reason
                        if chunk.get("done"):
                            record.spoke(chunk)
                        prompt_tokens = (chunk.get("prompt_eval_count") or 0) + (chunk.get("eval_count") or 0) or prompt_tokens
                        calls += msg.get("tool_calls") or []
                        text += msg.get("content") or ""
                        thinking += msg.get("thinking") or ""
                        now = time.monotonic()
                        if text and now - last > 0.04:
                            self.stream_chunk.emit(key, shown(text))
                            last = now
                except cloud_brain.ReplyError as e:
                    # A reply Ollama can't read, often a broken tool call, should not end the job.
                    reply_errors += 1
                    if reply_errors > 3 or key in self.cancel:
                        raise
                    logging.getLogger("jarvis.workspace").warning("unreadable reply from %s, trying again: %s", model, e)
                    msgs.append({"role": "user", "content": (
                        "Your last reply could not be read, so nothing from it happened. Continue with one small step: "
                        "a single tool call with complete, valid arguments. Every text in them needs its quotes, also each one in a list.")})
                    continue
                if text and not calls and body.get("tools") and not use_cloud:
                    calls = pc_tools.calls_in_text(text, {t["function"]["name"] for t in body["tools"]})
                    text = "" if calls else text
                text = pc_tools.unleaked(text)
                record.step("thought", thinking or (text if calls else ""))
                full = text
                if long_task and not calls and not recovering and key not in self.cancel and round_no < budget - 1:
                    # Do not take "finished" at its word while files the user asked for are missing.
                    missing = pc_tools.missing_files(typed)
                    short = [] if missing else pc_tools.short_files(typed)
                    progress = (missing, short, len(steps))
                    reminders = reminders + 1 if progress == still_missing else 0
                    still_missing = progress
                    if short and length_reminders < 3:
                        length_reminders += 1
                        msgs.append({"role": "assistant", "content": text or "I'm continuing."})
                        msgs.append({"role": "user", "content": (
                            f"Almost finished, but {'; '.join(short)}. Read it, add the missing detail from the real data, not filler, "
                            "and save the complete file again.")})
                        self.stream_chunk.emit(key, shown(""))
                        continue
                    if missing and reminders < 4:
                        msgs.append({"role": "assistant", "content": text or "I'm continuing."})
                        msgs.append({"role": "user", "content": (
                            f"Not finished. These files from my request don't exist yet: {', '.join(missing[:12])}. "
                            + ("Don't describe what you will do. " if reminders else "") +
                            f"Create {missing[0]} now with your tools, then continue with the rest.")})
                        self.stream_chunk.emit(key, shown(""))
                        continue
                if kept_answer and not calls and text.strip() and pc_tools.IS_OK.fullmatch(text.strip().splitlines()[-1]):       # it may talk the check through first
                    text = full = kept_answer
                    self.stream_chunk.emit(key, shown(text))
                if not calls:
                    kept_answer = ""
                if text.strip() and not calls and done_reason == "length":
                    full = text + "\n\n*Stopped at the length limit. Say \u201ccontinue\u201d for more.*"
                    break
                if key in self.cancel or recovering:
                    break
                if tool_nudge and not calls and round_no == (1 if ahead else 0):
                    # Small models often claim they can't open files while holding the tools to do it.
                    tool_nudge = False
                    msgs.append({"role": "assistant", "content": text})
                    msgs.append({"role": "user", "content": pc_tools.SERVICE_NUDGE if service else pc_tools.TOOL_NUDGE})
                    self.stream_chunk.emit(key, shown(""))
                    continue
                if calls and same_again < 2 and round_no >= budget - 1 and extra_rounds < MORE_ROUNDS and (new_things >= 3 and not repairing or len(changes) >= 3 and not any(c[2] for c in changes[-3:])):
                    # Out of steps in the middle of a job that is going well, such as reading or moving files one at a time: carry on rather than
                    # stop half way and have the model describe the rest as done.
                    budget += 4
                    extra_rounds += 4
                if not calls and not text.strip() and steps and use_tools and went_quiet < 2 and round_no < budget - 1:
                    # Some models send an empty reply after a row of tool calls. Taking the tools away now would end a job that is half done.
                    went_quiet += 1
                    msgs.append({"role": "user", "content": (
                        "Your last reply was empty. Carry on with my request from where you are: call the next tool that is needed. "
                        "If everything I asked for is done, give the final answer.")})
                    continue
                if (not calls and not text.strip()) or round_no >= budget:
                    recovering = True
                    ran_out = ran_out or (bool(calls) and round_no >= budget)
                    state = pc_tools.result_on_disk(places, opened) if places else ""
                    msgs.append({"role": "user", "content": (
                        "Give a brief final answer in the visible reply. Use only the available evidence. "
                        "Do not call tools or claim actions whose results were not verified."
                        + (f" You ran out of steps. This is the result on disk right now:\n\n{state}\n\nSay what is done and what is "
                           "still left to do, going only by this." if state else "")
                    )})
                    continue
                if not calls and deep and use_tools and round_no < budget - 1 and key not in self.cancel:
                    pages = sum(s.startswith("Reading ") and "." in s for s in steps)
                    searches = sum(s.startswith("Searching the web") for s in steps)
                    if (len(steps) < 10 or searches < 3 or pages < 3) and nudges < 3:
                        nudges += 1
                        msgs.append({"role": "assistant", "content": text})
                        msgs.append({"role": "user", "content": pc_tools.DEEP_RESEARCH_NUDGE.format(
                            steps=len(steps), searches=searches, pages=pages)})
                        self.stream_chunk.emit(key, shown(""))
                        continue
                unsaved = [f for f in asked_new if not f.exists()]
                if not calls and unsaved and not asked_reminded and key not in self.cancel and round_no < budget - 1:
                    # Small models often show the file's text in the answer and never save it.
                    asked_reminded = True
                    msgs.append({"role": "assistant", "content": text})
                    msgs.append({"role": "user", "content": (
                        f"Not finished. I asked for a file and it does not exist yet: {', '.join(str(f) for f in unsaved[:6])}. "
                        "Showing its text in your answer is not enough. Save it now with write_file at exactly that path, with the real "
                        "content and no placeholders, then answer.")})
                    self.stream_chunk.emit(key, shown(""))
                    continue
                retry = [c for c in unfinished() if c[2] not in (pc_tools.NOT_APPROVED, pc_tools.NO_ANSWER)]
                if not calls and retry and not checked_claims and key not in self.cancel and round_no < budget - 1:
                    # A small model often reports success after a step failed. Its answer is not shown until it has faced the failures.
                    checked_claims = True
                    msgs.append({"role": "assistant", "content": text})
                    msgs.append({"role": "user", "content": (
                        "Before you answer: these steps did NOT work, so nothing changed for them:\n"
                        + "\n".join(f"- {what}: {why}" for _tool, what, why in retry[:8])
                        + "\nRead each reason, then do the step again in a way that works. If it can't be done, say plainly what was not done.")})
                    self.stream_chunk.emit(key, shown(""))
                    continue
                may_go_on = not calls and use_tools and not deep and not long_task and key not in self.cancel and round_no < budget - 1
                denied = [c for c in unfinished() if c[2] == pc_tools.NOT_APPROVED]
                if may_go_on and denied and not told_denied:
                    told_denied = True
                    msgs.append({"role": "assistant", "content": text})
                    msgs.append({"role": "user", "content": (
                        "This needed my yes and didn't get it, so it did not happen: " + "; ".join(what for _tool, what, _why in denied[:6])
                        + ". Do not try it again. Tell me in a sentence or two what was done, if anything, and that this was not. I didn't ask you to leave it out, so don't say so." + pc_tools.UNSEEN_DRAFT)})
                    self.stream_chunk.emit(key, shown(""))
                    continue
                if may_go_on and not wants_change and not changes and not ran_command and not asked_to_act and pc_tools.says_it_changed_files(text, typed):
                    # "I've saved the cards in cards.csv", and there was no such step. The request alone, "use the study-cards skill", didn't tell.
                    asked_to_act = True
                    msgs.append({"role": "assistant", "content": text})
                    msgs.append({"role": "user", "content": (
                        "That is not on my disk: you called no tool for it. Call the tool now, such as write_file with the whole text of the file. Call it first and write the answer after its result. "
                        "Only if I never asked for a file, give the answer again without saying that one was saved.")})
                    self.stream_chunk.emit(key, shown(""))
                    continue
                if may_go_on and wants_change and not changes and not ran_command and not asked_to_act:
                    # It looked at the folder and then said the change was made, or just listed what it saw.
                    asked_to_act = True
                    msgs.append({"role": "assistant", "content": text})
                    msgs.append({"role": "user", "content": (
                        "Nothing has been changed yet, whatever the chat above says. Do what I asked now with your tools, after looking at what is "
                        "really there. To tidy a folder means to group the loose files in it into subfolders by kind. I am asked to approve each change, so you do not need to ask first. If it really can't be done or you can't "
                        "tell which file I mean, say so and say that nothing was changed." + pc_tools.UNSEEN_DRAFT)})
                    self.stream_chunk.emit(key, shown(""))
                    continue
                # Once more if the first look sent it off to read more and it then only said what it was going to change.
                if may_go_on and places and (not looked_back or (looks < 2 and len(opened) > seen_at_look[0] and len(changes) == seen_at_look[1])):
                    looks, seen_at_look = looks + 1, (len(opened), len(changes))
                    # "Done" is not taken at its word: the model sees what is really on disk and compares it with the request.
                    looked_back = True
                    state = pc_tools.result_on_disk(places, opened)
                    reviews_code = try_it = allowed is None and not used_calculate and pc_tools.code_to_try(places)
                    if try_it and not any(t["function"]["name"] == "run_code" for t in tools):
                        tools = [*tools, pc_tools.RUN_CODE]
                    off = pc_tools.looks_off(typed, places, before)
                    off_told += bool(off)
                    rethink = bool(off)
                    if not off and not unfinished() and any(c[0] in ("move_path", "delete_path") for c in changes):
                        sure_of = text.strip()[:900]
                    if state:
                        # Writing the same answer a second time was a good part of every job.
                        kept_answer = text if text.strip() and not off and not unfinished() and not try_it else ""
                        msgs.append({"role": "assistant", "content": text})
                        msgs.append({"role": "user", "content": (
                            "Before I accept that, this is the result on disk right now:\n\n" + state + "\n\nCompare it with my request, part by part: "
                            "what is in it, the order, and the form I gave, down to a column too many or a space around a sign. "
                            + ("This is not right yet:\n- " + "\n- ".join(off) + "\n" if off else "") +
                            "If anything I asked for is missing, left over or wrong, fix it now with your tools. "
                            + (pc_tools.JUST_OK if kept_answer else "If it is all done, give your final answer, and say only what this result shows.")
                            + (" It came out of your code, which ran without an error, so don't work it out or open the files a second time unless you see a mistake here." if pc_tools.worked_out_by_code(msgs) else "")
                            + (f"\n\n{pc_tools.TRY_CODE}" if try_it else "") + ("" if kept_answer else pc_tools.UNSEEN_DRAFT))})
                        self.stream_chunk.emit(key, shown(""))
                        continue
                if may_go_on and 0 < off_told < 3 and not denied and (off := pc_tools.looks_off(typed, places, before)):
                    off_told += 2
                    rethink = True
                    msgs.append({"role": "assistant", "content": text})
                    msgs.append({"role": "user", "content": "This is still not right:\n- " + "\n- ".join(off) + "\nWrite the file again with that put right, then give the final answer. "
                                 "If I really asked for it to be like this, say so." + pc_tools.UNSEEN_DRAFT})
                    self.stream_chunk.emit(key, shown(""))
                    continue
                if may_go_on and changes and not left_told and not denied and (still := pc_tools.still_there(typed, places)):
                    left_told = True
                    msgs.append({"role": "assistant", "content": text})
                    msgs.append({"role": "user", "content": (
                        f"{len(still)} of the files I wanted deleted are still there:\n" + "\n".join(map(str, still[:30]))
                        + "\nDelete them now with delete_path, then give the final answer." + pc_tools.UNSEEN_DRAFT)})
                    self.stream_chunk.emit(key, shown(""))
                    continue
                if may_go_on and changes and not step_named and not denied and pc_tools.says_more_to_do(text):
                    step_named = True
                    msgs.append({"role": "assistant", "content": text})
                    msgs.append({"role": "user", "content": (
                        "You named a step that is still to do. Do it now with your tools, then give the final answer. If it is already done, "
                        "give the final answer without it." + pc_tools.UNSEEN_DRAFT)})
                    self.stream_chunk.emit(key, shown(""))
                    continue
                if not calls and not stiff_told and not images and key not in self.cancel and round_no < budget - 1 and chat_context.is_stiff(text):
                    # Without its own earlier form letters in view, or it copies them
                    stiff_told = True
                    msgs[:] = [m for m in msgs if not (m.get("role") == "assistant" and not m.get("tool_calls") and chat_context.is_stiff(str(m.get("content") or "")))]
                    msgs.append({"role": "user", "content": chat_context.SAY_IT_LIKE_A_PERSON})
                    self.stream_chunk.emit(key, shown(""))
                    continue
                if may_go_on and not sent_to_read and not images and pc_tools.unread_numbers(text, last_user, seen_text):
                    sent_to_read = True
                    msgs.append({"role": "assistant", "content": text})
                    msgs.append({"role": "user", "content": (
                        "Some figures in that answer are not in anything you have opened for this request. Earlier answers in this chat may be wrong, "
                        "so do not use them. Open the files with read_file now, then answer only from what they say." + pc_tools.UNSEEN_DRAFT)})
                    self.stream_chunk.emit(key, shown(""))
                    continue
                if may_go_on and not sum_checked and not used_calculate and pc_tools.wants_a_sum(last_user, text) and any(
                        t["function"]["name"] == "calculate" for t in tools):
                    sum_checked = True
                    msgs.append({"role": "assistant", "content": text})
                    msgs.append({"role": "user", "content": (
                        "Before I accept that, check every sum, total or difference in your answer with the calculate tool, using the "
                        "numbers you read. Then give the final answer with the checked figures." + pc_tools.UNSEEN_DRAFT)})
                    self.stream_chunk.emit(key, shown(""))
                    continue
                if not calls or key in self.cancel:
                    break
                assistant = {"role": "assistant", "content": text, "tool_calls": calls}
                if thinking and not use_cloud:
                    assistant["thinking"] = thinking
                msgs.append(assistant)
                for call in calls:
                    if key in self.cancel:
                        break
                    fn = call.get("function") or {}
                    name, args = fn.get("name", ""), fn.get("arguments") or {}
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except ValueError:
                            args = {}
                    if not isinstance(args, dict):
                        args = {}
                    name, args = pc_tools.canonical(name, args)
                    if name == "run_code":
                        args = pc_tools.with_its_files(args, opened)        # before the check of what it may read
                    steps.append(pc_tools.describe(name, args))
                    used.append(name)
                    began = time.perf_counter()
                    self.stream_chunk.emit(key, shown(""))
                    operation = (name, json.dumps(args, sort_keys=True))
                    trust.outside = ""
                    needs_ok = pc_tools.needs_approval(name, args, trust.typed, trust)
                    if allowed is not None and name not in allowed:
                        result = f"{name} is not available to this agent."
                    elif refused := skill_library.refusal(name, args):
                        result = refused
                    elif not links_asked and (no_links := pc_tools.sources_left_out(typed, name, args, used, web_results)):
                        result, links_asked = no_links, True
                    elif not points_asked and (left_out := pc_tools.points_left_out(typed, name, args, files_read)):
                        result, points_asked = left_out, True
                    elif needs_ok and operation in attempted_actions:
                        result = "Repeated action withheld. Verify the earlier result before trying again."
                        if pc_tools.says_the_same(name, args):
                            same_again += 1
                            off = pc_tools.looks_off(typed, places, before)
                            rethink = bool(off)
                            result = "\n".join([pc_tools.SAME_AGAIN, *off])
                            if same_again >= 2:         # Gemma 4 12B wrote the same four lines twenty times over
                                budget = min(budget, round_no + 1)
                    elif sure_of and doubted in (None, round_no) and name in ("move_path", "delete_path"):
                        # Asked to look once more, Gemma 4 12B moved the files that it had rightly left alone.
                        doubted, rethink = round_no, True
                        result = pc_tools.SECOND_THOUGHTS.format(said=sure_of)
                    else:
                        if needs_ok:
                            # A different action changes the situation, so an earlier one may be worth repeating.
                            attempted_actions = {operation}
                        def approve_action(action):
                            if key in self.cancel:
                                return False
                            if approve_all.covers(action):
                                return True
                            if file_guard.autopilot_covers(action, settings.autopilot, strangers, bool((routine_state or {}).get("routine"))):
                                flown.append(str(action))
                                record.step("check", "Autopilot approved a step", str(action)[:4000])
                                return True
                            decision = self._approved(bot.get("name", "Pronto"), action, key)
                            if decision == "all":
                                approve_all.add(action)
                            return decision in {"once", "all"} and key not in self.cancel

                        # The refusal does not repeat the numbers, or the model would take them from there.
                        made_up = pc_tools.unread_numbers(str(args.get("expression") or ""), last_user, seen_text) if name == "calculate" and not images else []
                        if made_up:
                            result = (f"Not calculated. {len(made_up)} of these numbers are not in my message or in anything you have read, so they are not real. "
                                      "Open the files with read_file, then calculate with the numbers you find there.")
                        elif name == "computer_task":
                            goal = str(args.get("goal") or "").strip()
                            if not goal:
                                result = "No computer task was provided."
                            elif not approve_action(f"Use the shared desktop for: {goal}"):
                                result = "Computer task was not approved."
                            elif self.jarvis is None:
                                result = "The computer operator is not running."
                            else:
                                future = asyncio.run_coroutine_threadsafe(
                                    self.jarvis.actions.computer_task({"goal": goal, "mode": "desktop"}), self.jarvis.loop)
                                result = future.result(timeout=15)
                                if routine_state is not None and "started in the background" in result:
                                    routine_state["desktop_pending"] = True
                        else:
                            changing = pc_tools.is_change(name, args)
                            if changing:
                                cut_off.jobs().about_to(key, pc_tools.describe(name, args))
                                if was_there := pc_tools.text_before(name, args):
                                    before.setdefault(*was_there)
                            result = pc_tools.run(name, args, approve=approve_action, user_text=last_user, typed=trust.typed, turn_id=record.id, trust=trust)
                            if changing:
                                cut_off.jobs().did(key, "" if pc_tools.did_not_work(name, args, str(result)) else pc_tools.what_happened(name, args))
                            if name == "run_code" and isinstance(result, str) and pc_tools.asks_for_result_in_files(typed):
                                # Carried out like steps the model asked for: the same questions, checks and undo. The list grows while it is walked.
                                result, more = pc_tools.put_in_place(result)
                                calls.extend({"function": {"name": n, "arguments": a}} for n, a in more)
                            result = skill_library.without_private(result) if isinstance(result, str) else result       # the model can't repeat what it never saw
                            used_calculate = used_calculate or name in ("calculate", "run_code")
                            if name == "read_file" and isinstance(args.get("path"), str):
                                opened.add(pc_tools._path(args["path"]))
                                long_one = str(result).endswith("]") and "; continue with start_line=" in str(result)[-60:] and str(args.get("start_line") or 1) == "1"
                                if long_one and pc_tools.works_out_files(typed) and any(t["function"]["name"] == "run_code" for t in tools):
                                    # Reading a log of 700 lines part by part took up to a minute, and code counts them in a moment.
                                    result = f"{result}\n{pc_tools.COUNT_WITH_CODE}"
                                elif long_one and not wants_change:
                                    # The first pages of a long file seldom hold the answer, and small models stop there.
                                    whole = skill_library.without_private(library.text_of(pc_tools._path(args["path"])))
                                    result = f"{pc_tools._path(args['path'])}\n{in_room(whole, int(eff_ctx * 0.35), True, 'file')}" if whole else result
                            if pc_tools.service_change(name):
                                given[len(changes)] = args
                                changes.append((name, pc_tools.change_in_words(name, args), pc_tools.did_not_work(name, args, str(result))))
                            source = args.get("path" if name == "delete_path" else "source") if name in ("move_path", "delete_path") else None
                            was = {pc_tools._path(one) for one in pc_tools._several(source)} if isinstance(source, str) and source.strip() else set()
                            if pc_tools.is_change(name, args) and not (was and was <= gone and "Not found" in str(result)):
                                changes.append((name, pc_tools.describe(name, args), pc_tools.did_not_work(name, args, str(result))))
                                if not changes[-1][2]:
                                    same_again = 0
                                    gone |= was
                                    _made[key] = [*_made.get(key, []), pc_tools.what_happened(name, args)][-40:]
                                    places += pc_tools.touched(name, args)
                            ran_command = ran_command or name in ("run_powershell", "run_code")
                            if name == "run_powershell" and "exited successfully" in str(result):
                                # A command may have done what a failed step could not, and it can't be checked: stop calling those failed.
                                kept = [i for i, c in enumerate(changes) if not c[2] or c[2] == pc_tools.NOT_APPROVED or i in given]
                                given = {new: given[old] for new, old in enumerate(kept) if old in given}
                                changes[:] = [changes[i] for i in kept]
                    record.step("tool", steps[-1], f"{name} {json.dumps(args, ensure_ascii=False, default=str)[:1500]}\n\n{result}", (time.perf_counter() - began) * 1000,
                                not pc_tools.did_not_work(name, args, str(result)))
                    seen_text.append(str(result))
                    if name == "write_file" and str(args.get("path") or "").lower().endswith((".py", ".js", ".ts", ".ps1", ".css", ".html")):
                        seen_text.append(str(args.get("content") or ""))        # constants of a program are not claims about the user's files
                    if name in ("web_search", "read_webpage"):
                        web_results.append(f"{args.get('url') or ''}\n{result}")
                    elif name == "read_file":
                        files_read.append(str(result))
                    did_read = did_read or name in ("run_code", "search_library", "git_changes", "read_file", "search_text", "run_powershell", "pc_status", "biggest_items") or name.startswith("mcp__")
                    # The same step with the same outcome for the third time is a loop, even when other steps come in between.
                    outcome = (*operation, str(result).removeprefix("[Cached receipt: already completed] "))
                    outcomes[outcome] = outcomes.get(outcome, 0) + 1
                    new_things = new_things + 1 if outcomes[outcome] == 1 and not str(result).startswith("No matches") and not pc_tools.did_not_work(name, args, str(result)) else 0
                    if outcomes[outcome] >= 3:
                        missing = pc_tools.missing_files(typed) if long_task else []
                        todo = f"Create {missing[0]} now." if missing else "Finish the request with what you have."
                        result = (f"{str(result)[:300]}\n\nYou have now done exactly this {outcomes[outcome]} times with the same result. "
                                  f"Do not repeat it. {todo}")
                    if name == "find_files" and str(result).startswith("No matches"):
                        # Trying one file type after another can use up every step before anything is done.
                        folder = str(args.get("folder") or "").lower().rstrip("\\/")
                        misses[folder] = misses.get(folder, 0) + 1
                        if misses[folder] >= 3:
                            result = (f"{result}\n\nThat is {misses[folder]} searches here that found nothing. Stop searching this folder. "
                                      "Use list_folder once if you need every name, then do the next part of my request.")
                    if str(result).startswith("Action withheld. ") and name not in pc_tools.CHECKED_CHANGES:
                        unapproved.append(pc_tools.describe(name, args))
                    strangers = strangers or trust.outside not in ("", "a file", "files", "a command")
                    msgs.append({"role": "tool", "tool_name": name, "content": trust.labelled(str(result))})
        except Exception as e:
            record.step("check", f"{model} stopped with an error", str(e), ok=False)
            if routine_state is not None:
                routine_state["failed"] = True
            full = (full + "\n\n" if full else "") + f"\u26a0 {model}: {e}"
        finally:
            skill_library.end()
            if should_offload:
                pc_tools.unload(model)
        if trust.private:
            _private.add(key)
        made = sum(1 for c in changes if not c[2] and not c[0].startswith("mcp__"))        # what a service did can't be checked on disk
        if stage is not None:
            made = stage["made"] = stage.get("made", 0) + made
            stage["steps"] = stage.get("steps", 0) + len(steps)
            stage["approve_all"] = approve_all
            stage["denied"] = stage.get("denied") or any(c[2] == pc_tools.NOT_APPROVED for c in changes)
        full = pc_tools.regroup_numbers(pc_tools.without_footers(full), seen_text)      # its own copies of the lines added below
        answer = full.strip() or ("Stopped." if key in self.cancel else "The model returned no final answer. Any tool steps shown above should be checked before retrying.")
        answer = skill_library.without_private(answer)         # what the user pasted themself
        left = unfinished()
        unsaved = [f for f in asked_new if not f.exists()]
        if sent_to_read and not did_read and key not in self.cancel and pc_tools.unread_numbers(answer, last_user, seen_text):
            answer += "\n\n**Not checked.** Pronto did not open the files for these figures, so they may be wrong."
        if ran_out and wants_change and key not in self.cancel:
            answer += "\n\n**Not finished.** Pronto ran out of steps before the job was done, so part of the answer above may be wrong. Send the same request again to finish the rest."
        if unsaved and key not in self.cancel:
            answer += "\n\n**Not done.** The file you asked for was not saved: " + ", ".join(str(f) for f in unsaved[:6])
        still = pc_tools.still_there(typed, places) if changes and key not in self.cancel else []
        if still:
            answer += "\n\n**Not done.** Still there, whatever the answer above says: " + ", ".join(p.name for p in still[:8]) + (f" and {len(still) - 8} more" if len(still) > 8 else "")
        if left and key not in self.cancel:
            # The check is Pronto's, not the model's, so it is stated whatever the model wrote above.
            answer += (f"\n\n**Not done.** {len(left)} of {len(changes)} changes did not go through, so check before relying on the answer above:\n"
                       + "\n".join(f"- {what}: {why}" for _tool, what, why in left[:6]))
        elif made:
            answer += f"\n\n*Checked on disk: {made} change{'s' if made != 1 else ''} made.*"
        elif (wants_change or pc_tools.says_it_changed_files(answer, typed)) and use_tools and not changes and not ran_command and key not in self.cancel:
            answer += ("\n\n**Not done.** Nothing was saved or changed on disk for this message, whatever the answer above says. Ask again if you want the file."
                       if pc_tools.says_it_changed_files(answer, typed) else "\n\n*Checked: nothing was changed on disk for this message.*")
        checked = ledger_check.check(typed, work_loop.folders_for(typed), began, (pc_tools.DEFAULT_WORK_DIR,)) if use_tools and key not in self.cancel else None
        if checked:
            answer += "\n\n" + checked[1]
            if not checked[0] and routine_state is not None:
                routine_state["failed"] = True
        if flown:
            answer += f"\n\n*Autopilot approved {len(flown)} step{'s' if len(flown) != 1 else ''} without asking.*"
        if unapproved and not left and key not in self.cancel:
            answer += "\n\n**Not done.** You did not approve this, so it did not happen, whatever the answer above says:\n" + "\n".join(f"- {w}" for w in list(dict.fromkeys(unapproved))[:6])
        if key not in self.cancel and not made and not wants_change and not any(not c[2] for c in changes):
            opened_here = pc_tools.sources_line(trust.opened, answer)
            answer += f"\n\n{opened_here}" if opened_here else ""
        if stays and not use_cloud and (trust.private or learned):
            answer += f"\n\n{cloud_brain.STAYED_LINE}"
        outcome = "stopped" if key in self.cancel else "not finished" if left or still or unsaved or ran_out or unapproved else "changed files" if made else "done" if changes else "answered"
        record.model = model
        record.step("answer", answer)
        activity().save(record, outcome)
        _turns.setdefault(key, []).append(record.id)
        if used and settings.remember_chats and key not in self.cancel:
            if not vault.holds_password(typed):
                past_jobs().record(typed, outcome, used, past_job_lessons(changes, pc_tools.NOT_APPROVED))
                past_jobs().judge([*learned, *([f"skill:{skill['name']}"] if skill and picked else [])], outcome)
        count = stage["steps"] if stage is not None else len(steps)
        if count:
            answer += f"\n\n*Activity entries: {count}.*"
        finish(answer)
        return full.strip() or answer

    def _approved(self, bot_name: str, action: str, key: str) -> str:
        """Wait for a UI decision, but stop waiting when this task is cancelled."""
        req = {"text": action, "bot": bot_name, "event": threading.Event(), "decision": "deny", "key": key}
        self.approval_requested.emit(req)
        while not req["event"].wait(0.2):
            if key in self.cancel:
                return "deny"
        if req["decision"] == "always":
            file_guard.allow(action.folder, change=action.kind == "change")
            return "once"
        return req["decision"]

    def _ask_approval(self, req: dict) -> None:
        if req["key"] in self.cancel:
            req["event"].set()
            return
        box = Box(self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowTitle("Pronto needs your approval")
        shown = approval_preview(req["text"])
        box.setText(f"{req['bot']} wants to do this:")
        box.setCode(shown)
        ask = req["text"] if isinstance(req["text"], file_guard.Ask) else file_guard.Ask(req["text"])
        about = ["Approve once counts for exactly this."]
        if ask.kind == "change":
            about.append("Approve all covers more changes to files in the same folder until this task ends. Deleting, commands and other folders still ask.")
        if ask.kind == "send":
            about.append("Approve all covers more words sent out to the web until this task ends, and nothing else.")
        if ask.kind == "repeat":
            about.append("Approve for this job lets the Coder run exactly this command again until the job ends.")
        if ask.folder:
            about.append(f"Always lets Pronto {'change files' if ask.kind == 'change' else 'look'} in {ask.folder} from now on. You can take that back under Settings \u2192 What Pronto may do.")
        if shown != req["text"]:
            about.append("Open Details to see all of it.")
        box.setInformativeText(" ".join(about))
        box.setDetailedText(file_guard.shown(req["text"]))
        once = box.addButton("Approve once", Box.ButtonRole.AcceptRole)
        all_actions = box.addButton("Approve all for this task" if ask.kind in ("change", "send") else "Approve for this job", Box.ButtonRole.YesRole) if ask.kind in ("change", "send", "repeat") else None
        always = box.addButton("Always for this folder", Box.ButtonRole.YesRole) if ask.folder else None
        deny = box.addButton("Deny", Box.ButtonRole.RejectRole)
        box.setDefaultButton(deny)
        box.exec()
        clicked = box.clickedButton()
        req["decision"] = "deny" if clicked is None else "all" if clicked is all_actions else "always" if clicked is always else "once" if clicked is once else "deny"
        req["event"].set()

    def _chat_background(self, text: str) -> str:
        brain, loop = getattr(self.jarvis, "brain", None), getattr(self.jarvis, "loop", None)
        if brain is None or loop is None or not loop.is_running():
            return ""
        import asyncio

        asking = asyncio.run_coroutine_threadsafe(brain.background(text), loop)
        try:
            return asking.result(timeout=2.5)
        except Exception:
            asking.cancel()
            return ""

    def _sync_trust(self, key: str) -> None:
        """What the code knows about Pronto's own chat follows the messages that are still in it."""
        if key == JARVIS_KEY:
            conv = self._conv(key)
            now = trust_of(self._history(conv, group=False, limit=len(conv["messages"]) or 1))       # the voice chat keeps more than the last messages
            pc_tools.main_chat.said, pc_tools.main_chat.private, pc_tools.main_chat.follows_window = now.said, now.private, True

    def _sync_brain(self, key: str, only_if_new: bool = False) -> None:
        """Pronto's chat brain keeps its own copy of the chat. Tell it when the chat on screen was edited, rewound or restored."""
        self._sync_trust(key)
        brain, loop = getattr(self.jarvis, "brain", None), getattr(self.jarvis, "loop", None)
        if key == JARVIS_KEY and brain is not None and loop is not None:
            shown = [{**m, "content": pc_tools.without_footers(m["content"])} if m.get("role") == "assistant" and isinstance(m.get("content"), str) else dict(m) for m in self._conv(key)["messages"]]
            loop.call_soon_threadsafe(brain.take_over, shown, only_if_new)

    # ------------------------------------------------------------------ the Coder
    def _choose_project(self) -> bool:
        here = self._conv(self.current_key)
        bot = here if is_coder(here) else self._bot(CODER_ID)
        if bot is None or f"bot:{bot['id']}" in self.busy:
            return False
        folder = QFileDialog.getExistingDirectory(self, "Choose the project folder. The Coder may change files in it without asking. You can undo its changes.",
                                                  bot.get("project") or str(Path.home() / "Documents"))
        if not folder:
            return False
        why = coder.not_a_project(folder)
        if why:
            Box.information(self, "Choose a project", why)
            return False
        file_guard.allow(folder, why="your Coder project")
        if str(Path(folder)) != bot.get("project"):
            bot["project"], bot["project_since"] = str(Path(folder)), time.time()
        self._save_all()
        self._update_header()
        self._render()
        return True

    def _run_coder(self, key: str, bot: dict, text: str) -> None:
        from openpronto.safety.safety_gate import gate

        file_guard.start_request(_typed.get(text, text))
        self.stream_started.emit(key, bot["id"], bot["name"])
        if re.fullmatch(r"\W*(?:please )?(?:undo|roll ?back|revert)(?: (?:that|it|this|everything|all(?: of it)?|(?:all )?(?:the |your )?(?:last )?(?:job|changes?|one)))*(?: please)?\W*", text, re.I):
            if not bot.get("last_job"):
                self.stream_finished.emit(key, bot["id"], bot["name"], "There is nothing to undo yet.")
                return
            done, left = gate.undo_mgr.undo_turn(bot["last_job"])
            said = f"Undone: {done} file change{'s' if done != 1 else ''} of the last job." if done else "There was nothing left to undo from the last job."
            self.stream_finished.emit(key, bot["id"], bot["name"], said + ("\n\nNot undone:\n" + "\n".join(f"- {one}" for one in left) if left else ""))
            return
        if resource_monitor.monitor.paused:
            self.stream_finished.emit(key, bot["id"], bot["name"], "Pronto is paused. Click **Resume** in the sidebar to continue.")
            return
        model, ctx = coder.pick_model(bot.get("model") if bot.get("model_picked") else "")
        record = Turn(bot["name"], vault.masked(text) if vault.holds_password(text) else text, model)
        lines: list[str] = []
        repeat: set[str] = set()

        def say(line: str) -> None:
            lines.append(line)
            self.stream_chunk.emit(key, "\n".join(f"*{one}\u2026*" for one in lines[-6:]))

        def ask(action: str) -> bool:
            if action in repeat:
                return True
            if file_guard.autopilot_covers(action, settings.autopilot):
                say("Autopilot approved a step")
                record.step("check", "Autopilot approved a step", str(action)[:4000])
                return True
            decision = self._approved(bot["name"], action, key)
            if decision == "all" and getattr(action, "kind", "") == "repeat":
                repeat.add(action)
            return decision in ("once", "all")

        before = [m for m in bot["messages"][:-1] if m.get("ts", 0) >= bot.get("project_since", 0)][-6:]
        earlier = "\n".join(f"{'User' if m['role'] == 'user' else 'You'}: {' '.join(str(m['content']).split())[:300]}" for m in before)
        skill = skills.named(text) or skill_library.choose(text, model, ctx)
        if skill:
            say(f"Using the skill {skill['name']}")
        offers = [] if skill else skills.fitting(text)
        skill_library.begin(skill, None, lambda: key in self.cancel)
        shown = "I could not finish that."
        try:
            pc_tools.make_room_for_research(model)
            shown, report = coder.run(text, Path(bot["project"]), model, ctx, ask, lambda: key in self.cancel, say, record, earlier, [skills.tool(offers)] if offers else None,
                                      skill_library.guide(skill, min(12_000, int(ctx * 1.4)), text) if skill else "")
            if report["files"]:
                bot["last_job"] = record.id
                shown += "\n\nSay **undo** to take all of it back. The changes are listed line by line under Activity."
        except Exception as e:
            log.exception("coding job failed")
            shown = f"I had to stop: {e}"
            if gate.undo_mgr.changes_of(record.id):         # else "undo" would no longer reach the job before
                bot["last_job"] = record.id
                shown += "\n\nWhat I changed so far is still there. Say **undo** to take it back."
        finally:
            skill_library.end()
            record.step("answer", shown)
            activity().save(record, "stopped" if key in self.cancel else "done")
            _turns.setdefault(key, []).append(record.id)
            self.stream_finished.emit(key, bot["id"], bot["name"], shown)

    def _run_persona(self, key: str, text: str, images: list[str], deep: bool = False) -> None:
        _private.discard(key)
        self.busy_changed.emit(key, True)
        job = ""
        try:
            bot = self._follow_main_model(self._conv(key))
            typed = _typed.get(text, text)
            if not images and (is_coder(bot) or bot.get("pc_access", True) and pc_tools.is_file_job(typed)):
                job = cut_off.jobs().begin("window", key, typed, text)
            if is_coder(bot):
                self._run_coder(key, bot, text)
                return
            quick = None if images or deep or not bot.get("pc_access", True) else instant.try_run(text)
            if quick:
                sender = bot["name"]
                self.stream_started.emit(key, bot["id"], sender)
                self.stream_finished.emit(key, bot["id"], sender, quick)
                return
            self._stream(key, bot, bot.get("instructions", ""), self._history(bot, group=False), images, deep=deep)
        finally:
            cut_off.jobs().end(job)
            self.busy_changed.emit(key, False)
        self._tend_chat(key)

    def _offer_cut_off(self) -> None:
        """Pronto was closed in the middle of a job: ask once whether to carry on."""
        if not self.isVisible() or QApplication.activeModalWidget() is not None or self.busy:
            QTimer.singleShot(5_000, self._offer_cut_off)
            return
        rows = [r for r in cut_off.jobs().left("window") if self._conv(r["chat"])]
        if not rows:
            return
        row = rows[0]
        box = Box(self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowTitle("Carry on with this job?")
        box.setText("Pronto was closed before it finished this:")
        box.setCode(row["typed"][:1500])
        box.setInformativeText(f"{cut_off.in_words(row)} Pronto looks at what is there and does only the rest.")
        yes = box.addButton("Carry on", Box.ButtonRole.AcceptRole)
        no = box.addButton("Forget it", Box.ButtonRole.RejectRole)
        box.setDefaultButton(yes)
        box.exec()
        clicked = box.clickedButton()
        if clicked is yes:
            self._carry_on(row)
        elif clicked is no:
            cut_off.jobs().end(row["id"])

    def _carry_on(self, row: dict) -> None:
        cut_off.jobs().end(row["id"])
        key, text = row["chat"], cut_off.request_again(row)
        self.select(key)
        self._append(key, {"role": "user", "content": text, "typed": row["typed"]})
        _typed[text] = row["typed"]             # the list of finished steps can't approve anything
        if key == JARVIS_KEY:
            self._last_was_file_job = True
        threading.Thread(target=self._run_persona, args=(key, text, []), daemon=True).start()

    def _tune_model(self, wanted: str) -> None:
        """Measure a model that doesn't fit the graphics card, once, a little after an answer and while nothing else runs."""
        if cloud_brain.active() or os.environ.get("PRONTO_NO_SETUP_POPUP") or not pc_tools.routing_settings()["tune_models"]:      # tests: not the real Ollama
            return
        time.sleep(3)
        if not self.busy and not resource_monitor.monitor.paused:
            model, ctx, _note = resource_monitor.monitor.effective_model(wanted)
            tune.tune(model, ctx, stopped=lambda: bool(self.busy))

    def _tend_chat(self, key: str) -> None:
        """After an answer, while nobody waits: notes and search data for the messages that left the model's window."""
        conv = self._conv(key)
        if conv is None or is_coder(conv) or resource_monitor.monitor.paused:
            return
        try:
            history = self._history(conv, group=key.startswith("group:"))
            old, _new = recall.window(history, recall.room_for(pc_tools.effective_ctx()))
            self._tune_model(conv.get("model") or pc_tools.chat_model())
            if not old:
                return
            recall.prepare(old)
            if cloud_brain.active() or key == JARVIS_KEY:       # Pronto's own chat makes notes itself; a cloud user may have no local model loaded
                return
            model, ctx, _note = resource_monitor.monitor.effective_model(conv.get("model") or pc_tools.chat_model())

            async def chat(messages: list[dict], options: dict | None = None, fmt: dict | None = None) -> dict:
                body = {"model": model, "messages": messages, "stream": False, "think": False, "options": {**(options or {}), "num_ctx": ctx}} | ({"format": fmt} if fmt else {})
                return {"content": "".join(c.get("message", {}).get("content", "") for c in cloud_brain.chat_stream(body, False))}

            time.sleep(1.5)
            stopped = lambda: key in self.busy or self._conv(key) is not conv  # noqa: E731
            if not stopped() and asyncio.run(recall.condense(conv, history, old, chat, stopped)):
                self._save_soon.emit()
        except Exception:
            log.exception("the notes of a chat were not updated; the chat itself is whole")

    def _run_group(self, key: str, text: str, images: list[str], deep: bool = False) -> None:
        _private.discard(key)
        self.busy_changed.emit(key, True)
        try:
            group = self._conv(key)
            members = self._group_members(group)
            if not members:
                self.stream_finished.emit(key, "", "Pronto", "Add members to this group in its details panel.")
                return
            low = text.lower()
            named = [b for b in members if f"@{b['name'].lower()}" in low or f"@{b['name'].split()[0].lower()}" in low]
            targets = named or members
            team = ", ".join(b["name"] for b in members)

            def ask(bot: dict, role: str, sender_label: str | None = None, imgs: list[str] | None = None) -> None:
                bot = self._follow_main_model(bot)
                system = f"{bot.get('instructions', '')}\nYou are {bot['name']} in a group chat with {team}. {role}"
                self._stream(key, bot, system, self._history(group, group=True), imgs or [], sender_label, deep)

            if group.get("coordinator", True) and len(targets) > 1 and not named:
                lead, others = targets[0], targets[1:]
                ask(lead, f"Split the user's request into a short task for each of: {', '.join(b['name'] for b in others)}.",
                    f"{lead['name']} \u00b7 plan", images)
                for bot in others:
                    if key in self.cancel:
                        return
                    ask(bot, "Do your part of the plan concisely, building on what the others said.")
                if key not in self.cancel:
                    ask(lead, "Combine the team's answers into one clear final answer for the user.",
                        f"{lead['name']} \u00b7 summary")
            else:
                for i, bot in enumerate(targets):
                    if key in self.cancel:
                        return
                    ask(bot, "Reply directly and concisely.", imgs=images if i == 0 else None)
        finally:
            self.busy_changed.emit(key, False)

    # ------------------------------------------------------------------ stream + runtime events
    def _on_stream_started(self, key: str, bot_id: str, sender: str) -> None:
        self.live[key] = {"bot_id": bot_id, "sender": sender, "text": "", "since": time.monotonic()}
        self._wait_timer.start()
        bot = self._bot(bot_id)
        if bot:
            WORKING.add(ident(bot))
        if key == self.current_key and self.pages.currentWidget() is self.chat_page:
            conv = self._conv(key)
            self.live_row = self.chat.add(self._make_row(key, conv, {"role": "assistant", **self.live[key]}, ""))

    def _on_stream_chunk(self, key: str, text: str) -> None:
        if key in self.live:
            self.live[key].update(text=text, since=time.monotonic())
            self.live[key].pop("seen", None)
        if key == self.current_key and self.live_row is not None:
            self.live_row.stream_text(text)          # the view follows by itself, see motion.Follow

    def _tell_the_wait(self) -> None:
        """Nothing new for a while: say what is slow and why, under what is already there. It goes away with the next word."""
        if not self.live:
            self._wait_timer.stop()
            return
        key, now = self.current_key, self.live.get(self.current_key)
        if now is None or self.live_row is None or time.monotonic() - now["since"] < waiting.QUIET:
            return
        model = (self._conv(key) or {}).get("model") or pc_tools.chat_model()
        if "seen" not in now:
            now["seen"] = {}
            threading.Thread(target=lambda: self.wait_seen.emit(key, waiting.look(model)), daemon=True).start()
            return
        said = waiting.words(time.monotonic() - now["since"], model, now["seen"], bool(now["text"].strip()))
        self.live_row.stream_text("\n\n".join(p for p in (now["text"], f"*{said}*" if said else "") if p))

    def _wait_looked(self, key: str, seen: object) -> None:
        if key in self.live and "seen" in self.live[key]:
            self.live[key]["seen"] = seen

    def _on_stream_finished(self, key: str, bot_id: str, sender: str, text: str) -> None:
        self.live.pop(key, None)
        bot = self._bot(bot_id)
        if bot and (bot["id"] != JARVIS_ID or self.jarvis_status in IDLE_STATES):
            WORKING.discard(ident(bot))
        conv = self._conv(key)
        if conv is not None:
            msg = {"role": "assistant", "bot_id": bot_id, "sender": sender, "content": text, "ts": time.time()}
            if runs := _turns.pop(key, None):
                msg["turns"] = runs
            if key in _private or (key == JARVIS_KEY and pc_tools.main_chat.private):
                msg["private"] = True
            if key == JARVIS_KEY and self._to_remember:
                # The voice and chat runtime keeps its own history. Without this it knows nothing of what was just done.
                asked, self._to_remember = self._to_remember, ""
                brain, loop = getattr(self.jarvis, "brain", None), getattr(self.jarvis, "loop", None)
                threading.Thread(target=self._tune_model, args=(pc_tools.chat_model(),), daemon=True).start()
                if brain is not None and loop is not None:
                    loop.call_soon_threadsafe(brain._remember_exchange, asked, pc_tools.without_footers(text), True)
            conv["messages"].append(msg)
            self._sync_trust(key)
            self._save_timer.start()
            if key == self.current_key and self.pages.currentWidget() is self.chat_page and self.live_row is None:
                self.chat.add(self._make_row(key, conv, msg))
        if key == self.current_key and self.live_row is not None:
            row, self.live_row = self.live_row, None
            if conv is not None and row in self.chat.rows:
                self.chat.swap(row, self._make_row(key, conv, msg))      # the stored message, with its history actions

    def _on_busy_changed(self, key: str, busy: bool) -> None:
        if busy:
            self.busy.add(key)
        else:
            self.busy.discard(key)
            self.cancel.discard(key)
        if key == self.current_key:
            self._update_header()
        self._update_send_button()

    def _on_jarvis_event(self, name: str, payload) -> None:
        jarvis = self._conv(JARVIS_KEY)
        if name == "first_model":
            self._first_model_chosen(payload)
            return
        if name == "user_text":
            shown = (
                payload[7:] if payload.startswith("[Task] ") else payload
            )
            self._append(JARVIS_KEY, {"role": "user", "content": shown})
        elif name == "reply_delta":
            if JARVIS_KEY not in self.live:
                self._on_stream_started(JARVIS_KEY, JARVIS_ID, jarvis["name"])
            self._on_stream_chunk(JARVIS_KEY, self.live[JARVIS_KEY]["text"] + str(payload))
        elif name == "reply_reset":
            if JARVIS_KEY in self.live:
                self._on_stream_chunk(JARVIS_KEY, "")
        elif name == "reply_done":
            text = payload if isinstance(payload, str) and payload.strip() else (self.live.get(JARVIS_KEY) or {}).get("text", "")
            if text.strip():
                if JARVIS_KEY not in self.live:
                    self._on_stream_started(JARVIS_KEY, JARVIS_ID, jarvis["name"])
                kept = f"\n\n{cloud_brain.STAYED_LINE}" if cloud_brain.stayed and cloud_brain.active() else ""
                self._on_stream_finished(JARVIS_KEY, JARVIS_ID, jarvis["name"], text.strip() + kept)
            elif JARVIS_KEY in self.live:
                self.live.pop(JARVIS_KEY, None)
                if self.current_key == JARVIS_KEY:
                    self._render()
        elif name == "status":
            self.jarvis_status = payload.get("status", Status.IDLE) if isinstance(payload, dict) else Status.IDLE
            if self.jarvis_status in IDLE_STATES:
                WORKING.discard(ident(jarvis))
            else:
                WORKING.add(ident(jarvis))
            self._refresh_footer()
            if self.current_key == JARVIS_KEY:
                self._update_header()
                self._update_send_button()
                self._sync_voice_chat()
        elif name == "jobs":
            self.jobs = list(payload or [])
            self._fill_jobs()
        elif name == "routines":
            self.routines = list(payload or [])
            if self.pages.currentWidget() is self.routines_page:
                self._fill_routines()
        elif name == "settings":
            self._sync_voice_chat()
            self._update_send_button()
            if self.pages.currentWidget() is self.computer_page:
                self._fill_computer()
        elif name == "hint" and payload:
            self._show_hint(str(payload))

    # ------------------------------------------------------------------ editing agents and groups
    def _new_chat(self) -> None:
        if self.pages.currentWidget() is not self.chat_page:
            self.select(self.current_key)
        conv = self._conv(self.current_key)
        if self.current_key == JARVIS_KEY and self.jarvis is not None:
            self.jarvis.brain.reset_conversation()
        conv["messages"] = []
        conv.pop("recall", None)
        recall.forget()
        self._sync_trust(self.current_key)
        self._save_all()
        self._render()

    def _forget_past_chats(self, button) -> None:
        brain = getattr(self.jarvis, "brain", None)
        if brain is None:
            self._show_hint("Pronto isn't running. Open it from its shortcut.")
            return
        if not Box.question(self, "Forget past chats?", "Pronto's notes from all your chats are deleted. This can't be undone.", yes="Forget them", gone=True):
            return
        self.jarvis.loop.call_soon_threadsafe(brain.forget_chats)
        button.setText("Forgotten")

    @staticmethod
    def _main_model() -> str:
        """The model of the main chat, or "" when it isn't installed."""
        name = pc_tools.chat_model()
        return name if name in list_chat_models() else ""

    def _follow_main_model(self, bot: dict) -> dict:
        """An agent for which nobody chose a model uses the one of the main chat. Before, a new one got the first in the list, often the tiny starter model."""
        if bot.get("kind") == "persona" and not is_coder(bot) and not bot.get("model_picked"):
            bot["model"] = self._main_model() or bot.get("model")
            if bot.get("instructions") == f"You are {bot.get('name')}, a helpful assistant.":        # what the app wrote before 0.5.0
                bot["instructions"] = f"You are {bot['name']}. The user made you and gave you this name, so let it show a little in how you talk."
        return bot

    def _create_agent(self) -> None:
        name, ok = Ask.getText(self, "New agent", "Name")
        if not ok or not name.strip():
            return
        bot = {
            "id": f"bot-{int(time.time() * 1000)}", "kind": "persona", "name": name.strip(),
            "color": BOT_PALETTE[len(self.bots) % (len(BOT_PALETTE) - 1)], "model": self._main_model() or self.models[0], "messages": [],
            "instructions": f"You are {name.strip()}. The user made you and gave you this name, so let it show a little in how you talk.",
        }
        self.bots.append(bot)
        self._save_all()
        self._fill_sidebar()
        self.select(f"bot:{bot['id']}")
        if not self.inspector.isVisible():
            self._toggle_inspector()

    def _create_group(self) -> None:
        name, ok = Ask.getText(self, "New group chat", "Name")
        if not ok or not name.strip():
            return
        group = {
            "id": f"group-{int(time.time() * 1000)}", "name": name.strip(), "coordinator": True, "messages": [],
            "members": [b["id"] for b in self._personas()],
        }
        self.groups.append(group)
        self._save_all()
        self._fill_sidebar()
        self.select(f"group:{group['id']}")

    def _rename(self, key: str, name: str) -> None:
        conv = self._conv(key)
        if conv is None or not name.strip() or conv["name"] == name.strip():
            return
        conv["name"] = name.strip()
        self._save_all()
        self._fill_sidebar()
        if key == self.current_key:
            self.head_title.setText(conv["name"])
        self._refresh_footer()

    def _restyle_current(self) -> None:
        self._save_all()
        self._fill_sidebar()
        self.select(self.current_key)
        self._build_inspector()

    def _recolor(self, color: str) -> None:
        conv = self._conv(self.current_key)
        if conv is None or self.current_key.startswith("group:"):
            return
        conv["color"] = color
        self._restyle_current()

    def _shuffle_look(self) -> None:
        conv = self._conv(self.current_key)
        if conv is None or self.current_key.startswith("group:"):
            return
        conv["look"] = "".join(random.choices(string.ascii_lowercase + string.digits, k=10))
        self._restyle_current()

    def _persona_changed(self, **changes) -> None:
        conv = self._conv(self.current_key)
        if conv is None or conv.get("kind") != "persona":
            return
        conv.update(changes)
        self._update_header()
        self._save_timer.start()

    def _toggle_member(self, bot_id: str, on: bool) -> None:
        group = self._conv(self.current_key)
        if group is None:
            return
        if on and bot_id not in group["members"]:
            group["members"].append(bot_id)
        elif not on and bot_id in group["members"]:
            group["members"].remove(bot_id)
        self._update_header()
        self._save_timer.start()
        self._fill_sidebar()
        clear_layout(self.head_avatar_slot)
        self.head_avatar_slot.addWidget(self._avatar(self.current_key, 40))

    def _group_changed(self, on: bool) -> None:
        group = self._conv(self.current_key)
        if group is not None:
            group["coordinator"] = on
            self._save_timer.start()

    def _delete_current(self) -> None:
        key = self.current_key
        conv = self._conv(key)
        if conv is None or key == JARVIS_KEY:
            return
        if not Box.question(self, f"Delete {conv['name']}?", "The messages in it are deleted too.", yes="Delete", gone=True, who=(ident(conv), conv["color"]) if conv.get("color") else None):
            return
        if key.startswith("bot:"):
            self.bots.remove(conv)
            for g in self.groups:
                g["members"] = [m for m in g["members"] if m != conv["id"]]
        else:
            self.groups.remove(conv)
        recall.forget()
        self._save_all()
        self._fill_sidebar()
        self.select(JARVIS_KEY)

    # ------------------------------------------------------------------ routines, computer, pages
    def _fill_routines(self) -> None:
        clear_layout(self.routines_body)
        items = self.routines
        if not items:
            data = _load_json(ROUTINES_FILE, [])
            items = data.get("routines", []) if isinstance(data, dict) else data
        if not items:
            card, cv = make_card()
            card_row(cv, "No routines yet", sub=f"Ask {self._conv(JARVIS_KEY)['name']} for a daily briefing, a reminder or a regular check.")
            self.routines_body.addWidget(card)
            return
        card, cv = make_card()
        for r in items:
            right = QWidget()
            rh = QHBoxLayout(right)
            rh.setContentsMargins(0, 0, 0, 0)
            rh.setSpacing(8)
            run = icon_button("play", "Run now", 30)
            run.clicked.connect(lambda _c=False, n=r.get("name"): self._routine_cmd("run", n))
            sw = Switch(bool(r.get("enabled", True)))
            sw.toggled.connect(lambda on, n=r.get("name"): self._routine_cmd("resume" if on else "pause", n))
            rh.addWidget(run)
            rh.addWidget(sw)
            bot = self._bot(r.get("bot_id")) if r.get("bot_id") else None
            owner = bot["name"] if bot else ("Missing bot" if r.get("bot_id") else "Pronto's agent team")
            status = f" · Last run: {r['last_status']}" if r.get("last_status") else ""
            card_row(cv, r.get("name", "Routine"), right, sub=f"{r.get('schedule', '')} · {owner}{status}", glyph="routines")
        self.routines_body.addWidget(card)

    def _connect_bot_routines(self) -> None:
        scheduler = getattr(self.jarvis, "routines", None)
        if scheduler is not None:
            scheduler.bot_runner = self._dispatch_bot_routine

    async def _dispatch_bot_routine(self, bot_id: str, name: str, goal: str, files: list[str] | None = None) -> dict:
        future = concurrent.futures.Future()
        self.bot_routine_requested.emit({"bot_id": bot_id or JARVIS_ID, "name": name, "goal": goal, "files": files or [], "future": future})
        return await asyncio.wrap_future(future)

    def _start_bot_routine(self, req: dict) -> None:
        future = req["future"]
        key = f"bot:{req['bot_id']}"
        bot = self._bot(req["bot_id"])
        if bot is None or bot.get("kind") not in (("persona", "jarvis") if req.get("files") else ("persona",)):
            future.set_result({"status": "failed", "text": "The assigned bot is no longer available."})
            return
        if key in self.busy:
            future.set_result({"status": "busy", "text": "The bot is busy with another conversation."})
            return
        self._on_busy_changed(key, True)
        prompt = f"Scheduled routine: {req['name']}\n\n{req['goal']}"
        if req.get("files"):
            goal = prompt
            prompt += "\n\nThe files this is about:\n" + "\n".join(req["files"])
            _typed[prompt] = goal           # a file's name can't approve anything
        self._append(key, {"role": "user", "content": prompt} | ({"typed": goal, "private": True} if req.get("files") else {}))
        _private.discard(key)
        history = self._history(bot, group=False)

        def run() -> None:
            try:
                state = {"files": req.get("files") or [], "routine": True}
                text = self._stream(key, bot, bot.get("instructions", ""), history, [], routine_state=state)
                status = ("failed" if key in self.cancel or state.get("failed") or text.startswith("⚠") or text.startswith("The model returned no final answer")
                          else "desktop job started" if state.get("desktop_pending") else "completed")
                future.set_result({"status": status, "text": text})
            except Exception as exc:
                future.set_result({"status": "failed", "text": str(exc)})
            finally:
                self.busy_changed.emit(key, False)
        threading.Thread(target=run, daemon=True).start()

    def _new_routine_dialog(self) -> None:
        if self.jarvis is None or not getattr(self.jarvis, "routines", None):
            Box.information(self, "Routines", "Open Pronto from its shortcut to schedule routines.")
            return
        dlg = Sheet(self)
        dlg.setWindowTitle("New routine")
        dlg.setMinimumWidth(460)
        layout = QVBoxLayout(dlg)
        name = QLineEdit()
        name.setPlaceholderText("Routine name")
        goal = QPlainTextEdit()
        goal.setPlaceholderText("What should the bot do?")
        goal.setMinimumHeight(100)
        schedule = QLineEdit()
        schedule.setPlaceholderText("weekdays at 8:30, or: when a PDF is added to my Downloads")
        owner = QComboBox()
        owner.addItem("Pronto's agent team", "")
        for bot in self._personas():
            if not is_coder(bot):               # it works in a project folder with the user there to answer
                owner.addItem(bot["name"], bot["id"])
        for title, widget in (("Name", name), ("Task", goal), ("Schedule", schedule), ("Run with", owner)):
            layout.addWidget(QLabel(title))
            layout.addWidget(widget)
        layout.addWidget(label("Bot routines use that bot's model and instructions. Keep Pronto running; desktop actions may need approval.", "caption", wrap=True))
        create = QPushButton("Create routine")
        create.setObjectName("primary")
        layout.addWidget(create, 0, Qt.AlignmentFlag.AlignRight)
        def submit() -> None:
            from openpronto.agents.routines import parse_schedule
            n, task, timing = name.text().strip(), goal.toPlainText().strip(), schedule.text().strip()
            if not n or not task or not parse_schedule(timing):
                Box.information(dlg, "New routine", "Enter a name, a task, and a schedule such as weekdays at 8:30. To wait for a file, name a folder that exists: when a PDF is added to my Downloads.")
                return
            scheduler = self.jarvis.routines
            bot_id = owner.currentData() or ""
            def save() -> None:
                file_guard.start_request(f"{task}\n{timing}")
                message = scheduler.create(n, task, timing, kind="task", bot_id=bot_id)
                bus.emit("hint", message)
            self.jarvis.loop.call_soon_threadsafe(save)
            dlg.accept()
        create.clicked.connect(submit)
        dlg.exec()

    def _routine_cmd(self, action: str, name: str | None) -> None:
        if not name:
            return
        if self.jarvis is None:
            self._show_hint("Open Pronto from its shortcut to run or pause routines.")
            return
        self.jarvis.routine_cmd(action, name)

    def _fill_computer(self) -> None:
        clear_layout(self.computer_body)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(340)
        self.preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.computer_body.addWidget(self.preview)
        for title, rows in (
            ("Senses", (("screen_enabled", "screen", "Screen awareness"), ("camera_enabled", "camera", "Camera"),
                        ("mic_enabled", "mic", "Microphone"), ("tts_enabled", "chat", "Spoken replies"))),
            ("Agents", (("agents_watch", "robot", "Watch agents work"),
                        ("agent_browser_visible", "globe", "Show the agent browser"))),
        ):
            self.computer_body.addWidget(group_label(title))
            card, cv = make_card()
            for key, glyph, text in rows:
                sw = Switch(bool(getattr(settings, key, False)))
                sw.toggled.connect(lambda on, k=key: settings.set(k, on))
                card_row(cv, text, sw, glyph=glyph)
            self.computer_body.addWidget(card)
        self._refresh_preview()
        self._screen_timer.start()

    def _refresh_preview(self) -> None:
        if self.pages.currentWidget() is not self.computer_page:
            self._screen_timer.stop()
            return
        try:
            import mss

            with mss.mss() as sct:
                shot = sct.grab(sct.monitors[1])
            img = QImage(shot.rgb, shot.width, shot.height, 3 * shot.width, QImage.Format.Format_RGB888).copy()
            dpr = self.devicePixelRatioF()
            pm = QPixmap.fromImage(img).scaled(
                int(self.preview.width() * dpr), int(self.preview.height() * dpr),
                Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation,
            )
            pm.setDevicePixelRatio(dpr)
            self.preview.setPixmap(rounded(pm, 14))
        except Exception as e:
            self.preview.setText(f"Screen capture failed: {e}")

    def _fill_settings(self) -> None:
        from openpronto.memory import data_portability
        from openpronto.safety import modes

        clear_layout(self.settings_body)
        self.settings_body.addWidget(group_label("Setup mode & workspace"))
        mcard, mcv = make_card()
        m_btn = QPushButton("Change mode")
        m_btn.clicked.connect(self._open_mode_wizard)
        info = modes.mode_manager.summary()
        card_row(mcv, f"Active mode: {info['label']}", m_btn, glyph="shield",
                 sub="Workspace: " + str(info["workspace"]).replace("\\", "\\\u200b"))      # may wrap after a folder
        net = net_policy.current()
        offline_sw = Switch(net.offline)
        offline_sw.setEnabled(not net.managed)

        def _set_offline(on: bool) -> None:
            changed, msg = net_policy.set_user_offline(on)
            (Box.information if changed else Box.warning)(self, "Offline mode", msg)
            QTimer.singleShot(0, self._fill_settings)

        offline_sw.toggled.connect(_set_offline)
        card_row(mcv, "Offline mode", offline_sw, glyph="shield",
                 sub=net.reason if net.offline else
                 "Refuses connections beyond this PC. Also blocks PowerShell, MCP servers and browser agents.")
        only_sw = Switch(net.pc_only)
        only_sw.setEnabled(not net.pc_only_managed)

        def _set_pc_only(on: bool) -> None:
            changed, msg = net_policy.set_pc_only(on)
            (Box.information if changed else Box.warning)(self, "Requests from this PC only", msg)
            QTimer.singleShot(0, self._fill_settings)

        only_sw.toggled.connect(_set_pc_only)
        card_row(mcv, "Requests from this PC only", only_sw, glyph="shield",
                 sub="Nothing on your network or the internet can open a connection to Pronto. A phone you link through Telegram works with this on. Turn it off only for the phone page.")
        self.settings_body.addWidget(mcard)
        self._performance_card()
        self._private_card()
        self._logins_card()
        self._allowed_card()

        self.settings_body.addWidget(group_label("Privacy, legal & data portability (no account needed)"))
        pcard, pcv = make_card()
        exp_btn = QPushButton("Export my data (.zip)")

        def _do_export() -> None:
            dest, _ = QFileDialog.getSaveFileName(self, "Export OpenPronto Data", "openpronto-backup.zip", "Zip Archives (*.zip)")
            if not dest:
                return
            ok, msg, _ = data_portability.export_user_data(Path(dest))
            if ok:
                Box.information(self, "Export Complete", msg)
            else:
                Box.warning(self, "Export Blocked", msg)

        exp_btn.clicked.connect(_do_export)
        card_row(pcv, "Move your data to another PC", exp_btn, glyph="folder",
                 sub="Exports chats, memories, routines, settings, and skills with SHA-256 verification.")

        imp_btn = QPushButton("Import data (.zip)")

        def _do_import() -> None:
            src, _ = QFileDialog.getOpenFileName(self, "Import OpenPronto Data", "", "Zip Archives (*.zip)")
            if not src:
                return
            ok, msg, _ = data_portability.import_user_data(Path(src))
            if ok:
                Box.information(self, "Import Complete", msg)
            else:
                Box.warning(self, "Import Failed", msg)

        imp_btn.clicked.connect(_do_import)
        card_row(pcv, "Restore data from backup", imp_btn, glyph="folder",
                 sub="Verifies every file hash before restoring locally.")

        pol_btn = QPushButton("View Privacy && Disclaimers")
        pol_btn.clicked.connect(self._open_privacy_dialog)
        card_row(pcv, "Privacy Policy, MIT License & Disclaimers", pol_btn, glyph="info",
                 sub="Zero sign-up, zero telemetry, 100% local ownership.")
        self.settings_body.addWidget(pcard)

        self._voice_settings(self.settings_body)

    def _microphone_row(self, content) -> None:
        from openpronto.voice import microphones

        listener = getattr(getattr(self.jarvis, "audio", None), "listener", None)
        try:
            mics = microphones.available()
        except Exception:
            logging.getLogger("jarvis.workspace").exception("could not list microphones")
            mics = []
        mic_box = QComboBox()
        mic_box.addItem("Automatic", "")
        for m in mics:
            mic_box.addItem(m["name"] + ("  (Windows default)" if m["default"] else ""), m["name"])
        if settings.microphone and mic_box.findData(settings.microphone) < 0:
            mic_box.addItem(f"{settings.microphone}  (not connected)", settings.microphone)
        mic_box.setCurrentIndex(max(0, mic_box.findData(settings.microphone)))
        mic_box.currentIndexChanged.connect(lambda i: settings.set("microphone", mic_box.itemData(i)) if i >= 0 else None)
        find = QPushButton("Find my mic")
        find.setEnabled(listener is not None and settings.mic_enabled)
        controls = QWidget()
        row = QHBoxLayout(controls)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addWidget(mic_box)
        row.addWidget(find)
        card_row(content, "Microphone", controls,
                 sub="Automatic uses the Windows default and moves on if it is silent. After plugging in a new one, restart Pronto.")

        class _Found(QObject):
            done = pyqtSignal(str)

        found = _Found(controls)

        def on_found(name: str) -> None:
            find.setText("Find my mic")
            find.setEnabled(True)
            if name:
                mic_box.setCurrentIndex(max(0, mic_box.findData(name)))
            self._show_hint(f"{name} hears you best, so I'm using it." if name else
                            "No microphone heard anything. Check that one is plugged in and not muted.")

        found.done.connect(on_found)

        def search() -> None:
            name = ""
            try:
                name = listener.find_microphone()
            except Exception:
                logging.getLogger("jarvis.workspace").exception("finding a microphone failed")
            try:
                found.done.emit(name)
            except RuntimeError:
                pass                                    # the settings page was closed meanwhile

        def start() -> None:
            find.setText("Keep talking…")
            find.setEnabled(False)
            threading.Thread(target=search, daemon=True).start()

        find.clicked.connect(start)

        level = QProgressBar()
        level.setRange(0, 100)
        level.setTextVisible(False)
        level.setFixedSize(160, 8)
        now = label("", "caption")
        meter = QWidget()
        mrow = QHBoxLayout(meter)
        mrow.setContentsMargins(0, 0, 0, 0)
        mrow.addWidget(now)
        mrow.addWidget(level)
        why = label("", "caption", wrap=True)
        why.setContentsMargins(16, 0, 16, 12)
        card_row(content, "What Pronto hears", meter, sub="Talk normally. The bar should move.")
        content.addWidget(why)

        def tick() -> None:
            on = listener is not None and settings.mic_enabled
            now.setText((listener.mic_name or "Starting…") if on else "Microphone is off")
            level.setValue(min(100, int(600 * listener.level)) if on else 0)
            why.setText(listener.why() if listener is not None else "Open Pronto from its shortcut to use the microphone.")

        timer = QTimer(meter)
        timer.timeout.connect(tick)
        timer.start(120)
        tick()

        forget = QPushButton("Forget my voice")

        def forget_voice() -> None:
            from openpronto.voice.voiceprint import gate

            gate.reset()
            forget.setText("Forgotten")

        forget.clicked.connect(forget_voice)
        card_row(content, "Learned voice", forget, sub="Pronto learns who says the wake phrase and then ignores others. Reset it if Pronto ignores you.")

    def _voice_settings(self, body=None) -> None:
        if body is None:
            body = self.tools_body
        body.addWidget(group_label("Assistant settings"))
        card, content = make_card()
        phrase = QLineEdit(wake_phrase())
        phrase.setMaxLength(64)
        save = QPushButton("Save wake phrase")

        def save_phrase():
            value = " ".join(phrase.text().split())
            if not re.fullmatch(r"[^\W\d_]+(?:[ '-][^\W\d_]+){0,7}", value, flags=re.UNICODE):
                Box.information(self, "Wake phrase", "Enter one to eight words, such as Hey Pronto.")
                return
            settings.set("wake_phrase", value)
            settings.set("wake_word_required", True)
            save.setText("Saved")

        save.clicked.connect(save_phrase)
        phrase.returnPressed.connect(save_phrase)
        phrase_controls = QWidget()
        phrase_row = QHBoxLayout(phrase_controls)
        phrase_row.setContentsMargins(0, 0, 0, 0)
        phrase_row.setSpacing(8)
        phrase.setMinimumWidth(180)
        save.setText("Save")
        phrase_row.addWidget(phrase)
        phrase_row.addWidget(save)
        card_row(content, "Wake phrase", phrase_controls, sub="Say this to start a conversation.")
        self._microphone_row(content)
        choices = QComboBox()
        from openpronto.voice.audio_io import _cloned_voice_installed

        cloned = _cloned_voice_installed()
        for name in VOICE.available() if cloned else ():
            choices.addItem(name.title(), name)
        if not cloned:                                  # these names would do nothing, so do not offer them
            choices.addItem("Standard voice", settings.voice)
            choices.setEnabled(False)
        for index, path in enumerate(sorted((DATA_DIR / "voice_clips").glob("imported-*/reference.wav")) if cloned else (), 1):
            choices.addItem(f"Imported voice {index}", path.parent.name)
        # A voice that is no longer there is spoken with the default one, so show that one.
        at = choices.findData(settings.voice)
        choices.setCurrentIndex(at if at >= 0 else choices.findData(VOICE.voice))
        choices.currentIndexChanged.connect(lambda index: settings.set("voice", choices.itemData(index)) if index >= 0 else None)
        card_row(content, "Speaking voice", choices)
        drop = VoiceDropButton()
        drop.setEnabled(not self._voice_importing)
        drop.file_dropped.connect(self._import_voice_clip)
        drop.clicked.connect(self._browse_voice_clip)
        card_row(content, "Import a voice", drop, sub="Use a clear 3–12 second clip with the speaker’s permission. Requires F5-TTS and a supported NVIDIA GPU.")
        body.addWidget(card)

        body.addWidget(group_label("Privacy & shortcuts"))
        card, content = make_card()
        hide_cb = QCheckBox("Hide OpenPronto")
        hide_cb.setChecked(bool(settings.hide_from_capture))
        hide_cb.toggled.connect(lambda checked: settings.set("hide_from_capture", bool(checked)))
        card_row(content, "Screen capture", hide_cb, sub="Hide Pronto from supported screenshots and recordings.")

        sc_enabled_cb = QCheckBox("Enable global keyboard shortcuts")
        sc_enabled_cb.setChecked(bool(settings.shortcuts_enabled))
        sc_enabled_cb.toggled.connect(lambda checked: settings.set("shortcuts_enabled", bool(checked)))
        card_row(content, "Global shortcuts", sc_enabled_cb, sub="Changes take effect after restarting Pronto.")

        from openpronto.ui import shortcuts as _shortcuts
        sc_edits: dict[str, QLineEdit] = {}
        for action_id, info in _shortcuts.load_shortcuts().items():
            ed = QLineEdit(str(info["combo"]))
            ed.setMaxLength(32)
            sc_edits[action_id] = ed
            ed.setFixedWidth(150)
            card_row(content, str(info["label"]), ed)

        sc_btns = QHBoxLayout()
        sc_save = QPushButton("Save shortcuts")
        sc_reset = QPushButton("Reset shortcuts")

        def _save_shortcuts():
            try:
                _shortcuts.set_shortcuts({aid: ed.text() for aid, ed in sc_edits.items()})
                sc_save.setText("Saved (restart for global)")
            except ValueError as err:
                Box.warning(self, "Invalid shortcut", str(err))

        def _reset_shortcuts():
            defaults = _shortcuts.reset_defaults()
            for aid, info in defaults.items():
                if aid in sc_edits:
                    sc_edits[aid].setText(str(info["combo"]))
            sc_save.setText("Save shortcuts")

        sc_save.clicked.connect(_save_shortcuts)
        sc_reset.clicked.connect(_reset_shortcuts)
        sc_btns.addWidget(sc_save)
        sc_btns.addWidget(sc_reset)
        buttons = QWidget()
        button_row = QHBoxLayout(buttons)
        button_row.setContentsMargins(16, 12, 16, 16)
        button_row.addStretch()
        button_row.addLayout(sc_btns)
        content.addWidget(buttons)
        body.addWidget(card)
        self._build_addons_card(body)
        body.addWidget(group_label("Appearance & replies"))
        card, content = make_card()
        app_colors = QComboBox()
        for label_text, key in (("Black", "black"), ("White", "white"), ("Green", "green"), ("Aegean", "aegean"), ("Terracotta", "terracotta")):
            app_colors.addItem(label_text, key)
        app_colors.setCurrentIndex(max(0, app_colors.findData(settings.app_palette)))

        def set_app_palette():
            name = app_colors.currentData()
            settings.set("app_palette", name)
            self._apply_app_palette(name)

        app_colors.currentIndexChanged.connect(set_app_palette)
        card_row(content, "App colors", app_colors, sub="The colours of the whole window.")
        moving = Switch(settings.animations)
        moving.toggled.connect(lambda on: settings.set("animations", on))
        card_row(content, "Animations", moving, sub="Short fades and slides. Without them, everything changes at once. They are also off when Windows' own Animation effects are off.")
        reply = QComboBox()
        reply.addItem("Balanced · brief by default, detailed when needed", "balanced")
        reply.addItem("Detailed · more explanation by default", "detailed")
        reply.setCurrentIndex(max(0, reply.findData(settings.reply_style)))
        reply.currentIndexChanged.connect(lambda _: settings.set("reply_style", reply.currentData()))
        card_row(content, "Reply length", reply)
        remember = Switch(settings.remember_chats)
        remember.toggled.connect(lambda on: settings.set("remember_chats", on))
        card_row(content, "Remember past chats", remember, sub="Pronto keeps short notes of what you told it and uses them in later chats. They stay on this PC unless you turn on a cloud model.")
        facts = Switch(settings.look_up_facts)
        facts.toggled.connect(lambda on: settings.set("look_up_facts", on))
        card_row(content, "Look facts up on Wikipedia", facts, sub="Small models often get names and dates wrong. When you ask about someone or something in the world, Pronto sends the main words of your question to Wikipedia and answers from what it finds.")
        ambient = Switch(settings.ambient_enabled)
        ambient.toggled.connect(lambda on: settings.set("ambient_enabled", on))
        card_row(content, "Describe my screen in the background", ambient, sub="While you are not talking to Pronto, a model on this PC describes the window in front, at most every 75 seconds, so Pronto knows what you are doing. The description never goes to a cloud model.")
        forget_chats = QPushButton("Forget past chats")
        forget_chats.clicked.connect(lambda: self._forget_past_chats(forget_chats))
        card_row(content, "Notes from past chats", forget_chats, sub="Deletes the notes. The chat on screen and the facts Pronto knows about you stay.")
        from openpronto.ui.mascot import COLOR_MIXES
        pronto = self._conv(JARVIS_KEY)
        creature = Mascot(ident(pronto), pronto["color"], 40)
        palette = QComboBox()
        palette.addItem("Current mix", "")
        for name, primary, secondary, outline in [("Pronto", *PRONTO_LOOK.split("|")), *COLOR_MIXES]:
            spec = f"{primary}|{secondary}|{outline}"
            palette.addItem(QIcon(mascot_pixmap(ident(pronto), spec, 23)), name, spec)
            if pronto["color"].lower() in (name.lower(), spec.lower()):
                palette.setCurrentIndex(palette.count() - 1)

        def change_mix(_: int) -> None:
            spec = palette.currentData()
            if spec:
                pronto["color"] = spec
                creature.set_identity(ident(pronto), spec)
                self._save_all()
                self._fill_sidebar()

        palette.currentIndexChanged.connect(change_mix)
        card_row(content, "Pronto’s color mix", palette, lead=creature)
        body.addWidget(card)

    def _offer_skill(self, bot: dict, key: str, typed: str, model: str, ctx: int, record) -> dict | None:
        """A library skill that would help: added after a yes, or by itself when the user chose that."""
        how = "auto" if settings.autopilot and settings.add_skills != "off" else settings.add_skills
        if how == "off" or os.environ.get("PRONTO_NO_SETUP_POPUP"):
            return None
        try:
            entry = skill_library.suggest(typed, model, ctx)
            if entry is None:
                return None
            ask = file_guard.Ask(skill_library.offer_text(entry), "other")
            if how != "auto" and self._approved(bot.get("name", "Pronto"), ask, key) not in {"once", "all"}:
                return None
            name = skill_library.library.add(skill_library.library.fetch(entry["name"]))
            record.step("check", f"Added the skill {name}")
            return next((s for s in skills.added() if s["slug"] == name), None)
        except Exception as e:                  # a skill is a help; the request is answered without it
            log.info("no skill added: %s", e)
            return None

    def _set_autopilot(self, on: bool, switch) -> None:
        """Turning it on takes a second yes, with what can go wrong said plainly."""
        if on and not settings.autopilot:
            box = Box(self)
            box.setTextFormat(Qt.TextFormat.PlainText)
            box.setWindowTitle("Autopilot is dangerous")
            box.setText("Pronto will delete files, change them and run commands without asking. It can be wrong, and some of that can't be undone.")
            box.setInformativeText("It still asks before sending or installing, using connected services or the desktop, and deleting or running commands after reading the web.")
            yes = box.addButton("I understand, turn it on", Box.ButtonRole.AcceptRole)
            no = box.addButton("Cancel", Box.ButtonRole.RejectRole)
            box.setDefaultButton(no)
            box.exec()
            if box.clickedButton() is not yes:
                switch.setChecked(False)
                return
        settings.set("autopilot", on)

    def _build_addons_card(self, body) -> None:
        from openpronto.system import addons, updates

        body.addWidget(group_label("Add-ons and updates"))
        card, content = make_card()
        for row in addons.listing():
            if row["built_in"]:
                continue
            button = QPushButton("Remove" if row["installed"] else "Install")
            button.clicked.connect(lambda _=False, key=row["name"], there=row["installed"], b=button: self._change_addon(key, there, b))
            card_row(content, f"{row['name'].capitalize()} add-on", button, sub=row["about"])
        skill_way = QComboBox()
        for text, key in (("Ask me", "ask"), ("Add them by itself", "auto"), ("Don't offer", "off")):
            skill_way.addItem(text, key)
        skill_way.setCurrentIndex(max(0, skill_way.findData(settings.add_skills)))
        skill_way.currentIndexChanged.connect(lambda _: settings.set("add_skills", skill_way.currentData()))
        card_row(content, "Skills that would help", skill_way, sub="Pronto fetches the list of the skill library and compares it with your request on this PC. Only that library, never other websites.")
        choice = QComboBox()
        for text, key in (("Don't look", "off"), ("Tell me", "tell"), ("Install when Pronto closes", "install")):
            choice.addItem(text, key)
        choice.setCurrentIndex(max(0, choice.findData(settings.updates)))
        choice.currentIndexChanged.connect(lambda _: settings.set("updates", choice.currentData()))
        card_row(content, "Updates", choice, sub="Looking asks GitHub for the newest version. A download is checked against the release before it runs.")
        now = QPushButton("Check now")
        now.clicked.connect(lambda: self._look_for_update(asked=True))
        card_row(content, f"This is version {updates.__version__}", now)
        test = QPushButton("Stop" if self._bench else "Run")
        test.clicked.connect(lambda _=False, b=test: self._test_this_pc(b))
        card_row(content, "Test this PC", test, sub="Runs ten everyday jobs on made-up files and saves a report to your Desktop with your PC's parts, speeds and errors, none of your files or chats. It offers to download a model if one is needed. Takes a few minutes, longer on a slow PC.")
        body.addWidget(card)

    def _test_this_pc(self, button) -> None:
        from openpronto.models import hw_setup
        from openpronto.system import pc_benchmark

        if self._bench:
            self._bench.kill()       # the download or the runner this window started
            return
        model, missing = pc_benchmark.model_to_test(pc_tools.chat_model())
        if missing:
            if full := pc_benchmark.too_big_for_disk(model):
                self._show_hint(full)
                return
            size = hw_setup.estimated_model_vram_gb(model)
            if not Box.question(self, "Test this PC", f"The test needs the model {model}, about {size:.0f} GB to download, once.", yes="Download and test"):
                return
        report = pc_benchmark.report_path(Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation)))
        self._bench = job = _PcTest()
        button.setText("Stop")
        self._show_hint(f"Testing this PC with {model}. You can keep the window open and do nothing else for a fair result.")

        def follow():
            results, output, shown = [], [], [-10]
            work = Path(tempfile.mkdtemp(prefix="pronto-test-"))      # removed here, also when the runner was stopped

            def progress(percent, _status):
                if job.stopped:
                    raise _Stopped
                if percent >= shown[0] + 5:
                    shown[0] = percent
                    self.bench_said.emit(f"Downloading {model}: {percent}%", False)

            try:
                if missing:
                    hw_setup.pull_model(model, progress)
                job.run = run = pc_benchmark.start(model, report, work / "files")
                if job.stopped:
                    run.kill()
                for line in run.stdout:
                    output.append(line)
                    passed = pc_benchmark.done(line)
                    if passed is not None:
                        results.append(passed)
                        self.bench_said.emit(f"Testing this PC: {len(results)} of {pc_benchmark.JOBS} jobs done.", False)
                run.wait()
            except _Stopped:
                pass
            except Exception as why:          # a failed download or start goes into the report too
                output.append(f"{type(why).__name__}: {why}")
            finally:
                shutil.rmtree(work, ignore_errors=True)
            if job.stopped:
                self.bench_said.emit("The test was stopped.", True)
                return
            complete = report.is_file()
            try:
                version = pc_benchmark.finish(report, model, output)
            except Exception as why:
                self.bench_said.emit(f"The report could not be written: {why}", True)
                return
            said = f"{sum(results)} of {len(results)} jobs passed. {version}" if complete else "The test stopped early."
            self.bench_said.emit(f"{said} Send this file from your Desktop: {report.name}", True)

        threading.Thread(target=follow, daemon=True).start()

    def _bench_said(self, words: str, over: bool) -> None:
        if over:
            self._bench = None
        self._show_hint(words)

    def _change_addon(self, key: str, there: bool, button) -> None:
        from openpronto.system import addons

        button.setEnabled(False)
        button.setText("Removing..." if there else "Installing...")

        def work():
            try:
                addons.remove(key) if there else addons.add(key)
                said = f"The {key} add-on was {'removed' if there else 'installed'}. Restart Pronto to use the change."
            except Exception as e:
                said = str(e)
            self.addon_done.emit(said)

        threading.Thread(target=work, daemon=True).start()

    def _empty_old_undo(self) -> None:
        """Also when nothing is changed for weeks, the old copies go."""
        from openpronto.safety.safety_gate import gate

        threading.Thread(target=gate.undo_mgr.prune, daemon=True).start()

    def _look_for_update(self, asked: bool = False) -> None:
        """In the background. Says nothing unless there is news, or the user pressed the button."""
        from openpronto.system import updates

        if not asked and (settings.updates == "off" or os.environ.get("PRONTO_NO_SETUP_POPUP")):
            return

        def work():
            try:
                release = updates.newest()
                if release is None:
                    said = f"Version {updates.__version__} is the newest." if asked else ""
                elif settings.updates == "install" and updates.installed_by_setup():
                    self._update_ready = (updates.download(release), release)
                    said = f"Version {release['version']} is downloaded. It installs when you close Pronto."
                else:
                    said = f"Version {release['version']} is out. Get it from the project's Releases page, or run: openpronto update"
            except updates.UpdateError as e:
                said = str(e) if asked else ""
            if said:
                self.addon_done.emit(said)

        threading.Thread(target=work, daemon=True).start()

    def _install_waiting_update(self) -> None:
        from openpronto.system import updates

        waiting, self._update_ready = getattr(self, "_update_ready", None), None
        if waiting and settings.updates == "install":
            try:
                updates.install(*waiting)
            except (updates.UpdateError, OSError):
                log.warning("the downloaded update was not installed", exc_info=True)

    def _browse_voice_clip(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose an audio clip", str(Path.home()), "Audio (*.wav *.mp3 *.m4a *.flac *.ogg *.opus *.aac *.wma *.mp4 *.webm);;All files (*)")
        if path:
            self._import_voice_clip(path)

    def _import_voice_clip(self, path: str) -> None:
        if self._voice_importing:
            return
        from openpronto.models import hw_setup
        if VOICE.engine != "f5" or not hw_setup.gpu_voice_ok():
            Box.information(self, "Voice cloning", "Voice cloning needs F5-TTS and a supported NVIDIA GPU. Your current voice remains available.")
            return
        listener = getattr(getattr(self.jarvis, "audio", None), "listener", None)
        if not listener or not listener.ready.is_set():
            Box.information(self, "Voice cloning", "Speech recognition is still starting. Try again when Pronto is ready.")
            return
        allowed = Box.question(self, "Import voice", "Do you have this speaker’s permission to clone their voice?", yes="Yes, I do", no="No", careful=True)
        if not allowed:
            return
        if not getattr(self, "_voice_import_signal_connected", False):
            self.voice_import_finished.connect(self._voice_import_done)
            self._voice_import_signal_connected = True
        self._voice_importing = True
        if self.pages.currentWidget() is self.settings_page:
            self._fill_settings()
        else:
            self._fill_tools()

        def prepare():
            from openpronto.voice.voice_import import import_voice
            try:
                def transcribe(audio):
                    segments, _ = listener.stt.transcribe(audio, language=AUDIO.stt_language, vad_filter=True)
                    return " ".join(segment.text.strip() for segment in segments)
                name = import_voice(path, transcribe)
                self.voice_import_finished.emit(name, "")
            except Exception as exc:
                self.voice_import_finished.emit("", str(exc))

        threading.Thread(target=prepare, daemon=True, name="voice-import").start()

    def _voice_import_done(self, name: str, error: str) -> None:
        self._voice_importing = False
        if name:
            settings.set("voice", name)
        if self.pages.currentWidget() is self.tools_page:
            self._fill_tools()
        elif self.pages.currentWidget() is self.settings_page:
            self._fill_settings()
        if error:
            Box.warning(self, "Voice import failed", error)

    def _performance_card(self) -> None:
        from openpronto.models import compute

        self.settings_body.addWidget(group_label("Performance"))
        card, content = make_card()
        choice = QComboBox()
        choice.setAccessibleName("What answers are computed on")
        choice.addItem("Automatic", "auto")
        choice.addItem("Processor only", "cpu")
        choice.setCurrentIndex(max(0, choice.findData("cpu" if compute.cpu_only() else "auto")))
        choice.setEnabled("PRONTO_COMPUTE" not in os.environ)
        choice.currentIndexChanged.connect(lambda i: self._set_compute(choice.itemData(i)))
        card_row(content, "Compute answers on", choice, glyph="settings",
                 sub="Processor only leaves the graphics card to games and other programs, and works on PCs without one. Answers take longer, so a small model is best. Windows may still draw windows with the card.")
        now = QLabel("Checking")
        card_row(content, "Used right now", now, glyph="memory", sub=f"As reported by Ollama for {pc_tools.chat_model()}.")
        self.settings_body.addWidget(card)

        def ask() -> None:
            try:
                self._ran_on.emit(now, compute.where(pc_tools.chat_model()))
            except (RuntimeError, OSError):
                pass                    # the page was closed meanwhile

        threading.Thread(target=ask, daemon=True).start()

    def _set_compute(self, where: str) -> None:
        """The next request loads the model where it belongs."""
        from openpronto.models import hw_setup

        settings.set("compute", where)
        client = getattr(self.jarvis, "client", None)
        if client is not None:
            client.num_ctx = hw_setup.recommended_num_ctx(hw_setup.detect_specs())

    def _private_card(self) -> None:
        self.settings_body.addWidget(group_label("Private files"))
        card, content = make_card()
        files = sealed.status()
        plain = [n for n, on in files.items() if not on]
        good, lines, wrong = audit.verify()
        card_row(content, "Encrypted on this PC", QLabel(f"{len(files) - len(plain)} of {len(files)}"), glyph="shield",
                 sub="Chats, memory, activity and your library. Only your Windows account can open them. The program log, copies kept for undo and files Pronto made for you are not encrypted."
                 if not plain and sealed.available() else "Encryption is not installed. Update Pronto." if not sealed.available() else f"Not yet: {', '.join(plain)}. Close Pronto and open it again.")
        card_row(content, "Security log", QLabel("Unchanged" if good else "Changed"), glyph="clock",
                 sub=f"{lines} steps and refusals, each signed." if good else wrong)
        self.settings_body.addWidget(card)

    def _logins_card(self) -> None:
        self.settings_body.addWidget(group_label("Saved logins"))
        card, content = make_card()
        add = QPushButton("Add login")
        add.clicked.connect(lambda: self._login_dialog() and QTimer.singleShot(0, self._fill_settings))
        card_row(content, "Passwords Pronto remembers", add, glyph="shield",
                 sub="Encrypted with your Windows account, on this PC only. They are never shown to a model, written in a chat, or exported.")
        for login in vault.logins():
            box = QWidget()
            row = QHBoxLayout(box)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)
            copy, drop = QPushButton("Copy"), QPushButton("Delete")

            def do_copy(_c=False, i=login["id"], b=copy) -> None:
                try:
                    self._copy_secret(vault.password(i))
                    b.setText("Copied for 30 s")
                except (OSError, ValueError):
                    Box.warning(self, "Saved logins", "Windows can't open this login. It was probably saved on another PC or account, so save it again.")

            def do_drop(_c=False, i=login["id"], s=login["site"]) -> None:
                if Box.question(self, "Delete this login?", f"The saved login for {s} is removed from this PC. This can't be undone.", yes="Delete", gone=True):
                    vault.forget(i)
                    QTimer.singleShot(0, self._fill_settings)

            copy.clicked.connect(do_copy)
            drop.clicked.connect(do_drop)
            row.addWidget(copy)
            row.addWidget(drop)
            if "." in login["site"]:
                auto = Switch(login["auto"])
                auto.setToolTip("Sign in here without asking me each time")
                auto.toggled.connect(lambda on, i=login["id"]: vault.set_auto(i, on))
                row.addWidget(auto)
            sub = login["user"] or "No user name"
            if "." in login["site"]:
                sub += (" \u00b7 the switch lets Pronto's web agents sign in here without asking" if importlib.util.find_spec("playwright")
                        else " \u00b7 to let Pronto sign in here, install Browser & Desktop Agents under Tools & MCP")
            card_row(content, login["site"], box, sub=sub)
        self.settings_body.addWidget(card)

    def _allowed_card(self) -> None:
        """The folders Pronto may use, and its rules in words. ``file_guard`` writes the sentences from what it checks."""
        self.settings_body.addWidget(group_label("What Pronto may do"))
        card, content = make_card()
        again = lambda: QTimer.singleShot(0, self._fill_settings)       # noqa: E731
        add = QPushButton("Add folder")

        def do_add() -> None:
            folder = QFileDialog.getExistingDirectory(self, "Choose a folder Pronto may use", str(Path.home() / "Documents"))
            why = file_guard.allow(folder, change=False) if folder else ""
            if why:
                Box.information(self, "What Pronto may do", why)
            again()

        add.clicked.connect(do_add)
        rows = file_guard.folders()
        card_row(content, "Folders you allowed", add, glyph="folder", sub=file_guard.problem or "A new folder starts with looking only. Turn its switch on to let Pronto change files in it without asking.")
        for f in rows:
            box = QWidget()
            line = QHBoxLayout(box)
            line.setContentsMargins(0, 0, 0, 0)
            change = Switch(f["change"])
            change.setToolTip("May change files here without asking")
            change.toggled.connect(lambda on, p=f["path"]: (file_guard.set_change(p, on), again()))
            drop = QPushButton("Remove")
            drop.clicked.connect(lambda _c=False, p=f["path"]: (file_guard.forget(p), again()))
            line.addWidget(change)
            line.addWidget(drop)
            card_row(content, Path(f["path"]).name, box, sub=f"{f['path']} \u00b7 {'may change files' if f['change'] else 'may look'}" + (f" \u00b7 {f['why']}" if f["why"] else ""))
        for title, words in file_guard.rules():
            card_row(content, title, sub=words)
        self.settings_body.addWidget(card)

    def _library_card(self) -> None:
        self.tools_body.addWidget(group_label("Your library"))
        card, content = make_card()
        lib = library.library()
        files, passages, learned = lib.counts()
        add = QPushButton("Add folder")

        def do_add() -> None:
            folder = QFileDialog.getExistingDirectory(self, "Add a folder to Pronto's library", str(Path.home() / "Documents"))
            if not folder:
                return
            why = lib.add(folder)
            if why:
                Box.information(self, "Your library", why)
            self._fill_tools()

        add.clicked.connect(do_add)
        have = f"{files:,} files, {passages:,} passages" + ("" if learned >= passages else f", {learned:,} of them searchable by meaning so far") if files else "Empty"
        card_row(content, "Folders Pronto can search", add, glyph="folder",
                 sub=f"{have}. Notes, documents, PDFs and code are indexed on this PC, so you can ask \u201cwhat do my notes say about \u2026\u201d. {lib.state}".strip())
        if lib.reading and not getattr(self, "_library_look", False):         # it is reading: show how far it got
            self._library_look = True

            def again() -> None:
                self._library_look = False
                if self.pages.currentWidget() is self.tools_page and QApplication.activeModalWidget() is None:
                    bar = self.tools_page if isinstance(self.tools_page, QScrollArea) else self.tools_page.findChild(QScrollArea)
                    at = bar.verticalScrollBar().value() if bar else 0
                    self._fill_tools()
                    if bar:
                        QTimer.singleShot(0, lambda: bar.verticalScrollBar().setValue(at))

            QTimer.singleShot(6000, again)
        for f in lib.folders():
            drop = QPushButton("Remove")
            drop.clicked.connect(lambda _c=False, p=f["path"], b=drop: self._drop_library_folder(p, b))
            card_row(content, Path(f["path"]).name, drop, sub=f"{f['path']} \u00b7 {f['files']:,} files. {f['note']}".strip())
        self.tools_body.addWidget(card)

    def _drop_library_folder(self, path: str, button: QPushButton) -> None:
        """Taking out a big folder takes seconds, so it happens beside the window."""
        button.setEnabled(False)
        button.setText("Removing\u2026")
        work = threading.Thread(target=library.library().remove, args=(path,), daemon=True)
        work.start()

        def look() -> None:
            if work.is_alive():
                QTimer.singleShot(200, look)
            elif self.pages.currentWidget() is self.tools_page:
                self._fill_tools()

        QTimer.singleShot(200, look)

    def _skills_card(self) -> None:
        self.tools_body.addWidget(group_label("Skills"))
        card, content = make_card()
        b = QPushButton("Open the skill library")
        b.clicked.connect(lambda _c=False: self.show_page("skills"))
        on = sum(s["slug"] not in skills.switched_off() for s in skills.added())
        card_row(content, "Guides that teach Pronto a kind of task", b, glyph="study",
                 sub=f"{on or 'No'} skill{'' if on == 1 else 's'} on. Pronto opens one when a request needs it, or when you name it, for example \u201cuse the study-cards skill\u201d.")
        self.tools_body.addWidget(card)

    def _telegram_card(self) -> None:
        """Link one phone through Telegram: a bot token, then a code to send."""
        from openpronto.phone import telegram_gateway as telegram

        link = telegram.link
        self.tools_body.addWidget(group_label("Message Pronto from your phone"))
        card, content = make_card()
        self.tools_body.addWidget(card)

        def again() -> None:
            QTimer.singleShot(0, self._fill_tools)

        def button(text: str, act) -> QPushButton:
            b = QPushButton(text)
            b.clicked.connect(lambda _c=False: act())
            return b

        def forget() -> None:
            link.forget()
            again()

        if why := telegram.not_allowed():
            card_row(content, "Not possible now", None, glyph="shield", sub=why)
            return
        if link.user_id and not link.code:
            state = link.problem or ("Ready. Open the chat with your bot and write." if link.running else "Not running. Restart Pronto.")
            card_row(content, f"Linked to {link.name or 'your phone'} through @{link.bot_name}", button("Unlink", forget), glyph="shield", sub=state)
        elif link.code:
            code = link.code
            card_row(content, f"{code[:4]} {code[4:]}", button("Cancel", forget), glyph="shield",
                     sub=f"On your phone, open @{link.bot_name} in Telegram, press Start and send this code. It works once, for ten minutes. {link.problem}".strip())

            def look() -> None:
                if self.pages.currentWidget() is self.tools_page and card.isVisible():
                    again() if link.code != code else QTimer.singleShot(1500, look)

            QTimer.singleShot(1500, look)
        else:
            line = QLineEdit()
            line.setEchoMode(QLineEdit.EchoMode.Password)
            line.setPlaceholderText("Paste the token from BotFather")
            line.setAccessibleName("Telegram bot token")

            def connect() -> None:
                try:
                    link.connect(line.text())
                except telegram.TelegramError as e:
                    Box.warning(self, "Telegram", str(e))
                    return
                again()

            if link.problem:
                card_row(content, link.problem, None, glyph="shield")
            if link.bot_name:
                def fresh() -> None:
                    link.new_code()
                    again()

                card_row(content, f"Link again with @{link.bot_name}", button("New code", fresh), glyph="chat", sub="Your bot is still set up.")
            card_row(content, "1. Make a bot of your own, free", button("Open BotFather", lambda: webbrowser.open("https://t.me/BotFather")), glyph="chat",
                     sub="In Telegram, send /newbot to @BotFather and choose a name. It answers with a token.")
            row = QHBoxLayout()
            row.setContentsMargins(16, 4, 16, 8)
            row.setSpacing(8)
            row.addWidget(line, 1)
            row.addWidget(button("2. Link", connect))
            content.addLayout(row)
        note = label("Only the phone you link can write to Pronto, and no port is opened on this PC. File changes ask on your phone. Commands, mail and deleting outside "
                     "your allowed folders ask at the PC only. Telegram carries the messages and can read them, so keep secrets out of this chat.", "caption")
        note.setWordWrap(True)
        note.setContentsMargins(16, 4, 16, 12)
        content.addWidget(note)

    def _phone_connect_card(self) -> None:
        from openpronto.phone import phone_chat

        self._telegram_card()
        if net_policy.current().pc_only:
            self.tools_body.addWidget(group_label("Phone page in your own private network"))
            card, content = make_card()
            open_settings = QPushButton("Open Settings")
            open_settings.clicked.connect(lambda: self.show_page("settings"))
            card_row(content, "Off: Pronto takes requests from this PC only", open_settings, glyph="shield",
                     sub="Nothing passes through another company\u2019s servers readable, but it needs Tailscale on both devices. Turn off \u201cRequests from this PC only\u201d in Settings and restart Pronto.")
            self.tools_body.addWidget(card)
            return
        self.tools_body.addWidget(group_label("Phone page in your own private network (Tailscale)"))
        card, content = make_card()

        ts_ip = phone_chat.detect_tailscale_ip()
        url = phone_chat.phone_chat_url() or (f"http://{ts_ip}:8765" if ts_ip else "http://127.0.0.1:8765")
        tok = phone_chat.phone_chat_token()
        full_link = f"{url}/?token={tok}" if tok else url

        status_text = (
            f"Tailscale ready ({ts_ip}) — works on Wi-Fi or cellular anywhere."
            if ts_ip
            else "Tailscale not detected yet — install Tailscale on PC & phone to connect away from home."
        )
        status_lbl = label(status_text, "caption")
        status_lbl.setWordWrap(True)
        content.addWidget(status_lbl)

        steps_lbl = label(
            "1. Install Tailscale on your PC and phone (sign into the same account — no router setup needed).\n"
            "2. Click 'Copy Phone Link & Token' below and open it in your phone's browser.\n"
            "3. Optional: Enable Auto-Start so OpenPronto launches automatically when your PC turns on.",
            "caption",
        )
        steps_lbl.setWordWrap(True)
        content.addWidget(steps_lbl)

        row = QHBoxLayout()
        copy_btn = QPushButton("Copy Phone Link & Token")

        def _copy_link():
            from openpronto.system import platform_utils
            platform_utils.clipboard_set(full_link)
            copy_btn.setText("Copied!")
            QTimer.singleShot(2000, lambda: copy_btn.setText("Copy Phone Link & Token"))

        copy_btn.clicked.connect(_copy_link)
        row.addWidget(copy_btn)

        if not ts_ip:
            ts_btn = QPushButton("Get Tailscale")
            ts_btn.clicked.connect(lambda: webbrowser.open("https://tailscale.com/download"))
            row.addWidget(ts_btn)

        auto_btn = QPushButton("Enable Auto-Start")

        def _enable_autostart():
            from openpronto.config import ROOT

            ps1 = ROOT / "scripts" / "autostart_windows.ps1"
            if ps1.is_file():
                subprocess.Popen(
                    ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1), "-Action", "Install"],
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                auto_btn.setText("Auto-Start Enabled")
            else:
                auto_btn.setText("Only with OpenProntoSetup.exe")

        auto_btn.clicked.connect(_enable_autostart)
        row.addWidget(auto_btn)
        content.addLayout(row)
        self.tools_body.addWidget(card)

    def _connection_cards(self) -> None:
        """What is connected, then the services to choose from: a few at first, the rest with the search box or the button."""
        self.tools_body.addWidget(group_label("Connected"))
        servers = mcp_client.manager.list_servers()
        if not servers:
            card2, cv2 = make_card()
            card_row(cv2, "Nothing connected yet",
                     sub="Pick a service below, or use Add MCP server for any other one. Pronto asks before it changes anything there.")
            self.tools_body.addWidget(card2)
        else:
            card2, cv2 = make_card()
            for s in servers:
                sid = s["id"]
                count, err = mcp_client.manager.server_status(sid)
                detail = s.get("url") if s.get("transport") == "http" else " ".join([s.get("command", ""), *(s.get("args") or [])])
                if err:
                    sub = f"Error: {err[:120]}"
                elif count >= 0:
                    off = len(s.get("tools_off") or [])
                    sub = f"{count} tool{'s' if count != 1 else ''} ready{f', {off} switched off' if off else ''} \u00b7 {detail[:80]}"
                else:
                    sub = f"Connects on first use \u00b7 {detail[:80]}"
                right = QWidget()
                rh = QHBoxLayout(right)
                rh.setContentsMargins(0, 0, 0, 0)
                rh.setSpacing(8)
                test = QPushButton("Test")
                test.clicked.connect(lambda _c=False, i=sid: self._refresh_mcp(i))
                rem = icon_button("close", "Remove server", 28)
                rem.clicked.connect(lambda _c=False, i=sid: self._remove_mcp(i))
                allowed = QComboBox()
                for value, text in mcp_client.MODES:
                    allowed.addItem(text, value)
                allowed.setCurrentIndex(max(0, allowed.findData(s.get("mode", "ask") if s.get("enabled", True) else "off")))
                allowed.setAccessibleName(f"What Pronto may do in {s['name']}")
                allowed.setToolTip("Read only: Pronto can look things up here and change nothing.\nAsk before changes: every change waits for your yes.")
                allowed.currentIndexChanged.connect(lambda _n, i=sid, box=allowed: self._limit_mcp(i, box.currentData()))
                if s.get("auth") == "oauth" and err:
                    again = QPushButton("Sign in")
                    again.clicked.connect(lambda _c=False, e=s: self._sign_in_again(e))
                    rh.addWidget(again)
                if count > 0:
                    single = QPushButton("Tools")
                    single.setToolTip("Switch single tools of this server off")
                    single.clicked.connect(lambda _c=False, e=s: self._choose_mcp_tools(e))
                    rh.addWidget(single)
                rh.addWidget(test)
                rh.addWidget(allowed)
                rh.addWidget(rem)
                card_row(cv2, s["name"], right, sub=sub, glyph="robot")
            self.tools_body.addWidget(card2)
        self.tools_body.addWidget(group_label("Connect a service"))
        find = QLineEdit(self._service_words)
        find.setPlaceholderText(f"Search {len(mcp_catalog.CATALOG)} services, such as calendar, tasks or code")
        find.setAccessibleName("Search services")
        find.setClearButtonEnabled(True)
        self.tools_body.addWidget(find)
        have, groups = mcp_catalog.installed_ids(), []
        for name in mcp_catalog.GROUPS:
            card, inside = make_card()
            rows = []
            for srv in (s for s in mcp_catalog.CATALOG if s.group == name):
                if srv.id in have:
                    right = label("Added", "caption")
                else:
                    right = QPushButton("Setup guide" if srv.ask == "guide" else "Connect" if srv.ask in ("sign_in", "client_file", "address_token") else "Add")
                    right.clicked.connect(lambda _c=False, s=srv: self._add_catalog_server(s))
                holder = QWidget()
                line = QVBoxLayout(holder)
                line.setContentsMargins(0, 0, 0, 0)
                line.setSpacing(0)
                card_row(line, srv.name, right, sub=srv.blurb, glyph=srv.glyph)
                inside.addWidget(holder)
                rows.append((holder, srv, f"{srv.name} {srv.blurb} {srv.group}".lower()))
            title = group_label(name)
            self.tools_body.addWidget(title)
            self.tools_body.addWidget(card)
            groups.append((title, card, rows))
        more = QPushButton(f"Show all {len(mcp_catalog.CATALOG)} services")
        self.tools_body.addWidget(more, 0, Qt.AlignmentFlag.AlignLeft)
        nothing = label("No service fits. Any other MCP server can be added with Add MCP server.", "caption")
        self.tools_body.addWidget(nothing)

        def show(everything: bool = False) -> None:
            self._service_words = find.text()
            words = find.text().lower().split()
            seen = 0
            for title, card, rows in groups:
                fits = [bool(everything or words) and all(w in text for w in words) or not words and srv.id in mcp_catalog.FIRST for _w, srv, text in rows]
                for (holder, _srv, _text), on in zip(rows, fits):
                    holder.setVisible(on)
                title.setVisible(any(fits))
                card.setVisible(any(fits))
                seen += sum(fits)
            more.setVisible(not everything and not words)
            nothing.setVisible(not seen)

        find.textChanged.connect(lambda _t: show())
        more.clicked.connect(lambda: show(True))
        show()

    _service_words = ""        # what the search box of the services holds, kept when the screen is filled again

    def _fill_tools(self) -> None:
        clear_layout(self.tools_body)
        self._connection_cards()
        self._phone_connect_card()
        self._voice_settings()
        self._skills_card()
        self._library_card()
        self.tools_body.addWidget(group_label("Built-in local capabilities"))
        card, cv = make_card()
        for glyph, title, sub in (
            ("pages", "Files & folders", "List, find, read (text, PDF, Word), create, edit, move and delete files anywhere on this PC."),
            ("screen", "PowerShell & apps", "Run any PowerShell command, scripts, git, npm, python, and open apps or URLs."),
            ("globe", "Web & deep research", "Search the web, read pages, and run multi-step deep research."),
            *([("code", "Code sandbox", "Runs code Pronto writes without network and without access to your files, so it needs no approval.")] if sandbox.available() else []),
        ):
            card_row(cv, title, label("Active", "caption"), sub=sub, glyph=glyph)
        self.tools_body.addWidget(card)

        from openpronto.models import hw_setup
        weak_pc = hw_setup.is_weak_pc()
        rcfg = pc_tools.routing_settings()
        self.tools_body.addWidget(group_label("Safety"))
        card_s, cv_s = make_card()
        pilot_sw = Switch(settings.autopilot)
        pilot_sw.toggled.connect(lambda on: self._set_autopilot(on, pilot_sw))
        card_row(cv_s, "Autopilot (risky)", pilot_sw, glyph="shield",
                 sub="DANGEROUS. Pronto changes and deletes files and runs commands without asking, and adds skills by itself. Mistakes may not be undoable.")
        from openpronto.orchestrator.ledger_bridge import ledger_runtime
        ledger_sw = Switch(ledger_runtime.is_enabled())
        ledger_sw.toggled.connect(lambda on: (ledger_runtime.set_enabled(on), self._fill_tools()))
        card_row(cv_s, "LEDGER staged verification (experimental)", ledger_sw, glyph="shield",
                 sub="Batches risky file/shell approvals in SQLite WAL instead of swapping per step.")
        if ledger_runtime.is_enabled():
            pending_rows = ledger_runtime.needs_human()
            if not pending_rows:
                card_row(cv_s, "LEDGER approval queue", label("Empty", "caption"), glyph="pages",
                         sub="No actions waiting for approval.")
            for item in pending_rows[:5]:
                act_box = QWidget()
                ah = QHBoxLayout(act_box)
                ah.setContentsMargins(0, 0, 0, 0)
                ah.setSpacing(6)
                app_btn = QPushButton("Approve")
                rej_btn = QPushButton("Reject")
                aid = int(item["id"])
                app_btn.clicked.connect(lambda _c=False, i=aid: (ledger_runtime.approve(i), self._fill_tools()))
                rej_btn.clicked.connect(lambda _c=False, i=aid: (ledger_runtime.reject(i), self._fill_tools()))
                ah.addWidget(app_btn)
                ah.addWidget(rej_btn)
                card_row(cv_s, f"#{aid} {item['tool']} ({item['agent']})", act_box, glyph="pages",
                         sub=f"{item['reason']} · {str(item['args'])[:80]}")
        self.tools_body.addWidget(card_s)
        self._fill_cloud_card(weak_pc)

        self.tools_body.addWidget(group_label("Task-based model routing"))
        card_r, cv_r = make_card()
        self.tools_body.addWidget(card_r)
        rec_btn = QPushButton("Benchmark PC && recommend")
        rec_btn.clicked.connect(self._open_setup_dialog)
        card_row(cv_r, "Hardware benchmark & model setup", rec_btn, glyph="robot",
                 sub=f"Active chat model: {rcfg['chat_model']} · Benchmarks GPU/VRAM so responses stay fast.")
        heal_btn = QPushButton("Health check && auto-fix")
        heal_btn.clicked.connect(self._run_health_check_dialog)
        card_row(cv_r, "Self-healing & VRAM diagnostics", heal_btn, glyph="shield",
                 sub="Verifies Ollama, GPU offloading, disk/RAM headroom, and auto-fixes common issues.")
        from openpronto.models import auto_runtime
        models_dir = auto_runtime.managed_models_dir()
        self.tools_body.addWidget(group_label("Downloaded AI models"))
        card_m, cv_m = make_card()
        open_dir_btn = QPushButton("Open folder")
        open_dir_btn.clicked.connect(lambda: os.startfile(str(models_dir)) if models_dir.exists() else None)
        place = QWidget()
        place_row = QHBoxLayout(place)
        place_row.setContentsMargins(0, 0, 0, 0)
        place_row.setSpacing(6)
        change_dir_btn = QPushButton("Change…")
        change_dir_btn.clicked.connect(lambda: self._choose_model_folder(self) and self._fill_tools())
        place_row.addWidget(open_dir_btn)
        place_row.addWidget(change_dir_btn)
        free = auto_runtime.detect_free_disk_gb(models_dir if models_dir.exists() else Path(models_dir.anchor))
        card_row(cv_m, "Where models are installed", place, glyph="folder",
                 sub=f"{models_dir} · {free:,.0f} GB free" if Path(models_dir.anchor).exists() else f"{models_dir} · this drive isn't connected")
        detailed = auto_runtime.list_models_detailed()
        if not detailed:
            card_row(cv_m, "No models downloaded yet", sub="Click Benchmark PC & recommend above to install the best model for your PC.")
        for info in detailed:
            mname = info["name"]
            del_btn = QPushButton("Delete")
            del_btn.clicked.connect(lambda _c=False, mn=mname: self._delete_model_clicked(mn))
            kind = "memory embeddings" if info["is_embed"] else "chat / agent model"
            card_row(cv_m, mname, del_btn, glyph="robot", sub=f"{info['size_gb']:.2f} GB · {kind}")
        self.tools_body.addWidget(card_m)
        auto_sw = Switch(rcfg["auto_route"])
        auto_sw.toggled.connect(lambda on: pc_tools.set_routing_setting("auto_route", on))
        card_row(cv_r, "Auto-switch models by task", auto_sw, glyph="shuffle",
                 sub="Loads the specialist model on demand, unloads your chat model to free VRAM, then offloads when done.")
        check_sw = Switch(rcfg["check_work"])
        check_sw.toggled.connect(lambda on: pc_tools.set_routing_setting("check_work", on))
        card_row(cv_r, "Plan first and check the result", check_sw, glyph="shield",
                 sub="For file jobs with several steps. Pronto writes down the parts first and checks each one afterwards. It always looks at the disk, with this off too. Slower, and in our tests not more often right.")
        names = list_chat_models()
        for title, sub, key, glyph in (
            ("Reasoning & research model", "Used for Deep research and complex analysis, strategy, or architecture.",
             "reasoning_model", "globe"),
            ("Coding model", "Used for writing, debugging, reviewing, or refactoring code.",
             "coding_model", "pages"),
        ):
            picker = QComboBox()
            opts = list(names)
            cur = rcfg[key]
            if cur not in opts:
                opts.insert(0, cur)
            picker.addItems(opts)
            picker.setCurrentText(cur)
            picker.currentTextChanged.connect(lambda val, k=key: pc_tools.set_routing_setting(k, val))
            card_row(cv_r, title, picker, glyph=glyph, sub=sub)

    def _delete_model_clicked(self, model_name: str) -> None:
        from openpronto.models import auto_runtime

        ok, msg = auto_runtime.delete_model(model_name)
        self._show_hint(msg)
        if ok:
            self.models = list_chat_models()
            self._fill_tools()

    def _run_health_check_dialog(self) -> None:
        from openpronto.models import auto_runtime

        dlg = Sheet(self)
        dlg.setWindowTitle("OpenPronto Health Check & Auto-Fix")
        dlg.setMinimumWidth(520)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(8)
        status = label("Checking Ollama, GPU VRAM, disk, and model health…", "h2", wrap=True)
        lay.addWidget(status)
        body = label("", "caption", wrap=True)
        lay.addWidget(body)
        btns = QHBoxLayout()
        btns.addStretch(1)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        btns.addWidget(close_btn)
        lay.addLayout(btns)

        class _Sig(QObject):
            done = pyqtSignal(object)

        sig = _Sig(dlg)

        def _render(rep: dict) -> None:
            prof = rep.get("profile") or {}
            specs = rep.get("specs") or {}
            status.setText("All systems healthy" if rep.get("ok") else "Attention needed")
            lines = [
                f"GPU: {specs.get('gpu_name', '?')} ({specs.get('vram_gb', 0):.1f} GB VRAM, {rep.get('free_vram_gb', 0):.1f} GB free)",
                f"RAM: {rep.get('free_ram_gb', 0):.1f} / {specs.get('ram_gb', 0):.1f} GB free · Disk: {rep.get('free_disk_gb', 0):.1f} GB free",
                f"Ollama: {'online' if rep.get('ollama_ok') else 'offline'} ({rep.get('ollama_version') or '?'}) · ctx {prof.get('num_ctx', 0)} · max loaded {prof.get('max_loaded_models', 1)}",
            ]
            loaded = rep.get("loaded_models") or []
            if loaded:
                lines.append("Loaded in memory: " + ", ".join(
                    f"{m['name']} ({m['gpu_pct']:.0f}% GPU)" for m in loaded
                ))
            if rep.get("actions_taken"):
                lines.append("\nAuto-fixes applied:\n- " + "\n- ".join(rep["actions_taken"]))
            if rep.get("warnings"):
                lines.append("\nNotes:\n- " + "\n- ".join(rep["warnings"]))
            body.setText("\n".join(lines))

        sig.done.connect(_render)
        threading.Thread(
            target=lambda: sig.done.emit(auto_runtime.verify_and_heal(auto_start=True)),
            daemon=True,
        ).start()
        dlg.exec()

    def _limit_mcp(self, sid: str, mode: str) -> None:
        mcp_client.manager.set_mode(sid, mode)
        QTimer.singleShot(0, self._fill_tools)          # not while the list that was clicked is still open

    def _choose_mcp_tools(self, server: dict) -> None:
        dlg = Sheet(self)
        dlg.setWindowTitle(f"Tools of {server['name']}")
        dlg.setMinimumWidth(460)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(12)
        lay.addWidget(label(f"Tools of {server['name']}", "h2", wrap=True))
        lay.addWidget(label("Pronto can't see or use a tool that is switched off here. A tool the server adds later is on, and its changes ask first.", "caption", wrap=True))
        area, inner = QScrollArea(), QWidget()
        area.setWidgetResizable(True)
        rows = QVBoxLayout(inner)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(4)
        off, boxes = set(server.get("tools_off") or []), []
        for tool in mcp_client.manager.tools_of(server["id"]):
            box = QCheckBox(str(tool["name"]).replace("_", " "))
            box.setChecked(tool["name"] not in off)
            box.setToolTip(html.escape(mcp_client._short(str(tool.get("description") or ""), 200)))
            boxes.append((tool["name"], box))
            rows.addWidget(box)
        rows.addStretch(1)
        area.setWidget(inner)
        area.setMinimumHeight(240)
        lay.addWidget(area)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setProperty("accent", True)
        buttons.setStyleSheet("QDialogButtonBox { button-layout: 3; }")         # the main button on the right, as in the other dialogs
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addWidget(buttons)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            here = {name for name, _box in boxes}
            mcp_client.manager.set_tools_off(server["id"], [*(off - here), *(name for name, box in boxes if not box.isChecked())])
            self._fill_tools()

    def _remove_mcp(self, sid: str) -> None:
        mcp_client.manager.remove_server(sid)
        self._fill_tools()

    def _refresh_mcp(self, sid: str) -> None:
        def go() -> None:
            mcp_client.manager.refresh(sid)
            QTimer.singleShot(0, self._fill_tools)

        threading.Thread(target=go, daemon=True).start()

    def _fill_cloud_card(self, weak_pc: bool) -> None:
        cfg = cloud_brain.settings()
        prov = cloud_brain.provider(cfg["provider"])
        self.tools_body.addWidget(group_label("Cloud brain"))
        card, cv = make_card()
        sw = Switch(cloud_brain.active())
        sw.toggled.connect(self._toggle_cloud)
        sub = ("Chat text goes to the provider you pick. Screenshots and camera frames stay on this PC, "
               "and Pronto answers locally when the cloud can't be reached.")
        if weak_pc:
            sub = "Recommended for this PC: smarter, faster answers than it can run locally. " + sub
        card_row(cv, "Free cloud brain", sw, glyph="globe", sub=sub)
        private = Switch(cfg["keep_private"])
        private.toggled.connect(lambda on: cloud_brain.save(keep_private=bool(on)))
        card_row(cv, "Keep private things on this PC", private, glyph="shield",
                 sub="A chat with text from your files, mail, library, notes or services is answered by the model on this PC. Activity lists every request that goes to the cloud.")

        picker = QComboBox()
        for p in cloud_brain.PROVIDERS:
            picker.addItem(p.name, p.id)
        picker.setCurrentIndex(picker.findData(prov.id))
        picker.currentIndexChanged.connect(
            lambda i: (cloud_brain.save(provider=picker.itemData(i)), self._fill_tools()))
        card_row(cv, "Provider", picker, glyph="shuffle")

        key_box = QWidget()
        kh = QHBoxLayout(key_box)
        kh.setContentsMargins(0, 0, 0, 0)
        kh.setSpacing(6)
        key_ed = QLineEdit(cfg["api_key"])
        key_ed.setEchoMode(QLineEdit.EchoMode.Password)
        key_ed.setPlaceholderText(prov.key_hint)
        key_ed.setFixedWidth(220)
        key_ed.editingFinished.connect(lambda: cloud_brain.save(api_key=key_ed.text().strip()))
        kh.addWidget(key_ed)
        if prov.signup_url:
            get = QPushButton("Get a free key")
            get.clicked.connect(lambda: webbrowser.open(prov.signup_url))
            kh.addWidget(get)
        card_row(cv, "API key", key_box, glyph="shield")

        if prov.id == "custom":
            url_ed = QLineEdit(cfg["base_url"])
            url_ed.setPlaceholderText("https://example.com/v1")
            url_ed.setFixedWidth(300)
            url_ed.editingFinished.connect(lambda: cloud_brain.save(base_url=url_ed.text().strip().rstrip("/")))
            card_row(cv, "Server URL", url_ed, glyph="globe")
        model_ed = QLineEdit(cfg["model"])
        model_ed.setFixedWidth(300)
        model_ed.editingFinished.connect(lambda: cloud_brain.save(model=model_ed.text().strip()))
        test = QPushButton("Test")
        test.clicked.connect(self._test_cloud)
        model_box = QWidget()
        mh = QHBoxLayout(model_box)
        mh.setContentsMargins(0, 0, 0, 0)
        mh.setSpacing(6)
        mh.addWidget(model_ed)
        mh.addWidget(test)
        card_row(cv, "Model", model_box, glyph="robot")
        self.tools_body.addWidget(card)

    def _toggle_cloud(self, on: bool) -> None:
        cfg = cloud_brain.settings()
        if on and not cfg["api_key"]:
            Box.information(self, "Cloud brain", "Paste an API key first. \u201cGet a free key\u201d opens the sign-up page.")
            self._fill_tools()
            return
        cloud_brain.save(enabled=on)
        self._refresh_footer()

    def _test_cloud(self) -> None:
        def go() -> None:
            err = cloud_brain.test()
            QTimer.singleShot(0, lambda: Box.information(
                self, "Cloud brain", err or f"Connected. {cloud_brain.settings()['model']} answered."))

        threading.Thread(target=go, daemon=True).start()

    def _add_catalog_server(self, srv: mcp_catalog.CatalogServer) -> None:
        value = address = ""
        if srv.ask == "guide":
            Box.information(self, f"{srv.name} setup", "Pronto can\u2019t connect to this service yet. Its official guide will open in your browser.")
            webbrowser.open(srv.setup_url)
            return
        if srv.ask in ("sign_in", "client_file"):
            self._connect_with_sign_in(srv)
            return
        if srv.ask == "folder":
            value = QFileDialog.getExistingDirectory(self, srv.ask_label, str(Path.home()))
            if not value:
                return
        elif srv.ask in ("token", "address_token"):
            if srv.ask == "address_token":
                address, ok = Ask.getText(self, f"Connect {srv.name}", f"Address of {srv.name}, for example http://homeassistant.local:8123")
                if not ok or not address.strip():
                    return
                try:
                    address = mcp_catalog.home_address(address)
                except ValueError as e:
                    Box.warning(self, f"Connect {srv.name}", str(e))
                    return
            if not Box.question(self, f"Connect {srv.name}", "Use a narrowly scoped token. Pronto stores it in its local MCP configuration file and sends it to this service.", careful=True):
                return
            value, ok = Ask.getText(self, f"Add {srv.name}", srv.ask_label, QLineEdit.EchoMode.Password)
            if not ok or not value.strip():
                return
            value = value.strip()
        runtime = mcp_catalog.missing_runtime(srv)
        if runtime and not Box.question(self, f"Add {srv.name}", f"{srv.name} needs {runtime}. Install it now? This takes a minute or two.", yes="Install"):
            return

        def go() -> None:
            try:
                err = mcp_catalog.install_runtime(srv) if runtime else ""
                if err:
                    self.mcp_catalog_finished.emit(srv.name, err)
                    return
                entry = mcp_catalog.add(srv, value, address)
                _, err = mcp_client.manager.refresh(entry["id"])
                self.mcp_catalog_finished.emit(srv.name, err)
            except Exception as exc:
                self.mcp_catalog_finished.emit(srv.name, str(exc))

        threading.Thread(target=go, daemon=True).start()

    def _connect_with_sign_in(self, srv: mcp_catalog.CatalogServer) -> None:
        """Connect a service through its own sign-in page. Gmail first needs a small file from Google that names the user's own copy of Pronto."""
        client: dict[str, str] = {}
        if self._sign_in_box is not None:
            Box.information(self, f"Connect {srv.name}", f"Finish signing in to {self._sign_in_box[0]} first, or cancel it.")
            return
        box = Box(self)
        box.setWindowTitle(f"Connect {srv.name}")
        known = mcp_catalog.google_client() if srv.ask == "client_file" else None       # one file is enough for all of Google's services
        if srv.ask == "client_file" and known is None:
            box.setText(f"Connect {srv.name}")
            box.setInformativeText(
                "Google asks you to do this once, and it is free:\n\n"
                "1. Open Google\u2019s setup page and sign in with the account you want to connect.\n"
                "2. Keep \u201cDesktop app\u201d, accept Google\u2019s terms and press Continue.\n"
                "3. Download the client file (it ends in .json).\n"
                "4. Come back here and choose that file. Your browser then opens Google\u2019s sign-in page.\n\n"
                "Pronto never sees your password. Pronto keeps an encrypted copy of the file, so you can delete the download afterwards. Anything that changes something in your account asks you first.")
            page = box.addButton("Open Google\u2019s setup page", Box.ButtonRole.ActionRole)
            page.clicked.disconnect()           # keeps this window open while the user is on the page
            page.clicked.connect(lambda: webbrowser.open(srv.setup_url))
            go_on = box.addButton("Choose the file\u2026", Box.ButtonRole.ActionRole)      # same role, so the buttons follow the steps
            box.setDefaultButton(page)
        else:
            box.setText(f"{srv.name}\u2019s own sign-in page opens in your browser.")
            box.setInformativeText("Pronto never sees your password. The sign-in is encrypted on this PC. Anything that changes something there asks you first.")
            go_on = box.addButton("Open the sign-in page", Box.ButtonRole.AcceptRole)
        box.addButton(Box.StandardButton.Cancel)
        box.exec()
        if box.clickedButton() is not go_on:
            return
        if srv.ask == "client_file":
            chosen = known or self._client_file(srv)
            if chosen is None:
                return
            client = chosen
        self._sign_in(srv, None, **client)

    def _client_file(self, srv: mcp_catalog.CatalogServer) -> dict[str, str] | None:
        path, _kind = QFileDialog.getOpenFileName(self, "The file from Google", str(Path.home() / "Downloads"), "Client file (*.json)")
        if not path:
            return None
        try:
            return mcp_oauth.read_client_file(path)
        except mcp_oauth.SignInError as e:
            Box.warning(self, f"Connect {srv.name}", look.plain(e))
            return None

    def _sign_in_again(self, entry: dict) -> None:
        srv = next((c for c in mcp_catalog.CATALOG if c.id == entry.get("catalog")), None)
        if srv is None or self._sign_in_box is not None:
            return
        client: dict[str, str] | None = {}
        if srv.ask == "client_file" and not (mcp_oauth.load(entry["id"]) or {}).get("own_client"):
            client = self._client_file(srv)         # Pronto's copy is gone, for example on a new PC
        if client is not None:
            self._sign_in(srv, entry, **client)

    def _sign_in(self, srv: mcp_catalog.CatalogServer, entry: dict | None, **client: str) -> None:
        """``entry`` is the server that is there already, or None for a new one, which is added only once the sign-in has worked."""
        stop = threading.Event()
        waiting = Box(self)
        waiting.setWindowTitle(srv.name)
        waiting.setText("Finish signing in in your browser.")
        waiting.setInformativeText("This window closes by itself.")
        waiting.setStandardButtons(Box.StandardButton.Cancel)
        waiting.setModal(False)
        waiting.rejected.connect(stop.set)
        self._sign_in_box = (srv.name, waiting)
        waiting.show()

        def go() -> None:
            error, sid = "", entry["id"] if entry else f"new:{srv.id}"
            try:
                mcp_oauth.sign_in(sid, srv.url, scopes=list(srv.scopes) or None, stopped=stop.is_set, **client)
                if not entry and not stop.is_set():
                    added = mcp_catalog.add(srv)["id"]
                    mcp_oauth.move(sid, added)
                    sid = added
                if not stop.is_set():
                    _, error = mcp_client.manager.refresh(sid)
            except mcp_oauth.SignInError as e:
                error = str(e)
            except Exception as e:
                error = f"{type(e).__name__} while signing in."
            finally:
                if sid.startswith("new:"):
                    mcp_oauth.forget(sid)
            self.mcp_catalog_finished.emit(srv.name, "" if stop.is_set() else error)

        threading.Thread(target=go, daemon=True).start()

    def _catalog_finished(self, name: str, error: str) -> None:
        if self._sign_in_box is not None and self._sign_in_box[0] == name:
            waiting, self._sign_in_box = self._sign_in_box[1], None
            waiting.done(0)
        if self.pages.currentWidget() is self.tools_page:
            self._fill_tools()
        if error:
            Box.warning(self, f"{name} connection", look.plain(f"Pronto could not complete the connection. Check the setup and try again.\n\n{error}"))

    def _add_mcp_dialog(self) -> None:
        dlg = Sheet(self)
        dlg.setWindowTitle("Add MCP server")
        dlg.setMinimumWidth(460)
        v = QVBoxLayout(dlg)
        v.setSpacing(10)
        v.addWidget(label("Name"))
        name_ed = QLineEdit()
        name_ed.setPlaceholderText("e.g. GitHub, Playwright, SQLite")
        v.addWidget(name_ed)
        v.addWidget(label("Type"))
        kind = QComboBox()
        kind.addItems(["Command (stdio)", "URL (HTTP)"])
        v.addWidget(kind)
        target_lbl = label("Command (e.g. npx -y @modelcontextprotocol/server-github)")
        v.addWidget(target_lbl)
        target_ed = QLineEdit()
        target_ed.setPlaceholderText("npx -y @modelcontextprotocol/server-...")
        v.addWidget(target_ed)
        extra_lbl = label("Environment variables (optional, one KEY=VALUE per line)")
        v.addWidget(extra_lbl)
        extra_ed = QPlainTextEdit()
        extra_ed.setFixedHeight(80)
        v.addWidget(extra_ed)

        def on_kind(idx: int) -> None:
            if idx == 0:
                target_lbl.setText("Command (e.g. npx -y @modelcontextprotocol/server-github)")
                target_ed.setPlaceholderText("npx -y @modelcontextprotocol/server-...")
                extra_lbl.setText("Environment variables (optional, one KEY=VALUE per line)")
            else:
                target_lbl.setText("Server URL")
                target_ed.setPlaceholderText("https://example.com/mcp")
                extra_lbl.setText("HTTP headers (optional, one Header: Value per line)")

        kind.currentIndexChanged.connect(on_kind)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(dlg.reject)
        save = QPushButton("Add && test")
        save.setObjectName("primary")
        save.clicked.connect(dlg.accept)
        row.addWidget(cancel)
        row.addWidget(save)
        v.addLayout(row)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        name = name_ed.text().strip()
        target = target_ed.text().strip()
        if not name or not target:
            return
        if kind.currentIndex() == 0:
            cmd, args = mcp_client.parse_command_line(target)
            env = {}
            for ln in extra_ed.toPlainText().splitlines():
                if "=" in ln:
                    k, val = ln.split("=", 1)
                    env[k.strip()] = val.strip()
            entry = mcp_client.manager.add_server({"name": name, "transport": "stdio", "command": cmd, "args": args, "env": env})
        else:
            headers = {}
            for ln in extra_ed.toPlainText().splitlines():
                if ":" in ln:
                    k, val = ln.split(":", 1)
                    headers[k.strip()] = val.strip()
            entry = mcp_client.manager.add_server({"name": name, "transport": "http", "url": target, "headers": headers})
        self._fill_tools()
        self._refresh_mcp(entry["id"])

    def _import_mcp_dialog(self) -> None:
        dlg = Sheet(self)
        dlg.setWindowTitle("Import MCP JSON")
        dlg.setMinimumWidth(480)
        v = QVBoxLayout(dlg)
        v.setSpacing(10)
        v.addWidget(label("Paste standard mcpServers JSON (the format other AI apps use):"))
        ed = QPlainTextEdit()
        ed.setPlaceholderText('{\n  "mcpServers": {\n    "github": { "command": "npx", "args": ["-y", "@modelcontextprotocol/server-github"] }\n  }\n}')
        ed.setMinimumHeight(180)
        v.addWidget(ed)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(dlg.reject)
        imp = QPushButton("Import")
        imp.setObjectName("primary")
        imp.clicked.connect(dlg.accept)
        row.addWidget(cancel)
        row.addWidget(imp)
        v.addLayout(row)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            added = mcp_client.manager.import_json(ed.toPlainText())
            self._fill_tools()
            for entry in added:
                self._refresh_mcp(entry["id"])
        except Exception as e:
            Box.warning(self, "Import failed", f"Could not parse MCP JSON: {e}")

    # ------------------------------------------------------------------ activity
    def _activity_header_buttons(self) -> list[QPushButton]:
        undo = QPushButton("Undo a file change")
        undo.clicked.connect(self._file_history)
        clear = QPushButton("Clear")
        clear.clicked.connect(self._clear_activity)
        return [undo, clear]

    def _clear_activity(self) -> None:
        if not Box.question(self, "Activity", "Delete the activity list and what Pronto learned from past jobs? Undo keeps working. This can't be undone.", yes="Delete", gone=True):
            return
        activity().clear()
        past_jobs().clear()
        cut_off.jobs().clear()
        self._fill_activity()

    def _fill_activity(self) -> None:
        clear_layout(self.activity_body)
        self.activity_body.addWidget(group_label("Right now"))
        card, content = make_card()
        card_row(content, "Checking the models and the graphics card\u2026", glyph="memory")
        self.activity_body.addWidget(card)
        self._now_box = content
        threading.Thread(target=lambda: self.activity_now.emit(activity_module.now()), daemon=True).start()

        turns = activity().recent(40)
        jobs, lessons = past_jobs().count()
        sent = activity().sent_recently(12)
        if sent or cloud_brain.active():
            self.activity_body.addWidget(group_label("Sent to a cloud model"))
            card, content = make_card()
            if not sent:
                card_row(content, "Nothing yet", sub="Each request to the cloud model shows up here with its size and what kind of content it held, never the text.")
            for one in sent:
                card_row(content, f"{one['characters']:,} characters to {one['provider']}", sub=f"{time.strftime('%b %d, %H:%M', time.localtime(one['at']))} \u00b7 {one['model']} \u00b7 {one['kinds']}")
            self.activity_body.addWidget(card)
        self.activity_body.addWidget(group_label("Latest requests"))
        card, content = make_card()
        if not turns:
            card_row(content, "Nothing yet", sub="Each request shows up here with its steps, speed and file changes. The list stays on this PC.")
        for t in turns:
            more = QPushButton("Details")
            more.clicked.connect(lambda _c=False, turn=t: self._activity_details(turn))
            tools = sum(s["kind"] == "tool" for s in t["steps"])
            facts = [time.strftime("%b %d, %H:%M", time.localtime(t["began"])), t["chat"], t["outcome"], f"{t['ended'] - t['began']:.1f} s",
                     f"{tools} tool call{'s' if tools != 1 else ''}" if tools else "", f"{t['speed']:.0f} tokens/s" if t["speed"] else ""]
            card_row(content, " ".join(t["request"].split())[:140] or "(no text)", more, sub=" \u00b7 ".join(f for f in facts if f))
        self.activity_body.addWidget(card)
        if jobs:
            self.activity_body.addWidget(label(f"Pronto remembers {jobs:,} finished job{'s' if jobs != 1 else ''} and {lessons:,} with a lesson from a step that failed.", "caption", wrap=True))

    def _show_activity_now(self, now: dict) -> None:
        if self.pages.currentWidget() is not self.activity_page:
            return
        clear_layout(self._now_box)
        if now["vram_total"]:
            card_row(self._now_box, f"Graphics memory: {now['vram_used'] / 1024:.1f} of {now['vram_total'] / 1024:.1f} GB in use", glyph="memory",
                     sub=f"Graphics card at {now['temp']} \u00b0C")
        else:
            card_row(self._now_box, "No NVIDIA graphics card found", sub="Memory use is only shown for NVIDIA cards.", glyph="memory")
        if now["models"] is None:
            card_row(self._now_box, "Ollama isn't answering", glyph="robot")
        elif not now["models"]:
            card_row(self._now_box, "No model is loaded", sub="It loads with your next message.", glyph="robot")
        for m in now["models"] or []:
            card_row(self._now_box, m["name"], glyph="robot", sub=f"{m['gb']:.1f} GB loaded, {m['gpu']:.0%} on the graphics card")

    def _activity_details(self, turn: dict) -> None:
        from openpronto.safety.safety_gate import gate

        esc, out = html.escape, []
        pre = "white-space:pre-wrap; font-family:'Cascadia Code','Consolas'; font-size:9pt; margin:2px 0 10px 0"
        names = {"thought": "Thought", "tool": "Tool", "check": "Pronto's check", "answer": "Answer"}
        cached = f" ({turn['tokens_cached'] / turn['tokens_in']:.0%} from cache)" if turn["tokens_cached"] and turn["tokens_in"] else ""
        out.append(f"<h3>{esc(turn['request'])}</h3><p>{esc(turn['model'])}, {turn['tokens_in']:,} tokens read{cached}, {turn['tokens_out']:,} written"
                   + (f" at {turn['speed']:.0f} per second" if turn["speed"] else "") + f", {turn['ended'] - turn['began']:.1f} s in all.</p>")
        for s in turn["steps"]:
            took = f" ({s['ms'] / 1000:.1f} s)" if s["ms"] >= 50 else ""
            bad = "" if s["ok"] else " <span style='color:" + look.MARKS["BAD"] + "'>did not work</span>"
            out.append(f"<p style='margin:10px 0 0 0'><b>{names.get(s['kind'], s['kind'])}</b>{took}{bad}</p>")
            if s["kind"] == "tool":
                out.append(f"<div>{esc(s['text'])}</div>")
                out.append(f'<div style="{pre}">{esc(s["detail"])}</div>')
            else:
                out.append(f"<div style='white-space:pre-wrap; margin-bottom:10px'>{esc(s['text'])}</div>" + (f'<div style="{pre}">{esc(s["detail"])}</div>' if s["detail"] else ""))
        changes = gate.undo_mgr.changes_of(turn["id"])
        if changes:
            out.append("<h3>File changes</h3>")
        for c in changes:
            verb = {"move_path": "Moved", "copy_path": "Copied to", "delete_path": "Deleted", "write_file": "Wrote", "append_text": "Added to", "edit_file": "Edited", "set_value": "Edited"}.get(c["action"], c["action"])
            out.append(f"<p style='margin:10px 0 0 0'><b>{verb}</b> {esc(c['path'])}" + (f" to {esc(c['dest_path'])}" if c["dest_path"] else "") + (" <i>(undone)</i>" if c["undone"] else "") + "</p>")
            if c["diff"]:
                rows = []
                for line in c["diff"].splitlines()[:1500]:
                    rows.append(_diff_line(esc(line)))
                out.append(f'<div style="{pre}">' + "<br>".join(rows) + "</div>")
        dlg = Sheet(self)
        dlg.setWindowTitle("What Pronto did")
        dlg.resize(820, 680)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(12)
        view = QTextBrowser()
        view.setOpenLinks(False)
        view.setHtml("".join(out))
        lay.addWidget(view)
        close = QPushButton("Close")
        close.clicked.connect(dlg.accept)
        row = QHBoxLayout()
        open_changes = [c for c in changes if not c["undone"]]
        if open_changes:
            back = QPushButton(f"Undo {len(open_changes)} change{'s' if len(open_changes) != 1 else ''}")

            def undo_all() -> None:
                done, left = gate.undo_mgr.undo_turn(turn["id"])
                Box.information(dlg, "Undo", f"{done} of {len(open_changes)} changes undone." + ("\n\n" + "\n".join(left) if left else ""))
                dlg.accept()

            back.clicked.connect(undo_all)
            row.addWidget(back)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        dlg.exec()

    def _fill_pages(self) -> None:
        clear_layout(self.pages_body)
        PAGES_DIR.mkdir(parents=True, exist_ok=True)
        files = sorted((p for p in PAGES_DIR.glob("*") if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)
        card, cv = make_card()
        if not files:
            card_row(cv, "No pages yet", sub="Pages your agents write, and ones you create, appear here.")
        for p in files:
            open_btn = QPushButton("Open")
            open_btn.clicked.connect(lambda _c=False, path=p: webbrowser.open(path.as_uri()))
            when = time.strftime("%b %d, %I:%M %p", time.localtime(p.stat().st_mtime))
            card_row(cv, p.name, open_btn, sub=when, glyph="pages")
        self.pages_body.addWidget(card)

    def _create_page(self) -> None:
        name, ok = Ask.getText(self, "New page", "File name")
        if not ok or not name.strip():
            return
        fname = name.strip() if name.strip().endswith((".html", ".md")) else f"{name.strip()}.html"
        target = PAGES_DIR / fname
        PAGES_DIR.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            target.write_text(
                "<!doctype html><html><body style='font-family:Segoe UI;background:#0a0a0a;color:#f5f5f5;padding:24px'>"
                f"<h1>{html.escape(fname)}</h1></body></html>",
                encoding="utf-8",
            )
        self._fill_pages()

    # ------------------------------------------------------------------ health
    def _check_ollama(self) -> None:
        threading.Thread(target=lambda: self.ollama_state.emit(ollama_online()), daemon=True).start()

    def _on_ollama_state(self, online: bool) -> None:
        self.ollama_ok = online
        self._refresh_footer()
        if self.pages.currentWidget() is self.chat_page:
            self._update_header()

    def closeEvent(self, e) -> None:
        if self._bench:
            self._bench.kill()       # a test of this PC doesn't go on without its window
        self._screen_timer.stop()
        self._save_all()
        super().closeEvent(e)
