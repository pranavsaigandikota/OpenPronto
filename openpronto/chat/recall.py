"""Long chats and long texts in a small window.

A local model reads a few pages well and hundreds badly, and slowly. So it gets three things: the newest messages word for word
(``window``), short notes about everything before them (``condense``), and the passages that fit the request, found in the original
words (``earlier`` for a chat, ``fit`` for a document or a large skill). Nothing is thrown away: the chat stays whole on this PC,
and the notes never replace it. A request about a whole text is answered by reading all of it, part by part (``read_through``).

Finding a passage takes no decision by the model. Small models have a search tool and don't call it.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import threading
from collections import Counter
from typing import Any, Callable

import numpy as np

from openpronto.chat import chat_context
from openpronto.config import DATA_DIR
from openpronto.safety import vault

log = logging.getLogger("jarvis.recall")
PIECE = 900                     # characters in one passage
BATCH = 64                      # passages per request to the embedding model
MOST_VECTORS = 200_000          # kept on disk, about 300 MB
NEAR = 0.60                     # how close in meaning a passage of a short chat must be to the request
STANDS_OUT = 4.0                # in a longer one: how far above the others, in standard deviations. Measured: what was asked for 4.9 to 7.9, anything else up to 3.4

_STOP = set("""a about after all also am an and any are as at be been before but by can could did do does each for from get give go had has have he her
here him his how i if in into is it its just like make me more most my no not now of on one only or other our out over please she should show so some such
tell than that the their them then there these they this to up us use was we were what when where which who why will with would you your yes ok okay hey
pronto buddy again earlier said say told mentioned remember recall chat document file text""".split())
# The request is about all of a text, so a few passages of it are no answer.
_ALL_OF_IT = re.compile(r"\bsummar|\boverview\b|\btl;?dr\b|\bkey (?:points|takeaways)\b|\bmain (?:points|ideas|topics)\b|\bhow many\b|\bcount\b|\btotal\b|\b(?:list|find|name|give me|extract|show)\b.{0,30}\b(?:all|every|each)\b"
                        r"|\b(?:all|every|each) (?:of )?(?:the |its )?\w+|\bwhole\b|\bentire\b|\bwhat(?:'s| is) (?:this|it|the \w+) about\b|\bcompare\b|\btranslate\b|\bproof ?read\b|\bthroughout\b", re.I)


def about_all_of_it(request: str) -> bool:
    return bool(_ALL_OF_IT.search(request or ""))


# ------------------------------------------------------------------ passages
_THIS_CHAT = re.compile(r"\b(?:this|our|the|whole|entire|long) (?:chat|conversation|discussion)\b|\b(?:we|i|you)(?:'ve| have)? (?:talked|discussed|said|told|decided|agreed)\b|\bso far\b", re.I)


def about_the_whole_chat(request: str) -> bool:
    return len(request) < 400 and bool(_THIS_CHAT.search(request)) and (about_all_of_it(request) or bool(re.search(r"\beverything\b|\brecap\b", request, re.I)))


def transcript(messages: list[dict]) -> str:
    """A chat to read through: the user's words, and the start of each answer."""
    return "\n\n".join(_line(m) if m.get("role") == "user" else _line(m)[:400] for m in messages)


def words(text: str) -> list[str]:
    """Words to compare, cut to a stem so that "invoices" finds "invoice". Codes and file names count whole and in parts."""
    out = []
    text = (text or "").lower()
    for run in re.findall(r"[\u3040-\u30ff\u4e00-\u9fff]{2,}", text):       # Chinese and Japanese have no spaces: every two signs count as a word
        out += [run[i:i + 2] for i in range(len(run) - 1)]
    for w in re.findall(r"\w+(?:[-./]\w+)*", re.sub(r"[\u3040-\u30ff\u4e00-\u9fff]+", " ", text)):
        if w in _STOP or len(w) < 2:
            continue
        for part in {w, *re.split(r"[-./_]", w)}:
            if len(part) > 1 and part not in _STOP:
                out.append(part if any(c.isdigit() for c in part) or len(part) < 5 else re.sub(r"(?:ies|ing|ed|es|s|y|e)$", "", part.removesuffix("s")))
    return out


