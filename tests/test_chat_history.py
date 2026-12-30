"""Editing, rewinding and restoring a chat."""
import sys
from unittest.mock import patch

import pytest


def press(monkeypatch, workspace, start: str) -> list[str]:
    """Answers the next questions with the button whose text starts like this. Returns what was asked."""
    asked = []

    def answer(box):
        asked.append(box.informativeText() if hasattr(box, "informativeText") else "")
        box._clicked = next(b for b in box.buttons() if b.text().startswith(start))
    monkeypatch.setattr(workspace.Box, "exec", answer)
    return asked


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Workspace UI")
def test_chat_edit_rewind_and_restore_backups(tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QApplication
    from openpronto.ui import workspace_ui as workspace

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(workspace, "CHAT_BACKUPS_FILE", tmp_path / "backups.json")
    monkeypatch.setattr(workspace, "BOTS_FILE", tmp_path / "bots.json")
    monkeypatch.setattr(workspace, "GROUPS_FILE", tmp_path / "groups.json")
    with (patch.object(workspace, "list_chat_models", return_value=[]),
          patch.object(workspace.WorkspaceWindow, "_check_ollama"),
          patch.object(workspace.resource_monitor.monitor, "subscribe"),
          patch.object(workspace.resource_monitor.monitor, "start"),
          patch.object(workspace.instant, "warm")):
        window = workspace.WorkspaceWindow()
        try:
            key = window.current_key
            conv = window._conv(key)
            first = {"role": "user", "content": "old"}
            second = {"role": "assistant", "content": "answer"}
            conv["messages"] = [first, second]
            with patch.object(workspace.Ask, "getMultiLineText", return_value=("edited", True)):
                window._edit_message(key, first)
            assert first["content"] == "edited"
            press(monkeypatch, workspace, "Rewind")
            window._rewind_chat(key, first)
            assert conv["messages"] == [] and window.composer.toPlainText() == "edited"      # to be changed and sent again
            backups = workspace._load_json(workspace.CHAT_BACKUPS_FILE, [])
            assert backups[0]["messages"][0]["content"] == "old"
            assert backups[1]["messages"][1]["content"] == "answer"
            with (patch.object(workspace.Ask, "getItem", side_effect=lambda *args: (args[3][-1], True)),
                  patch.object(workspace.Box, "question", return_value=True)):
                window._restore_chat_backup()
            assert [m["content"] for m in conv["messages"]] == ["edited", "answer"]
        finally:
            window.close()
            app.processEvents()


@pytest.fixture
def window(tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QApplication
    from openpronto.ui import workspace_ui as workspace

    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("PRONTO_NO_SETUP_POPUP", "1")
    for name in ("CHAT_BACKUPS_FILE", "BOTS_FILE", "GROUPS_FILE"):
        monkeypatch.setattr(workspace, name, tmp_path / f"{name}.json")
    with (patch.object(workspace, "list_chat_models", return_value=[]), patch.object(workspace.WorkspaceWindow, "_check_ollama"),
          patch.object(workspace.resource_monitor.monitor, "subscribe"), patch.object(workspace.resource_monitor.monitor, "start"),
          patch.object(workspace.instant, "warm")):
        w = workspace.WorkspaceWindow()
        yield w
        w.close()
        app.processEvents()


def talk(conv, *more):
    conv["messages"] = [{"role": "user", "content": "one"}, {"role": "assistant", "content": "1", "turns": ["t1"]},
                        {"role": "user", "content": "two\n\nnotes.txt: secret", "typed": "two"}, {"role": "assistant", "content": "2", "turns": ["t2", "t3"]}, *more]
    return conv["messages"]


def test_every_message_offers_both_on_hover(window):
    from PyQt6.QtCore import QEvent, QPointF
    from PyQt6.QtGui import QEnterEvent

    key = window.current_key
    talk(window._conv(key))
    window._render()
    assert len(window.chat.rows) == 4
    for row in window.chat.rows:
        assert row.back_btn.isHidden() and row.fork_btn.isHidden()
        row.enterEvent(QEnterEvent(QPointF(), QPointF(), QPointF()))
        assert not row.back_btn.isHidden() and not row.fork_btn.isHidden()
        assert (row.back_btn.toolTip(), row.fork_btn.toolTip()) == ("Rewind to here", "Fork from here")
        row.leaveEvent(QEvent(QEvent.Type.Leave))
        assert row.back_btn.isHidden()


def test_rewinding_can_take_the_file_changes_back(window, monkeypatch):
    from openpronto.safety.safety_gate import gate
    from openpronto.ui import workspace_ui as workspace

    undone = []
    monkeypatch.setattr(gate.undo_mgr, "changes_of", lambda t: [{"undone": 0, "path": t}])
    monkeypatch.setattr(gate.undo_mgr, "undo_turn", lambda t: undone.append(t) or (1, []))
    key, conv = window.current_key, window._conv(window.current_key)
    messages = talk(conv)
    press(monkeypatch, workspace, "Cancel")
    window._rewind_chat(key, messages[2])
    assert len(conv["messages"]) == 4 and not undone
    press(monkeypatch, workspace, "Rewind, keep")
    window._rewind_chat(key, messages[2])
    assert [m["content"] for m in conv["messages"]] == ["one", "1"] and not undone and window.composer.toPlainText() == "two"
    messages = talk(conv)
    press(monkeypatch, workspace, "Rewind and undo")
    window._rewind_chat(key, messages[1])           # an answer stays, and only what came after it is taken back, the last first
    assert [m["content"] for m in conv["messages"]] == ["one", "1"] and undone == ["t3", "t2"]


def test_a_fork_is_a_chat_of_its_own(window):
    from openpronto.ui import workspace_ui as workspace

    key, conv = window.current_key, window._conv(window.current_key)
    messages = talk(conv)
    window._fork_chat(key, messages[1])
    fork = window._conv(window.current_key)
    assert fork is not conv and fork["name"] == f"{conv['name']} (fork)" and [m["content"] for m in fork["messages"]] == ["one", "1"]
    assert "turns" not in fork["messages"][1] and conv["messages"][1]["turns"] == ["t1"] and len(conv["messages"]) == 4
    fork["messages"][0]["content"] = "changed"
    assert conv["messages"][0]["content"] == "one"
    window._fork_chat(key, messages[2])             # from one of the user's own: its words are in the box
    second = window._conv(window.current_key)
    assert second["name"].endswith("(fork 2)") and len(second["messages"]) == 2 and window.composer.toPlainText() == "two"
    assert not workspace.is_coder(second) and second["kind"] == "persona"


def test_a_fork_of_the_coder_still_codes(window, tmp_path):
    from openpronto.ui import workspace_ui as workspace

    conv = window._bot(workspace.CODER_ID)
    if conv is None:
        conv = {**next(b for b in workspace.DEFAULT_BOTS if b["id"] == workspace.CODER_ID)}
        window.bots.append(conv)
    conv["project"] = str(tmp_path)
    messages = talk(conv)
    window._fork_chat(f"bot:{workspace.CODER_ID}", messages[3])
    fork = window._conv(window.current_key)
    assert workspace.is_coder(fork) and fork["project"] == str(tmp_path) and "last_job" not in fork
