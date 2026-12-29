"""The coding agent: what it may touch, how it edits, what it proves, and what it says when the work is not done.

The model is a script here. No test talks to Ollama, and every project, undo copy and sandbox folder is in a temporary folder.
"""
from __future__ import annotations

import copy
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from openpronto.coder import coder
from openpronto.safety import safety_gate
from openpronto.coder import sandbox

REAL_REPLY = coder.Model.reply

windows = pytest.mark.skipif(os.name != "nt", reason="Windows only")

GOOD = "def add(a, b):\n    return a + b\n"
BAD = "def add(a, b):\n    return a - b\n"
TEST = "import unittest\n\nfrom calc import add\n\n\nclass T(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(add(2, 3), 5)\n"
UNITTEST = "python -m unittest discover"


@pytest.fixture(autouse=True)
def gate(tmp_path, monkeypatch):
    """An undo store of its own, and no way to reach a real model."""
    own = safety_gate.SafetyGate(tmp_path / "gate.db", tmp_path / "undo")
    monkeypatch.setattr(safety_gate, "gate", own)
    monkeypatch.setattr(coder.Model, "_can", lambda self: [])
    monkeypatch.setattr(coder.Model, "reply", lambda *a, **k: pytest.fail("this test gave the model no script"))
    return own


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    return folder


@pytest.fixture(scope="module")
def sandbox_home(tmp_path_factory):
    return tmp_path_factory.mktemp("sandbox")


@pytest.fixture
def real_sandbox(sandbox_home, monkeypatch):
    """Sandboxed runs happen, in a folder of the test's own."""
    monkeypatch.setattr(tempfile, "tempdir", str(sandbox_home))


@pytest.fixture
def quick(monkeypatch):
    """Instead of a sandboxed run: the tests pass when calc.py adds. Returns the commands that ran."""
    ran = []

    def run_copy(project, lang, args, skip, **_):
        ran.append(" ".join(args))
        works = (Path(project) / "calc.py").is_file() and "a + b" in (Path(project) / "calc.py").read_text(encoding="utf-8")
        return {"exit": 0 if works else 1, "stopped": "", "output": "Ran 1 test in 0.001s\n\nOK" if works else "FAIL: test_add\nAssertionError: -1 != 5\n\nRan 1 test in 0.001s"}

    monkeypatch.setattr(sandbox, "run_copy", run_copy)
    return ran


def put(folder: Path, **files: str) -> None:
    for name, text in files.items():
        (folder / f"{name}.py").write_bytes(text.encode("utf-8"))


def make_job(root: Path, request: str = "Change the program", ask=lambda q: pytest.fail(f"asked: {q}"), turn: str = "t1") -> coder.Job:
    job = coder.Job(coder.Project(root), request, ask, turn=SimpleNamespace(id=turn, step=lambda *a, **k: None))
    job.old_tests = {f for f in job.project.files() if coder._TEST_FILE.search("/" + job.project.name(f))}
    return job


def call(tool: str, **args) -> dict:
    return {"function": {"name": tool, "arguments": args}}


class Script:
    """Stands in for the model: a text is an answer, a call is a tool call, an error is raised, and a function is run first."""

    def __init__(self, monkeypatch, *replies, steps=("Do it",), closing="Here is what I did."):
        self.replies, self.steps, self.closing, self.seen, self.last = list(replies), steps, closing, [], "Done."
        monkeypatch.setattr(coder.Model, "reply", lambda _model, messages, tools=None, schema=None, think=False, most=5000, warmth=0.2: self.reply(messages, tools, schema))

    def reply(self, messages, tools, schema):
        self.seen.append(copy.deepcopy(messages))
        got = {"text": "Done.", "calls": [], "thought": "", "cut": False}
        if schema:
            return got | {"text": self.steps if isinstance(self.steps, str) else json.dumps({"question": False, "steps": [{"do": s, "files": ["calc.py"]} for s in self.steps]})}
        if not tools:
            return got | {"text": self.closing}
        if "You have not run anything" in messages[-1]["content"]:
            return got | {"text": self.last}
        if not self.replies:
            return got
        item = self.replies.pop(0)
        if callable(item):
            item = item()
        if isinstance(item, Exception):
            raise item
        self.last = item if isinstance(item, str) else self.last
        return got | ({"text": item} if isinstance(item, str) else {"text": "", "calls": item if isinstance(item, list) else [item]})

    def told(self) -> str:
        """Everything that was ever sent to the model."""
        return "\n".join(str(m.get("content")) for messages in self.seen for m in messages)


def work(root: Path, request: str = "Fix the add function", ask=lambda q: pytest.fail(f"asked: {q}"), **more) -> tuple[str, dict]:
    return coder.run(request, root, "fake", 8192, ask, **more)


# ------------------------------------------------------------------ paths
@windows
@pytest.mark.parametrize("name", ["../secret.txt", "src/../../secret.txt", "..\\secret.txt", "C:/Windows/win.ini", "C:\\Windows\\win.ini", "/Windows/win.ini", "Q:secret.txt", "C:../secret.txt",
                                  "\\\\localhost\\no-such-share\\a.py", "//localhost/no-such-share/a.py", "\\\\?\\C:\\Windows\\win.ini", ".git/config", "src/../.git/hooks/pre-commit", "'../secret.txt'"])
def test_paths_outside_the_project_are_refused(root, tmp_path, name):
    (tmp_path / "secret.txt").write_text("private", encoding="utf-8")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("private", encoding="utf-8")
    job = make_job(root)
    for tool in ("read_file", "write_file", "edit_file", "delete_file"):
        said = job.use(tool, {"path": name, "content": "x", "old_text": "private", "new_text": "x"})
        assert said.startswith("Not done: ") and "private" not in said, (tool, said)
    assert (tmp_path / "secret.txt").read_text(encoding="utf-8") == "private" and not job.before
    assert (root / ".git" / "config").read_text(encoding="utf-8") == "private"


@windows
def test_a_network_path_is_refused_without_contacting_that_pc(root, monkeypatch):
    """Windows signs in to the other PC as soon as such a path is looked at."""
    looked, real = [], Path.resolve
    monkeypatch.setattr(Path, "resolve", lambda self, *a, **k: looked.append(str(self)) or (self if str(self).startswith("\\\\") else real(self, *a, **k)))
    assert make_job(root).use("read_file", {"path": "//localhost/no-such-share/a.py"}).startswith("Not done: ")
    assert not [p for p in looked if p.startswith("\\\\")]


def test_a_sister_folder_with_the_same_start_is_outside(root):
    other = root.with_name("project-private")
    other.mkdir()
    (other / "a.txt").write_text("private", encoding="utf-8")
    assert make_job(root).use("read_file", {"path": "../project-private/a.txt"}).startswith("Not done: ")


@windows
@pytest.mark.parametrize("name", [".GIT/config", ".Git/config", ".git./config", ".git /config"])
def test_git_files_are_off_limits_however_they_are_spelled(root, name):
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("[core]\n", encoding="utf-8")
    said = make_job(root).use("write_file", {"path": name, "content": "[core]\nfsmonitor = evil.exe\n"})
    assert (root / ".git" / "config").read_text(encoding="utf-8") == "[core]\n", said
    assert said.startswith("Not done: ")


@windows
@pytest.mark.parametrize("name", ["a.py:x", "a.py:x:$DATA", "a.py::$DATA", "new.py:x"])
def test_alternate_data_streams_are_refused(root, name):
    put(root, a="x = 1\n")
    said = make_job(root).use("write_file", {"path": name, "content": "y = 2\n"})
    assert said.startswith("Not done: "), said
    assert (root / "a.py").read_text(encoding="utf-8") == "x = 1\n" and [f.name for f in root.iterdir()] == ["a.py"]


