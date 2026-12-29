"""Message Pronto from your phone through Telegram. Free, and off until you link your phone.

How it stays yours:

1. Pronto only asks Telegram for new messages, so no port is opened and nothing on the internet can connect to this PC.
2. One person is linked, with a code that is shown on this PC, works once and for ten minutes. Everybody else, and every group, is ignored.
3. The answer comes from the same code as in the window, with the same rules. Questions about files and looking things up come to the phone as buttons.
   Commands, deleting, mail and everything else that asks have to be answered at the PC, so a stolen phone can't do them.
4. The bot's token is encrypted with the Windows account and never written to a log.

What it can't do: Telegram's servers carry the messages and can read them, because chats with bots are not end-to-end encrypted.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import queue
import re
import secrets
import threading
import time
from collections import deque
from typing import Any, Callable

import httpx

from openpronto.config import DATA_DIR
from openpronto.safety import net_policy

log = logging.getLogger("jarvis.telegram")
logging.getLogger("httpx").setLevel(logging.WARNING)        # it logs whole addresses, and Telegram's have the token in them

API = "https://api.telegram.org"
FILE = DATA_DIR / "telegram.json"
CODE_LASTS, CODE_TRIES = 600, 5
ANSWER_WITHIN = 300             # seconds a question waits on the phone
TOO_OLD = 600                   # a message from before that is not carried out, because the PC may have been off since
MOST_A_MINUTE = 15
MOST_TEXT = 3900                # Telegram's limit is 4096
MOST_WAITING = 5
ON_THE_PHONE = frozenset({"look", "change", "send"})        # the kinds of question a phone may answer, see file_guard.Ask
_TOKEN = re.compile(r"\d{6,12}:[\w-]{30,50}")
_CODE_LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"            # none that look alike

HELP = ("Write what you need, as in Pronto's window. You can send a photo too.\n\n/stop ends what is running\n/new starts a new conversation\n"
        "/unlink cuts this phone off. Linking it again needs the PC.")


class TelegramError(Exception):
    """Why something with Telegram failed, in words for the user. Never holds the token."""


# ------------------------------------------------------------------ what is kept
def _load() -> dict:
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, FILE)


def not_allowed() -> str:
    """Why Pronto may not use Telegram now, or ""."""
    policy = net_policy.current()
    if policy.offline:
        return "Pronto is offline."
    if policy.pc_only and policy.pc_only_managed:
        return "Your administrator allows requests from this PC only."
    return ""


# ------------------------------------------------------------------ talking to Telegram
class Bot:
    """The few calls Pronto makes, to one fixed address."""

    def __init__(self, token: str) -> None:
        if not _TOKEN.fullmatch(token.strip()):
            raise TelegramError("That is not a bot token. BotFather gives you one that looks like 123456789:AbC\u2026")
        self._token = token.strip()
        self._client = httpx.Client(timeout=40.0, follow_redirects=False)

    def call(self, method: str, **params: Any) -> Any:
        if why := not_allowed():
            raise TelegramError(why)
        try:
            r = self._client.post(f"{API}/bot{self._token}/{method}", json=params)
            said = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise TelegramError(f"Telegram did not answer ({type(e).__name__}).") from None      # the error itself has the address, and so the token
        if not isinstance(said, dict) or not said.get("ok"):
            code = said.get("error_code") if isinstance(said, dict) else r.status_code
            raise TelegramError("Telegram doesn't know this bot token. Copy it again from BotFather." if code in (401, 404) else
                                "Another program is using this bot. Make a new bot for Pronto." if code == 409 else f"Telegram refused ({code}).")
        return said.get("result")

    def photo(self, file_id: str) -> str:
        """A picture the user sent, as base64."""
        path = str((self.call("getFile", file_id=file_id) or {}).get("file_path") or "")
        if not re.fullmatch(r"[\w/.-]{1,200}", path) or ".." in path:
            raise TelegramError("The picture could not be read.")
        try:
            r = self._client.get(f"{API}/file/bot{self._token}/{path}")
        except httpx.HTTPError as e:
            raise TelegramError(f"The picture did not arrive ({type(e).__name__}).") from None
        if r.status_code != 200 or not 0 < len(r.content) <= 10_000_000:
            raise TelegramError("The picture did not arrive, or it is over 10 MB.")
        return base64.b64encode(r.content).decode("ascii")

    def close(self) -> None:
        self._client.close()


def pieces(text: str) -> list[str]:
    """A long answer in parts that Telegram takes, cut at a line end where there is one."""
    out, text = [], text.strip()
    while len(text) > MOST_TEXT:
        cut = text.rfind("\n", MOST_TEXT // 2, MOST_TEXT)
        cut = cut if cut > 0 else MOST_TEXT
        out.append(text[:cut].rstrip())
        text = text[cut:].lstrip("\n")
    return [*out, text] if text else out


def plain(text: str) -> str:
    """An answer without the marks that the window turns into bold text and links, and without a saved password."""
    from openpronto.safety import vault

    text = vault.masked(text)
    text = re.sub(r"^#{1,6} +", "", text, flags=re.M).replace("**", "")
    text = re.sub(r"^(\s*)[*-] +", "\\1\u2022 ", text, flags=re.M)
    text = re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"\1", text)
    return re.sub(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)", r"\1: \2", text)


# ------------------------------------------------------------------ the link
class Link:
    """One linked phone. ``answer(text, images, history, approve, stopped)`` does the work and returns the text for the phone."""

    def __init__(self, answer: Callable[..., str], bot_type: Callable[[str], Any] = Bot) -> None:
        self._answer, self._bot_type = answer, bot_type
        self._lock = threading.RLock()
        self._bot: Any = None
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._code, self._code_until, self._tries = "", 0.0, 0
        self._jobs: queue.Queue = queue.Queue()
        self._times: deque[float] = deque()
        self._question: dict | None = None
        self._cancel = threading.Event()
        self._history: list[dict] = []
        self.problem = self._warning = ""       # shown in the window
        self.busy = False

    # -------------------------------------------------- for the window
    @property
    def user_id(self) -> int:
        n = _load().get("user_id")
        return n if type(n) is int else 0

    @property
    def name(self) -> str:
        return str(_load().get("name") or "")

    @property
    def bot_name(self) -> str:
        return str(_load().get("bot") or "")

    @property
    def code(self) -> str:
        return self._code if time.monotonic() < self._code_until else ""

    @property
    def running(self) -> bool:
        return any(t.is_alive() for t in self._threads) and not self._stop.is_set()

    def connect(self, token: str) -> str:
        """Check the bot token, keep it encrypted and return the code to send from the phone."""
        from openpronto.safety import vault

        bot = self._bot_type(token)
        me = bot.call("getMe") or {}
        self.stop()
        _save({"token": vault._seal(token.strip()), "bot": str(me.get("username") or "")[:64]})
        return self.new_code()

    def new_code(self) -> str:
        """A fresh code. Whoever was linked stays linked until somebody uses it."""
        self._warning = self.problem = ""
        self._code, self._tries = "".join(secrets.choice(_CODE_LETTERS) for _ in range(8)), 0
        self._code_until = time.monotonic() + CODE_LASTS
        self.start()
        return self._code

    def forget(self) -> None:
        """Cut the phone off and delete the token."""
        self.stop()
        self._code, self._history = "", []
        FILE.unlink(missing_ok=True)

    def start(self) -> bool:
        """Begin to listen, when a bot is set up and the network rules allow it."""
        from openpronto.safety import vault

        with self._lock:
            if self.running:
                return True
            sealed = _load().get("token")
            if not sealed or not_allowed() or not (self.user_id or self.code):
                return False
            try:
                self._bot = self._bot_type(vault._open(sealed))
            except Exception:
                self.problem = "The saved bot token can't be read on this PC. Link your phone again."
                return False
            self._stop, self._jobs, self.problem = threading.Event(), queue.Queue(), ""
            self._threads = [threading.Thread(target=run, args=(self._stop, self._bot), name=f"telegram-{run.__name__}", daemon=True) for run in (self._listen, self._work)]
            for t in self._threads:
                t.start()
            return True

    def stop(self) -> None:
        with self._lock:
            self._stop.set()
            self._cancel.set()
            self._jobs.put(None)
            self._answered("deny")

    # -------------------------------------------------- hearing
    def _listen(self, stop: threading.Event, bot: Any) -> None:
        offset, wait = 0, 2
        while not stop.is_set():
            if not_allowed() or not (self.user_id or self.code):       # switched offline while it ran, or the code ran out
                self.stop()
                return
            try:
                for update in bot.call("getUpdates", offset=offset, timeout=25, allowed_updates=["message", "callback_query"]) or []:
                    offset = max(offset, int(update.get("update_id", 0)) + 1)
                    if stop.is_set():
                        return
                    try:
                        self._heard(update, bot)
                    except TelegramError as e:
                        log.warning("Telegram: %s", e)
                    except Exception as e:           # a strange message must not end the link
                        log.warning("a Telegram message was left out: %s", type(e).__name__)
                wait, self.problem = 2, self._warning
            except TelegramError as e:
                self.problem = str(e)
                log.warning("Telegram: %s", e)
                stop.wait(wait)
                wait = min(wait * 2, 60)

    def _heard(self, update: dict, bot: Any) -> None:
        if pressed := update.get("callback_query"):
            self._pressed(pressed, bot)
            return
        msg = update.get("message") or {}
        sender, chat = msg.get("from") or {}, msg.get("chat") or {}
        uid, text = sender.get("id"), str(msg.get("text") or msg.get("caption") or "").strip()
        if type(uid) is not int or sender.get("is_bot") or chat.get("type") != "private" or chat.get("id") != uid:
            return                                  # a group, a channel or another bot
        if uid != self.user_id:
            self._try_code(uid, sender, text, bot)
            return
        if msg.get("forward_origin") or msg.get("forward_date"):
            self._say(bot, "I don't act on forwarded messages, because somebody else wrote them. Tell me in your own words what to do.")
            return
        now = time.monotonic()
        while self._times and now - self._times[0] > 60:
            self._times.popleft()
        if len(self._times) >= MOST_A_MINUTE:
            return
        self._times.append(now)
        command = text.split()[0].lower() if text.startswith("/") else ""
        if command in ("/start", "/help"):
            self._say(bot, HELP)
        elif command == "/stop":
            busy = self.busy
            self._cancel.set()
            self._answered("deny")
            self._say(bot, "Stopping." if busy else "Nothing is running.")
        elif command == "/new":
            self._history = []
            self._say(bot, "New conversation.")
        elif command == "/unlink":
            self._say(bot, "This phone is cut off. To link it again, open Pronto on the PC.")
            threading.Thread(target=self.forget, daemon=True).start()
        elif time.time() - float(msg.get("date") or 0) > TOO_OLD:
            self._say(bot, "I was not running when you sent that, so I left it alone. Send it again if you still want it.")
        elif self._jobs.qsize() >= MOST_WAITING:
            self._say(bot, "I still have several messages to work through. Send this one again later.")
        elif text or msg.get("photo"):
            sizes = [p for p in msg.get("photo") or [] if int(p.get("file_size") or 0) <= 10_000_000]
            self._jobs.put((text or "What is in this picture?", str(sizes[-1].get("file_id")) if sizes else ""))
            if self.busy:
                self._say(bot, "I'll do this next.")
        else:
            self._say(bot, "I can read text and photos here, nothing else yet.")

    def _try_code(self, uid: int, sender: dict, text: str, bot: Any) -> None:
        """Link this account when it sends the code. A stranger gets no answer, not even that the code is wrong."""
        given = re.sub(r"[^A-Z0-9]", "", text.upper().removeprefix("/START"))
        if not self.code or len(given) != 8:
            return
        if not secrets.compare_digest(given, self._code):
            self._tries += 1
            if self._tries >= CODE_TRIES:
                self._code = ""
                self._warning = self.problem = "Somebody sent five wrong codes, so the code was withdrawn. Make a new one."
            return
        self._code, self._history = "", []
        name = " ".join(str(sender.get(k) or "") for k in ("first_name", "last_name")).strip()[:60]
        _save({**_load(), "user_id": uid, "name": name, "since": time.strftime("%Y-%m-%d %H:%M")})
        log.info("a phone was linked through Telegram")
        self._say(bot, f"Linked. I'm Pronto, on your PC.\n\n{HELP}")

    def _say(self, bot: Any, text: str, **more: Any) -> dict:
        """To the linked person only."""
        uid, last = self.user_id, {}
        for part in pieces(text) if uid else []:
            last = bot.call("sendMessage", chat_id=uid, text=part, link_preview_options={"is_disabled": True}, protect_content=False, **more) or {}
        return last

    # -------------------------------------------------- working
    def _work(self, stop: threading.Event, bot: Any) -> None:
        while not stop.is_set():
            job = self._jobs.get()
            if job is None or stop.is_set():
                return
            text, photo = job
            self.busy = True
            self._cancel.clear()
            try:
                images = [bot.photo(photo)] if photo else []
                threading.Thread(target=self._typing, args=(bot,), daemon=True).start()
                said = self._answer(text, images, list(self._history), lambda who, action: self._ask(bot, action), lambda: self._cancel.is_set() or stop.is_set())
                self._history = [*self._history, {"role": "user", "content": text}, {"role": "assistant", "content": said}][-12:]
                if not stop.is_set():
                    self._say(bot, plain(said) or "I have no answer to that.")
            except TelegramError as e:
                self.problem = str(e)
            except Exception as e:
                log.exception("a request from the phone failed")
                try:
                    self._say(bot, f"That failed on the PC ({type(e).__name__}). The Activity page has more.")
                except TelegramError:
                    pass
            finally:
                self.busy = False

    def _typing(self, bot: Any) -> None:
        while self.busy and not self._stop.is_set():
            try:
                bot.call("sendChatAction", chat_id=self.user_id, action="typing")
            except TelegramError:
                return
            time.sleep(4.5)

    # -------------------------------------------------- questions
    def _ask(self, bot: Any, action: str) -> str:
        """"once" or "deny" for one step. What a phone may not decide is refused, and the user is told."""
        from openpronto.safety import file_guard

        text = file_guard.shown(action)
        if getattr(action, "kind", "other") not in ON_THE_PHONE or "gone for good" in getattr(action, "note", ""):
            self._say(bot, f"This needs you at the PC, so I did not do it:\n\n{text[:1500]}")
            return "deny"
        if len(text) > MOST_TEXT - 200:             # a yes must never cover more than was shown
            self._say(bot, "This step is too long to show here in full, so I did not do it. Ask me again at the PC.")
            return "deny"
        key, answered = secrets.token_urlsafe(12), threading.Event()
        self._question = {"key": key, "event": answered, "said": "deny"}
        sent = self._say(bot, f"May I do this?\n\n{text}", reply_markup={"inline_keyboard": [[{"text": "Approve once", "callback_data": f"y{key}"}, {"text": "Deny", "callback_data": f"n{key}"}]]})
        asked = self._question
        in_time = answered.wait(ANSWER_WITHIN)
        self._question = None
        said = asked["said"] if in_time else "deny"
        try:                                        # take the buttons away, so that an old one can't be pressed
            bot.call("editMessageText", chat_id=self.user_id, message_id=sent.get("message_id"),
                     text=f"{'Approved' if said == 'once' else 'Denied' if in_time else 'Nobody answered, so not done'}:\n\n{text}")
        except TelegramError:
            pass
        return said

    def _pressed(self, pressed: dict, bot: Any) -> None:
        if (pressed.get("from") or {}).get("id") != self.user_id or not self.user_id:
            return
        data, asked = str(pressed.get("data") or ""), self._question
        good = asked is not None and len(data) > 1 and secrets.compare_digest(data[1:].encode(), asked["key"].encode())
        if good:
            self._answered("once" if data[0] == "y" else "deny")
        bot.call("answerCallbackQuery", callback_query_id=str(pressed.get("id") or ""), text="" if good else "That question is over.")

    def _answered(self, said: str) -> None:
        asked = self._question
        if asked and not asked["event"].is_set():
            asked["said"] = said
            asked["event"].set()


# ------------------------------------------------------------------ the answer, from the window's own code
class _Signal:
    def __init__(self, fn: Callable[..., None] = lambda *_a: None) -> None:
        self.emit = fn


class _Stopped:
    """What the window's code asks with ``key in self.cancel``."""

    def __init__(self, stopped: Callable[[], bool]) -> None:
        self._stopped = stopped

    def __contains__(self, _key: object) -> bool:
        return self._stopped()

    def __bool__(self) -> bool:
        return self._stopped()


