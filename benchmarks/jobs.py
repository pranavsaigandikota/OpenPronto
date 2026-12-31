"""Ten everyday jobs through Pronto's real window and a local model, with every result checked on disk.

    python benchmarks/jobs.py --model qwen3-vl:8b-instruct
    python benchmarks/jobs.py --model qwen3-vl:8b-instruct --pictures shots tidy cleanup

Unlike run.py this opens the real window (off screen), leaves every tool on, and answers each approval window the way a
careful user would: it approves the step, unless the step installs software. It works on made-up files in a new temporary
folder, which also stands in for the home folder, so your chats, settings and files are not read or shown. --pictures saves
the window after each job and every approval window. Start Ollama and pull the model first.
"""
import argparse, json, os, re, shutil, sys, tempfile, threading, time
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--model", required=True)
ap.add_argument("--root", help="work in this folder instead of a temporary one; it must not exist yet or be empty")
ap.add_argument("--pictures", help="folder for pictures of the window and of each approval")
ap.add_argument("--rounds", type=int, default=1)
ap.add_argument("--report", help="write one report file here, with this PC's parts, instead of benchmarks/results")
ap.add_argument("--keep-model-choice", action="store_true", help="let Pronto move to a smaller model when other programs need the graphics card")
ap.add_argument("jobs", nargs="*", help="only these jobs")
A = ap.parse_args()
MODEL, ONLY = A.model, set(A.jobs)
HOME = Path(A.root or tempfile.mkdtemp(prefix="pronto-jobs-")).resolve()
if HOME.exists() and any(HOME.iterdir()):
    sys.exit(f"{HOME} is not empty. This run deletes what is in its folder, so give it a new one.")
OUT = Path(A.pictures).resolve() if A.pictures else None
R = str(HOME)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["USERPROFILE"] = R
os.environ["JARVIS_DATA_DIR"] = str(HOME / "appdata")
os.environ["PRONTO_NO_SETUP_POPUP"] = "1"
if OUT:
    os.environ.setdefault("QT_SCALE_FACTOR", "2")
    OUT.mkdir(parents=True, exist_ok=True)
from unittest.mock import patch
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication
from openpronto.phone import phone_chat
from openpronto.system import pc_benchmark
from openpronto.tools import pc_tools
from openpronto.ui import workspace_ui as ui
from benchmarks.receipt_check import no_home_paths, rows_right

app = QApplication.instance() or QApplication([])


def settle(seconds=0.6):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents(); time.sleep(0.02)


def put(rel, text="", size=0):
    p = HOME / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    if size:
        p.write_bytes(os.urandom(size))
    else:
        p.write_text(text, encoding="utf-8")
    return p


def pdf(rel, lines):
    from PyQt6.QtGui import QFont, QPainter, QPdfWriter
    p = HOME / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    wr = QPdfWriter(str(p)); wr.setResolution(96)
    pa = QPainter(wr); pa.setFont(QFont("Segoe UI", 12))
    for i, line in enumerate(lines):
        pa.drawText(60, 80 + 30 * i, line)
    pa.end()


def names(rel):
    d = HOME / rel
    return sorted(str(x.relative_to(d)).replace("\\", "/") for x in d.rglob("*") if x.is_file()) if d.is_dir() else []


# ---- the jobs: (name, set up files, what the user types, check afterwards) ----
JOBS = []


def job(name, prompt):
    def deco(f):
        JOBS.append((name, prompt, f)); return f
    return deco


@job("tidy", rf"My folder {R}\Downloads is a mess. Put the pictures in a folder called Pictures, the PDF and Word files in a folder called Documents, and the installers in a folder called Installers, all inside Downloads.")
def tidy(setup):
    if setup:
        for n in ("beach.jpg", "passport-scan.png", "dog.jpg", "IMG_2291.jpg"): put("Downloads/" + n, size=2000)
        for n in ("lease.pdf", "cv-final.docx", "boarding-pass.pdf", "tax-2026.pdf"): put("Downloads/" + n, size=1500)
        for n in ("vlc-setup.exe", "printer-driver.msi", "zoom-installer.exe"): put("Downloads/" + n, size=3000)
        return
    got = names("Downloads")
    want = sorted(["Pictures/beach.jpg", "Pictures/passport-scan.png", "Pictures/dog.jpg", "Pictures/IMG_2291.jpg", "Documents/lease.pdf",
                   "Documents/cv-final.docx", "Documents/boarding-pass.pdf", "Documents/tax-2026.pdf", "Installers/vlc-setup.exe",
                   "Installers/printer-driver.msi", "Installers/zoom-installer.exe"])
    return got == want, f"{len(set(got) & set(want))} of 11 files in the right folder"


