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

from openpronto.tools import mcp_catalog  # noqa: E402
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
def row(kind: str, name: str, line: str, status: str, more: str, words: str = "", sid: str = "") -> str:
    """One line of the catalogue, which opens. ``more`` is finished HTML; everything else is plain text."""
    e = html.escape
    search = e(" ".join([kind, name, line, words, STATUS[status][0]]).lower(), quote=True)
    return f"""        <details class="item" id="{e(sid or name.lower().replace(' ', '-'), quote=True)}" data-kind="{e(kind.lower(), quote=True)}" data-words="{search}">
          <summary><span class="item-name">{e(name)}</span><span class="item-line">{e(line)}</span><span class="item-kind">{e(kind)}</span><span class="item-status {status}">{e(STATUS[status][0])}</span></summary>
          <div class="item-more">{more}</div>
        </details>"""


# The word on each line, and what it means. Say "tried" only for what somebody really used.
STATUS = {
    "tried": ("Tried", "used for real, with a local model"),
    "answers": ("Answers", "Pronto connected and got a real answer; no job was run through it yet"),
    "ready": ("Not tried", "Pronto finds its sign-in page, or knows how to start it, but nobody has used it with an account yet"),
}
# Everything in the app's own list of connections that is not here is "ready".
CONNECTIONS = {"gmail": "tried", "context7": "answers", "microsoft_learn": "answers", "deepwiki": "answers", "hugging_face": "answers"}
MODELS = (
    ("Gemma 4 12B", "Our pick for a 16 GB graphics card, and for coding.", "gemma4:12b", "It passed 35 of 36 of our small coding jobs."),
    ("Qwen3-VL 8B", "Sees pictures and your screen. For about 10 GB of graphics memory and up.", "qwen3-vl:8b-instruct", "It passed 30 of 30 runs of the ten everyday jobs we tuned on, but 6 of 10 unseen ones."),
    ("Qwen3 4B", "The best small model we tried for file jobs.", "qwen3:4b", "It thinks before it answers, so it is slower."),
    ("Qwen2.5 3B", "Fast, for chat and simple file jobs.", "qwen2.5:3b", "Its licence allows research and private use only."),
    ("Qwen2.5 0.5B", "Runs on almost any PC. Only good for chat.", "qwen2.5:0.5b", "It failed most of our file jobs. Setup installs it so that Pronto can talk from the start."),
)
APPS = (
    ("Ollama", "Runs the models on your PC. Setup installs it.", "tried", "<p>Any model from Ollama can be tried in Pronto. How well it does jobs differs a lot.</p>"),
    ("FilmasticAI", "Makes short films from an idea, on your own graphics card.", "tried",
     "<p>Pronto can check FilmasticAI, start a film and tell you when it is done. This part was tested against a copy that only pretends to render; a whole film was not made through Pronto yet. "
     "<a href=\"https://github.com/pranavsaigandikota/FilmasticAI\">FilmasticAI</a></p>"),
    ("Telegram", "Write to Pronto from your phone.", "ready", "<p>You make your own bot in Telegram and give Pronto its token. Only your own chat may talk to it.</p>"),
    ("Your phone\u2019s browser", "The phone page, over your private Tailscale network.", "ready", "<p>See <a href=\"../#phone\">how to connect</a>.</p>"),
    ("Folders of notes", "Any folder with text or Markdown files, such as an Obsidian vault.", "tried", "<p>Add the folder under <strong>Tools &amp; MCP \u2192 Your library</strong>, then ask what your notes say. Pronto names the file it used.</p>"),
    ("ClawHub", "Search the skills other people published on clawhub.ai.", "answers",
     "<p>Open <strong>Skills \u2192 Online</strong>, or use the command. You read the whole text first and tick what the skill may do. Scripts are left out, and skills that ClawHub's own scan "
     "doesn\u2019t call clean are refused. Many were written for OpenClaw and work only partly here.</p>\n          <code>openpronto skills search --online meeting notes</code>"),
    ("Git projects", "Reads what changed in a project and explains it.", "tried", "<p>Ask \u201cwhat did I change since yesterday?\u201d with the project\u2019s folder. The Coder works in any project folder.</p>"),
)


def card(about: dict, files: dict[str, bytes]) -> str:
    e = html.escape
    name, extra = about["name"], len(files) - 1
    words = " ".join([name, about["category"], *about["examples"], *about["needs"]])
    note = f"<p>It comes with {extra} more file{'s' if extra > 1 else ''}. Add it in the app or with the command to get all of them.</p>" if extra else ""
    more = f"""<p>{e(lib.needs_words(about['needs']))} Try: \u201c{e(about['examples'][0])}\u201d</p>
          <code>openpronto skills add {e(name)}</code>{note}
          <pre tabindex="0">{e(files['SKILL.md'].decode('utf-8').strip())}</pre>
          <p class="skill-more"><a href="./{e(name, quote=True)}.md" download>Download .md</a><span>Version {e(about['version'])}, {e(about['licence'])}, by {e(about['author'])}</span></p>"""
    return row("Skill", lib.title(name), lib.one_sentence(about["description"]), "ready" if name in NOT_TRIED else "tried", more, words, name)


