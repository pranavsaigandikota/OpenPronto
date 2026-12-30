"""How fast does a model run that is far bigger than the graphics card? Plain Ollama against what Pronto sets.

    python benchmarks/big_model.py --model qwen3-coder-next --batch 4096

Starts an Ollama of its own on another port, without any OLLAMA_ or LLAMA_ setting of this PC ("plain"), and then one with the settings
Pronto uses. Each measured prompt is new, so nothing comes from a cache, and the answer has the same length. The order is plain, Pronto,
plain, Pronto, so a warmer card favours neither.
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


def post(path: str, body: dict | None = None) -> dict:
    request = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", json.dumps(body).encode() if body else None, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=600) as r:
        return json.load(r)


def one(model: str, options: dict, sentences: int, words: int) -> dict:
    text = " ".join(f"Ship {random.randint(1, 99999)} left pier {i % 40} with tea." for i in range(sentences))
    start = time.time()
    got = post("/api/chat", {"model": model, "stream": False, "think": False, "messages": [{"role": "user", "content": text + "\nDescribe the harbour in 150 words."}],
                             "options": {"temperature": 0, "num_predict": words, **options}})
    return {"read": got["prompt_eval_count"] / got["prompt_eval_duration"] * 1e9, "write": got["eval_count"] / got["eval_duration"] * 1e9,
            "prompt": got["prompt_eval_count"], "seconds": time.time() - start}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", required=True)
    p.add_argument("--ctx", type=int, default=32768)
    p.add_argument("--batch", type=int, default=4096, help="what `openpronto models tune` found")
    p.add_argument("--sentences", type=int, default=1000, help="14 tokens each")
    p.add_argument("--rounds", type=int, default=2)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("OLLAMA_", "LLAMA_")) or k == "OLLAMA_MODELS"}
    ours = {"OLLAMA_FLASH_ATTENTION": "1", "OLLAMA_KV_CACHE_TYPE": "q8_0", "OLLAMA_NUM_PARALLEL": "1", "LLAMA_ARG_SPEC_TYPE": "ngram-mod"}
    rows = []
    for name, env, options in [("plain Ollama", {}, {}), ("Pronto", ours, {"num_batch": a.batch})] * a.rounds:
        server = subprocess.Popen(["ollama", "serve"], env={**clean, **env, "OLLAMA_HOST": f"127.0.0.1:{PORT}"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(60):
                try:
                    post("/api/version")
                    break
                except OSError:
                    time.sleep(0.5)
            one(a.model, {"num_ctx": a.ctx, **options}, 20, 4)              # loads the model
            got = one(a.model, {"num_ctx": a.ctx, **options}, a.sentences, 128)
            at = post("/api/ps")["models"][0]
            card = subprocess.run(["nvidia-smi", "--query-gpu=temperature.gpu,memory.used", "--format=csv,noheader"], capture_output=True, text=True).stdout.strip()
            rows.append({"setup": name, **{k: round(v, 1) for k, v in got.items()}, "size_gb": round(at["size"] / 1e9, 1), "on_card_gb": round(at["size_vram"] / 1e9, 1), "card": card})
            print(rows[-1], flush=True)
            post("/api/generate", {"model": a.model, "keep_alive": 0})     # unloads it before the server stops
            time.sleep(3)
        finally:
            server.terminate()
            server.wait(30)
    mid = {n: {k: round(statistics.mean(r[k] for r in rows if r["setup"] == n), 1) for k in ("read", "write", "seconds")} for n in ("plain Ollama", "Pronto")}
    print(json.dumps(mid))
    if a.out:
        a.out.write_text(json.dumps({"model": a.model, "window": a.ctx, "batch": a.batch, "mean": mid, "runs": rows}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
