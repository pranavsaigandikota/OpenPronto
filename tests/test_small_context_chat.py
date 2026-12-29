"""Talking on a PC with a small context (4,096 tokens): the whole chat reaches the model, behind instructions that never change."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from openpronto.chat import brain
from openpronto.chat import chat_context
import pytest


@pytest.fixture
def talk(monkeypatch):
    sent = []

    class Client:
        model, num_ctx, last_metrics = "qwen3-vl:8b-instruct", 4096, {}

        async def model_capabilities(self):
            return ["completion", "tools"]

        async def chat_stream(self, messages, **_):
            sent.append(messages)
            yield {"message": {"content": "Sure thing, that sounds good."}, "done": False}
            yield {"message": {"content": ""}, "done": True}

        async def find_model(self, *_a, **_k):
            return None

        async def chat(self, messages, **_):
            sent.append(messages)
            return {"content": ""}

    class Memory(SimpleNamespace):
        async def retrieve(self, *_a, **_k):
            return []

    monkeypatch.setattr(brain.Brain, "_load_chat", lambda self: None)
    monkeypatch.setattr(brain.Brain, "_save_chat", lambda self: None)
    speaker = SimpleNamespace(begin_turn=lambda: 1, say=lambda *_a: None, end_turn=lambda *_a: None, stop=lambda: None, busy=False)
    seen = SimpleNamespace(snapshot=lambda: SimpleNamespace(to_prompt=lambda: "Time: Tuesday", window=SimpleNamespace(describe=lambda: "")), note_user_text=lambda *_a: None)
    memory = Memory(preempt=lambda: None, queue_turn=lambda *_a: None, recent_chats=lambda _n: [])
    b = brain.Brain(Client(), seen, memory, SimpleNamespace(schemas=[], pending_video=None, reset_turn=lambda: None), speaker)
    return b, sent


def test_earlier_messages_reach_the_model(talk):
    b, sent = talk
    for text in ("I have a job interview on Friday and I'm a bit nervous.", "What's the difference between a virus and a bacterium?",
                 "What should I cook tonight if I only have rice and eggs?", "Which day was my interview again?"):
        asyncio.run(b._turn(text, "text"))
    last = sent[-1]
    assert any("interview on Friday" in m["content"] for m in last if m["role"] == "user")
    assert [m["role"] for m in last].count("system") == 1 and chat_context.TALK in last[0]["content"]


def test_the_start_up_already_reads_the_instructions_used_for_talking(talk):
    b, sent = talk
    asyncio.run(b.prime())
    ready = [m[0]["content"] for m in sent]
    asyncio.run(b._turn("Hey, how is your day going?", "text"))
    assert sent[-1][0]["content"] in ready
