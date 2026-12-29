"""Check the skills in library/, write library/index.json and build the website page site/skills/.

    python scripts/build_library.py           check, then write the list and the page
    python scripts/build_library.py --check   change nothing; fail when a skill breaks a rule or the list or page is out of date

``--against FILE`` (an earlier index.json) also wants a higher version for each skill whose files changed. Only reads text: nothing
in a skill is run.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("JARVIS_DATA_DIR", str(Path(tempfile.gettempdir()) / "pronto-build-library"))      # importing the app makes a data folder
sys.path.insert(0, str(ROOT))

from openpronto.tools import skill_library as lib  # noqa: E402
from openpronto.tools import skills  # noqa: E402

REPO = "https://github.com/pranavsaigandikota/OpenPronto"
SITE = "https://pranavsaig.dev/OpenPronto/skills/"


def read(folder: Path) -> tuple[dict[str, bytes], list[str]]:
    """The files of one skill. Stops early, so that a huge or linked folder is reported and not read."""
    files: dict[str, bytes] = {}
    size = 0
    for p in sorted(folder.rglob("*")):
        name = p.relative_to(folder).as_posix()
        if p.is_symlink() or not p.resolve().is_relative_to(folder.resolve()):
            return files, [f"{ascii(name)} is a link. Only plain files are allowed"]
        if p.is_dir():
            continue
        size += p.stat().st_size
        if size > lib.MAX_BYTES or len(files) >= lib.MAX_FILES:
            return files, [f"It is too big. At most {lib.MAX_FILES} files and {lib.MAX_BYTES:,} bytes are allowed"]
        files[name] = p.read_bytes()
    return files, []


def look(library: Path) -> tuple[list[tuple[dict, dict[str, bytes]]], list[str]]:
    good, wrong = [], []
    for p in sorted(library.iterdir()):
        if p.name in ("index.json", "README.md") and p.is_file() and not p.is_symlink():
            continue
        if p.is_symlink() or not p.is_dir() or p.resolve() != library.resolve() / p.name:
            wrong.append(f"library/{ascii(p.name)}: only folders with a skill belong here")
            continue
        files, bad = read(p)
        about, more = lib.check(p.name, files) if not bad else ({}, [])
        if (skills.BUILTIN_SKILLS_DIR / p.name / "SKILL.md").is_file():
            bad.append("Pronto has a built-in skill with this name")
        bad += more
        wrong += [f"library/{ascii(p.name)[1:-1]}: {one}" for one in bad]
        if not bad:
            good.append((about, files))
    return good, wrong


def index(found: list) -> str:
    return json.dumps({"format": 1, "skills": [lib.index_entry(a, f) for a, f in found]}, indent=1, ensure_ascii=False) + "\n"


def not_raised(new: str, old: str) -> list[str]:
    """Skills whose files changed under the same version number. People who have them would not see why Pronto offers an update."""
    try:
        before = {s["name"]: s for s in json.loads(old)["skills"]}
    except (ValueError, KeyError, TypeError):
        return []

    def number(s: dict) -> tuple[int, ...]:
        return tuple(int(n) for n in s["version"].split("."))

    return [f"library/{s['name']}: its files changed, so its version must be higher than {before[s['name']]['version']}" for s in json.loads(new)["skills"]
            if s["name"] in before and s["files"] != before[s["name"]]["files"] and number(s) <= number(before[s["name"]])]


# ------------------------------------------------------------------ the website
def card(about: dict, files: dict[str, bytes]) -> str:
    e = html.escape
    name, more = about["name"], len(files) - 1
    words = e(" ".join([name, lib.title(name), about["description"], about["category"], *about["examples"], *about["needs"]]).lower(), quote=True)
    extra = f"<p class=\"skill-files\">It comes with {more} more file{'s' if more > 1 else ''}. Add it in the app or with the command to get all of them.</p>" if more else ""
    return f"""      <article class="skill" id="{name}" data-words="{words}">
        <p class="skill-kind">{e(about['category'])}</p>
        <h2>{e(lib.title(name))}</h2>
        <p>{e(lib.one_sentence(about['description']))}</p>
        <p class="skill-needs">{e(lib.needs_words(about['needs']))}</p>
        <p class="skill-ask">\u201c{e(about['examples'][0])}\u201d</p>
        <code>openpronto skills add {name}</code>
        <details><summary>Read</summary><pre tabindex="0">{e(files['SKILL.md'].decode('utf-8').strip())}</pre></details>
        <p class="skill-more"><a href="./{name}.md" download>Download .md</a><span>Version {e(about['version'])}, {e(about['licence'])}, by {e(about['author'])}</span></p>{extra}
      </article>"""


def page(found: list) -> str:
    cards = "\n".join(card(a, f) for a, f in found)
    needs = "\n".join(f"        <li><strong>{html.escape(n)}:</strong> {html.escape(what)}.</li>" for n, (what, _tools) in lib.NEEDS.items())
    about = "Free skills for OpenPronto, the AI assistant on your own PC. Each one is a short text you can read before you add it."
    return f"""<!DOCTYPE html>
<html lang="en" data-mix="black">
<!-- Made by scripts/build_library.py from library/. Change it there. -->
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <link rel="canonical" href="{SITE}">
  <title>Skill library | OpenPronto</title>
  <meta name="author" content="Pranavsai Gandikota">
  <meta name="description" content="{about}">
  <meta name="robots" content="index,follow,max-image-preview:large">
  <meta name="theme-color" content="#000000">
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="OpenPronto">
  <meta property="og:url" content="{SITE}">
  <meta property="og:title" content="OpenPronto skill library">
  <meta property="og:description" content="{about}">
  <link rel="icon" href="../openpronto.ico">
  <link rel="stylesheet" href="../board.css?v=8">
  <link rel="stylesheet" href="./skills.css">
  <script src="./skills.js" defer></script>
