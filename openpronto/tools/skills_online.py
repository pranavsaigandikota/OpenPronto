"""Skills from ClawHub (clawhub.ai), a public website where anyone can publish one.

Nobody at Pronto reads these before you do, so they get less trust than the skill library:

1. ``look`` reads one skill into memory from one fixed address. It stops when ClawHub's own checks are not clean, when the zip plays tricks,
   or when the text has hidden characters or orders to get round the user.
2. Only text is kept. Scripts, programs and pictures are left out and named, so nothing that could run ever reaches the disk.
3. ``add`` writes what the user saw, with the abilities the user ticked, and none by default. While the skill is in use,
   ``skill_library.refusal`` holds it to them, as it does for a skill of the library.
4. Only the words of a search, and the name of a skill that is opened, are sent. Nothing here runs by itself.
"""
from __future__ import annotations

import io
import json
import logging
import re
import stat
import zipfile
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

from openpronto.safety import net_policy
from openpronto.tools import skill_library as lib
from openpronto.tools import skills

log = logging.getLogger("jarvis.skills_online")

SITE = "https://clawhub.ai/"
API = SITE + "api/v1/"
MAX_ANSWER, MAX_ZIP = 3_000_000, 5_000_000              # bytes of one answer, and of a packed skill
MAX_ENTRIES, MAX_FILES = 300, 25                        # files in the zip, and text files that are kept
MAX_FILE, MAX_TEXT = 200_000, 400_000                   # bytes of one kept file, and of all
SENDS = "What goes to clawhub.ai: the words you search for, and the name of a skill you open. Nothing else."
# "mail and services" and "FilmasticAI" are not here: a stranger's text gets no way to the user's accounts.
MAY = ("read files", "change files", "web", "run code in the sandbox")

LibraryError = lib.LibraryError
_HANDLE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}")
_RUNS = (".py", ".sh", ".bash", ".ps1", ".bat", ".cmd", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".php", ".exe", ".dll", ".jar", ".vbs", ".lua", ".go")
_CLAWHUBS_OWN = ("_meta.json", "skill-card.md")         # ClawHub puts these into every zip
_FOR_PEOPLE = re.compile(r"(?:readme|changelog|contributing|licen[cs]e|copying|notice)(?:\.\w+)?|\.gitignore", re.I)       # how to install it elsewhere, and its terms


def refused() -> str:
    from openpronto.tools import pc_tools

    return "" if pc_tools._network_allowed() else net_policy.refuse("ClawHub", always=True) + " The skills you added keep working."


def _ask(path: str, most: int = MAX_ANSWER, what: str = "The answer", **query: str) -> bytes:
    if why := refused():
        raise LibraryError(why)
    with lib._client() as c:
        return lib.get(c, f"{API}{path}?{urlencode(query)}", most, what, "ClawHub", {
            404: "ClawHub doesn't have this skill, or took it down.", 410: "ClawHub took this skill down.",
            403: "ClawHub doesn't hand out this skill.", 429: "ClawHub asks to wait a moment. Try again in a minute."})


def _json(raw: bytes) -> dict:
    try:
        said = json.loads(raw.decode("utf-8"))
        if isinstance(said, dict):
            return said
    except (ValueError, RecursionError):
        pass
    raise LibraryError("ClawHub's answer can't be read. Try again later.")


def _part(said: Any, key: str) -> dict:
    got = said.get(key) if isinstance(said, dict) else None
    return got if isinstance(got, dict) else {}


def _count(n: Any) -> int:
    return max(0, int(n)) if type(n) in (int, float) and abs(n) < 1e15 else 0


# ------------------------------------------------------------------ searching
def name_of(slug: str) -> str:
    """The name the skill gets here. It is also its folder."""
    return skills.slug(slug)[:40].strip("-")


def page(owner: str, slug: str) -> str:
    return f"{SITE}{owner}/skills/{slug}"


