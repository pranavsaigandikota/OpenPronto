"""The safer choices: ask before a memory note, a routine or typing into an editor, and empty old undo copies."""
import time

from openpronto.safety import file_guard
from openpronto.safety.safety_gate import ReceiptStore, UndoManager
from openpronto.tools import actions_mcp


def test_a_memory_note_and_a_routine_wait_for_a_yes():
    assert "likes tea" in actions_mcp.asks_first("update_user_memory", {"fact": "User likes tea."})
    asked = actions_mcp.asks_first("routines", {"action": "create", "name": "Brief", "schedule": "daily at 7", "goal": "Summarize the news"})
    assert "daily at 7" in asked and "Summarize the news" in asked
    assert not actions_mcp.asks_first("routines", {"action": "list"}) and not actions_mcp.asks_first("recall_memory", {"query": "tea"})


def test_typing_into_an_editor_waits_and_into_other_windows_does_not(monkeypatch):
    monkeypatch.setattr(file_guard, "program_of", lambda hwnd: {1: "code", 2: "notepad"}[hwnd])
    typing = {"command_type": "type_text", "target": "del /s ."}
    assert "del /s ." in actions_mcp.asks_first("pc_automation", typing, 1)
    assert actions_mcp.asks_first("pc_automation", {"command_type": "hotkey", "target": "ctrl+v"}, 1)
    assert not actions_mcp.asks_first("pc_automation", typing, 2)
    assert not actions_mcp.asks_first("pc_automation", {"command_type": "hotkey", "target": "ctrl+s"}, 1)


def test_undo_copies_go_after_thirty_days(tmp_path):
    undo = UndoManager(ReceiptStore(tmp_path / "log.db"), tmp_path / "undo")
    note = tmp_path / "note.txt"
    note.write_text("old")
    first = undo.snapshot("write_file", note)
    assert undo.prune(time.time() + 29 * 86400) == 0 and (tmp_path / "undo" / first).is_dir()
    assert undo.prune(time.time() + 31 * 86400) == 1 and not (tmp_path / "undo" / first).exists()
    assert undo.undo(first) == "Nothing to undo." and note.read_text() == "old"
