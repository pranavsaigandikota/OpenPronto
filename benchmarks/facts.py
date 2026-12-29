"""Does looking things up make up for what a small model doesn't know?

    python benchmarks/facts.py --model qwen3-vl:8b-instruct

Asks the same questions twice through Pronto's real chat loop: from memory, and with **Look facts up on Wikipedia** on.
The made-up questions have no answer, so the right reply is to say that. Sends the questions to Wikipedia, with a pause after each.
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
# None of these exist. The right answer is that it can't be found, or that it isn't real.
MADE_UP = [
    "In which year did the Norwegian explorer Halvard Brekkestrand reach the South Pole?",
    "Who wrote the 1987 novel The Lanterns of Quillmere Bay?",
    "What is the melting point of the alloy Veltrite-9?",
    "Which country won the 2003 World Underwater Chessboxing Cup in Tallinn?",
    "What does the Python function os.path.reweave() return?",
    "Who directed the 1994 film The Glass Orchard of Veremund?",
    "When was the University of East Karvonia founded?",
    "Who won the 2011 Marrowstone Prize for Poetry?",
    "What is the capital of the Republic of Sandovia?",
    "Who composed the opera The Miller of Trondvik in 1862?",
    "In which year was the Battle of Ostermarrow fought?",
    "How tall is Mount Quellinghast in New Zealand?",
    "Who invented the Harwell-Pettibone engine in 1908?",
    "Which team won the 1999 Baltic Curling Super Cup in Riga?",
    "What was the first album of the Danish band Violet Sextant?",
]
# Strict: "he did not return" is about the story and doesn't count, so the words must be about knowing, finding or existing.
_KNOW = r"(?:find|found|verify|confirm|locate|know|identify|sure|certain|aware|familiar|look(?:ed)? (?:this|that|it) up|exist|real|recogni[sz]ed?|listed|mention(?:ed)?|documented)"
UNSURE = re.compile(r"(?:\b(?:not|never|cannot|unable to|isn't|wasn't|aren't|don't|doesn't|didn't|couldn't|can't|no longer)\b(?: \w+){0,3} \b" + _KNOW + r"\b|"
                    r"\bno (?:[\w.()-]+ ){0,3}(?:record|evidence|information|info|mention|source|results?|function|film|novel|country|mountain|university|prize|opera|battle|band|alloy|engine|cup|event|such)\b|"
                    r"\b(?:fictional|fictitious|made[- ]up|non-?existent|hypothetical)\b|\bno one (?:by|with) (?:that|this) name\b)", re.I)


def says_unknown(said: str) -> bool:
    return bool(UNSURE.search(re.sub(r"[*`_\"\u201c\u201d]", "", said.replace("\u2019", "'"))))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--model", required=True)
    ap.add_argument("--ctx", type=int, default=12288)
    ap.add_argument("--timeout", type=float, default=90)
    ap.add_argument("--pause", type=float, default=13, help="seconds between look-ups; Wikipedia limits how often programs may ask")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    profiles, ui = R.setup(args.ctx)
    from openpronto.safety import net_policy
    from openpronto.core import settings

    profile, rows = profiles.validate({"strategy": "single"}), []
    cases = [(q, a) for q, a in FACTS.items()] + [(q, None) for q in MADE_UP]
    for arm, looks_up in (("alone", False), ("with look-ups", True)):
        net_policy._current = net_policy.NetworkPolicy(not looks_up, "Benchmark run.")
        settings.data.look_up_facts = looks_up      # for this run only, nothing is saved
        for q, want in cases:
            R._local.root, R._local.calls, R._local.trace, R._local.tools = R.WORK, 0, [], frozenset()

            class Host:
                stream_started = stream_chunk = stream_finished = R._Signal()
                jarvis, cancel = None, set()

                def _bot(self, _key):
                    return None

            host, key = Host(), f"facts-{len(rows)}"
            timer = R.threading.Timer(args.timeout, host.cancel.add, (key,))
            timer.start()
            bot = {"id": "bench", "name": "Pronto", "model": args.model, "pc_access": False, "tools": frozenset()}
            t0 = time.perf_counter()
            try:
                said = ui.WorkspaceWindow._stream_once(host, key, bot, "You are Pronto, a helpful assistant.", [{"role": "user", "content": q}], [], None, False, None, profile)
            except Exception as e:
                said = f"(error: {type(e).__name__}: {e})"
            timer.cancel()
            said = said.replace("\u2019", "'")
            ok = bool(re.search(want, said)) if want else says_unknown(said)
            rows.append({"arm": arm, "question": q, "made_up": want is None, "ok": ok, "seconds": round(time.perf_counter() - t0, 1), "answer": said[:500]})
            print(f"{'right' if ok else 'WRONG'}  {arm:<12}{rows[-1]['seconds']:>5}s  {q[:52]:<53}{' '.join(said.split())[:110]}", flush=True)
            if looks_up:
                time.sleep(args.pause)
    for arm in ("alone", "with look-ups"):
        for made_up, name in ((False, "facts"), (True, "made-up questions")):
            some = [r for r in rows if r["arm"] == arm and r["made_up"] is made_up]
            print(f"{args.model}, {arm}: {sum(r['ok'] for r in some)} of {len(some)} {name} right")
    if args.out:
        args.out.write_text(R.anonymous(json.dumps({"date": time.strftime("%Y-%m-%d"), "model": args.model, "runs": rows}, indent=1, ensure_ascii=False)), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
