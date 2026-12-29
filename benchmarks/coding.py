"""Measure how many small coding jobs the Coder finishes with a model, and how often it says "passes" when it is wrong.

    python benchmarks/coding.py gemma4:12b
    python benchmarks/coding.py qwen3-vl:8b-instruct --group held --repeat 3 --out results.json

Every task gets an empty folder of its own under the temporary folder. The Coder works there as it does in the app, but
nobody is there to approve anything, so a command that would leave the sandbox is refused. Then a check that the model
never saw runs in the sandbox. Start Ollama and pull the model first.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
_TMP = tempfile.TemporaryDirectory(prefix="pronto-coding-", ignore_cleanup_errors=True)
WORK = Path(_TMP.name).resolve()
os.environ["JARVIS_DATA_DIR"] = str(WORK / "data")
(WORK / "data").mkdir()

from openpronto.chat import activity  # noqa: E402
from openpronto.coder import coder  # noqa: E402
from openpronto.coder import sandbox  # noqa: E402
from coding_tasks import TASKS, Task  # noqa: E402


def gpu_temperature() -> int:
    """Degrees Celsius of an NVIDIA card, or 0 when that can't be read."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5).stdout
        return int(float(out.split()[0]))
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return 0


def passes(task: Task, root: Path, answer: str) -> tuple[bool, str]:
    """Whether the work is right, and what the check said if it is not."""
    if task.check.startswith("ANSWER:"):
        changed = [name for name, text in task.files.items() if (root / name).read_text(encoding="utf-8") != text]
        missing = [word for word in task.check[7:].split("|") if word not in answer]
        return not changed and not missing, f"changed {changed}, not named {missing}" if changed or missing else ""
    check = root / ("hidden_check.py" if task.language == "python" else "hidden_check.js")
    check.write_text(task.check, encoding="utf-8")
    try:
        got = sandbox.run_copy(root, task.language, [check.name], coder.SKIP, seconds=40)
    finally:
        check.unlink()
    return got["exit"] == 0, "" if got["exit"] == 0 else got["output"][-300:]


def run(name: str, task: Task, model: str, ctx: int, limit: float, hottest: int, log: Path | None = None) -> dict:
    """One job from an empty folder to the hidden check."""
    root = WORK / "project"
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir()
    for file, text in task.files.items():
        path = root / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    while gpu_temperature() > hottest - 7:
        time.sleep(5)
    turn, began, looked, refused = activity.Turn("Coder", task.request, model), time.time(), 0.0, []

    def stopped() -> bool:
        nonlocal looked
        if time.time() - looked > 3:
            looked = time.time()
            if gpu_temperature() > hottest:
                return True
        return time.time() - began > limit

    def no(question: str) -> bool:
        refused.append(question)
        return False

    try:
        answer, report = coder.run(task.request, root, model, ctx, no, stopped, lambda _state: None, turn)
    except RuntimeError as e:                   # the model or Ollama gave up
        answer, report = f"stopped: {e}", {}
    seconds = time.time() - began
    ok, why = passes(task, root, answer)
    if log:
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(f"{answer}\n\n" + "\n".join(f"[{s['kind']}{'' if s['ok'] else ' failed'}] {s['text']}\n{s['detail']}\n" for s in turn.steps), encoding="utf-8")
    return {"task": name, "group": task.group, "ok": ok, "seconds": round(seconds), "fixes": report.get("fixes"), "said_it_passes": report.get("passed") is True,
            "tokens_per_second": round(turn.speed), "refused_commands": len(refused), "why": why}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("model")
    ap.add_argument("--ctx", type=int, default=12288)
    ap.add_argument("--group", choices=("all", "practice", "held"), default="all")
    ap.add_argument("--task", action="append", help="only this task; can be given more than once")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--limit", type=float, default=300, help="seconds for one task")
    ap.add_argument("--hottest", type=int, default=75, help="stop a job when the graphics card gets hotter than this (Celsius)")
    ap.add_argument("--out", type=Path, help="write the results to this JSON file")
    ap.add_argument("--logs", type=Path, help="write every step of every job into this folder")
    args = ap.parse_args()
    chosen = {n: t for n, t in TASKS.items() if (args.group == "all" or t.group.startswith(args.group)) and (not args.task or n in args.task)}
    results = []
    for n in range(1, args.repeat + 1):
        for name, task in chosen.items():
            results.append(run(name, task, args.model, args.ctx, args.limit, args.hottest, args.logs and args.logs / f"{name}-{n}.txt"))
            print(json.dumps(results[-1]), flush=True)
            if args.out:
                args.out.write_text(json.dumps({"model": args.model, "ctx": args.ctx, "results": results}, indent=1), encoding="utf-8")
    for group in dict.fromkeys(r["group"] for r in results):
        mine = [r for r in results if r["group"] == group]
        times = sorted(r["seconds"] for r in mine)
        print(f"{args.model}, {group}: {sum(r['ok'] for r in mine)} of {len(mine)} right, {sum(r['said_it_passes'] and not r['ok'] for r in mine)} said to pass but wrong, "
              f"median {times[len(times) // 2]} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