@windows
def test_links_out_of_the_project_are_not_followed(root, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a.txt").write_text("private", encoding="utf-8")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(root / "link"), str(outside)], check=True, capture_output=True)
    job = make_job(root)
    for tool in ("read_file", "write_file", "delete_file", "edit_file"):
        assert "outside the project" in job.use(tool, {"path": "link/a.txt", "content": "x", "old_text": "private", "new_text": "x"})
    assert "outside the project" in job.use("write_file", {"path": "link/new.txt", "content": "x"})
    assert "private" not in job.use("search_text", {"query": "private"}).replace("matches private", "")
    assert job.use("list_files", {}) == "There are no files here."
    assert [f.name for f in outside.iterdir()] == ["a.txt"] and (outside / "a.txt").read_text(encoding="utf-8") == "private"


# ------------------------------------------------------------------ editing
def test_edit_replaces_the_one_exact_place(root):
    put(root, a="x = 1\ny = 2\n")
    job = make_job(root)
    assert job.use("edit_file", {"path": "a.py", "old_text": "y = 2", "new_text": "y = 3"}).startswith("Changed a.py (+1 \u22121 lines)")
    assert (root / "a.py").read_text(encoding="utf-8") == "x = 1\ny = 3\n"
    assert job.summary() == [("a.py", 1, 1, "changed")]


def test_edit_refuses_what_is_ambiguous_missing_or_empty(root):
    text = "x = 1\ny = 2\nx = 1\n"
    put(root, a=text)
    job = make_job(root)
    twice = job.use("edit_file", {"path": "a.py", "old_text": "x = 1", "new_text": "x = 5"})
    assert twice.startswith("Not done: ") and "2 times (lines 1, 3)" in twice
    missing = job.use("edit_file", {"path": "a.py", "old_text": "y = 22", "new_text": "y = 5"})
    assert "is not in a.py" in missing and "The closest part" in missing and "y = 2" in missing
    assert "is empty" in job.use("edit_file", {"path": "a.py", "old_text": " \n", "new_text": "z"})
    assert "are the same" in job.use("edit_file", {"path": "a.py", "old_text": "y = 2", "new_text": "y = 2"})
    assert job.use("edit_file", {"path": "b.py", "old_text": "a", "new_text": "b"}).startswith("There is no file b.py")
    assert (root / "a.py").read_text(encoding="utf-8") == text and not job.before


def test_edit_finds_the_place_when_only_the_indentation_differs(root):
    put(root, a="class A:\n    def f(self):\n        return 1   \n\n    def g(self):\n        return 2\n")
    job = make_job(root)
    said = job.use("edit_file", {"path": "a.py", "old_text": "def f(self):\n    return 1\n", "new_text": "def f(self):\n    if self:\n        return 3\n"})
    assert said.startswith("Changed") and "error" not in said
    assert (root / "a.py").read_text(encoding="utf-8") == "class A:\n    def f(self):\n        if self:\n            return 3\n\n    def g(self):\n        return 2\n"


def test_loose_edit_refuses_two_similar_places(root):
    text = "if a:\n    go(1)\nif b:\n        go(1)\n"
    put(root, a=text)
    assert "is not in a.py" in make_job(root).use("edit_file", {"path": "a.py", "old_text": "\tgo(1)", "new_text": "\tgo(2)"})
    assert (root / "a.py").read_text(encoding="utf-8") == text


def test_line_endings_and_byte_order_mark_stay(root):
    for name, raw in {"crlf.py": b"x = 1\r\ny = 2\r\n", "bom.py": b"\xef\xbb\xbfx = 1\r\ny = 2\r\n", "lf.py": b"x = 1\ny = 2\n"}.items():
        (root / name).write_bytes(raw)
        job = make_job(root)
        assert job.use("edit_file", {"path": name, "old_text": "x = 1\ny = 2", "new_text": "x = 1\ny = 3"}).startswith("Changed")
        assert (root / name).read_bytes() == raw.replace(b"2", b"3")
        assert job.use("write_file", {"path": name, "content": "x = 1\r\ny = 4\r\n"}).startswith("Changed")
        assert (root / name).read_bytes() == raw.replace(b"2", b"4")


def test_editing_a_file_in_an_older_encoding_does_not_damage_it(root):
    raw = "# caf\u00e9\nx = 1\n".encode("cp1252")
    (root / "a.txt").write_bytes(raw)
    said = make_job(root).use("edit_file", {"path": "a.txt", "old_text": "x = 1", "new_text": "x = 2"})
    now = (root / "a.txt").read_bytes()
    assert "\ufffd".encode("utf-8") not in now, "the \u00e9 on another line was destroyed"
    assert now == raw.replace(b"1", b"2") or now == "# caf\u00e9\nx = 2\n".encode("utf-8") or said.startswith("Not done") and now == raw


@pytest.mark.parametrize("line", ["# ... rest of the code", "# rest of your implementation", "// ... existing code ...", "# existing code remains unchanged", "/* remaining functions */",
                                  "<!-- rest of the file -->", "# your code here", "# \u2026 rest of file"])
def test_text_that_leaves_code_out_is_refused(root, line):
    put(root, a=GOOD)
    job = make_job(root)
    for tool, args in (("write_file", {"content": f"x = 1\n{line}\n"}), ("edit_file", {"old_text": "    return a + b", "new_text": f"    {line}"})):
        said = job.use(tool, {"path": "a.py", **args})
        assert said.startswith("Not done: ") and "leaves code out" in said, said
    assert (root / "a.py").read_text(encoding="utf-8") == GOOD and not job.before


def test_a_placeholder_that_was_there_does_not_block_or_excuse_others(root):
    put(root, a="# your code here\nx = 1\ny = 2\n")
    job = make_job(root)
    assert job.use("edit_file", {"path": "a.py", "old_text": "x = 1", "new_text": "x = 3"}).startswith("Changed")
    said = job.use("edit_file", {"path": "a.py", "old_text": "y = 2", "new_text": "# ... rest of the code"})
    assert said.startswith("Not done: "), said


def test_code_fences_and_escaped_line_breaks_are_unwrapped(root):
    job = make_job(root)
    job.use("write_file", {"path": "a.py", "content": f"```python\n{GOOD}```"})
    job.use("write_file", {"path": "b.py", "content": "x = 1\\ny = 2\\nz = 3\\n"})
    job.use("write_file", {"path": "c.json", "content": {"a": 1}})
    assert (root / "a.py").read_text(encoding="utf-8") == GOOD
    assert (root / "b.py").read_text(encoding="utf-8") == "x = 1\ny = 2\nz = 3\n"
    assert json.loads((root / "c.json").read_text(encoding="utf-8")) == {"a": 1}


PAGE = "<!DOCTYPE html>\n<html>\n<head>\n<style>\nh1 { color: red; }\n</style>\n</head>\n<body>\n<h1>Crumb</h1>\n</body>\n</html>\n"


def test_a_closing_fence_alone_does_not_end_up_on_the_page(root):
    job = make_job(root)
    job.use("write_file", {"path": "index.html", "content": PAGE + "```"})
    job.use("write_file", {"path": "notes.md", "content": "Run this:\n```\nls\n```\n"})
    assert (root / "index.html").read_text(encoding="utf-8") == PAGE
    assert (root / "notes.md").read_text(encoding="utf-8").count("```") == 2


@pytest.mark.parametrize("start", ["<style>\nh1 { color: red; }\n", "<!DOCTYPE html>\n<html>\n<head>\n"])
def test_an_edit_that_runs_to_the_end_of_the_page_does_not_double_it(root, start):
    job = make_job(root)
    job.use("write_file", {"path": "index.html", "content": PAGE})
    better = PAGE.replace("red", "green").replace("Crumb", "Crumb bakery")
    job.use("edit_file", {"path": "index.html", "old_text": start, "new_text": better[better.index(start[:7]):]})
    assert (root / "index.html").read_text(encoding="utf-8") == better


def test_an_edit_of_the_end_of_a_page_stays_an_edit(root):
    job = make_job(root)
    job.use("write_file", {"path": "index.html", "content": PAGE})
    job.use("edit_file", {"path": "index.html", "old_text": "</body>\n</html>", "new_text": "<p>Open</p>\n</body>\n</html>"})
    assert (root / "index.html").read_text(encoding="utf-8") == PAGE.replace("</body>", "<p>Open</p>\n</body>")


def test_a_syntax_error_is_reported_at_once(root):
    job = make_job(root)
    said = job.use("write_file", {"path": "a.py", "content": "def f(:\n    pass\n"})
    assert "it has an error now: line 1" in said and "Fix it" in said
    assert "error now" in job.use("write_file", {"path": "b.json", "content": "{'a': 1}"})
    assert [w.split(":")[0] for w in job.leftovers()] == ["a.py", "b.json"]
    assert "error" not in job.use("write_file", {"path": "a.py", "content": "def f():\n    pass\n"})
    assert [w.split(":")[0] for w in job.leftovers()] == ["b.json"]


def test_writing_over_a_folder_is_refused_without_copying_it(root, gate):
    (root / "src").mkdir()
    put(root / "src", a="x = 1\n")
    assert make_job(root).use("write_file", {"path": "src", "content": "x"}).startswith("Not done: ")
    assert not gate.undo_mgr.changes_of("t1"), "the whole folder was copied for an undo that can never work"


# ------------------------------------------------------------------ tests that were there before
def test_old_tests_cannot_be_changed_but_new_ones_can(root):
    put(root, test_calc=TEST)
    job = make_job(root, "Fix the add function", ask=lambda q: True)
    for tool in ("write_file", "edit_file", "delete_file"):
        said = job.use(tool, {"path": "test_calc.py", "content": "pass", "old_text": "5)", "new_text": "-1)"})
        assert "is a test that was there before" in said
    assert (root / "test_calc.py").read_text(encoding="utf-8") == TEST
    assert job.use("write_file", {"path": "test_new.py", "content": TEST}).startswith("Made")
    assert job.use("edit_file", {"path": "test_new.py", "old_text": "5)", "new_text": "6)"}).startswith("Changed")
    assert make_job(root, "Update the tests for the new name").use("edit_file", {"path": "test_calc.py", "old_text": "2, 3), 5", "new_text": "3, 3), 6"}).startswith("Changed")


@pytest.mark.parametrize("request_text", ["Fix add so the tests pass", "Make the tests pass", "Fix the bug in calc.py and run the tests", "Change calc.py so the tests pass", "Update add to make all tests pass"])
def test_wanting_the_tests_to_pass_does_not_allow_changing_them(root, request_text):
    put(root, test_calc=TEST)
    said = make_job(root, request_text).use("edit_file", {"path": "test_calc.py", "old_text": "2, 3), 5", "new_text": "2, 3), -1"})
    assert "is a test that was there before" in said, said


@windows
@pytest.mark.parametrize("name", ["TEST_CALC.py", "./test_calc.py", "test_calc.py.", "test_calc.py "])
def test_old_tests_are_protected_however_they_are_spelled(root, name):
    put(root, test_calc=TEST)
    said = make_job(root, "Fix the add function").use("write_file", {"path": name, "content": "pass\n"})
    assert (root / "test_calc.py").read_text(encoding="utf-8") == TEST, said


# ------------------------------------------------------------------ deleting, commands, undo
def test_deleting_asks_first_and_can_be_undone(root, gate):
    put(root, a=GOOD)
    asked = []
    job = make_job(root, ask=lambda q: asked.append(q) or len(asked) > 1)
    assert "said no" in job.use("delete_file", {"path": "a.py"}) and (root / "a.py").is_file()
    assert job.use("delete_file", {"path": "a.py"}) == "Deleted a.py." and not (root / "a.py").exists()
    assert len(asked) == 2 and "a.py" in asked[0]
    assert job.summary() == [("a.py", 0, 2, "deleted")]
    assert gate.undo_mgr.undo().startswith("Undid") and (root / "a.py").read_text(encoding="utf-8") == GOOD


def test_a_deletion_belongs_to_its_request(root, gate):
    put(root, a=GOOD)
    gate.undo_mgr.working_on("an earlier request")
    make_job(root, ask=lambda q: True).use("delete_file", {"path": "a.py"})
    assert not gate.undo_mgr.changes_of("an earlier request")
    assert gate.undo_mgr.undo_turn("t1") == (1, []) and (root / "a.py").read_text(encoding="utf-8") == GOOD


def test_a_picture_can_be_deleted(root):
    (root / "a.png").write_bytes(b"\x89PNG\x00\x00")
    job = make_job(root, ask=lambda q: True)
    assert job.use("delete_file", {"path": "a.png"}) == "Deleted a.png."
    assert not (root / "a.png").exists()
    job.summary()


def test_a_command_outside_the_sandbox_asks_and_a_no_is_final(root, monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("it ran"))
    asked = []
    job = make_job(root, ask=lambda q: asked.append(q))
    assert "did not allow" in job.use("run", {"command": "git status"})
    assert "said no" in job.use("run", {"command": "git status"})
    assert len(asked) == 1 and "git status" in asked[0] and str(root) in asked[0]
    assert not job.runs


@pytest.mark.parametrize("command", ["python a.py | more", "python a.py > out.txt", "python a.py & del a.py", "python -m pip install x", "echo $env:PATH", "npm install", "del a.py", "python a.py\ndel a.py"])
def test_only_one_plain_program_counts_as_isolated(root, command):
    assert make_job(root)._isolated(command) is None


@windows
def test_what_an_approved_command_changed_can_be_undone(root, gate):
    put(root, a="x = 1\n", gone="y = 1\n", same="z = 1\n")
    (root / "data.bin").write_bytes(b"\x00\x01")
    command = "[IO.File]::WriteAllText(\"$PWD\\a.py\", 'x = 2'); [IO.File]::WriteAllText(\"$PWD\\new.py\", 'n = 1'); [IO.File]::WriteAllBytes(\"$PWD\\data.bin\", @(9)); Remove-Item gone.py"
    asked = []
    job = make_job(root, ask=lambda q: asked.append(q) or True)
    assert "It worked" in job.use("run", {"command": command}) and len(asked) == 1
    assert (root / "a.py").read_text(encoding="utf-8") == "x = 2" and not (root / "gone.py").exists() and (root / "data.bin").read_bytes() == b"\x09"
    assert [(n, kind) for n, _a, _r, kind in job.summary()] == [("a.py", "changed"), ("gone.py", "deleted"), ("new.py", "new")]
    assert gate.undo_mgr.undo_turn("t1") == (4, [])
    assert {f.name: f.read_bytes() for f in root.iterdir()} == {"a.py": b"x = 1\n", "gone.py": b"y = 1\n", "same.py": b"z = 1\n", "data.bin": b"\x00\x01"}


@pytest.mark.parametrize("raw", ["done".encode("utf-16"), b"x" * 1_600_000], ids=["utf-16", "too big"])
def test_a_file_from_a_command_that_cannot_be_read_does_not_break_the_report(root, raw):
    """PowerShell writes UTF-16 with a plain ">", and a log can get big."""
    job = make_job(root)
    kept = job._keep()
    (root / "out.txt").write_bytes(raw)
    job._changed_by_command(kept)
    assert [(row[0], row[3]) for row in job.summary()] == [("out.txt", "new")]


@pytest.mark.parametrize("clock", ["real", "standing still"])
def test_undo_turn_restores_every_file_in_the_right_order(root, gate, monkeypatch, clock):
    put(root, a="v = 1\n", b="w = 1\n")
    if clock != "real":                              # several changes within one tick of the Windows clock
        monkeypatch.setattr(safety_gate.time, "time", lambda t=time.time(): t)
    job = make_job(root, ask=lambda q: True)
    for i in range(1, 6):
        assert job.use("edit_file", {"path": "a.py", "old_text": f"v = {i}", "new_text": f"v = {i + 1}"}).startswith("Changed")
    job.use("write_file", {"path": "sub/new.py", "content": "n = 1"})
    job.use("edit_file", {"path": "sub/new.py", "old_text": "n = 1", "new_text": "n = 2"})
    job.use("write_file", {"path": "b.py", "content": "w = 2"})
    other = make_job(root, turn="t2")
    other.use("write_file", {"path": "c.py", "content": "c = 1"})
    assert gate.undo_mgr.undo_turn("t1") == (8, [])
    assert (root / "a.py").read_bytes() == b"v = 1\n" and (root / "b.py").read_bytes() == b"w = 1\n" and not (root / "sub" / "new.py").exists()
    assert (root / "c.py").is_file()                 # another request's work stays
    assert gate.undo_mgr.undo_turn("t1") == (0, [])


def test_undo_does_not_overwrite_what_the_user_changed_since(root, gate):
    put(root, a="v = 1\n", b="w = 1\n")
    job = make_job(root)
    job.use("write_file", {"path": "a.py", "content": "v = 2"})
    job.use("write_file", {"path": "b.py", "content": "w = 2"})
    put(root, a="mine = True\n")
    done, left = gate.undo_mgr.undo_turn("t1")
    assert done == 1 and len(left) == 1 and "a.py" in left[0]
    assert (root / "a.py").read_bytes() == b"mine = True\n" and (root / "b.py").read_bytes() == b"w = 1\n"


# ------------------------------------------------------------------ the sandbox itself
@windows
def test_a_run_in_the_sandbox_cannot_change_the_project(root, real_sandbox):
    put(root, a="import os, pathlib\nprint(pathlib.Path('data.txt').read_text())\npathlib.Path('data.txt').write_text('changed')\npathlib.Path('new.txt').write_text('x')\n"
                f"try:\n    pathlib.Path(r'{root / 'data.txt'}').write_text('changed')\nexcept OSError:\n    print('closed')\nos.remove('a.py')\nprint('end')\n")
    (root / "data.txt").write_text("original", encoding="utf-8")
    before = {f.name: f.read_bytes() for f in root.iterdir()}
    said = make_job(root).use("run", {"command": "python a.py"})
    assert "It worked" in said and "original" in said and "closed" in said and "end" in said, said
    assert {f.name: f.read_bytes() for f in root.iterdir()} == before


@windows
def test_files_made_by_a_run_are_there_for_the_next_one_only_in_the_copy(root, real_sandbox):
    put(root, a="open('out.txt', 'w').write('made')\n", b="print(open('out.txt').read())\n")
    job = make_job(root)
    said = job.use("run", {"command": "python a.py && python b.py"})
    assert "made" in said and all(ok for _c, ok in job.runs) and len(job.runs) == 2, said
    assert "made" in job.use("run", {"command": "python b.py"})
    assert sorted(f.name for f in root.iterdir()) == ["a.py", "b.py"]


@windows
def test_an_edit_wins_over_what_an_earlier_run_left_in_the_copy(root, real_sandbox):
    put(root, a="print(open('data.txt').read())\nopen('data.txt', 'w').write('from the run')\n")
    (root / "data.txt").write_text("first", encoding="utf-8")
    job = make_job(root)
    job.use("run", {"command": "python a.py"})
    job.use("write_file", {"path": "data.txt", "content": "from the edit"})
    said = job.use("run", {"command": "python a.py"})
    assert "from the edit" in said, said


@windows
def test_a_whole_job_with_the_real_sandbox(root, real_sandbox, monkeypatch):
    put(root, calc=BAD, test_calc=TEST)
    Script(monkeypatch, call("edit_file", path="calc.py", old_text="a - b", new_text="a + b"), "I fixed the sign.")
    answer, report = work(root)
    assert answer.startswith("I fixed the sign.") and f"**Checked:** `{UNITTEST}` passes." in answer and report["passed"] is True
    assert (root / "calc.py").read_text(encoding="utf-8") == GOOD


# ------------------------------------------------------------------ whole jobs
def test_a_failing_test_leads_to_a_fix_and_then_to_checked(root, quick, monkeypatch):
    put(root, calc=BAD, test_calc=TEST)
    script = Script(monkeypatch, call("write_file", path="calc.py", content=BAD.replace("-", "*")), "Fixed!", call("edit_file", path="calc.py", old_text="a * b", new_text="a + b"), "It adds now.")
    answer, report = work(root)
    assert f"**Checked:** `{UNITTEST}` passes, after 1 fix." in answer and answer.startswith("It adds now.")
    assert report["passed"] is True and report["fixes"] == 1 and report["files"] == [("calc.py", 1, 1, "changed")]
    assert "I checked your work, and it is not right yet." in script.told() and "AssertionError: -1 != 5" in script.told()


def never_success(answer: str, report: dict) -> None:
    assert "**Checked:**" not in answer and report["passed"] is not True, answer


def test_a_job_that_ends_with_failing_tests_says_so(root, quick, monkeypatch):
    put(root, calc=BAD, test_calc=TEST)
    tries = [r for op in ("*", "/", "%", "//") for r in (call("write_file", path="calc.py", content=BAD.replace("-", op)), "All tests pass now!")]
    Script(monkeypatch, *tries, closing="It does not add yet.")
    answer, report = work(root)
    never_success(answer, report)
    assert "**Not finished:**" in answer and "fails and failed before too" in answer and answer.startswith("It does not add yet.")
    assert "All tests pass" not in answer and report["problem"] and report["fixes"] <= coder.MAX_FIXES


def reviewing(monkeypatch, script: Script, *points) -> None:
    """Answers to the review of the finished work, one list of points each time."""
    left = list(points)

    def reply(_model, messages, tools=None, schema=None, think=False, most=5000):
        if schema and "points" in schema["properties"]:
            item = left.pop(0) if left else []
            if isinstance(item, Exception):
                raise item
            return {"text": json.dumps({"points": item}), "calls": [], "thought": "", "cut": False}
        return script.reply(messages, tools, schema)

    monkeypatch.setattr(coder.Model, "reply", reply)


OPEN = {"asked": "add adds", "what_the_code_does": "it returns nothing for text", "verdict": "gap"}


def test_what_a_review_finds_open_is_done_and_checked_again(root, quick, monkeypatch):
    put(root, calc=BAD, test_calc=TEST)
    script = Script(monkeypatch, call("write_file", path="calc.py", content=GOOD), "Fixed.", call("write_file", path="calc.py", content=GOOD + "\n\ndef more():\n    return 1\n"), "Added more.")
    reviewing(monkeypatch, script, [OPEN, {"asked": "x", "what_the_code_does": "y", "verdict": "fine"}])
    answer, report = work(root)
    assert answer.startswith("Added more.") and "**Checked:**" in answer and report["files"] == [("calc.py", 5, 1, "changed")]
    assert "add adds: it returns nothing for text" in script.told() and len(quick) == 3


def test_a_fix_after_the_review_that_breaks_the_tests_is_not_called_checked(root, quick, monkeypatch):
    put(root, calc=BAD, test_calc=TEST)
    stop = []
    script = Script(monkeypatch, call("write_file", path="calc.py", content=GOOD), "Fixed.", call("write_file", path="calc.py", content=BAD), lambda: stop.append(1) or "Done.")
    reviewing(monkeypatch, script, [OPEN])
    answer, report = work(root, stopped=lambda: bool(stop))
    never_success(answer, report)


def test_what_got_lost_while_repairing_is_found_by_the_second_look(root, quick, monkeypatch):
    put(root, calc=BAD, test_calc=TEST)
    more = GOOD + "\n\ndef more():\n    return 1\n"
    script = Script(monkeypatch, call("write_file", path="calc.py", content=GOOD), "Fixed.", call("write_file", path="calc.py", content=more), "Added more.",
                    call("write_file", path="calc.py", content=more + "\n\ndef lost():\n    return 2\n"), "Put it back.")
    lost = {"asked": "remove removes", "what_the_code_does": "there is no such command", "verdict": "gap"}
    reviewing(monkeypatch, script, [OPEN], [lost], [lost])
    answer, report = work(root)
    assert "remove removes: there is no such command" in script.told() and "def lost" in (root / "calc.py").read_text(encoding="utf-8")
    assert answer.startswith("Put it back.") and report["fixes"] == 2 and report["passed"] is True        # and not a third look


def test_a_wrong_review_does_not_ruin_work_that_passed(root, quick, monkeypatch):
    put(root, calc=BAD, test_calc=TEST)
    script = Script(monkeypatch, call("write_file", path="calc.py", content=GOOD), "Fixed.", call("write_file", path="calc.py", content=BAD), call("write_file", path="extra.py", content="x = 1\n"), *["Better."] * 9)
    reviewing(monkeypatch, script, [OPEN])
    answer, report = work(root)
    assert (root / "calc.py").read_text(encoding="utf-8") == GOOD and not (root / "extra.py").exists()
    assert answer.startswith("Fixed.") and "went back to the version that passed" in answer and "add adds" in answer and report["passed"] is True


def test_a_review_that_fails_does_not_lose_finished_work(root, quick, monkeypatch):
    put(root, calc=BAD, test_calc=TEST)
    reviewing(monkeypatch, Script(monkeypatch, call("write_file", path="calc.py", content=GOOD), "Fixed."), RuntimeError("out of memory"))
    answer, report = work(root)
    assert answer.startswith("Fixed.") and report["passed"] is True


def test_a_huge_script_in_the_project_does_not_end_a_job_that_removes_a_function(root, quick, monkeypatch):
    put(root, calc=BAD + "\n\ndef old_helper():\n    return 1\n", test_calc=TEST)
    (root / "vendor.js").write_bytes(b"x" * 1_600_000)
    Script(monkeypatch, call("write_file", path="calc.py", content=GOOD), "Fixed.")
    assert work(root)[1]["passed"] is True


def test_a_function_lost_in_an_edit_is_noticed(root):
    put(root, a="import os\n\n\ndef helper():\n    return os.name\n\n\ndef go():\n    return helper()\n")
    job = make_job(root)
    said = job.use("edit_file", {"path": "a.py", "old_text": "def helper():\n    return os.name\n", "new_text": ""})
    assert "took out helper" in said and "not defined" in said
    assert job.leftovers() and "helper" in job.leftovers()[0]


APP = "def main(args):\n    if args == [\"list\"]:\n        return 1\n    elif args[0] == \"add\":\n        return 2\n    return 0\n"


def test_a_command_lost_in_an_edit_is_noticed(root, monkeypatch):
    put(root, a=APP)
    job = make_job(root)
    said = job.use("edit_file", {"path": "a.py", "old_text": "    if args == [\"list\"]:\n        return 1\n    elif args[0] == \"add\":", "new_text": "    if args[0] == \"remove\":\n        return 3\n    elif args[0] == \"add\":"})
    assert "case for 'list' is no longer" in said and job.lost_cases() == ["list"]
    asked = []
    monkeypatch.setattr(coder.Model, "reply", lambda _m, messages, **k: asked.append(messages[0]["content"]) or {"text": "{}", "calls": [], "thought": "", "cut": False})
    coder._review(job, coder.Model("m", 8192, lambda: False), "add remove", "")
    assert "does not any more: 'list'" in asked[0]
    said = job.use("edit_file", {"path": "a.py", "old_text": "    return 0\n", "new_text": "    if args == [\"list\"]:\n        return 1\n    return 0\n"})
    assert "no longer" not in said and not job.lost_cases()


@pytest.mark.parametrize("request_, wants", [
    ("Add top_customers(db, n), and write tests for it.", True), ("Fix it and add a test", True), ("Build a parser with unit tests", True), ("Write one unit test for add", True),
    ("Fix the failing test", False), ("Make the tests pass", False), ("make all tests pass", False), ("Add a test page", False), ("Add subtract. No tests, please, only write the code", False), ("Fix the bug and run tests", False)])
def test_whether_the_user_asked_for_tests(root, request_, wants):
    put(root, calc=GOOD)
    job = make_job(root)
    job.use("write_file", {"path": "calc.py", "content": GOOD + "\n\ndef sub(a, b):\n    return a - b\n"})
    assert coder.tests_missing(job, request_) is wants


def test_tests_count_only_when_they_are_on_disk(root):
    put(root, calc=GOOD, test_calc=TEST)
    job = make_job(root)
    job.use("edit_file", {"path": "calc.py", "old_text": "a + b", "new_text": "b + a"})
    assert coder.tests_missing(job, "Add tests for add")
    job.use("edit_file", {"path": "test_calc.py", "old_text": "add(2, 3), 5)\n", "new_text": "add(2, 3), 5)\n\n    def test_zero(self):\n        self.assertEqual(add(0, 0), 0)\n"})
    assert not coder.tests_missing(job, "Add tests for add")
    said = coder.footer({"files": [("calc.py", 1, 0, "changed")], "proof": "`x` passes", "passed": True, "fixes": 0, "question": False, "tests_missing": True})
    assert "none was added" in said and "Not done" in said


def test_cases_in_other_ways_of_writing_them():
    assert coder.cases('match x:\n    case "a":\n        pass\n', ".py") == {"a"} and coder.cases('p.add_parser("b")\nif x in ("c", "d"): pass\n', ".py") == {"b", "c", "d"}
    assert coder.cases("switch (x) { case 'a': break }\nif (y === \"b\") {}", ".js") == {"a", "b"} and coder.cases("def (", ".py") == set() and coder.cases(None, ".py") == set()


def test_a_model_that_only_writes_unreadable_calls_ends_with_a_clear_message(root, quick, monkeypatch):
    import io
    import urllib.error

    put(root, calc=BAD, test_calc=TEST)
    monkeypatch.setattr(coder, "_make_plan", lambda *a: (False, [{"do": "Fix it", "files": []}]))
    warmths = []

    def refuse(req, timeout=0):
        warmths.append(json.loads(req.data)["options"]["temperature"])
        raise urllib.error.HTTPError(req.full_url, 500, "Internal Server Error", {}, io.BytesIO(b'{"error": "invalid character \'a\' after object key:value pair"}'))

    monkeypatch.setattr(coder.Model, "reply", REAL_REPLY)
    monkeypatch.setattr(coder.urllib.request, "urlopen", refuse)
    with pytest.raises(RuntimeError, match="stronger model"):
        work(root)
    assert len(warmths) == 4 and len(set(warmths)) == 4         # never the same try twice
    assert (root / "calc.py").read_text(encoding="utf-8") == BAD


def test_the_same_failure_again_and_again_stops(root, quick, monkeypatch):
    put(root, calc=GOOD, test_calc=TEST)
    Script(monkeypatch, call("write_file", path="calc.py", content=BAD), *["I think it is right."] * 50)
    answer, report = work(root)
    never_success(answer, report)
    assert report["fixes"] == 2 and len(quick) <= 5


def test_the_round_limit_ends_a_job_without_claiming_success(root, quick, monkeypatch):
    put(root, calc=BAD, test_calc=TEST)
    monkeypatch.setattr(coder, "MAX_ROUNDS", 3)
    script = Script(monkeypatch, *[call("write_file", path="calc.py", content=f"{BAD}x = {i}\n") for i in range(99)])
    answer, report = work(root)
    never_success(answer, report)
    assert "**Not finished:**" in answer and len(script.replies) >= 99 - 3 * (1 + coder.MAX_FIXES)


def test_stopped_in_the_first_step(root, quick, monkeypatch):
    put(root, calc=GOOD, test_calc=TEST)
    stop = []
    Script(monkeypatch, call("write_file", path="calc.py", content=BAD), lambda: stop.append(1) or "All done.")
    answer, report = work(root, stopped=lambda: bool(stop))
    never_success(answer, report)
    assert answer.startswith("Stopped.") and "`calc.py` changed" in answer


def test_stopped_in_a_later_step_does_not_repeat_the_earlier_proof(root, quick, monkeypatch):
    put(root, calc=GOOD, test_calc=TEST)
    stop = []
    Script(monkeypatch, call("write_file", path="calc.py", content=GOOD + "x = 1\n"), "Step one is done.",
           call("write_file", path="calc.py", content=BAD), lambda: stop.append(1) or "Done.", steps=("Add x", "Change add"))
    answer, report = work(root, stopped=lambda: bool(stop))
    assert (root / "calc.py").read_text(encoding="utf-8") == BAD
    never_success(answer, report)


def test_a_failure_let_through_half_way_counts_when_the_work_ends_there(root, quick, monkeypatch):
    put(root, calc=BAD, test_calc=TEST)
    stop = []
    Script(monkeypatch, call("write_file", path="calc.py", content=BAD + "x = 1\n"), "Step one is done.", lambda: stop.append(1) or "Done.", steps=("Add x", "Fix add"))
    answer, report = work(root, stopped=lambda: bool(stop))
    never_success(answer, report)
    assert "**Not finished:**" in answer


def test_code_that_does_not_start_ends_the_job(root, quick, monkeypatch):
    script = Script(monkeypatch, call("write_file", path="a.py", content="def f(:\n"), *["Done."] * 20, steps=("Write a", "Write b"))
    answer, report = work(root, "Build a program")
    never_success(answer, report)
    assert "**Not finished:** an error in the code." in answer and "Do step 2 now" not in script.told()


@pytest.mark.parametrize("case", ["no tests", "not allowed"])
def test_a_check_that_checked_nothing_is_not_called_checked(root, monkeypatch, case):
    put(root, calc=GOOD, test_calc="import unittest\n")
    if case == "not allowed":
        (root / "package.json").write_text('{"scripts": {"test": "jest"}}', encoding="utf-8")
    monkeypatch.setattr(sandbox, "run_copy", lambda *a, **k: {"exit": 0, "stopped": "", "output": "Ran 0 tests in 0.000s\n\nOK"})
    Script(monkeypatch, call("write_file", path="calc.py", content=BAD), "Changed.")
    answer, report = work(root, "Change add to subtract", ask=lambda q: False)
    never_success(answer, report)
    assert report["files"]


def test_broken_tool_calls_do_not_end_the_job(root, quick, monkeypatch):
    put(root, calc=BAD, test_calc=TEST)
    script = Script(monkeypatch, RuntimeError("invalid character in tool call"), {"function": {"name": "write_file", "arguments": "{broken"}}, call("no_such_tool", x=1),
                    call("read_file", path="calc.py", start_line="first"), call("write_file"), {"function": {"name": "edit_file", "arguments": json.dumps({"path": "calc.py", "old_text": "a - b", "new_text": "a + b"})}}, "Fixed.")
    answer, report = work(root)
    assert report["passed"] is True and answer.startswith("Fixed.")
    assert "not valid JSON" in script.told() and "There is no tool called no_such_tool" in script.told()


@pytest.mark.parametrize("arguments", [["calc.py"], "[1, 2]", '"calc.py"', "7"], ids=str)
def test_tool_arguments_that_are_no_object_do_not_end_the_job(root, quick, monkeypatch, arguments):
    put(root, calc=BAD, test_calc=TEST)
    Script(monkeypatch, {"function": {"name": "read_file", "arguments": arguments}}, call("write_file", path="calc.py", content=GOOD), "Fixed.")
    assert work(root)[1]["passed"] is True


def test_the_conversation_only_holds_arguments_that_can_be_sent_back(root, quick, monkeypatch):
    """The chat service answers a history whose arguments are text with an error, every time."""
    put(root, calc=BAD, test_calc=TEST)
    script = Script(monkeypatch, {"function": {"name": "write_file", "arguments": "{broken"}}, "Done.")
    work(root)
    sent = [c["function"]["arguments"] for messages in script.seen for m in messages for c in m.get("tool_calls") or []]
    assert sent and all(isinstance(a, dict) for a in sent)


def test_replies_that_stay_broken_end_in_an_error_and_not_in_a_loop(root, quick, monkeypatch):
    put(root, calc=BAD)
    script = Script(monkeypatch, *[RuntimeError("broken")] * 50)
    with pytest.raises(RuntimeError):
        work(root)
    assert len(script.replies) == 46


def test_work_on_disk_is_still_checked_when_later_replies_stay_broken(root, quick, monkeypatch):
    put(root, calc=BAD, test_calc=TEST)
    Script(monkeypatch, call("write_file", path="calc.py", content=GOOD), *[RuntimeError("broken")] * 4)
    _answer, report = work(root)
    assert report["passed"] is True


def test_a_plan_that_cannot_be_read_becomes_one_step(root, quick, monkeypatch):
    put(root, calc=BAD, test_calc=TEST)
    Script(monkeypatch, call("write_file", path="calc.py", content=GOOD), "Fixed.", steps="{no plan")
    _answer, report = work(root)
    assert report["steps"] == 1 and report["passed"] is True


def test_the_same_call_over_and_over_ends_the_step(root, quick, monkeypatch):
    put(root, calc=GOOD)
    script = Script(monkeypatch, *[call("read_file", path="calc.py")] * 30)
    answer, _report = work(root)
    assert len(script.replies) == 26 and "You did exactly this already" in script.told() and "No files were changed." in answer


def test_a_question_changes_nothing(root, quick, monkeypatch):
    put(root, calc=GOOD, test_calc=TEST)
    script = Script(monkeypatch, call("write_file", path="calc.py", content=BAD), "It is in calc.py.")
    answer, report = work(root, "Where is the sum calculated?")
    assert answer == "It is in calc.py." and report["question"] and not quick
    assert "There is no tool called write_file here" in script.told() and (root / "calc.py").read_text(encoding="utf-8") == GOOD


# ------------------------------------------------------------------ keeping the conversation short
def long_talk(rounds: int = 12) -> list[dict]:
    talk = [{"role": "system", "content": "s" * 900}, {"role": "user", "content": "u" * 900}]
    for i in range(rounds):
        talk += [{"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "write_file", "arguments": {"path": f"{i}.py", "content": "x = 1\n" * 300}}}]},
                 {"role": "tool", "tool_name": "write_file", "content": "y" * 1500}]
    return talk


def test_shorten_keeps_the_conversation_valid():
    model = coder.Model("fake", 8192, lambda: False)
    talk = long_talk()
    was = copy.deepcopy(talk)
    model.shorten(talk)
    assert [m["role"] for m in talk] == [m["role"] for m in was]
    assert talk[:2] == was[:2] and talk[-6:] == was[-6:]
    for m in talk[2:-6]:
        for c in m.get("tool_calls") or []:
            args = c["function"]["arguments"]
            assert c["function"]["name"] == "write_file" and args["path"].endswith(".py") and args["content"] == "[300 lines, now in the file]"
        assert len(m["content"]) < 300
    json.dumps(talk)
    again = copy.deepcopy(talk)
    model.used = 8000
    model.shorten(talk)
    assert talk == again                             # nothing is cut twice


def test_shorten_leaves_a_short_conversation_alone():
    talk = long_talk(1)
    was = copy.deepcopy(talk)
    coder.Model("fake", 8192, lambda: False).shorten(talk)
    assert talk == was


def test_a_file_can_be_read_again_after_its_text_was_shortened(root, monkeypatch):
    for n in "abcdefgh":
        put(root, **{n: f"# start of {n}\n" + "x = 1\n" * 1200 + f"# end of {n}\n"})
    script = Script(monkeypatch, *[call("read_file", path=f"{n}.py") for n in "abcdefgh"], call("read_file", path="a.py"), "Read.")
    model = coder.Model("fake", 8192, lambda: False)
    talk = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
    coder._work(make_job(root), model, talk, coder.READING, "Reading")
    assert "[shortened; read it again if you need it]" in script.told()
    assert "# end of a" in talk[-1]["content"], talk[-1]["content"][:200]


# ------------------------------------------------------------------ look_up
def test_look_up_reads_real_signatures(root):
    put(root, calc='def add(a: int, b: int = 2) -> int:\n    """Add two numbers."""\n    return a + b\n\n\nclass Box:\n    def __init__(self, size):\n        pass\n\n    def open(self):\n        pass\n')
    (root / "boom.py").write_text("raise SystemExit('this was imported')\n\ndef f(x):\n    pass\n", encoding="utf-8")
    p = coder.Project(root)
    assert coder.look_up(p, "calc.add") == "def add(a: int, b: int=2) -> int\nAdd two numbers."
    assert coder.look_up(p, "calc.Box").startswith("class Box(self, size)") and "Methods: open" in coder.look_up(p, "calc.Box")
    assert coder.look_up(p, "boom.f") == "def f(x)"
    said = coder.look_up(p, "calc.ad")
    assert "is not in its source" in said and "add" in said
    assert "was not found" in coder.look_up(p, "no_such_library_here.thing")
    for bad in ("", "..", "a b;c", "C:\\x"):
        assert coder.look_up(p, bad) == "Give a name such as json.dumps."


@windows
def test_look_up_knows_python_itself(root):
    said = coder.look_up(coder.Project(root), "json.dumps")
    assert said.startswith("def dumps(obj, *, skipkeys=False") and "Serialize" in said


def test_look_up_reads_type_files_of_packages(root):
    types = root / "node_modules" / "@types" / "tiny"
    types.mkdir(parents=True)
    (types / "index.d.ts").write_text("export function useTiny(a: number): string;\n", encoding="utf-8")
    assert "useTiny(a: number): string" in coder.look_up(coder.Project(root), "tiny.useTiny")


# ------------------------------------------------------------------ pages
@windows
def test_page_errors_sees_script_errors(root, caplog):
    if coder._browser() is None:
        pytest.skip("no browser on this PC")
    page = root / "my page.html"
    page.write_text("<!doctype html><script>\nnope();\n</script>", encoding="utf-8")
    with caplog.at_level("INFO", logger="jarvis.coder"):
        errors = coder.page_errors(page)
    if "page not checked" in caplog.text:
        pytest.skip("the browser did not answer in time")
    assert any("nope is not defined" in e and "line 2" in e for e in errors), errors


@windows
def test_a_page_whose_script_is_missing_has_an_error(root):
    if coder._browser() is None:
        pytest.skip("no browser on this PC")
    job = make_job(root)
    job.use("write_file", {"path": "index.html", "content": "<!doctype html><script src='missing.js'></script><p>Hi</p>"})
    assert any("missing.js" in e for e in job.pages())


def test_page_errors_without_a_browser(root, monkeypatch):
    monkeypatch.setattr(coder, "_browser", lambda: None)
    assert coder.page_errors(root / "a.html") == []


def test_a_page_with_errors_is_not_finished(root, monkeypatch):
    monkeypatch.setattr(coder, "_browser", lambda: root)
    monkeypatch.setattr(coder, "page_errors", lambda page, *_: ["Uncaught ReferenceError: x"] if "nope" in page.read_text(encoding="utf-8") else [])
    Script(monkeypatch, call("write_file", path="index.html", content="<script>nope()</script>"), "Done.", call("write_file", path="index.html", content="<p>Hi</p>"), "Fixed.")
    answer, report = work(root, "Build a page")
    assert report["fixes"] == 1 and "**Checked:** the page opens without errors, after 1 fix." in answer


@pytest.mark.parametrize("case", ["build step", "browser too slow"])
def test_a_page_that_was_not_opened_is_not_called_checked(root, monkeypatch, case):
    monkeypatch.setattr(coder, "_browser", lambda: root / "browser.exe")
    if case == "build step":
        (root / "package.json").write_text('{"scripts": {"build": "vite"}}', encoding="utf-8")
    real = subprocess.run

    def run(cmd, *a, **k):
        if "browser.exe" in str(cmd[0]):
            raise subprocess.TimeoutExpired(cmd, 25)
        return real(cmd, *a, **k)

    monkeypatch.setattr(subprocess, "run", run)
    Script(monkeypatch, call("write_file", path="index.html", content="<p>Hi</p>"), "Done.")
    answer, report = work(root, "Build a page")
    never_success(answer, report)
    assert "opens without errors" not in answer


def test_a_huge_page_next_to_a_changed_script_does_not_break_the_check(root, monkeypatch):
    monkeypatch.setattr(coder, "page_errors", lambda page, *_: [])
    (root / "report.html").write_bytes(b"x" * 1_600_000)
    job = make_job(root)
    job.use("write_file", {"path": "app.js", "content": "let a = 1;"})
    assert job.pages() == []


# ------------------------------------------------------------------ projects
@windows
def test_not_a_project(tmp_path, monkeypatch):
    home = tmp_path / "home"
    for n in ("Desktop/shop", "Documents", ".config", "AppData/Local", "AppData/Roaming/App"):
        (home / n).mkdir(parents=True)
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("APPDATA", str(home / "AppData" / "Roaming"))
    for bad in (Path(home.anchor), tmp_path, home, home / "Desktop", home / "Documents", home / "AppData", home / ".config", home / "AppData/Roaming/App", home / "Desktop/shop/../..",
                Path(os.environ["SystemRoot"]) / "System32", home / "missing"):
        assert coder.not_a_project(bad), bad
    assert coder.not_a_project(home / "Desktop" / "shop") == ""


def test_the_test_command_is_found(root):
    p = coder.Project(root)
    assert p.test_command() == ""
    put(root, calc=GOOD)
    assert p.test_command() == ""
    put(root, test_calc=TEST)
    assert p.test_command() == UNITTEST
    put(root, test_more="def test_x():\n    assert True\n")
    assert p.test_command() == "python -m pytest -q"
    (root / "package.json").write_text('{"scripts": {"test": "echo \\"Error: no test specified\\" && exit 1"}}', encoding="utf-8")
    assert p.test_command() == "python -m pytest -q"
    (root / "package.json").write_text('{"scripts": {"test": "jest"}}', encoding="utf-8")
    assert p.test_command() == "npm test"


def test_the_test_command_for_a_tests_folder_and_for_node(root):
    p = coder.Project(root)
    (root / "sum.test.js").write_text("", encoding="utf-8")
    assert p.test_command() == "node --test"
    (root / "tests").mkdir()
    put(root / "tests", test_calc=TEST)
    assert p.test_command() == f"{UNITTEST} -s tests"
    put(root / "tests", __init__="")
    assert p.test_command() == f"{UNITTEST} -s tests -t ."
    (root / "sum.test.js").unlink()
    (root / "node_modules" / "x").mkdir(parents=True)
    (root / "node_modules" / "x" / "a.test.js").write_text("", encoding="utf-8")
    assert "node_modules" not in " ".join(p.name(f) for f in p.files())


# ------------------------------------------------------------------ the footer
def test_footer_says_what_was_proven():
    report = {"files": [("a.py", 3, 1, "changed")], "proof": "`x` passes", "passed": True, "fixes": 0, "question": False}
    assert coder.footer(report) == "\n\n**Files**\n- `a.py` changed, +3 \u22121\n\n**Checked:** `x` passes."
    assert coder.footer(report | {"fixes": 2}).endswith("**Checked:** `x` passes, after 2 fixes.")
    assert coder.footer(report | {"passed": False, "proof": "`x` fails"}).endswith("**Not finished:** `x` fails.")
    assert "**Not checked by a test.**" in coder.footer(report | {"proof": "", "passed": None})
    assert "hecked" not in coder.footer(report | {"proof": "", "passed": None}, stopped=True)
    nothing = report | {"files": [], "proof": "", "passed": None}
    assert coder.footer(nothing) == "\n\nNo files were changed." and coder.footer(nothing | {"question": True}) == ""
    many = coder.footer(report | {"files": [(f"{i}.py", 1, 0, "new") for i in range(25)]})
    assert many.count("- `") == 20 and "- and 5 more" in many


def test_the_same_function_is_not_added_twice(root):
    put(root, calc="def add(a, b):\n    return a + b\n")
    job = make_job(root)
    said = job.use("edit_file", {"path": "calc.py", "old_text": "    return a + b\n", "new_text": "    return a + b\n\n\ndef add(a, b):\n    return b + a\n"})
    assert "twice" in said and (root / "calc.py").read_text().count("def add") == 1


def test_a_test_that_this_job_added_can_be_corrected(root):
    old = "from calc import add\n\n\ndef test_old():\n    assert add(1, 2) == 3\n"
    put(root, calc="def add(a, b):\n    return a + b\n", test_calc=old)
    job = make_job(root)
    job.use("edit_file", {"path": "test_calc.py", "old_text": "    assert add(1, 2) == 3\n", "new_text": "    assert add(1, 2) == 3\n\n\ndef test_new():\n    assert add(1, 1) == 3\n"})
    job.use("edit_file", {"path": "test_calc.py", "old_text": "add(1, 1) == 3", "new_text": "add(1, 1) == 2"})
    assert (root / "test_calc.py").read_text() == old + "\n\ndef test_new():\n    assert add(1, 1) == 2\n"
    assert "before" in job.use("edit_file", {"path": "test_calc.py", "old_text": "add(1, 2) == 3", "new_text": "add(1, 2) == 4"})


def test_a_missing_name_comes_with_the_file_that_has_it(root):
    put(root, notes="def save(x):\n    pass\n")
    said = make_job(root).use("write_file", {"path": "main.py", "content": "import notes\n\nsave([])\n"})
    assert "notes.py has save" in said and "notes.save" in said


def test_a_weak_model_comes_with_advice():
    assert "gemma4:12b" in coder.advice("qwen3-vl:8b-instruct", ["qwen3-vl:8b-instruct"])
    assert coder.advice("gemma4:12b", ["gemma4:12b"]) == "" == coder.advice("qwen3:8b", ["qwen3:8b", "gemma4:12b"])


def test_only_a_plain_fix_is_told_to_add_nothing():
    assert coder.only_a_fix("A test fails. Find out why and fix the code.")
    assert coder.only_a_fix("Fix slug.js.")
    assert not coder.only_a_fix("Fix the total and add a test for it.")
    assert not coder.only_a_fix("Build a to-do app.")
    assert "{extra}" in coder.REVIEW


@pytest.mark.parametrize("request_, no", [
    ("Fix the cause everywhere, not just where the test hits it. Then write tests for it.", False),
    ("Add a filter without tests", True), ("Add a filter. Don't write any tests", True), ("Add a filter, no new tests", True),
])
def test_when_somebody_wants_no_tests(request_, no):
    assert bool(coder._NO_TESTS.search(request_)) is no


@pytest.mark.parametrize("expected, stays", [(0, True), (9, False)])
def test_missing_tests_get_a_round_of_their_own(root, monkeypatch, expected, stays):
    put(root, calc=GOOD, test_calc=TEST)
    job = make_job(root)
    job.use("edit_file", {"path": "calc.py", "old_text": "a + b", "new_text": "b + a"})

    def write(job, *_a, **_k):
        if "test_zero" not in (root / "test_calc.py").read_text():
            job.use("edit_file", {"path": "test_calc.py", "old_text": "add(2, 3), 5)\n", "new_text": f"add(2, 3), 5)\n\n    def test_zero(self):\n        self.assertEqual(add(0, 0), {expected})\n"})
        return "Done"

    monkeypatch.setattr(coder, "_work", write)
    problem, _seen = coder._add_tests(job, None, "Add tests for add", lambda extra="": [], [], job.project.test_command(), True, ("", "before"))
    assert not problem and ("test_zero" in (root / "test_calc.py").read_text()) is stays      # a wrong test is taken out again
    assert "b + a" in (root / "calc.py").read_text()


@pytest.mark.parametrize("old, new, fine", [
    ("from calc import add", "from calc import add, sub", True), ("from calc import add", "from calc import sub, add", True),
    ("from calc import add", "from calc import sub", False), ("from calc import add", "from fake import add, sub", False),
    ("from calc import add", "from calc import sub as add, sub", False),
    ("import { add } from './calc.js'", "import { add, sub } from './calc.js'", True), ("import { add } from './calc.js'", "import { add, sub } from './fake.js'", False),
    ("const { add } = require('./calc')", "const { add, sub } = require('./calc')", True),
])
def test_an_import_in_an_old_test_may_only_get_longer(old, new, fine):
    was, text = f"{old}\ncheck(add(2, 3), 5)\n", f"{new}\ncheck(add(2, 3), 5)\ncheck(sub(3, 2), 1)\n"
    assert (coder._count(coder._with_longer_imports(was, text), text)[1] == 0) is fine


def test_a_new_test_can_import_what_it_tests(root):
    put(root, calc=GOOD, test_calc=TEST)
    job = make_job(root)
    job.use("write_file", {"path": "calc.py", "content": GOOD + "\n\ndef sub(a, b):\n    return a - b\n"})
    longer = TEST.replace("import add", "import add, sub").replace("add(2, 3), 5)\n", "add(2, 3), 5)\n\n    def test_sub(self):\n        self.assertEqual(sub(3, 2), 1)\n")
    assert "Not done" not in job.use("write_file", {"path": "test_calc.py", "content": longer})
    assert "test_sub" in (root / "test_calc.py").read_text()
    assert "is a test that was there" in job.use("edit_file", {"path": "test_calc.py", "old_text": "add(2, 3), 5)", "new_text": "add(2, 3), 6)"})
