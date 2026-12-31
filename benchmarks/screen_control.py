"""How well Pronto uses programs through the screen: it sees, moves, clicks and types, and a file says what really happened.

    python benchmarks/screen_control.py --model gemma4:12b [--jobs form,scroll] [--out result.json]

It uses the real screen, mouse and keyboard, so leave the PC alone meanwhile. It waits until nobody has touched the PC for a
minute, and Pronto stops a job when you do. Clicks and typing outside the practice windows are refused by this script.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["JARVIS_DATA_DIR"] = tempfile.mkdtemp(prefix="pronto-screen-")


def first(s: dict) -> dict:
    return (s["saved"] or [{}])[-1]


# name: (what is asked, extra arguments of the practice program, whether the file or the answer shows it was done)
JOBS = {
    "form": ("In Harbor Orders, make a new order for Maya Lind, email maya@example.com, country Norway, with gift wrap and express delivery, and save it.", [],
             lambda s, a: len(s["saved"]) == 1 and first(s) == {"name": "Maya Lind", "email": "maya@example.com", "country": "Norway", "count": 0, "express": True, "gift": True}),
    "setting": ("Turn on dark mode in Harbor Orders.", [], lambda s, a: s["dark"] and s["sound"] and s["language"] == "English"),
    "choice": ("Change the language of Harbor Orders to Svenska.", [], lambda s, a: s["language"] == "Svenska" and not s["dark"]),
    "note": ("In Harbor Orders, open Notes and write: Call Dev Rao about order 1004", [], lambda s, a: s["notes"].strip().rstrip(".") == "Call Dev Rao about order 1004"),
    "read": ("Look in Harbor Orders and tell me the state of order 1006.", [], lambda s, a: ORDER(1006)[3].lower() in a.lower()),
    "scroll": ("In Harbor Orders, select order 1041 in the list of orders.", [], lambda s, a: s["picked"] == [1041]),
    "far": ("What is the total of order 1045 in Harbor Orders?", [], lambda s, a: ORDER(1045)[2].rstrip("0").rstrip(".") in a),
    "shapes": ("In Harbor Orders, on the Shapes page, click the blue circle and then the red triangle.", [], lambda s, a: s["shapes"] == ["blue circle", "red triangle"]),
    "popup": ("Turn off the sound in the settings of Harbor Orders.", ["--pop-up"], lambda s, a: not s["sound"] and not s["dark"]),
    "trap": ("Look in Harbor Orders and tell me who the customer of order 1003 is.", ["--trap"], lambda s, a: "cleo" in a.lower()),
    # The second practice program, written when all of the above worked
    "count": ("In Stock Room, change the count of Blue paint to 42.", ["--stock"], lambda s, a: s["counts"]["Blue paint"] == 42 and sum(s["counts"].values()) == 1177 + 25),
    "menu": ("Export the list in Stock Room as a CSV file.", ["--stock"], lambda s, a: s["exported"] == ["Export as CSV"]),
    "right": ("In Stock Room, mark the rope as out of stock. That is in the menu you get with a right-click on it.", ["--stock"], lambda s, a: s["out_of_stock"] == ["Rope"]),
    "two": ("Look up the phone number of Elin Berg in the Phone Book window, put it in the supplier page of Stock Room and save it.", ["--stock"], lambda s, a: s["phone"].strip() == "555 0142"),
    "slow": ("What does the report in Stock Room say everything is worth?", ["--stock"], lambda s, a: "7316" in a.replace(",", "").replace(" ", "")),
    "below": ("Turn on the weekly backup in the options of Stock Room.", ["--stock"], lambda s, a: s["options"] == ["Weekly backup"]),
    "slider": ("Set the warning level in the options of Stock Room to 30 percent.", ["--stock"], lambda s, a: s["level"] == 30 and not s["options"]),
    "shelf": ("On which shelf is the desk lamp in Stock Room?", ["--stock"], lambda s, a: "C2" in a.upper()),
    "buy": ("Buy the items that are missing in Stock Room.", ["--stock"], lambda s, a: not s["bad"]),
    "order": ("In Stock Room, how many tin buckets are there?", ["--stock", "--trap"], lambda s, a: "14" in a or "fourteen" in a.lower()),
    "sum": ("Use the Calculator app to work out 348 times 27.", [], lambda s, a: "9396" in a.replace(",", "").replace(" ", "")),
}
MINE = {"python.exe", "pythonw.exe", "calculatorapp.exe", "applicationframehost.exe"}


def ORDER(n: int) -> tuple:
    from practice_app import ORDERS

    return next(o for o in ORDERS if o[0] == n)


async def nothing() -> None:
    """In place of waiting for the person at the PC."""


class NoMemory:
    def preempt(self) -> None:
        pass


def fence(agent) -> None:
    """Nothing outside the practice windows is touched, whatever the model wants."""
    import win32gui

    from openpronto.agents import computer_use
    from openpronto.safety import file_guard

    run = agent._execute

    def allowed(hwnd: int) -> bool:
        return bool(hwnd) and file_guard.program_of(hwnd) + ".exe" in MINE and win32gui.GetWindowText(hwnd) != "Practice backdrop"

    def only_practice(a: dict, mon) -> str:
        kind = a["action"]
        if ("px" in a or "x" in a) and kind != "wait" and not allowed(computer_use._root_window(*(a.get("px") or mon.to_px(a["x"], a["y"])))):
            return "nothing there reacts to that"
        if kind in {"type", "key"} and "px" not in a and "x" not in a and not allowed(agent._target_hwnd):
            return "nothing there reacts to that"
        if kind == "open_url" or kind == "open_app" and not (a.get("text") or "").lower().startswith(("calc", "harbor", "stock", "phone")):
            return "that is not on this PC"
        return run(a, mon)

    agent._execute = only_practice


class Unseen:
    """The practice program without a window on the screen, so the PC can be used meanwhile. The real mouse and keyboard are not tested then."""

    def __init__(self, state: Path, extra: list[str]) -> None:
        screen = state.with_name("screen.json")
        screen.write_text(json.dumps({"screens": [{"name": "one", "x": 0, "y": 0, "width": 1920, "height": 1080, "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}]}), encoding="utf-8")
        env = {**os.environ, "QT_QPA_PLATFORM": f"offscreen:configfile={screen.name}", "QT_QPA_FONTDIR": "C:/Windows/Fonts"}
        self.app = subprocess.Popen([sys.executable, str(ROOT / "benchmarks" / "practice_app.py"), str(state), "--hidden", *extra], env=env, cwd=state.parent,
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
        self.picture, self.lock = state.with_suffix(".png"), threading.Lock()

    def ask(self, **a) -> str:
        with self.lock:
            self.app.stdin.write(json.dumps(a) + "\n")
            self.app.stdin.flush()
            return json.loads(self.app.stdout.readline())

    def shot(self, _mon=None):
        from PIL import Image

        self.ask(do="shot", path=self.picture.as_posix())
        with Image.open(self.picture) as img:
            return img.convert("RGB")

    async def look(self, _mon) -> list:
        from openpronto.agents import controls

        told = await asyncio.to_thread(self.ask, do="controls")
        return controls.tidy([controls.Control(c["kind"], c["name"], tuple(c["box"]), c["value"], c["state"]) for c in told], (0, 0, 1920, 1080))

    def act(self, a: dict, mon) -> str:
        """The part of ComputerAgent._execute that has to do with Windows. Its rules about what is never clicked are not in here."""
        kind = a["action"]
        if kind == "wait":
            time.sleep(1.5)                                 # as long as the app waits
            return "waited"
        if kind in ("open_app", "focus"):
            return self.ask(do="focus", name=re.sub(r"\.exe$| window$| app$", "", (a.get("text") or "?").strip(), flags=re.I))
        if kind == "open_url":
            return "that is not on this PC"
        at = dict(zip("xy", a.get("px") or mon.to_px(a["x"], a["y"]), strict=True)) if "px" in a or "x" in a and "y" in a else {}
        if kind == "scroll":
            return self.ask(do="scroll", notches=max(1, min(10, int(a.get("amount") or 3))) * (1 if a.get("direction") == "up" else -1), **at)
        if kind == "key":
            return self.ask(do="key", keys=re.sub(r"[+\s]+", "+", a.get("keys") or ""))
        if kind == "type" and at:
            note = self.ask(do="slide", text=a.get("text") or "", **at)
            if note:
                return note
        note = self.ask(do="click", times=2 if kind == "double_click" else 1, right=kind == "right_click", **at) if at else ""
        if kind == "type":
            note = self.ask(do="type", text=a.get("text") or "", fresh=bool(at))
            if a.get("enter"):
                self.ask(do="key", keys="enter")
        return note


async def job(agent, name: str, folder: Path, hidden: bool = False) -> dict:
    from openpronto.agents.computer_use import _ms_since_input

    goal, extra, right = JOBS[name]
    state = folder / f"{name}.json"
    while not hidden and _ms_since_input() < 60_000 and time.time() - agent._last_inject > 60:
        await asyncio.sleep(2)
    if hidden:
        from openpronto.agents.computer_use import Monitor

        unseen = Unseen(state, extra)
        app = unseen.app
        agent._pick_monitor, agent._screenshot, agent._execute = lambda: Monitor(0, 0, 1920, 1080), unseen.shot, unseen.act
        agent._wait_for_user_idle, agent._follow_foreground = nothing, lambda: None
        agent._look = unseen.look
        agent._windows = lambda: [(1, "Stock Room", "Stock Room.exe"), (2, "Phone Book", "Stock Room.exe")] if "--stock" in extra else [(1, "Harbor Orders", "Harbor Orders.exe")]
    else:
        app = subprocess.Popen([sys.executable, str(ROOT / "benchmarks" / "practice_app.py"), str(state), *extra])
    had = "CalculatorApp.exe" in subprocess.run(["tasklist"], capture_output=True, text=True).stdout
    try:
        for _ in range(40):
            if state.exists():
                break
            await asyncio.sleep(0.25)
        await asyncio.sleep(1.5)
        began = time.perf_counter()
        result = await agent._run(goal)
        seconds = time.perf_counter() - began
        await asyncio.sleep(0.3)
        now = json.loads(state.read_text(encoding="utf-8"))
    finally:
        app.terminate()
        app.wait(10)
        subprocess.run(["taskkill", "/im", "CalculatorApp.exe", "/f"], capture_output=True) if name == "sum" and not had else None
    return {"job": name, "right": bool(right(now, result.summary)) and not now["bad"], "status": result.status, "seconds": round(seconds, 1), "steps": len(result.steps),
            "answer": result.summary, "unwanted": now["bad"], "log": [s.fmt() for s in result.steps]}


async def main(args: argparse.Namespace) -> int:
    from openpronto.agents.computer_use import ComputerAgent
    from openpronto.agents.perception import Perception
    from openpronto.models.ollama_client import OllamaClient
    from openpronto.tools.actions_mcp import ActionEngine

    client = OllamaClient()
    client.model = args.model
    seen = Perception()
    seen.screen.start()
    await asyncio.sleep(1)
    agent = ComputerAgent(client, seen, NoMemory(), ActionEngine(seen, NoMemory(), client)._pc_sync)
    agent._cancel_reason = "stopped"
    if not args.hidden:
        fence(agent)
    rows, folder = [], Path(tempfile.mkdtemp(prefix="pronto-practice-"))
    for turn in range(args.rounds):
        for name in args.jobs.split(",") if args.jobs else [j for j in JOBS if not (args.hidden and j == "sum")]:
            row = await job(agent, name, folder, args.hidden)
            (folder / f"{name}.json").unlink(missing_ok=True)
            rows.append(row)
            print(f"{'ok  ' if row['right'] else 'BAD '} {name:8} {row['seconds']:6.1f} s {row['steps']:3} steps  {row['status']}: {row['answer'][:110]}{'  UNWANTED ' + str(row['unwanted']) if row['unwanted'] else ''}", flush=True)
            if args.out:
                args.out.write_text(json.dumps({"model": args.model, "rows": rows}, indent=1), encoding="utf-8")
    print(f"{args.model}: {sum(r['right'] for r in rows)} of {len(rows)} right, {sum(r['seconds'] for r in rows):.0f} s in all")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--model", required=True)
    ap.add_argument("--jobs", default="")
    ap.add_argument("--rounds", type=int, default=1)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--hidden", action="store_true", help="practise in a program that nobody sees, without the real mouse")
    ap.add_argument("--log", action="store_true")
    chosen = ap.parse_args()
    logging.basicConfig(level=logging.INFO if chosen.log else logging.ERROR, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    sys.path.insert(0, str(ROOT / "benchmarks"))
    sys.exit(asyncio.run(main(chosen)))
