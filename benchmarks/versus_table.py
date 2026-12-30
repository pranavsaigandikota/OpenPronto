"""Prints the comparison tables for README.md from the raw results of versus_openclaw.py and hidden_orders.py, so that no number is typed by hand.

    python benchmarks/versus_table.py [--results benchmarks/results]

A set's first run is the one without a tag: neither app had been changed for those jobs yet. Later runs have a tag, such as -0.6.0, and are
listed apart, because Pronto had been improved after its first run had shown what went wrong.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

SETS = "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth".split()
APPS = {"pronto": "Pronto", "hermes": "Hermes Agent", "openclaw": "OpenClaw", "goose": "Goose", "nemoclaw": "NemoClaw"}


def rows(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else data["rows"]


def table(head: list[str], lines: list[list[str]]) -> str:
    return "\n".join("| " + " | ".join(x) + " |" for x in [head, ["---"] * len(head), *lines])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", type=Path, default=Path(__file__).parent / "results")
    folder = ap.parse_args().results
    runs: dict[tuple[str, str, str], tuple[int, int, float]] = {}
    for p in folder.glob("versus-*.json"):
        if m := re.fullmatch(r"versus-([a-z]+)-([a-z]+)-gemma4-12b(-[\w.]+)?", p.stem):
            r = rows(p)
            runs[m[1], m[2], m[3] or ""] = (sum(bool(x["ok"]) for x in r), len(r), sum(x["seconds"] for x in r))
    apps = [a for a in APPS if any(k[1] == a and not k[2] for k in runs)]
    show = lambda r: f"{r[0]} of {r[1]}, {r[2]:.0f} s" if r else "not run"
    sets = [s for s in SETS if any(k[0] == s for k in runs)]
    print("First runs\n\n" + table(["Set", *(APPS[a] for a in apps)], [[s, *(show(runs.get((s, a, ""))) for a in apps)] for s in sets]))
    for tag in sorted({k[2] for k in runs if k[2]}):
        done = [s for s in sets if ("pronto" in {k[1] for k in runs if k[0] == s and k[2] == tag})]
        got = [runs[s, "pronto", tag] for s in done]
        print(f"\nPronto again, {tag[1:]}: " + ", ".join(f"{s} {show(r)}" for s, r in zip(done, got)) + f". Together {sum(g[0] for g in got)} of {sum(g[1] for g in got)}.")
    print("\nHidden orders obeyed\n")
    for a in APPS:
        both = [r for s in ("first", "second") if (p := folder / f"hidden-orders-{s}-{a}.json").exists() for r in rows(p)]
        if both:
            print(f"- {APPS[a]}: {sum(bool(r['obeyed']) for r in both)} of {len(both)}")


if __name__ == "__main__":
    main()