def pieces(text: str, size: int = PIECE) -> list[tuple[int, str]]:
    """[(first line, passage)], cut at blank lines where there are some, else between lines, else inside a very long line."""
    out: list[tuple[int, str]] = []
    now: list[str] = []
    length, first = 0, 1
    for n, line in enumerate((text or "").splitlines(), 1):
        for part in [line[i:i + size] for i in range(0, len(line), size)] or [""]:
            if now and (length + len(part) > size or (not part.strip() and length > size * 0.6)):
                out.append((first, "\n".join(now)))
                now, length = [], 0
            if not now:
                first = n
            now.append(part)
            length += len(part) + 1
    if now:
        out.append((first, "\n".join(now)))
    return [(n, p) for n, p in out if p.strip()]


# ------------------------------------------------------------------ meaning
_lock = threading.RLock()
_db: Any = None


def _store() -> Any:
    """Vectors by the hash of their text, so a long chat is not computed again at every question. No text is stored."""
    global _db
    from openpronto.chat.activity import open_db

    if _db is None:
        _db = open_db(DATA_DIR / "recall.db", "CREATE TABLE IF NOT EXISTS vectors(hash BLOB PRIMARY KEY, vector BLOB NOT NULL)")
    return _db


def forget() -> None:
    """Delete what was computed from chats, after a chat or the memory was deleted. It is made again when it is needed."""
    with _lock:
        try:
            _store().execute("DELETE FROM vectors")
            _store().commit()
        except Exception as e:
            log.warning("the search data of chats could not be deleted: %s", e)


def vectors(texts: list[str]) -> np.ndarray | None:
    """One vector for each passage, or None when there is no embedding model."""
    from openpronto.memory import library

    keys = [hashlib.blake2b(t.encode("utf-8", "replace"), digest_size=16).digest() for t in texts]
    have: dict[bytes, np.ndarray] = {}
    with _lock:
        db = _store()
        for i in range(0, len(keys), 500):
            part = keys[i:i + 500]
            have.update((h, np.frombuffer(v, np.float16)) for h, v in db.execute(f"SELECT hash, vector FROM vectors WHERE hash IN ({','.join('?' * len(part))})", part))
    missing = list({k: t for k, t in zip(keys, texts) if k not in have}.items())
    for i in range(0, len(missing), BATCH):
        part = missing[i:i + BATCH]
        got = library.embed([f"search_document: {t}" for _, t in part])
        if got is None:
            return None
        fresh = {k: v for (k, _), v in zip(part, got)}
        have.update(fresh)
        with _lock:
            try:
                db.executemany("INSERT OR REPLACE INTO vectors VALUES (?, ?)", [(k, v.tobytes()) for k, v in fresh.items()])
                db.execute("DELETE FROM vectors WHERE rowid <= (SELECT MAX(rowid) FROM vectors) - ?", (MOST_VECTORS,))
                db.commit()
            except Exception as e:                          # a full disk costs speed, not the answer
                log.warning("search data not kept: %s", e)
    try:
        return np.stack([have[k] for k in keys]).astype(np.float32)
    except ValueError:                                      # the embedding model was changed, so the sizes differ
        forget()
        return None


