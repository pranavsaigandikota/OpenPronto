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

log = logging.getLogger("jarvis.tune")

BATCHES = (1024, 2048, 4096)    # Ollama's own is 512
GAIN = 1.3                      # keep a setting only if it reads this much faster
MAY_LOSE = 0.85                 # and writes at least this share as fast
ON_CARD = 0.9                   # a model with this share on the card has nothing to gain
PATH = DATA_DIR / "tuned.json"
_busy = threading.Lock()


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
    return dict(found.get("options") or {}) if isinstance(found, dict) else {}


def forget(model: str) -> bool:
    data = load()
    if data.pop(_name(model), None) is None:
        return False
    PATH.write_text(json.dumps(data, indent=1), encoding="utf-8")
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
        if not at.get("size") or at["gpu"] >= ON_CARD * at["size"] or at["gpu"] <= 0:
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
        data = load()
        data[_name(model)] = found
        PATH.parent.mkdir(parents=True, exist_ok=True)
        PATH.write_text(json.dumps(data, indent=1), encoding="utf-8")
        return found
    except (OSError, ValueError, KeyError) as e:
        log.warning("could not measure %s: %s", model, e)
        return None
    finally:
        fit.fitter.pin(model, None)
        _busy.release()
