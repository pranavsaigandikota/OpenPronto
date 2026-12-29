"""Saved logins, on this PC only.

Passwords are encrypted with the key Windows keeps for this account (DPAPI), so ``data/logins.json`` is useless on another PC
or to another Windows user. They are never part of a prompt, a chat, a log, Pronto's memory or an export: the model is told at
most that a login was filled in. A password is only typed into a page whose address belongs to the site it was saved for.
"""
from __future__ import annotations

import base64
import json
import os
import re
import threading
import time
import uuid
from urllib.parse import urlsplit

from openpronto.config import DATA_DIR
from openpronto.system import platform_utils

FILE = DATA_DIR / "logins.json"
_lock = threading.RLock()


def available() -> bool:
    """False where the system gives Pronto no way to encrypt a password. Then none is asked for."""
    return platform_utils.WINDOWS


def _seal(text: str) -> str:
    from openpronto.tools.mcp_oauth import _dpapi

    return base64.b64encode(_dpapi(text.encode("utf-8"), True)).decode()


def _open(sealed: str) -> str:
    from openpronto.tools.mcp_oauth import _dpapi

    return _dpapi(base64.b64decode(sealed), False).decode("utf-8")


def _read() -> list[dict]:
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
        return [r for r in data if isinstance(r, dict) and r.get("id")] if isinstance(data, list) else []
    except FileNotFoundError:
        return []


def _write(rows: list[dict]) -> None:
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    os.replace(tmp, FILE)


def clean_site(site: str) -> str:
    """"https://www.GitHub.com/login" -> "github.com"; a name such as "home wifi" stays as it is."""
    site = " ".join((site or "").split())
    if "." in site and " " not in site:
        host = (urlsplit(site if "://" in site else f"//{site}").hostname or site).lower().rstrip(".")
        return host.removeprefix("www.")
    return site


def logins() -> list[dict]:
    """[{"id", "site", "user", "auto"}], without passwords."""
    with _lock:
        rows = _read()
    return sorted(({"id": r["id"], "site": r.get("site", ""), "user": r.get("user", ""), "auto": bool(r.get("auto"))} for r in rows), key=lambda r: r["site"].lower())


def save(site: str, user: str, password: str, auto: bool = False) -> str:
    """Store a login; the same site and user name replace the old one. Returns its id."""
    site, user = clean_site(site), (user or "").strip()
    if not site or not password:
        raise ValueError("A saved login needs a website or name, and a password.")
    sealed = _seal(password)
    with _lock:
        rows = _read()
        old = next((r for r in rows if r.get("site", "").lower() == site.lower() and r.get("user", "").lower() == user.lower()), None)
        row = {"id": old["id"] if old else uuid.uuid4().hex[:10], "site": site, "user": user, "password": sealed, "auto": bool(auto), "saved": time.time()}
        _write([r for r in rows if r is not old] + [row])
    return row["id"]


def password(login_id: str) -> str:
    """Raises OSError when Windows can't open it, for example after moving the file to another PC."""
    with _lock:
        row = next((r for r in _read() if r["id"] == login_id), None)
    if row is None:
        raise OSError("That login is no longer saved")
    return _open(row["password"])


def set_auto(login_id: str, on: bool) -> None:
    with _lock:
        rows = _read()
        for r in rows:
            if r["id"] == login_id:
                r["auto"] = bool(on)
        _write(rows)


def forget(login_id: str) -> None:
    with _lock:
        _write([r for r in _read() if r["id"] != login_id])


def for_url(url: str) -> dict | None:
    """The login saved for the site at ``url``, with its "host" and whether that is "exact"ly the saved site or its www. address.

    Encrypted pages only; a look-alike address such as github.com.evil.net never matches. On some sites strangers can have a subdomain,
    so a login may only be filled in there after the user has seen the full address.
    """
    parts = urlsplit(url or "")
    host = (parts.hostname or "").lower().rstrip(".")
    if parts.scheme != "https" or not host:
        return None
    fits = [r for r in logins() if "." in r["site"] and (host == r["site"] or host.endswith("." + r["site"]))]
    best = max(fits, key=lambda r: len(r["site"]), default=None)
    return best and {**best, "host": host, "exact": host in (best["site"], f"www.{best['site']}")}


