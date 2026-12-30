"""Make a model that doesn't fit on the graphics card read faster, by measuring it on this PC.

A model that spills into normal memory reads long prompts slowly with Ollama's default batch of 512 tokens. A larger batch was
2.3 to 3 times faster on models of 18, 23 and 53 GB with a 16 GB card, and made no difference to models that fit. So nothing is
assumed: each spilled model is measured, a setting is kept only when it wins clearly, and the result is measured again after a
change of model, Ollama, driver or hardware.
"""
from __future__ import annotations

import json
import logging
import random
import threading
import urllib.request
from typing import Any, Callable

from openpronto.config import DATA_DIR, LLM
from openpronto.models import setups

log = logging.getLogger("jarvis.tune")

BATCHES = (1024, 2048, 4096)    # Ollama's own is 512
GAIN = 1.3                      # keep a setting only if it reads this much faster
MAY_LOSE = 0.85                 # and writes at least this share as fast
ON_CARD = 0.9                   # a model with this share on the card has nothing to gain
PATH = DATA_DIR / "tuned.json"
_busy = threading.Lock()
_chosen: dict[tuple[str, bool], dict] = {}      # decided once per start: a change of setup loads the model again


def _name(model: str) -> str:
    return model.lower().removesuffix(":latest")


def load() -> dict[str, dict]:
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def options(model: str) -> dict[str, int]:
    """The measured options for ``model``. Empty when it was not measured or nothing won."""
    found = load().get(_name(model))
    if not isinstance(found, dict):
        return {}
    if not found.get("setups"):
        return dict(found.get("options") or {})
    key = (_name(model), setups.cache_on())
    if key not in _chosen:
        # Only what works in the Ollama that is running. A setup with another engine setting needs a restart, which is the user's decision.
        here = [s for s in found["setups"] if bool(s["env"]) == key[1]]
        _chosen[key] = dict((setups.pick(here, setups.sizes(model)[0]) or {}).get("options") or {})
    return dict(_chosen[key])


def cpu_options(model: str) -> dict[str, int]:
    """The number of processor threads that won for ``model`` without the graphics card, or nothing."""
    found = load().get(_name(model) + "@cpu")
    return dict(found.get("options") or {}) if isinstance(found, dict) else {}


