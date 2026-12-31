"""What a new user meets first. A mistake here closed Pronto on the very first click."""
from __future__ import annotations

import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_no_code_uses_a_name_that_does_not_exist():
    pytest.importorskip("pyflakes")
    files = subprocess.run(["git", "ls-files", "*.py"], cwd=ROOT, capture_output=True, text=True).stdout.split("\n")
    files = [f for f in files if f and not f.startswith("skills/")]
    if not files:
        pytest.skip("needs a Git checkout")
    out = subprocess.run([sys.executable, "-m", "pyflakes", *files], cwd=ROOT, capture_output=True, text=True).stdout
    assert [line for line in out.splitlines() if "undefined name" in line] == []


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Workspace UI")
def test_welcome_benchmark_and_health_popups_open(monkeypatch):
    from PyQt6.QtWidgets import QApplication, QDialog, QPushButton
    from openpronto.models import auto_runtime
    from openpronto.models import hw_setup
    from openpronto.safety import modes
    from openpronto.ui import workspace_ui as workspace

    app = QApplication.instance() or QApplication([])
    opened = []

    def click_through(dialog):
        opened.append(dialog.windowTitle())
        dialog.show()
        for _ in range(5):
            app.processEvents()
        button = next(b for text in ("Continue", "Skip", "Close") for b in dialog.findChildren(QPushButton) if b.text() == text)
        button.click()
        return 1

    monkeypatch.setattr(QDialog, "exec", click_through)
    monkeypatch.setattr(hw_setup, "run_install_benchmark", lambda **_k: {"mode": "hardware", "measured_tier": "mid", "tokens_per_sec": 10.0})
    monkeypatch.setattr(modes.mode_manager, "set_mode", lambda _m: (True, ""))
    monkeypatch.setattr(modes.mode_manager, "wizard_done", lambda: False)
    monkeypatch.setattr(modes.mode_manager, "mark_wizard_done", lambda: None)
    monkeypatch.setattr(workspace.pc_tools, "setup_prompt_shown", lambda: False)
    monkeypatch.setattr(workspace.pc_tools, "mark_setup_prompt_shown", lambda: None)
    monkeypatch.setattr(workspace.pc_tools, "installed_models", lambda: set())
    with (
        patch.object(workspace, "list_chat_models", return_value=[]),
        patch.object(workspace.WorkspaceWindow, "_check_ollama"),
        patch.object(workspace.resource_monitor.monitor, "subscribe"),
        patch.object(workspace.resource_monitor.monitor, "start"),
        patch.object(workspace.instant, "warm"),
    ):
        with patch.object(workspace.WorkspaceWindow, "_maybe_show_setup_dialog"):    # it also opens by itself after a moment
            window = workspace.WorkspaceWindow()
        try:
            window._maybe_show_setup_dialog()
            assert opened == ["OpenPronto Hardware Benchmark & Model Setup"]      # one window, no questions before it
            # The button on that popup: it must really switch the model, for every bot.
            chosen = []
            monkeypatch.setattr(workspace.pc_tools, "set_chat_model", chosen.append)
            monkeypatch.setattr(workspace.pc_tools, "set_routing_setting", lambda *_a: None)
            monkeypatch.setattr(workspace, "_save_json", lambda *_a: None)
            window._apply_chat_model("some-model:4b", "think:8b", "code:7b")
            assert chosen == ["some-model:4b"] and all(b["model"] == "some-model:4b" for b in window.bots)
            with patch.object(workspace.threading, "Thread"):       # the check itself is tested elsewhere
                window._run_health_check_dialog()
            assert opened[-1] == "OpenPronto Health Check & Auto-Fix"
        finally:
            window.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows app")
def test_an_unhandled_error_is_logged_and_does_not_close_pronto(monkeypatch, caplog):
    from openpronto.ui import main

    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    main.keep_running_after_errors()
    assert sys.excepthook is not sys.__excepthook__     # with the default hook, PyQt6 aborts the process
    try:
        raise ValueError("broken button")
    except ValueError as e:
        sys.excepthook(type(e), e, e.__traceback__)
    assert "broken button" in caplog.text


def test_a_two_token_reply_does_not_become_a_speed_record(tmp_path):
    from openpronto.models.auto_runtime import spoken_report
    from openpronto.models.ollama_client import _speed

    assert _speed(2, 0.000003) == 0.0 and _speed(100, 2.0) == 50.0
    with patch("openpronto.models.auto_runtime.ledger.get_stats", return_value=[{"avg_tok_s": 650070.0}]):
        assert "tokens a second" not in spoken_report({"ollama_ok": True, "ok": True}, "m")


