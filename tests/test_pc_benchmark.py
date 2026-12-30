"""Settings -> Test this PC: the command it runs, the lines it counts and what the report says about the PC."""
import sys
from pathlib import Path

from openpronto.system import pc_benchmark


def test_the_runner_ships_with_the_app_and_gets_the_report_path(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "executable", r"C:\app\.venv\Scripts\pythonw.exe")
    command = pc_benchmark.command("some:model", tmp_path / "r.json")
    assert pc_benchmark.RUNNER.is_file() and Path(command[0]).name == "python.exe"
    assert command[command.index("--model") + 1] == "some:model" and command[command.index("--report") + 1] == str(tmp_path / "r.json")


def test_only_job_lines_are_counted():
    assert pc_benchmark.done('{"job": "tidy", "passed": true, "note": "x", "seconds": 3} approvals 1 calls 2') is True
    assert pc_benchmark.done('{"job": "tidy", "passed": false, "note": "a } b", "seconds": 3} approvals 0 calls 0') is False
    assert pc_benchmark.done("Loading") is None and pc_benchmark.done('{"job": broken') is None


def test_the_report_describes_the_pc_and_names_nobody():
    about = pc_benchmark.pc()
    assert about["ram_gb"] > 0 and about["app"]
    text = str(about).lower()
    assert Path.home().name.lower() not in text


def test_the_report_says_whether_the_copy_is_behind(tmp_path, monkeypatch):
    from openpronto.system import updates

    report = tmp_path / "r.json"
    report.write_text('{"passed": 9}', encoding="utf-8")
    monkeypatch.setattr(updates, "newest", lambda: {"version": "9.9.9"})
    assert "behind: 9.9.9 is out" in pc_benchmark.add_version_check(report)
    assert '"passed": 9' in report.read_text(encoding="utf-8") and "9.9.9" in report.read_text(encoding="utf-8")

    def refuse():
        raise updates.UpdateError("Offline mode is on.")

    monkeypatch.setattr(updates, "newest", refuse)
    assert "Not checked: Offline mode is on." in pc_benchmark.version_check()


def test_the_button_counts_jobs_and_names_the_report(tmp_path, monkeypatch):
    import pytest

    pytest.importorskip("PyQt6")
    from openpronto.system import updates
    from openpronto.ui import workspace_ui as ui

    report = tmp_path / "OpenPronto-benchmark-x.json"

    class Run:
        stdout = ['{"job": "a", "passed": true, "seconds": 1} approvals 0 calls 0\n', '{"job": "b", "passed": false, "seconds": 1} approvals 0 calls 0\n']

        def wait(self):
            report.write_text('{"passed": 1}', encoding="utf-8")

    said = []

    class Host:
        _bench = None
        bench_said = type("Signal", (), {"emit": staticmethod(lambda *a: said.append(a))})()

        def _show_hint(self, *_a):
            pass

    monkeypatch.setattr(pc_benchmark, "start", lambda *_a: Run())
    monkeypatch.setattr(pc_benchmark, "report_path", lambda _folder: report)
    monkeypatch.setattr(updates, "newest", lambda: None)
    monkeypatch.setattr(ui.pc_tools, "chat_model", lambda: "some:model")
    monkeypatch.setattr(ui.threading, "Thread", lambda target, daemon: type("Now", (), {"start": staticmethod(target)})())
    ui.WorkspaceWindow._test_this_pc(Host(), type("Button", (), {"setText": lambda *_a: None})())
    assert said[-1][1] is True and "1 of 2 jobs passed" in said[-1][0] and report.name in said[-1][0]
