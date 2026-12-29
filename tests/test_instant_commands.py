"""Commands Pronto runs itself, without the model: it once said "Spotify is closed" and "I'll remember that" with nothing done."""
import asyncio
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from openpronto.chat import brain as brain_module
from openpronto.chat import instant

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows commands")


@pytest.fixture
def opened(monkeypatch):
    seen = []
    monkeypatch.setattr(instant.webbrowser, "open", lambda url: seen.append(url) or True)
    monkeypatch.setattr(instant.os, "startfile", seen.append)
    monkeypatch.setattr(instant.net_policy, "offline", lambda: False)
    return seen


@pytest.mark.parametrize("said, target", [
    ("open my downloads folder", "shell:Downloads"), ("Open the documents folder please", "shell:Personal"), ("open up my pictures", "shell:My Pictures"), ("bring up my documents", "shell:Personal"),
    ("search google for ramen near me", "https://www.google.com/search?q=ramen+near+me"), ("google cats & dogs", "https://www.google.com/search?q=cats+%26+dogs"),
    ("play some lofi on youtube", "https://www.youtube.com/results?search_query=lofi"), ("search youtube for lofi", "https://www.youtube.com/results?search_query=lofi"),
])
def test_folders_and_searches_open_the_right_thing(opened, said, target):
    assert instant.try_run(said) and opened == [target]


@pytest.mark.parametrize("said", ["search google for ramen and tell me the best one", "google is down", "search for my resume", "google it"])
def test_what_needs_the_model_is_left_to_it(opened, said):
    assert instant.try_run(said) is None and not opened


def test_a_search_is_refused_offline(opened, monkeypatch):
    monkeypatch.setattr(instant.net_policy, "offline", lambda: True)
    monkeypatch.setattr(instant.net_policy, "refuse", lambda *_a, **_k: "Blocked: offline.")
    assert instant.try_run("search google for ramen near me").startswith("Blocked") and not opened


@pytest.fixture
def desktop(monkeypatch):
    """Windows as {handle: [title, program, closes when asked]}."""
    from openpronto.tools import actions_mcp
    import psutil
    import win32gui

    windows, asked, processes = {}, [], []
    monkeypatch.setattr(actions_mcp, "_visible_windows", lambda: [(h, w[0], w[1]) for h, w in windows.items()])
    monkeypatch.setattr(win32gui, "PostMessage", lambda h, *_a: (asked.append(h), windows[h][2] and windows.pop(h)))
    monkeypatch.setattr(win32gui, "IsWindow", lambda h: h in windows)
    monkeypatch.setattr(win32gui, "IsWindowVisible", lambda h: h in windows)
    monkeypatch.setattr(win32gui, "GetClassName", lambda h: "CabinetWClass" if h < 100 else "Shell_TrayWnd")
    monkeypatch.setattr(psutil, "process_iter", lambda *_a: [SimpleNamespace(info={"name": n}) for n in processes])
    monkeypatch.setattr(instant.time, "sleep", lambda _s: None)
    monkeypatch.setattr(instant, "_find_app", lambda name: "")
    monkeypatch.setattr(instant, "_index", {"spotify": "x.lnk", "file explorer": "y.lnk", "pc health check": "z.lnk"})
    return SimpleNamespace(windows=windows, asked=asked, processes=processes)


def test_closing_an_app_reports_what_happened(desktop):
    assert instant.try_run("close spotify") == instant.try_run("could you shut spotify down please") == "Spotify isn't open."
    desktop.windows.update({1: ["Song - Artist", "Spotify.exe", True], 2: ["Is Spotify down? - Google Chrome", "chrome.exe", True]})
    assert instant.try_run("close spotify") == "Closed Spotify." and desktop.asked == [1]
    desktop.windows[3] = ["Letter - Word", "WINWORD.EXE", False]
    assert "still open" in instant.try_run("close word")
    desktop.processes.append("Spotify.exe")
    desktop.windows[4] = ["Spotify Premium", "Spotify.exe", True]
    assert "still running in the background" in instant.try_run("quit spotify")


def test_closing_explorer_leaves_the_taskbar_alone(desktop):
    desktop.windows.update({5: ["Downloads", "explorer.exe", True], 500: ["Taskbar", "explorer.exe", True]})
    assert instant.try_run("close file explorer") == "Closed File Explorer." and desktop.asked == [5]


@pytest.mark.parametrize("said", ["close it", "close this tab", "close the garage door", "close the file", "shut down the pc", "shut up"])
def test_an_unknown_thing_to_close_is_left_to_the_model(desktop, said):
    assert instant.try_run(said) is None and not desktop.asked


@pytest.mark.parametrize("said, fact", [
    ("remember that i prefer dark mode", "i prefer dark mode"), ("Pronto, please remember my dog's name is Pepper.", "my dog's name is Pepper"),
    ("now remember that i prefer light mode", "i prefer light mode"), ("oh, and also remember I hate mondays", "I hate mondays"),
    ("don't forget that Ana is allergic to nuts", "Ana is allergic to nuts"),
    ("remember to buy milk", ""), ("remember when we went to Lisbon?", ""), ("do you remember my dog", ""), ("remember that I like jazz and play some", ""), ("remember this", ""),
])
def test_what_counts_as_something_to_remember(said, fact):
    assert instant.to_remember(said) == fact


@pytest.mark.parametrize("saves", [True, False])
def test_pronto_says_it_will_remember_only_when_it_was_saved(tmp_path, monkeypatch, saves):
    monkeypatch.setattr(brain_module, "CHAT_STATE", tmp_path / "open_chat.json")
    memory = SimpleNamespace(add_fact=AsyncMock(return_value={"action": "added"}) if saves else AsyncMock(side_effect=ConnectionError("no Ollama")),
                             queue_turn=Mock(), preempt=Mock(), recent_chats=Mock(return_value=[]), retrieve=AsyncMock(return_value=[]))
    client = SimpleNamespace(num_ctx=12288, model="m", chat=AsyncMock(side_effect=AssertionError("the model isn't needed")))
    brain = brain_module.Brain(client, SimpleNamespace(), memory, SimpleNamespace(pending_video=None), Mock())
    replies = []
    monkeypatch.setattr(brain_module.bus, "emit", lambda name, value=None: replies.append(value) if name == "reply_done" else None)

    async def turn():
        brain.loop = asyncio.get_running_loop()
        await brain._start_turn("remember that i prefer dark mode", "text")
        await brain._task
    asyncio.run(turn())
    assert memory.add_fact.await_args.args[0] == 'User said "i prefer dark mode"'
    assert ("I'll remember" in replies[-1]) if saves else ("couldn't save" in replies[-1])
