"""Pronto's coding agent: works in one project folder until the project's own checks say it is right.

A local model writes good pieces of code and loses the thread of a long job. So the thread is kept here, in code:

  look     a map of the project, its rules file, how it is tested, and whether the tests pass before anything changes
  plan     at most ``MAX_STEPS`` small steps, each naming its files; a question gets an answer and no changes
  do       one step at a time in a fresh, short conversation: read, edit, run, read the output
  prove    syntax, leftovers such as "rest of the code", and the project's tests, run on a copy without network
  fix      what failed goes back with its output, ``MAX_FIXES`` times at most; the last try starts from a clean conversation
  report   the files that changed and what the checks showed, written by Pronto and not by the model

The user picks the folder, and that is the permission to change files in it. Its file changes can be undone. Nothing outside the
folder can be read or changed, tests that were there before can't be rewritten to make them pass, and a command that can't run
in the sandbox asks first.
"""
from __future__ import annotations

import ast
import json
import logging
import os
import re
import shlex
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from openpronto.safety import file_guard
from openpronto.coder import git_info
from openpronto.safety import net_policy
from openpronto.coder import sandbox

log = logging.getLogger("jarvis.coder")

MAX_STEPS = 6
MAX_ROUNDS = 16             # model replies in one step
MAX_FIXES = 3
MAX_REVIEWS = 2             # looks at the finished work
RUN_SECONDS = 40
BEST_TESTED = "gemma4:12b"   # see "What we measured" in docs/CODER.md
TEST_SECONDS = 180          # for the project's own tests
SKIP = {".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", "env", ".env", "dist", "build", ".next", ".pytest_cache", ".mypy_cache",
        ".ruff_cache", "target", "obj", ".idea", ".vs", ".gradle", "coverage"}
CODE = {".py", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".java", ".kt", ".cs", ".go", ".rs", ".c", ".h", ".cpp", ".hpp", ".rb", ".php", ".swift", ".lua", ".ps1", ".sh", ".bat"}
TEXT = CODE | {".html", ".css", ".scss", ".json", ".toml", ".yaml", ".yml", ".ini", ".cfg", ".md", ".txt", ".sql", ".xml", ".csv", ".vue", ".svelte", ".env", ".example", ""}
RULES = ("PRONTO.md", "BUDDY.md", "AGENTS.md")
_TEST_FILE = re.compile(r"(?:^|[\\/])(?:tests?|__tests__|spec)[\\/]|(?:^|[\\/])test_[^\\/]*\.py$|_test\.(?:py|go)$|\.(?:test|spec)\.[cm]?[jt]sx?$", re.I)
_LEFT_OUT = re.compile(r"(?:#|//|/\*|<!--)\s*(?:\.{3}|\u2026)?\s*(?:rest of (?:the |your )?(?:code|file|function|implementation)|(?:the )?(?:existing|remaining|previous|other) (?:code|functions?|methods?)"
                       r"(?: (?:here|remains?|stays?|unchanged|goes here)){0,2}\s*(?:\.{3}|\u2026|$|\*/|-->)|your code here|implementation goes here|same as before)", re.I | re.M)
_CHANGES = re.compile(r"\b(?:add|build|make|create|write|fix|change|rename|refactor|remove|delete|implement|update|convert|replace|move|improve|optimi[sz]e|port|set ?up|migrate|clean|split|extract|"
                      r"support|handle|turn|let|allow|debug|finish|continue|develop|code|generate|design|style|put|use)\b", re.I)
_CHANGE_TESTS = re.compile(r"\b(?:updat|chang|rewrit|adjust|edit|delet|remov|replac|clean|convert|port)\w*\W+(?:\w+\W+){0,4}(?:tests?|specs?)\b|\brenam|\brefactor|\bsignature", re.I)
_WANTS_PASS = re.compile(r"\b(?:so|until|make|run|pass)\b(?:\W+\w+){0,3}?\W+tests?\b|\btests?\W+(?:to\W+)?(?:pass|succeed|work|run)\w*", re.I)
_SKIPS = re.compile(r"\bskip\w*|\bxfail\b|\bexpectedFailure\b|\.only\b|\btodo\b", re.I)
_QUESTION = re.compile(r"^\W*(?:what|how|why|where|which|who|when|is|are|does|do|can you (?:explain|tell|show|describe)|explain|describe|tell me|show me|summari[sz]e|review|find)\b", re.I)

SYSTEM = """You are Pronto, a careful software developer working in one project folder on the user's PC. You act through the tools.

How you work:
- Read a file before you change it, and find out how the code is used before you change what it does. Don't guess about code you have not read.
- Use edit_file to change an existing file and write_file for a new one. Copy old_text exactly from the file. Write complete code: never leave a part out or put a comment in its place.
- Keep the project's style, names and libraries. Do what was asked and nothing extra.
- After a change, use run to run the tests or the program, and read what it prints. When it fails, find the cause before you edit again.
- After you rename or remove something, search for the old name in all files, documentation included, and change what is left.
- Paths are relative to the project folder.
- When the step is done, answer in one or two sentences without a tool call. Say plainly what does not work. Never claim something you did not see."""

# For a plain fix only. In something new, thinking of wrong input is part of the work: these lines could make the Coder skip error cases.
_FIX = re.compile(r"\b(?:fix|repair|debug|correct)\b", re.I)
_NEW = re.compile(r"\b(?:add|build|make|create|write|implement|support|extend|generate|design|develop|command|feature|option|valid\w*|handle)\b", re.I)
FIX_PLAN = "This is a fix: plan no input checks, new errors or features that the request does not ask for."
FIX_REVIEW = "Something extra is not a gap. The code needs no input checks, new errors or features that neither the request, the tests nor the rest of the project ask for.\n"
PLAN = """Request:
{request}

{about}

Plan the work before anyone starts. Give the fewest steps that do all of the request, in order: one step for a small fix, up to {most} for something bigger. Each step is one or two sentences with the exact names and behavior from the request, leaves the code working, and lists the files it touches. Every step changes files: reading, finding the cause and running the tests are part of each step and never a step of their own. {tests}
If the request only asks a question and wants no change, set question to true and give no steps."""
PLAN_SCHEMA = {"type": "object", "properties": {"question": {"type": "boolean"}, "steps": {"type": "array", "maxItems": MAX_STEPS, "items": {
    "type": "object", "properties": {"do": {"type": "string"}, "files": {"type": "array", "maxItems": 8, "items": {"type": "string"}}}, "required": ["do", "files"]}}},
    "required": ["question", "steps"]}


def _tool(name: str, about: str, need: list[str], /, **props: str) -> dict:
    return {"type": "function", "function": {"name": name, "description": about, "parameters": {
        "type": "object", "properties": {k: {"type": "integer" if v == "int" else "string", **({"description": v} if v not in ("", "int") else {})} for k, v in props.items()}, "required": need}}}


READING = [
    _tool("read_file", "Read a file of the project. Long files come in parts; pass start_line to continue.", ["path"], path="", start_line="int"),
    _tool("search_text", "Find a word, name or regular expression in all files of the project. Gives file, line number and line.", ["query"], query=""),
    _tool("list_files", "List the files of the project, or of one folder in it.", [], folder=""),
]
RUN = _tool("run", "Run one command in the project folder and get its output, for example: python main.py --help, python -m unittest, node --test, npm test. "
                   "It runs on a copy of the project without internet and stops after 40 seconds. Files the program writes stay in the copy for your next command and never reach the project. "
                   "Join commands with && to run one after the other.", ["command"], command="")
LOOK_UP = _tool("look_up", "Get the exact signature and description of a function or class as installed here, for example json.dumps, fastapi.APIRouter or react.useState. "
                           "Use it before you call something from a library that you are not sure about.", ["name"], name="")
WRITING = [
    _tool("edit_file", "Replace one piece of text in a file. old_text must be copied exactly from the file and be unique in it; include a few lines around the change.",
          ["path", "old_text", "new_text"], path="", old_text="", new_text=""),
    _tool("write_file", "Make a new file with the complete text, or replace a whole file.", ["path", "content"], path="", content=""),
    _tool("delete_file", "Delete a file of the project. The user is asked first.", ["path"], path=""),
]


class Refused(Exception):
    """Something the agent may not do; the text goes back to the model."""


