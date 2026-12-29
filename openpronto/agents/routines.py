"""Routines: proactive, scheduled work for the agent team.

* brief  - runs on schedule and always reports (e.g. the morning brief from Gmail + Calendar + weather).
* watch  - checks something on schedule and alerts only when its condition is met with new information
           (price drops, a page changed, a meeting starts soon). Every check is logged to a tracker file.
* task   - any job on a schedule; reports its result.

A routine can also wait for a file instead of a time: "when a PDF is added to my Downloads" or "when C:\\logs\\app.log changes".
Those run with Pronto's own file tools, and every change they want to make still asks for approval.

Scheduled jobs run quietly (invisible browser, no pop-ups) and leave one job slot free for the user.
Alerts are spoken when the user is around and it isn't quiet hours; otherwise they're shown in the tray
and Pronto mentions them the next time the user talks to it. Stored in data/routines.json.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta

from openpronto.safety import file_guard
from openpronto.config import DATA_DIR
from openpronto.core import bus
from openpronto.system.platform_utils import PATH_START

log = logging.getLogger("jarvis.routines")

STORE = DATA_DIR / "routines.json"
QUIET_HOURS = (22, 7)        # no spoken alerts from 22:00 to 07:00 (tray only)
CHECK_EVERY_S = 20
DAY_NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

# Paused: they need the optional browser module and a Google sign-in. Switched on, the second one told every new user
# twice an hour that it had failed.
DEFAULTS = [
    {
        "name": "Morning brief", "kind": "brief", "schedule": "weekdays at 8:30", "enabled": False,
        "goal": "Morning brief: (1) read my Gmail inbox and open the important unread emails from the last day; "
                "(2) list today's events on my Google Calendar with their times; (3) get today's weather forecast "
                "where I am. Report today's schedule, the emails that need my attention (most urgent first, one line "
                "each, with what I should do) and the weather.",
    },
    {
        "name": "Meeting heads-up", "kind": "watch", "schedule": "every 30 minutes on weekdays from 8am to 6pm", "enabled": False,
        "goal": "Open my Google Calendar agenda (https://calendar.google.com/calendar/r/agenda) and find events that "
                "start within the next 45 minutes from now. Result: each such event's title, start time and "
                "location/meeting link, or exactly 'none'.",
        "alert_if": "an event starts within the next 45 minutes that wasn't already reported in the previous check",
    },
]

JUDGE_PROMPT = """You watch something for the user. Does this check result meet the alert condition?
Alert condition: {cond}
Check result ({now}): {new}
Reply as JSON:
- check: test the condition against the result in one short sentence, with the actual numbers/items (e.g. "1404 < 5000, so it is met").
- condition_met: true/false.
- message: one short spoken sentence for the user (max 30 words) about it."""

JUDGE_SCHEMA = {
    "type": "object",
    "properties": {"check": {"type": "string"}, "condition_met": {"type": "boolean"}, "message": {"type": "string"}},
    "required": ["check", "condition_met", "message"],
}

SAME_PROMPT = """Two checks of the same watch both triggered an alert. The user was already told about the first one.
Alert condition: {cond}
First ({prev_t}): {prev}
Now ({now}): {new}
Is "Now" about a DIFFERENT item/event/email than "First"? Updated numbers or a countdown for the same item is NOT different.
Reply as JSON: reason (one sentence), different true/false."""

SAME_SCHEMA = {
    "type": "object",
    "properties": {"reason": {"type": "string"}, "different": {"type": "boolean"}},
    "required": ["reason", "different"],
}


# ------------------------------------------------------------------ schedules
_TIME = r"(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?|noon|midnight"


def _hm(m: re.Match) -> tuple[int, int]:
    s = m.group(0).lower()
    if s == "noon":
        return 12, 0
    if s == "midnight":
        return 0, 0
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").replace(".", "")
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    return h % 24, mi % 60


_ON_FILE = re.compile(r"\b(?:when(?:ever)?|as soon as|(?:each|every) time)\b|^\s*(?:if|once)\b", re.I)
# A time in the text wins: "every 30 minutes, check my Downloads when ..." is a schedule.
_TIMED = re.compile(r"\bevery (?!time\b)|\b(?:daily|hourly|weekly|weekdays?|weekends?)\b|\bonce (?:an?|per|in)\b|\bin \d+ ?(?:m|h)|\bat (?:\d|noon|midnight)", re.I)
_FILE_NEWS = re.compile(r"\b(?:add|appear|arriv|chang|cop(?:y|ie)|creat|download|edit|land|modif|mov|sav|show(?:s|ed)? up|updat)\w*", re.I)
_PATH = re.compile(PATH_START + r"[^\"<>|*?\n]*")
_FILE_KINDS = {"pdf": ["pdf"], "word": ["docx", "doc"], "excel": ["xlsx", "xls", "csv"], "spreadsheet": ["xlsx", "xls", "csv"], "csv": ["csv"], "text": ["txt", "md"],
               "image": ["png", "jpg", "jpeg", "webp", "gif", "heic"], "photo": ["png", "jpg", "jpeg", "webp", "heic"], "picture": ["png", "jpg", "jpeg", "webp", "gif", "heic"],
               "screenshot": ["png", "jpg", "jpeg"], "video": ["mp4", "mkv", "mov", "webm", "avi"], "zip": ["zip"], "log": ["log", "txt"], "invoice": ["pdf"]}
_UNFINISHED = (".crdownload", ".part", ".partial", ".tmp", ".download", ".opdownload")
MOST_WATCHED = 5000             # files in one watched folder


def _waits_for_file(text: str) -> bool:
    words = re.sub(PATH_START + r"\S*", " ", text or "")
    return bool(_ON_FILE.search(words)) and not _TIMED.search(words)


def parse_file_trigger(text: str) -> dict | None:
    """'when a pdf is added to my Downloads' -> {"folder", "types", "on"}; None when it is not about a folder on this PC."""
    if not _waits_for_file(text):
        return None
    from pathlib import Path

    from openpronto.tools import pc_tools

    place, raw = _PATH.search(text), "\0"
    if place:
        # Where the path ends and the sentence goes on can't be seen, so take the longest part that exists.
        raw = place.group(0).rstrip(" .,;'")
        while " " in raw and not Path(raw).expanduser().exists():
            raw = raw.rpartition(" ")[0].rstrip(" .,;'")
        if re.match(r"\s+[A-Z0-9]", place.group(0)[len(raw):]):         # "D:\Scans 2025" is not there, and D:\Scans is another folder
            return None
        where = Path(raw).expanduser()
    else:
        known = pc_tools.known_dirs(text) or [Path.home() / n.capitalize() for n in ("downloads", "desktop", "documents", "pictures")
                                              if re.search(rf"\b{n}\b", text, re.I) and (Path.home() / n.capitalize()).is_dir()]
        if not known:
            return None
        where = known[0]
    rest = text.replace(raw, " ").lower()
    changed = bool(re.search(r"\b(?:chang|updat|grow|modif|edit|written)\w*", rest))
    if where.is_file():
        return {"folder": str(where.parent), "file": where.name, "on": "changed"}
    if not where.is_dir():
        return None
    types = [e for word, kinds in _FILE_KINDS.items() if re.search(rf"\b{word}s?\b", rest) for e in kinds]
    types += re.findall(r"(?<![\w])\*?\.([a-z0-9]{1,5})\b", rest)
    return {"folder": str(where), "types": sorted(set(types)), "on": "changed" if changed else "added"}


def look_at(spec: dict) -> dict[str, tuple[int, int]] | None:
    """{name: (size, modified)} of the files a routine watches; None when the folder can't be read, such as an unplugged drive."""
    import os

    out = {}
    try:
        with os.scandir(spec["folder"]) as entries:
            for e in entries:
                low = e.name.lower()
                if low.endswith(_UNFINISHED) or low.startswith(("~$", ".")) or (spec.get("file") and low != spec["file"].lower()):
                    continue
                if spec.get("types") and low.rpartition(".")[2] not in spec["types"]:
                    continue
                if e.is_file(follow_symlinks=False):
                    st = e.stat(follow_symlinks=False)
                    out[e.name] = (st.st_size, st.st_mtime_ns)
                    if len(out) >= MOST_WATCHED:
                        break
    except OSError:
        return None
    return out