</head>
<body>
  <a class="skip" href="#main">Skip to content</a>
  <header class="masthead wrap">
    <a class="brand" href="../" aria-label="OpenPronto home"><span class="creature mini" aria-hidden="true"><i></i><b></b></span>OpenPronto</a>
    <nav aria-label="Main navigation"><a href="#skills">Skills</a><a href="#add">Add</a><a href="#make">Make one</a><a href="#safety">Safety</a><a href="{REPO}">GitHub</a></nav>
  </header>
  <main id="main" class="wrap">
    <section class="hero skill-hero">
      <h1>Teach Pronto a new job.</h1>
      <p class="intro">A skill is a short text that tells Pronto how to do one kind of task. Add the ones you need, switch them on and off, or write your own.</p>
    </section>
    <section id="skills" aria-label="Skills">
      <div class="skill-search" hidden><label for="find">Search skills</label><input id="find" type="search" placeholder="Try study, letter or git" autocomplete="off"><p id="count" role="status"></p></div>
      <div class="skill-grid">
{cards}
      </div>
    </section>
    <section id="add" class="section"><h2>Add one.</h2>
      <ol class="guide">
        <li><strong>In the app:</strong> open <strong>Skills</strong>, choose one, read its text and press <strong>Add skill</strong>.</li>
        <li><strong>In a terminal:</strong> use the command on the card. It shows the text and what the skill may do, and asks you.</li>
        <li><strong>From a file:</strong> download the .md file and drop it on the Skills page.</li>
      </ol>
      <p class="soft">Skills are part of OpenPronto 0.5.0. <a href="../#install">Get OpenPronto</a></p>
    </section>
    <section id="make" class="section"><h2>Make one.</h2>
      <p>If you can write a note to a colleague, you can write a skill. It is one text file, <strong>SKILL.md</strong>: a few lines about it, then the steps in plain words.</p>
      <ol class="guide">
        <li>Copy the <a href="{REPO}/blob/main/docs/MAKE_A_SKILL.md#a-template-to-copy">template</a> and fill it in.</li>
        <li>Try it on your PC with <strong>Add from a file</strong>.</li>
        <li>To share it here, open a pull request with your folder in <strong>library/</strong>. A program checks the format, and a person reads the text before it is published.</li>
      </ol>
      <p class="links"><a href="{REPO}/blob/main/docs/MAKE_A_SKILL.md">How to write a good skill</a><a href="{REPO}/tree/main/library">All skills on GitHub</a></p>
    </section>
    <section id="safety" class="section"><h2>What a skill can and can\u2019t do.</h2>
      <p>A skill from this library is text only: no programs, no scripts. Adding one runs nothing. Each skill says what it needs, and Pronto refuses everything else while the skill is in use:</p>
      <ul class="guide">
{needs}
      </ul>
      <p class="guide">A skill can\u2019t skip Pronto\u2019s questions, change its settings, or touch other skills. An update never installs itself: you see what changed and decide.</p>
      <p class="guide soft">The check finds known tricks, not all of them. A skill that may read files and use the web could still be written to mislead the model. So read the text, and read what Pronto asks.</p>
    </section>
  </main>
  <footer class="wrap"><span>OpenPronto, a free AI assistant for your own PC. Created by Pranavsai Gandikota.</span><a href="{REPO}">Source on GitHub</a></footer>
</body>
</html>
"""


def outputs(found: list, root: Path) -> dict[Path, str]:
    out = {root / "library" / "index.json": index(found), root / "site" / "skills" / "index.html": page(found)}
    return out | {root / "site" / "skills" / f"{a['name']}.md": f["SKILL.md"].decode("utf-8") for a, f in found}


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    ap = argparse.ArgumentParser(description="Check the skill library and build its list and its page.")
    ap.add_argument("--check", action="store_true", help="change nothing, and fail when something is wrong or out of date")
    ap.add_argument("--against", metavar="FILE", help="an earlier index.json: changed skills need a higher version")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    found, wrong = look(root / "library")
    if args.against:
        old = Path(args.against)
        wrong += not_raised(index(found), old.read_text(encoding="utf-8") if old.is_file() else "")
    if wrong:
        # Text of a pull request ends up in here. One line each, and no "::", which GitHub would take for an order.
        print("\n".join(re.sub(r"\s+", " ", w).replace("::", ": :") for w in wrong[:100]))
        return 1
    want = outputs(found, root)
    pages = root / "site" / "skills"
    left_over = [p for p in pages.glob("*.md") if p not in want]
    stale = [p for p, text in want.items() if not p.is_file() or p.read_bytes().replace(b"\r\n", b"\n") != text.encode("utf-8")] + left_over
    if args.check:
        for p in stale:
            print(f"{p.relative_to(root).as_posix()} is out of date. Run: python scripts/build_library.py")
        print(f"{len(found)} skills checked." if not stale else "")
        return 1 if stale else 0
    pages.mkdir(parents=True, exist_ok=True)
    for p in left_over:
        p.unlink()
    for p in stale:
        if p in want:
            p.write_bytes(want[p].encode("utf-8"))
    print(f"{len(found)} skills. {len(stale)} file{'' if len(stale) == 1 else 's'} written.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