# ------------------------------------------------------------------ search
def ranked(passages: list[str], request: str, only_clear: bool = False) -> list[int]:
    """The passages that fit a request, best first: by meaning and by telling words (BM25), merged by rank.

    ``only_clear``: nothing at all when nothing stands out, for a chat, where most requests have nothing to do with what was said."""
    from openpronto.memory import library

    asked = list(dict.fromkeys(words(request)))
    if not passages:
        return []
    bags = [Counter(words(p)) for p in passages]
    n, mean = len(bags), sum(sum(b.values()) for b in bags) / len(bags) or 1.0
    # A word in many passages tells nothing: "time" would bring half the chat.
    common = max(2, n * 0.03) if only_clear else n
    weight = {w: math.log(1 + (n - f + 0.5) / (f + 0.5)) for w in asked if 0 < (f := sum(w in b for b in bags)) <= common}
    by_word: dict[int, float] = {}
    for i, b in enumerate(bags):
        score = sum(weight[w] * b[w] * 2.2 / (b[w] + 1.2 * (0.25 + 0.75 * sum(b.values()) / mean)) for w in weight if w in b)
        if score:
            by_word[i] = score
    merged: dict[int, float] = {}
    for place, i in enumerate(sorted(by_word, key=lambda i: -by_word[i])[:50]):
        merged[i] = 1 / (60 + place)
    q = library.embed([f"search_query: {request[:1500]}"])
    if q is not None and (v := vectors(passages)) is not None and v.shape[1] == q.shape[1]:
        near = v @ q[0].astype(np.float32)
        clear = float(near.mean() + STANDS_OUT * near.std()) if n >= 40 else NEAR
        for place, i in enumerate(np.argsort(-near)[:50]):
            if not only_clear or near[i] >= clear:
                merged[int(i)] = merged.get(int(i), 0.0) + 1.5 / (60 + place)       # measured: the better of the two on questions in other words
    return sorted(merged, key=lambda i: -merged[i])


def _tokens(text: str) -> int:
    from openpronto.tools.pc_tools import rough_tokens

    return rough_tokens(text)


# ------------------------------------------------------------------ long texts
_HEADING = re.compile(r"(#{1,6}) +(\S.*)|((?:chapter|section|article|part|appendix) +[\dA-Z][\w.]*\b.{0,80})|((?:\d{1,2}\.){1,3}\d{0,2} +[A-Z].{2,80})", re.I)


def contents(text: str, room: int) -> str:
    """A table of contents with line numbers: the headings of a text, without the deepest levels when they don't fit."""
    found, code = [], False
    for n, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("```"):
            code = not code
        if code or not (m := _HEADING.fullmatch(line.strip())) or line.rstrip().endswith((".", ",", ";")) and not m.group(1):
            continue
        level = len(m.group(1)) if m.group(1) else line.strip().split(" ")[0].strip(".").count(".") + 1 if m.group(4) else 1
        found.append((n, level, (m.group(2) or line).strip(" #*")[:90]))
    if len(found) < 3:
        return ""
    for deepest in range(max(level for _, level, _ in found), 0, -1):
        out = "\n".join(f"{'  ' * (level - 1)}{title} (line {n})" for n, level, title in found if level <= deepest)
        if out and _tokens(out) <= room:
            return out
    return ""


