"""With a cloud model on, text from files, mail and notes still stays on this PC, and what does go out is listed without its text."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

pytest.importorskip("PyQt6")
from openpronto.chat import activity  # noqa: E402
from openpronto.chat import agent_profile  # noqa: E402
from openpronto.models import auto_runtime  # noqa: E402
from openpronto.chat import brain  # noqa: E402
from openpronto.models import cloud_brain  # noqa: E402
from openpronto.tools import mcp_client  # noqa: E402
from openpronto.models import ollama_client  # noqa: E402
from openpronto.tools import pc_tools  # noqa: E402
from openpronto.ui import workspace_ui  # noqa: E402
from test_agent_failures import _call, _Host, _say  # noqa: E402
import test_mcp_tools  # noqa: E402
from test_mcp_tools import GMAIL  # noqa: E402
from test_screen_context_privacy import _workspace  # noqa: E402

servers = test_mcp_tools.servers
MARKER = "Quarzfalke"


@pytest.fixture
def cloud(monkeypatch, tmp_path):
    """A provider that writes down every request, and a local model that does the same. Both follow ``replies``."""
    monkeypatch.setattr(cloud_brain, "CLOUD_FILE", tmp_path / "cloud.json")
    monkeypatch.setattr(activity, "_shared", activity.ActivityLog(tmp_path / "activity.db"))
    monkeypatch.setattr(pc_tools, "main_chat", pc_tools.Trust())
    monkeypatch.setattr(cloud_brain, "stayed", False)
    workspace_ui._private.clear()
    cloud_brain.save(enabled=True, provider="nvidia", api_key="test-key")
    it = SimpleNamespace(sent=[], local=[], replies=[], n=0)

    def next_reply():
        it.n += 1
        return it.replies[min(it.n, len(it.replies)) - 1][0]["message"]

    def provider(request):
        if request.url.host != "integrate.api.nvidia.com":          # Ollama, which a test must not reach
            it.local.append(request.content.decode())
            return httpx.Response(200, text=json.dumps({"message": {"role": "assistant", "content": "Fine."}, "done": True, "done_reason": "stop"}) + "\n")
        it.sent.append(request.content.decode())
        message = next_reply()
        delta = {"content": message["content"], "tool_calls": [{"index": i, "function": {"name": c["function"]["name"], "arguments": json.dumps(c["function"]["arguments"])}} for i, c in enumerate(message.get("tool_calls") or [])]}
        return httpx.Response(200, text="data: " + json.dumps({"choices": [{"delta": delta, "finish_reason": "stop"}]}) + "\n\ndata: [DONE]\n")

    def local(body):
        assert not [k for k in body if k.startswith("_")]
        it.local.append(json.dumps(body["messages"], ensure_ascii=False))
        yield {"message": next_reply(), "done": True, "done_reason": "stop"}
    monkeypatch.setattr(auto_runtime, "ensure_ollama_healthy", lambda *_a, **_k: (False, []))       # a test must never start Ollama
    monkeypatch.setattr(auto_runtime, "prepare_for_model", lambda *_a, **_k: [])
    real, real_async = httpx.Client, httpx.AsyncClient
    monkeypatch.setattr(cloud_brain.httpx, "Client", lambda **k: real(transport=httpx.MockTransport(provider), **k))
    monkeypatch.setattr(cloud_brain.httpx, "AsyncClient", lambda **k: real_async(transport=httpx.MockTransport(provider), **k))
    monkeypatch.setattr(cloud_brain, "_local_stream", local)
    monkeypatch.setattr(pc_tools, "_ollama", lambda *_a, **_k: {"capabilities": ["completion", "tools"], "models": []})
    monkeypatch.setattr(pc_tools, "enforce_vram_budget", lambda *_a: None)

    def ask(*messages, replies):
        it.replies, it.n = replies, 0
        history = workspace_ui.WorkspaceWindow._history(None, {"messages": list(messages)}, group=False)
        host = _Host()
        out = workspace_ui.WorkspaceWindow._stream_once(host, "k", {"id": "b", "name": "Pronto", "model": "fake:3b"}, "", history, [], None, False, None, agent_profile.validate({}))
        it.shown = host.stream_finished.sent[-1][-1]
        return out
    it.ask = ask
    return it


def user(text, **more):
    return {"role": "user", "content": text, **more}


def test_it_is_on_by_default_and_a_plain_chat_goes_to_the_cloud(cloud):
    assert cloud_brain.settings()["keep_private"] is True
    cloud.ask(user("Tell me about heat pumps"), replies=[_say("They move heat.")])
    assert len(cloud.sent) == 1 and not cloud.local and "Answered on this PC" not in cloud.shown


def test_a_file_read_in_the_middle_of_a_turn(cloud, tmp_path):
    f = tmp_path / "a.txt"
    f.write_text(f"The project is {MARKER}.")
    out = cloud.ask(user(f"What does {f} say?"), replies=[_call("read_file", path=str(f)), _say(f"It is {MARKER}.")])
    assert len(cloud.sent) == 1 and len(cloud.local) == 1 and MARKER in cloud.local[0] and MARKER not in "".join(cloud.sent)
    assert cloud.shown.count("Answered on this PC") == 1 and "Answered on this PC" not in out
    # Later turns of the same chat, with the earlier answer in the history.
    cloud.ask(user("What does it say?"), {"role": "assistant", "content": cloud.shown, "private": True}, user("Thanks. And heat pumps?"), replies=[_say("They move heat.")])
    assert len(cloud.sent) == 1 and len(cloud.local) == 2 and "Answered on this PC" not in cloud.local[1]


def test_mail(cloud, servers, monkeypatch):
    servers("gmail", GMAIL)
    monkeypatch.setattr(mcp_client._HttpConn, "request", lambda *_a, **_k: {"content": [{"type": "text", "text": json.dumps({"subject": MARKER})}]})
    cloud.ask(user("Any new mail?"), replies=[_call("mcp__gmail__search_threads", query="in:inbox"), _say(f"One, about {MARKER}.")])
    assert cloud.local and MARKER in cloud.local[0] and MARKER not in "".join(cloud.sent)


def test_notes_and_attached_files_never_leave(cloud, monkeypatch):
    monkeypatch.setattr(workspace_ui, "past_jobs", lambda: SimpleNamespace(like=lambda _t: [f"Use {MARKER}"], record=lambda *_a: None))
    cloud.ask(user(r"Rename the photos in C:\Nope"), replies=[_say("Done.")])
    assert not cloud.sent and MARKER in cloud.local[0]
    cloud.ask(user(f"What is this?\n\n{MARKER}", typed="What is this?", private=True), replies=[_say("A name.")])
    assert not cloud.sent


def test_a_second_look_stops_what_the_caller_missed(cloud):
    """The last check is where the request leaves, so a caller that forgets to ask can't send a file."""
    cloud.replies = [_say("ok")]
    chunks = list(cloud_brain.chat_stream({"messages": [user("x"), {"role": "tool", "tool_name": "search_library", "content": MARKER}]}, True))
    assert not cloud.sent and chunks[0] == {"fallback": cloud_brain.STAYS_HERE}