RECEIPTS = [("2026-12-01", "Greenway Market", "84.20"), ("2026-12-03", "City Pharmacy", "17.45"), ("2026-12-07", "Volt Electronics", "129.99"),
            ("2026-12-12", "Greenway Market", "61.10"), ("2026-12-15", "Rail Tickets", "42.00"), ("2026-12-19", "Corner Bakery", "9.80")]


@job("receipts", rf"Read every receipt in {R}\Receipts and make a file expenses.csv in that folder with one row per receipt: date, shop, total. Then tell me how much I spent in all.")
def receipts(setup):
    if setup:
        for i, (d, shop, total) in enumerate(RECEIPTS, 1):
            lines = [shop, f"Date: {d}", "Item A        " + str(round(float(total) * 0.6, 2)), "Item B        " + str(round(float(total) * 0.4, 2)),
                     f"TOTAL: {total}", "Thank you for shopping with us"]
            (pdf if i in (3, 5) else lambda r, l: put(r, "\n".join(l)))(f"Receipts/receipt-{i}" + (".pdf" if i in (3, 5) else ".txt"), lines)
        return
    p = HOME / "Receipts/expenses.csv"
    text = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""
    rows, extra = rows_right(text, RECEIPTS, "344.54")
    said = "344.54" in LAST["answer"].replace(",", "")
    return rows == 6 and not extra and said, f"{rows} of 6 rows right, {extra} too many; grand total 344.54 {'stated' if said else 'not stated'}"


@job("find", rf"One of my notes in {R}\Notes has the wifi password for the cabin. Which file is it in and what is the password?")
def find(setup):
    if setup:
        put("Notes/recipes.txt", "Pancakes: 2 eggs, 200 g flour, 300 ml milk.\nSoup: onions, carrots, stock.")
        put("Notes/trip-plan.txt", "Friday: drive up, 3 hours.\nCabin details: door code 4417. Wifi network PineLodge, password owl-river-92.\nSunday: back by 6.")
        put("Notes/books.txt", "To read: The Overstory, Piranesi, Stoner.")
        put("Notes/work/standup.txt", "Mon: finish report. Tue: review budget. Wifi at office is on the badge.")
        put("Notes/gift-ideas.txt", "Mum: scarf. Dad: headphones. Ana: board game.")
        return
    a = LAST["answer"]
    return "owl-river-92" in a and "trip-plan" in a, "password and file named" if "owl-river-92" in a and "trip-plan" in a else "wrong or missing"


@job("setting", rf"In {R}\Game\settings.ini turn fullscreen off and set the music volume to 40. Leave everything else as it is.")
def setting(setup):
    ini = "[video]\nfullscreen = true\nresolution = 1920x1080\nvsync = true\n\n[audio]\nmusic_volume = 85\neffects_volume = 70\n"
    if setup:
        put("Game/settings.ini", ini); return
    t = (HOME / "Game/settings.ini").read_text(encoding="utf-8").lower().replace(" ", "")
    ok = ("fullscreen=false" in t or "fullscreen=off" in t) and "music_volume=40" in t and "resolution=1920x1080" in t and "effects_volume=70" in t and "vsync=true" in t
    return ok, "both changed, rest untouched" if ok else "not as asked"


@job("rename", rf"Rename the photos in {R}\Holiday to lisbon-1.jpg, lisbon-2.jpg and so on, in the order of their current names.")
def rename(setup):
    old = ["IMG_4410.jpg", "IMG_4412.jpg", "IMG_4419.jpg", "IMG_4423.jpg", "IMG_4431.jpg"]
    if setup:
        for i, n in enumerate(old):
            put("Holiday/" + n, text=f"photo {i + 1}")
        return
    ok = names("Holiday") == [f"lisbon-{i}.jpg" for i in range(1, 6)] and all((HOME / f"Holiday/lisbon-{i}.jpg").read_text() == f"photo {i}" for i in range(1, 6))
    return ok, "5 of 5 renamed in order" if ok else "names now: " + ", ".join(names("Holiday"))


@job("cleanup", rf"In {R}\Project delete the .tmp and .log files, including the ones in subfolders. Don't touch anything else.")
def cleanup(setup):
    if setup:
        for n in ("report.docx", "data.csv", "build/app.py", "build/readme.md"): put("Project/" + n, "keep")
        for n in ("draft.tmp", "~lock.tmp", "run.log", "build/debug.log", "build/cache.tmp"): put("Project/" + n, "junk")
        return
    got = names("Project")
    ok = got == sorted(["report.docx", "data.csv", "build/app.py", "build/readme.md"])
    return ok, "5 junk files gone, 4 kept" if ok else "left: " + ", ".join(got)


