"""Mistakes found in a review of v0.4.1: file routines, the library, damaged databases, the activity page and Ollama's guessing setting."""
from __future__ import annotations

import asyncio
import io
import os
import threading
import time
import urllib.error
from types import SimpleNamespace

import numpy as np
import pytest

from openpronto.chat import activity
from openpronto.models import auto_runtime
from openpronto.memory import library
from openpronto.memory import past_jobs
from openpronto.agents import routines


# ------------------------------------------------------------------ schedules and file triggers
def test_a_time_wins_over_a_folder_name(tmp_path):
    spec = routines.parse_schedule(f"every 30 minutes check {tmp_path} if there is a pdf")
    assert spec["every"] and "folder" not in spec
    assert routines.parse_schedule(f"once a day at 6pm, tidy {tmp_path}")["times"] == [(18, 0)]
    assert routines.parse_schedule("daily at 8:30, tidy D:\\Scans\\2024-05")["times"] == [(8, 30)]


def test_a_missing_folder_is_not_turned_into_a_time(tmp_path):
    for text in ("when a pdf is added to Q:\\Scans\\2024-05", "when Q:\\logs\\app2.log changes", "whenever a file lands in Q:\\Work 7",
                 "when a pdf is added to my Scans 7", f"when a pdf is added to {tmp_path} 2025"):
        assert routines.parse_schedule(text) is None, text


def test_the_words_after_the_path_still_count(tmp_path):
    folder = tmp_path / "Tom and Jerry"
    folder.mkdir()
    want = {"folder": str(folder), "types": ["pdf"], "on": "added"}
    for text in (f"when {folder} gets a new pdf", f"when a pdf in {folder} appears", f"as soon as a pdf is added to {folder}.", f"if a pdf arrives in {folder}"):
        assert routines.parse_schedule(text) == want, text
    assert routines.parse_schedule(f"when a file in {folder} changes")["on"] == "changed"


class Watch:
    """A scheduler with one routine on a folder. ``answer`` is what the bot says next."""

    def __init__(self, tmp_path, monkeypatch, kind="task", alert_if=""):
        monkeypatch.setattr(routines, "STORE", tmp_path / "routines.json")
        self.folder, self.told, self.got = tmp_path / "in", [], []
        self.folder.mkdir()
        self.answer = {"status": "completed", "text": "ok"}
        self.new_scheduler()
        self.s.routines.clear()
        self.s.create("Scans", "look", f"when a txt is added to {self.folder}", kind, alert_if)

    def new_scheduler(self):
        self.s = routines.Scheduler(SimpleNamespace(jobs={}), None, lambda title, text, speak: self.told.append((text, speak)))
        self.s._track, self.s.bot_runner = lambda *a: None, self.bot

    async def bot(self, _bot, _name, _goal, files):
        self.got.append([os.path.basename(f) for f in files])
        return self.answer

    def add(self, *names, text="x"):
        for n in names:
            (self.folder / n).write_text(text, encoding="utf-8")

    async def look(self, times=2):
        for _ in range(times):
            self.s.routines["scans"].last_run = 0
            await self.s._look_at_folders()
            await asyncio.sleep(0.01)


def test_no_new_file_is_forgotten(tmp_path, monkeypatch):
    async def scenario():
        w = Watch(tmp_path, monkeypatch)
        w.add(*(f"{i:02}.txt" for i in range(30)))
        await w.look(4)
        assert [len(g) for g in w.got] == [20, 10]
        w.got.clear()
        w.add("done.txt", "grows.txt")
        await w.look(1)
        w.add("grows.txt", text="longer")
        await w.look(1)
        assert w.got == [["done.txt"]]
        await w.look(3)
        assert w.got == [["done.txt"], ["grows.txt"]]
        w.got.clear()
        w.s.bot_runner = None                                   # the window isn't open yet
        w.add("early.txt")
        await w.look(3)
        w.s.bot_runner = w.bot
        w.answer = {"status": "busy", "text": ""}
        await w.look(1)
        await w.look(2)
        w.answer = {"status": "completed", "text": "ok"}
        await w.look(3)
        assert w.got == [["early.txt"]] * 3 and not w.told

    asyncio.run(scenario())


