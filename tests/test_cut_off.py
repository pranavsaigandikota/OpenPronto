"""Jobs that were cut off can be carried on, and lessons or skills that don't help are left out."""
from __future__ import annotations

import subprocess
import sys

import pytest

from openpronto.memory import cut_off, past_jobs


@pytest.fixture
def jobs(tmp_path):
    return cut_off.CutOff(tmp_path / "cut_off.db")


def test_a_job_that_ends_leaves_nothing_behind(jobs, monkeypatch):
    job = jobs.begin("window", "k", "sort C:/x")
    jobs.about_to("k", "Moving a.txt")
    jobs.did("k", "moved a.txt to b")
    jobs.end(job)
    monkeypatch.setattr(cut_off, "_alive", lambda *_a: False)
    assert jobs.left("window") == []


def test_what_was_done_and_what_had_begun_is_known_afterwards(jobs, monkeypatch):
    jobs.begin("window", "k", "raise the prices", "raise the prices\n\nprices.csv: 1")
    for step in ("wrote a.csv", ""):
        jobs.about_to("k", "Writing a file")
        jobs.did("k", step)
    jobs.about_to("k", "Writing b.csv")
    assert jobs.left("window") == [], "its Pronto still runs"
    monkeypatch.setattr(cut_off, "_alive", lambda *_a: False)
    assert jobs.left("terminal") == []
    (row,) = jobs.left("window")
    assert row["done"] == ["wrote a.csv"] and row["now"] == "Writing b.csv" and row["typed"] == "raise the prices"
    again = cut_off.request_again(row)
    assert "prices.csv: 1" in again and "- wrote a.csv" in again and "look first whether it happened: Writing b.csv" in again
    assert "1 change finished" in cut_off.in_words(row)


def test_a_killed_process_leaves_its_job(tmp_path):
    code = ("import os, sys\nfrom pathlib import Path\nfrom openpronto.memory import cut_off\n"
            "j = cut_off.CutOff(Path(sys.argv[1]))\nj.begin('terminal', 'k', 'sort the files')\nj.did('k', 'moved a')\nos._exit(9)")
    assert subprocess.run([sys.executable, "-c", code, str(tmp_path / "c.db")], timeout=60).returncode == 9
    (row,) = cut_off.CutOff(tmp_path / "c.db").left("terminal")
    assert row["done"] == ["moved a"]


def test_a_password_is_never_written_down(jobs, monkeypatch):
    monkeypatch.setattr(cut_off.vault, "holds_password", lambda text: "secret" in text)
    assert jobs.begin("window", "k", "log in with secret") == ""
    jobs.did("k", "something")
    monkeypatch.setattr(cut_off, "_alive", lambda *_a: False)
    assert jobs.left("window") == []


def test_a_lesson_that_does_not_help_is_retired(tmp_path):
    store = past_jobs.PastJobs(tmp_path / "p.db")
    task = "Rename the holiday pictures by date"
    store.record(task, "changed files", [], ["Moving x did not work: gone.", "Writing y did not work: open."])
    assert len(store.like(task)) == 2
    for outcome in ("not finished", "stopped", "not finished", "changed files", "not finished"):
        store.judge(["Moving x did not work: gone.", "skill:pictures"], outcome)
        store.judge(["Writing y did not work: open."], "changed files")
    assert store.like(task) == ["Writing y did not work: open."]
    assert store.retired()["skill:pictures"] == (4, 1), "a job that the user stopped does not count"
    store.give_another_chance("skill:pictures")
    assert "skill:pictures" not in store.retired()


def test_an_old_lesson_is_not_offered(tmp_path, monkeypatch):
    store = past_jobs.PastJobs(tmp_path / "p.db")
    now = past_jobs.time.time()
    monkeypatch.setattr(past_jobs.time, "time", lambda: now - 200 * 86400)
    store.record("Rename the holiday pictures", "changed files", [], ["Old lesson."])
    monkeypatch.setattr(past_jobs.time, "time", lambda: now)
    assert store.like("Rename the holiday pictures") == []


def test_the_window_writes_down_each_change_and_carries_on(tmp_path, monkeypatch):
    """A job through the window's own loop that is killed after its first change, then carried on."""
    from tests import test_agent_failures as loop
    from openpronto.models import cloud_brain
    from openpronto.tools import pc_tools
    from openpronto.ui import workspace_ui

    store = cut_off.CutOff(tmp_path / "c.db")
    monkeypatch.setattr(cut_off, "_shared", store)
    monkeypatch.setattr(pc_tools, "_ollama", lambda *_a, **_k: {"capabilities": ["completion", "tools"], "models": []})
    monkeypatch.setattr(pc_tools, "enforce_vram_budget", lambda *_a: None)
    seen = []

    def stream(body, _cloud):
        if any(m.get("role") == "tool" for m in body["messages"]):
            monkeypatch.setattr(cut_off, "_alive", lambda *_a: False)
            seen.extend(store.left("window"))
            yield from loop._say("Done.")
        else:
            yield from loop._call("write_file", path=str(tmp_path / "a.txt"), content="hello")

    monkeypatch.setattr(cloud_brain, "chat_stream", stream)
    typed = f"Write hello to {tmp_path / 'a.txt'}"
    store.begin("window", "k", typed)
    workspace_ui.WorkspaceWindow._stream_once(loop._Host(), "k", {"id": "b", "name": "Pronto", "model": "fake:3b", "pc_access": True}, "", [{"role": "user", "content": typed}], [], None, False,
                                              None, workspace_ui.__dict__.get("agent_profile") or __import__("openpronto.chat.agent_profile", fromlist=["x"]).validate({}))
    assert seen and seen[0]["done"] == [f"wrote {tmp_path / 'a.txt'}"] and seen[0]["now"] == ""
