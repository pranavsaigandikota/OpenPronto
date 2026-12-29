"""What Pronto knows about the screen stays on this PC when a cloud model answers."""
import asyncio
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from openpronto.chat import brain
from openpronto.models import cloud_brain
from openpronto import config
from openpronto import core
from openpronto.models import ollama_client
from openpronto.agents.perception import Breadcrumb, WindowInfo, WorkspaceState

SECRETS = ("Salary review", "Divorce lawyer", "tax form with an error")


def _workspace() -> WorkspaceState:
    now = time.time()
    return WorkspaceState(window=WindowInfo(hwnd=1, title="Salary review - Word", app="Word"), window_since=now - 90,
                          breadcrumbs=[Breadcrumb(now, "Chrome: Divorce lawyer")], screen_note="The user has a tax form with an error open.", screen_note_t=now)


def test_background_screen_descriptions_are_off_until_the_user_turns_them_on():
    assert config.PerceptionConfig().ambient_enabled is False and core.Settings().ambient_enabled is False


@pytest.mark.parametrize("ctx, model", [(4096, "qwen2.5:0.5b"), (4096, "qwen3-vl:8b"), (12288, "qwen3-vl:8b")])
@pytest.mark.parametrize("text", ["What do you think about hiking on Sunday?", "Tell me a long story about hiking on Sunday"])
def test_a_turn_does_not_send_the_screen_to_a_cloud_model(monkeypatch, tmp_path, text, ctx, model):
    """Runs a real turn up to the web request and reads what would have been sent."""
    sent: list[str] = []

    async def astream(messages, tools=None, options=None):
        sent.append(json.dumps(cloud_brain._body(messages, tools, options)["messages"], ensure_ascii=False))
        yield {"message": {"content": "Fine."}, "done": False}
        yield {"message": {"content": ""}, "done": True, "done_reason": "stop"}

    monkeypatch.setattr(brain, "CHAT_STATE", tmp_path / "open_chat.json")
    monkeypatch.setattr(cloud_brain, "active", lambda: True)
    monkeypatch.setattr(cloud_brain, "astream", astream)
    client = ollama_client.OllamaClient()
    client.num_ctx, client.model = ctx, model
    monkeypatch.setattr(client, "model_capabilities", AsyncMock(return_value=["completion", "tools"]))
    memory = SimpleNamespace(retrieve=AsyncMock(return_value=[]), preempt=Mock(), queue_turn=Mock(), add_episode=AsyncMock(), recent_chats=Mock(return_value=[]))
    speaker = Mock(begin_turn=Mock(return_value=1), busy=False)
    b = brain.Brain(client, SimpleNamespace(snapshot=_workspace), memory, SimpleNamespace(pending_video=None, schemas=[]), speaker)
    asyncio.run(b._turn(text, "text"))
    assert sent and all("hiking on Sunday" in s for s in sent)
    assert not [w for s in sent for w in SECRETS if w in s]


def test_a_local_model_still_gets_the_screen_context():
    text = _workspace().to_prompt()
    assert all(w in text for w in SECRETS)
    message = {"role": "user", "content": f"Live workspace:\n{text}\n\nHello", "_hide_from_cloud": text.partition("\n")[2]}
    assert "_hide_from_cloud" not in ollama_client.OllamaClient._clean_messages([message])[0]
    assert "Hello" in cloud_brain._to_openai([message])[0]["content"]
