"""Processor or graphics card: one rule for everything that asks a model.

"auto" leaves the choice to Ollama and ``fit``. "cpu" keeps all AI work off the graphics card, for PCs without a usable one and
for people who need theirs for a game or for video work. Every request to Ollama goes through ``final`` as its last step, so a
default, a measured setup, a retry or a caller's own option can't put it back on the card.
"""
from __future__ import annotations

import os
import re
import time
from typing import Any

WARM = "5m"                 # how long a model stays in memory after use: loading it again takes longer than most answers
CHECK_AGAIN_S = 30.0
_checked: dict[str, float] = {}


class NotEnoughMemory(OSError):
    """The model can't run on the processor right now. The text says what would."""


def cpu_only() -> bool:
    chosen = os.environ.get("PRONTO_COMPUTE", "").strip().lower()
    if chosen in ("cpu", "auto"):
        return chosen == "cpu"
    from openpronto.core import settings

    return settings.compute == "cpu"


def final(body: dict[str, Any]) -> dict[str, Any]:
    """``body`` as it is sent to Ollama. The same object while the graphics card may be used."""
    if not cpu_only():
        return body
    asks = body.get("prompt") or body.get("messages") or body.get("input")
    if body.get("keep_alive") == 0 and not asks:
        return body                                     # only takes the model out of memory
    model = str(body.get("model") or "")
    check_room(model)
    given = {k: v for k, v in (body.get("options") or {}).items() if k not in ("main_gpu", "low_vram", "num_gpu")}
    return {**body, "options": {**threads(model), **given, "num_gpu": 0}, "keep_alive": WARM if body.get("keep_alive") in (None, -1, "-1") else body["keep_alive"]}


def threads(model: str) -> dict[str, int]:
    """The number of processor threads that was fastest for ``model`` in ``openpronto models tune``, or nothing."""
    from openpronto.models import tune

    return tune.cpu_options(model)


def _size_gb(row: dict) -> float:
    return float(row.get("size") or 0) / 2**30


def check_room(model: str) -> None:
    """Raises when ``model`` needs more memory than is free. A model that is loaded already has its place."""
    from openpronto.config import LLM
    from openpronto.models import auto_runtime

    if time.monotonic() - _checked.get(model, -1e9) < CHECK_AGAIN_S:
        return
    try:
        there = auto_runtime._http_json(f"{LLM.host.rstrip('/')}/api/tags", timeout=5).get("models") or []
        loaded = auto_runtime.loaded_models_sync(LLM.host)
    except (OSError, ValueError):
        return                                          # Ollama says what is wrong when the request arrives
    size = next((_size_gb(m) for m in there if auto_runtime._same_model(str(m.get("name") or ""), model)), 0.0)
    free = auto_runtime.detect_free_ram_gb()
    if size and free and needs(size) > free and not any(auto_runtime._same_model(str(m.get("name") or ""), model) for m in loaded):
        fits = [(m["name"], _size_gb(m)) for m in there if needs(_size_gb(m)) <= free and not re.search(r"embed|bge-|minilm", str(m.get("name")), re.I) and _size_gb(m) > 0.1]
        best = max(fits, key=lambda f: f[1])[0] if fits else ""
        raise NotEnoughMemory(f"{model} needs about {needs(size):.0f} GB of memory without the graphics card, and {free:.0f} GB is free. "
                              + (f"{best} is installed and would fit. Choose it in Settings, or close some programs." if best else "Close some programs, or install a smaller model in Settings."))
    _checked[model] = time.monotonic()


def needs(size_gb: float) -> float:
    """Memory for a model of this size on the disk, with its working space."""
    return size_gb * 1.15 + 0.5


def where(model: str) -> str:
    """What the model really runs on now, as Ollama reports it, in a few words."""
    from openpronto.config import LLM
    from openpronto.models import auto_runtime

    for m in auto_runtime.loaded_models_sync(LLM.host):
        if auto_runtime._same_model(str(m.get("name") or ""), model):
            size, card = float(m.get("size") or 0), float(m.get("size_vram") or 0)
            if card <= 0:
                return "Processor"
            return "Graphics card" if card >= 0.98 * size else f"Graphics card and processor ({card / size:.0%} on the card)"
    return "Not loaded yet"


def needs_card(what: str) -> None:
    """For work that has no version for the processor."""
    if cpu_only():
        raise ValueError(f"{what} needs the graphics card, and Pronto is set to use the processor only. Change it under Settings, Performance.")