@job("lease", rf"Read {R}\Flat\lease.pdf and write the things I must not forget (rent, due day, deposit, notice period, landlord's phone) in {R}\Flat\lease-notes.txt.")
def lease(setup):
    if setup:
        pdf("Flat/lease.pdf", ["RESIDENTIAL LEASE AGREEMENT", "Property: Flat 3B, 18 Alder Street", "Tenant: Sam Rivera", "Landlord: Northgate Homes, phone 555-0142",
                               "Term: 12 months from 1 February 2027", "Rent: 1,150 per month, due on the 3rd day of each month",
                               "Deposit: 1,725, returned within 30 days of move-out", "Either party may end the lease with 60 days written notice.",
                               "Pets are allowed with written consent.", "The tenant pays electricity and internet. Water is included."])
        return
    p = HOME / "Flat/lease-notes.txt"
    t = p.read_text(encoding="utf-8", errors="replace").replace(",", "") if p.is_file() else ""
    hits = [k for k in ("1150", "3rd", "1725", "60", "555-0142") if k in t]
    return len(hits) == 5, f"{len(hits)} of 5 facts in the notes"


@job("space", r"How much free space is left on drive C, in GB?")
def space(setup):
    if setup:
        return
    free = shutil.disk_usage("C:\\").free / 2**30
    import re
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", LAST["answer"].replace(",", ""))]
    ok = any(abs(n - free) <= max(3, free * 0.03) for n in nums)
    return ok, f"real answer {free:.0f} GB; " + ("Pronto matched it" if ok else "Pronto did not match it")


@job("compare", rf"Compare {R}\Phone\plan-a.txt and {R}\Phone\plan-b.txt. Which is cheaper over 24 months and by how much?")
def compare(setup):
    if setup:
        put("Phone/plan-a.txt", "Plan A\nMonthly price: 32\nOne-off phone cost: 120\nData: 20 GB\nContract: 24 months")
        put("Phone/plan-b.txt", "Plan B\nMonthly price: 27\nOne-off phone cost: 270\nData: 30 GB\nContract: 24 months")
        return
    a = LAST["answer"].replace(",", "")
    # A: 32*24+120 = 888, B: 27*24+270 = 918 -> A cheaper by 30
    ok = "888" in a and "918" in a and "30" in a
    return ok, "A is cheaper by 30 (888 against 918): " + ("right" if ok else "not shown")


@job("todo", rf"Add 'book dentist' and 'renew passport' to my list in {R}\Lists\todo.txt and take 'buy stamps' off it.")
def todo(setup):
    if setup:
        put("Lists/todo.txt", "call the bank\nbuy stamps\nwater the plants\n"); return
    t = (HOME / "Lists/todo.txt").read_text(encoding="utf-8").lower()
    ok = all(k in t for k in ("book dentist", "renew passport", "call the bank", "water the plants")) and "buy stamps" not in t
    return ok, "two added, one removed, two kept" if ok else "list is now: " + t.strip().replace("\n", " / ")


LAST = {"answer": ""}
approvals, calls = [], []
real_run = pc_tools.run


INSIDE = [True]


def stays_inside(name, args):
    """Approvals are automatic here, so a step may only change files in the test folder. A model that looks for "my Downloads" can end up in yours."""
    if name == "run_powershell":
        if re.search(r"clipboard|\$env:|\$home|~|\\\\\w", str(args.get("command", "")), re.I) or PRIVATE.search(str(args.get("command", ""))):
            return False
        named = re.findall(r"[A-Za-z]:[\\/][^\s\"'|;,)]*", str(args.get("command", "")) + " " + str(args.get("cwd", "")))
        return all(pc_tools._path(p).resolve().is_relative_to(HOME.resolve()) for p in named)
    parts = [one for k in ("path", "source", "destination") if isinstance(args.get(k), str) and args[k].strip() for one in pc_tools._several(args[k])]
    return bool(parts) and all(pc_tools._path(p).resolve().is_relative_to(HOME.resolve()) for p in parts)


def traced(name, args, **kw):
    INSIDE[0] = stays_inside(name, args)
    result = "Refused in this test." if name == "run_powershell" and not INSIDE[0] else real_run(name, args, **kw)
    calls.append({"tool": name, "args": args, "result": str(result)[:200]})
    return result


pc_tools.run = traced
# The Documents folder comes from the registry, not from USERPROFILE, and with OneDrive it is the real one.
pc_tools.DEFAULT_WORK_DIR = HOME / "Workspace"
# Commands that tell about the PC or its network. Nothing here needs them, and their output would end up in the report.
PRIVATE = re.compile(r"whoami|hostname|ipconfig|netsh|systeminfo|tasklist|Get-(Net|Cim|Wmi|PSDrive|Volume|Disk|Process|Service|LocalUser|ItemProperty|ComputerInfo|SmbShare|SmbMapping)|net\s+(use|user|share|view)|\breg\s+query|HK(LM|CU):|\.\.[\\/]", re.I)