def answer(text: str, images: list[str], history: list[dict], approve: Callable[[str, str], str], stopped: Callable[[], bool]) -> str:
    """Run one request as the window would: same model, same tools, same rules, and it shows on the Activity page."""
    from openpronto.tools import pc_tools
    from openpronto.ui import workspace_ui

    window, said = workspace_ui.WorkspaceWindow, {"text": ""}

    class Host:
        jarvis = None
        _stream_once, _history = window._stream_once, window._history
        cancel = _Stopped(stopped)
        stream_started = busy_changed = stream_chunk = _Signal()
        stream_finished = _Signal(lambda _key, _id, _who, whole: said.update(text=whole))

        def _bot(self, _bot_id: str) -> None:
            return None

        def _chat_background(self, _text: str) -> str:
            return ""

        def _approved(self, who: str, action: str, _key: str) -> str:
            return "deny" if stopped() else approve(who, action)

        def _stream(self, *a: Any, **kw: Any) -> str:
            return window._stream(self, *a, **kw)

    host, message = Host(), {"role": "user", "content": text, "ts": time.time()}
    bot = {"id": "phone", "name": "Pronto", "model": pc_tools.chat_model(), "pc_access": True, "messages": [*history, message]}
    system = "You are Pronto, a helpful assistant. The user writes from their phone, so keep answers short and without tables. They can't see the PC."
    host._stream("phone", bot, system, host._history(bot, group=False), images)
    if stopped():
        return "Stopped."
    return re.sub(r"\n*^\*Activity entries: \d+\.\*$", "", said["text"], flags=re.M).strip()


link = Link(answer)