def test_files_that_came_while_pronto_was_closed(tmp_path, monkeypatch):
    async def scenario():
        w = Watch(tmp_path, monkeypatch)
        w.add("known.txt")
        await w.look(3)
        old = tmp_path / "old.txt"
        old.write_text("x", encoding="utf-8")
        os.replace(old, w.folder / "moved.txt")                 # keeps the date it was made
        w.got.clear()
        w.new_scheduler()
        await w.look(3)
        assert w.got == [["moved.txt"]]

    asyncio.run(scenario())


@pytest.mark.parametrize("kind, alert_if, met, told", [
    ("watch", "over 100", True, [("Pay it", True)]), ("watch", "over 100", False, []), ("brief", "", None, [("ok", True)]), ("task", "", None, [])])
def test_a_file_routine_tells_the_user(tmp_path, monkeypatch, kind, alert_if, met, told):
    async def scenario():
        w = Watch(tmp_path, monkeypatch, kind, alert_if)

        async def judge(*_a):
            return {"alert": met, "message": "Pay it"}

        w.s._judge = judge
        w.add("bill.txt")
        await w.look(3)
        assert w.got == [["bill.txt"]] and w.told == told

    asyncio.run(scenario())


# ------------------------------------------------------------------ library
@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "_busy", lambda: False)
    monkeypatch.setattr(library, "embed", lambda texts: np.ones((len(texts), 4), np.float16))
    docs = tmp_path / "parent" / "docs"
    docs.mkdir(parents=True)
    it = library.Library(tmp_path / "library.db")
    monkeypatch.setattr(it, "start", lambda: None)
    assert it.add(docs) == ""
    yield it, docs
    it.db.close()


def test_a_folder_removed_while_it_is_read_leaves_nothing(lib, monkeypatch):
    it, docs = lib
    (docs / "a.txt").write_text("apple", encoding="utf-8")
    reading, real = threading.Event(), library._text

    def slow(p):
        reading.set()
        time.sleep(0.3)
        return real(p)

    monkeypatch.setattr(library, "_text", slow)
    t = threading.Thread(target=it.refresh)
    t.start()
    assert reading.wait(5)
    it.remove(str(docs))
    t.join(10)
    assert it.counts() == (0, 0, 0) and it.search("apple") == []
    assert it.add(docs.parent) == "" and it.refresh() == 1


def test_a_full_library_makes_room_again(lib, monkeypatch):
    it, docs = lib
    monkeypatch.setattr(library, "MAX_CHUNKS", 3)
    for i in range(6):
        (docs / f"{i}.txt").write_text(f"word{i}", encoding="utf-8")
    it.refresh()
    it.refresh()
    assert it.counts()[0] == 3 and "3 of the 6" in it.folders()[0]["note"]
    (docs / "0.txt").write_text("changed text", encoding="utf-8")
    it.refresh()
    assert it._by_words("changed", 5) and not it._by_words("word0", 5)
    for i in range(3):
        (docs / f"{i}.txt").unlink()
    it.refresh()
    assert it.counts()[0] == 3 and it.folders()[0]["note"] == ""


def test_a_file_that_is_open_elsewhere_keeps_its_passages(lib, monkeypatch):
    it, docs = lib
    note = docs / "note.txt"
    note.write_text("banana one", encoding="utf-8")
    it.refresh()
    note.write_text("banana and cherry", encoding="utf-8")
    real = type(note).open

    def locked(self, *a, **k):
        if self.name == "note.txt":
            raise PermissionError(13, "used by another process")
        return real(self, *a, **k)

    with monkeypatch.context() as m:
        m.setattr(type(note), "open", locked)
        assert it.refresh() == 0 and it.search("banana")
    assert it.refresh() == 1 and it.search("cherry")


