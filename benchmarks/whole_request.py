"""Which engine setting finishes a whole request first? Reading and writing pull in different directions, so both are timed together.

    python benchmarks/whole_request.py --model qwen3.6:35b-a3b --batch 2048 --out whole.json

Four setups of the same model: as it is, with a larger batch, with graphics memory as a cache for experts, and with both. Each runs in an Ollama of
its own on another port, with the other settings of this PC, so the user's Ollama is not restarted. Every prompt is new. The time is the one on the
clock from sending the request to the last word. The order of the setups turns round each time, and a card above 72 degrees gets a rest.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import statistics
import subprocess
import time
import urllib.request
from pathlib import Path

PORT = 11555
CELLS = [(512, 64), (512, 512), (2048, 64), (2048, 512), (2048, 1536), (8192, 64), (8192, 512)]     # tokens read, tokens written


def post(path: str, body: dict | None = None) -> dict:
    request = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", json.dumps(body).encode() if body else None, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=600) as r:
        return json.load(r)


def degrees() -> int:
    out = subprocess.run(["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader"], capture_output=True, text=True).stdout.strip()
    return int(float(out.splitlines()[0])) if out else 0


def ask(model: str, options: dict, tokens: int, words: int) -> dict:
    # About 14 tokens a sentence. The numbers come first, so that no two prompts share a beginning.
    text = " ".join(f"Ship {random.randint(1, 99999)} left pier {i % 40} with tea." for i in range(max(4, (tokens - 60) // 14)))
    start = time.perf_counter()
    got = post("/api/chat", {"model": model, "stream": False, "think": False, "options": {"temperature": 0.7, "seed": random.randint(1, 10**9), "num_predict": words, **options},
                             "messages": [{"role": "user", "content": text + "\nWrite a long novel about this harbour, chapter by chapter, at least 5,000 words. Start at once."}]})
    return {"seconds": round(time.perf_counter() - start, 2), "read": got["prompt_eval_count"], "written": got["eval_count"],
            "read_s": round(got["prompt_eval_count"] / got["prompt_eval_duration"] * 1e9), "write_s": round(got["eval_count"] / got["eval_duration"] * 1e9, 1), "load": round(got.get("load_duration", 0) / 1e9, 1)}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", required=True)
    p.add_argument("--ctx", type=int, default=32768)
    p.add_argument("--batch", type=int, default=2048)
    p.add_argument("--rounds", type=int, default=2)
    p.add_argument("--setups", nargs="+", help="only these, such as --setups batch 'cache and batch'")
    p.add_argument("--short", action="store_true", help="two request sizes and not seven")
    p.add_argument("--quick", action="store_true", help="one short request per setup, to see that it works")
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    env = {k: v for k, v in os.environ.items() if k not in ("OLLAMA_HOST", "LLAMA_ARG_MOE_CACHE_FIT")}
    cache = {"LLAMA_ARG_MOE_CACHE_FIT": "1"}
    setups = [("plain", {}, {}), ("batch", {}, {"num_batch": a.batch}), ("cache", cache, {}), ("cache and batch", cache, {"num_batch": a.batch})]
    setups = [s for s in setups if not a.setups or s[0] in a.setups]
    cells = CELLS[:1] if a.quick else [(2048, 512), (8192, 64)] if a.short else CELLS
    rows, starts = [], []
    for n in range(1 if a.quick else a.rounds):
        for name, more, options in setups[::-1] if n % 2 else setups:
            options = {"num_ctx": a.ctx, **options}
            began = time.perf_counter()
            server = subprocess.Popen(["ollama", "serve"], env={**env, **more, "OLLAMA_HOST": f"127.0.0.1:{PORT}"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                for _ in range(120):
                    try:
                        post("/api/version")
                        break
                    except OSError:
                        time.sleep(0.25)
                ask(a.model, options, 100, 4)
                ready = round(time.perf_counter() - began, 1)
                ask(a.model, options, 1024, 128)            # an expert cache starts empty
                at = post("/api/ps")["models"][0]
                starts.append({"setup": name, "round": n, "ready_after": ready, "size_gb": round(at["size"] / 1e9, 1), "on_card_gb": round(at["size_vram"] / 1e9, 1)})
                print(starts[-1], flush=True)
                for r, w in random.sample(cells, len(cells)):
                    while degrees() > 72:
                        time.sleep(5)
                    rows.append({"setup": name, "round": n, "want": [r, w], **ask(a.model, options, r, w), "degrees": degrees()})
                    print(rows[-1], flush=True)
            finally:
                try:
                    post("/api/generate", {"model": a.model, "keep_alive": 0})      # out of memory before the server stops
                    time.sleep(3)
                except OSError:
                    pass
                server.terminate()
                server.wait(30)
    mid = {f"{r} read, {w} written": {s[0]: round(statistics.median(x["seconds"] for x in rows if x["setup"] == s[0] and x["want"] == [r, w]), 2) for s in setups} for r, w in cells}
    print(json.dumps(mid, indent=1))
    print("answers cut short by the model:", sum(x["written"] < x["want"][1] for x in rows), "| hottest:", max(x["degrees"] for x in rows))
    if a.out:
        a.out.write_text(json.dumps({"model": a.model, "window": a.ctx, "batch": a.batch, "median_seconds": mid, "starts": starts, "runs": rows}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