class _Ollama(BaseHTTPRequestHandler):
    """Just enough of Ollama for a download. ``pulls`` says how each one ends."""
    def log_message(self, *_a):
        pass

    def _send(self, *events):
        self.send_response(200)
        self.end_headers()
        for e in events:
            self.wfile.write(json.dumps(e).encode() + b"\n")

    def do_GET(self):
        self._send({"models": [{"name": n, "size": 1} for n in self.server.models]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        how = self.server.pulls.pop(0)
        half = {"status": "pulling abc", "total": 10, "completed": 4}
        if how == "ok":
            self.server.models.append(body["name"])
        self._send(half, *{"ok": [{"status": "success"}], "cut": [], "offline": [{"error": "no such host"}]}[how])


@pytest.fixture
def ollama(monkeypatch):
    import dataclasses

    from openpronto.models import hw_setup

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Ollama)
    server.models, server.pulls = [], []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(hw_setup, "LLM", dataclasses.replace(hw_setup.LLM, host=f"http://127.0.0.1:{server.server_port}"))
    yield server
    server.shutdown()
    server.server_close()


def test_a_download_that_breaks_off_is_not_called_finished(ollama):
    from openpronto.models import hw_setup

    ollama.pulls = ["cut", "ok"]
    with pytest.raises(RuntimeError, match="stopped before it was finished"):
        hw_setup.pull_model("some-model:3b")
    hw_setup.pull_model("some-model:3b")
    assert ollama.models == ["some-model:3b"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Workspace UI")
@pytest.mark.parametrize("free_gb, pulls, model, said", [
    (500.0, ["ok", "offline"], "qwen2.5:1.5b", "Install failed: no such host"),       # the chat model arrived, so it is used
    (2.0, [], None, "Not enough disk space"),
])
def test_setup_popup_with_a_failed_download_or_a_full_disk(ollama, monkeypatch, free_gb, pulls, model, said):
    import time

    from PyQt6.QtWidgets import QApplication, QCheckBox, QDialog, QLabel, QPushButton
    from openpronto.models import auto_runtime
    from openpronto.models import hw_setup
    from openpronto.ui import workspace_ui as workspace

    app = QApplication.instance() or QApplication([])
    ollama.pulls = pulls
    chosen, texts = [], []

    def click_install(dialog):
        for box in dialog.findChildren(QCheckBox):
            box.setChecked(True)      # the bigger models too, so that a later download can fail
        next(b for b in dialog.findChildren(QPushButton) if b.text() == "Install && use").click()
        until = time.monotonic() + 10
        while time.monotonic() < until and not any(said in t for t in texts):
            app.processEvents()
            texts[:] = [w.text() for w in dialog.findChildren(QLabel)]
        return 0

    monkeypatch.setattr(QDialog, "exec", click_install)
    monkeypatch.setattr(hw_setup, "detect_specs", lambda **_: hw_setup.HardwareSpecs("none", 0.0, 16.0, "cpu", 4, False))
    monkeypatch.setattr(hw_setup, "run_install_benchmark", lambda **_k: {})
    monkeypatch.setattr(auto_runtime, "detect_free_disk_gb", lambda *_a: free_gb)
    monkeypatch.setattr(workspace.pc_tools, "installed_models", lambda: set())
    with (
        patch.object(workspace, "list_chat_models", return_value=[]),
        patch.object(workspace.WorkspaceWindow, "_check_ollama"),
        patch.object(workspace.resource_monitor.monitor, "subscribe"),
        patch.object(workspace.resource_monitor.monitor, "start"),
        patch.object(workspace.instant, "warm"),
    ):
        window = workspace.WorkspaceWindow()
        try:
            monkeypatch.setattr(window, "_apply_chat_model", lambda name, *_a: chosen.append(name))
            window._open_setup_dialog()
        finally:
            window.close()
    assert any(said in t for t in texts), texts
    assert chosen == ([model] if model else [])


def test_an_8_gb_pc_gets_the_model_meant_for_8_gb():
    from openpronto.models.hw_setup import HardwareSpecs, recommend_model

    for ram in (7.7, 7.9, 8.0):         # Windows leaves out what the hardware keeps for itself
        assert recommend_model(HardwareSpecs("none", 0.0, ram, "cpu", 4, False)).chat_model == "qwen2.5:1.5b"
    assert recommend_model(HardwareSpecs("none", 0.0, 3.9, "cpu", 4, False)).chat_model == "qwen2.5:0.5b"


def test_no_built_in_routine_runs_until_the_user_switches_it_on(tmp_path, monkeypatch):
    from openpronto.agents import routines

    monkeypatch.setattr(routines, "STORE", tmp_path / "routines.json")
    s = routines.Scheduler(SimpleNamespace(jobs={}), None, lambda *_a: None)
    assert len(s.routines) == 2 and not any(r.enabled for r in s.routines.values())
    assert "Resumed" in s.set_enabled("Meeting heads-up", True)
    assert s.find("Meeting heads-up").next_run > 0


@pytest.mark.skipif(sys.platform != "win32", reason="Windows app")
def test_web_agents_without_the_browser_module_say_how_to_get_it(monkeypatch):
    import asyncio

    from openpronto.agents import swarm

    monkeypatch.setitem(sys.modules, "playwright", None)        # as after a normal install
    monkeypatch.setitem(sys.modules, "playwright.async_api", None)
    with pytest.raises(RuntimeError, match="Add-ons and updates"):
        asyncio.run(swarm.BrowserHub().ensure(quiet=True))
    task = swarm.Task("t1", "web", "look something up")
    result = swarm.SubResult("t1", "Cyan", "", "failed", f"couldn't open a browser window: {swarm.NO_BROWSER_MODULE}")
    team = SimpleNamespace(client=None)         # no model is asked to put it in other words
    assert asyncio.run(swarm.Swarm._consolidate(team, SimpleNamespace(goal="x", quiet=False), [task], {"t1": result})) == ("failed", swarm.NO_BROWSER_MODULE)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows app")
def test_web_agents_use_edge_on_a_pc_without_brave(monkeypatch, tmp_path):
    import asyncio

    from openpronto.agents import swarm

    pytest.importorskip("playwright")
    asked = {}

    class Playwright:
        chromium = SimpleNamespace()

    async def launch(_profile, **options):
        asked.update(options)
        raise RuntimeError("far enough")

    hub = swarm.BrowserHub()
    hub._pw = Playwright()
    hub._pw.chromium.launch_persistent_context = launch
    monkeypatch.setattr(swarm, "BRAVE", tmp_path / "brave.exe")
    monkeypatch.setattr(swarm, "PROFILE", tmp_path / "profile")
    monkeypatch.setattr(hub, "_profile_owner", lambda _p: None)
    with pytest.raises(RuntimeError, match="far enough"):
        asyncio.run(hub.ensure(quiet=True, visible=False))
    assert asked["channel"] == "msedge" and asked["executable_path"] is None


def test_without_ollama_pronto_says_what_to_do(monkeypatch):
    import asyncio
    import dataclasses

    from openpronto.models import auto_runtime
    from openpronto.models import cloud_brain
    from openpronto.models.ollama_client import OllamaClient, OllamaError

    nobody = "http://127.0.0.1:9"
    monkeypatch.setattr(auto_runtime, "ensure_ollama_healthy", lambda *_a, **_k: (False, []))
    monkeypatch.setattr(cloud_brain, "LLM", dataclasses.replace(cloud_brain.LLM, host=nobody))
    body = {"model": "m", "messages": [{"role": "user", "content": "hi"}]}
    with pytest.raises(RuntimeError, match="get it from ollama.com"):
        list(cloud_brain.chat_stream(body, False))
    with pytest.raises(OllamaError, match="get it from ollama.com"):
        asyncio.run(OllamaClient(nobody).chat(body["messages"]))


@pytest.mark.skipif(sys.platform != "win32", reason="Windows folders")
def test_files_go_to_the_documents_folder_that_windows_shows(monkeypatch, tmp_path):
    import winreg

    from openpronto import config

    (tmp_path / "OneDrive" / "Documents").mkdir(parents=True)
    monkeypatch.setenv("PRONTO_TEST_HOME", str(tmp_path))
    monkeypatch.setattr(winreg, "QueryValueEx", lambda *_a: (r"%PRONTO_TEST_HOME%\OneDrive\Documents", 2))
    assert config.shell_folder("Documents", "Personal") == tmp_path / "OneDrive" / "Documents"
    monkeypatch.setattr(winreg, "QueryValueEx", lambda *_a: (r"%PRONTO_TEST_HOME%\gone", 2))
    assert config.shell_folder("Documents", "Personal") == Path.home() / "Documents"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows hotkeys")
def test_a_shortcut_that_is_taken_is_said_out_loud(monkeypatch):
    import ctypes
    import time

    from openpronto.ui import main
    from openpronto.ui import shortcuts

    said = []
    main.bus.on("toast", said.append)
    user32 = SimpleNamespace(RegisterHotKey=lambda *_a: 0, GetMessageW=lambda *_a: 0)
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(user32=user32))
    monkeypatch.setattr(shortcuts, "load_shortcuts", lambda: {"push_to_talk": {"id": 3, "combo": "Ctrl+Alt+Space"}})
    main.start_hotkeys(None)
    until = time.monotonic() + 5
    while not said and time.monotonic() < until:
        time.sleep(0.01)
    assert said and "Ctrl+Alt+Space is taken by another app" in said[0]


def test_the_core_packages_are_enough_to_start_from_source():
    core = (ROOT / "requirements/core.txt").read_text(encoding="utf-8")
    assert "\npywin32" in core and "\ncomtypes" in core       # brain.py can't be imported without them


def test_removing_study_leaves_pdf_and_word_reading():
    from openpronto.system import features

    kept = {p.split(">")[0] for p in features.CORE_PACKAGES}
    assert {"pypdf", "python-docx"} <= kept