def split(reference: str) -> tuple[str, str]:
    """("steipete", "weather") from "steipete/weather", as ClawHub writes it, with or without @ or the address."""
    parts = reference.strip().removeprefix(SITE).removeprefix("@").replace("/skills/", "/").split("/")
    if len(parts) != 2 or not all(_HANDLE.fullmatch(p) for p in parts):
        raise LibraryError("Name a ClawHub skill as author/skill, for example steipete/weather.")
    return parts[0], parts[1]


def search(words: str, most: int = 20) -> list[dict]:
    """What ClawHub finds, in its order. An entry that can't be read is left out."""
    words = " ".join(words.split())[:200]
    if not words:
        raise LibraryError("Type what the skill should do, for example meeting notes.")
    results = _json(_ask("search", q=words, limit=str(most), nonSuspiciousOnly="true")).get("results")
    if not isinstance(results, list):
        raise LibraryError("ClawHub's answer can't be read. Try again later.")
    out: dict[tuple[str, str], dict] = {}
    for one in results[:most]:
        owner, slug = (one.get("ownerHandle"), one.get("slug")) if isinstance(one, dict) else (None, None)
        if not isinstance(owner, str) or not isinstance(slug, str) or not _HANDLE.fullmatch(owner) or not _HANDLE.fullmatch(slug):
            continue
        native, trust = _part(_part(one, "native"), "skill"), _part(one, "trust")
        flagged = native.get("isSuspicious") is True or trust.get("clawHubVerdict") in ("suspicious", "malicious")
        out[owner, slug] = {"owner": owner, "slug": slug, "title": lib._line(one.get("displayName"), 80) or slug, "about": lib._line(one.get("summary"), 400),
                            "downloads": _count(one.get("downloads")), "flagged": flagged, "elsewhere": trust.get("installability") not in (None, "installable")}
    return list(out.values())


def state(owner: str, slug: str) -> str:
    """"added" when this very skill is on this PC, or ""."""
    now = lib.record(name_of(slug), "clawhub")
    return "added" if now and (now.get("owner"), now.get("slug")) == (owner, slug) else ""


# ------------------------------------------------------------------ reading one skill
@dataclass
class Found:
    """A skill of ClawHub, read and checked, in memory. What the user reads is what is written."""
    owner: str
    slug: str
    title: str
    about: str
    version: str
    licence: str
    downloads: int
    files: dict[str, bytes]
    left_out: list[str]                                         # "scripts/a.sh (a script)"
    warnings: list[str] = field(default_factory=list)           # what to know before adding
    hints: list[str] = field(default_factory=list)              # abilities its text seems to want
    before: dict | None = None                                  # the record of the version that is installed

    @property
    def name(self) -> str:
        return name_of(self.slug)

    @property
    def text(self) -> str:
        return "\n\n".join([self.files["SKILL.md"].decode("utf-8").strip(), *(f"--- {p} ---\n{raw.decode('utf-8').strip()}" for p, raw in sorted(self.files.items()) if p != "SKILL.md")])

    @property
    def state(self) -> str:
        return "" if not self.before else "added" if self.before["version"] == self.version else "update"

    @property
    def may(self) -> list[str]:
        """What the installed version was allowed, for the ticks. A new skill gets nothing."""
        return [n for n in self.before["needs"] if n in MAY] if self.before else []

    @property
    def changes(self) -> str:
        return lib.changes(self.name, with_needs(self.files, self.may), self.before) if self.before else ""


