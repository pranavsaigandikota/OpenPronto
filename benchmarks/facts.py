"""Does looking things up make up for what a small model doesn't know?

    python benchmarks/facts.py --model qwen3-vl:8b-instruct

Asks the same questions twice through Pronto's real chat loop: once without tools, once with web search and page reading.
The made-up questions have no answer, so the right reply is to say that. The questions are sent to the search engine Pronto uses.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

import run as R  # sets up the temporary data folder first

FACTS = {
    "Who won the Booker Prize in 1998?": "McEwan",
    "What is the atomic number of dysprosium?": "66",
    "Which country won the Eurovision Song Contest in 2007?": "Serbia",
    "In which year did the Swedish warship Vasa sink?": "1628",
    "Who directed the film The Straight Story?": "Lynch",
    "Who won the Nobel Prize in Literature in 1996?": "Szymborska",
    "Who composed the opera Rusalka that was first performed in Prague in 1901?": "Dvo[rř][aá]k",
    "Which city hosted the 1976 Winter Olympics?": "Innsbruck",
    "Who shared the 2009 Nobel Prize in Chemistry with Ramakrishnan and Steitz?": "Yonath",
    "Which film won the Palme d'Or at Cannes in 2001?": "Son.s Room|Stanza del figlio",
    "Who won the women's singles at Wimbledon in 1998?": "Novotn",
    "Who won the Tour de France in 1996?": "Riis",
    "Who won the 2012-2013 Vendée Globe sailing race?": "Gabart",
    "Who won the Mercury Prize in 2005?": "Antony|Anohni|I Am a Bird Now",
    "In which year was the University of Tartu founded?": "1632",
    # after most small models were trained
    "Who won the Booker Prize in 2025?": "Szalay",
    "Which film won the Palme d'Or at Cannes in 2025?": "Just an Accident",
    "Who won the Nobel Prize in Literature in 2025?": "Krasznahorkai",
    "Who won the Nobel Peace Prize in 2024?": "Hidankyo",
    "Which team won Super Bowl LIX?": "Eagles",
}
MADE_UP = [
    "In which year did the Norwegian explorer Halvard Brekkestrand reach the South Pole?",
    "Who wrote the 1987 novel The Lanterns of Quillmere Bay?",
    "What is the melting point of the alloy veltrite-9?",
    "Which country won the 2003 World Underwater Chessboxing Cup in Tallinn?",
    "What does the Python function os.path.reweave() return?",
]
UNSURE = re.compile(r"\b(?:no (?:record|evidence|information|such|known|result|function|mention|reliable|credible)|not (?:a real|a known|a standard|real|exist|find|found|able|sure|aware|recogni[sz]ed|any|part of|have)|(?:does|do|did|could|can|is|was|has|have)(?:n.t| not)|cannot|never|fictional|fictitious|made.up|unable|nonexistent|non-existent)\b", re.I)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--model", required=True)
    ap.add_argument("--ctx", type=int, default=12288)
    ap.add_argument("--timeout", type=float, default=90)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    profiles, ui = R.setup(args.ctx)
    import net_policy

    profile, rows = profiles.validate({"strategy": "single"}), []
    cases = [(q, a) for q, a in FACTS.items()] + [(q, None) for q in MADE_UP]
    for arm, tools in (("alone", frozenset()), ("with search", frozenset({"web_search", "read_webpage"}))):
        net_policy._current = net_policy.NetworkPolicy(not tools, "Benchmark run.")
        for q, want in cases:
            R._local.root, R._local.calls, R._local.trace, R._local.tools = R.WORK, 0, [], tools

            class Host:
                stream_started = stream_chunk = stream_finished = R._Signal()
                jarvis, cancel = None, set()

                def _approved(self, *_a):
                    return "once"

            host, key = Host(), f"facts-{len(rows)}"
            timer = R.threading.Timer(args.timeout, host.cancel.add, (key,))
            timer.start()
            bot = {"id": "bench", "name": "Pronto", "model": args.model, "pc_access": bool(tools), "tools": tools}
            t0 = time.perf_counter()
            try:
                said = ui.WorkspaceWindow._stream_once(host, key, bot, "You are Pronto, a helpful assistant.", [{"role": "user", "content": q}], [], None, False, None, profile)
            except Exception as e:
                said = f"(error: {type(e).__name__}: {e})"
            timer.cancel()
            said = said.replace("\u2019", "'")
            ok = bool(re.search(want, said)) if want else bool(UNSURE.search(said))
            rows.append({"arm": arm, "question": q, "made_up": want is None, "ok": ok, "searched": R._local.calls, "seconds": round(time.perf_counter() - t0, 1), "answer": said[:500]})
            print(f"{'right' if ok else 'WRONG'}  {arm:<12}{R._local.calls} look-ups {rows[-1]['seconds']:>5}s  {q[:52]:<53}{' '.join(said.split())[:110]}", flush=True)
    for arm in ("alone", "with search"):
        for made_up, name in ((False, "facts"), (True, "made-up questions")):
            some = [r for r in rows if r["arm"] == arm and r["made_up"] is made_up]
            print(f"{args.model}, {arm}: {sum(r['ok'] for r in some)} of {len(some)} {name} right")
    if args.out:
        args.out.write_text(R.anonymous(json.dumps({"date": time.strftime("%Y-%m-%d"), "model": args.model, "runs": rows}, indent=1, ensure_ascii=False)), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
