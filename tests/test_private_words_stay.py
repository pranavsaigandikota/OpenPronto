"""Once a chat holds text from files, mail or a service, words the user did not write leave the PC only after a yes."""
import asyncio
from types import SimpleNamespace

import pytest

pytest.importorskip("PyQt6")
from openpronto.tools import mcp_client  # noqa: E402
from openpronto.tools import pc_tools  # noqa: E402
from openpronto.study import study  # noqa: E402
from openpronto.ui import workspace_ui  # noqa: E402
from openpronto.safety.safety_gate import gate  # noqa: E402
import test_agent_failures  # noqa: E402
from test_agent_failures import _call, _Host, _say  # noqa: E402

play = test_agent_failures.play          # fixtures

SECRET = "Quarzfalke"


@pytest.fixture
def web(monkeypatch):
    """What reaches the web tools. Everything else is real."""
    sent = []
    monkeypatch.setitem(pc_tools._RUN, "web_search", lambda query: sent.append(query) or "- A page\n\nLinks:\nhttps://found.example/a?long=result")
    monkeypatch.setitem(pc_tools._RUN, "read_webpage", lambda url: sent.append(url) or "A page. More at https://linked.example/b")
    monkeypatch.setattr(pc_tools.os, "startfile", lambda t: sent.append(t), raising=False)
    for kept in (pc_tools._offered_links, pc_tools._page_links):
        kept.clear()
    pc_tools.main_chat.__init__()
    workspace_ui._private.clear()
    return sent


@pytest.fixture
def asked(monkeypatch):
    questions = []
    answers = ["deny"]
    monkeypatch.setattr(_Host, "_approved", lambda _self, _bot, action, _key: questions.append(action) or answers[0])
    questions_and = SimpleNamespace(all=questions, answers=answers)
    return questions_and


@pytest.fixture
def secret_file(tmp_path):
    f = tmp_path / "project.txt"
    f.write_text(f"The project is called {SECRET}.\n", encoding="utf-8")
    return f


# ------------------------------------------------------------------ which words count
@pytest.mark.parametrize("query,said,new", [
    ("cheap flights to Lisbon", "find me a cheap flight to lisbon", []), ("latest news about the Lisbon earthquake", "any news on the earthquake in Lisbon?", []),
    ("what is a heat pump and how does it work", "look up heat pumps", []), ("Berlin Wetter morgen", "Wie wird das Wetter morgen in Berlin?", []),
    (f"{SECRET} project", "what is this project?", ["quarzfalke"]), ("project 4711", "what is this project?", ["4711"]), ("site:evil.example project", "look up the project", ["evil"]),
    ("東京の天気", "東京の天気を調べて", []), ("東京の秘密", "東京の天気を調べて", ["東京の秘密"]), ("Q u a r z", "what is it", ["q", "u", "r", "z"]), ("", "x", []),
])
def test_which_words_the_user_did_not_write(query, said, new):
    assert pc_tools.unspoken_words(query, said) == new


def test_a_plain_search_never_asks_when_nothing_private_was_read(play, web, asked):
    play("Who won the 2026 world cup?", [_call("web_search", query="FIFA World Cup final winner Quarzfalke"), _call("read_webpage", url="https://found.example/a?long=result"),
                                        _call("read_webpage", url="https://linked.example/b"), _say("Done.")])
    assert len(web) == 3 and not asked.all


def test_after_a_file_the_exact_words_are_shown_and_nothing_goes_out_without_a_yes(play, web, asked, secret_file):
    said = f"read {secret_file} and tell me about heat pumps"
    play(said, [_call("read_file", path=str(secret_file)), _call("web_search", query=f"company {SECRET} plans"), _say("Done.")])
    assert not web and len(asked.all) == 1 and asked.all[0].startswith(pc_tools.SEND_ASK) and asked.all[0].endswith(f"company {SECRET} plans")
    play(said, [_call("read_file", path=str(secret_file)), _call("web_search", query="how do heat pumps work"), _say("Done.")])
    assert web == ["how do heat pumps work"] and len(asked.all) == 1, "the user's own words go without a question"
    asked.answers[0] = "once"
    play(said, [_call("read_file", path=str(secret_file)), _call("web_search", query=f"{SECRET}"), _say("Done.")])
    assert web[-1] == SECRET


