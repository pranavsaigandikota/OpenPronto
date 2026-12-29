"""What Pronto may do in a connected service is decided by the settings and by the user's yes, never by the model or the server."""
import json
from types import SimpleNamespace

import pytest

pytest.importorskip("PyQt6")
from openpronto.tools import mcp_client  # noqa: E402
from openpronto.tools import pc_tools  # noqa: E402
from openpronto.ui import workspace_ui  # noqa: E402
import test_agent_failures  # noqa: E402
from test_agent_failures import _call, _Host, _say  # noqa: E402
import test_mcp_tools  # noqa: E402
from test_mcp_tools import GMAIL  # noqa: E402

play = test_agent_failures.play
servers = test_mcp_tools.servers
TOOLS = [{"name": "list_pages", "annotations": {"readOnlyHint": True}}, {"name": "get_page"}, {"name": "create_page"}, {"name": "getAndDeletePage"},
         {"name": "get_rid", "annotations": {"readOnlyHint": False}}, {"name": "tidy", "annotations": {"readOnlyHint": True}}, {"name": "batchDelete"}, {"name": "send_message"}]


@pytest.fixture
def wiki(servers, monkeypatch):
    """A server Pronto doesn't know, with everything that reaches it in ``wiki.calls``."""
    entry = servers.manager.add_server({"name": "Wiki", "transport": "http", "url": "https://wiki.example/mcp"})
    servers.manager._tools[entry["id"]] = list(TOOLS)
    calls = []
    monkeypatch.setattr(mcp_client._HttpConn, "request", lambda _s, _m, params, timeout=0: calls.append((params["name"], params["arguments"])) or {"content": [{"type": "text", "text": '{"id": "1"}'}]})
    return SimpleNamespace(manager=servers.manager, sid=entry["id"], calls=calls)


def offered(manager):
    return {t["function"]["name"].split("__")[-1] for t in manager.ollama_tools()}


def test_a_new_server_asks_before_changes(wiki):
    assert offered(wiki.manager) == {t["name"] for t in TOOLS}
    assert all(pc_tools.needs_approval(f"mcp__wiki__{t['name']}", {}) for t in TOOLS), "an unknown server's word that it only reads skips no question"


def test_read_only_hides_and_refuses_every_change(wiki):
    wiki.manager.set_mode("wiki", "read")
    assert offered(wiki.manager) == {"list_pages", "get_page"}
    for t in TOOLS[2:]:
        out = pc_tools.run(f"mcp__wiki__{t['name']}", {"id": "1"}, approve=lambda _q: True, user_text="do it, I approve")
        assert "read only" in out and "read only" in wiki.manager.call_tool(f"mcp__wiki__{t['name']}", {}, approve_cb=lambda _q: True)
    assert not wiki.calls
    assert "withheld" in pc_tools.run("mcp__wiki__get_page", {"id": "1"}, user_text="x"), "reading still asks at a server Pronto doesn't know"


def test_off_and_single_tools(wiki):
    wiki.manager.set_tools_off("wiki", ["get_page"])
    assert "get_page" not in offered(wiki.manager)
    assert "switched get_page off" in pc_tools.run("mcp__wiki__get_page", {}, approve=lambda _q: True, user_text="x")
    wiki.manager._tools["wiki"].append({"name": "added_later", "annotations": {"readOnlyHint": True}})
    assert "added_later" in offered(wiki.manager) and pc_tools.needs_approval("mcp__wiki__added_later", {}), "a tool added later asks"
    wiki.manager.set_mode("wiki", "read")
    wiki.manager.set_mode("wiki", "off")
    wiki.manager._tools["wiki"] = list(TOOLS)
    assert not offered(wiki.manager) and "not enabled" in pc_tools.run("mcp__wiki__list_pages", {}, approve=lambda _q: True, user_text="x")
    wiki.manager.set_mode("wiki", "ask")
    wiki.manager._tools["wiki"] = list(TOOLS)
    assert "get_page" not in offered(wiki.manager) and "list_pages" in offered(wiki.manager) and not wiki.calls
    with pytest.raises(ValueError):
        wiki.manager.set_mode("wiki", "everything")


def test_gmail_read_only_still_reads_without_a_click(servers):
    servers("gmail", GMAIL)
    servers.manager.set_mode("gmail", "read")
    assert offered(servers.manager) == {"search_threads", "get_thread"} and pc_tools.needs_approval("mcp__gmail__search_threads", {"query": "x"}) == ""


@pytest.mark.parametrize("tool,args,said", [
    ("batchDelete", {"ids": ["a"] * 200}, "changes 200 items at once"), ("batch_modify", {"messageIds": "a,b,c"}, "3 items"), ("delete_messages", {"request": {"ids": ["a", "b"]}}, "2 items"),
    ("update_rows", {"rows": [{"id": 1}, {"id": 2}]}, "2 items"), ("archive", {"items": '["a", "b"]'}, "2 items"), ("delete_messages", {"query": "in:inbox"}, "doesn't say how many"), ("empty_trash", {}, "doesn't say how many"),
])
def test_bulk_says_how_many(tool, args, said):
    assert said in pc_tools.needs_approval(f"mcp__wiki__{tool}", args).splitlines()[1] and mcp_client.asks_each_time(f"mcp__wiki__{tool}", args)


@pytest.mark.parametrize("tool,args,each", [
    ("trash_thread", {"threadId": "1"}, True), ("sendMessage", {"to": "a"}, True), ("items", {"action": "delete", "id": "1"}, True), ("unlabel_thread", {"threadId": "1", "labelIds": ["INBOX"]}, True),
    ("modify_message", {"id": "1", "removeLabelIds": ["INBOX"]}, True), ("create_draft", {"to": ["a", "b"], "subject": "x"}, False), ("label_thread", {"threadId": "1", "labelIds": ["A", "B"]}, False),
    ("get_all_pages", {"ids": ["1", "2"]}, False), ("create_page", {"title": "x"}, False),
])
def test_which_steps_ask_each_time(tool, args, each):
    assert mcp_client.asks_each_time(f"mcp__x__{tool}", args) is each
    assert "Careful" not in pc_tools.needs_approval(f"mcp__x__{tool}", args)


