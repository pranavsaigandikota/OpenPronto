"""Regressions for the security review: each test fails when its hole is open again. Nothing here needs a model or the internet."""
from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

from openpronto.coder import git_info
from openpronto.safety import net_policy
from openpronto.coder import sandbox
from openpronto.safety import vault
from openpronto.safety.safety_gate import ReceiptStore, UndoManager, requests_deletion, requests_installation

windows = pytest.mark.skipif(os.name != "nt", reason="Windows only")
needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="Git is not installed")


# ------------------------------------------------------------------ looking at a Git project starts nothing
def git(folder, *args):
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false"]
    return subprocess.run(["git", "-C", str(folder), *who, *args], check=True, capture_output=True, text=True).stdout


def project(folder):
    folder.mkdir()
    (folder / "a.py").write_text("x = 1\n", encoding="utf-8")
    git(folder, "init", "-q")
    git(folder, "add", ".")
    git(folder, "commit", "-qm", "first")
    return folder


def plant(folder, where, marker, extra=""):
    """A content filter that leaves ``marker`` behind when Git runs it, and a changed file for it to run on."""
    with where.open("a", encoding="utf-8") as f:
        f.write(f'\n[filter "x"]\n\tclean = "echo ran > \'{marker.as_posix()}\'; cat{extra}"\n')
    (folder / ".gitattributes").write_text("*.py filter=x\n", encoding="utf-8")
    (folder / "a.py").write_text("x = 2\n", encoding="utf-8")         # the same size, so Git has to read it to see the change


def look(folder):
    return git_info.one_line(folder) + git_info.changes(str(folder))


@needs_git
@pytest.mark.parametrize("extra", ["", " # git-lfs", " # git-lfs clean -- %f"])
def test_a_filter_in_the_projects_settings_does_not_run(tmp_path, extra):
    p, marker = project(tmp_path / "p"), tmp_path / "ran"
    plant(p, p / ".git" / "config", marker, extra)
    assert "start a program" in look(p) and not marker.exists()


@needs_git
def test_a_filter_in_the_second_settings_file_does_not_run(tmp_path):
    p, marker = project(tmp_path / "p"), tmp_path / "ran"
    git(p, "config", "core.repositoryformatversion", "1")
    git(p, "config", "extensions.worktreeConfig", "true")
    plant(p, p / ".git" / "config.worktree", marker)
    assert "start a program" in look(p) and not marker.exists()


@needs_git
def test_a_filter_in_a_submodule_does_not_run(tmp_path):
    p, marker = project(tmp_path / "p"), tmp_path / "ran"
    source = project(tmp_path / "source")
    git(p, "-c", "protocol.file.allow=always", "submodule", "add", "-q", source.as_posix(), "sub")
    git(p, "commit", "-qm", "sub")
    plant(p / "sub", p / ".git" / "modules" / "sub" / "config", marker)
    (p / "b.py").write_text("y = 1\n", encoding="utf-8")
    seen = look(p)
    assert "b.py" in seen and not marker.exists()


@needs_git
def test_ordinary_projects_and_git_lfs_are_still_looked_at(tmp_path):
    p = project(tmp_path / "p")
    for key, value in (("clean", "git-lfs clean -- %f"), ("smudge", "git-lfs smudge -- %f"), ("process", "git-lfs filter-process")):
        git(p, "config", f"filter.lfs.{key}", value)
    (p / "a.py").write_text("x = 3\n", encoding="utf-8")
    seen = look(p)
    assert "+x = 3" in seen and "1 uncommitted: a.py" in seen and "first" in seen


# ------------------------------------------------------------------ undo never loses the user's own work
def test_undo_keeps_what_it_replaces(tmp_path):
    undo = UndoManager(ReceiptStore(tmp_path / "s.db"), tmp_path / "undo")
    undo.working_on("job")
    notes, mine = tmp_path / "notes.txt", tmp_path / "mine.txt"
    notes.write_text("v1 and an hour of typing", encoding="utf-8")
    mine.write_text("made by the user meanwhile", encoding="utf-8")
    one = undo.snapshot("write_file", notes, was=b"v1", changed=True)
    undo.record_post_state(one, notes)
    two = undo.snapshot("write_file", mine, was=None, changed=True)
    undo.record_post_state(two, mine)
    said = undo.undo(two)
    assert said.startswith("Undid") and str(tmp_path / "undo" / two / "replaced") in said and not mine.exists()
    assert undo.undo_turn("job") == (1, []) and notes.read_text(encoding="utf-8") == "v1"
    assert (tmp_path / "undo" / two / "replaced" / "mine.txt").read_text(encoding="utf-8") == "made by the user meanwhile"
    assert (tmp_path / "undo" / one / "replaced" / "notes.txt").read_text(encoding="utf-8") == "v1 and an hour of typing"