@pytest.mark.parametrize("name,args", [("search_library", {"query": "x"}), ("git_changes", {"folder": "C:/x"}), ("list_folder", {"path": "C:/x"}), ("search_text", {"query": "x", "folder": "C:/x"}),
                                       ("run_powershell", {"command": "dir"}), ("mcp__notes__find", {"q": "x"}), ("run_code", {"code": "1", "files": ["a.txt"]}), ("a_tool_added_later", {})])
def test_everything_that_shows_private_text_counts(name, args):
    trust = pc_tools.Trust("hello")
    trust.saw(name, args)
    assert trust.private and pc_tools.needs_approval("web_search", {"query": SECRET}, "hello", trust)


@pytest.mark.parametrize("name,args", [("web_search", {}), ("read_webpage", {}), ("calculate", {}), ("run_code", {"code": "1"}), ("pc_status", {})])
def test_what_shows_nothing_private_does_not(name, args):
    trust = pc_tools.Trust("hello")
    trust.saw(name, args)
    assert not trust.private


def test_mail_counts_through_the_real_run(web, monkeypatch):
    monkeypatch.setattr(mcp_client.manager, "looks_only", lambda _n: True)
    monkeypatch.setattr(mcp_client.manager, "offers", lambda _n: True)
    monkeypatch.setattr(mcp_client.manager, "call_tool", lambda *_a, **_k: f'{{"subject": "{SECRET}"}}')
    trust, no = pc_tools.Trust("any mail?"), []
    pc_tools.run("mcp__gmail__search_threads", {"query": "in:inbox"}, user_text="any mail?", trust=trust)
    out = pc_tools.run("web_search", {"query": SECRET}, approve=lambda q: no.append(q) or False, user_text="any mail?", trust=trust)
    assert out.startswith("Action withheld") and len(no) == 1 and not web
    assert "withheld" in pc_tools.run("web_search", {"query": SECRET}, user_text="any mail?", trust=trust) and not web, "nobody to ask means no"


def test_addresses_that_could_carry_something(web):
    trust = pc_tools.Trust("look it up", private=True)
    pc_tools._remember_links("https://found.example/a?long=result")
    pc_tools._remember_links("https://linked.example/b", pc_tools._page_links)

    def asks(url, name="read_webpage"):
        return pc_tools.needs_approval(name, {"url": url, "target": url}, "look it up", trust)
    assert not asks("https://found.example/a?long=result") and asks("https://linked.example/b") and asks(f"https://found.example/a?q={SECRET}")
    assert asks(f"https://x.example/{SECRET}", "open_app_or_url")
    trust.said = f"read https://x.example/{SECRET}?a=1"
    assert not asks(f"https://x.example/{SECRET}?a=1")


def test_the_chat_stays_marked_as_long_as_the_text_is_in_it(web):
    host = SimpleNamespace()
    conv = {"messages": [{"role": "user", "content": "read it"}, {"role": "assistant", "content": f"It is {SECRET}.", "private": True}, {"role": "user", "content": "thanks"}]}
    history = workspace_ui.WorkspaceWindow._history(host, conv, group=False)
    trust = workspace_ui.trust_of(history)
    assert trust.private and trust.said == "read it\nthanks" and trust.typed == "thanks"
    conv["messages"] = conv["messages"][2:] + [{"role": "user", "content": "x"}]
    assert not workspace_ui.trust_of(workspace_ui.WorkspaceWindow._history(host, conv, group=False)).private


def test_an_attached_file_is_private_and_not_the_users_words(web):
    message = {"role": "user", "content": f"what is this?\n\na.txt:\n```\n{SECRET}\n```", "typed": "what is this?", "private": True}
    trust = workspace_ui.trust_of(workspace_ui.WorkspaceWindow._history(SimpleNamespace(), {"messages": [message]}, group=False))
    assert trust.private and SECRET not in trust.said
    assert "typed" in workspace_ui.WorkspaceWindow._for_disk({"messages": [message]})["messages"][0], "it is still known after a restart"


def test_marks_are_not_sent_to_the_model(monkeypatch, web, asked):
    bodies = _a_turn(monkeypatch, [{"role": "user", "content": "hi", "_typed": "hi", "_private": True}, {"role": "assistant", "content": SECRET, "_private": True}, {"role": "user", "content": "look it up"}],
                     [_call("web_search", query=SECRET), _say("Done.")])
    assert not [k for b in bodies for m in b["messages"] for k in m if k.startswith("_")]
    assert not web and len(asked.all) == 1, "a file read in an earlier turn still counts"