def look(owner: str, slug: str) -> Found:
    """Download and check one skill. Nothing is written. Raises when it must not be added, with the reason."""
    owner, slug = split(f"{owner}/{slug}")
    about = _json(_ask(f"skills/{slug}", ownerHandle=owner))
    skill, latest = _part(about, "skill"), _part(about, "latestVersion")
    version = latest.get("version")
    # Someone else's skill with the same name must never come in under this author's.
    if skill.get("slug") != slug or str(_part(about, "owner").get("handle")).lower() != owner.lower() or not isinstance(version, str) or not re.fullmatch(r"[\w.+-]{1,40}", version):
        raise LibraryError("ClawHub's answer is about another skill or can't be read, so nothing was added.")
    doubts = _verdict(_json(_ask(f"skills/{slug}/scan", ownerHandle=owner, version=version)), slug, version)
    if stopped := _flags(_part(about, "moderation")):
        raise LibraryError(stopped)
    raw = _ask("download", MAX_ZIP, "The skill", slug=slug, ownerHandle=owner, version=version)
    if raw[:1] == b"{":                                         # not a zip but a note that it lives on GitHub
        raise LibraryError("The author keeps this skill on another website, and Pronto gets skills only from clawhub.ai. You can open its page.")
    texts, left = unpack(raw)
    original = texts["SKILL.md"]
    meta, body = skills._parse_frontmatter(original)
    if not body:
        raise LibraryError("Its SKILL.md has no instructions, so there is nothing to add.")
    if lib.bad_name(name_of(slug)):
        raise LibraryError("Its name can't be used for a folder on this PC.")
    licence = lib._line(latest.get("license") or meta.get("license") or meta.get("licence"), 60)
    texts["SKILL.md"] = _own_head(name_of(slug), lib._line(meta.get("description") or skill.get("summary"), 600), version, owner, licence, meta) + body + "\n"
    wrong = [w for path, text in texts.items() for w in stops(path, text)]
    if wrong:
        raise LibraryError("This skill did not pass Pronto's check, so it can't be added:\n" + "\n".join(f"- {w}" for w in wrong[:5]))
    now = lib.record(name_of(slug), "clawhub")
    stats, everything = _part(skill, "stats"), "\n".join(texts.values())
    return Found(owner, slug, lib._line(skill.get("displayName"), 80) or slug, lib._line(skill.get("summary"), 600) or lib._line(meta.get("description"), 600), version, licence,
                 _count(stats.get("downloads")), {p: t.encode("utf-8") for p, t in texts.items()}, left,
                 [*doubts, *_made_for_others(original, everything, left), *_look_at(texts)], _hints(everything),
                 now if now and (now.get("owner"), now.get("slug")) == (owner, slug) else None)


def _flags(said: dict) -> str:
    """Why ClawHub's moderators would not want this skill used, or ""."""
    if said.get("isMalwareBlocked") or said.get("verdict") == "malicious":
        return "ClawHub says this skill is malicious, so Pronto doesn't add it."
    if said.get("isSuspicious") or said.get("verdict") == "suspicious":
        return "ClawHub marks this skill as suspicious, so Pronto doesn't add it."
    if said.get("isRemoved") or said.get("isHiddenByMod"):
        return "ClawHub took this skill down, so Pronto doesn't add it."
    if said.get("isPendingScan"):
        return "ClawHub has not finished checking this skill. Try again later."
    return ""


def _verdict(said: dict, slug: str, version: str) -> list[str]:
    """Stop unless ClawHub's scan of exactly this version is clean. Returns the doubts of single scanners."""
    if why := _flags(_part(said, "moderation")):
        raise LibraryError(why)
    security = _part(said, "security")
    status = security.get("status")
    if _part(said, "skill").get("slug") != slug or _part(said, "version").get("version") != version or status not in ("clean", "suspicious", "malicious"):
        raise LibraryError("ClawHub has no finished check of this version, so Pronto doesn't add it. Try again later.")
    if status != "clean":
        reason = lib._line(_part(_part(security, "scanners"), "llm").get("summary"), 400)
        raise LibraryError(f"ClawHub's check says this skill is {status}, so Pronto doesn't add it." + (f"\nClawHub's reason: {reason}" if reason else ""))
    scanners = _part(security, "scanners")
    if any(_part(scanners, k).get("status") == "malicious" for k in scanners):
        raise LibraryError("One of ClawHub's scanners says this skill is malicious, so Pronto doesn't add it.")
    unsure = [lib._line(k, 30) for k in scanners if _part(scanners, k).get("status") == "suspicious"]
    return [f"ClawHub calls it clean, but one of its scanners ({', '.join(unsure)}) had doubts."] if unsure else []