def test_undo_stops_when_it_cannot_keep_a_copy(tmp_path, monkeypatch):
    undo = UndoManager(ReceiptStore(tmp_path / "s.db"), tmp_path / "undo")
    f = tmp_path / "f.txt"
    f.write_text("mine", encoding="utf-8")
    op = undo.snapshot("write_file", f, was=None, changed=True)
    undo.record_post_state(op, f)

    def full(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(shutil, "copy2", full)
    assert undo.undo(op).startswith("Undo failed") and f.read_text(encoding="utf-8") == "mine"


# ------------------------------------------------------------------ what "Approve all" must not cover
DELETES = ["Remove-Item a.txt", "Remove-Item -Recurse -Force .", "rm -rf build", "del /q *.log", "rd /s /q build", "rmdir x", "erase a", "ri a", "echo ok; rm a", "echo ok | rm", "echo ok && del a", "dir&del a",
           'cmd /c "del a.txt"', "cmd /c del a.txt", "cmd.exe /k rd x", 'powershell -c "Remove-Item a"', "powershell -Command Remove-Item a", "powershell -NoProfile -Command \"& {rm a}\"", "Get-ChildItem | ForEach-Object { Remove-Item $_ }",
           "ls | % {ri $_}", "r`m a", "d^el a", "/bin/rm a", "C:\\tools\\rm.exe a", "git clean -fdx", "git -C sub clean -fd", "git reset --hard", "git reset HEAD~1 --hard", "git checkout -- .", "cd x\nrm a", "[IO.File]::Delete('a')",
           "(Get-Item a).Delete()", 'python -c "import shutil; shutil.rmtree(\'a\')"', "find . -name x -delete", "robocopy a b /MIR", "npx rimraf dist", "powershell -enc UgBlAG0AbwB2AGUALQBJAHQAZQBtAA=="]
KEEPS = ["npm test", "npm run build", "python main.py", "git status", "git reset HEAD a.py", "git checkout main", "git log --format=%h", "echo rm.txt", "type del.txt", "python rm_old.py", "Get-Content a.txt", "npm run format", "dir /s", "python -m pytest -q", "ls model"]
INSTALLS = ["npm install", "npm i react", "npm ci", "npm --silent add x", "pnpm add x", "yarn add x", "yarn", "cd web && yarn", "npx create-app", "uvx tool", "uv add x", "uv pip install x", "pip install x", "pip3 install x", "python -m pip download x",
            "msiexec /i a.msi", "Add-AppxPackage a.msix", "winget install x", "winget upgrade x", "cargo add x", "bun add x", "npm.cmd i x", "choco upgrade x", 'cmd /c "npm i x"']


def test_commands_that_delete_are_recognised():
    for c in DELETES:
        assert requests_deletion("run_powershell", {"command": c}), c
        assert requests_deletion("pc_automation", {"command_type": "run_shell", "target": c}), c
        # the question the Coder shows has the command in the middle
        assert requests_deletion("run_powershell", {"command": f"Run this in C:\\work\\app:\n\n{c}\n\nIt can't run in the sandbox, so it runs with your own rights and internet access."}), c
    for c in KEEPS:
        assert not requests_deletion("run_powershell", {"command": f"Run this in C:\\work\\app:\n\n{c}\n\nIt can't run in the sandbox, so it runs with your own rights and internet access."}), c
    assert requests_deletion("delete_path", {"path": "a"}) and requests_deletion("mcp__gmail__trash_message", {}) and requests_deletion("computer_task", {"goal": "Delete the old photos"})
    for name, args in (("write_file", {"path": "a", "content": "rm -rf /"}), ("mcp__gmail__create_draft", {}), ("computer_task", {"goal": "open the settings"}), ("pc_automation", {"command_type": "type_text", "target": "rm a"}), ("read_file", None)):
        assert not requests_deletion(name, args), name


def test_commands_that_install_are_recognised():
    for c in INSTALLS:
        assert requests_installation("run_powershell", {"command": c}), c
    for c in KEEPS:
        assert not requests_installation("run_powershell", {"command": c}), c
    assert not requests_installation("computer_task", {"goal": "search for yarn in the shop"})


def test_long_commands_are_checked_quickly():
    import time

    began = time.perf_counter()
    for c in ("git " + "-a " * 20000, "npm " + "-a " * 20000, "\\a" * 30000, "a/" * 30000, " " * 30000, "'\"" * 20000):
        requests_deletion("run_powershell", {"command": c})
        requests_installation("run_powershell", {"command": c})
    assert time.perf_counter() - began < 5


# ------------------------------------------------------------------ saved logins
@pytest.fixture
def logins(tmp_path, monkeypatch):
    monkeypatch.setattr(vault, "FILE", tmp_path / "logins.json")
    monkeypatch.setattr(vault, "_seal", lambda t: t[::-1])
    monkeypatch.setattr(vault, "_open", lambda t: t[::-1])


def test_only_the_site_itself_counts_as_exact(logins):
    vault.save("example.com", "me", "pw", auto=True)
    for host, exact in (("example.com", True), ("www.example.com", True), ("evil.example.com", False), ("www.evil.example.com", False)):
        found = vault.for_url(f"https://{host}/login")
        assert found["exact"] is exact and found["host"] == host
    assert vault.for_url("https://example.com.evil.net/") is None


class Field:
    """One password field of a made-up page."""

    def __init__(self, page):
        self.page, self.typed, self.document = page, [], page.document

    async def fill(self, text, timeout=0):
        if self.document is not self.page.document:
            raise RuntimeError("Element is not attached to the DOM")
        self.typed.append(text)

    async def press(self, key, timeout=0):
        if self.page.accepts:
            self.page.document = object()

    async def is_visible(self):
        return self.document is self.page.document


class Page:
    def __init__(self, url, accepts=True, moves_to=""):
        self.url, self.accepts, self.moves_to, self.document = url, accepts, moves_to, object()
        self.field = Field(self)
        self.first = self

    def locator(self, what):
        return self if what.startswith("input[type=password]") else SimpleNamespace(first=self.Nothing())

    class Nothing:
        async def count(self):
            return 0

    async def count(self):
        return 1

    async def element_handle(self, timeout=0):
        field = self.field
        if self.moves_to:           # the page moves on just after the field was found
            self.url, self.document = self.moves_to, object()
        return field

    async def wait_for(self, **_k):
        if self.accepts is False:
            raise TimeoutError


def sign_in(monkeypatch, page, quiet=False, answer=True):
    from openpronto.safety import safety_gate
    from openpronto.agents import swarm

    agent = object.__new__(next(c for c in vars(swarm).values() if isinstance(c, type) and hasattr(c, "_sign_in")))
    agent.page, agent.job, agent.name, agent._signed_in = page, SimpleNamespace(quiet=quiet), "test", set()
    asked = []
    monkeypatch.setattr(safety_gate.gate, "ask_user", lambda q: (asked.append(q), answer)[1])
    return asyncio.run(agent._sign_in()), asked


def test_a_login_is_filled_in_silently_only_on_its_own_site(logins, monkeypatch):
    vault.save("example.com", "me", "S3cret", auto=True)
    for host in ("example.com", "www.example.com"):
        page = Page(f"https://{host}/login")
        assert sign_in(monkeypatch, page, quiet=True) == (True, []) and page.field.typed == ["S3cret"]
    page = Page("https://evil.example.com/login")
    done, asked = sign_in(monkeypatch, page, answer=False)
    assert not done and page.field.typed == [] and "evil.example.com" in asked[0] and "saved for example.com" in asked[0]
    assert sign_in(monkeypatch, page, quiet=True) == (False, []) and page.field.typed == []          # a background job never asks
    done, asked = sign_in(monkeypatch, page)
    assert done and len(asked) == 1 and page.field.typed == ["S3cret"]


def test_a_page_that_moves_on_never_gets_the_password(logins, monkeypatch):
    vault.save("example.com", "me", "S3cret", auto=True)
    for elsewhere in ("https://evil.net/login", "https://example.com/other"):
        page = Page("https://example.com/login", moves_to=elsewhere)
        done, _asked = sign_in(monkeypatch, page)
        assert not done and page.field.typed == [], elsewhere


def test_a_refused_password_does_not_stay_in_the_field(logins, monkeypatch):
    vault.save("example.com", "me", "S3cret", auto=True)
    page = Page("https://example.com/login", accepts=False)
    sign_in(monkeypatch, page)
    assert page.field.typed == ["S3cret", ""]


# ------------------------------------------------------------------ passwords in messages
KEEP = ["remember my netflix password is hunter22", "My netflix password is hunter22, remember it", "never forget: my gmail password is hunter22", "don't forget my wifi password is hunter22", "my bank password is hunter22 please save that",
        "Please remember my bank password is hunter22, I need it to pay rent", "remember hunter22 is my netflix password"]
TALK = ["my password is not working, what can I do?", "I forgot my password", "how do I save a password in chrome", "is my password too weak?", "the password is wrong, can you store a note about it?", "don't remember this, my password is hunter22",
        "remember to change my password", "what makes a good password?", "my password was stolen, help"]


def test_wordings_that_ask_to_remember_a_password():
    for text in KEEP:
        assert vault.wants_to_keep(text) and "hunter22" not in vault.masked(text), text
    for text in TALK:
        assert not vault.wants_to_keep(text), text
    for text in TALK:
        assert "hunter22" in text or not vault.holds_password(text) and vault.masked(text) == text, text


def test_ordinary_sentences_with_a_login_in_them_are_not_a_login_to_keep():
    for text in ("Add a login page to my website", "Remember to sign in to the dentist portal tomorrow", "Save the sign-in page as a PDF", "save this as login.html", "Keep in mind that the login server is down",
                 "Save my notes about password managers to a file", "The zip password is 1234. Unzip it and save the files to my desktop"):
        assert not vault.wants_to_keep(text), text
    for text in ("remember my github login", "Please save my login for netflix", "remember my wifi password: hunter22", "add my github credentials"):
        assert vault.wants_to_keep(text), text


def test_only_a_question_for_the_password_copies_it(tmp_path, monkeypatch):
    monkeypatch.setattr(vault, "logins", lambda: [{"id": "1", "site": "github.com", "user": ""}])
    for text in ("Show me the GitHub login page", "What is the login url for GitHub?", "find the github login code in my project", "Tell me the steps to reset my github password"):
        assert vault.asks_for_password(text) is None, text
    for text in ("what's my github password", "copy my github password please", "give me my login for github"):
        assert vault.asks_for_password(text), text


def test_code_about_passwords_is_left_alone():
    for text in ("write a form with fields email: string, password: string", "explain this: password = getpass()", "why does config password: null fail", "def login(user: str, password: str): pass",
                 "password = os.environ['DB']", "what does password: ${DB_PASSWORD} mean", "password: varchar(255)"):
        assert not vault.holds_password(text) and vault.masked(text) == text, text
    assert vault.holds_password("password: hunter22") and vault.holds_password("password = correct")


def test_only_the_password_is_masked():
    assert vault.masked("my wifi password is hunter22, is that strong?") == "my wifi password is \u2022\u2022\u2022, is that strong?"
    assert vault.masked("password: correct horse battery\nuser: bob") == "password: \u2022\u2022\u2022\nuser: bob"
    assert vault.masked("tell me a joke") == "tell me a joke" and vault.masked("") == ""


def test_a_spoken_password_reaches_neither_the_chat_nor_the_model(monkeypatch):
    from openpronto.chat import brain
    from openpronto.core import bus

    b = object.__new__(brain.Brain)
    said, sent = [], []
    b.idle, b.memory, b._condensing = asyncio.Event(), SimpleNamespace(preempt=lambda: None), None
    b.condensing, b._return_model = lambda: False, lambda: None
    b.speaker = SimpleNamespace(begin_turn=lambda: 1, end_turn=lambda _t: None, busy=False)
    b.client = SimpleNamespace(model="none", chat=lambda *_a, **_k: pytest.fail("the model was asked"))
    b._desktop_pending, b._cut_carry, b.history = "", None, []
    b._speak_now = lambda text, _turn: said.append(text)
    saved = []
    monkeypatch.setattr(brain, "activity", lambda: SimpleNamespace(save=lambda *a: saved.append(a)))
    monkeypatch.setattr(bus, "emit", lambda name, payload=None: sent.append((name, payload)))
    asyncio.run(b._turn("remember my netflix password is hunter22", "voice"))
    assert said and "Saved logins" in said[0] and "hunter22" not in str(sent) and not saved and not b.history
    assert any(name == "user_text" for name, _p in sent)


def test_the_transcript_log_line_is_masked():
    from pathlib import Path

    source = (Path(net_policy.__file__).parents[1] / "voice" / "audio_io.py").read_text(encoding="utf-8")
    lines = [ln for ln in source.splitlines() if re.search(r"\(time\.perf_counter\(\) - t0\) \* 1000, audio\.size|log\.info\(\"ignored (?:weak|junk)", ln)]
    assert len(lines) == 4 and all("vault.masked(text)" in ln for ln in lines)


# ------------------------------------------------------------------ requests from this PC only
def test_switching_it_on_closes_the_phone_page(tmp_path, monkeypatch):
    from openpronto.phone import phone_chat

    monkeypatch.setattr(net_policy, "USER_POLICY_FILE", tmp_path / "policy.json")
    monkeypatch.setattr(net_policy, "ADMIN_POLICY_FILE", tmp_path / "none.json")
    running = SimpleNamespace(should_exit=False)
    monkeypatch.setattr(phone_chat, "_uvicorn_server", running)
    monkeypatch.setattr(phone_chat, "_public_url", "http://100.64.1.2:8765")
    try:
        assert net_policy.set_pc_only(False)[0] and not running.should_exit
        assert net_policy.set_pc_only(True)[0] and running.should_exit and phone_chat.phone_chat_url() is None
    finally:
        monkeypatch.undo()
        net_policy.reload()


LISTEN = """
import socket, sys, asyncio
from openpronto.safety import net_policy
net_policy.install()
def tries(address):
    with socket.socket() as s:
        try:
            s.bind(address)
            s.listen()
            return "open"
        except net_policy.OfflineBlocked:
            return "refused"
print(tries(("0.0.0.0", 0)), tries(("", 0)), tries(("127.0.0.1", 0)))
async def serve(host):
    server = await asyncio.start_server(lambda r, w: None, host, 0)
    server.close()
    return "open"
print(asyncio.run(serve("127.0.0.1")))
"""


def test_a_port_the_system_picks_is_guarded_too(tmp_path):
    from pathlib import Path

    root = Path(net_policy.__file__).parents[2]
    r = subprocess.run([sys.executable, "-c", LISTEN], cwd=root, env={**os.environ, "JARVIS_DATA_DIR": str(tmp_path)}, capture_output=True, text=True, timeout=60)
    assert r.stdout.split() == ["refused", "refused", "open", "open"], r.stdout + r.stderr


# ------------------------------------------------------------------ sandbox runs can't see each other
@windows
def test_a_run_cannot_read_or_change_an_earlier_one(tmp_path):
    first = sandbox.run("open('kept.txt', 'w').write('from the first run')", root=tmp_path)
    assert first["exit"] == 0 and [p.name for p in first["made"]] == ["kept.txt"], first
    kept = first["folder"] / "kept.txt"
    code = f"""
for mode in ("r", "w"):
    try:
        open({str(kept)!r}, mode).close()
        print("reached")
    except OSError:
        print("closed")
"""
    assert sandbox.run(code, root=tmp_path)["output"].split() == ["closed", "closed"]
    assert kept.read_text() == "from the first run"            # and the user still can


# ------------------------------------------------------------------ a password on the clipboard
@windows
def test_a_password_on_the_clipboard_is_not_read_out(monkeypatch):
    from openpronto.tools import actions_mcp

    board: dict[int, object] = {}
    fake = SimpleNamespace(OpenClipboard=lambda: None, CloseClipboard=lambda: None, EmptyClipboard=board.clear, RegisterClipboardFormat=lambda _n: 49999,
                           IsClipboardFormatAvailable=lambda f: f in board, GetClipboardData=board.__getitem__, SetClipboardData=board.__setitem__)
    monkeypatch.setattr(actions_mcp, "win32clipboard", fake)
    text = actions_mcp.win32con.CF_UNICODETEXT

    def read():
        engine = object.__new__(next(c for c in vars(actions_mcp).values() if isinstance(c, type) and hasattr(c, "continue_or_edit_work")))
        return asyncio.run(engine.continue_or_edit_work({"action": "read_clipboard"}))

    board[text] = "a shopping list"
    assert "a shopping list" in read()
    board.update({text: "hunter22", 49999: b"\0\0\0\0"})
    assert "hunter22" not in read() and "private" in read()
    borrowed = actions_mcp._clip_get()
    actions_mcp._clip_set("something else")
    assert 49999 not in board
    actions_mcp._clip_set(borrowed)
    assert board == {text: "hunter22", 49999: b"\0\0\0\0"}       # put back, and still marked