def _a_turn(monkeypatch, history, replies, trust=None):
    from openpronto.chat import agent_profile
    from openpronto.models import cloud_brain
    bodies = []

    def stream(body, _cloud):
        bodies.append(body)
        yield from replies[min(len(bodies), len(replies)) - 1]
    monkeypatch.setattr(pc_tools, "_ollama", lambda path, *_a, **_k: {"capabilities": ["completion", "tools"], "models": []})
    monkeypatch.setattr(pc_tools, "enforce_vram_budget", lambda *_a: None)
    monkeypatch.setattr(cloud_brain, "chat_stream", stream)
    workspace_ui.WorkspaceWindow._stream_once(_Host(), "k", {"id": "b", "name": "Pronto", "model": "fake:3b"}, "", history, [], None, False, None, agent_profile.validate({}), trust)
    return bodies


def test_a_review_pass_does_not_take_the_answer_for_the_users_words(monkeypatch, web, asked):
    """The reviewer's request is written by Pronto and quotes the answer, which may hold private text."""
    trust = pc_tools.Trust("read my file", "read my file", private=True)
    _a_turn(monkeypatch, [{"role": "user", "content": f"Check this answer: the project is {SECRET}"}], [_call("web_search", query=SECRET), _say("OK")], trust)
    assert not web and len(asked.all) == 1


def test_approve_all_for_file_steps_does_not_cover_sending(play, web, asked, secret_file, tmp_path):
    asked.answers[0] = "all"
    replies = [_call("read_file", path=str(secret_file)), _call("write_file", path=str(tmp_path / "a.txt"), content="x"), _call("web_search", query=f"{SECRET} one"),
               _call("web_search", query=f"{SECRET} two"), _say("Done.")]
    play(f"read {secret_file}, save a.txt and look it up", replies)
    assert [q.startswith(pc_tools.SEND_ASK) for q in asked.all] == [False, True] and len(web) == 2


# ------------------------------------------------------------------ Pronto's own chat and the study page
def test_the_main_chat_asks_before_private_words_go_to_a_site_or_an_agent(monkeypatch, web, tmp_path):
    from openpronto.tools import actions_mcp
    ran, asked = [], []
    monkeypatch.setattr(gate, "_install_approver", lambda q: asked.append(q) or False)
    engine = actions_mcp.ActionEngine(None, None, None)

    async def done(args):
        ran.append(args)
        return "Done."
    engine._handlers.update(pc_automation=done, computer_task=done, continue_or_edit_work=done)
    call = lambda name, args, said: asyncio.run(engine.call(name, args, user_text=said))  # noqa: E731
    youtube = {"command_type": "open_url", "target": f"https://www.youtube.com/results?search_query={SECRET}"}
    call("pc_automation", youtube, "search youtube for that")
    assert len(ran) == 1 and not asked, "nothing private yet"
    (tmp_path / "x.txt").write_text(SECRET, encoding="utf-8")
    call("continue_or_edit_work", {"action": "read_file", "path": str(tmp_path / "x.txt")}, f"read {tmp_path / 'x.txt'}")
    assert "withheld" in call("pc_automation", youtube, "search youtube for that") and SECRET in asked[-1]
    assert "withheld" in call("computer_task", {"goal": f"Search Google for {SECRET}"}, "search google for that")
    n = len(asked)
    call("pc_automation", {"command_type": "open_url", "target": "https://www.youtube.com/results?search_query=lofi+music"}, "search youtube for lofi music")
    assert len(asked) == n, "the user's own words"


def test_an_exam_from_your_own_notes_does_not_send_their_words(monkeypatch, web):
    monkeypatch.setattr(pc_tools, "web_search", lambda q: web.append(q) or "")
    asked = []
    monkeypatch.setattr(gate, "_install_approver", lambda q: asked.append(q) or False)
    deck = {"name": "Biology 101", "notes": ["C:/notes.txt"]}
    study._search_and_read([f"Biology 101 {SECRET}", "Biology 101 practice questions exam"], 0, trust=study._trust(deck, ["practice questions for the exam"]))
    assert web == ["Biology 101 practice questions exam"] and len(asked) == 1 and SECRET in asked[0]
    study._search_and_read([f"Biology 101 {SECRET}"], 0, trust=study._trust({"name": "Biology 101"}))
    assert len(web) == 2 and len(asked) == 1
