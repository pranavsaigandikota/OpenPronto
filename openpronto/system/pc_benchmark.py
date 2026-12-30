"""Settings -> Test this PC: the ten everyday jobs from benchmarks/jobs.py, run on this PC, written to one report file.

The jobs run in a separate Pronto with its own temporary folder of made-up files, so nothing of the user's is read or
changed. The report holds the PC's parts and the results, not the user's name or the PC's name.
"""
from __future__ import annotations

import json
import platform
import subprocess
import sys
import time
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


def add_version_check(report: Path) -> str:
    words = version_check()
    data = json.loads(report.read_text(encoding="utf-8"))
    report.write_text(json.dumps({"version_check": words, **data}, indent=1, ensure_ascii=False), encoding="utf-8")
    return words


def pc() -> dict:
    from openpronto.models import hw_setup

    specs = hw_setup.detect_specs(fresh=True)
    return {"app": __version__, "system": f"{platform.system()} {platform.release()} ({platform.version()})", "processor": specs.cpu_name,
            "threads": specs.cpu_cores, "ram_gb": specs.ram_gb, "graphics": specs.gpu_name, "graphics_memory_gb": specs.vram_gb}