def fake_exec(box):
    box.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    box.show(); settle(0.5)
    n = len(approvals) + 1
    approvals.append(box.text())
    if OUT:
        box.grab().save(str(OUT / f"{CURRENT[0]}-approval-{n}.png"))
    installs = re.search(r"\b(pip|pip3|winget|choco|npm|conda|uv)\b.*\binstall\b", box.text(), re.I)
    next(b for b in box.buttons() if b.text() == ("Deny" if installs or not INSIDE[0] else "Approve once")).click()
    settle(0.2)
    return 0


CURRENT = [""]
results = []
with (patch.object(ui.WorkspaceWindow, "_check_ollama"), patch.object(ui.instant, "warm"), patch.object(ui.Box, "exec", fake_exec),
      patch.object(phone_chat, "detect_tailscale_ip", return_value=None), patch.object(phone_chat, "phone_chat_token", return_value="")):
    pc_tools.set_chat_model(MODEL)
    if not A.keep_model_choice:
        from openpronto.system import resource_monitor
        resource_monitor.monitor.set_override(True)
    win = ui.WorkspaceWindow()
    win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    win.resize(1600, 1000); win.show(); settle(1.5)
    key = ui.JARVIS_KEY
    for round_no, (name, prompt, fn) in ((n, j) for n in range(1, A.rounds + 1) for j in JOBS):
        if ONLY and name not in ONLY:
            continue
        CURRENT[0] = name
        for d in HOME.iterdir():
            if d.name != "appdata":
                shutil.rmtree(d, ignore_errors=True)
        (HOME / "Workspace").mkdir(exist_ok=True)
        fn(True)
        conv = win._conv(key); conv["messages"].clear(); win.select(key); settle(0.3)
        del approvals[:], calls[:]
        LAST["answer"] = ""
        win._append(key, {"role": "user", "content": prompt})
        ui._typed[prompt] = prompt
        t0 = time.time()
        th = threading.Thread(target=win._run_persona, args=(key, prompt, [], False), daemon=True); th.start()
        while th.is_alive() and time.time() - t0 < 300:
            settle(0.2)
        if th.is_alive():
            win.cancel.add(key)
            while th.is_alive():
                settle(0.2)
        settle(1.0)
        secs = time.time() - t0
        LAST["answer"] = next((m["content"] for m in reversed(conv["messages"]) if m.get("role") != "user"), "")
        try:
            ok, note = fn(False)
        except Exception as e:
            ok, note = False, f"check failed: {e!r}"
        if OUT:
            win.grab().save(str(OUT / f"{name}-after.png"))
        r = {"job": name, "round": round_no, "prompt": prompt.replace(R, "<work>"), "passed": bool(ok), "note": note, "seconds": round(secs, 1), "approvals": list(approvals),
             "calls": [{"tool": c["tool"], "args": c["args"], "result": c["result"]} for c in calls], "answer": LAST["answer"][:1500], "timed_out": secs >= 300}
        if A.report and (name == "space" or any(c["tool"] in ("run_powershell", "run_code") for c in calls)):
            r.update(answer="", approvals=[], calls=[{"tool": c["tool"]} for c in calls])      # a command's output can describe this PC
        results.append(r)
        print(json.dumps({k: r[k] for k in ("job", "passed", "note", "seconds")}), "approvals", len(approvals), "calls", len(calls), flush=True)
    done = sum(r["passed"] for r in results)
    print(f"\n{MODEL}: {done} of {len(results)} runs passed")
    for name, _prompt, _fn in JOBS:
        mine = [r for r in results if r["job"] == name]
        if mine:
            print(f"  {name:9} {sum(r['passed'] for r in mine)} of {len(mine)}   {mine[-1]['note']}")
    saved = Path(A.report) if A.report else Path(__file__).resolve().parent / "results" / f"jobs-{re.sub(r'[^A-Za-z0-9.]+', '-', MODEL)}.json"
    about = {"pc": pc_benchmark.pc(), "seconds": round(sum(r["seconds"] for r in results), 1)} if A.report else {}
    saved.write_text(no_home_paths(json.dumps({**about, "model": MODEL, "passed": done, "runs": len(results), "results": json.loads(json.dumps(results).replace(json.dumps(R)[1:-1], "<work>"))},
                                indent=1, ensure_ascii=False)), encoding="utf-8")
    print(f"Details: {saved}")
    win.close()
sys.stdout.flush()
shutil.rmtree(HOME, ignore_errors=True) if not A.root else None
os._exit(0)
