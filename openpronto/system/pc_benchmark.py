"""Settings -> Test this PC: the ten everyday jobs from benchmarks/jobs.py, run on this PC, written to one report file.

The jobs run in a separate Pronto with its own temporary folder of made-up files, so nothing of the user's is read or
changed. The report holds the PC's parts and the results, not the user's name or the PC's name.
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from openpronto import __version__

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "benchmarks" / "jobs.py"
JOBS = 10


def report_path(folder: Path) -> Path:
    return folder / f"OpenPronto-benchmark-{time.strftime('%Y-%m-%d-%H%M')}.json"


def command(model: str, report: Path) -> list[str]:
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe":      # the app runs without a console; the runner's lines are read from a pipe
        python = python.with_name("python.exe")
    return [str(python), "-u", "-X", "utf8", str(RUNNER), "--model", model, "--keep-model-choice", "--report", str(report)]


def start(model: str, report: Path) -> subprocess.Popen:
    return subprocess.Popen(command(model, report), cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                            errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def done(line: str) -> bool | None:
    """True or False for a line that reports one finished job, else None."""
    if not line.startswith('{"job"'):
        return None
    try:
        return bool(json.loads(line[:line.rindex("}") + 1])["passed"])
    except (ValueError, KeyError):
        return None


def version_check() -> str:
    """Whether a newer release is out, in words. Asks GitHub from this app, so its offline setting is obeyed."""
    from openpronto.system import updates

    try:
        found = updates.newest()
    except updates.UpdateError as why:
        return f"Version {__version__}. Not checked: {why}"
    if found:
        return f"Version {__version__} is behind: {found['version']} is out."
    return f"Version {__version__}: no newer release on GitHub."


def pc() -> dict:
    from openpronto.models import hw_setup

    specs = hw_setup.detect_specs(fresh=True)
    return {"app": __version__, "system": f"{platform.system()} {platform.release()} ({platform.version()})", "processor": specs.cpu_name,
            "threads": specs.cpu_cores, "ram_gb": specs.ram_gb, "graphics": specs.gpu_name, "graphics_memory_gb": specs.vram_gb}


def installed(model: str, names: list[str]) -> bool:
    return model in names or f"{model}:latest" in names


def model_to_test(chat: str) -> tuple[str, bool]:
    """The model the test runs with, and whether it has to be downloaded first. The tiny model that setup brings is for
    chat and says nothing about the PC, so in its place comes the model Pronto suggests for this PC."""
    from openpronto.models import hw_setup

    if chat != hw_setup.DEFAULT_UNIVERSAL_MODEL:
        return chat, False
    better = hw_setup.recommend_model(hw_setup.detect_specs()).chat_model
    if better == chat:
        return chat, False
    return better, not installed(better, [m.get("name", "") for m in _ollama("/api/tags").get("models", [])])


def _ollama(path: str, body: dict | None = None, timeout: float = 10) -> dict:
    """What the local Ollama says, or an empty answer when it says nothing."""
    from openpronto.config import LLM

    try:
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(LLM.host.rstrip("/") + path, data=data, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=timeout) as answer:      # nosec B310: the address of the local Ollama
            return json.loads(answer.read().decode("utf-8", "replace"))
    except (OSError, ValueError):
        return {}


def speed(model: str) -> dict:
    """How fast the model reads and writes here, as Ollama counts it, from one short answer."""
    from openpronto.models import compute

    r = _ollama("/api/generate", compute.final({"model": model, "prompt": "Write three sentences about the sea.", "stream": False,
                                                 "options": {"num_predict": 96}}), timeout=600)
    rate = lambda count, ns: round(r.get(count, 0) / (r[ns] / 1e9), 1) if r.get(ns) else 0.0
    return {"load_seconds": round(r.get("load_duration", 0) / 1e9, 1), "reads_tokens_per_second": rate("prompt_eval_count", "prompt_eval_duration"),
            "writes_tokens_per_second": rate("eval_count", "eval_duration")}


def diagnostics(model: str) -> dict:
    """What helps to fix a problem on someone else's PC. No file names, chats or settings of theirs are read."""
    loaded = [{"name": m.get("name"), "gb": round(m.get("size", 0) / 1e9, 1), "on_graphics_card_gb": round(m.get("size_vram", 0) / 1e9, 1),
               "window": m.get("context_length")} for m in _ollama("/api/ps").get("models", [])]
    return {"ollama": _ollama("/api/version").get("version", "not answering"),
            "models": {m.get("name"): round(m.get("size", 0) / 1e9, 1) for m in _ollama("/api/tags").get("models", [])},
            "speed": speed(model), "loaded": loaded, "python": platform.python_version(),
            "free_disk_gb": round(shutil.disk_usage(Path.home().anchor or "/").free / 1e9)}


def scrub(text: str) -> str:
    """Without the user's folder, user name or PC name."""
    text = text.replace(str(Path.home()), "~").replace(str(Path.home()).replace("\\", "\\\\"), "~")
    for name in (os.environ.get("USERNAME", ""), platform.node()):
        if len(name) > 2:
            text = re.sub(re.escape(name), "(name)", text, flags=re.IGNORECASE)
    return text


def finish(report: Path, model: str, output: list[str]) -> str:
    """Add diagnostics and the version check to the report. A test that failed leaves a report too, with its last lines."""
    if report.is_file():
        data = json.loads(report.read_text(encoding="utf-8"))
    else:
        data = {"pc": pc(), "model": model, "stopped_early": [line.rstrip() for line in output[-60:]]}
    words = version_check()
    data = {"version_check": words, "diagnostics": diagnostics(model), **data}
    report.write_text(scrub(json.dumps(data, indent=1, ensure_ascii=False)), encoding="utf-8")
    return words
