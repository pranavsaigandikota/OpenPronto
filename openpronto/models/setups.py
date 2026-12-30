"""Which engine setup finishes this PC's own requests first? Works for any model Ollama can run.

Reading and writing pull in different directions, so neither speed says which setup is best. Each setup is timed on whole requests, and
the time of a request is described as start + tokens read * a + tokens written * b. The setup that would have needed the least time for the
requests this model really got wins. Only their sizes are kept, never their text.

What is tried comes from the model itself (does it have experts?), not from its name. The trial runs in an Ollama of its own on another
port, so the one you use is never restarted. The weights stay the same, and a setup that answers the check questions worse is dropped.
"""
from __future__ import annotations

import json
import logging
import os
import random
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable

from openpronto.config import DATA_DIR, LLM

log = logging.getLogger("jarvis.setups")

CACHE = {"LLAMA_ARG_MOE_CACHE_FIT": "1"}        # graphics memory holds the experts used most, and not whole layers
BATCHES = (2048, 4096)                          # Ollama's own is 512
GAIN = 1.1                                      # leave the simplest setup only for this much
SIZES = ((512, 48), (6000, 48), (1500, 400))    # tokens read and written in the trial requests
USUAL = ((500, 100), (1500, 300), (2500, 500), (6000, 300), (1500, 1200))      # until enough real requests are known
KEEP, ENOUGH = 200, 20
PATH = DATA_DIR / "request_sizes.json"
QUESTIONS = (("What is 17 * 23? Answer with the number only.", "391"), ("What is 1000 - 358? Answer with the number only.", "642"),
             ("Spell the word 'planet' backwards. Answer with one word only.", "tenalp"), ("What is the capital of Australia? One word only.", "canberra"),
             ("Which is larger, 9.8 or 9.11? Answer with the number only.", "9.8"), ("How many days are in the first three months of 2027? Number only.", "90"),
             ("Give the chemical symbol of sodium only.", "na"), ("Sort ascending, comma separated, nothing else: 31, 4, 15, 9", "4,9,15,31"))
_lock = threading.Lock()
_live: tuple[float, bool] = (-1e9, False)


# ------------------------------------------------------------------ what this PC's requests look like
def _all_sizes() -> dict[str, list]:
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def note(model: str, chunk: dict) -> None:
    """Remember how much the last request read and wrote. ``chunk`` is the end of Ollama's reply."""
    read = int(chunk.get("prompt_eval_count") or 0) - int(chunk.get("prompt_eval_cached_count") or 0)
    written = int(chunk.get("eval_count") or 0)
    if written < 2:
        return                                  # only loads the model
    with _lock:
        data = _all_sizes()
        key = model.lower().removesuffix(":latest")
        data[key] = [*(data.get(key) or []), [max(0, read), written]][-KEEP:]
        try:
            PATH.parent.mkdir(parents=True, exist_ok=True)
            PATH.write_text(json.dumps(data), encoding="utf-8")
        except OSError as e:
            log.info("could not keep a request size: %s", e)


def sizes(model: str) -> tuple[list, bool]:
    """The sizes to decide with, and whether they come from real use."""
    own = _all_sizes().get(model.lower().removesuffix(":latest")) or []
    return (own, True) if len(own) >= ENOUGH else ([list(s) for s in USUAL], False)


# ------------------------------------------------------------------ the decision
def cost(rows: list[tuple[int, int, float]]) -> list[float]:
    """Start time, seconds per token read and per token written, from requests of (read, written, seconds). Least squares."""
    xs = [(1.0, r, w) for r, w, _s in rows]
    a = [[sum(x[i] * x[j] for x in xs) for j in range(3)] + [sum(x[i] * r[2] for x, r in zip(xs, rows))] for i in range(3)]
    for i in range(3):
        swap = max(range(i, 3), key=lambda k: abs(a[k][i]))
        a[i], a[swap] = a[swap], a[i]
        if abs(a[i][i]) < 1e-9:
            raise ValueError("the trial requests were too alike")
        a[i] = [v / a[i][i] for v in a[i]]
        for k in range(3):
            if k != i:
                a[k] = [v - a[k][i] * w for v, w in zip(a[k], a[i])]
    return [max(0.0, r[3]) for r in a]


def total(setup: dict, wanted: list) -> float:
    start, read, write = setup["cost"]
    return sum(start + read * r + write * w for r, w in wanted)


def pick(setups: list[dict], wanted: list) -> dict | None:
    """The setup that needs the least time for ``wanted``. The first one is the simplest, and stays unless another is clearly faster."""
    if not setups:
        return None
    best = min(setups, key=lambda s: total(s, wanted))
    return best if total(setups[0], wanted) >= total(best, wanted) * GAIN else setups[0]