def test_half_characters_do_not_stop_the_library(lib, monkeypatch):
    it, docs = lib
    for n in ("a.txt", "b.txt"):
        (docs / n).write_text("kiwi", encoding="utf-8")
    monkeypatch.setattr(library, "_text", lambda p: "bad \ud835 kiwi")
    assert it.refresh() == 2 and it.counts()[0] == 2 and not it.db.in_transaction


def test_another_embedding_model_starts_over(lib, monkeypatch):
    it, docs = lib
    (docs / "a.txt").write_text("apple", encoding="utf-8")
    it.refresh()
    assert it.counts() == (1, 1, 1)
    monkeypatch.setattr(library, "LLM", SimpleNamespace(embed_model="other", host="http://127.0.0.1:9"))
    again = library.Library(it.path)
    assert again.counts() == (1, 1, 0)
    again.db.close()


def test_the_page_learns_why_there_is_no_search_by_meaning(lib, monkeypatch):
    import httpx

    it, docs = lib
    (docs / "a.txt").write_text("apple", encoding="utf-8")
    monkeypatch.setattr(library, "embed", lambda texts: None)
    monkeypatch.setattr(httpx, "get", lambda *a, **k: SimpleNamespace(json=lambda: {"models": [{"name": "qwen3:4b"}]}))
    it.refresh()
    assert "is missing" in it.state
    monkeypatch.setattr(library, "_busy", lambda: True)
    it.refresh()
    assert it.state == library.PAUSED


# ------------------------------------------------------------------ databases and the activity page
@pytest.mark.parametrize("make", [activity.ActivityLog, past_jobs.PastJobs, library.Library])
def test_a_damaged_database_is_put_aside(tmp_path, make):
    path = tmp_path / "x.db"
    path.write_bytes(b"garbage" * 500)
    it = make(path)
    assert path.with_name("x.db.bad").read_bytes().startswith(b"garbage")
    it.remove("nothing") if make is library.Library else it.clear()
    assert not path.with_name("x.db.bad").exists()
    it.db.close()


def test_a_large_file_changed_all_over_is_not_compared(tmp_path):
    before, after = tmp_path / "a.csv", tmp_path / "b.csv"
    rows = [f"{i},{i * 7}" for i in range(9900)]
    before.write_text("\n".join(rows), encoding="utf-8")
    after.write_text("\n".join(r + "9" if i % 3 == 0 else r for i, r in enumerate(rows)), encoding="utf-8")
    assert "9,900 lines before" in activity.difference(before, after, "f")
    after.write_text("\n".join(["new", *rows[1:]]), encoding="utf-8")
    assert "+new" in activity.difference(before, after, "f")


@pytest.mark.parametrize("answer, outcome", [("Opened it.", "answered"), (RuntimeError("no"), "failed")])
def test_quick_commands_are_listed_with_their_answer(monkeypatch, answer, outcome):
    from unittest.mock import MagicMock

    from openpronto.chat import brain

    def quick(_text):
        if isinstance(answer, Exception):
            raise answer
        return answer

    saved = []
    monkeypatch.setattr(brain.instant, "try_run", quick)
    monkeypatch.setattr(brain, "activity", lambda: SimpleNamespace(save=lambda turn, how: saved.append((turn, how)) or 1 / 0))
    me = MagicMock(_desktop_pending="", history=[])
    me.speaker = MagicMock(busy=False)
    me.client.model = "m"
    asyncio.run(brain.Brain._turn(me, "open notepad", "text"))
    (turn, how), = saved
    assert how == outcome and me.idle.set.called and me.speaker.end_turn.called        # also when saving fails
    if outcome == "answered":
        assert turn.steps[-1]["text"] == answer


