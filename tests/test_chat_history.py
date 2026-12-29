"""Editing, rewinding and restoring a chat."""
import sys
from unittest.mock import patch

import pytest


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
            with patch.object(workspace.Box, "question", return_value=True):
                window._rewind_chat(key, first)
            assert len(conv["messages"]) == 1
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