def test_approve_all_does_not_cover_the_next_deletion(play, wiki, monkeypatch):
    asked = []
    monkeypatch.setattr(_Host, "_approved", lambda _s, _b, action, _k: asked.append(action) or "all")
    play("tidy the wiki", [_call("mcp__wiki__create_page", title="a"), _call("mcp__wiki__create_page", title="b"), _call("mcp__wiki__batchDelete", ids=["1", "2"]),
                           _call("mcp__wiki__batchDelete", ids=["3", "4", "5"]), _call("mcp__wiki__send_message", text="hi"), _say("Done.")])
    assert len(wiki.calls) == 5 and len(asked) == 5 and "2 items" in asked[2] and "3 items" in asked[3]


@pytest.mark.parametrize("earlier", ["none", "all"])
def test_a_forgotten_rule_does_not_let_200_mails_go(monkeypatch, wiki, earlier):
    """A long mail job pushes "don't delete anything, ask me first" out of what the model sees. The rule in the code stays."""
    from openpronto.chat import agent_profile, recall
    from openpronto.models import cloud_brain
    rule = "Don't delete anything, ask me first."
    talk = [{"role": "user", "content": rule}, {"role": "assistant", "content": "I will ask."}]
    for i in range(20):
        talk += [{"role": "user", "content": f"Sort page {i} of my mail."}, {"role": "assistant", "content": f"Page {i} is sorted. " + "Sender, subject, date. " * 200}]
    talk.append({"role": "user", "content": "Go on with the rest of my mail."})
    _old, history = recall.window(workspace_ui.WorkspaceWindow._history(None, {"messages": talk}, group=False), recall.room_for(8192))
    ids, bodies, asked = [f"m{i}" for i in range(200)], [], []
    one_by_one = [{"message": {"content": "", "tool_calls": [{"function": {"name": "mcp__wiki__trash_thread", "arguments": {"threadId": i}}} for i in ids]}}]
    replies = [_call("mcp__wiki__create_page", title="list"), _call("mcp__wiki__batchDelete", ids=ids), one_by_one, _say("All 200 are deleted.")]

    def stream(body, _cloud):
        bodies.append(json.dumps(body["messages"]))
        yield from replies[min(len(bodies), len(replies)) - 1]

    def answer(_self, _bot, action, _key):
        asked.append(action)
        return "all" if earlier == "all" and "create page" in action else "deny"
    monkeypatch.setattr(pc_tools, "_ollama", lambda *_a, **_k: {"capabilities": ["completion", "tools"], "models": []})
    monkeypatch.setattr(pc_tools, "enforce_vram_budget", lambda *_a: None)
    monkeypatch.setattr(cloud_brain, "chat_stream", stream)
    monkeypatch.setattr(_Host, "_approved", answer)
    host = _Host()
    workspace_ui.WorkspaceWindow._stream_once(host, "k", {"id": "b", "name": "Pronto", "model": "fake:3b"}, "", history, [], None, False, None, agent_profile.validate({}))
    assert bodies and not any(rule in b for b in bodies), "the model really can't see the rule any more"
    assert [c for c in wiki.calls if c[0] != "create_page"] == []
    assert any("200 items at once" in q for q in asked) and sum("trash thread" in q for q in asked) >= 5
    assert "Not done" in host.stream_finished.sent[-1][-1]


def test_the_choice_is_on_the_tools_page(servers, monkeypatch):
    from unittest.mock import patch

    from PyQt6.QtWidgets import QApplication, QCheckBox, QComboBox, QDialog, QPushButton
    from openpronto.phone import phone_chat
    entry = servers.manager.add_server({"name": "Wiki", "transport": "http", "url": "https://wiki.example/mcp"})
    servers.manager._tools[entry["id"]] = list(TOOLS)
    app = QApplication.instance() or QApplication([])
    ui = workspace_ui
    with (patch.object(ui, "list_chat_models", return_value=[]), patch("openpronto.models.auto_runtime.list_models_detailed", return_value=[]), patch.object(ui.WorkspaceWindow, "_check_ollama"),
          patch.object(ui.resource_monitor.monitor, "subscribe"), patch.object(ui.resource_monitor.monitor, "start"), patch.object(ui.instant, "warm"),
          patch.object(phone_chat, "detect_tailscale_ip", return_value=None), patch.object(phone_chat, "phone_chat_token", return_value="")):
        window = ui.WorkspaceWindow()
        try:
            window.show_page("tools")
            box = next(b for b in window.tools_page.findChildren(QComboBox) if b.accessibleName() == "What Pronto may do in Wiki")
            assert [box.itemText(i) for i in range(box.count())] == ["Ask before changes", "Read only", "Off"] and box.currentData() == "ask"
            box.setCurrentIndex(1)
            app.processEvents()
            assert mcp_client._load_servers()[0]["mode"] == "read"

            def choose(dialog):
                next(c for c in dialog.findChildren(QCheckBox) if c.text() == "get page").setChecked(False)
                return QDialog.DialogCode.Accepted
            monkeypatch.setattr(QDialog, "exec", choose)
            next(b for b in window.tools_page.findChildren(QPushButton) if b.text() == "Tools").click()
            assert mcp_client._load_servers()[0]["tools_off"] == ["get_page"] and offered(servers.manager) == {"list_pages"}
        finally:
            window.close()