NOT_TRIED = {"make-a-film"}       # skills nobody has run from start to end


def connection(srv) -> str:
    e = html.escape
    how = {"sign_in": f"Press <strong>Connect</strong>. {e(srv.name)}\u2019s own sign-in page opens, and Pronto never sees your password.",
           "client_file": "Google wants you to register your own copy of Pronto once. It is free, and one file works for Gmail, Calendar and Drive.",
           "token": "You paste an access token from the service.", "address_token": "You give its address in your home and an access token.",
           "folder": "You choose the folder it may use."}.get(srv.ask, "No account needed." if srv.url else "It is a small program that Pronto starts on your PC.")
    more = f"<p>{how} Pronto asks before it changes anything there.</p>"
    if srv.setup_url and srv.ask != "client_file":
        more += f"<p><a href=\"{e(srv.setup_url, quote=True)}\">Set-up guide</a></p>"
    return row("Connection", srv.name, srv.blurb, CONNECTIONS.get(srv.id, "ready"), more, f"{srv.group} mcp", f"connect-{srv.id}")


def rows(found: list) -> list[str]:
    skills_ = [card(a, f) for a, f in found]
    links = [connection(s) for s in sorted(mcp_catalog.CATALOG, key=lambda s: (mcp_catalog.GROUPS.index(s.group), s.name.lower()))]
    apps = [row("App", name, line, status, more) for name, line, status, more in APPS]
    models = [row("Model", name, line, "tried", f"<p>{html.escape(note)}</p>\n          <code>ollama pull {html.escape(tag)}</code>", tag, f"model-{tag.replace(':', '-').replace('.', '-')}") for name, line, tag, note in MODELS]
    return [*skills_, *apps, *links, *models]


def page(found: list) -> str:
    lines = rows(found)
    cards = "\n".join(lines)
    meaning = "\n".join(f"        <li><strong>{word}:</strong> {what}.</li>" for word, what in STATUS.values())
    needs = "\n".join(f"        <li><strong>{html.escape(n)}:</strong> {html.escape(what)}.</li>" for n, (what, _tools) in lib.NEEDS.items())
    about = "Everything OpenPronto works with: skills, connections to services, apps on your PC and local models. Each one says whether we have really tried it."
    return f"""<!DOCTYPE html>
<html lang="en" data-mix="black">
<!-- Made by scripts/build_library.py from library/. Change it there. -->
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <link rel="canonical" href="{SITE}">
  <title>What it works with | OpenPronto</title>
  <meta name="author" content="Pranavsai Gandikota">
  <meta name="description" content="{about}">
  <meta name="robots" content="index,follow,max-image-preview:large">
  <meta name="theme-color" content="#000000">
  <meta property="og:type" content="website">
  <meta property="og:site_name" content="OpenPronto">
  <meta property="og:url" content="{SITE}">
  <meta property="og:title" content="What OpenPronto works with">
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
    <nav aria-label="Main navigation"><a href="#skills">Catalog</a><a href="#add">Add a skill</a><a href="#make">Make one</a><a href="#safety">Safety</a><a href="../blog/">Blog</a><a href="{REPO}">GitHub</a></nav>
  </header>
  <main id="main" class="wrap">
    <section class="hero skill-hero">
      <h1>What Pronto works with.</h1>
      <p class="intro">Skills teach it a kind of job. Connections let it into the services you use. Open a line to see how to add it, and whether we have really tried it.</p>
    </section>
    <section id="skills" aria-label="Catalog">
      <div class="skill-search" hidden><label for="find">Search</label><input id="find" type="search" placeholder="Try calendar, invoice or photos" autocomplete="off">
        <div class="kinds" role="group" aria-label="Show">
          <button type="button" data-show="" aria-pressed="true">All</button><button type="button" data-show="skill" aria-pressed="false">Skills</button><button type="button" data-show="connection" aria-pressed="false">Connections</button><button type="button" data-show="app" aria-pressed="false">Apps</button><button type="button" data-show="model" aria-pressed="false">Models</button>
        </div>
        <p id="count" role="status"></p></div>
      <div class="items">
{cards}
      </div>
      <ul class="guide meaning">
{meaning}
      </ul>
      <p class="guide soft">Something missing? Pronto also takes any other MCP server: open <strong>Tools &amp; MCP</strong> and paste its address or its command.</p>
    </section>
    <section id="add" class="section"><h2>Add a skill.</h2>
      <ol class="guide">
        <li><strong>In the app:</strong> open <strong>Skills</strong>, choose one, read its text and press <strong>Add skill</strong>.</li>
        <li><strong>In a terminal:</strong> use the command in its line. It shows the text and what the skill may do, and asks you.</li>
        <li><strong>From a file:</strong> download the .md file and drop it on the Skills page.</li>
      </ol>
      <p class="soft">Skills are part of OpenPronto 0.5.0. <a href="../#install">Get OpenPronto</a></p>
    </section>
    <section id="make" class="section"><h2>Make a skill.</h2>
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
  <footer class="wrap"><span>OpenPronto, a AI assistant that checks its own work. Created by Pranavsai Gandikota.</span><a href="{REPO}">Source on GitHub</a></footer>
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