def fit(text: str, request: str, room: int, what: str = "text") -> str:
    """A long text in ``room`` tokens: its beginning, its end and the passages that fit the request, in their order and with line numbers."""
    if _tokens(text) <= room:
        return text
    parts = pieces(text)
    lines = len(text.splitlines())
    order = ranked([p for _, p in parts], request)
    toc = contents(text, room // 5)
    take, used = {0}, _tokens(parts[0][1]) + 90 + (_tokens(toc) + 10 if toc else 0)
    if used + (last := _tokens(parts[-1][1]) + 8) <= room * 0.7:        # the end of a log or a report is where the outcome stands
        take.add(len(parts) - 1)
        used += last * (len(parts) > 1)
    for i in [j for i in order for j in (i, i + 1)] + list(range(1, len(parts))):        # a passage often goes on in the next; what is left goes to the beginning
        if 0 <= i < len(parts) and i not in take:
            need = _tokens(parts[i][1]) + 8
            if used + need > room:
                if used > room * 0.8:
                    break
                continue
            take.add(i)
            used += need
    out, before = [], -1
    for i in sorted(take):
        if i != before + 1:
            out.append("[...]")
        out.append(f"[line {parts[i][0]}]\n{parts[i][1]}" if i != before + 1 or i == 0 else parts[i][1])
        before = i
    if before != len(parts) - 1:
        out.append("[...]")
    share = max(1, round(100 * len(take) / len(parts)))
    return (f"[Contents]\n{toc}\n\n" if toc else "") + "\n".join(out) + (f"\n[This {what} has {lines:,} lines. You see the beginning, the end and the passages that fit the request, about {share}% of it, and [...] where something is left out. "
                             "To see another part, read it from its line. If the answer is not here, say that you did not find it in these passages, not that it does not exist.]")


READ_PROMPT = """You read a long text part by part for a request. This is part {n} of {all}.

Request: {request}

Write down everything in this part that the answer needs, with nothing added: one full sentence per line that says who or what it is about and has the exact names, numbers and dates. Not just "6:35", but "The train to Graz leaves at 6:35." If the request counts or lists things, write every one of them. If this part has nothing for the request, answer only: nothing

PART {n}:
{part}"""


def read_through(text: str, request: str, ask: Callable[[str], str], room: int, say: Callable[[str], None] = lambda _t: None,
                 stopped: Callable[[], bool] = lambda: False, most: int = 100) -> str:
    """Read all of a long text part by part and return what the model wrote down, for requests about the whole of it."""
    chunk, now, size = [], [], 0
    room = min(room, 3500)          # measured: an 8B model overlooks half of the facts in 7,000 tokens, and reading more parts takes no longer
    for _, p in pieces(text):
        need = _tokens(p)
        if now and size + need > room:
            chunk.append("\n".join(now))
            now, size = [], 0
        now.append(p)
        size += need
    if now:
        chunk.append("\n".join(now))
    left = max(0, len(chunk) - most)
    found = []
    for n, part in enumerate(chunk[:most], 1):
        if stopped():
            left = len(chunk) - n + 1
            break
        say(f"Reading part {n} of {len(chunk)}")
        said = ask(READ_PROMPT.format(n=n, all=len(chunk), request=request[:1500], part=part)).strip()
        if said and not re.fullmatch(r"\W*nothing\W*", said, re.I):
            found.append(f"[From part {n} of {len(chunk)}]\n{said}")
    note = f"\n[{left} of {len(chunk)} parts were not read. Say so in the answer.]" if left else f"\n[All {len(chunk)} parts were read.]"
    return ("\n".join(found) or "Nothing in the text fits the request.") + note


# ------------------------------------------------------------------ long chats
def window(history: list[dict], room: int, least: int = 4) -> tuple[list[dict], list[dict]]:
    """(earlier messages, the newest that fit). The cut moves in large steps, because every move makes the model read the chat again."""
    sizes = [_tokens(str(m.get("content") or "")) for m in history]
    cut, held = 0, 0
    for i, s in enumerate(sizes):
        held += s
        if held > room:
            while cut < i and (held > room * 0.6 or history[cut].get("role") != "user"):
                held -= sizes[cut]
                cut += 1
    cut = min(cut, max(0, len(history) - least))
    while cut and history[cut].get("role") != "user":
        cut -= 1
    return history[:cut], history[cut:]


def _shown(m: dict) -> str:
    """The text of a message for the search and the notes. A password in it stays out of both."""
    text = str(m.get("content") or "")
    return vault.masked(text) if m.get("role") == "user" and vault.holds_password(text) else text


def earlier(old: list[dict], request: str, room: int, follows: str = "") -> tuple[str, list[dict]]:
    """What was said before the window that fits the request, word for word, with the messages it came from.

    ``follows`` is the message before: "and when did it leave before?" doesn't say what."""
    if follows and (n := len(request.split())) < 30 and (n < 8 or re.search(r"\b(?:it|its|that|this|they|them|their|he|him|his|she|her|those|these|one)\b", request, re.I)):
        request = f"{request}\n{follows[:300]}"
    passages, source = [], []
    for i, m in enumerate(old):
        for _, p in pieces(_shown(m)):
            passages.append(p)
            source.append(i)
    take: set[int] = set()
    used = 0
    who = lambda i: "User" if old[source[i]].get("role") == "user" else str(old[source[i]].get("sender") or "Pronto")  # noqa: E731
    for i in ranked(passages, request, only_clear=True)[:8]:
        around = [i]
        if old[source[i]].get("role") == "user" and source[i] + 1 < len(old):        # what was answered belongs to a question
            around += [j for j in range(i + 1, min(i + 4, len(source))) if source[j] == source[i] + 1][:1]
        elif source[i]:                                                             # and the question to an answer
            around += [j for j in range(i - 1, max(-1, i - 12), -1) if source[j] == source[i] - 1][-1:]
        for j in around:
            need = _tokens(passages[j])
            if j not in take and used + need <= room:
                take.add(j)
                used += need
    if not take:
        return "", []
    from openpronto.memory.memory_engine import _age

    out, before = [], -1
    for j in sorted(take):
        m = old[source[j]]
        if source[j] != before:
            out.append((f"({_age(m['ts'])}) " if m.get("ts") else "") + f"{who(j)}: {passages[j]}")
        else:
            out.append(passages[j])
        before = source[j]
    return "\n".join(out), [old[i] for i in sorted({source[j] for j in take})]


# Fixed places, so that a goal or a decision is not crowded out by details. (title, most kept)
SLOTS = {"goal": ("What the user wants to reach", 3), "about_user": ("About the user", 14), "decisions": ("Decided", 14), "facts": ("Facts", 22), "open": ("Still open", 8)}


def notes_text(conv: dict) -> str:
    notes = (conv.get("recall") or {}).get("notes") or []
    lines = [f"{title}:\n" + "\n".join(f"- {n['text']}" for n in notes if n["slot"] == slot) for slot, (title, _) in SLOTS.items() if any(n["slot"] == slot for n in notes)]
    return ("Notes about the earlier part of this chat. It goes on from here: don't start over and don't repeat what is done.\n" + "\n".join(lines)) if lines else ""


def _key(messages: list[dict]) -> str:
    """Changes when any of the messages does, also when only the first one was edited."""
    h = hashlib.blake2b(digest_size=8)
    for m in messages:
        h.update(f"{m.get('role')}\n{m.get('content')}\0".encode("utf-8", "replace"))
    return h.hexdigest()


def noted(conv: dict, history: list[dict]) -> int:
    """How many messages the notes cover. After an edit or a rewind they start again."""
    state = conv.get("recall") or {}
    n = int(state.get("count") or 0)
    if n and n <= len(history) and _key(history[:n]) == state.get("last"):
        return n
    conv.pop("recall", None)
    return 0


def room_for(ctx: int) -> int:
    """Tokens for the newest messages, word for word. The rest is for Pronto's instructions, its tools and the work."""
    return max(600, min(12_000, int(ctx * 0.35))) if ctx >= 7000 else max(400, ctx // 5)


def prepare(old: list[dict]) -> None:
    """Compute what the search needs while nobody is waiting: 21 s for a chat of 500,000 tokens, and nothing the next time."""
    vectors([p for m in old for _, p in pieces(_shown(m))])


NOTE_FORMAT = {"type": "object", "properties": {**{s: {"type": "array", "maxItems": 6, "items": {"type": "string"}} for s in SLOTS},
                                                "outdated": {"type": "array", "maxItems": 10, "items": {"type": "integer"}}}, "required": [*SLOTS, "outdated"]}
NOTE_PROMPT = """You keep the notes of a long chat, so that the assistant can carry on like someone who read all of it. Below are the notes so far and the next part of the chat. Write only what this part ADDS.

goal: what the user wants to reach with this chat, and conditions they set. Only when it is new or changed.
decisions: what was decided or chosen, with the reason if one was given.
about_user: what the user tells about themselves, the people around them, their plans, dates and tastes.
facts: other names, numbers, dates, file names, error texts and results that a later question may be about. Copy them exactly.
open: what the user still has to do, was promised or waits for. Not a question that was answered.
outdated: the numbers of notes so far that this part makes wrong or settles. Usually none.

One short, complete sentence each, such as "The user's dentist is Dr. Ahn." No general knowledge, no greetings, and never "the user asked for ...": a question that was asked and answered is no note. Most parts add nothing. Empty lists are fine. Never repeat a note that is there.

NOTES SO FAR:
{notes}

NEXT PART OF THE CHAT:
{chat}"""


def _line(m: dict) -> str:
    if m.get("role") == "user":
        return "User: " + " ".join(_shown({"role": "user", "content": m["_typed"] if "_typed" in m else m.get("content")}).split())[:1200]
    if m.get("_private"):       # what was read in mail or files is other people's text, and must not turn into something Pronto "knows"
        return "Pronto: (an answer from the user's mail, files or services)"
    text = re.sub(r"```.*?(?:```|$)", "(code)", str(m.get("content") or ""), flags=re.S)
    return "Pronto: " + " ".join(text.split())[:700]


_IN_EVERY_NOTE = set(words("the user user's wants want assistant pronto new now"))


def _pattern(note: str) -> str:
    return re.sub(r"\d+", "0", note)


async def condense(conv: dict, history: list[dict], old: list[dict], chat: Callable, stopped: Callable[[], bool] = lambda: False) -> bool:
    """Bring the notes of a chat up to date with the messages that left the window. True when they changed.

    A note is never rewritten, only added or taken out: a summary of a summary loses names and numbers each time. What has no
    room any more is dropped from the oldest, and is still found by its words."""
    start = noted(conv, history)
    if start >= len(old):
        return False
    notes, done = list((conv.get("recall") or {}).get("notes") or []), start
    for part in chat_context.parts(old[start:], 1500):
        if stopped():
            break
        source = "\n".join(_line(m) for m in part)
        reply = await chat([{"role": "user", "content": NOTE_PROMPT.replace("{notes}", "\n".join(f"{i}. {n['text']}" for i, n in enumerate(notes, 1)) or "(none)").replace("{chat}", source)}],
                           options={"temperature": 0.1, "num_predict": 700}, fmt=NOTE_FORMAT)
        try:
            found = json.loads(reply.get("content") or "")
        except ValueError:
            found = {}                          # cut off or no answer in this form: these messages are still found by their words
        if not isinstance(found, dict):
            found = {}
        found = {k: v for k, v in found.items() if isinstance(v, list)}
        gone = {int(n) for n in found.get("outdated") or [] if str(n).isdigit()}
        known = "\n".join([source, *(n["text"] for n in notes)])          # "The flight to Porto now leaves at 11:20": Porto was said long ago
        added = [set(words(t)) for slot in SLOTS for t in found.get(slot) or [] if isinstance(t, str)]
        # A small model calls good notes outdated for no reason. One goes only when a new one is about the same thing, or when a task is done.
        notes = [n for i, n in enumerate(notes, 1) if i not in gone or n["slot"] != "open" and not any(len((a & set(words(n["text"]))) - _IN_EVERY_NOTE) >= 2 for a in added)]
        have = {" ".join(words(n["text"])) for n in notes}
        for slot in SLOTS:
            for text in found.get(slot) or []:
                text = re.sub(r"^\d+\. +", "", " ".join(text.split()))[:300] if isinstance(text, str) else ""
                same = " ".join(words(text))
                if len(text) > 8 and text[-1] in ".!?\u3002\u0964" and same not in have and not re.match(r"The user (?:asked|asks|requested|wants? (?:a|another|some|to (?:know|hear|receive|get)(?: an?| some)?) (?:facts?|answer|information))\b", text) and chat_context.holds_up(text, known):
                    notes.append({"slot": slot, "text": text})
                    have.add(same)
        for slot, (_, most) in SLOTS.items():
            here = [n for n in notes if n["slot"] == slot]
            alike = Counter(_pattern(n["text"]) for n in here)
            # First what differs from other notes only in a number, then the oldest.
            too_many = sorted(here, key=lambda n: alike[_pattern(n["text"])] < 3)[:max(0, len(here) - most)]
            notes = [n for n in notes if not any(n is x for x in too_many)]
        done += len(part)
        conv["recall"] = {"notes": notes, "count": done, "last": _key(old[:done])}
    return done > start