def parse_schedule(text: str, now: datetime | None = None) -> dict | None:
    """'every 30 minutes on weekdays from 8am to 6pm', 'daily at 8:30', 'mon,thu at 18:00', 'in 20 minutes',
    or a file to wait for: 'when a pdf is added to my Downloads'."""
    if _waits_for_file(text) and (_PATH.search(text) or _FILE_NEWS.search(text) or parse_file_trigger(text)):
        return parse_file_trigger(text)         # None when that folder isn't there: digits in its name are no time of day
    t = re.sub(PATH_START + r"\S*", " ", (text or "").lower()).strip()
    now = now or datetime.now()
    m = re.search(r"\bin (\d+)\s*(minutes?|mins?|hours?|hrs?)\b", t)
    if m:
        n = int(m.group(1)) * (60 if m.group(2).startswith("h") else 1)
        return {"once": (now + timedelta(minutes=n)).timestamp()}
    days = set(range(7))
    if re.search(r"\bweekdays?\b|\bwork ?days?\b", t):
        days = set(range(5))
    elif re.search(r"\bweekends?\b", t):
        days = {5, 6}
    else:
        named = {i for i, d in enumerate(DAY_NAMES) if re.search(rf"\b{d}(day|s|nesday|urday|sday|rsday)?s?\b", t)}
        days = named or days
    spec: dict = {"days": sorted(days)}
    m = re.search(r"\b(from|between)\s+(.+?)\s+(to|and|until)\s+(.+?)(\s|$)", t)
    if m:
        a, b = re.match(_TIME, m.group(2)), re.match(_TIME, m.group(4))
        if a and b:
            spec["window"] = [_hm(a), _hm(b)]
        t = t[: m.start()] + t[m.end():]
    m = re.search(r"\bevery\s+(\d+)?\s*(minutes?|mins?|hours?|hrs?)\b", t) or re.search(r"\b(hourly)\b", t)
    if m:
        if m.group(1) == "hourly":
            spec["every"] = 60
        else:
            n = int(m.group(1) or 1)
            spec["every"] = max(5, n * (60 if m.group(2).startswith("h") else 1))  # never more often than 5 min
        return spec
    times = [_hm(x) for x in re.finditer(_TIME, re.sub(r"\b(mon|tue|wed|thu|fri|sat|sun)\w*", " ", t)) if x.group(0).strip()]
    if not times:
        if "morning" in t:
            times = [(8, 0)]
        elif "evening" in t:
            times = [(18, 0)]
        elif "night" in t:
            times = [(21, 0)]
        else:
            return None
    spec["times"] = sorted(set(times))
    return spec