def thread_counts() -> list[int]:
    """Worth trying: all cores, fewer (cores of two kinds slow each other down, and memory is often the limit), and every hardware thread."""
    import psutil

    cores, every = psutil.cpu_count(logical=False) or 2, psutil.cpu_count() or 2
    return sorted({n for n in (cores // 3, cores // 2, cores * 3 // 4, cores, every) if n >= 2})


def compare_cpu(model: str, ctx: int, say: Callable[[str], None] = lambda _t: None, trial: Callable | None = None, counts: list[int] | None = None) -> dict[str, Any] | None:
    """Time ``model`` on the processor with several numbers of threads. Ollama's own choice stays unless another one is clearly faster."""
    from openpronto.models import fit

    if not _busy.acquire(blocking=False):
        return None
    try:
        trial = trial or _trial
        wanted, real = setups.sizes(model)
        read, written = (sum(w[i] for w in wanted) for i in (0, 1))
        rows = []
        for n in [0, *(counts or thread_counts())]:
            say(f"Trying {n} threads" if n else "Trying Ollama's own number of threads")
            extra = {"num_gpu": 0, **({"num_thread": n} if n else {})}
            trial(model, ctx, extra)                                # the first call loads the model again
            runs = [trial(model, ctx, extra) for _ in range(2)]
            fast = [sum(r[i] for r in runs) / 2 for i in (0, 1)]
            rows.append({"threads": n, "read": round(fast[0]), "write": round(fast[1], 1), "seconds": read / fast[0] + written / fast[1]})
        best = min(rows, key=lambda r: r["seconds"])
        gain = rows[0]["seconds"] / best["seconds"]
        won = best["threads"] and gain >= 1.1
        best = best if won else rows[0]
        found = {"model": model, "fingerprint": fit.fingerprint(model), "options": {"num_thread": best["threads"]} if won else {}, "tried": rows, "real": real, "env": {},
                 "read": best["read"], "write": best["write"], "before": {"read": rows[0]["read"], "write": rows[0]["write"]},
                 "why": f"With {best['threads']} threads, {'your' if real else 'typical'} requests take {100 - 100 / gain:.0f}% less time on the processor." if won
                 else "Ollama's own number of threads is already the best on this processor."}
        _save(model + "@cpu", found)
        return found
    except (OSError, ValueError, KeyError) as e:
        log.warning("could not measure %s on the processor: %s", model, e)
        return None
    finally:
        _busy.release()


def engine_env() -> dict[str, str]:
    """What to add when Pronto starts Ollama itself: engine settings that won for a model on this PC and change nothing for the others."""
    env: dict[str, str] = {}
    for name, found in load().items():
        if isinstance(found, dict) and found.get("setups"):
            env.update((setups.pick(found["setups"], setups.sizes(name)[0]) or {}).get("env") or {})
    return env


def compare(model: str, ctx: int, say: Callable[[str], None] = lambda _t: None, stopped: Callable[[], bool] = lambda: False,
            measure: Callable = setups.measure, mark: Callable[[str], dict] | None = None) -> dict[str, Any] | None:
    """Time whole requests with every setup worth trying, and keep them all: which one wins depends on how the model is used."""
    from openpronto.models import auto_runtime, fit

    if not _busy.acquire(blocking=False):
        return None
    try:
        now = (mark or fit.fingerprint)(model)
        auto_runtime._unload_model_sync(LLM.host, model)            # two copies would not fit
        tried = measure(model, ctx, say, stopped)
        if not tried:
            return None
        wanted, real = setups.sizes(model)
        best = setups.pick(tried, wanted)
        gain = setups.total(tried[0], wanted) / setups.total(best, wanted)
        rate = lambda s, i: round(1 / s["cost"][i]) if s["cost"][i] else 0
        found = {"model": model, "fingerprint": now, "setups": tried, "options": best["options"], "env": best["env"], "real": real, "gain": round(gain, 2),
                 "read": rate(best, 1), "write": rate(best, 2), "before": {"read": rate(tried[0], 1), "write": rate(tried[0], 2)},
                 "why": (f"With {best['name']}, {'your' if real else 'typical'} requests take {100 - 100 / gain:.0f}% less time." if best is not tried[0]
                         else "Ollama's own settings are already the best for it on this PC.")}
        _save(model, found)
        return found
    except (OSError, ValueError, KeyError) as e:
        log.warning("could not compare setups for %s: %s", model, e)
        return None
    finally:
        _busy.release()


def _save(model: str, found: dict | None) -> None:
    data = load()
    data.pop(_name(model), None)
    if found:
        data[_name(model)] = found
    PATH.parent.mkdir(parents=True, exist_ok=True)
    PATH.write_text(json.dumps(data, indent=1), encoding="utf-8")
    for key in [k for k in _chosen if k[0] == _name(model)]:
        del _chosen[key]


def forget(model: str) -> bool:
    if _name(model) not in load():
        return False
    _save(model, None)
    return True


def _post(path: str, body: dict) -> dict:
    req = urllib.request.Request(f"{LLM.host.rstrip('/')}{path}", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read() or b"{}")


def _trial(model: str, ctx: int, extra: dict) -> tuple[float, float]:
    """Tokens a second read and written. The text differs each time, so nothing is answered from the last one."""
    text = " ".join(f"Ship {random.randint(1, 99999)} left pier {i % 40} with tea." for i in range(max(60, min(300, ctx // 40))))
    got = _post("/api/chat", {"model": model, "stream": False, "think": False, "messages": [{"role": "user", "content": text + "\nDescribe the harbour in 100 words."}],
                              "options": {"num_ctx": ctx, "num_predict": 96, "temperature": 0, **extra}})
    if not got.get("prompt_eval_duration") or not got.get("eval_duration"):
        raise ValueError("Ollama gave no timing")
    return got["prompt_eval_count"] / got["prompt_eval_duration"] * 1e9, got["eval_count"] / got["eval_duration"] * 1e9


def _placement(model: str) -> dict[str, float]:
    from openpronto.models.fit import _placement as at

    return at(model)


def tune(model: str, ctx: int, say: Callable[[str], None] = lambda _t: None, stopped: Callable[[], bool] = lambda: False,
         again: bool = False, trial: Callable = _trial, placement: Callable = _placement, mark: Callable[[str], dict] | None = None) -> dict[str, Any] | None:
    """Measure ``model`` and keep what wins. None when stopped, busy or it could not be measured."""
    from openpronto.models import fit

    if not _busy.acquire(blocking=False):
        return None
    try:
        mark = mark or fit.fingerprint
        now = mark(model)
        old = load().get(_name(model))
        if old and old.get("fingerprint") == now and not again:
            return old
        fit.fitter.pin(model, {})                   # measure without what was chosen before
        say(f"Measuring {model} as it is")
        base = trial(model, ctx, {})
        at = placement(model)
        found: dict[str, Any] = {"model": model, "fingerprint": now, "options": {}, "read": round(base[0]), "write": round(base[1], 1)}
        if not at.get("size") or at["gpu"] >= ON_CARD * at["size"] and not setups.cache_on() or at["gpu"] <= 0:
            found["why"] = "It fits on the graphics card." if at.get("gpu", 0) > 0 else "It runs without the graphics card."
        else:
            best = base[0]
            for batch in BATCHES:
                if stopped():
                    return None
                say(f"Trying a batch of {batch}")
                try:
                    trial(model, ctx, {"num_batch": batch})         # the first call loads the model again
                    read, write = trial(model, ctx, {"num_batch": batch})
                except (OSError, ValueError) as e:                  # too big for this PC
                    log.info("%s with a batch of %d: %s", model, batch, e)
                    break
                if read >= max(base[0] * GAIN, best * 1.1) and write >= base[1] * MAY_LOSE:
                    best = read
                    found.update(options={"num_batch": batch}, read=round(read), write=round(write, 1))
            found["before"] = {"read": round(base[0]), "write": round(base[1], 1)}
            found["why"] = f"It reads {found['read'] / base[0]:.1f} times faster." if found["options"] else "No other setting was clearly faster."
        _save(model, found)
        return found
    except (OSError, ValueError, KeyError) as e:
        log.warning("could not measure %s: %s", model, e)
        return None
    finally:
        fit.fitter.pin(model, None)
        _busy.release()