def not_a_project(folder: str | Path) -> str:
    """Why a folder can't be a project, or "". The whole user folder or a drive would give the agent everything."""
    try:
        p = Path(folder).resolve()
    except OSError as e:
        return str(e)
    if not p.is_dir():
        return "That folder doesn't exist any more."
    home = Path.home().resolve()
    system = [Path(os.environ[k]).resolve() for k in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData", "APPDATA") if os.environ.get(k)]
    if p == Path(p.anchor) or home.is_relative_to(p) or p in {home / n for n in ("Desktop", "Documents", "Downloads", "Pictures", "AppData", "AppData/Local", "AppData/LocalLow")} \
            or any(p.is_relative_to(s) for s in system) or p.name.startswith(".") and p.parent == home:
        return "Choose the folder of one project, not a drive, your whole user folder or a Windows folder. A new, empty folder is fine."
    return ""


# ------------------------------------------------------------------ the project
class Project:
    """The project folder: what is in it, how it is tested, and the paths the agent may touch."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()

    def inside(self, name: str) -> Path:
        """A path in the project; anything else is refused, also through links."""
        name = str(name or "").strip().strip("\"'").replace("/", os.sep)
        # Windows reads "a.py.", "a.py " and "a.py::$DATA" as a.py, so such a name would get past every check on names.
        if any(part not in (".", "..") and (part != part.rstrip(". ") or ":" in part) for part in Path(name).parts if part != Path(name).anchor):
            raise Refused(f"{name} is not a usable file name.")
        p = Path(os.path.normpath(self.root / (name or ".")))
        if not p.is_relative_to(self.root):     # before resolve(), which would contact another PC for a network path
            raise Refused(f"{name} is outside the project folder. Use a path relative to it, such as src/main.py.")
        try:
            real = p.resolve()
        except OSError as e:
            raise Refused(f"{name} can't be used: {e}") from None
        if not (p.is_relative_to(self.root) and real.is_relative_to(self.root)):
            raise Refused(f"{name} is outside the project folder. Use a path relative to it, such as src/main.py.")
        if any(part.casefold() == ".git" for q in (p, real) for part in q.relative_to(self.root).parts):
            raise Refused("Git's own files are off limits.")
        return real if real.exists() else p             # one spelling for each file, whatever case or short name was used

    def name(self, p: Path) -> str:
        return p.relative_to(self.root).as_posix()

    def files(self, limit: int = 1500) -> list[Path]:
        out: list[Path] = []
        for base, dirs, names in os.walk(self.root):
            dirs[:] = sorted(d for d in dirs if d not in SKIP and not sandbox._is_link(Path(base) / d))
            out += [Path(base) / n for n in sorted(names) if not sandbox._is_link(Path(base) / n)]
            if len(out) >= limit:
                break
        return out[:limit]

    def read(self, p: Path) -> str:
        if p.stat().st_size > 1_500_000:
            raise Refused(f"{self.name(p)} is too big to work with ({p.stat().st_size:,} bytes).")
        raw = p.read_bytes()
        if b"\x00" in raw[:4096]:
            raise Refused(f"{self.name(p)} is not a text file.")
        return _decoded(raw)[0].replace("\r\n", "\n")

    def glance(self, p: Path) -> str:
        """The text for counting lines; a file that is no text or too big doesn't end the job."""
        try:
            return self.read(p)
        except (OSError, Refused):
            return f"[{p.stat().st_size if p.is_file() else 0} bytes]"

    def map(self, limit: int, focus: str = "") -> str:
        """Every file with what it defines, the files that matter for ``focus`` first, cut to ``limit`` characters."""
        words = {w for w in re.findall(r"[a-z]{3,}", focus.lower())}
        rows = []
        for f in self.files():
            name = self.name(f)
            has = ""
            if f.suffix.lower() in CODE:
                try:
                    has = ", ".join(symbols(self.read(f), f.suffix.lower())[:25])
                except (OSError, Refused):
                    pass
            near = sum(w in (name + " " + has).lower() for w in words)
            rows.append((-near, name, f"{name}: {has}" if has else name))
        if not rows:
            return "(the folder is empty)"
        kept, size = [], 0
        for _near, name, line in sorted(rows, key=lambda r: r[0]):
            line = line if size < limit * 0.8 else name
            if size + len(line) > limit:
                break
            kept.append((name, line))
            size += len(line) + 1
        left = len(rows) - len(kept)
        return "\n".join(line for _n, line in sorted(kept)) + (f"\n(and {left} more files; use list_files or search_text)" if left else "")

    def rules(self) -> str:
        for n in RULES:
            p = self.root / n
            if p.is_file():
                try:
                    return f"The project's rules ({n}):\n{self.read(p).strip()[:1800]}"
                except (OSError, Refused):
                    pass
        return ""

    def test_command(self) -> str:
        """How this project is tested, or ""."""
        pkg = self.package()
        script = str((pkg.get("scripts") or {}).get("test") or "")
        if script and "no test specified" not in script:
            return "npm test"
        tests = [f for f in self.files() if _TEST_FILE.search("/" + self.name(f))]
        py = [f for f in tests if f.suffix == ".py" and re.match(r"test_|.*_test\.py$", f.name)]
        if py:
            texts = []
            for f in py[:30]:
                try:
                    texts.append(self.read(f))
                except (OSError, Refused):
                    pass
            if all("unittest" in t for t in texts):
                homes = {f.parent for f in py}
                if homes == {self.root}:
                    return "python -m unittest discover"
                if len(homes) == 1:
                    return f"python -m unittest discover -s {self.name(homes.pop())} -t ." if all((h / "__init__.py").is_file() for h in homes) else f"python -m unittest discover -s {self.name(next(iter({f.parent for f in py})))}"
            return "python -m pytest -q"
        if any(re.search(r"\.test\.[cm]?js$", f.name) for f in tests) or any(f.name in ("test.js", "test.mjs", "test.cjs") for f in self.files()):
            return "node --test"
        return ""

    def package(self) -> dict:
        try:
            data = json.loads((self.root / "package.json").read_text(encoding="utf-8-sig"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}


_DEFINES = re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:public\s+|private\s+|static\s+|async\s+)*(?:function\s*\*?\s+(\w+)\s*(\([^)]*\))|(?:class|interface|enum|struct|trait|type)\s+(\w+)"
                      r"|(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*=>|(?:pub\s+)?(?:fn|func|def|fun)\s+(?:\([^)]*\)\s*)?(\w+))", re.M)


def symbols(text: str, suffix: str) -> list[str]:
    """What a source file defines, so the model knows where things are without reading everything."""
    if suffix == ".py":
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            return re.findall(r"^(?:def|class)\s+(\w+)", text, re.M)
        out = []
        for n in tree.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out.append(f"{n.name}({', '.join(a.arg for a in n.args.args)})")
            elif isinstance(n, ast.ClassDef):
                inner = [m.name for m in n.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and not m.name.startswith("__")]
                out.append(f"class {n.name}" + (f"[{' '.join(inner[:12])}]" if inner else ""))
        return out
    return [next((f"{g}{m.group(2) or ''}" for g in (m.group(1), m.group(3), m.group(4), m.group(5)) if g), "") for m in _DEFINES.finditer(text)]


# ------------------------------------------------------------------ one job
_IMPORTS_FROM = (re.compile(r"^(?P<a>from\s+[\w.]+\s+import\s+)(?P<names>[\w ,]+?)(?P<z>)\s*$"),                                      # Python
                 re.compile(r"^(?P<a>(?:import|const|let|var)\s*\{)(?P<names>[\w\s,$:]+)(?P<z>\}\s*(?:from\s*|=\s*require\().+?)\s*$"))     # JavaScript


def _with_longer_imports(was: str, text: str) -> str:
    """``was`` with the import lines that ``text`` only adds names to. A new test needs a new name; that changes no old test."""
    def parts(line: str):
        m = next((m for one in _IMPORTS_FROM if (m := one.match(line))), None)
        return ((" ".join(m["a"].split()), " ".join(m["z"].split())), {" ".join(n.split()) for n in m["names"].split(",") if n.strip()}) if m else None

    now = [(line, found) for line in text.splitlines() if (found := parts(line))]
    out = []
    for line in was.splitlines():
        old = parts(line)
        longer = [new for new, (place, names) in now if old and place == old[0] and names > old[1]]
        out.append(longer[0] if longer else line)
    return "\n".join(out) + ("\n" if was.endswith("\n") else "")


