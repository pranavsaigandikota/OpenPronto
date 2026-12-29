"""The waits the app itself caused before the first word: looking at the hardware, writing down speech, swapping models."""
from __future__ import annotations

import asyncio
import threading
import time
from types import SimpleNamespace

from openpronto.voice import audio_io
from openpronto.models import auto_runtime
import httpx
from openpronto.models import hw_setup
import numpy as np
from openpronto.models import ollama_client
import pytest


def test_the_hardware_is_looked_at_once_not_on_every_message(monkeypatch):
    looks = []
    monkeypatch.setattr(hw_setup, "_specs", None)
    monkeypatch.setattr(hw_setup, "_look_at_hardware", lambda: looks.append(1) or hw_setup.HardwareSpecs("none", 0.0, 8.0, "cpu", 4, False))
    for _ in range(5):
        hw_setup.detect_specs()
    assert len(looks) == 1
    hw_setup.detect_specs(fresh=True)
    assert len(looks) == 2
    monkeypatch.setattr(hw_setup, "_specs", (time.monotonic() - hw_setup.SPECS_KEPT_S - 1, hw_setup.detect_specs()))
    hw_setup.detect_specs()
    assert len(looks) == 3


@pytest.mark.parametrize("ram,models", [(4.0, 1), (8.0, 2), (16.0, 2)])
def test_without_a_graphics_card_the_memory_model_does_not_push_out_the_chat_model(ram, models):
    specs = hw_setup.HardwareSpecs("none", 0.0, ram, "cpu", 4, False)
    assert auto_runtime._profile_for(specs).max_loaded_models == models


def _listener(monkeypatch, heard: list, words: list):
    class Whisper:
        def transcribe(self, audio, **_):
            words.append(len(audio))
            if len(audio) == 13:
                raise RuntimeError("broken")
            return iter([SimpleNamespace(text=" What time is it?", no_speech_prob=0.0, avg_logprob=-0.1, start=0.0, end=1.0)]), None

    lis = audio_io.Listener(SimpleNamespace(busy=False, playing=False), heard.append)
    lis.stt = Whisper()
    monkeypatch.setattr(lis, "_ensure_stt", lambda: None)
    monkeypatch.setattr(lis, "_is_self_echo", lambda _t: False)
    monkeypatch.setattr(audio_io, "filter_speaker_segments", lambda segs, *_: segs)
    from openpronto.voice import voiceprint

    monkeypatch.setattr(voiceprint.gate, "evaluate", lambda *_a, **_k: (True, ""), raising=False)
    threading.Thread(target=lis._stt_loop, daemon=True).start()
    return lis


def test_words_prepared_during_the_pause_are_used_once_and_only_if_nothing_followed(monkeypatch):
    heard, words = [], []
    lis = _listener(monkeypatch, heard, words)
    sound = np.zeros(16000, dtype=np.float32)
    lis._stt_q.put(audio_io._Early(sound[:8000], 900.0))
    lis._stt_q.join()
    assert not heard                                                # nothing is sent while the user may still be talking
    lis._stt_q.put((sound, False, 900.0))
    lis._stt_q.join()
    assert words == [8000] and heard == ["What time is it?"]        # written down once
    lis._stt_q.put(audio_io._Early(sound[:8000], 900.0))
    lis._stt_q.put((sound, False, 1500.0))                          # they went on talking
    lis._stt_q.join()
    assert words == [8000, 8000, 16000]
    lis._stt_q.put(audio_io._Early(sound[:13], 700.0))              # a failed early look says nothing
    lis._stt_q.join()
    assert len(heard) == 2


def test_streamed_replies_leave_their_speed_behind(monkeypatch):
    """The chat stopped reading at the last chunk, so the speed of a reply was never written down."""
    from openpronto.chat import brain

    lines = '{"message":{"content":"Hi there."},"done":false}\n{"message":{"content":""},"done":true,"eval_count":3,"eval_duration":1000000,"prompt_eval_count":50}\n'
    client = ollama_client.OllamaClient()
    client._client = httpx.AsyncClient(base_url=client.host, transport=httpx.MockTransport(lambda _r: httpx.Response(200, text=lines)))
    monkeypatch.setattr(auto_runtime, "prepare_for_model", lambda *_a, **_k: None)
    talk = brain.Brain.__new__(brain.Brain)
    talk.client, talk._cut_carry, talk.recent_replies = client, None, []
    talk.speaker, talk.actions = SimpleNamespace(say=lambda *_a: None), SimpleNamespace(schemas=[])
    text, _calls, _again = asyncio.run(talk._generate([{"role": "user", "content": "hi"}], False, 1, False, 0.0))
    assert text == "Hi there." and client.last_metrics["tokens_in"] == 50


def test_the_tool_list_stays_the_same_when_only_the_reply_mentions_a_video():
    from openpronto.chat.brain import tools_for

    schemas = [{"function": {"name": n}} for n in ("pc_automation", "local_video", "routine")]
    names = lambda said: [s["function"]["name"] for s in tools_for(said, schemas)]
    calm = [{"role": "user", "content": "How do I calm down before an interview tomorrow?"}, {"role": "assistant", "content": "Breathe, or watch a video of the sea."}]
    assert names(calm + [{"role": "user", "content": "Thanks! And what should I cook tonight with rice?"}]) == ["pc_automation", "routine"]
    offer = [{"role": "user", "content": "I'm bored, any ideas for tonight?"}, {"role": "assistant", "content": "Want me to make a short video about it?"}]
    assert names(offer + [{"role": "user", "content": "yes please"}]) == ["pc_automation", "routine", "local_video"]
    assert names([{"role": "user", "content": "Make a video of a cat"}])[-1] == "local_video"
