"""The assistant is called Pronto everywhere, and nothing saved under the old name gets lost."""
from __future__ import annotations

import os
import subprocess
import sys

from openpronto import config
from openpronto import core
from openpronto.memory import memory_engine
import pytest
from openpronto.voice.audio_io import wake_pattern


def test_name_and_wake_phrase():
    assert config.ASSISTANT_NAME == "Pronto" and config.AUDIO.wake_word == "hey pronto"
    wake = wake_pattern(config.AUDIO.wake_word)
    assert wake.match("Hey, Pronto, check the weather") and not wake.match("Pronto check the weather")
    assert not wake.match("Hey Billy check the weather")


def test_files_saved_under_an_old_name_stay_in_use(tmp_path, monkeypatch):
    monkeypatch.setattr(config.Path, "home", lambda: tmp_path)
    documents = tmp_path / "Documents"
    monkeypatch.setattr(config, "shell_folder", lambda *_: documents)
    assert config.documents_dir() == documents / "OpenPronto"
    (documents / "JARVIS").mkdir(parents=True)
    assert config.documents_dir().name == "JARVIS"
    (documents / "Buddy").mkdir()
    assert config.documents_dir().name == "Buddy"
    (documents / "OpenPronto").mkdir()
    assert config.documents_dir().name == "OpenPronto"


def test_settings_accept_both_spellings(monkeypatch):
    monkeypatch.setenv("JARVIS_SOME_TEST", "old")
    assert config._env("SOME_TEST", "") == "old"
    monkeypatch.setenv("PRONTO_SOME_TEST", "new")
    assert config._env("SOME_TEST", "") == "new"


def test_settings_from_the_old_name_reach_every_reader():
    code = "import os; from openpronto import config; print(os.environ['PRONTO_X_TEST'], os.environ['JARVIS_X_TEST'], os.environ['PRONTO_Y_TEST'])"
    env = {**os.environ, "BUDDY_X_TEST": "1", "BUDDY_Y_TEST": "old", "PRONTO_Y_TEST": "new"}
    out = subprocess.run([sys.executable, "-c", code], cwd=config.ROOT, env=env, capture_output=True, text=True)
    assert out.stdout.split() == ["1", "1", "new"], out.stderr


def test_the_demo_voice_is_found_after_the_new_name(tmp_path, monkeypatch):
    (tmp_path / "settings.json").write_text('{"voice": "buddy"}', encoding="utf-8")
    monkeypatch.setattr(core.SettingsStore, "path", tmp_path / "settings.json")
    assert core.SettingsStore().voice == "pronto" and (config.ASSETS_DIR / "voices" / "pronto.wav").exists()


def test_old_and_new_transcripts_are_both_recognised():
    assert memory_engine.CHAT_LOG.search("hi | JARVIS: hello") and memory_engine.CHAT_LOG.search("hi | Buddy: hello") and memory_engine.CHAT_LOG.search("hi | Pronto: hello")


@pytest.mark.parametrize("old", ["JARVIS", "Buddy"])
def test_a_saved_chat_list_is_renamed(monkeypatch, old):
    from openpronto.ui import workspace_ui as ui

    saved = [{"id": ui.JARVIS_ID, "name": old, "messages": [{"role": "user", "content": "hi"}]},
             {"id": "decision-helper", "name": "Decision Helper", "instructions": f"the user can ask {old} to research them."},
             {"id": "mine", "name": "JARVIS"}]
    monkeypatch.setattr(ui, "_load_json", lambda *_a: saved)
    bots = ui.WorkspaceWindow._load_bots(None)
    helper = next(b for b in bots if b["id"] == "decision-helper")
    assert bots[0]["name"] == "Pronto" and bots[0]["messages"] and "ask Pronto to" in helper["instructions"]
    assert next(b for b in bots if b["id"] == "mine")["name"] == "JARVIS"      # a name the user chose is theirs