def named(text: str) -> dict | None:
    """The saved login whose site is named in ``text``: "github" finds github.com."""
    low = f" {(text or '').lower()} "
    for r in sorted(logins(), key=lambda r: -len(r["site"])):
        site = r["site"].lower()
        names = {site} | ({site.split(".")[-2]} if "." in site else set())
        if any(re.search(rf"(?<![\w.]){re.escape(n)}(?!\w)", low) for n in names if len(n) > 1):
            return r
    return None


# ------------------------------------------------------------ what the user types in the chat
_PASS = r"pass ?(?:word|code|phrase)"
# The login has to be what is kept: "remember my GitHub login", not "remember to sign in tomorrow" or "add a login page".
_KEEP = re.compile(rf"^\W*(?:(?:hey|ok(?:ay)?|pronto|buddy|please|can you|could you|i want you to|now)\W+)*(?:remember|save|store|keep|add|note)\b(?!\s+(?:that|to|in mind)\b)"
                   rf"(?:(?!\b(?:about|forgot)\b).){{0,80}}?\b(?:{_PASS}|log ?-?in|sign ?-?in|credentials)\b"
                   rf"(?=\s*(?:$|[:=]|[.,;!?](?:\s|$)|(?:for|is|on|user\w*|e-?mail|{_PASS}|with|and|please)\b))", re.I | re.S)
_NOT_KEEP = re.compile(r"\b(?:how|why|don.t|do not|never|should i|is it safe|to (?:change|reset|update|check|pay|call|renew|buy))\b", re.I)
_VALUE = re.compile(rf"\b{_PASS}\b(?!.{{0,60}}\b{_PASS}\s*(?:is\b|[:=]))[^\n:=]{{0,40}}?(?:\s+is\s+|\s*[:=]\s*)[\"'\u201c]?(\S+?)[\"'\u201d]?(?=[,;]?(?:\s|$))", re.I)
_VALUE_END = re.compile(rf"\b{_PASS}\s+(\S+)\s*$", re.I)
_USER = re.compile(r"\b(?:user ?name|user|e-?mail(?: address)?|account name)\b\s*(?:is|[:=])?\s*(\S+?)(?=[,;]?(?:\s|$))", re.I)
_MAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_SITE = re.compile(rf"\b(?:my|the)\s+([\w.\- ]{{2,40}}?)\s+(?:account\s+)?(?:{_PASS}|log ?-?in|sign ?-?in|account|credentials)\b|\b(?:for|on|to|at)\s+(?!remember\b|save\b|store\b|keep\b|add\b|note\b)(?:my\s+|the\s+)?([\w\-]+(?:\.[\w\-]+)*(?:\s(?!is\b|user|e-?mail|pass|with\b|account\b)[\w\-]+)?)", re.I)
_ASK = re.compile(rf"^\W*(?:(?:hey|pronto|buddy|please|can you|could you)\W+)*(?:what(?:'s|s| is| was)|show(?: me)?|give me|tell me|copy|get(?: me)?|find)\s+(?:my|the)\b.{{0,60}}\b(?:{_PASS}|log ?-?in|credentials)\b"
                  r"(?=\s*(?:$|[.!?,]|(?:for|to|on|at|again|please|is)\b))", re.I)


# With a password in the message, asking to remember it can come before or after it.
_KEEP_IT = re.compile(rf"(?:^|[.,;:!?\n]|\b(?:and|so|please|now|pronto|buddy|you|to))\s*(?:remember|save|store|keep|note|(?:don.?t|do not|never) forget)\b"
                      rf"(?=\s*(?:$|[.,;!?]|(?:it|this|that|them)\s*(?:$|[.,;!?]|(?:for|please|safe)\b)|[^\n]{{0,40}}\b{_PASS}\b))", re.I)