def next_run(spec: dict, after: datetime) -> float | None:
    """When a parsed schedule is due next after ``after``, or None when it never is."""
    if "folder" in spec:            # it has no time; the scheduler looks at the folder
        return None
    if "once" in spec:
        return spec["once"] if spec["once"] > after.timestamp() else None
    days = set(spec.get("days") or range(7))
    if "every" in spec:
        cand = after + timedelta(minutes=spec["every"])
        win = spec.get("window")
        for _ in range(8 * 24 * 60 // max(spec["every"], 5) + 2):
            ok_day = cand.weekday() in days
            if win:
                start = cand.replace(hour=win[0][0], minute=win[0][1], second=0, microsecond=0)
                end = cand.replace(hour=win[1][0], minute=win[1][1], second=0, microsecond=0)
                if ok_day and start <= cand <= end:
                    return cand.timestamp()
                if ok_day and cand < start:
                    return start.timestamp()
                cand = (cand + timedelta(days=1)).replace(hour=win[0][0], minute=win[0][1], second=0, microsecond=0)
                if cand.weekday() in days:
                    return cand.timestamp()
                continue
            if ok_day:
                return cand.timestamp()
            cand = (cand + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        return None
    for d in range(0, 8):
        day = after + timedelta(days=d)
        if day.weekday() not in days:
            continue
        for h, m in spec.get("times") or []:
            cand = day.replace(hour=h, minute=m, second=0, microsecond=0)
            if cand > after:
                return cand.timestamp()
    return None


def describe(spec: dict) -> str:
    if "folder" in spec:
        what = spec.get("file") or (" or ".join("." + t for t in spec["types"]) + " file" if spec.get("types") else "file")
        return f"when {what} in {spec['folder']} changes" if spec["on"] == "changed" else f"when a new {what} is in {spec['folder']}"
    if "once" in spec:
        return "once at " + datetime.fromtimestamp(spec["once"]).strftime("%a %H:%M")
    days = spec.get("days") or list(range(7))
    d = ("every day" if len(days) == 7 else "weekdays" if days == [0, 1, 2, 3, 4] else "weekends" if days == [5, 6]
         else ",".join(DAY_NAMES[i] for i in days))
    if "every" in spec:
        e = spec["every"]
        s = f"every {e // 60} h" if e % 60 == 0 else f"every {e} min"
        if spec.get("window"):
            (a, b), (c, e2) = spec["window"]
            s += f" {a:02d}:{b:02d}-{c:02d}:{e2:02d}"
        return f"{s}, {d}"
    return f"{d} at " + ", ".join(f"{h:02d}:{m:02d}" for h, m in spec["times"])


# ------------------------------------------------------------------ store
@dataclass
class Routine:
    """One saved routine and the state of its last run."""
    name: str
    goal: str
    schedule: str
    kind: str = "brief"             # brief | watch | task
    alert_if: str = ""
    enabled: bool = True
    spec: dict = field(default_factory=dict)
    next_run: float = 0.0
    last_run: float = 0.0
    last_status: str = ""
    last_result: str = ""
    last_alert: str = ""
    login_nag_day: str = ""
    runs: int = 0
    bot_id: str = ""  # empty means the original shared agent team

    @property
    def id(self) -> str:
        return re.sub(r"[^a-z0-9]+", "-", self.name.lower()).strip("-")

    def line(self) -> str:
        state = "on" if self.enabled else "paused"
        nxt = datetime.fromtimestamp(self.next_run).strftime("%a %H:%M") if self.enabled and self.next_run else "-"
        last = f", last {self.last_status} {datetime.fromtimestamp(self.last_run):%a %H:%M}" if self.last_run else ""
        return f"{self.name} ({self.kind}, {describe(self.spec)}, {state}, next {nxt}{last})"


class Scheduler:
    """Starts routines when they are due and delivers their results."""

    def __init__(self, swarm, client, notify) -> None:
        """notify(title, text, speak: bool) delivers an alert (see Jarvis.alert)."""
        self.swarm, self.client, self.notify = swarm, client, notify
        self.routines: dict[str, Routine] = {}
        self.running: dict[str, int] = {}   # routine id -> job id (-1 for a bot turn)
        self.bot_runner = None  # async callback installed by the workspace
        self._files: dict[str, dict] = {}       # routine id -> what its folder looked like ("before"), and the files that are "waiting"
        self._load()
        swarm.on_routine_finished = self._finished

    # ---------------------------------------------------------- persistence
    def _load(self) -> None:
        raw = []
        try:
            raw = json.loads(STORE.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raw = DEFAULTS
        except Exception as e:
            log.warning("routines.json unreadable (%s); starting fresh", e)
        for r in raw:
            try:
                rt = Routine(**{k: v for k, v in r.items() if k in Routine.__dataclass_fields__})
            except TypeError:
                continue
            rt.spec = rt.spec or parse_schedule(rt.schedule) or {}
            if rt.spec and (not rt.next_run or rt.next_run < time.time() - 3600):
                rt.next_run = next_run(rt.spec, datetime.now()) or 0.0
            self.routines[rt.id] = rt
        try:                        # kept on disk, so files that came while Pronto was closed still count
            kept = json.loads(self._files_store().read_text(encoding="utf-8"))
            self._files = {i: {k: {n: tuple(s) if s else None for n, s in f[k].items()} for k in ("before", "waiting")} for i, f in kept.items() if i in self.routines}
        except FileNotFoundError:
            pass
        except Exception as e:
            log.warning("the list of watched files is unreadable (%s); starting fresh", e)
        self._save()

    @staticmethod
    def _files_store():
        return STORE.with_name("routine_files.json")

    def _save_files(self) -> None:
        try:
            self._files_store().write_text(json.dumps(self._files), encoding="utf-8")
        except (OSError, ValueError) as e:
            log.warning("watched files not saved: %s", e)

    def _watch_from_now(self, r: Routine) -> None:
        """What is in the folder now is not news."""
        self._files.pop(r.id, None)
        now = look_at(r.spec) if "folder" in r.spec else None
        if now is not None:
            self._files[r.id] = {"before": now, "waiting": {}}
        self._save_files()

    def _save(self) -> None:
        try:
            STORE.write_text(json.dumps([asdict(r) for r in self.routines.values()], indent=1), encoding="utf-8")
        except Exception as e:
            log.warning("routines not saved: %s", e)
        bus.emit("routines", [{"id": r.id, "name": r.name, "line": r.line(), "schedule": r.schedule, "bot_id": r.bot_id, "last_status": r.last_status, "enabled": r.enabled} for r in self.routines.values()])

    def find(self, name: str) -> Routine | None:
        if not name:
            return None
        key = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        if key in self.routines:
            return self.routines[key]
        words = set(re.findall(r"[a-z0-9]{3,}", name.lower())) - {"routine", "the", "check", "job"}
        scored = [(len(words & set(re.findall(r"[a-z0-9]{3,}", r.name.lower() + " " + r.goal.lower()))), r)
                  for r in self.routines.values()]
        best = max(scored, key=lambda s: s[0], default=(0, None))
        return best[1] if best[0] else None

    # ---------------------------------------------------------- public API (event-loop side)
    def list_text(self) -> str:
        if not self.routines:
            return "No routines yet."
        return "Routines: " + " | ".join(r.line() for r in self.routines.values())

    def create(self, name: str, goal: str, schedule: str, kind: str = "brief", alert_if: str = "", bot_id: str = "") -> str:
        spec = parse_schedule(schedule)
        if not spec:
            return (f"I couldn't understand the schedule {schedule!r}. Use forms like 'every 30 minutes', "
                    "'daily at 8:30', 'weekdays at 9am', 'mon,thu at 18:00', 'every 2 hours from 9am to 5pm', 'in 20 minutes', "
                    "or a file to wait for in a folder that exists, like 'when a pdf is added to my Downloads'.")
        if not name or not goal:
            return "A routine needs a name and a goal."
        kind = kind if kind in ("brief", "watch", "task") else "brief"
        if kind == "watch" and not alert_if:
            alert_if = "something meaningful changed since the previous check"
        r = Routine(name=name.strip()[:60], goal=goal.strip(), schedule=schedule, kind=kind, alert_if=alert_if.strip(), spec=spec)
        r.bot_id = bot_id.strip()
        if r.id in self.routines:
            return f"A routine called {r.name} already exists. Choose another name."
        r.next_run = next_run(spec, datetime.now()) or 0.0
        self.routines[r.id] = r
        self._watch_from_now(r)
        self._save()
        log.info("routine created: %s", r.line())
        return f"Routine saved: {r.line()}.{file_guard.watch(spec['folder']) if 'folder' in spec else ''}"

    def update(self, name: str, goal: str = "", schedule: str = "", kind: str = "", alert_if: str = "") -> str:
        r = self.find(name)
        if not r:
            return f"No routine called {name!r}. {self.list_text()}"
        if schedule:
            spec = parse_schedule(schedule)
            if not spec:
                return f"I couldn't understand the schedule {schedule!r}."
            r.schedule, r.spec = schedule, spec
            r.next_run = next_run(spec, datetime.now()) or 0.0
            self._watch_from_now(r)
        r.goal = goal or r.goal
        r.kind = kind if kind in ("brief", "watch", "task") else r.kind
        r.alert_if = alert_if or r.alert_if
        self._save()
        return f"Updated: {r.line()}.{file_guard.watch(r.spec['folder']) if schedule and 'folder' in r.spec else ''}"

    def delete(self, name: str) -> str:
        r = self.find(name)
        if not r:
            return f"No routine called {name!r}."
        self.routines.pop(r.id, None)
        self._files.pop(r.id, None)
        self._save_files()
        self._save()
        return f"Deleted the routine {r.name}."

    def set_enabled(self, name: str, on: bool) -> str:
        r = self.find(name)
        if not r:
            return f"No routine called {name!r}."
        r.enabled = on
        if on:
            self._watch_from_now(r)
            r.next_run = next_run(r.spec, datetime.now()) or 0.0
        self._save()
        return f"{'Resumed' if on else 'Paused'}: {r.line()}."

    def run_now(self, name: str) -> str:
        r = self.find(name)
        if not r:
            return f"No routine called {name!r}."
        return self._launch(r, manual=True)

    # ---------------------------------------------------------- loop
    async def loop(self) -> None:
        await asyncio.sleep(30)  # let Pronto finish booting
        while True:
            try:
                self._tick()
                await self._look_at_folders()
            except Exception:
                log.exception("scheduler tick failed")
            await asyncio.sleep(CHECK_EVERY_S)

    def _tick(self) -> None:
        now = time.time()
        for r in list(self.routines.values()):
            if not r.enabled or not r.next_run or r.next_run > now or r.id in self.running:
                continue
            from openpronto.agents.swarm import MAX_JOBS

            if len(self.swarm.jobs) >= MAX_JOBS - 1:  # always leave the user a free job slot
                r.next_run = now + 120
                log.info("routine %s deferred 2 min: the agents are busy", r.name)
                continue
            self._launch(r)

    async def _look_at_folders(self) -> None:
        for r in list(self.routines.values()):
            if not r.enabled or "folder" not in r.spec:
                continue
            now = await asyncio.to_thread(look_at, r.spec)
            if now is None or self.routines.get(r.id) is not r:
                continue
            was = json.dumps(self._files.get(r.id))
            ready = self._news(r, now)
            # A log that is written to all the time must not keep Pronto busy: the same floor as for schedules.
            pause = 300 if r.spec["on"] == "changed" else 60
            if ready and self.bot_runner is not None and r.id not in self.running and time.time() - r.last_run >= pause:
                self._launch(r, files=ready)
                for name in ready:                  # the rest waits for the next look
                    self._files[r.id]["waiting"].pop(name, None)
            if json.dumps(self._files[r.id]) != was:
                self._save_files()

    def _news(self, r: Routine, now: dict[str, tuple[int, int]]) -> list[str]:
        """The new or changed files that are finished: the same size in two looks, so a download is not read half way."""
        seen = self._files.setdefault(r.id, {"before": now, "waiting": {}})
        for name, st in now.items():
            old = seen["before"].get(name)
            if old is None or (r.spec["on"] == "changed" and old != st):
                seen["waiting"].setdefault(name, None)
        seen["before"] = now
        ready = []
        for name, last in list(seen["waiting"].items()):
            if name not in now:
                del seen["waiting"][name]
            elif now[name][0] and (last == now[name] or (last and r.spec["on"] == "changed")):
                ready.append(name)
            else:
                seen["waiting"][name] = now[name]
        return sorted(ready)[:20]

    def _launch(self, r: Routine, manual: bool = False, files: list[str] | None = None) -> str:
        """Start a routine with its bot or with the agent team. Returns a sentence for the user."""
        if r.id in self.running:
            return f"{r.name} is already running."
        if "folder" in r.spec:
            if self.bot_runner is None:
                return f"Couldn't start {r.name}: open the Pronto workspace first."
            self.running[r.id] = -1
            r.last_run = time.time()
            r.runs += 1
            self._save()
            asyncio.create_task(self._run_bot(r, manual, files or []))
            return f"{r.name} started. The result will appear in the chat."
        if r.bot_id:
            if self.bot_runner is None:
                r.last_status = "waiting for workspace"
                r.next_run = time.time() + 120
                self._save()
                return f"Couldn't start {r.name}: open the Pronto workspace first."
            self.running[r.id] = -1
            r.last_run = time.time()
            r.runs += 1
            nxt = next_run(r.spec, datetime.now())
            r.enabled = bool(nxt)
            r.next_run = nxt or 0.0
            self._save()
            asyncio.create_task(self._run_bot(r, manual))
            return f"{r.name} started as a bot turn. The result will appear in its chat."
        goal = r.goal
        if r.kind == "watch" and r.last_result:
            goal += f"\n(Previous check result, for comparison: {r.last_result[:400]})"
        res = self.swarm.start(goal, origin={"routine": r.id, "name": r.name, "manual": manual})
        m = re.match(r"Job (\d+) started", res)
        if not m:
            r.next_run = time.time() + 120
            return f"Couldn't start {r.name} now: {res}"
        self.running[r.id] = int(m.group(1))
        r.last_run = time.time()
        r.runs += 1
        nxt = next_run(r.spec, datetime.now())
        if nxt is None:  # one-off
            r.enabled = False
        r.next_run = nxt or 0.0
        self._save()
        log.info("routine %s started (job %s)%s", r.name, m.group(1), " by request" if manual else "")
        return f"Running {r.name} now in the background; I'll report when it's done."

    async def _run_bot(self, r: Routine, manual: bool, files: list[str] | None = None) -> None:
        prev, prev_t = r.last_result, r.last_run
        try:
            if "folder" in r.spec:
                from pathlib import Path

                result = await self.bot_runner(r.bot_id, r.name, r.goal, [str(Path(r.spec["folder"]) / f) for f in files or []] or [r.spec["folder"]])
            else:
                result = await self.bot_runner(r.bot_id, r.name, r.goal)
            r.last_status = result.get("status", "failed")
            if files and r.last_status == "busy":
                if r.id in self._files:             # tried again in a minute
                    for name in files:
                        self._files[r.id]["waiting"].setdefault(name, None)
                    self._save_files()
                r.last_status = "waiting: the bot is busy"
                return
            r.last_result = result.get("text", "")
            if r.last_status not in {"completed", "desktop job started"}:
                self.notify(r.name, f"Routine did not finish: {r.last_result}", False)
            verdict = None
            if "folder" in r.spec and r.last_status == "completed" and r.kind != "task":
                # A "task" only answers in the chat. The others are there to tell the user something.
                if r.kind == "watch" and r.alert_if:
                    verdict = await self._judge(r, prev, prev_t, r.last_result)
                if verdict is None or verdict.get("alert"):
                    r.last_alert = (verdict or {}).get("message") or r.last_result
                    self.notify(r.name, r.last_alert, True)
            self._track(r, r.last_result, verdict)
        except Exception as exc:
            r.last_status = "failed"
            r.last_result = str(exc)
            self.notify(r.name, f"Routine did not finish: {exc}", False)
        finally:
            self.running.pop(r.id, None)
            self._save()

    # ---------------------------------------------------------- results
    def _finished(self, job, status: str, summary: str) -> None:
        rid = (job.origin or {}).get("routine")
        r = self.routines.get(rid)
        self.running.pop(rid, None)
        if not r:
            return
        asyncio.get_running_loop().create_task(self._evaluate(r, job, status, summary))

    async def _evaluate(self, r: Routine, job, status: str, summary: str) -> None:
        """Decide whether a finished run is worth an alert, and write it to the tracker."""
        manual = (job.origin or {}).get("manual", False)
        prev, prev_t = r.last_result, r.last_run
        r.last_status = status
        if status == "login":
            today = time.strftime("%Y-%m-%d")
            if r.login_nag_day != today or manual:
                r.login_nag_day = today
                self.notify(r.name, f"I couldn't run {r.name}: it {summary}. Turn on 'Show agent browser' in the tray "
                                    "menu, sign in once, then turn it off again.", True)
            self._save()
            return
        if status == "stopped":
            self._save()
            return
        if r.kind == "watch" and status in ("done", "ask_user"):
            verdict = await self._judge(r, prev, prev_t, summary)
            self._track(r, summary, verdict)
            r.last_result = summary
            if verdict.get("alert"):
                r.last_alert = verdict.get("message") or summary
                self.notify(r.name, r.last_alert, True)
            elif manual:
                self.notify(r.name, f"Nothing new: {summary}", True)
        else:
            r.last_result = summary
            self._track(r, summary, None)
            self.notify(r.name, summary if status != "failed" else f"{r.name} didn't work this time: {summary}", True)
        self._save()

    async def _ask(self, prompt: str, schema: dict) -> dict:
        msg = await self.client.chat([{"role": "user", "content": prompt}],
                                     options={"temperature": 0.0, "num_predict": 150}, fmt=schema)
        return json.loads(msg.get("content") or "{}")

    async def _judge(self, r: Routine, prev: str, prev_t: float, new: str) -> dict:
        now = datetime.now().strftime("%a %H:%M")
        then = datetime.fromtimestamp(prev_t).strftime("%a %H:%M") if prev_t else "-"
        try:
            v = await self._ask(JUDGE_PROMPT.format(cond=r.alert_if, now=now, new=new), JUDGE_SCHEMA)
            v["alert"] = bool(v.get("condition_met"))
            if v["alert"] and prev:
                old = await self._ask(JUDGE_PROMPT.format(cond=r.alert_if, now=then, new=prev), JUDGE_SCHEMA)
                if old.get("condition_met"):  # the user already heard about it unless this is a different thing
                    same = await self._ask(SAME_PROMPT.format(cond=r.alert_if, prev=prev, prev_t=then, new=new, now=now), SAME_SCHEMA)
                    v["alert"] = bool(same.get("different"))
                    v["check"] = f"{v.get('check', '')} / repeat check: {same.get('reason', '')}"
            log.info("routine %s judge: %s -> alert=%s", r.name, v.get("check", "")[:160], v["alert"])
            return v
        except Exception as e:
            log.warning("routine judge failed: %s", e)
            return {"alert": False}

    def _track(self, r: Routine, result: str, verdict: dict | None) -> None:
        from openpronto.agents.swarm import WORKSPACE

        try:
            path = WORKSPACE / ("trackers" if r.kind == "watch" else "briefs") / f"{r.id}.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            new = not path.exists()
            with path.open("a", encoding="utf-8") as f:
                if new:
                    f.write(f"# {r.name}\n\n{r.goal}\n")
                flag = " \u2014 **ALERT:** " + verdict.get("message", "") if verdict and verdict.get("alert") else ""
                f.write(f"\n## {datetime.now():%Y-%m-%d %H:%M}{flag}\n\n{result}\n")
        except Exception as e:
            log.warning("tracker not written: %s", e)


def in_quiet_hours(now: datetime | None = None) -> bool:
    h = (now or datetime.now()).hour
    a, b = QUIET_HOURS
    return h >= a or h < b
