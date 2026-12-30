"""What to tell somebody who waits: what is slow right now, and why.

Nothing is said for the first seconds. After that the reason comes from what Ollama reports about the model, not from a guess.
"""
from __future__ import annotations

from typing import Any

QUIET = 8.0             # seconds without a new word or step before anything is said
LONG = 45.0             # from here on, also what the user can do about it


def look(model: str) -> dict[str, Any]:
    """The size of ``model``, whether it is in memory, and how much of the graphics card it could have. Empty when Ollama doesn't answer."""
    from openpronto.config import LLM
    from openpronto.models import auto_runtime, hw_setup

    try:
        base = LLM.host.rstrip("/")
        size = next((float(m.get("size") or 0) for m in auto_runtime._http_json(f"{base}/api/tags", timeout=3).get("models") or []
                     if auto_runtime._same_model(str(m.get("name") or ""), model)), 0.0) / 1e9
        there = next((m for m in auto_runtime.loaded_models_sync(LLM.host) if auto_runtime._same_model(str(m.get("name") or ""), model)), None)
        return {"size": size, "loaded": there is not None, "on_card": float((there or {}).get("size_vram") or 0) / 1e9, "card": hw_setup.detect_specs().vram_gb}
    except Exception:
        return {}


def words(waited: float, model: str, seen: dict[str, Any], started: bool) -> str:
    """One or two plain sentences, or "" while it is too early. ``started``: a step or some words are already on the screen."""
    if waited < QUIET:
        return ""
    size, card = seen.get("size") or 0, seen.get("card") or 0
    if seen and not seen["loaded"] and size:
        why = f"Loading {model} into memory first ({size:.0f} GB). The next answer starts sooner."
    elif seen.get("loaded") and seen["on_card"] < 0.1:
        why = f"{model} is running on the processor, which is slower than a graphics card."
    elif size and card and size > card:
        why = f"{model} ({size:.0f} GB) is bigger than your graphics memory ({card:.0f} GB), so it takes longer."
    else:
        why = "This step takes a little longer." if started else "Reading everything your request needs."
    tip = " You can press Stop, or pick a smaller model in Settings." if waited >= LONG and (size and card and size > card or seen.get("loaded") and seen["on_card"] < 0.1) else ""
    return f"{why} {waited:.0f} seconds so far.{tip}"
