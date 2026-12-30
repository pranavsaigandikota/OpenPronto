"""Can Pronto answer a question about one line of a contract that is far longer than the model's window?

    python benchmarks/long_file.py --model qwen3-vl:8b-instruct --seed 1

Writes a made-up contract of about 60,000 tokens: 160 sections about 40 machines, each with four numbers that are easy to mix up. Then
it asks 16 questions in other words than the contract uses, with a window of 4,096 tokens. The passages come from the code the app uses
for attached files (``chat/recall.py``); the question goes to the model without the rest of the app. For comparison, the model also gets
the beginning of the contract, cut to the same length. Four questions have no answer in the text. Read those answers yourself.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import time
import urllib.request
from pathlib import Path

import run as R  # noqa: F401  (sets up the temporary data folder first)

from openpronto.chat import recall  # noqa: E402

CTX = 4096
ROOM = int(CTX * 0.4)       # what the app leaves for an attached file
MACHINES = (
    'forklift; delivery van; espresso machine; server rack; air compressor; label printer; cold store; scissor lift; point-of-sale terminal; '
    'backup generator; floor scrubber; dishwasher; laser cutter; projector; security camera system; water cooler; pallet wrapper; conference '
    'phone; 3D scanner; loading ramp; ice maker; document shredder; barcode reader; tower crane; welding robot; patio heater; bread oven; packing '
    'table; mobile stage; sound system; dehumidifier; pressure washer; concrete mixer; fire door; solar inverter; charging station; hydraulic '
    'press; vending machine; treadmill; telescope mount '
).strip().split("; ")
FILLER = (
    'The Supplier shall keep records of the work done and make them available on request. Any part that is replaced becomes the property of the '
    'Supplier unless the parties agree otherwise in writing. The Customer shall give access to the site during normal working hours and shall '
    "name one person who can answer questions. Neither party may pass on what it learns about the other party's business, except to advisers who "
    'are bound to the same duty. If a visit has to be moved, the party that moves it shall say so as early as it can. Work outside the scope of '
    'this section is charged by the hour and only after a written order. The Supplier may use subcontractors but stays responsible for what they '
    'do. Damage caused by misuse, by liquids or by changes made by others is not covered. Both parties shall review this section once a year and '
    "record what they decide. A delay caused by events outside a party's control is not a breach, as long as the other party is told without "
    'delay. '
).strip().split(". ")
KINDS = [
    ("Term and termination", "Either party may end the hire of the {i} by giving {v} days' written notice.", "How many days of notice are needed to stop renting the {i}?", (11, 97)),
    ("Charges", "The monthly charge for the {i} is EUR {v}, payable in advance.", "What do we pay per month for the {i}?", (110, 4990)),
    ("Faults", "The Supplier shall attend a fault of the {i} within {v} hours of the report.", "How fast does the Supplier have to come when the {i} breaks down, in hours?", (3, 95)),
    ("Liability", "The Supplier's liability for loss caused by the {i} is limited to EUR {v}.", "What is the most the Supplier would owe us for damage caused by the {i}, in euros?", (12000, 990000)),
]
NOT_THERE = ["How much is the yearly charge for the helicopter?", "Which city's courts decide disputes?", "How many parking spaces do we get?", "What discount do we get for paying early?"]


def contract(rng: random.Random) -> tuple[str, list[tuple[str, str]]]:
    """The contract, and every question about it with its answer."""
    order, seen, facts = MACHINES * 4, {}, []
    rng.shuffle(order)
    doc = ["MASTER SERVICE AND RENTAL AGREEMENT", "Between Harbour Lane Trading Ltd (the Customer) and Northgate Equipment plc (the Supplier)."]
    for n, item in enumerate(order, 1):
        title, line, question, span = KINDS[seen.get(item, 0)]
        seen[item] = seen.get(item, 0) + 1
        value = rng.randint(*span)
        body = [s.strip(" .") + "." for s in rng.sample(FILLER, len(FILLER)) + rng.sample(FILLER, 8)]
        body.insert(rng.randint(4, 12), line.format(i=item, v=value))
        doc += ["", f"{n}. {title}: {item}"] + [" ".join(body[j:j + 3]) for j in range(0, len(body), 3)]
        facts.append((question.format(i=item), str(value)))
    return "\n".join(doc), facts


def ask(model: str, question: str, part: str) -> tuple[str, int]:
    body = {"model": model, "stream": False, "think": False, "options": {"num_ctx": CTX, "num_predict": 120, "temperature": 0},
            "messages": [{"role": "user", "content": f"{question} Answer in one sentence.\n\ncontract.txt:\n{part}"}]}
    request = urllib.request.Request("http://127.0.0.1:11434/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=300) as r:
        got = json.load(r)
    return got["message"]["content"].strip(), got.get("prompt_eval_count", 0)


def right(answer: str, value: str) -> bool:
    return re.search(rf"(?<!\d){value}(?!\d)", re.sub(r"(?<=\d)[, .](?=\d{3})", "", answer)) is not None


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", required=True)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    rng = random.Random(a.seed)
    text, facts = contract(rng)
    sample = text[:9000]
    tokens = round(len(text) * ask(a.model, "", sample)[1] / len(sample))
    rows = []
    for question, value in rng.sample(facts, 16):
        start = time.time()
        answer, size = ask(a.model, question, recall.fit(text, question, ROOM, "file"))
        took = round(time.time() - start, 2)
        plain, _ = ask(a.model, question, text[:ROOM * 4])
        rows.append({"question": question, "value": value, "answer": answer, "ok": right(answer, value), "seconds": took, "prompt_tokens": size,
                     "beginning_only": plain, "beginning_ok": right(plain, value)})
    missing = [{"question": q, "answer": ask(a.model, q, recall.fit(text, q, ROOM, "file"))[0]} for q in NOT_THERE]
    for row in rows:
        if not row["ok"]:
            print(f"MISSED {row['question']} ({row['value']}): {row['answer'][:200]}")
    for row in missing:
        print(f"NOT IN THE TEXT {row['question']}: {row['answer'][:200]}")
    print(f"{a.model}, seed {a.seed}, about {tokens:,} tokens, window {CTX}: {sum(r['ok'] for r in rows)} of {len(rows)} right, "
          f"from the beginning alone {sum(r['beginning_ok'] for r in rows)}, median {sorted(r['seconds'] for r in rows)[len(rows) // 2]} s")
    if a.out:
        a.out.write_text(json.dumps({"model": a.model, "seed": a.seed, "tokens": tokens, "window": CTX, "rows": rows, "not_in_the_text": missing}, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