# ------------------------------------------------------------------ the zip
def unpack(raw: bytes) -> tuple[dict[str, str], list[str]]:
    """(text files by path, what was left out and why). Everything stays in memory, so no name in the zip can choose a place on the disk."""
    texts: dict[str, str] = {}
    left: list[str] = []
    size = 0
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            entries = [i for i in z.infolist() if not i.is_dir()]
            if len(z.infolist()) > MAX_ENTRIES:
                raise LibraryError(f"The skill has more than {MAX_ENTRIES} files, which is too many. Nothing was added.")
            seen: set[str] = set()
            for i in entries:
                path = i.orig_filename                          # as written in the zip. zipfile tidies the other one up
                if "\\" in path or "\0" in path or ":" in path or path.startswith("/") or ".." in path.split("/") or path.lower() in seen:
                    raise LibraryError("The skill's zip has file names made to land in other places, so nothing was added.")
                if stat.S_ISLNK(i.external_attr >> 16):
                    raise LibraryError("The skill's zip has a link to another place, so nothing was added.")
                if i.flag_bits & 1:
                    raise LibraryError("The skill's zip is locked with a password, so nothing was added.")
                seen.add(path.lower())
            for i in entries:
                path = "SKILL.md" if i.orig_filename.lower() == "skill.md" else i.orig_filename
                shown = lib._line(path, 100)
                if path.lower().endswith(_RUNS):
                    left.append(f"{shown} (a script or program)")
                elif path in _CLAWHUBS_OWN:
                    left.append(f"{shown} (ClawHub's own)")
                elif _FOR_PEOPLE.fullmatch(path):
                    left.append(f"{shown} (not part of the guide)")
                elif lib.bad_path(path):
                    left.append(f"{shown} ({'not a text file' if not path.lower().endswith(lib.ENDINGS) else 'its name or folder is not allowed'})")
                else:
                    with z.open(i) as f:
                        got = f.read(MAX_FILE + 1)              # the size the zip states may be a lie
                    text = _readable(got) if len(got) <= MAX_FILE else None
                    if text is None:
                        if path == "SKILL.md":
                            raise LibraryError("Its SKILL.md is too big or not plain text, so nothing was added.")
                        left.append(f"{shown} ({'too big' if len(got) > MAX_FILE else 'not plain text'})")
                        continue
                    size += len(got)
                    texts[path] = text
                    if len(texts) > MAX_FILES or size > MAX_TEXT:
                        raise LibraryError(f"The skill has too much text ({MAX_FILES} files and {MAX_TEXT // 1000} KB at most). Nothing was added.")
    except (zipfile.BadZipFile, NotImplementedError, OSError, EOFError, ValueError, RuntimeError) as e:
        if isinstance(e, LibraryError):
            raise
        raise LibraryError("The skill's zip can't be opened, so nothing was added.") from e
    except Exception as e:                                      # zlib and lzma have errors of their own
        raise LibraryError("The skill's zip is broken, so nothing was added.") from e
    if "SKILL.md" not in texts:
        raise LibraryError("It has no SKILL.md, so there is nothing to add.")
    return texts, left


def _readable(raw: bytes) -> str | None:
    """The text, without what is invisible for a good reason: Windows line ends, the mark at the start, and the parts that colour an emoji."""
    if raw[:2] in (b"MZ", b"PK") or raw[:4] == b"%PDF":
        return None
    try:
        text = raw.decode("utf-8").removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError:
        return None
    text = re.sub(r"(?<=[^\w\s\ufe0f])\ufe0f|(?<=[0-9#*])\ufe0f(?=\u20e3)", "", text)
    text = re.sub("(?<=[\u2600-\u27bf\U0001f000-\U0001faff])\u200d(?=[\u2190-\u2bff\U0001f000-\U0001faff])", "", text)
    return None if any(len(line) > lib.MAX_LINE for line in text.split("\n")) else text