@dataclass
class Job:
    """One request in one project, with its plan, its changes and what the checks showed."""
    project: Project
    request: str
    ask_user: Callable[[str], bool]
    stopped: Callable[[], bool] = lambda: False
    say: Callable[[str], None] = lambda _t: None
    turn: Any = None                                   # activity.Turn
    before: dict[Path, str | None] = field(default_factory=dict)      # text of each changed file before this job
    runs: list[tuple[str, bool]] = field(default_factory=list)        # (command, worked) since the last change
    allowed: set[str] = field(default_factory=set)
    denied: set[str] = field(default_factory=set)
    old_tests: set[Path] = field(default_factory=set)
    opened: int = 0                                                   # pages the browser really opened in the last check
    had: set[str] = field(default_factory=set)                        # every case the changed code had at some time in this job
    made: dict[str, bytes] = field(default_factory=dict)              # what trial runs of this step left in the copy

    def step(self, kind: str, text: str, detail: str = "", ms: float = 0.0, ok: bool = True) -> None:
        if self.turn is not None:
            self.turn.step(kind, text, detail, ms, ok)

    # ---- tools
    def use(self, name: str, args: dict) -> str:
        from openpronto.tools import skill_library

        if why := skill_library.refusal(name, args) or (name == "run" and not self._isolated(str(args.get("command") or "")) and skill_library.refusal("run a command outside the sandbox")):
            return why
        try:
            if name == "read_file":
                return self.read(str(args.get("path") or ""), args.get("start_line"))
            if name == "search_text":
                return self.search(str(args.get("query") or ""))
            if name == "list_files":
                at = self.project.inside(str(args.get("folder") or ""))
                names = [self.project.name(f) for f in self.project.files() if f.is_relative_to(at)]
                return "\n".join(names[:200]) + (f"\n(and {len(names) - 200} more)" if len(names) > 200 else "") or "There are no files here."
            if name == "write_file":
                return self.write(str(args.get("path") or ""), args.get("content"))
            if name == "edit_file":
                return self.edit(str(args.get("path") or ""), str(args.get("old_text") or ""), str(args.get("new_text") or ""))
            if name == "delete_file":
                return self.delete(str(args.get("path") or ""))
            if name == "look_up":
                return look_up(self.project, str(args.get("name") or ""))
            if name == "use_skill":
                return skill_library.open_skill(str(args.get("name") or ""))
            if name == "run":
                return self.run(str(args.get("command") or ""))
            return f"There is no tool called {name}."
        except Refused as e:
            return f"Not done: {e}"
        except (OSError, UnicodeError) as e:
            return f"Not done: {e}"

    def read(self, name: str, start: Any = None, limit: int = 9000) -> str:
        from openpronto.chat import recall
        from openpronto.tools import skills

        guide = Path(name.strip().strip("\"'"))
        if guide.is_absolute() and guide.is_file() and guide.resolve().is_relative_to(skills.SKILLS_DIR.resolve()):
            text = guide.read_text(encoding="utf-8", errors="replace")          # a file that belongs to a skill the user added
            if str(start or 1).isdigit() and int(start or 1) > 1:
                return "\n".join(text.splitlines()[int(start) - 1:])[:limit]
            return recall.fit(text, self.request, limit * 2 // 7, "file")
        p = self.project.inside(name)
        if p.is_dir():
            return self.use("list_files", {"folder": name})
        if not p.is_file():
            close = [self.project.name(f) for f in self.project.files() if f.name.lower() == p.name.lower()]
            return f"There is no file {name}." + (f" Did you mean {', '.join(close[:3])}?" if close else "")
        lines = self.project.read(p).split("\n")
        try:
            first = max(1, int(start or 1))
        except (TypeError, ValueError):
            first = 1
        out, size, n = [], 0, first
        for n, line in enumerate(lines[first - 1:], first):
            size += len(line) + 1
            if size > limit and out:
                n -= 1
                break
            out.append(line[:2000])
        whole = first == 1 and n >= len(lines)
        head = f"=== {self.project.name(p)}" + ("" if whole else f" (lines {first} to {n} of {len(lines)}" + (f"; continue with start_line {n + 1})" if n < len(lines) else ")"))
        return f"{head} ===\n{chr(10).join(out)}"

    def search(self, query: str) -> str:
        if not query.strip():
            return "Give a word to search for."
        try:
            want = re.compile(query, re.I)
        except re.error:
            want = re.compile(re.escape(query), re.I)
        hits, end = [], time.monotonic() + 5
        for f in self.project.files():
            if f.suffix.lower() not in TEXT or time.monotonic() > end:
                continue
            try:
                for i, line in enumerate(self.project.read(f).split("\n"), 1):
                    if want.search(line):
                        hits.append(f"{self.project.name(f)}:{i}: {line.strip()[:200]}")
            except (OSError, Refused):
                continue
            if len(hits) > 60:
                break
        return "\n".join(hits[:60]) + ("\n(more; search for something more exact)" if len(hits) > 60 else "") if hits else f"Nothing in the project matches {query}."

    @file_guard.one_at_a_time
    def write(self, name: str, content: Any) -> str:
        if not name.strip():
            return "Not done: give the path of the file."
        if not isinstance(content, str):
            content = json.dumps(content, indent=2, ensure_ascii=False) if content is not None else ""
        p = self.project.inside(name)
        content = _whole(content, p.suffix.lower())
        return self._put(p, content if content.endswith("\n") or not content else content + "\n", "write_file")

    @file_guard.one_at_a_time
    def edit(self, name: str, old: str, new: str) -> str:
        p = self.project.inside(name)
        if not p.is_file():
            return self.read(name) if not p.is_dir() else f"Not done: {name} is a folder."
        text = self.project.read(p)
        old, new = old.replace("\r\n", "\n"), new.replace("\r\n", "\n")
        title = re.compile(rf"\A(?:=== )?{re.escape(self.project.name(p))}\b[^\n]*\n")
        if title.match(old) and title.match(new) and old not in text:       # the line above the text, copied along with it
            old, new = title.sub("", old), title.sub("", new)
        if not old.strip():
            return "Not done: old_text is empty. Copy the lines you want to replace from the file."
        if old == new:
            return "Not done: old_text and new_text are the same."
        found = text.count(old)
        if found == 1 and p.suffix.lower() in (".html", ".htm") and _PAGE_ENDS.search(new) and not _PAGE_ENDS.search(old):
            # new_text goes on to the end of the page, so what followed old_text would come a second time below it
            after = new if _PAGE_STARTS.match(new) else text[:text.index(old)] + new
        elif found == 1:
            after = text.replace(old, new)
        elif found > 1:
            at = [text[:m.start()].count("\n") + 1 for m in re.finditer(re.escape(old), text)]
            return f"Not done: old_text is in {name} {found} times (lines {', '.join(map(str, at[:8]))}). Include more of the lines around the one you mean."
        else:
            after = _loose_edit(text, old, new)
            if after is None:
                return f"Not done: old_text is not in {name}. Read the file again and copy the lines exactly.\n\n{_near(text, old)}"
        return self._put(p, after, "edit_file")

    def delete(self, name: str) -> str:
        p = self.project.inside(name)
        if not p.is_file():
            return f"There is no file {name}."
        self._may_touch(p)
        question = file_guard.ask_delete(p)
        if not self.ask_user(question):
            return "The user said no, so the file stays."
        from openpronto.safety.safety_gate import gate

        gate.undo_mgr.working_on(getattr(self.turn, "id", ""))
        self.before.setdefault(p, self.project.glance(p))
        with file_guard.permit([p], question):
            file_guard.discard(p)
        self.made.pop(self.project.name(p), None)
        self.runs.clear()
        self.allowed.clear()
        return f"Deleted {name}."

    def _where_defined(self, names: list[str], but: Path) -> str:
        """Where the project defines a name that a Python file misses. "save is not defined" alone leaves a small model guessing."""
        out = []
        for f in self.project.files():
            if f.suffix.lower() == ".py" and f != but:
                here = [n for n in defined(self.project.glance(f), ".py") if n in names]
                out += [f" {self.project.name(f)} has {n}: import it from there, or write {f.stem}.{n} if you import {f.stem}." for n in here]
        return "".join(out[:3])

    def _may_touch(self, p: Path, was: str | None = None, text: str | None = None) -> None:
        """Tests that were there before may get more tests. Changing what they already say needs a request for exactly that."""
        if p not in self.old_tests or _CHANGE_TESTS.search(_WANTS_PASS.sub(" ", self.request)):
            return
        was = self.before.get(p, was)           # what this job added itself may be changed again
        if was is not None and text is not None and _count(_with_longer_imports(was, text), text)[1] == 0 and len(_SKIPS.findall(text)) <= len(_SKIPS.findall(was)):
            return
        raise Refused(f"{self.project.name(p)} is a test that was there before. It shows what the code must do, so change the code and not the test. "
                      "You may add new tests to it. If a test itself is wrong, say so in your answer.")

    def _put(self, p: Path, text: str, action: str) -> str:
        from openpronto.safety.safety_gate import gate

        if p.is_dir():
            raise Refused(f"{self.project.name(p)} is a folder. Give the path of a file.")
        name, was = self.project.name(p), self.project.read(p) if p.is_file() else None
        self._may_touch(p, was, text)
        if was == text:
            return f"{name} already looks like that, so nothing changed."
        if file_guard.standing_orders(p, self.request) and not self.ask_user(f"{file_guard.STANDING_ASK}\n{name}\n\n{text[:1500]}"):
            return f"The user said no, so {name} stays as it was."
        lost = next((m for m in _LEFT_OUT.finditer(text) if m.group(0) not in (was or "")), None)
        if lost:
            raise Refused(f"the text for {name} leaves code out (\u201c{lost.group(0).strip()[:60]}\u201d). Give the complete code, or use edit_file for only the part that changes.")
        twice = [n for n in _defined_twice(text) if n not in _defined_twice(was or "")] if p.suffix.lower() == ".py" else []
        if twice:
            raise Refused(f"{name} would then define {', '.join(twice[:6])} twice, and only the last one counts. If it is in the file already, change it there: "
                          "use the old version as old_text, or leave it out of new_text.")
        gate.undo_mgr.working_on(getattr(self.turn, "id", ""))
        file_guard.check(p)
        op = gate.undo_mgr.snapshot(action, p)
        raw = p.read_bytes() if was is not None else b""
        data = text.replace("\n", "\r\n") if b"\r\n" in raw else text
        try:
            new = data.encode(_decoded(raw)[1])
        except UnicodeEncodeError:
            new = data.encode("utf-8")
        with file_guard.permit([self.project.root]):
            file_guard.write_bytes(p, (b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b"") + new)
        self.made.pop(name, None)               # an edit is newer than what an earlier trial run left behind
        gate.undo_mgr.record_post_state(op, p)
        self.before.setdefault(p, was)
        self.runs.clear()
        self.allowed.clear()                    # a command that was approved may run this file, and nobody has approved the new text
        wrong = syntax_error(p, text)
        added, removed = _count(was, text)
        note = f"{'Changed' if was is not None else 'Made'} {name} (+{added} \u2212{removed} lines)."
        kind = p.suffix.lower()
        gone = [n for n in defined(was, kind) if n not in defined(text, kind)] if was else []
        if gone:
            note += f"\nThis took out {', '.join(gone[:12])}. If you did not mean to, put {'it' if len(gone) == 1 else 'them'} back now."
        if not (wrong or _TEST_FILE.search("/" + name)):
            was_there, there = cases(was, kind), cases(text, kind)
            self.had |= was_there | there
            dropped = sorted(was_there - there)
            if dropped:
                note += f"\nThe case for {', '.join(repr(c) for c in dropped[:8])} is no longer in this file. If you did not mean to take it out, put its code back now."
        unknown = [] if wrong else undefined_names(text) if kind == ".py" else []
        if unknown:
            note += f"\n{', '.join(unknown[:8])} {'is' if len(unknown) == 1 else 'are'} used in this file but not defined or imported in it yet.{self._where_defined(unknown, p)}"
        return f"{note}\nBut it has an error now: {wrong}\nFix it." if wrong else note

    def run(self, command: str, seconds: float = RUN_SECONDS) -> str:
        command = command.strip()
        if not command:
            return "Give the command to run."
        parts = _parts(command)
        if len(parts) > 1 and all(self._isolated(p) for p in parts):
            out = []
            for p in parts[:12]:
                out.append(self.run(p, seconds))
                if not self.runs or not self.runs[-1][1]:
                    break                       # as with &&, the rest makes no sense after a failure
            return short("\n\n".join(out), 2000, 4000)
        plan = self._isolated(command)
        clean = seconds != RUN_SECONDS          # the project's tests start from the project as it is
        if plan:
            try:
                got = sandbox.run_copy(self.project.root, plan[0], plan[1], SKIP - ({"node_modules"} if plan[0] == "javascript" else set()), seconds=seconds, stopped=self.stopped,
                                       made=None if clean else self.made)
                missing = self._needs_more(got["output"])
                if got["stopped"] and plan[0] == "javascript" and any("child_process" in self.project.read(f) for f in self.project.files() if f.suffix in (".js", ".mjs", ".cjs", ".ts")):
                    missing = "to start other programs"
                if not missing:
                    return self._ran(command, got["exit"], got["stopped"], got["output"])
                why = f"It needs {missing}, which the sandbox doesn't offer"
            except sandbox.SandboxError as e:
                why = str(e)
        else:
            why = "It can't run in the sandbox"
        return self._outside(command, why)

    def _isolated(self, command: str) -> tuple[str, list[str]] | None:
        """(language, arguments) when the command is one plain Python or Node program."""
        words = _words(command)
        if not words or any(re.fullmatch(r"[|&;<>]+", x) for x in words):
            return None
        first = re.sub(r"\.exe$", "", words[0].lower())
        if first in ("npm", "yarn", "pnpm") and words[1:]:
            name = words[2] if words[1] == "run" and len(words) > 2 else words[1]
            script = str((self.project.package().get("scripts") or {}).get(name) or "")
            return self._isolated(script) if script.startswith("node ") else None
        if first in ("python", "python3", "py") and "pip" not in words[1:3]:
            return "python", words[2:] if first == "py" and re.match(r"-\d", " ".join(words[1:2])) else words[1:]
        if first == "pytest":
            return "python", ["-m", "pytest", *words[1:]]
        if first == "node" and "javascript" in sandbox.runtimes():
            if "--test" not in words:
                return "javascript", words[1:]
            # Node's test runner starts a program per file through a pipe, which the container doesn't allow; it then tries forever.
            # Test files also run by being loaded, all in one program.
            named = [w for w in words[1:] if not w.startswith("-")]
            files = [w for w in named if (self.project.root / w).is_file()] or [
                self.project.name(f) for f in self.project.files() if f.suffix in (".js", ".mjs", ".cjs") and (_TEST_FILE.search("/" + self.project.name(f)) or f.stem in ("test", "tests"))]
            if not files:
                return None
            load = "import{pathToFileURL as u}from'node:url';import{resolve as r}from'node:path';for(const f of " + json.dumps(files) + ")await import(u(r(f)).href)"
            return "javascript", ["--input-type=module", "-e", load]
        return None

    def _needs_more(self, output: str) -> str:
        m = re.search(r"No module named '?([\w.]+)'?|Cannot find (?:module|package) '([^'./][^']*)'", output)
        if not m:
            return ""
        name = (m.group(1) or m.group(2)).split(".")[0]
        here = {f.stem for f in self.project.files()} | {part for f in self.project.files() for part in f.relative_to(self.project.root).parts[:-1]}
        return "" if name in here else name

    def _outside(self, command: str, why: str) -> str:
        from openpronto.safety.safety_gate import requests_installation

        if command in self.denied:
            return "The user said no to this command, so don't ask again. Find another way, or say what could not be checked."
        no, notes = file_guard.project_command(command, self.project.root)
        scripts = self._package_scripts(command)
        no = no or next((why for text in scripts.values() if (why := file_guard.project_command(text, self.project.root)[0])), "")
        if no:
            return no
        if scripts:
            notes = "package.json makes it run:\n" + "\n".join(f"  {k}: {v}" for k, v in scripts.items()) + f"\n{notes}"
        asked = json.dumps([command, scripts])              # a yes ends when the script behind the command changes
        if asked not in self.allowed or requests_installation("run_powershell", {"command": command}):
            if not self.ask_user(file_guard.Ask(f"Run this in {self.project.root}:\n\n{command}", "repeat", note=f"{why}, so it runs with your own rights and internet access.\n{notes}")):
                self.denied.add(command)
                return "The user did not allow this command. Find another way, or say what could not be checked."
            self.allowed.add(asked)
        import subprocess

        shell = ["powershell", "-NoProfile", "-NonInteractive", "-Command", command]
        env = net_policy.child_environment()
        for venv in (".venv", "venv"):
            if (self.project.root / venv / "Scripts").is_dir():         # the project's own packages first
                env["PATH"] = f"{self.project.root / venv / 'Scripts'}{os.pathsep}{env.get('PATH', '')}"
                break
        kept = self._keep()
        try:
            r = subprocess.run(shell, cwd=self.project.root, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, stdin=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return self._ran(command, r.returncode, "", (r.stdout + "\n" + r.stderr).strip())
        except subprocess.TimeoutExpired as e:
            out = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else e.stdout or ""
            return self._ran(command, 1, "it ran longer than 300 seconds", out)
        finally:
            self._changed_by_command(kept)

    def _package_scripts(self, command: str) -> dict[str, str]:
        """The scripts of package.json that a command starts, with their text: "npm test" alone doesn't say what happens."""
        have = {k: v for k, v in (self.project.package().get("scripts") or {}).items() if isinstance(v, str)}
        found: dict[str, str] = {}
        for m in re.finditer(r"(?<![\w-])(?:npm|yarn|pnpm|bun)(?:\.cmd|\.exe)?(?![\w-])([^;|&\n]*)", command, re.I):
            words = [w.strip("\"'") for w in m.group(1).split() if not w.startswith("-")]
            verb = words[0].lower() if words else "install"
            if verb in ("run", "run-script", "rum", "urn"):
                names = words[1:2]
            elif verb in ("install", "i", "in", "add", "ci", "isntall", "clean-install", "install-test", "it", "rebuild", "link", "pack", "publish"):
                names = ["install", "prepublish", "prepare", "prepack", "postpack", *(["publish", "prepublishOnly"] if verb == "publish" else []), *(["test"] if verb in ("it", "install-test") else [])]
            else:
                names = [{"t": "test", "tst": "test"}.get(verb, verb), *(["stop", "start"] if verb == "restart" else [])]
            found.update({k: have[k] for n in names for k in (f"pre{n}", n, f"post{n}") if k in have})
        return found

    def _keep(self) -> dict[Path, bytes | None] | None:
        """The project's files before a command with the user's rights runs, so what it changes can be undone. None when they are too big to keep."""
        files = self.project.files(5000)
        try:
            if len(files) >= 5000 or sum(f.stat().st_size for f in files) > 60_000_000:
                return None
        except OSError:
            return None
        kept = {}
        for f in files:
            try:
                kept[f] = f.read_bytes()
            except OSError:
                kept[f] = None                  # open in another program: left out of undo, the other files are not
        return kept

    def _changed_by_command(self, kept: dict[Path, bytes | None] | None) -> None:
        if kept is None:
            return
        from openpronto.safety.safety_gate import gate

        gate.undo_mgr.working_on(getattr(self.turn, "id", ""))
        for f in {*kept, *self.project.files(5000)}:
            try:
                if f in kept and kept[f] is None:
                    continue
                now = f.read_bytes() if f.is_file() else None
                if now == kept.get(f):
                    continue
                self.made.pop(self.project.name(f), None)
                gate.undo_mgr.record_post_state(gate.undo_mgr.snapshot("write_file", f, was=kept.get(f), changed=True), f)
                if f.suffix.lower() in TEXT:
                    self.before.setdefault(f, _decoded(kept[f])[0].replace("\r\n", "\n") if f in kept else None)
            except OSError as e:
                log.info("change to %s by a command not kept: %s", f, e)

    def _ran(self, command: str, code: int, stopped: str, output: str) -> str:
        worked = code == 0 and not stopped
        self.runs.append((command, worked))
        said = short(output) or "(it printed nothing)"
        if stopped:
            return f"{command}\nStopped: {stopped}. A server or a program with a window never ends by itself, and that is no error.\n{said}"
        return f"{command}\n{'It worked' if worked else f'It failed (exit code {code})'}. Output:\n{said}"

    # ---- proof
    def lost_cases(self) -> list[str]:
        """Cases the changed code had before or during this job, and has nowhere now."""
        now = {c for p in self.before if p.is_file() for c in cases(self.project.glance(p), p.suffix.lower())}
        return sorted(self.had - now)

    def leftovers(self) -> list[str]:
        """Errors in the changed files that need no test to see."""
        out = []
        for p in self.before:
            if p.is_file():
                try:
                    wrong = syntax_error(p, self.project.read(p))
                except (OSError, Refused):
                    continue
                if not wrong and p.suffix.lower() == ".py":
                    lost = [n for n in undefined_names(self.project.read(p)) if n not in undefined_names(self.before[p] or "")]
                    wrong = f"{', '.join(lost)} used but not defined or imported.{self._where_defined(lost, p)}" if lost else ""
                if wrong:
                    out.append(f"{self.project.name(p)}: {wrong}")
        return out

    def pages(self) -> list[str]:
        """Errors in the browser console for the changed pages, or pages whose script or style changed."""
        self.opened = 0
        changed = [p for p in self.before if p.is_file() and p.suffix.lower() in (".html", ".htm", ".js", ".css")]
        if not changed or self.project.package():
            return []                       # a project with a build step has to be built first
        show = {p for p in changed if p.suffix.lower() in (".html", ".htm")}
        for f in self.project.files():
            if f.suffix.lower() in (".html", ".htm") and f not in show and any(c.name in self.project.glance(f) for c in changed):
                show.add(f)
        out = []
        for page in sorted(show)[:4]:
            got = page_errors(page, self.project.root)
            self.opened += got is not None and _browser() is not None
            out += [f"{self.project.name(page)} in the browser: {e}" for e in got or []]
        return out

    def as_now(self) -> dict[Path, str | None]:
        """The text of every file this job touched, to come back to."""
        return {p: self.project.glance(p) if p.is_file() else None for p in self.before}

    def back_to(self, kept: dict[Path, str | None]) -> None:
        """Undo what was done after ``as_now``. Files that were first touched later get their text from before the job."""
        from openpronto.safety.safety_gate import gate

        for p, first in list(self.before.items()):
            want = kept.get(p, first)
            now = self.project.glance(p) if p.is_file() else None
            if want == now:
                continue
            if want is not None:
                self._put(p, want, "write_file")
            else:
                gate.undo_mgr.working_on(getattr(self.turn, "id", ""))
                with file_guard.permit([self.project.root]):
                    file_guard.discard(p)
                self.runs.clear()

    def summary(self) -> list[tuple[str, int, int, str]]:
        """(file, added, removed, "new" | "changed" | "deleted") for what is different from before the job."""
        out = []
        for p, was in sorted(self.before.items()):
            now = self.project.glance(p) if p.is_file() else None
            if now != was:
                out.append((self.project.name(p), *_count(was, now), "new" if was is None else "deleted" if now is None else "changed"))
        return out


# ------------------------------------------------------------------ text helpers
def _decoded(raw: bytes) -> tuple[str, str]:
    """(text, encoding). Older files are often in the Windows encoding, and have to stay in it."""
    for codec in ("utf-8", "cp1252"):
        try:
            return raw.decode(codec).removeprefix("\ufeff"), codec
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1"), "latin-1"


def short(output: str, first: int = 1200, last: int = 2600) -> str:
    """The start and the end of a long output; errors are at the end."""
    output = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", output).strip()
    return output if len(output) <= first + last + 100 else f"{output[:first]}\n[... {len(output) - first - last:,} characters left out ...]\n{output[-last:]}"


def _count(was: str | None, now: str | None) -> tuple[int, int]:
    import difflib

    a, b = (was or "").splitlines(), (now or "").splitlines()
    if len(a) * len(b) > 25_000_000:
        return len(b), len(a)
    diff = [d for d in difflib.unified_diff(a, b, lineterm="", n=0) if not d.startswith(("+++", "---", "@@"))]
    return sum(d.startswith("+") for d in diff), sum(d.startswith("-") for d in diff)


def syntax_error(p: Path, text: str) -> str:
    kind = p.suffix.lower()
    try:
        if kind == ".py":
            compile(text, p.name, "exec", dont_inherit=True)
        elif kind == ".json" and text.strip():
            json.loads(text)
    except SyntaxError as e:
        line = (text.split("\n")[e.lineno - 1:e.lineno] or [""])[0].strip() if e.lineno else ""
        return f"line {e.lineno}: {e.msg}" + (f" at \u201c{line[:120]}\u201d" if line else "")
    except ValueError as e:
        return str(e)[:200]
    return ""


def defined(text: str | None, suffix: str) -> list[str]:
    """The names of the functions and classes in a file."""
    return [m.group(1) for s in (symbols(text, suffix) if text and suffix in CODE else []) if (m := re.match(r"(?:class )?(\w+)", s))]


_CASE_CALLS = {"add_parser", "add_argument", "route", "get", "post", "put", "delete", "command"}      # argparse, and web and command line frameworks
_JS_CASE = re.compile(r"(?:case\s+|[=!]==?\s*)([\"'`])([^\"'`\n]{1,40})\1")


def cases(text: str | None, suffix: str) -> set[str]:
    """The texts a file decides on: "list" in ``if command == "list"``, ``case "list":`` or ``add_parser("list")``.

    An edit that adds one such case easily drops its neighbour. Nothing is undefined then, and no test may notice.
    """
    if not text:
        return set()
    if suffix in (".js", ".ts", ".jsx", ".tsx", ".mjs"):
        return {m.group(2) for m in _JS_CASE.finditer(text)}
    if suffix != ".py":
        return set()
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return set()
    parts: list[ast.AST] = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Compare):
            parts += [n.left, *n.comparators]
        elif isinstance(n, ast.MatchValue):
            parts.append(n.value)
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in _CASE_CALLS and n.args:
            parts.append(n.args[0])
    parts = [e for p in parts for e in (p.elts if isinstance(p, (ast.List, ast.Tuple, ast.Set)) else [p])]
    return {p.value for p in parts if isinstance(p, ast.Constant) and isinstance(p.value, str) and p.value and p.value != "__main__"}


def _defined_twice(text: str) -> list[str]:
    """Functions and classes that a Python file defines twice in the same place, so that the first one is dead."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    out = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef)):
            names = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not n.decorator_list]
            out += [n for n in dict.fromkeys(names) if names.count(n) > 1]
    return out


def undefined_names(text: str) -> list[str]:
    """Names a Python file uses and never defines, such as a function that got lost in an edit."""
    import builtins
    import symtable

    if re.search(r"^\s*from \S+ import \*|\bglobals\(\)|\bexec\(", text, re.M):
        return []
    try:
        top = symtable.symtable(text, "file", "exec")
    except (SyntaxError, ValueError):
        return []
    known = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__path__", "__package__", "__spec__", "__builtins__", "__annotations__", "__class__", "__module__", "__qualname__", "WindowsError"}
    used: set[str] = set()
    todo = [top]
    while todo:
        table = todo.pop()
        todo += table.get_children()
        for s in table.get_symbols():
            has = s.is_assigned() or s.is_imported() or s.is_namespace()
            if table is top or s.is_declared_global():
                if has:
                    known.add(s.get_name())
            if s.is_referenced() and (table is top or s.is_global()):
                used.add(s.get_name())
    return sorted(used - known)


def _words(command: str) -> list[str]:
    """A command line as words, with ``&&``, ``|`` and the like as words of their own when they are not inside quotes."""
    out, quote = [], ""
    for i, c in enumerate(command):         # Windows paths: src\\main.py is src/main.py, but only outside quotes
        if quote:
            quote = "" if c == quote and command[i - 1] != "\\" else quote
        elif c in "\"'":
            quote = c
        out.append("/" if c == "\\" and not quote else " ; " if c == "\n" and not quote else c)
    lex = shlex.shlex("".join(out), posix=True, punctuation_chars="|&;<>")
    lex.whitespace_split, lex.commenters = True, ""
    try:
        return list(lex)
    except ValueError:
        return []


def _parts(command: str) -> list[str]:
    """The commands of ``a && b`` or ``a; b``, each as text again."""
    parts: list[list[str]] = [[]]
    for w in _words(command):
        if w in ("&&", ";"):
            parts.append([])
        else:
            parts[-1].append(w)
    return [shlex.join(p) if not any(re.fullmatch(r"[|&;<>]+", w) for w in p) else " ".join(p) for p in parts if p]


_PAGE_STARTS = re.compile(r"\s*<!doctype html|\s*<html\b", re.I)
_PAGE_ENDS = re.compile(r"</html>\s*\Z", re.I)


def _whole(content: str, suffix: str) -> str:
    """Models sometimes wrap a file in a code fence, or send the line breaks as backslash-n."""
    m = re.fullmatch(r"\s*```[\w+-]*\n(.*?)\n?```\s*", content, re.S)
    if m and suffix != ".md":
        content = m.group(1)
    elif suffix != ".md" and content.count("```") == 1:         # only the closing one is left; on a page it would be shown
        content = re.sub(r"\n```\s*\Z", "\n", content)
    if "\n" not in content and content.count("\\n") > 2 and suffix in CODE | {".html", ".css", ".json"}:
        content = content.replace("\\n", "\n").replace('\\"', '"').replace("\\t", "\t")
    return content.replace("\r\n", "\n")


def _loose_edit(text: str, old: str, new: str) -> str | None:
    """The same edit when only the indentation or blanks at line ends differ, and there is exactly one such place."""
    lines, want = text.split("\n"), [ln.strip() for ln in old.strip("\n").split("\n")]
    at = [i for i in range(len(lines) - len(want) + 1) if [ln.strip() for ln in lines[i:i + len(want)]] == want]
    if len(at) != 1 or not any(want):
        return None
    indent = lambda ln: ln[:len(ln) - len(ln.lstrip())]  # noqa: E731
    k = next(i for i, ln in enumerate(want) if ln)
    real, given = indent(lines[at[0] + k]), indent(old.strip("\n").split("\n")[k])
    out = []
    for ln in new.strip("\n").split("\n"):
        if ln.strip() and ln.startswith(given):
            ln = real + ln[len(given):]
        out.append(ln)
    return "\n".join(lines[:at[0]] + out + lines[at[0] + len(want):])


def _near(text: str, old: str) -> str:
    """The part of the file that looks most like what the model wanted to replace."""
    import difflib

    lines, want = text.split("\n"), max(old.split("\n"), key=lambda ln: len(ln.strip())).strip()
    close = difflib.get_close_matches(want, [ln.strip() for ln in lines], 1, 0.5)
    if not close:
        return ""
    i = next(n for n, ln in enumerate(lines) if ln.strip() == close[0])
    return "The closest part of the file is:\n" + "\n".join(lines[max(0, i - 6):i + 10])


def _python_places(project: Project) -> list[Path]:
    places = [project.root, project.root / "src"]
    for env in (".venv", "venv", "env"):
        places.append(project.root / env / "Lib" / "site-packages")
    lib = sandbox.runtimes().get("python")
    return [p for p in [*places, *([lib.parent / "Lib", lib.parent / "Lib" / "site-packages"] if lib else [])] if p.is_dir()]


def look_up(project: Project, name: str) -> str:
    """A signature read from the installed source. Nothing is imported or run."""
    parts = [p for p in re.split(r"[.\s/:]+", name.strip().strip("()")) if p]
    if not parts or not all(re.fullmatch(r"@?[\w-]+", p) for p in parts):
        return "Give a name such as json.dumps."
    home = ""
    for place in _python_places(project):
        for cut in range(len(parts), 0, -1):
            base = place.joinpath(*parts[:cut])
            files = [f for f in (base.with_suffix(".pyi"), base.with_suffix(".py"), base / "__init__.pyi", base / "__init__.py") if f.is_file()]
            for file in files:
                found = _python_def(file, parts[cut:], place, 0)
                if found:
                    return found
                home = home or f"{'.'.join(parts[:cut])}\t{file}"
    if home:
        module, file = home.split("\t")
        names = set(re.findall(r"^\s*(?:async def|def|class) (\w+)", Path(file).read_text(encoding="utf-8", errors="replace"), re.M))
        import difflib

        close = difflib.get_close_matches(parts[-1], names, 4, 0.6)
        return (f"{module} is installed, but {parts[-1]} is not in its source" + (f". Close names there: {', '.join(close)}." if close else ", so it may be misspelled or part of its compiled code.")
                + " Run a small test to be sure.")
    package = project.root / "node_modules" / parts[0]
    types = project.root / "node_modules" / "@types" / parts[0]
    for home in (types, package):
        for f in [*home.glob("*.d.ts"), *home.glob("dist/**/*.d.ts"), *home.glob("types/**/*.d.ts")][:200] if home.is_dir() else []:
            text = f.read_text(encoding="utf-8", errors="replace")
            m = re.search(rf"^[ \t]*(?:export )?(?:declare )?(?:default )?(?:function|class|interface|const|type) {re.escape(parts[-1])}\b[^\n]*(?:\n[^\n]*){{0,12}}", text, re.M)
            if m:
                return f"{f.name}:\n{m.group(0)[:1200]}"
    return f"{name} was not found in the project, in its installed packages or in Python itself. It may not exist or not be installed."


def _python_def(file: Path, want: list[str], place: Path, deep: int) -> str:
    try:
        tree = ast.parse(file.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError, ValueError):
        return ""
    if not want:
        names = [n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not n.name.startswith("_")]
        return f"Module {file.stem if file.stem != '__init__' else file.parent.name}: {(ast.get_docstring(tree) or '').strip()[:400]}\nDefines: {', '.join(names[:60])}"
    body = tree.body
    for i, name in enumerate(want):
        flat = [n for b in body for n in ([b] if not isinstance(b, (ast.If, ast.Try)) else [*b.body, *b.orelse])]
        node = next((n for n in flat if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == name), None)
        if node is None:
            for n in flat:                  # the name comes from another file of the same package
                if isinstance(n, ast.ImportFrom) and deep < 4 and any((a.asname or a.name) == name for a in n.names):
                    real = next(a.name for a in n.names if (a.asname or a.name) == name)
                    home = file.parent
                    for _ in range(n.level - 1):
                        home = home.parent
                    base = (home if n.level else place).joinpath(*(n.module or "").split(".")) if n.module else home
                    for f in (base.with_suffix(".pyi"), base.with_suffix(".py"), base / "__init__.py"):
                        if f.is_file() and f.resolve().is_relative_to(place.resolve()):
                            return _python_def(f, [real, *want[i + 1:]], place, deep + 1)
                if isinstance(n, ast.ImportFrom) and deep < 4 and n.module and any(a.name == "*" for a in n.names):
                    base = (file.parent if n.level else place).joinpath(*n.module.split("."))
                    for f in (base.with_suffix(".py"), base / "__init__.py"):
                        found = _python_def(f, want[i:], place, deep + 1) if f.is_file() and f.resolve().is_relative_to(place.resolve()) else ""
                        if found:
                            return found
            return ""
        if i == len(want) - 1:
            doc = (ast.get_docstring(node) or "").strip()
            init = next((m for m in node.body if isinstance(m, ast.FunctionDef) and m.name == "__init__"), None) if isinstance(node, ast.ClassDef) else node
            line = f"class {node.name}" if isinstance(node, ast.ClassDef) else ""
            if init is not None:
                args = ast.unparse(init.args)
                line = f"{line or ('async def ' if isinstance(init, ast.AsyncFunctionDef) else 'def ') + node.name}({args})" + (f" -> {ast.unparse(init.returns)}" if init.returns and not isinstance(node, ast.ClassDef) else "")
            methods = [m.name for m in node.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and not m.name.startswith("_")] if isinstance(node, ast.ClassDef) else []
            return f"{line[:1800]}" + (f"\n{doc[:900]}" if doc else "") + (f"\nMethods: {', '.join(methods[:50])}" if methods else "")
        body = node.body
    return ""


def _browser() -> Path | None:
    for base in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        for exe in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
            p = Path(os.environ.get(base) or "C:/none") / exe
            if p.is_file():
                return p
    return None


class _ProjectSite:
    """Serves one project folder to the page check as http://project.test. It is the browser's only way out, so a page reaches
    nothing else: no internet, no other program on this PC and no file outside the project."""

    def __init__(self, root: Path) -> None:
        import http.server
        import mimetypes

        root = root.resolve()
        missing = self.missing = []             # files the page asked for that are not there

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                url = urllib.parse.urlsplit(self.path)
                if url.scheme != "http" or url.hostname != "project.test":
                    self.send_error(403)
                    return
                name = urllib.parse.unquote(url.path).lstrip("/")
                if name == "favicon.ico":
                    self.send_response(204)
                    self.end_headers()
                    return
                try:
                    data = Project(root).inside(name).read_bytes()
                except (Refused, OSError):
                    missing.append(name)
                    self.send_error(404)
                    return
                self.send_response(200)
                kind = "text/javascript" if name.endswith((".js", ".mjs")) else mimetypes.guess_type(name)[0] or "application/octet-stream"
                self.send_header("Content-Type", f"{kind}; charset=utf-8" if kind.startswith("text/") else kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_CONNECT(self) -> None:
                self.send_error(403)

            def log_message(self, *_args: Any) -> None:
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True

    def __enter__(self) -> _ProjectSite:
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.server.shutdown()
        self.server.server_close()


def page_errors(page: Path, root: Path | None = None) -> list[str] | None:
    """Open a page out of sight in the browser that Windows already has, and return its script errors."""
    import subprocess
    import tempfile

    exe, root = _browser(), Path(root or page.parent).resolve()
    if exe is None:
        return []
    address = "http://project.test/" + urllib.parse.quote(page.resolve().relative_to(root).as_posix())
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, _ProjectSite(root) as site:
        said_path = Path(tmp) / "said.txt"
        try:
            # Into a file and not a pipe: helper programs of the browser would keep a pipe open after a timeout.
            with said_path.open("wb") as said_file:
                subprocess.run([str(exe), "--headless=new", "--disable-gpu", "--no-first-run", "--disable-extensions", "--disable-sync", f"--user-data-dir={tmp}\\profile",
                                "--virtual-time-budget=3000", f"--proxy-server=http://127.0.0.1:{site.port}", "--proxy-bypass-list=<-loopback>", "--enable-logging=stderr", "--dump-dom", address],
                               stdout=subprocess.DEVNULL, stderr=said_file, stdin=subprocess.DEVNULL, timeout=25, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired) as e:
            log.info("page not checked: %s", e)
            return None
        text = said_path.read_text(encoding="utf-8", errors="replace")
    out = [f"{name} is not in the project" for name in site.missing]
    for what, source, line in re.findall(r'CONSOLE[:(]\d+\)?\] "(.*?)", source: (\S*) \((\d+)\)', text, re.S):
        where = source.split("project.test/", 1)[-1]
        if re.search(r"Uncaught|SyntaxError", what):
            out.append(f"{what[:300]} ({where}, line {line})")
    return list(dict.fromkeys(out))[:6]


def same_failure(output: str) -> str:
    """What stays the same when nothing got better: no times, addresses or line numbers."""
    return re.sub(r"0x[0-9a-f]+|\d+(?:\.\d+)?", "#", output)[-1500:]


# ------------------------------------------------------------------ the model
class Model:
    """Replies from the local model, with the conversation kept short enough for its memory."""

    def __init__(self, name: str, ctx: int, stopped: Callable[[], bool], turn: Any = None) -> None:
        self.name, self.ctx, self.stopped, self.turn = name, ctx, stopped, turn
        self.used = 0
        self.thinks = "thinking" in self._can()

    def _can(self) -> list[str]:
        from openpronto.tools import pc_tools

        try:
            return list(pc_tools._ollama("/api/show", {"model": self.name}).get("capabilities") or [])
        except (OSError, ValueError):
            return []

    def reply(self, messages: list[dict], tools: list[dict] | None = None, schema: dict | None = None, think: bool = False, most: int = 5000, warmth: float = 0.2) -> dict:
        from openpronto.config import LLM

        body: dict[str, Any] = {"model": self.name, "messages": messages, "stream": True, "keep_alive": -1,
                                "options": {"num_ctx": self.ctx, "temperature": warmth, "num_predict": min(most, self.ctx // 2)}}
        if tools:
            body["tools"] = tools
        if schema:
            body["format"] = schema
        if self.thinks:
            body["think"] = think
        from openpronto.models import compute
        from openpronto.models.fit import fitter

        body = compute.final(fitter.apply(body))
        req = urllib.request.Request(f"{LLM.host.rstrip('/')}/api/chat", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        said, thought, calls, last = [], [], [], {}
        try:
            r = urllib.request.urlopen(req, timeout=600)
        except urllib.error.HTTPError as e:     # Ollama's own words say more than "Internal Server Error"
            try:
                why = json.loads(e.read())["error"]
            except (ValueError, KeyError, TypeError, OSError):
                why = str(e)
            raise RuntimeError(why) from e
        with r:
            for raw in r:
                if self.stopped():
                    break
                chunk = json.loads(raw)
                if chunk.get("error"):
                    raise RuntimeError(chunk["error"])
                m = chunk.get("message") or {}
                said.append(m.get("content") or "")
                thought.append(m.get("thinking") or "")
                calls += m.get("tool_calls") or []
                if chunk.get("done"):
                    last = chunk
        if self.turn is not None and last:
            self.turn.spoke(last)
        self.used = (last.get("prompt_eval_count") or 0) + (last.get("eval_count") or 0)
        text = re.sub(r"^.*?</think>", "", "".join(said), flags=re.S).strip()
        if not calls and tools:
            from openpronto.tools import pc_tools

            calls = pc_tools.calls_in_text(text, {t["function"]["name"] for t in tools})
            text = "" if calls else text
        return {"text": text, "calls": calls, "thought": "".join(thought).strip(), "cut": last.get("done_reason") == "length"}

    def shorten(self, messages: list[dict], keep: int = 6) -> bool:
        """When memory gets tight, old tool results and file texts become one line. The files are on disk and can be read again."""
        size = sum(len(str(m.get("content") or "")) + len(json.dumps(m.get("tool_calls") or "")) for m in messages)
        if max(self.used, size / 3.3) < self.ctx * 0.62:
            return False
        cut = False
        for m in messages[2:-keep]:
            if m.get("role") == "tool" and len(m["content"]) > 260:
                m["content"] = m["content"][:200].rstrip() + "\n[shortened; read it again if you need it]"
                cut = True
            for c in m.get("tool_calls") or []:
                args = c["function"].get("arguments")
                for k in ("content", "old_text", "new_text") if isinstance(args, dict) else ():
                    if isinstance(args.get(k), str) and len(args[k]) > 200:
                        args[k] = f"[{len(args[k].splitlines())} lines, now in the file]"
        return cut


# ------------------------------------------------------------------ the loop
def describe(name: str, args: dict) -> str:
    what = str(args.get("path") or args.get("query") or args.get("command") or args.get("name") or args.get("folder") or "")[:80]
    return {"read_file": f"Reading {what}", "search_text": f"Searching for {what}", "list_files": "Looking at the files", "write_file": f"Writing {what}",
            "edit_file": f"Editing {what}", "delete_file": f"Deleting {what}", "look_up": f"Looking up {what}", "use_skill": f"Opening the skill {what}", "run": f"Running {what}"}.get(name, name)


def _work(job: Job, model: Model, messages: list[dict], tools: list[dict], label: str, think: bool = False) -> str:
    """Let the model use the tools until it answers. Returns the answer."""
    from openpronto.tools import skill_library

    names, seen, nudged = {t["function"]["name"] for t in tools}, {}, False
    broken = 0
    for _round in range(MAX_ROUNDS):
        if job.stopped():
            return ""
        if model.shorten(messages):
            seen.clear()                    # what was cut may be read again
        try:
            # The same words again would only bring the same broken call again.
            got = model.reply(messages, skill_library.offered(tools), think=think, **({"warmth": 0.2 + 0.2 * broken} if broken else {}))
        except RuntimeError as e:
            # A tool call that isn't valid JSON ends the reply with an error. One bad call must not end the job.
            broken += 1
            log.info("reply could not be used: %s", e)
            if broken > 3 and job.before:
                return ""                   # what is on disk by now is checked like any other work, and a fix starts a new conversation
            if broken > 3 and re.search(r"invalid character|unexpected end of JSON|tool call|XML syntax", str(e)):
                raise RuntimeError(f"{model.name} kept writing tool calls that can't be read, so nothing was changed. Ask for a smaller part, or choose a stronger model for the Coder.") from e
            if broken > 3:
                raise
            messages.append({"role": "user", "content": "Your last tool call could not be read, because its arguments were not valid JSON. Send it again. For a long text, make the change in smaller parts."})
            continue
        broken = 0
        if job.stopped():
            return ""
        job.step("thought", got["thought"] or (got["text"] if got["calls"] else ""))
        if not got["calls"]:
            if got["cut"]:
                messages += [{"role": "assistant", "content": got["text"][-500:]}, {"role": "user", "content": "That was too long and got cut off. Make the file in smaller parts: write the first part with write_file, then add to it with edit_file."}]
                continue
            changed = bool(job.before)
            if "run" in names and changed and not job.runs and not nudged and any(p.suffix.lower() in {".py", ".js", ".mjs", ".cjs"} for p in job.before) and not job.denied:
                nudged = True
                messages += [{"role": "assistant", "content": got["text"]},
                             {"role": "user", "content": "You have not run anything since your last change. Run the tests, or the program itself in a way that ends, and look at the output. Then answer."}]
                continue
            return got["text"]
        for c in got["calls"]:              # some models send the arguments as text, or as something else entirely
            args = c["function"].get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            c["function"]["arguments"] = args if isinstance(args, dict) else {}
        messages.append({"role": "assistant", "content": got["text"], "tool_calls": [{"function": {"name": c["function"]["name"], "arguments": c["function"].get("arguments") or {}}} for c in got["calls"]]})
        for c in got["calls"]:
            name, args = c["function"]["name"], c["function"]["arguments"]
            job.say(f"{label}: {describe(name, args)}")
            began = time.perf_counter()
            same = (name, json.dumps(args, sort_keys=True, default=str), len(job.runs), tuple(sorted((str(p), p.stat().st_mtime_ns if p.is_file() else 0) for p in job.before)))
            seen[same] = seen.get(same, 0) + 1
            if name not in names:
                result = f"There is no tool called {name} here."
            elif seen[same] > 1 and name != "run":
                result = "You did exactly this already and nothing has changed since, so the result is the same. Do the next thing, or answer."
            else:
                result = job.use(name, args)
            job.step("tool", describe(name, args), f"{name} {json.dumps(args, ensure_ascii=False, default=str)[:1500]}\n\n{result}", (time.perf_counter() - began) * 1000,
                     not re.match(r"Not done|There is no (?:file|tool)|The user (?:said|did)", result) and "It failed (" not in result[:300])
            messages.append({"role": "tool", "tool_name": name, "content": result})
            if max(seen.values()) > 3:
                return got["text"]
    return ""


def only_a_fix(request: str) -> bool:
    """Whether the request is to put something right, and asks for nothing new."""
    return bool(_FIX.search(request)) and not _NEW.search(request)


def is_question(request: str) -> bool:
    return bool(_QUESTION.search(request)) and not _CHANGES.search(re.sub(r"^\W*(?:can you|could you|please)\W+", "", request, flags=re.I))


def _about(job: Job, ctx: int, tests: str, state: str, earlier: str) -> str:
    p = job.project
    git = git_info.one_line(p.root)
    parts = [f"Project folder: {p.root}", f"Files and what they define:\n{p.map(int(ctx * 0.9), job.request)}", p.rules(), f"({git})" if git else "",
             f"Tests: {tests} ({state})" if tests else "The project has no tests yet.", f"Earlier in this project:\n{earlier}" if earlier else ""]
    return "\n\n".join(x for x in parts if x)


def _make_plan(job: Job, model: Model, about: str, tests: str) -> tuple[bool, list[dict]]:
    advice = ("The last step makes sure the tests cover the new behavior." if tests else
              "If you build something new in Python or JavaScript, the last step adds a small test file (unittest in Python, node:test in JavaScript).")
    got = model.reply([{"role": "user", "content": PLAN.format(request=job.request, about=about, most=MAX_STEPS, tests=f"{advice} {FIX_PLAN}" if only_a_fix(job.request) else advice)}], schema=PLAN_SCHEMA, most=1500)
    try:
        data = json.loads(got["text"])
    except ValueError:
        data = {}
    steps = [{"do": s["do"].strip()[:500], "files": [str(f) for f in s.get("files") or []][:8]} for s in data.get("steps") or [] if isinstance(s, dict) and str(s.get("do") or "").strip()]
    return bool(data.get("question")) and not steps, steps[:MAX_STEPS] or [{"do": job.request, "files": []}]


def _files_for(job: Job, names: list[str], room: int) -> str:
    out = []
    for n in names:
        try:
            p = job.project.inside(n)
            if p.is_file() and p.suffix.lower() in TEXT:
                text = job.read(n, limit=6000)
                if len(text) <= room:
                    out.append(text)
                    room -= len(text)
        except (Refused, OSError):
            continue
    return "These files as they are now:\n\n" + "\n\n".join(out) if out else ""


def _changes(job: Job, room: int) -> str:
    """The job's changes as a diff, for the reviewer."""
    import difflib

    out = []
    for p, was in sorted(job.before.items()):
        now = job.project.read(p) if p.is_file() else ""
        if was and now != was:
            lines = difflib.unified_diff(was.splitlines(), now.splitlines(), f"{job.project.name(p)} before", f"{job.project.name(p)} now", lineterm="", n=2)
            out.append("\n".join(lines))
    text = "\n\n".join(out)
    return f"What was changed in files that were there before:\n\n{text[:room]}\n\n" if text else ""


REVIEW = """You review a colleague's finished work before the user gets it. You did not write it, so take nothing for granted.

The user asked:
{request}

{changes}{files}

The project also has these files, which were not changed (that is not a gap by itself): {others}

The checks: {seen}

Go through the request point by point: every command, name, output text, error case and file it mentions, and what naturally belongs to it (after a rename, the documentation too).
If a mistake was fixed, one of the points is whether the same mistake can still happen another way: the function called with other arguments or with keyword arguments, called twice, with nothing in it, or the same mistake in the code next to it.
For each point say whether the code above really does it. Read the code for each one, and trace what it does with a normal input and with a wrong one: nothing, zero, a negative number, one too many.
{extra}The verdict is "gap" as soon as something is missing, wrong or could still go wrong, and "fine" only when nothing is left to do."""
REVIEW_SCHEMA = {"type": "object", "properties": {"points": {"type": "array", "maxItems": 12, "items": {"type": "object", "properties": {
    "asked": {"type": "string"}, "what_the_code_does": {"type": "string"}, "verdict": {"type": "string", "enum": ["fine", "gap"]}}, "required": ["asked", "what_the_code_does", "verdict"]}}}, "required": ["points"]}


def _review(job: Job, model: Model, request: str, seen: str) -> list[str]:
    """What the request asks for and the finished code doesn't do, seen with fresh eyes."""
    names = [n for n, _a, _r, kind in job.summary() if kind != "deleted"]
    files = _files_for(job, names, int(model.ctx * 1.7))
    if not files:
        return []
    known, lost = _mentions(job), job.lost_cases()
    gone = "\n\nThe code decided on these texts before or during the work, and does not any more: " + ", ".join(map(repr, lost[:12])) \
        + ". Make each one a point. It is a gap, unless the user asked to take it out or the code does the same in another way." if lost else ""
    others = [n for n in map(job.project.name, job.project.files()) if n not in names]
    asked = REVIEW.format(request=request, changes=_changes(job, 5000), files=files + known + gone, others=", ".join(others[:60]) or "none", seen=seen or "none ran", extra=FIX_REVIEW if only_a_fix(request) else "")
    try:
        got = model.reply([{"role": "user", "content": asked}], schema=REVIEW_SCHEMA, most=1800)
    except (RuntimeError, OSError) as e:
        log.info("no review: %s", e)            # the work itself is done and checked
        return []
    try:
        points = json.loads(got["text"]).get("points") or []
    except (ValueError, AttributeError):
        return []
    open_points = [f"{p.get('asked')}: {p.get('what_the_code_does')}" for p in points if isinstance(p, dict) and p.get("verdict") == "gap"]
    job.step("check", "Review of the finished work: " + (f"{len(open_points)} of {len(points)} points are open" if open_points else f"all {len(points)} points are done"),
             "\n".join(f"{'OPEN' if p.get('verdict') == 'gap' else 'done'}: {p.get('asked')}: {p.get('what_the_code_does')}" for p in points if isinstance(p, dict)), ok=not open_points)
    return open_points


_WANTS_TESTS = re.compile(r"\b(?:write|add|create|make|include|with)\b[^.\n?]{0,40}?(?<!the )(?<!these )(?<!those )(?<!all )\b(?:tests|(?:a|one|another|unit) (?:unit |new )?test)\b"
                          r"(?! (?:pass|run|work|fail|green|data|server|page|form|file|user|project|button|folder))", re.I)
_NO_TESTS = re.compile(r"\b(?:no|without|skip)(?: (?:any|more|new|extra|the|adding|writing))* tests?\b"
                       r"|\b(?:don't|do not|not to|never)\b (?:\w+ )?(?:add|write|create|make|include|need|want|touch|change)\b[^.\n]{0,15}\btests?\b", re.I)
_ONE_TEST = re.compile(r"^\s*(?:async )?def test\w*|\b(?:it|test)(?:\.\w+)?\s*\(\s*['\"`]|^\s*func Test\w+|#\[test\]|@Test\b", re.M)


def tests_missing(job: Job, request: str) -> bool:
    """The user asked for tests, and no file has more of them than before. Small models say they wrote some when they didn't."""
    if not _WANTS_TESTS.search(request) or _NO_TESTS.search(request):
        return False
    return not any(p.is_file() and len(_ONE_TEST.findall(job.project.read(p))) > len(_ONE_TEST.findall(was or "")) for p, was in job.before.items())


def _add_tests(job: Job, model: Model, request: str, brief: Callable, tools: list[dict], tests: str, passed_before: bool | None, now: tuple[str, str]) -> tuple[str, str]:
    """The code is right and the tests that were asked for are still missing: a round for them alone. Tests that stay red are taken out again."""
    kept, trouble = job.as_now(), ""
    for _ in range(2):
        job.made.clear()
        _work(job, model, brief("The code is finished and works. Only the tests the user asked for are missing. Read the code they are for and the file that holds the tests now, "
                                "then add them to that file. Work out by hand what each test should expect. Change no other code." + (f"\n\nYour last try did not work:\n{trouble}" if trouble else "")),
              tools, "Writing the tests")
        problem, seen = _prove(job, tests, passed_before)
        if not problem and not tests_missing(job, request):
            job.step("check", "The tests that were asked for are there", seen)
            return problem, seen
        trouble = problem or "No test was added. Call the tool that changes the file."
        if job.stopped():
            break
    job.back_to(kept)
    return now


def _mentions(job: Job) -> str:
    """Where names that are gone from the code still stand in the project."""
    gone: set[str] = set()
    for p, was in job.before.items():
        now = job.project.glance(p) if p.is_file() else ""
        gone |= set(defined(was, p.suffix.lower())) - set(defined(now, p.suffix.lower()))
    gone = {g for g in gone if len(g) > 2 and not any(g in defined(job.project.glance(f), f.suffix.lower()) for f in job.project.files() if f.suffix.lower() in CODE)}
    out = []
    for g in sorted(gone)[:6]:
        found = job.search(rf"\b{re.escape(g)}\b")
        if not found.startswith("Nothing"):
            out.append(f"{g} is no longer defined, but these places still name it:\n{found[:800]}")
    return "\n\n" + "\n\n".join(out) if out else ""


_NOT_PROVEN = ("no tests were found", "was not allowed to run")


def _state(job: Job) -> dict:
    return {p: p.stat().st_mtime_ns if p.is_file() else 0 for p in job.before}


def _prove(job: Job, tests: str, passed_before: bool | None) -> tuple[str, str]:
    """(what is wrong or "", what was seen)."""
    wrong = job.leftovers()
    if wrong:
        return "These files can't run:\n" + "\n".join(wrong), "an error in the code"
    wrong = job.pages()
    if wrong:
        return "The page has errors when it opens, so it can't run:\n" + "\n".join(wrong), "an error on the page"
    if not tests:
        return "", "the page opens without errors" if job.opened else ""
    out = job.run(tests, TEST_SECONDS)
    if job.runs and job.runs[-1][1]:
        if re.search(r"\bRan 0 tests\b|\bno tests ran\b|^\D*tests 0$", out, re.M):
            return "", "no tests were found"
        return "", f"`{tests}` passes"
    if tests in job.denied:
        return "", f"`{tests}` was not allowed to run"
    return f"The tests fail. {out}", f"`{tests}` fails" + (" and failed before too" if passed_before is False else "")


def run(request: str, root: Path, model_name: str, ctx: int, ask_user: Callable[[str], bool], stopped: Callable[[], bool] = lambda: False,
        say: Callable[[str], None] = lambda _t: None, turn: Any = None, earlier: str = "", offers: list[dict] | None = None,
        guide: str = "") -> tuple[str, dict]:
    """Do one request in the project at ``root``. Returns the answer for the user and a report."""
    job = Job(Project(root), request, ask_user, stopped, say, turn)
    look = READING + [LOOK_UP] + (offers or [])
    model = Model(model_name, ctx, stopped, turn)
    report: dict[str, Any] = {"question": False, "steps": 0, "fixes": 0, "proof": "", "passed": None, "files": []}
    say("Looking at the project")
    job.old_tests = {f for f in job.project.files() if _TEST_FILE.search("/" + job.project.name(f))}
    tests = job.project.test_command()
    question = is_question(request)
    passed_before: bool | None = None
    state = "not run yet"
    if tests and not question:
        say("Running the tests as they are now")
        first = job.run(tests, TEST_SECONDS)
        passed_before = bool(job.runs and job.runs[-1][1])
        state = "they pass now" if passed_before else "not all pass now" if job.runs else "could not be run"
        job.step("check", f"Before the work: {tests}: {state}", first)
        job.runs.clear()
    about = _about(job, ctx, tests, state, earlier) + (f"\n\n{guide}" if guide else "")
    steps: list[dict] = []
    if not question:
        say("Planning")
        question, steps = _make_plan(job, model, about, tests)
    system = {"role": "system", "content": SYSTEM}
    if question:
        report["question"] = True
        answer = _work(job, model, [system, {"role": "user", "content": f"{about}\n\nQuestion about this project:\n{request}\n\nRead the code you need and answer from it, naming the files. Don't change anything."}],
                       look + [RUN], "Reading")
        return answer or "I couldn't find an answer in the project.", report

    report["steps"] = len(steps)
    if len(steps) > 1:
        job.step("check", "The plan", "\n".join(f"{i}. {s['do']}" for i, s in enumerate(steps, 1)))
    notes: list[str] = []
    problem = seen = unproven = ""
    proven: dict = {}
    for i, s in enumerate(steps, 1):
        if stopped():
            break
        label = f"Step {i} of {len(steps)}" if len(steps) > 1 else "Working"
        last_step = i == len(steps)

        def brief(extra: str = "", i: int = i, s: dict = s) -> list[dict]:
            plan = "\n".join(f"{'[done]' if n < i else '[now] ' if n == i else '[later]'} {n}. {one['do']}" for n, one in enumerate(steps, 1))
            files = [job.project.name(p) for p in job.before if p.is_file()] if extra else []
            parts = [_about(job, ctx // 2 if i > 1 or extra else ctx, tests, state, earlier), guide, f"The user's request:\n{request}", f"The plan:\n{plan}" if len(steps) > 1 else "",
                     "Done so far:\n" + "\n".join(notes) if notes else "", _files_for(job, [*dict.fromkeys([*s["files"], *files])], int(ctx * 1.1)), extra,
                     f"Do step {i} now, and only that one: {s['do']}" if len(steps) > 1 and not extra else "Do it now." if not extra else ""]
            return [system, {"role": "user", "content": "\n\n".join(p for p in parts if p)}]

        messages = brief()
        job.made.clear()
        said = _work(job, model, messages, look + WRITING + [RUN], label)
        tests = job.project.test_command()
        failures: list[str] = []
        reviews, broken, looked_at = 0, 0, {}
        finished, open_points = "", []
        passing: dict[Path, str | None] | None = None       # the files as they were when everything passed, before the review
        while not stopped() and job.before:
            say(f"{label}: checking")
            problem, seen = _prove(job, tests, passed_before)
            proven = _state(job)
            unproven = problem
            # Half-way, only what worked before has to work; a test written first may still fail.
            if problem and not last_step and passed_before is not True and "can't run" not in problem:
                problem = ""
            job.step("check", seen or "Nothing to run a check with", problem, ok=not problem)
            if problem and passing is not None:
                broken += 1
                if broken > 1 or len(failures) >= MAX_FIXES:
                    # A review can be wrong. Work that passed is worth more than a change that breaks it and can't be repaired.
                    job.back_to(passing)
                    problem, seen = _prove(job, tests, passed_before)
                    proven, unproven = _state(job), problem
                    job.step("check", "Went back to the version that passed", problem, ok=not problem)
                    said = finished + "\n\nA second look had a remark, but changing that broke the checks, so I went back to the version that passed. The remark was: " + "; ".join(open_points)[:500]
                    break
            # Looked at once more after a change that came from a review: a small model can lose one thing while adding another.
            if not problem and last_step and reviews < MAX_REVIEWS and looked_at != _state(job):
                reviews, broken, looked_at = reviews + 1, 0, _state(job)
                say("Reviewing the result")
                open_points = _review(job, model, request, seen)
                if tests_missing(job, request):
                    open_points.insert(0, "Tests: the user asked for tests, and no test was added. Write them in the test file now")
                if open_points and not stopped():
                    report["fixes"] += 1
                    job.made.clear()
                    if seen and not seen.endswith(_NOT_PROVEN):
                        passing, finished = job.as_now(), said
                    said = _work(job, model, brief("A review of the finished work says these points of the request are not done:\n" + "\n".join(f"- {x}" for x in open_points)
                                                   + "\n\nCheck each one in the code. Change what is really missing or wrong, and nothing that is already right. Try it with run the way the user would."),
                                 look + WRITING + [RUN], "Finishing") or said
                    continue
            if not problem or len(failures) >= MAX_FIXES:
                break
            now = same_failure(problem)
            if failures.count(now) >= 2:
                break                       # tried twice and nothing moved
            stuck = now in failures
            failures.append(now)
            report["fixes"] += 1
            before_fix = {p: p.stat().st_mtime_ns for p in job.before if p.is_file()}
            again = f"I checked your work, and it is not right yet.\n\n{problem}\n\nFind the cause first. Then fix the code."
            if stuck or len(failures) == MAX_FIXES:
                messages = brief(again + " Earlier tries did not help, so read the code again and think about what else could be wrong.")
            else:
                messages += [{"role": "assistant", "content": said or "Done."}, {"role": "user", "content": again}]
            said = _work(job, model, messages, look + WRITING + [RUN], f"{label}: fixing", think=stuck or len(failures) == MAX_FIXES) or said
            if before_fix == {p: p.stat().st_mtime_ns for p in job.before if p.is_file()} and stuck:
                break
        if last_step and not problem and job.before and not stopped() and tests_missing(job, request):
            problem, seen = _add_tests(job, model, request, brief, look + WRITING + [RUN], tests, passed_before, (problem, seen))
            proven = _state(job)
        if said:
            notes.append(f"{i}. {said[:400]}")
        if problem and not last_step and "can't run" in problem:
            break                           # nothing good can be built on code that does not even start
    if not (problem or unproven) and proven != _state(job):
        seen = ""                           # stopped after more changes, so the last check says nothing about them
    problem = problem or unproven           # what was let through half-way still counts when the work ends there
    files = job.summary()
    report |= {"files": files, "proof": seen, "passed": not problem if seen and not seen.endswith(_NOT_PROVEN) else None, "tests": tests, "changed": bool(files), "problem": problem,
               "tests_missing": bool(files) and tests_missing(job, request)}
    answer = _closing(job, model, request, notes, files, seen, problem)
    return answer + footer(report, stopped()), report


def _closing(job: Job, model: Model, request: str, notes: list[str], files: list, seen: str, problem: str) -> str:
    if job.stopped():
        return "Stopped."
    if len(notes) == 1 and not problem:
        return notes[0].split(" ", 1)[1]
    facts = "\n".join(f"- {n} ({kind}, +{a} -{r})" for n, a, r, kind in files) or "- no files changed"
    got = model.reply([{"role": "user", "content": f"The user asked:\n{request}\n\nWhat was done:\n" + ("\n".join(notes) or "-") + f"\n\nFiles:\n{facts}\n\nChecks: {seen or 'none'}"
                        + (f"\nStill wrong:\n{problem[:1500]}" if problem else "") +
                        "\n\nWrite the message to the user: two to four short sentences on what works now and how to use it"
                        + (", and first of all what does not work yet." if problem else ".") + " Use only the facts above. No headings, and don't list the files."}], most=500)
    return got["text"] or "Done."


def footer(report: dict, stopped: bool = False) -> str:
    """What changed and what was proven, from the disk and the checks, whatever the model wrote."""
    out = []
    if report["files"]:
        out.append("**Files**\n" + "\n".join(f"- `{n}` {kind}, +{a} \u2212{r}" for n, a, r, kind in report["files"][:20]) + (f"\n- and {len(report['files']) - 20} more" if len(report["files"]) > 20 else ""))
    if report["proof"] and report["passed"]:
        out.append(f"**Checked:** {report['proof']}" + (f", after {report['fixes']} fix{'es' if report['fixes'] != 1 else ''}" if report["fixes"] else "") + ".")
    elif report["proof"] and report["passed"] is None:
        out.append(f"**Not checked:** {report['proof']}.")
    elif report["proof"]:
        out.append(f"**Not finished:** {report['proof']}.")
    elif report["files"] and not stopped:
        out.append("**Not checked by a test.** The project has none, so try it yourself.")
    if report.get("tests_missing"):
        out.append("**Not done:** you asked for tests, and none was added. Ask me again for just the tests.")
    if not report["files"] and not report["question"]:
        out.append("No files were changed.")
    return "\n\n" + "\n\n".join(out) if out else ""


# ------------------------------------------------------------------ which model
def advice(model: str, installed: list[str]) -> str:
    """What to tell a user whose Coder would work with a model that did badly in our tests, or one that was never tested."""
    from openpronto.tools import pc_tools

    if pc_tools._match_installed(BEST_TESTED, [model]) or any(pc_tools._match_installed(BEST_TESTED, [m]) for m in installed):
        return ""
    return (f"{model} is not a strong choice for this. In our tests {BEST_TESTED} finished 36 of 36 small jobs, and an 8B model 6 of 24. "
            f"If your graphics card has room for it (8 GB download), add {BEST_TESTED} under Tools & MCP.")


def pick_model(chosen: str = "", installed: list[str] | None = None) -> tuple[str, int]:
    """(model, context) for a coding job: the one the user picked for the Coder or for coding, else the one that did best in our tests, else Pronto's own."""
    from openpronto.tools import pc_tools

    installed = sorted(pc_tools.installed_models() if installed is None else installed)
    for_coding = pc_tools.routing_settings().get("coding_model") or ""
    if for_coding == pc_tools.DEFAULT_CODING_MODEL:
        for_coding = ""                         # nobody chose it, and it is too small for this work
    for want in (chosen, for_coding, BEST_TESTED):
        hit = pc_tools._match_installed(want, installed) if want else None
        if hit:
            return hit, max(8192, pc_tools.effective_ctx())
    return pc_tools.chat_model(), max(8192, pc_tools.effective_ctx())
