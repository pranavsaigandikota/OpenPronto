"""Mistakes a review of 0.5.0 found before it was published. Each test failed before its fix."""
from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

from openpronto.voice import audio_io
from openpronto.models import auto_runtime
from openpronto.chat import brain
from openpronto.chat import chat_context
from openpronto.models import hw_setup
from openpronto.safety import net_policy
import numpy as np
import pytest
from test_small_context_chat import talk  # noqa: F401


def test_a_new_policy_file_cannot_switch_off_the_administrators_old_one(tmp_path, monkeypatch):
    monkeypatch.setattr(net_policy.sys, "platform", "win32")
    monkeypatch.setenv("ProgramData", str(tmp_path))
    for name in ("BuddyAI", "OpenPronto"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "policy.json").write_text("{}")
    assert net_policy._admin_policy_file().parent.name == "BuddyAI"
    (tmp_path / "BuddyAI" / "policy.json").unlink()
    assert net_policy._admin_policy_file().parent.name == "OpenPronto"


def _reply(client, said):
    b = object.__new__(brain.Brain)
    b.client, b._cut_carry, b.recent_replies = client, None, []
    b.speaker = SimpleNamespace(say=lambda text, _turn: said.append((text, time.perf_counter())))
    b.actions = SimpleNamespace(schemas=[])
    return asyncio.run(b._generate([{"role": "user", "content": "hi"}], False, 1, False, 0.0))


def test_the_last_sentence_is_spoken_before_the_bookkeeping():
    said = []

    class Client:
        model, num_ctx = "m", 8192

        async def chat_stream(self, *_a, **_k):
            yield {"message": {"content": "It is four o'clock."}, "done": False}
            yield {"message": {"content": ""}, "done": True, "done_reason": "stop"}
            self.finished = time.perf_counter()
            await asyncio.sleep(0.05)

    client = Client()
    text, calls, repeated = _reply(client, said)
    assert text == "It is four o'clock." and not calls and not repeated
    assert [t for t, _ in said] == ["It is four o'clock."] and said[0][1] <= client.finished


@pytest.mark.parametrize("found, looks", [(hw_setup.HardwareSpecs("NVIDIA GeForce RTX 4070", 0.0, 16.0, "cpu", 8, False), 2),
                                          (hw_setup.HardwareSpecs("Intel UHD", 0.0, 16.0, "cpu", 8, False), 1)])
def test_a_card_that_did_not_answer_is_asked_again_soon(monkeypatch, found, looks):
    seen, now = [], [1000.0]
    monkeypatch.setattr(hw_setup, "_specs", None)
    monkeypatch.setattr(hw_setup, "_look_at_hardware", lambda: seen.append(1) or found)
    monkeypatch.setattr(hw_setup.time, "monotonic", lambda: now[0])
    hw_setup.detect_specs()
    now[0] += 30
    hw_setup.detect_specs()
    assert len(seen) == looks


def test_without_a_graphics_card_two_chat_models_are_not_kept():
    profile = auto_runtime.build_runtime_profile(hw_setup.HardwareSpecs("none", 0.0, 8.0, "cpu", 4, False))
    loaded = [{"name": "qwen2.5:1.5b", "size": 10**9}, {"name": "nomic-embed-text:latest", "size": 3 * 10**8}]
    assert auto_runtime.plan_memory_transition("qwen2.5:3b", loaded, profile) == ["qwen2.5:1.5b"]


@pytest.mark.parametrize("text", [
    "what's on my calendar today", "do I have any meetings tomorrow", "any new emails?", "summarize my inbox", "where's my tax pdf", "what's in my downloads folder",
    "how much battery do I have", "how much disk space do I have left", "how much RAM am I using", "which apps are running", "is chrome running", "what's my ip address",
    "what's on my clipboard", "what's the weather in Orlando", "who won the game last night", "what's the latest news on nvidia", "how's that job going", "what routines do I have"])
def test_questions_about_this_pc_keep_their_tools_in_a_small_context(talk, text):  # noqa: F811
    b, sent = talk
    offered = []
    original = b.client.chat_stream

    async def chat_stream(messages, tools=None, **k):
        offered.append(tools)
        async for chunk in original(messages, **k):
            yield chunk

    b.client.chat_stream = chat_stream
    b.actions.schemas = [{"function": {"name": "pc_automation", "description": "Does things on this PC"}}]
    asyncio.run(b._turn(text, "text"))
    assert offered[0]


@pytest.mark.parametrize("text", ["Hey, how is your day going?", "I have a job interview on Friday and I'm nervous.", "What's the difference between a virus and a bacterium?",
                                  "What should I cook tonight if I only have rice and eggs?", "Tell me a joke", "What is a good way to calm down?"])
def test_plain_talk_stays_fast(text):
    assert not chat_context.needs_this_pc(text)


def test_deleting_and_cancelling_count_as_actions():
    from openpronto.tools.actions_mcp import explicit_action_request
    for text in ("delete the screenshots", "cancel my 5 o'clock reminder", "empty the recycle bin", "restart my computer"):
        assert explicit_action_request(text), text
    assert not explicit_action_request("How do I delete a file in Windows?")


def test_the_old_wake_phrase_works_where_the_app_was_set_up_under_its_old_name(monkeypatch, tmp_path):
    monkeypatch.setattr(audio_io, "DATA_DIR", tmp_path / "BuddyAI" / "data")
    wake = audio_io.wake_pattern(audio_io.AUDIO.wake_word)
    assert wake.match("Hey Buddy, what time is it?") and wake.match("Hey Pronto, what time is it?")
    monkeypatch.setattr(audio_io, "DATA_DIR", tmp_path / "OpenPronto" / "data")
    assert not audio_io.wake_pattern(audio_io.AUDIO.wake_word).match("Hey Buddy, what time is it?")


def test_old_footers_are_still_left_out():
    from openpronto.tools import pc_tools
    assert pc_tools.without_footers("Hello.\n\n**Not finished.** Buddy ran out of steps before the end.\n") == "Hello."


def test_quiet_words_count_when_deciding_on_the_early_text():
    first, later = audio_io._Early(np.zeros(16000), 1500.0), 1500.0 + 800.0      # 0.8 s of quiet speech followed
    assert first.voiced_ms != later