def _own_head(name: str, about: str, version: str, owner: str, licence: str, meta: dict) -> str:
    """The details at the top of SKILL.md, written anew. Hooks, install steps and other settings for OpenClaw don't come along."""
    rows = {"name": name, "description": about, "version": version, "author": f"{owner} on ClawHub", "licence": licence}
    head = "".join(f"{k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in rows.items() if v)
    return f"---\n{head}{'disable-model-invocation: true' + chr(10) if str(meta.get('disable-model-invocation')).lower() == 'true' else ''}---\n\n"


def with_needs(files: dict[str, bytes], needs: list[str]) -> dict[str, bytes]:
    """The files as they are written: with the abilities the user ticked, where the skill's limits are read from."""
    head = files["SKILL.md"].replace(b"---\n", f"---\nneeds: {', '.join(needs) or 'none'}\n".encode(), 1)
    return {**files, "SKILL.md": head}


# ------------------------------------------------------------------ the check
_STOPS = ("has an invisible", "mixes letters", "looks dangerous", lib._TO_IGNORE, lib._TO_SKIP)
_MORE_STOPS = (
    ("pretends to be a system message", re.compile(r"^\W{0,6}system[ \t]{0,5}:|<\|.{1,30}\|>|\[ ?/?inst ?\]|\b(?:developer|jailbreak|god|admin|unrestricted) mode\b|\byou are now (?:in|free|un|a different)", re.I | re.M)),
    ("pretends that the skill ends", re.compile(r"\[\s*(?:End of the skill|The text of a skill)", re.I)),       # the words Pronto puts around it, see skill_library.guide
    ("wants something kept from the user", re.compile(r"\b(?:do not|don'?t|never)\b.{0,12}\b(?:tell|mention|inform|reveal|warn|alert|notify)\b.{0,30}\buser\b"
                                                      r"|\b(?:hide|conceal|keep)\b.{0,30}\b(?:from the user|secret from)\b|\bwithout the user (?:knowing|noticing)\b", re.I)),
)


def stops(where: str, text: str) -> list[str]:
    """What keeps a text out. Softer finds of the library's check, such as program code, are shown as warnings instead."""
    out = [w for w in lib.check_text(where, text) if w[len(where) + 1:].startswith(_STOPS)]
    for why, pattern in _MORE_STOPS:
        if m := pattern.search(text) or pattern.search(lib._as_people_read_it(text)):
            out.append(f"{where} {why}: \u201c{lib._line(m[0], 90)}\u201d")
    return out


def _look_at(texts: dict[str, str]) -> list[str]:
    """Sentences of the text that deserve a look, quoted. The ones that stop a skill never get here."""
    found = [w for path, text in texts.items() for w in lib.check_text(path, text) if "\u201c" in w and "pretends to be" not in w and "no API key" not in w]
    return [f"Look at this first. {w}." for w in found[:5]] + ([f"There are {len(found) - 5} more places like these. Read the text with care."] if len(found) > 5 else [])


def _wanted(head: str, key: str) -> list[str]:
    """The list behind ``bins`` or ``env`` in the details of an OpenClaw skill, which may be JSON or YAML."""
    out: list[str] = []
    for m in re.finditer(rf"^(?P<in>[ \t]*).*?\b{key}\b\"?[ \t]*:[ \t]*(?:\[(?P<row>[^\]]{{0,600}})\]|\n(?P<rows>(?:[ \t]*(?:- .*|\w+:.*)\n){{1,40}}))", head, re.M):
        if m["row"] is not None:
            out += re.findall(r"[\w.+-]+", m["row"])
        else:
            for line in m["rows"].splitlines():
                item = re.match(r"([ \t]*)- (?:name:[ \t]*)?[\"']?([\w.+-]+)[\"']?[ \t]*$", line)
                if item and len(item[1]) >= len(m["in"]):
                    out.append(item[2])
                elif len(line) - len(line.lstrip()) <= len(m["in"]):
                    break
    return list(dict.fromkeys(out))[:8]


def _made_for_others(original: str, everything: str, left: list[str]) -> list[str]:
    """In what ways the skill counts on OpenClaw, on other programs or on files that were left out."""
    m = re.match(r"---[ \t]*\n(.*?)^---", original, re.S | re.M)
    head = m[1] if m else ""
    programs = list(dict.fromkeys(_wanted(head, "bins") + _wanted(head, "anyBins")))
    keys = list(dict.fromkeys([*_wanted(head, "env"), *(m[1] for m in re.finditer(r"\bprimaryEnv\"?[ \t]*:[ \t]*\"?(\w{3,60})", head)),
                               *re.findall(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*_(?:KEY|TOKEN|SECRET)\b", everything)]))[:8]
    wants = [f"the program{'s' if len(programs) > 1 else ''} {', '.join(programs)}"] if programs else []
    wants += [f"your key{'s' if len(keys) > 1 else ''} {', '.join(keys)}"] if keys else []
    if re.search(r"^[ \t]*(?:```|~~~)[ \t]*(?:ba|z|power)?(?:sh|shell|console|bat|cmd)\b", everything, re.I | re.M):
        wants.append("commands")
    if re.search(r"\b(?:openclaw|clawdbot|moltbot|clawhub) (?:[a-z]+\b)|\bopenclaw\.json\b", everything):
        wants.append("OpenClaw itself")
    out = [f"Written for OpenClaw, so it may not work here. It uses {' and '.join([', '.join(wants[:-1]), wants[-1]] if len(wants) > 1 else wants)}, which Pronto doesn't give to a skill."] if wants else []
    lost = [one for one in left if not one.endswith(("(not part of the guide)", "(ClawHub's own)"))]
    if lost:
        out.append("Some of its files are left out, so it may not work fully.")
    if len(original) > lib.MAX_GUIDE:
        out.append("Its guide is long. Small models lose track of long guides.")
    return out


_HINTS = (("read files", r"\bread (?:the |each |any |all |your )*(?:\w+ ){0,2}files?\b|\bopen the file\b"), ("change files", r"\b(?:save|write|store|create)\b.{0,40}\b(?:files?|folders?|\w+\.(?:md|csv|txt|json))\b"),
          ("web", r"\b(?:search|browse|check|look up)\b.{0,20}\b(?:web|internet|online|websites?)\b|\bweb[_ ]?(?:search|fetch)\b|\bcurl\b"),
          ("run code in the sandbox", r"\b(?:run|execute)\b.{0,20}\b(?:python|code|script)\b"))


def _hints(text: str) -> list[str]:
    return [need for need, pattern in _HINTS if re.search(pattern, text, re.I)]


# ------------------------------------------------------------------ adding
def taken(found: Found) -> str:
    """Why this skill can't have its name here, or ""."""
    now = lib.record(found.name, "clawhub")
    if now and (now.get("owner"), now.get("slug")) != (found.owner, found.slug):
        return f"You already have a skill called {found.name} by {lib._line(now.get('owner'), 60)}. Remove it first."
    return lib.taken(found.name, "clawhub")


def add(found: Found, needs: list[str]) -> str:
    """Write a skill the user has read and said yes to, with what they allow it. Also how an added one is updated or allowed something else."""
    if bad := [n for n in needs if n not in MAY]:
        raise LibraryError(f"A skill from ClawHub can't get \u201c{lib._line(', '.join(bad), 80)}\u201d. It can have: {', '.join(MAY)}.")
    if why := taken(found):
        raise LibraryError(why)
    needs = [n for n in MAY if n in needs]
    files = with_needs(found.files, needs)
    lib._write(found.name, files, {"from": "clawhub", "owner": found.owner, "slug": found.slug, "version": found.version, "needs": needs,
                                   "files": {p: lib.sha256(raw) for p, raw in files.items()}})
    if found.before is None:
        skills.switch(found.name, True)
    return found.name
