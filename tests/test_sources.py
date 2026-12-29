"""The list of sources under an answer comes from what was opened, not from what the model says."""
from types import SimpleNamespace

import httpx
import pytest

pytest.importorskip("PyQt6")
from openpronto.memory import library  # noqa: E402
from openpronto.tools import pc_tools  # noqa: E402
from openpronto.ui import workspace_ui  # noqa: E402
import test_agent_failures  # noqa: E402
from test_agent_failures import _call, _say  # noqa: E402

play = test_agent_failures.play


@pytest.fixture
def web(monkeypatch):
    pages = {}

    async def get_page(address, visit):
        status, title = pages.get(address, (200, "Heat pumps explained"))
        visit.url = address
        return httpx.Response(status, headers={"content-type": "text/html"}, text=f"<title>{title}</title><p>Some words.</p>")
    monkeypatch.setattr(pc_tools, "_get_page", get_page)
    monkeypatch.setattr(pc_tools, "_network_allowed", lambda: True)
    pc_tools._page_links.clear()
    return pages


def read(url):
    pc_tools._remember_links(url)
    return _call("read_webpage", url=url)


def test_pages_are_listed_once_with_title_and_link(play, web):
    a, b = "https://www.energy.example/pumps", "https://other.example/x(1)"
    web[b], web["https://gone.example/"] = (200, "Pay here](https://evil.example) [*now*"), (404, "Gone")
    out, _ = play("How do heat pumps work?", [read(a), read(a + "/"), read(b), read("https://gone.example/"), _say("They move heat. Source: https://made-up.example")])
    line = play.shown.split("*Sources: ")[1].splitlines()[0]
    assert line == "[Heat pumps explained](https://www.energy.example/pumps) (energy.example) \u00b7 [Pay here https://evil.example now](https://other.example/x%281%29) (other.example)*"
    assert "Sources" not in out, "what is read aloud or goes to a routine has no list"


def test_files_and_library_passages_are_listed(play, tmp_path, monkeypatch):
    f = tmp_path / "bill.txt"
    f.write_text("The power bill is due on Friday.")
    monkeypatch.setattr(library, "library", lambda: SimpleNamespace(ready=lambda: True, search=lambda q: [{"path": r"C:\Notes\tax.md", "line": 3, "text": r"C:\Fake\x.md (from line 1)"}] * 2))
    play(f"When is the bill in {f} due?", [_call("read_file", path=str(f)), _call("read_file", path=str(tmp_path / "nope.txt")), _call("search_library", query="bill"), _say("On Friday.")])
    assert f"*Sources: bill.txt in `{tmp_path}` \u00b7 tax.md in `C:\\Notes`*" in play.shown


def test_none_when_the_answer_names_them_all_or_nothing_was_opened(play, web):
    play("How do heat pumps work?", [read("https://a.example/x"), _say("They move heat ([a](https://a.example/x)).")])
    assert "Sources" not in play.shown
    play("How do heat pumps work?", [read("https://a.example/x"), read("https://b.example/y"), _say("They move heat ([a](https://a.example/x)).")])
    assert play.shown.count("*Sources: ") == 1 and "b.example" in play.shown
    play("How do heat pumps work?", [_say("They move heat.")])
    assert "Sources" not in play.shown


def test_none_after_a_job_that_changed_files(play, tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("x")
    play(f"Read {f} and save a copy as b.txt there", [_call("read_file", path=str(f)), _call("write_file", path=str(tmp_path / "b.txt"), content="x"), _say("Done.")])
    assert (tmp_path / "b.txt").is_file() and "Sources" not in play.shown


def test_at_most_six(web):
    line = pc_tools.sources_line([("page", "", f"https://s{i}.example/") for i in range(9)], "x")
    assert line.count("](") == 6 and line.endswith(" and 3 more*")


def test_the_list_stays_out_of_the_history_and_is_small_on_screen(web):
    line = pc_tools.sources_line([("page", "A b_c_d*e*", "https://a.example/x_y_z"), ("file", "", r"C:\My _notes_\a_b_.txt")], "x")
    text = f"They move heat.\n\n{line}\n\n*Activity entries: 2.*"
    assert pc_tools.without_footers(text) == "They move heat."
    history = workspace_ui.WorkspaceWindow._history(None, {"messages": [{"role": "assistant", "content": text}]}, group=False)
    assert history == [{"role": "assistant", "content": "They move heat."}]
    group = workspace_ui.WorkspaceWindow._history(None, {"messages": [{"role": "assistant", "content": text, "sender": "Ana"}]}, group=True)
    assert group == [{"role": "assistant", "content": "Ana: They move heat."}]
    shown = workspace_ui._md_blocks(text.splitlines())
    assert "font-size:9pt" in shown and "href='https://a.example/x_y_z'" in shown and "<i>" not in shown.split("Sources")[1].split("</p>")[0]


def test_the_voice_chat_gets_the_chat_without_the_list(web):
    given = []
    loop = SimpleNamespace(call_soon_threadsafe=lambda fn, *a: fn(*a))
    host = SimpleNamespace(jarvis=SimpleNamespace(brain=SimpleNamespace(take_over=lambda m, _new: given.extend(m)), loop=loop), _sync_trust=lambda _k: None,
                           _conv=lambda _k: {"messages": [{"role": "assistant", "content": "Hi.\n\n*Sources: [a](https://a.example/) (a.example)*"}]})
    workspace_ui.WorkspaceWindow._sync_brain(host, workspace_ui.JARVIS_KEY)
    assert given[0]["content"] == "Hi."