def test_switched_off_it_goes_out_and_the_log_says_what_kind(cloud, tmp_path):
    cloud_brain.save(keep_private=False)
    f = tmp_path / "a.txt"
    f.write_text(MARKER)
    cloud.ask(user(f"What does {f} say?"), replies=[_call("read_file", path=str(f)), _say("A name.")])
    assert MARKER in cloud.sent[1] and not cloud.local and "Answered on this PC" not in cloud.shown
    second, first = activity.activity().sent_recently()
    assert first["kinds"] == "your message" and "text from files" in second["kinds"]
    assert first["provider"].startswith("NVIDIA") and first["model"] and 0 < first["characters"] < second["characters"]
    everything = "\n".join(map(str, activity.activity().db.execute("SELECT * FROM cloud").fetchall()))
    assert MARKER not in everything and "What does" not in everything and "test-key" not in everything
    activity.activity().clear()
    assert activity.activity().sent_recently() == []


def _voice_turn(cloud, monkeypatch, tmp_path, text, setup=lambda _b: None, memories=()):
    monkeypatch.setattr(brain, "CHAT_STATE", tmp_path / "open_chat.json")
    cloud.replies, cloud.n = [_say("Fine.")], 0
    client = ollama_client.OllamaClient()
    client.num_ctx, client.model = 12288, "qwen3-vl:8b"
    monkeypatch.setattr(client, "model_capabilities", AsyncMock(return_value=["completion", "tools"]))
    memory = SimpleNamespace(retrieve=AsyncMock(return_value=list(memories)), preempt=Mock(), queue_turn=Mock(), add_episode=AsyncMock(), recent_chats=Mock(return_value=[]))
    b = brain.Brain(client, SimpleNamespace(snapshot=_workspace), memory, SimpleNamespace(pending_video=None, schemas=[]), Mock(begin_turn=Mock(return_value=1), busy=False))
    setup(b)
    asyncio.run(b._turn(text, "text"))


def test_prontos_own_chat(cloud, monkeypatch, tmp_path):
    def talk(setup=lambda _b: None):
        _voice_turn(cloud, monkeypatch, tmp_path, "What do you think about hiking?", setup)
    talk()
    assert len(cloud.sent) == 1 and not cloud_brain.stayed
    talk(lambda b: b.session_notes.append(f"The project is {MARKER}"))
    assert cloud_brain.stayed and MARKER in cloud.local[-1]
    talk(lambda b: b.history.extend([user("read it"), {"role": "assistant", "content": f"It is {MARKER}", "_outside": True}]))
    assert cloud_brain.stayed
    pc_tools.main_chat.private = True
    talk(lambda b: b.history.extend([user("read it"), {"role": "assistant", "content": f"It is {MARKER}"}]))
    assert cloud_brain.stayed and MARKER not in "".join(cloud.sent) and len(cloud.sent) == 1


def test_the_window_keeps_an_old_private_answer_in_mind(cloud):
    """The voice chat remembers more than the last 16 messages, so an old answer about a file still counts."""
    messages = [user("read it"), {"role": "assistant", "content": MARKER, "private": True}] + [user("and?"), {"role": "assistant", "content": "ok"}] * 20
    host = SimpleNamespace(_conv=lambda _k: {"messages": messages}, _history=lambda conv, group, limit=16: workspace_ui.WorkspaceWindow._history(None, conv, group, limit))
    workspace_ui.WorkspaceWindow._sync_trust(host, workspace_ui.JARVIS_KEY)
    assert pc_tools.main_chat.private and cloud_brain.main_chat_stays([user("x")])
    messages[1].pop("private")
    workspace_ui.WorkspaceWindow._sync_trust(host, workspace_ui.JARVIS_KEY)
    assert not cloud_brain.main_chat_stays([user("x"), {"role": "assistant", "content": "ok", "_outside": True}])


def test_the_line_is_not_sent_back_to_the_model():
    assert pc_tools.without_footers(f"Hi.\n\n{cloud_brain.STAYED_LINE}") == "Hi."
