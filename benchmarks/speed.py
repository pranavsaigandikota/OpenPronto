"""How long until the first words? Runs one scripted chat through the app's real conversation code.

Each turn is timed from the moment the message is sent to the first sentence that would be shown and spoken, so it includes
everything the app does itself: looking up memories, building the prompt, choosing tools. Nothing is saved in your own data.

    python benchmarks/speed.py --model qwen3-vl:8b-instruct
    python benchmarks/speed.py --model qwen2.5:3b --host http://127.0.0.1:11436 --threads 4 --ctx 4096
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--model", required=True)
ap.add_argument("--host", default="http://127.0.0.1:11434")
ap.add_argument("--ctx", type=int, default=0, help="context size; 0 leaves the choice to the app")
ap.add_argument("--threads", type=int, default=0, help="processor threads, to stand in for a smaller PC")
ap.add_argument("--rounds", type=int, default=2)
ap.add_argument("--out", type=Path)
A = ap.parse_args()

_TMP = tempfile.TemporaryDirectory(prefix="pronto-speed-", ignore_cleanup_errors=True)
os.environ["JARVIS_DATA_DIR"] = _TMP.name
os.environ["JARVIS_OLLAMA_HOST"] = os.environ["PRONTO_OLLAMA_HOST"] = A.host
os.environ["JARVIS_LLM_MODEL"] = os.environ["PRONTO_LLM_MODEL"] = A.model
if A.ctx:
    os.environ["JARVIS_NUM_CTX"] = str(A.ctx)
sys.path.insert(0, os.environ.get("APP_UNDER_TEST") or str(Path(__file__).resolve().parent.parent))

from openpronto.chat import brain  # noqa: E402
from openpronto.tools.actions_mcp import ActionEngine  # noqa: E402
from openpronto.memory.memory_engine import MemoryEngine  # noqa: E402
from openpronto.models.ollama_client import OllamaClient  # noqa: E402
from openpronto.agents.perception import Perception  # noqa: E402

CHAT = [
    "Hey, how is your day going?",
    "I have a job interview on Friday and I'm a bit nervous.",
    "What is a good way to calm down before it starts?",
    "What's the difference between a virus and a bacterium?",
    "Thanks! What should I cook tonight if I only have rice and eggs?",
    "Which day was my interview again?",
]


class Speaker:
    """Stands in for the voice: notes when the first sentence arrives."""

    engine_name, busy, _pending, first = "none", False, 0, 0.0

    def begin_turn(self) -> int:
        self.first = 0.0
        return 1

    def say(self, _text: str, _turn: int = 0) -> None:
        self.first = self.first or time.perf_counter()

    def __getattr__(self, _name):
        return lambda *a, **k: None


async def main() -> dict:
    client = OllamaClient()
    client.model = A.model
    if A.threads:
        plain = client._options
        client._options = lambda overrides: plain(overrides) | {"num_thread": A.threads}
    seen, perception = Perception(), None
    perception, memory = seen, MemoryEngine(client)
    speaker = Speaker()
    talk = brain.Brain(client, perception, memory, ActionEngine(perception, memory, client), speaker)
    talk.loop = asyncio.get_running_loop()
    # One saved fact, as after a first day of use: with none, the app skips the memory lookup.
    await memory.add_fact("User's name is Sam", "identity", 0.95, source="explicit")
    t0 = time.perf_counter()
    await client.warm_up()
    await talk.prime()
    result = {"model": A.model, "context": client.num_ctx, "start_s": round(time.perf_counter() - t0, 2), "turns": []}
    for n in range(A.rounds):
        if n:
            talk.history.clear()
            talk.recent_replies.clear()
        for text in CHAT:
            await asyncio.sleep(1.5)            # people read the answer before they write again
            began = time.perf_counter()
            await talk._turn(text, "text")
            done, m = time.perf_counter(), client.last_metrics
            result["turns"].append({"round": n, "text": text, "first_s": round((speaker.first or done) - began, 3), "done_s": round(done - began, 3),
                                    "read": m.get("tokens_in"), "cached": m.get("tokens_cached"), "load_ms": m.get("load_ms"), "reply": (talk.history or [{"content": ""}])[-1]["content"][:160]})
            print(json.dumps(result["turns"][-1], ensure_ascii=False), flush=True)
    firsts = [t["first_s"] for t in result["turns"]]
    result |= {"first_words_median_s": round(statistics.median(firsts), 2), "first_words_worst_s": max(firsts), "very_first_s": firsts[0]}
    print(json.dumps({k: v for k, v in result.items() if k != "turns"}), flush=True)
    if A.out:
        A.out.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    return result


asyncio.run(main())
os._exit(0)