_KEEP_NOT = re.compile(r"\b(?:don.?t|do not|never|not to|shouldn.?t)\s+(?:\w+\s+)?(?:remember|save|store|keep|note)\b|^\W*(?:how|why|should|is it|when|where|what)\b", re.I)
# "My password is wrong" tells about a password and does not give one.
_NO_VALUE = re.compile(r"(?:not|no|too|so|very|the|a|an|in|on|at|wrong|incorrect|invalid|correct|right|weak|strong|safe|unsafe|secure|insecure|old|new|short|long|empty|missing|expired|expiring|required|"
                       r"needed|optional|saved|stored|lost|gone|hacked|stolen|leaked|compromised|rejected|refused|always|never|still|already|being|asked|what|that|something|different|same|case|"
                       r"changed|reset|blocked|locked|accepted|visible|hidden|shown|encrypted|fine|ok|okay|good|bad)[.!?]*", re.I)


def wants_to_keep(text: str) -> bool:
    """True for a message such as "remember my Netflix password is ..." or "my Netflix password is ..., remember it"."""
    text = text or ""
    if _KEEP.search(text) and not _NOT_KEEP.search(text[:60]):
        return True
    return holds_password(text) and bool(_KEEP_IT.search(text)) and not _KEEP_NOT.search(text)


def parts_of(text: str) -> dict[str, str]:
    """What can be read from such a message, to fill in the form the user then checks."""
    # "the password for my wifi: password is abc" names the thing first; the value follows the last mention
    found = next((m for m in reversed(list(_VALUE.finditer(text))) if not re.fullmatch(_PASS, m.group(1), re.I)), None) or _VALUE_END.search(text)
    secret = found.group(1) if found else ""
    rest = text.replace(secret, " ") if secret else text
    mail, user, site = _MAIL.search(rest), _USER.search(rest), _SITE.search(rest)
    return {"site": (site.group(1) or site.group(2) or "").strip() if site else "", "user": mail.group(0) if mail else user.group(1) if user else "", "password": secret}


def holds_password(text: str) -> bool:
    """The message has a password in it, so it must not become a note or a memory."""
    return bool(_given(text))


# "password: string" or "password = getpass()" is code and not somebody's password.
_CODE = re.compile(r"(?:str|string|text|null|none|undefined|true|false|bool|boolean|varchar|char|required|optional|any|bytes|secretstr)\b[^\w]*(?:\(\d+\))?[;,)}\]]*|[a-z_][\w.]*[(\[].*|[$<{%].*|(?:os|process|self|req|request|this|config|settings|form)\..*", re.I)


def _given(text: str) -> list[re.Match]:
    """Where ``text`` gives a password. After "is" it can also be a word about the password, and after a colon a piece of code."""
    return [m for m in _VALUE.finditer(text or "") if not (_CODE if re.search(r"[:=]\s*[\"'\u201c]?$", text[m.start():m.start(1)]) else _NO_VALUE).fullmatch(m.group(1))]


def masked(text: str) -> str:
    """``text`` for the chat, a log or the history, without the password in it."""
    if wants_to_keep(text):
        return "(A login to remember. Pronto does not write it down here.)"      # the password can stand anywhere in it
    out, done = "", 0
    for m in _given(text):
        if m.start(1) >= done:
            out += text[done:m.start(1)] + "\u2022\u2022\u2022"
            # up to the end of the phrase, because a password can have several words
            done = m.end(1) + len(re.match(r"(?: +[^\s,;?!.]+)*", text[m.end(1):]).group(0))
    return out + (text or "")[done:]


def asks_for_password(text: str) -> dict | None:
    """The saved login a question such as "what's my GitHub password" is about."""
    return named(text) if _ASK.search(text or "") and not _NOT_KEEP.search(text) else None
