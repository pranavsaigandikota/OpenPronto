"""Somebody who waits is told what is slow and why, and add-ons that were left out don't show."""
import time

import pytest

from openpronto.system import features
from openpronto.ui import waiting

BIG = {"size": 53, "loaded": True, "on_card": 14.0, "card": 16}
FITS = {"size": 8, "loaded": True, "on_card": 8.0, "card": 16}


@pytest.mark.parametrize("seconds, seen, started, part", [
    (3, BIG, False, None), (12, {**FITS, "loaded": False}, False, "Loading m into memory first (8 GB)"), (12, BIG, False, "bigger than your graphics memory (16 GB)"),
    (12, FITS, False, "Reading everything"), (12, FITS, True, "This step takes a little longer"), (12, {}, False, "Reading everything"),
    (12, {"size": 3, "loaded": True, "on_card": 0, "card": 0}, False, "without a graphics card")])
def test_the_reason_fits_what_is_going_on(seconds, seen, started, part):
    said = waiting.words(seconds, "m", seen, started)
    assert said == "" if part is None else part in said and "12 seconds so far" in said


def test_a_long_wait_says_what_can_be_done_only_when_it_helps():
    assert "smaller model" in waiting.words(60, "m", BIG, False) and "smaller model" not in waiting.words(60, "m", FITS, False)


def test_no_answer_from_ollama_is_no_error(monkeypatch):
    monkeypatch.setattr("openpronto.models.auto_runtime._http_json", lambda *_a, **_k: (_ for _ in ()).throw(OSError("down")))
    assert waiting.look("m") == {}


@pytest.fixture
def window(monkeypatch):
    from PyQt6.QtWidgets import QApplication

    from openpronto.ui import workspace_ui

    global _app
    _app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(workspace_ui, "list_chat_models", lambda: ["m"])
    w = workspace_ui.WorkspaceWindow(None)
    yield w
    w.close()


def test_the_wait_shows_under_the_answer_and_goes_with_the_next_word(window, monkeypatch):
    key = window.current_key
    window._on_stream_started(key, window.bots[0]["id"], "Pronto")
    window._on_stream_chunk(key, "First words")
    window.live[key].update(since=time.monotonic() - 20, seen=BIG)
    window._tell_the_wait()
    assert "bigger than your graphics memory" in window.live_row.raw and window.live[key]["text"] == "First words"
    window._on_stream_chunk(key, "First words and more")
    assert window.live_row.raw == "First words and more"
    window._on_stream_finished(key, window.bots[0]["id"], "Pronto", "Done.")
    assert "graphics" not in str(window._conv(key)["messages"][-1])


def test_the_coder_shows_only_as_an_add_on(window, monkeypatch):
    on = {"coding": False}
    monkeypatch.setattr(features, "is_enabled", lambda k: on.get(k, False))
    window._fill_sidebar()
    assert not any(r.key == "bot:coder" for r in window._rows) and window._bot("coder")       # its chat is kept
    on["coding"] = True
    window._fill_sidebar()
    assert any(r.key == "bot:coder" for r in window._rows)