# ------------------------------------------------------------------ measuring
def experts(model: str) -> int:
    """How many experts each layer has. 0 for a dense model or when Ollama doesn't say."""
    try:
        req = urllib.request.Request(f"{LLM.host.rstrip('/')}/api/show", json.dumps({"model": model}).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            info = json.loads(r.read()).get("model_info") or {}
        return int(info.get(f"{info.get('general.architecture')}.expert_count") or 0)
    except (OSError, ValueError, TypeError):
        return 0


class Engine:
    """An Ollama of our own on a free port, with ``env`` on top of this PC's settings."""

    def __init__(self, env: dict[str, str]) -> None:
        self.env = env

    def __enter__(self) -> "Engine":
        from openpronto.models import auto_runtime

        exe = auto_runtime.find_ollama_executable()
        if not exe:
            raise OSError("Ollama was not found")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.base = f"http://127.0.0.1:{s.getsockname()[1]}"
        mine = {k: v for k, v in os.environ.items() if k not in CACHE}
        self.process = subprocess.Popen([exe, "serve"], env={**mine, **self.env, "OLLAMA_HOST": self.base.removeprefix("http://"), "OLLAMA_NUM_PARALLEL": "1"},
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        for _ in range(80):
            try:
                self.post("/api/show", {"model": "-"}, 5)
            except urllib.error.HTTPError:
                return self                     # it answers, if only that there is no such model
            except OSError:
                time.sleep(0.25)
        self.__exit__()
        raise OSError("the trial Ollama did not start")

    def __exit__(self, *_a: Any) -> None:
        self.process.terminate()
        try:
            self.process.wait(30)
        except subprocess.TimeoutExpired:
            self.process.kill()

    def post(self, path: str, body: dict, timeout: float = 600) -> dict:
        req = urllib.request.Request(self.base + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")

    def ask(self, model: str, options: dict, text: str, words: int) -> tuple[int, int, float, str]:
        start = time.perf_counter()
        got = self.post("/api/chat", {"model": model, "stream": False, "think": False, "messages": [{"role": "user", "content": text}],
                                      "options": {"temperature": 0, "num_predict": words, **options}})
        return int(got.get("prompt_eval_count") or 0), int(got.get("eval_count") or 0), time.perf_counter() - start, str((got.get("message") or {}).get("content") or "")

    def unload(self, model: str) -> None:
        try:
            self.post("/api/generate", {"model": model, "keep_alive": 0}, 60)
            time.sleep(2)
        except OSError:
            pass


def _text(tokens: int) -> str:
    # The numbers come first and differ each time, so nothing is answered from the last request.
    return " ".join(f"Ship {random.randint(1, 99999)} left pier {i % 40} with tea." for i in range(max(4, (tokens - 60) // 14)))


def trial(engine: Engine, model: str, options: dict) -> dict[str, Any]:
    """Time one setup and count its right answers."""
    engine.ask(model, options, "Hi", 4)                         # loads the model
    engine.ask(model, options, _text(1000) + "\nDescribe the harbour.", 100)     # an expert cache starts empty
    rows = []
    for read, words in SIZES:
        r, w, seconds, _t = engine.ask(model, options, _text(read) + "\nWrite a long novel about this harbour, at least 5,000 words. Start at once.", words)
        rows.append((r, w, seconds))
    right = sum(engine.ask(model, options, q, 40)[3].lower().replace(" ", "").strip(".") == a for q, a in QUESTIONS)
    return {"cost": cost(rows), "right": right}


def measure(model: str, ctx: int, say: Callable[[str], None] = lambda _t: None, stopped: Callable[[], bool] = lambda: False,
            engine: Callable[[dict], Any] = Engine, trial: Callable = trial, has_experts: Callable[[str], int] = experts) -> list[dict] | None:
    """Every setup worth trying for ``model``, timed. The first is the one Ollama uses by itself. None when stopped."""
    found: list[dict] = []
    for env in ({}, CACHE) if has_experts(model) else ({},):
        with engine(env) as e:
            try:
                for batch in (0, *BATCHES):
                    if stopped():
                        return None
                    options = {"num_batch": batch} if batch else {}
                    name = " and ".join([*(["an expert cache"] if env else []), *([f"a batch of {batch}"] if batch else [])]) or "Ollama's own settings"
                    say(f"Trying {name}")
                    try:
                        got = trial(e, model, {"num_ctx": ctx, **options})
                    except (OSError, ValueError) as why:        # too big for this PC
                        log.info("%s with %s: %s", model, name, why)
                        if not found:
                            raise
                        break
                    if not found or got["right"] >= found[0]["right"]:
                        found.append({"name": name, "env": dict(env), "options": options, **got})
                    else:
                        log.warning("%s with %s answered %d of %d and not %d, dropped", model, name, got["right"], len(QUESTIONS), found[0]["right"])
            finally:
                e.unload(model)
    return found


# ------------------------------------------------------------------ is it switched on?
def cache_on() -> bool:
    """Does the Ollama that is running have the expert cache? It reads its settings only when it starts, so asking twice a minute is plenty."""
    global _live
    now = time.monotonic()
    if now - _live[0] > 30:
        _live = (now, _look())
    return _live[1]


def _look() -> bool:
    import psutil

    port = LLM.host.rstrip("/").rsplit(":", 1)[-1]
    for p in psutil.process_iter(["name"]):
        try:
            if (p.info["name"] or "").lower() in ("ollama.exe", "ollama") and "serve" in p.cmdline():
                env = p.environ()
                if env.get("OLLAMA_HOST", "127.0.0.1:11434").rstrip("/").rsplit(":", 1)[-1] in (port, "127.0.0.1", "0.0.0.0", "localhost"):
                    return env.get("LLAMA_ARG_MOE_CACHE_FIT") == "1"
        except (psutil.Error, OSError):
            continue
    return False