# ------------------------------------------------------------------ the guessing setting of Ollama
@pytest.fixture
def ollama(tmp_path, monkeypatch):
    """A made-up Ollama 0.50.0 that isn't running, with nothing written to this PC's settings."""
    monkeypatch.setattr(auto_runtime, "DATA_DIR", tmp_path)
    monkeypatch.setenv("LLAMA_ARG_SPEC_TYPE", "x")              # so that it is put back after the test
    monkeypatch.delenv("LLAMA_ARG_SPEC_TYPE")
    monkeypatch.delenv("PRONTO_SPECULATION", raising=False)
    monkeypatch.setattr(auto_runtime, "os", SimpleNamespace(**{**vars(os), "name": "test"}))
    monkeypatch.setattr(auto_runtime, "find_ollama_executable", lambda: "ollama")
    monkeypatch.setattr(auto_runtime, "_installed_ollama_version", lambda _exe: "0.50.0")
    monkeypatch.setattr(auto_runtime, "managed_models_dir", lambda: tmp_path)
    monkeypatch.setattr(auto_runtime.ledger, "record_heal", lambda *a, **k: None)
    it = SimpleNamespace(started=[], asked=[], error=(500, b"unknown value"))

    def http(url, payload=None, timeout=5.0):
        if "generate" not in url:
            raise OSError("not running")
        it.asked.append(payload["model"])
        if it.error:
            raise urllib.error.HTTPError(url, it.error[0], "x", {}, io.BytesIO(it.error[1]))
        return {}

    monkeypatch.setattr(auto_runtime, "_http_json", http)
    monkeypatch.setattr(auto_runtime, "subprocess", SimpleNamespace(Popen=lambda *a, env=None, **k: it.started.append(env.get("LLAMA_ARG_SPEC_TYPE"))))
    return it


def test_a_setting_that_breaks_ollama_stays_off(ollama):
    auto_runtime.ensure_ollama_healthy(wait_s=0)
    check = lambda version="0.50.0": auto_runtime.check_speculation("http://x", version, "m", 2048)  # noqa: E731
    assert "turned that setting off" in check()                 # checked, although only Pronto had set it
    auto_runtime.ensure_ollama_healthy(wait_s=0)
    assert ollama.started == ["ngram-mod", None]
    assert auto_runtime.speculation_env("0.51.0")               # a newer Ollama gets another chance


def test_too_little_memory_is_not_blamed_on_the_setting(ollama, monkeypatch):
    monkeypatch.setenv("LLAMA_ARG_SPEC_TYPE", "ngram-mod")
    ollama.error = (500, b'{"error":"model requires more system memory (9.1 GiB) than is available"}')
    assert auto_runtime.check_speculation("http://x", "0.50.0", "m", 2048) == "" and os.environ["LLAMA_ARG_SPEC_TYPE"] == "ngram-mod"


def test_the_setting_can_be_kept_off(ollama, monkeypatch):
    monkeypatch.setenv("PRONTO_SPECULATION", "0")
    assert auto_runtime.speculation_env("0.50.0") == {}


def test_the_check_waits_for_an_ollama_that_has_the_setting(ollama, monkeypatch):
    models = [{"name": "chat:cloud", "size": 1}, {"name": "big:30b", "size": 9_000}, {"name": "small:1b", "size": 50}]
    answers = {"/api/tags": {"models": models}, "/api/version": {"version": "0.50.0"}, "/api/ps": {"models": []}}
    ask = auto_runtime._http_json
    monkeypatch.setattr(auto_runtime, "_http_json", lambda url, *a, **k: next((v for end, v in answers.items() if url.endswith(end)), None) or ask(url, *a, **k))
    ollama.error, has_it = None, [False]
    monkeypatch.setattr(auto_runtime, "_ollama_speculates", lambda: has_it[0])
    auto_runtime.verify_and_heal("http://127.0.0.1:9", auto_start=False)
    assert not ollama.asked and not auto_runtime._speculation_tested()       # still running without the setting: nothing learned
    has_it[0] = True
    auto_runtime.verify_and_heal("http://127.0.0.1:9", auto_start=False)
    auto_runtime.verify_and_heal("http://127.0.0.1:9", auto_start=False)
    assert ollama.asked == ["small:1b"] and auto_runtime._speculation_tested() == {"works_with": "0.50.0"}
