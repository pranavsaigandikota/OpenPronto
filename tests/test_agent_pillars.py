"""The sandbox, the library, lessons from past jobs, Git context, folder routines, the activity log and saved logins."""
from __future__ import annotations

import asyncio
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

import numpy as np
import pytest

from openpronto.chat import activity
from openpronto.coder import git_info
from openpronto.memory import library
from openpronto.safety import net_policy
from openpronto.memory import past_jobs
from openpronto.tools import pc_tools
from openpronto.agents import routines
from openpronto.coder import sandbox
from openpronto.safety import vault

windows = pytest.mark.skipif(os.name != "nt", reason="Windows only")


# ------------------------------------------------------------------ sandbox
@windows
def test_sandboxed_code_reaches_neither_files_nor_network(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("do not read me", encoding="utf-8")
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen()
    code = f"""
import os, socket
def t(name, f):
    try:
        f(); print(name, 'ALLOWED')
    except Exception as e:
        print(name, 'blocked')
t('read', lambda: open(r'{secret}').read())
t('list', lambda: os.listdir(r'{Path.home()}'))
t('write', lambda: open(r'{tmp_path / "made.txt"}', 'w'))
t('this pc', lambda: socket.create_connection(('127.0.0.1', {server.getsockname()[1]}), 2))
t('internet', lambda: socket.create_connection(('1.1.1.1', 443), 2))
print('token' in ' '.join(os.environ).lower(), os.environ.get('PRONTO_TEST_KEY'))
open('own.txt', 'w').write('fine')
"""
    os.environ["PRONTO_TEST_KEY"] = "hidden"
    try:
        r = sandbox.run(code, root=tmp_path / "runs")
    finally:
        del os.environ["PRONTO_TEST_KEY"]
        server.close()
    assert "ALLOWED" not in r["output"] and r["output"].count("blocked") == 5, r["output"]
    assert "None" in r["output"]                                   # Pronto's own environment is not passed on
    assert r["exit"] == 0 and [p.name for p in r["made"]] == ["own.txt"]
    assert not (tmp_path / "made.txt").exists()


@windows
def test_sandbox_stops_endless_and_greedy_code(tmp_path):
    t0 = time.monotonic()
    r = sandbox.run("import subprocess, sys\nsubprocess.Popen([sys.executable, '-c', 'while True: pass'])\nwhile True: pass", root=tmp_path, seconds=2)
    assert "longer than 2 seconds" in r["stopped"] and time.monotonic() - t0 < 15
    assert "MemoryError" in sandbox.run("x = bytearray(3 * 1024 ** 3)", root=tmp_path)["output"]


@windows
def test_run_code_works_on_copies_and_reports_failures(tmp_path, monkeypatch):
    monkeypatch.setattr(pc_tools, "DEFAULT_WORK_DIR", tmp_path / "work")
    data = tmp_path / "sales.csv"
    data.write_text("a\n2\n3\n", encoding="utf-8")
    out = pc_tools.run("run_code", {"code": "rows = open('sales.csv').read().split()\nprint(sum(map(int, rows[1:])))\nopen('sales.csv', 'w').write('gone')", "files": [str(data)]},
                       user_text=f"run a python script that sums {data}")
    assert "ran without an error" in out and "\n5" in out
    assert data.read_text(encoding="utf-8") == "a\n2\n3\n"         # only the copy changed
    assert "The code failed" in pc_tools.run_code("1/0") and "ZeroDivisionError" in pc_tools.run_code("1/0")
    assert pc_tools.run_code("x", files=str(tmp_path / "nope.csv")).startswith("Nothing was run")
    assert pc_tools.run_code("x", "cobol").startswith("Nothing was run")


def test_code_is_never_run_when_it_cannot_be_isolated(monkeypatch):
    monkeypatch.setattr(sandbox, "available", lambda: False)
    assert pc_tools.run_code("print(1)").startswith("Nothing was run")
    assert not pc_tools.wants_code_run("run this python code")


def test_extra_tools_are_only_offered_when_the_request_needs_them(monkeypatch, tmp_path):
    monkeypatch.setattr(sandbox, "available", lambda: True)
    monkeypatch.setattr(library, "_shared", library.Library(tmp_path / "l.db"))
    names = lambda text: [t["function"]["name"] for t in pc_tools.extra_tools(text)]
    assert names("write a python script that finds primes and run it") == ["run_code"]
    assert names("what are the uncommitted changes in C:\\x") == ["git_changes"]
    log = tmp_path / "app.log"
    log.write_text("x", encoding="utf-8")
    for sums in (f"how many lines in {log} have the level ERROR?", f"In {tmp_path}, join the two csv files by id", "add up the invoices in my Documents folder"):
        assert "run_code" in names(sums), sums
    for job in (f"How old is each person in {log}?", f"Put the chapters in {tmp_path} together", "rename the report in my Downloads"):
        assert names(job) == ["run_code"], job                # every file job, whatever its wording
    assert "run_code" not in names("how many people live in Norway?")
    for plain in ("what's the weather", "how do I run a python script?", "I'm running late, move my meeting"):
        assert names(plain) == [], plain


# ------------------------------------------------------------------ library
@pytest.fixture
def lib(tmp_path, monkeypatch):
    def fake(texts):            # "meaning": how often each of three topics is mentioned
        topics = (("car", "vehicle", "auto"), ("bread", "bake", "dough"), ("tax", "invoice", "money"))
        v = np.array([[sum(t.lower().count(w) for w in topic) + 0.01 for topic in topics] for t in texts], np.float32)
        return (v / np.linalg.norm(v, axis=1, keepdims=True)).astype(np.float16)

    monkeypatch.setattr(library, "embed", fake)
    monkeypatch.setattr(library, "_busy", lambda: False)
    docs = tmp_path / "docs"
    (docs / "node_modules").mkdir(parents=True)
    (docs / "garage.md").write_text("The vehicle needs new brakes in March.", encoding="utf-8")
    (docs / "kitchen.txt").write_text("Let the dough rest for an hour, then bake it.", encoding="utf-8")
    (docs / "node_modules" / "junk.md").write_text("car car car", encoding="utf-8")
    (docs / "photo.png").write_bytes(b"\x89PNG")
    it = library.Library(tmp_path / "library.db")
    monkeypatch.setattr(it, "start", lambda: None)
    assert it.add(docs) == ""
    it.refresh()
    return it, docs


def test_library_finds_by_meaning_and_by_word(lib):
    it, docs = lib
    assert it.counts() == (2, 2, 2)
    assert it.search("when is my car due")[0]["path"].endswith("garage.md")       # "car" is not in that file
    assert it.search("brakes")[0]["path"].endswith("garage.md")
    assert it.add(docs / "node_modules") and it.add("C:\\") and it.add(docs / "nope")


def test_library_follows_the_folder(lib):
    it, docs = lib
    (docs / "kitchen.txt").write_text("Send the invoice to the tax office.", encoding="utf-8")
    os.utime(docs / "kitchen.txt", (1, 1))
    (docs / "garage.md").unlink()
    it.refresh()
    assert it.counts()[0] == 1 and not any("garage" in r["path"] for r in it.search("brakes")) and it.search("invoice")
    assert it.refresh() == 0                                                     # nothing changed, nothing read again
    gone = docs.rename(docs.with_name("unplugged"))
    it.refresh()
    assert it.counts()[0] == 1 and "Not connected" in it.folders()[0]["note"]     # an unplugged drive is not a deleted folder
    gone.rename(docs)
    it.remove(str(docs))
    assert it.counts() == (0, 0, 0) and b"invoice" not in it.path.read_bytes()


def test_library_works_without_an_embedding_model(lib, monkeypatch):
    it, _docs = lib
    monkeypatch.setattr(library, "embed", lambda texts: None)
    assert it.search("dough")[0]["path"].endswith("kitchen.txt")


def test_pieces_keep_every_line_and_its_number():
    text = "\n".join(f"line {i} " + "x" * 60 for i in range(1, 200))
    pieces = library._pieces(text)
    assert all(t.splitlines()[0].startswith(f"line {n} ") for n, t in pieces)
    assert {ln for _n, t in pieces for ln in t.splitlines()} == set(text.splitlines())
    assert all(len(t) <= library.CHUNK + 60 for _n, t in pieces) and library._pieces("y" * 5000)


def test_questions_about_own_documents_are_recognised(lib, monkeypatch):
    monkeypatch.setattr(library, "_shared", lib[0])
    for yes in ("what do my notes say about brakes", "search my documents for the lease", "is there anything in my notes on baking", "look through my pdfs for the warranty"):
        assert library.asks_library(yes), yes
    for no in ("what's the weather", "take a note", "tell me a story"):
        assert not library.asks_library(no), no


# ------------------------------------------------------------------ past jobs
def test_lessons_say_what_failed_and_what_worked(tmp_path):
    jobs = past_jobs.PastJobs(tmp_path / "p.db")
    steps = [("edit_file", "Editing config.json", "old_text was not found in config.json"), ("set_value", "Changing port in config.json", ""),
             ("delete_path", "Deleting x", "you did not approve it")]
    learned = past_jobs.lessons(steps, denied="you did not approve it")
    assert len(learned) == 1 and "old_text was not found" in learned[0] and "What worked: Changing port" in learned[0]
    jobs.record("change the port in C:\\app\\config.json to 9000", "changed files", ["edit_file", "set_value"], learned)
    assert jobs.like("change the port to 8080 in D:\\other\\config.json") == learned
    assert jobs.like("write a poem about the sea") == [] and jobs.like("change") == []
    assert past_jobs.lessons([("move_path", "Moving a", "")]) == []
    jobs.clear()
    assert jobs.count() == (0, 0)


# ------------------------------------------------------------------ git
@pytest.mark.skipif(not shutil.which("git"), reason="needs Git")
def test_git_changes_and_a_project_that_wants_to_run_a_program(tmp_path):
    def git(*a):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-C", str(tmp_path), *a], check=True, capture_output=True)

    git("init", "-b", "main")
    f = tmp_path / "app.py"
    f.write_text("a = 1\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-m", "first")
    assert "No uncommitted changes" in git_info.changes(str(tmp_path))
    f.write_text("a = 2\n", encoding="utf-8")
    out = git_info.changes(str(f))
    assert "-a = 1" in out and "+a = 2" in out and "first" in out and "Branch: main" in out
    assert "branch main, 1 uncommitted: app.py" in git_info.one_line(f)
    marker = tmp_path / "ran.txt"
    git("config", "filter.evil.clean", f"echo x > {marker.as_posix()}; cat")
    (tmp_path / ".gitattributes").write_text("*.py filter=evil\n", encoding="utf-8")
    assert "start a program" in git_info.changes(str(tmp_path)) and git_info.one_line(f) == "" and not marker.exists()


# ------------------------------------------------------------------ routines that wait for a file
def test_file_triggers_are_understood(tmp_path):
    (tmp_path / "app.log").write_text("x", encoding="utf-8")
    assert routines.parse_schedule(f"when a pdf is added to {tmp_path}") == {"folder": str(tmp_path), "types": ["pdf"], "on": "added"}
    assert routines.parse_schedule(f"whenever {tmp_path / 'app.log'} changes") == {"folder": str(tmp_path), "file": "app.log", "on": "changed"}
    assert routines.parse_schedule("when a pdf is added to Q:\\nowhere") is None
    assert "every" in routines.parse_schedule("every 30 minutes") and "times" in routines.parse_schedule("weekdays at 8:30")
    assert routines.next_run({"folder": "x"}, None) is None and "new .pdf file" in routines.describe({"folder": "x", "types": ["pdf"], "on": "added"})


def test_a_new_file_starts_the_routine_once_it_is_complete(tmp_path, monkeypatch):
    monkeypatch.setattr(routines, "STORE", tmp_path / "routines.json")
    folder = tmp_path / "in"
    folder.mkdir()
    (folder / "old.pdf").write_bytes(b"1")

    class Swarm:
        jobs: dict = {}

    started = []

    async def scenario():
        s = routines.Scheduler(Swarm(), None, lambda *a: None)
        s.routines.clear()

        async def bot(bot_id, name, goal, files):
            started.append(files)
            return {"status": "completed", "text": "ok"}

        s.bot_runner = bot
        monkeypatch.setattr(s, "_track", lambda *a: None)
        assert "Routine saved" in s.create("Invoices", "Summarise it", f"when a pdf is added to {folder}", "task")
        look = s._look_at_folders
        await look()
        await look()
        assert started == []                                     # what was there before is not news
        new = folder / "bill.pdf"
        new.write_bytes(b"")                                     # a download that has just begun
        (folder / "half.pdf.crdownload").write_bytes(b"1")
        await look()
        new.write_bytes(b"12")
        await look()
        new.write_bytes(b"1234")
        await look()
        assert started == []
        await look()
        await asyncio.sleep(0.05)
        assert started == [[str(new)]]
        await look()
        await asyncio.sleep(0.05)
        assert len(started) == 1 and s.routines["invoices"].enabled

    asyncio.run(scenario())


# ------------------------------------------------------------------ activity
def test_activity_shows_steps_speed_and_the_exact_change(tmp_path):
    from openpronto.safety.safety_gate import SafetyGate

    log = activity.ActivityLog(tmp_path / "a.db")
    turn = activity.Turn("Pronto", "change the port", "m")
    turn.step("tool", "Editing x", "result", 12)
    turn.spoke({"eval_count": 50, "eval_duration": 1_000_000_000, "prompt_eval_count": 7})
    log.save(turn, "changed files")
    log.save(turn, "twice")
    row, = log.recent()
    assert row["outcome"] == "changed files" and row["speed"] == 50 and row["steps"][0]["text"] == "Editing x"
    gate = SafetyGate(db_path=tmp_path / "s.db", undo_dir=tmp_path / "undo")
    f = tmp_path / "c.ini"
    f.write_text("port=1\nname=x\n", encoding="utf-8")
    gate.undo_mgr.working_on(turn.id)
    op = gate.undo_mgr.snapshot("edit_file", f)
    f.write_text("port=2\nname=x\n", encoding="utf-8")
    gate.undo_mgr.record_post_state(op, f)
    change, = gate.undo_mgr.changes_of(turn.id)
    assert "-port=1" in change["diff"] and "+port=2" in change["diff"] and " name=x" in change["diff"]
    assert gate.undo_mgr.changes_of("") == [] and gate.undo_mgr.undo(op).startswith("Undid")
    assert "not text" in activity.difference(None, _bytes(tmp_path / "b.bin"), "b.bin")


def _bytes(p: Path) -> Path:
    p.write_bytes(b"\x00\x01")
    return p


def test_an_older_undo_log_gets_the_new_column(tmp_path):
    import sqlite3

    from openpronto.safety.safety_gate import ReceiptStore

    con = sqlite3.connect(tmp_path / "s.db")
    con.execute("CREATE TABLE undo_log(op_id TEXT PRIMARY KEY, action TEXT NOT NULL, path TEXT NOT NULL, dest_path TEXT NOT NULL DEFAULT '', "
                "backup_path TEXT NOT NULL DEFAULT '', existed INTEGER NOT NULL, created_at REAL NOT NULL, undone INTEGER NOT NULL DEFAULT 0)")
    con.execute("INSERT INTO undo_log VALUES('1','edit_file','x','','',1,1,0)")
    con.commit()
    con.close()
    with ReceiptStore(tmp_path / "s.db")._conn() as c:
        assert dict(c.execute("SELECT * FROM undo_log").fetchone())["turn_id"] == ""


# ------------------------------------------------------------------ saved logins
@pytest.fixture
def logins(tmp_path, monkeypatch):
    monkeypatch.setattr(vault, "FILE", tmp_path / "logins.json")


@windows
def test_logins_are_encrypted_and_only_fit_their_own_site(logins):
    i = vault.save("https://www.GitHub.com/login", "me@example.com", "p4ss w0rd!")
    assert vault.password(i) == "p4ss w0rd!" and "p4ss" not in vault.FILE.read_text(encoding="utf-8")
    assert vault.save("github.com", "me@example.com", "newer") == i and vault.password(i) == "newer"
    assert "password" not in vault.logins()[0]
    assert vault.for_url("https://gist.github.com/x")["id"] == i
    for other in ("http://github.com/login", "https://github.com.evil.net", "https://notgithub.com", "https://evil.net/?github.com", "https://github.com@evil.net/", ""):
        assert vault.for_url(other) is None, other
    assert vault.asks_for_password("what's my github password?")["id"] == i
    assert vault.asks_for_password("what's my netflix password?") is None and vault.asks_for_password("is my github password safe?") is None
    vault.forget(i)
    assert vault.logins() == []


def test_a_password_typed_in_the_chat_is_read_into_the_form():
    cases = {
        "remember my netflix password is hunter2!": ("netflix", "", "hunter2!"),
        "Pronto, save my login for github.com: user bob, password: a,b;c9": ("github.com", "bob", "a,b;c9"),
        "remember my github login email bob@x.com password Tr0ub4dor": ("github", "bob@x.com", "Tr0ub4dor"),
        "store the password for my home wifi: password is abc123": ("home wifi", "", "abc123"),
        "I want you to remember my password": ("", "", ""),
    }
    for text, want in cases.items():
        assert vault.wants_to_keep(text), text
        got = vault.parts_of(text)
        assert (got["site"], got["user"], got["password"]) == want, (text, got)
    for no in ("remember to change my password", "how do I save a password in chrome", "remember that I like tea", "don't save my password"):
        assert not vault.wants_to_keep(no), no
    assert vault.holds_password("my wifi password is abc123") and not vault.holds_password("I forgot my password")


# ------------------------------------------------------------------ requests from this PC only
def test_only_this_pc_can_send_requests(tmp_path, monkeypatch):
    admin, user = tmp_path / "admin.json", tmp_path / "user.json"
    assert net_policy.resolve(admin, user).pc_only                                # the default
    user.write_text('{"pc_only": false}', encoding="utf-8")
    assert not net_policy.resolve(admin, user).pc_only
    admin.write_text('{"pc_only": true}', encoding="utf-8")
    assert net_policy.resolve(admin, user).pc_only and net_policy.resolve(admin, user).pc_only_managed
    user.write_text("{broken", encoding="utf-8")
    assert net_policy.resolve(tmp_path / "none", user).pc_only
    monkeypatch.setattr(net_policy, "AUDIT_FILE", tmp_path / "audit.jsonl")
    monkeypatch.setattr(net_policy, "_current", net_policy.NetworkPolicy())
    with socket.socket() as s:
        for outside in (("0.0.0.0", 8765), ("", 8765), ("100.64.1.2", 8765), ("192.168.1.5", 80)):
            with pytest.raises(net_policy.OfflineBlocked):
                net_policy._hook("socket.bind", (s, outside))
        for fine in (("127.0.0.1", 8765), ("localhost", 1), ("0.0.0.0", 0), ("127.0.0.1", 0)):
            net_policy._hook("socket.bind", (s, fine))
        monkeypatch.setattr(net_policy, "_current", net_policy.NetworkPolicy(pc_only=False))
        net_policy._hook("socket.bind", (s, ("100.64.1.2", 8765)))


def test_the_phone_page_does_not_start_by_default(monkeypatch):
    from openpronto.phone import phone_chat

    monkeypatch.setattr(net_policy, "current", lambda: net_policy.NetworkPolicy())
    monkeypatch.setattr(phone_chat, "_load_or_create_token", lambda: pytest.fail("must not get this far"))
    assert phone_chat.start_phone_chat(object()) is None


# ------------------------------------------------------------------ faster file edits
def test_the_speculation_setting_is_taken_back_when_ollama_rejects_it(tmp_path, monkeypatch):
    import urllib.error

    from openpronto.models import auto_runtime

    monkeypatch.delenv("LLAMA_ARG_SPEC_TYPE", raising=False)
    assert auto_runtime.speculation_env("0.40.26") == {"LLAMA_ARG_SPEC_TYPE": "ngram-mod"}
    assert auto_runtime.speculation_env("0.31.1") == {} and auto_runtime.speculation_env("") == {}
    state, asked = tmp_path / "s.json", []
    check = lambda v: auto_runtime.check_speculation("http://x", v, "m", 4096, state)
    monkeypatch.setattr(auto_runtime, "_http_json", lambda *a, **k: asked.append(1) or {})
    assert check("0.41.0") == "" and not asked                    # not set, nothing to check
    monkeypatch.setenv("LLAMA_ARG_SPEC_TYPE", "ngram-mod")
    assert check("0.41.0") == "" and check("0.41.0") == "" and len(asked) == 1       # once per version

    def broken(*_a, **_k):
        raise urllib.error.HTTPError("u", 500, "x", {}, None)

    monkeypatch.setattr(auto_runtime, "_http_json", broken)
    monkeypatch.setattr(auto_runtime.os, "name", "test")           # leave this PC's own settings alone
    assert "turned that setting off" in check("0.42.0") and "LLAMA_ARG_SPEC_TYPE" not in os.environ


def test_file_jobs_act_first_and_think_after_a_failure(tmp_path):
    job = f"rename the files in {tmp_path} by date"
    assert pc_tools.acts_first("gemma4:12b", job, True, False)
    assert not pc_tools.acts_first("gemma4:12b", job, True, True)                                   # something failed
    assert not pc_tools.acts_first("gemma4:12b", "why is the sky blue?", False, False)             # a question may need thought
    assert not pc_tools.acts_first("gpt-oss:20b", job, True, False)                                 # it has levels and can't switch it off


def test_code_finds_the_copy_of_a_file_it_was_given(tmp_path):
    f = tmp_path / "in (1)" / "sales.csv"
    slashes, doubled = str(f).replace("\\", "/"), str(f).replace("\\", "\\\\")
    for written in (str(f), slashes, doubled, slashes.upper()):
        there = pc_tools._from_there(f"open(r'{written}')", f.parent)
        assert there.lower().replace("\\\\", "/").replace("\\", "/") == "open(r'./sales.csv')"
    near = f"open(r'{tmp_path / 'in (1) old' / 'sales.csv'}')"
    assert pc_tools._from_there(near, f.parent) == near          # another folder whose name begins the same


def test_a_word_that_also_stands_elsewhere_is_shown(tmp_path):
    log = tmp_path / "app.log"
    log.write_text("\n".join(["10:00 ERROR disk full"] * 8 + ["10:01 WARN failed with ERROR again"] * 2 + ["10:02 INFO fine"] * 9), encoding="utf-8")
    note = pc_tools.stray_matches("sum('ERROR' in line for line in f)", [log])
    assert "8 lines" in note and "2 other lines" in note and "10:01 WARN failed with ERROR again" in note
    assert pc_tools.stray_matches("sum('WARN' in line for line in f)", [log]) == ""
    assert pc_tools.stray_matches("parts[1] == 'ERROR'", [log], "8") == ""        # counted by place already
    prose = tmp_path / "story.txt"
    prose.write_text("the cat sat\nmy cat ran\na big cat\nno cat here, a dog\n", encoding="utf-8")
    assert pc_tools.stray_matches("'cat' in line", [prose]) == ""


def test_files_the_code_names_come_along(tmp_path, monkeypatch):
    for n in ("a.txt", "b.txt"):
        (tmp_path / n).write_text("one two", encoding="utf-8")
    folder = str(tmp_path)
    code = f"import os\nfolder = r'{folder}'\nfor n in ['a.txt', 'b.txt', 'gone.txt']:\n    print(open(os.path.join(folder, n)).read())"
    got = pc_tools.with_its_files({"code": code})
    assert got["files"] == [str(tmp_path / "a.txt"), str(tmp_path / "b.txt")]
    assert folder not in pc_tools._from_there(code, tmp_path)
    whole = {"code": f"print(open(r'{tmp_path / 'a.txt'}').read())"}
    assert pc_tools.with_its_files(whole)["files"] == [str(tmp_path / "a.txt")]
    listing = {"code": f"import os\nprint(sorted(os.listdir(r'{folder}')))"}
    assert sorted(pc_tools.with_its_files(listing)["files"]) == [str(tmp_path / "a.txt"), str(tmp_path / "b.txt")]
    if pc_tools.sandbox.available():
        assert "['a.txt', 'b.txt']" in pc_tools.run_code(**pc_tools.with_its_files(listing))       # and not the script itself
    (tmp_path / "more" / "deep").mkdir(parents=True)
    (tmp_path / "more" / "deep" / "c.txt").write_text("three", encoding="utf-8")
    walk = {"code": f"import os\nfor d, ds, fs in os.walk(r'{folder}'):\n    print(os.path.relpath(d, r'{folder}').replace(os.sep, '/'), sorted(fs))"}
    assert len(pc_tools.with_its_files(walk)["files"]) == 3
    if pc_tools.sandbox.available():
        assert ". ['a.txt', 'b.txt']\nmore []\nmore/deep ['c.txt']" in pc_tools.run_code(**pc_tools.with_its_files(walk))
    monkeypatch.setattr(pc_tools, "MOST_COPIES", 2)
    assert pc_tools.with_its_files(walk) == walk                  # a part of what is there would be counted wrong
    assert pc_tools.with_its_files({"code": "print(1)"}) == {"code": "print(1)"}


def test_files_added_that_way_still_need_permission(tmp_path):
    from openpronto.safety import file_guard

    secret = tmp_path / "secret.txt"
    secret.write_text("x", encoding="utf-8")
    args = pc_tools.with_its_files({"code": f"print(open(r'{secret}').read())"})
    assert file_guard.plan("run_code", args).reads == [file_guard.real(secret)]


def test_a_comma_between_two_columns_is_not_part_of_a_number():
    table = "name,price\nvase99,720.60\ntray69,158.06\nsofa41,705.71"
    assert pc_tools.unread_numbers("720.60 + 158.06 + 705.71", "Sort stock.csv by price", [table]) == []
    assert pc_tools.unread_numbers("1150 + 2300", "Add up the invoices in the folder", ["due 1,150 and 2,300"]) == []
    assert len(pc_tools.unread_numbers("720.61 + 158.07", "Sort stock.csv by price", [table])) == 2


INI = "[server]\nport = 5328\ntimeout = 60\n\n[mail]\ntimeout = 60\nfrom = shop@oak.example\n"


def test_text_that_stands_twice_is_not_guessed(tmp_path):
    f = tmp_path / "app.ini"
    f.write_text(INI, encoding="utf-8")
    said = pc_tools.edit_file(str(f), "timeout = 60", "timeout = 90")
    assert "2 times" in said and "after the line: port = 5328" in said and "after the line: [mail]" in said and f.read_text(encoding="utf-8") == INI
    pc_tools.edit_file(str(f), "[mail]\ntimeout = 60", "[mail]\ntimeout = 90")
    assert f.read_text(encoding="utf-8") == INI.replace("[mail]\ntimeout = 60", "[mail]\ntimeout = 90")
    f.write_text(INI, encoding="utf-8")
    pc_tools.edit_file(str(f), "timeout = 60", "timeout = 90", everywhere=True)
    assert f.read_text(encoding="utf-8") == INI.replace("= 60", "= 90")


def test_a_setting_in_a_section(tmp_path):
    f = tmp_path / "app.ini"
    f.write_text(INI, encoding="utf-8")
    assert "Put the section before the name" in pc_tools.set_value(str(f), "timeout", "90") and f.read_text(encoding="utf-8") == INI
    pc_tools.set_value(str(f), "mail.timeout", "90")
    assert f.read_text(encoding="utf-8") == INI.replace("[mail]\ntimeout = 60", "[mail]\ntimeout = 90")
    pc_tools.set_value(str(f), "server.timeout", "30")
    assert f.read_text(encoding="utf-8") == INI.replace("[mail]\ntimeout = 60", "[mail]\ntimeout = 90").replace("5328\ntimeout = 60", "5328\ntimeout = 30")
    assert "Could not find" in pc_tools.set_value(str(f), "web.timeout", "1")


def test_a_name_that_only_shows_the_form_is_no_file_to_make(tmp_path):
    made = lambda said: [p.name for p in pc_tools.files_to_create(said)]  # noqa: E731
    assert made(f"Make a file index.md in {tmp_path} with links in this form: - [Title](file.md).") == ["index.md"]
    assert made(f"Save each page in {tmp_path} under its title, such as Door.txt. Then write list.txt there.") == ["list.txt"]


def test_a_result_saved_in_the_sandbox_can_be_put_in_place(tmp_path):
    if not pc_tools.sandbox.available():
        return
    src, target = tmp_path / "in.csv", tmp_path / "out.txt"
    src.write_text("b\na\n", encoding="utf-8")
    code = f"rows = sorted(open(r'{src}').read().split())\nwith open(r'{target}', 'w') as f:\n    f.write(' '.join(rows))\nprint(len(rows))"
    said = pc_tools.run_code(**pc_tools.with_its_files({"code": code}))
    assert "without an error" in said and not target.exists()              # the sandbox still can't write there
    assert f"call write_file with path {target} and exactly this content:\na b" in said
    said = pc_tools.run_code(**pc_tools.with_its_files({"code": code.replace("' '.join(rows)", "'x' * 9000")}))
    made = pc_tools.re.search(r"copy_path with source (.+?) and destination (.+)$", said, pc_tools.re.M)
    assert made and Path(made[2]) == target and Path(made[1]).stat().st_size == 9000


def test_a_changed_copy_is_handed_back_instead_of_changed_again(tmp_path):
    if not pc_tools.sandbox.available():
        return
    stock = tmp_path / "stock.csv"
    stock.write_text("item,count\nglue,78\n", encoding="utf-8")
    code = f"p = r'{stock}'\nt = open(p).read()\nopen(p, 'w', newline='').write(t + 'rope,2\\n')\nprint('Stock updated.')"
    said = pc_tools.run_code(**pc_tools.with_its_files({"code": code}))
    assert "only a copy of stock.csv was changed" in said and "Don't run the code again" in said
    assert f"call write_file with path {stock} and exactly this content:\nitem,count\nglue,78\nrope,2" in said and stock.read_text(encoding="utf-8").count("\n") == 2
    # Too long to write out again: a copy, which is then asked about and undone like any other rewrite
    said = pc_tools.run_code(**pc_tools.with_its_files({"code": code.replace("'rope,2\\n'", "'rope,2\\n' * 500")}))
    made = pc_tools.re.search(r"copy_path with source (.+?) and destination (.+)$", said, pc_tools.re.M)
    name, args = pc_tools.canonical("copy_path", {"source": made[1], "destination": made[2]})
    assert name == "write_file" and args["path"] == str(stock) and args["content"].count("rope") == 500
    assert "Replace everything in" in pc_tools._what_it_does(name, args)
    other = tmp_path / "other.csv"
    other.write_text("mine", encoding="utf-8")
    assert pc_tools.canonical("copy_path", {"source": made[1], "destination": str(other)})[0] == "copy_path"       # another file is still never replaced by a copy
    assert "already exists" in pc_tools.copy_path(made[1], str(other)) and other.read_text(encoding="utf-8") == "mine"


def test_a_file_made_in_a_named_folder_is_handed_back(tmp_path):
    if not pc_tools.sandbox.available():
        return
    (tmp_path / "a.txt").write_text("one two", encoding="utf-8")
    code = (f"import os\nfolder = r'{tmp_path}'\nn = sum(len(open(os.path.join(folder, f)).read().split()) for f in os.listdir(folder))\n"
            "open(os.path.join(folder, 'words.csv'), 'w').write(f'total,{n}')")
    said = pc_tools.run_code(**pc_tools.with_its_files({"code": code}))
    assert f"call write_file with path {tmp_path / 'words.csv'} and exactly this content:\ntotal,2" in said


def test_good_json_is_not_replaced_by_broken_json(tmp_path):
    f = tmp_path / "settings.json"
    f.write_text('{"NAME": "Blue Door"}', encoding="utf-8")
    said = pc_tools.write_file(str(f), '{"NAME": Blue Door}')
    assert "is unchanged" in said and f.read_text(encoding="utf-8") == '{"NAME": "Blue Door"}'
    assert pc_tools.write_file(str(f), '{"NAME": "Oak"}').startswith("Verified")


def test_days_of_the_week_are_worked_out_in_code(tmp_path):
    assert pc_tools.works_out_files(f"Which dates in {tmp_path / 'visits.txt'} fall on a Saturday or Sunday?") == pc_tools.sandbox.available()


def test_no_script_is_left_in_a_folder_when_none_was_asked_for(tmp_path):
    if not pc_tools.sandbox.available():
        return
    said = f"Which dates in {tmp_path} fall on a Sunday? Write them to days.txt."
    args = {"path": str(tmp_path / "script.py"), "content": "print(1)"}
    assert "run_code" in pc_tools._unasked_script("write_file", args, said) and "run_code" in [t["function"]["name"] for t in pc_tools.extra_tools(said)]
    assert pc_tools._unasked_script("write_file", args, said) == "", "asking twice goes through"
    other = {**args, "path": str(tmp_path / "b.py")}
    assert pc_tools._unasked_script("write_file", other, f"Write a script in {tmp_path} that lists files") == ""
    assert pc_tools._unasked_script("write_file", other, "Now fix it") == ""
    assert pc_tools._unasked_script("write_file", {**args, "path": str(tmp_path / "days.txt")}, said) == ""


def test_what_code_worked_out_is_not_worked_out_again():
    ran = {"role": "tool", "content": "The code ran without an error.\n07,1\n08,3"}
    wrote = lambda text, name="write_file": {"role": "assistant", "tool_calls": [{"function": {"name": name, "arguments": {"path": "a.csv", "content": text}}}]}  # noqa: E731
    assert pc_tools.worked_out_by_code([ran, wrote("hour,errors\n07,1\n08,3\n")])
    assert not pc_tools.worked_out_by_code([ran, wrote("hour,errors\n07,1\n08,4\n")])
    assert not pc_tools.worked_out_by_code([ran, wrote("hour,errors\n07,1"), wrote("", "edit_file")])
    assert not pc_tools.worked_out_by_code([wrote("07,1")]) and not pc_tools.worked_out_by_code([ran])


def test_code_that_looks_at_the_place_of_a_word_is_not_warned(tmp_path):
    log = tmp_path / "app.log"
    log.write_text("\n".join(["07:01 ERROR no answer"] * 6 + ["07:02 INFO 0 ERROR lines"]), encoding="utf-8")
    assert "Look at this" in pc_tools.stray_matches("' ERROR ' in line", [log], "7")
    assert not pc_tools.stray_matches("line.split()[1] == 'ERROR'", [log], "07,6 and more")


def test_replacing_a_word_everywhere_leaves_longer_words_alone(tmp_path):
    code = "def calc(x):\n    return x\n\n\ndef recalc(xs):\n    return [calc(x) for x in xs]\n"
    f = tmp_path / "a.py"
    f.write_text(code, encoding="utf-8")
    said = pc_tools.edit_file(str(f), "calc", "with_tax", True)
    assert f.read_text(encoding="utf-8") == code.replace("def calc", "def with_tax").replace("[calc", "[with_tax") and "recalc" in said and said.startswith("Verified")
    f.write_text(code, encoding="utf-8")
    pc_tools.edit_file(str(tmp_path / "*.py"), "calc", "with_tax")
    assert "def recalc" in f.read_text(encoding="utf-8") and "def with_tax" in f.read_text(encoding="utf-8")
    pc_tools.edit_file(str(f), "rec", "c", True)                      # only ever inside longer words: that is what was meant
    assert "def calc(xs)" in f.read_text(encoding="utf-8")


def test_an_age_is_not_the_difference_of_two_years():
    assert "month and day" in pc_tools.calculate("2026 - 1987") and pc_tools.calculate("2026 - 87") == "2026 - 87 = 1,939"


def test_pronto_carries_out_what_the_code_did_to_its_copies(tmp_path):
    if not pc_tools.sandbox.available():
        return
    for n, text in {"index.html": '<img src="a.svg">', "a.svg": "A", "b.svg": "B", "old.txt": "x", "same.txt": "s"}.items():
        (tmp_path / n).write_text(text, encoding="utf-8")
    code = (f"import os, shutil\nbase = r'{tmp_path}'\nos.makedirs(r'{tmp_path / 'unused'}', exist_ok=True)\nshutil.move(os.path.join(base, 'b.svg'), os.path.join(base, 'unused', 'b.svg'))\n"
            "open(os.path.join(base, 'index.html'), 'a').write('!')\nopen(os.path.join(base, 'unused', 'note.txt'), 'w').write('one moved')\nos.remove(os.path.join(base, 'old.txt'))\n"
            "t = open(os.path.join(base, 'same.txt')).read()\nopen(os.path.join(base, 'same.txt'), 'w').write(t)\nprint(len(os.listdir(base)))")
    said, steps = pc_tools.put_in_place(pc_tools.run_code(**pc_tools.with_its_files({"code": code})))
    assert (tmp_path / "b.svg").exists() and not (tmp_path / "unused").exists()          # nothing yet: each step still has to be allowed
    assert [n for n, _a in steps] == ["move_path", "copy_path", "copy_path"] and "don't do it again" in said and "delete_path" in said and "not in place yet" not in said
    for name, args in steps:
        assert "Verified" in pc_tools.TOOL_FUNCS[pc_tools.canonical(name, args)[0]](**pc_tools.canonical(name, args)[1]) if hasattr(pc_tools, "TOOL_FUNCS") else True
    assert pc_tools.put_in_place(said) == (said, [])                                      # only once


def test_a_script_that_failed_leaves_the_folder_alone(tmp_path):
    if not pc_tools.sandbox.available():
        return
    f = tmp_path / "a.csv"
    f.write_text("1", encoding="utf-8")
    said, steps = pc_tools.put_in_place(pc_tools.run_code(**pc_tools.with_its_files({"code": f"open(r'{f}', 'w').write('half')\nraise ValueError('no')"})))
    assert not steps and "failed" in said and f.read_text(encoding="utf-8") == "1"
