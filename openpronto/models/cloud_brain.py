"""Optional free cloud brain (any OpenAI-compatible API), off until the user adds a key.

Speaks Ollama's chat format on both sides so callers don't change: messages and tools go in as Ollama sends
them, and chunks come back shaped like Ollama's /api/chat stream. Requests with images never go to the cloud,
and any cloud failure before the first word falls back to the local model.
"""
from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import AsyncIterator, Iterator

import httpx

from openpronto.safety import net_policy
from openpronto.config import DATA_DIR, LLM
from openpronto.models import compute

log = logging.getLogger("jarvis.cloud")
CLOUD_FILE = DATA_DIR / "cloud.json"


@dataclass(frozen=True)
class Provider:
    """An OpenAI-compatible service that can be chosen as the cloud brain."""
    id: str
    name: str
    base_url: str
    model: str
    signup_url: str
    key_hint: str


PROVIDERS: tuple[Provider, ...] = (
    Provider("nvidia", "NVIDIA (free)", "https://integrate.api.nvidia.com/v1",
             "nvidia/nemotron-3.5-lightning-30b-a3b", "https://build.nvidia.com", "nvapi-…"),
    Provider("openrouter", "OpenRouter (free models)", "https://openrouter.ai/api/v1",
             "nvidia/nemotron-3.5-lightning:free", "https://openrouter.ai/keys", "sk-or-…"),
    Provider("gemini", "Google Gemini (free tier)", "https://generativelanguage.googleapis.com/v1beta/openai",
             "gemini-3.8-flash", "https://aistudio.google.com/apikey", "AIza…"),
    Provider("custom", "Other OpenAI-compatible service", "", "", "", "API key"),
)


class CloudError(RuntimeError):
    """The cloud provider refused or failed. The message can be shown to the user."""
    pass


def provider(pid: str) -> Provider:
    return next((p for p in PROVIDERS if p.id == pid), PROVIDERS[0])


def settings() -> dict:
    try:
        cfg = json.loads(CLOUD_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    p = provider(cfg.get("provider", "nvidia"))
    return {
        "enabled": bool(cfg.get("enabled", False)),
        "provider": p.id,
        "api_key": cfg.get("api_key", ""),
        "model": cfg.get("model") or p.model,
        "base_url": (cfg.get("base_url") or p.base_url).rstrip("/"),
        "keep_private": cfg.get("keep_private") is not False,
    }


def save(**changes) -> dict:
    cfg = settings()
    if "provider" in changes and changes["provider"] != cfg["provider"]:
        p = provider(changes["provider"])
        cfg.update(model=p.model, base_url=p.base_url)
    cfg.update(changes)
    CLOUD_FILE.parent.mkdir(parents=True, exist_ok=True)
    CLOUD_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return cfg


def active() -> bool:
    from openpronto.safety.modes import mode_manager

    if net_policy.offline() or not mode_manager.policy().network_cloud_allowed:
        return False
    cfg = settings()
    return cfg["enabled"] and bool(cfg["api_key"] and cfg["base_url"] and cfg["model"])


def label() -> str:
    cfg = settings()
    return f"{cfg['model']} (cloud)"


# ---------------------------------------------------------------- what may leave, and a log of what did
STAYS_HERE = "This chat holds text from your files, mail, notes or services."
STAYED_LINE = "*Answered on this PC: this chat holds text from your files, mail, notes or services.*"
_NOTES = ("Notes from earlier in this chat:\n", "From earlier chats and what you know about the user", "From earlier in this chat and from past chats", "From earlier jobs like this one on this PC")
_OPEN_TOOLS = {"web_search": "web results", "read_webpage": "web pages", "calculate": "", "run_code": "", "pc_status": "facts about this PC", "use_skill": "", "open_app_or_url": "", "write_file": "", "make_folder": "",
               "computer_task": "", "plan_fullstack_app": ""}
stayed = False          # the last reply of Pronto's own chat was kept on this PC although a cloud model is on


def private_kinds(messages: list[dict]) -> list[str]:
    """The kinds of private text that can be seen from the messages themselves."""
    found = []
    for m in messages:
        name = str(m.get("tool_name") or "")
        if m.get("role") == "tool" and name not in _OPEN_TOOLS:
            found.append("mail or a connected service" if name.startswith("mcp__") else "library passages" if name == "search_library" else "text from files or this PC")
        if m.get("role") in ("system", "user") and any(phrase in str(m.get("content") or "") for phrase in _NOTES):
            found.append("notes")
    return list(dict.fromkeys(found))


def kinds(messages: list[dict]) -> list[str]:
    """What kinds of content a request holds, for the log. Never the content."""
    talk = [m for m in messages if m.get("role") in ("user", "assistant") and not m.get("tool_calls")]
    found = ["your message"] + (["earlier messages of the chat"] if len(talk) > 1 else [])
    found += [_OPEN_TOOLS[n] for m in messages if m.get("role") == "tool" and _OPEN_TOOLS.get(n := str(m.get("tool_name") or ""))]
    return list(dict.fromkeys([*found, *private_kinds(messages)]))


def keeps_private() -> bool:
    return settings()["keep_private"]


def main_chat_stays(messages: list[dict]) -> bool:
    """Whether this request of Pronto's own chat is answered here because it holds private text. That chat also runs without the window."""
    global stayed
    from openpronto.tools.pc_tools import main_chat

    before = any(m.get("_outside") for m in messages) and not main_chat.follows_window      # the window knows which answers those were
    notes = "notes" in private_kinds([m for m in messages if m.get("role") != "tool"])
    stayed = keeps_private() and (main_chat.private or before or notes)
    return stayed


def _main_chat_private() -> bool:
    from openpronto.tools.pc_tools import main_chat
    return main_chat.private


def _log(body: dict, held: list[str]) -> None:
    """One line in Activity before a request leaves: when, to whom, how much and what kind."""
    from openpronto.chat.activity import activity

    cfg = settings()
    size = sum(len(m.get("content") or "") + sum(len(c["function"]["arguments"]) for c in m.get("tool_calls") or []) for m in body["messages"])
    activity().sent(provider(cfg["provider"]).name if cfg["provider"] != "custom" else cfg["base_url"].split("//")[-1].split("/")[0], cfg["model"], size, held)


def _has_images(messages: list[dict]) -> bool:
    return any(m.get("images") for m in messages)


# ---------------------------------------------------------------- format conversion
def _shareable(message: dict) -> str:
    """The text of a message without the part that must stay on this PC (window titles, activity, screen notes)."""
    text, private = message.get("content") or "", message.get("_hide_from_cloud")
    return text.replace(private, "(what is on the user's screen is not shared with you)") if private else text


def _to_openai(messages: list[dict]) -> list[dict]:
    """Ollama-style messages as OpenAI ones, giving each tool call the id its result must refer to."""
    out: list[dict] = []
    pending: list[str] = []
    for m in messages:
        role = m.get("role")
        if role == "assistant" and m.get("tool_calls"):
            calls = []
            for i, c in enumerate(m["tool_calls"]):
                fn = c.get("function") or {}
                args = fn.get("arguments")
                cid = f"call_{len(out)}_{i}"
                pending.append(cid)
                calls.append({"id": cid, "type": "function", "function": {
                    "name": fn.get("name", ""),
                    "arguments": args if isinstance(args, str) else json.dumps(args or {})}})
            out.append({"role": "assistant", "content": m.get("content") or "", "tool_calls": calls})
        elif role == "tool":
            content = str(m.get("content", ""))
            if pending:
                out.append({"role": "tool", "tool_call_id": pending.pop(0), "content": content})
            else:
                out.append({"role": "user", "content": f"Tool result ({m.get('tool_name', 'tool')}):\n{content}"})
        elif role in ("system", "user", "assistant"):
            out.append({"role": role, "content": _shareable(m)})
    return out


def _body(messages: list[dict], tools: list[dict] | None, options: dict | None) -> dict:
    cfg = settings()
    opts = options or {}
    body = {"model": cfg["model"], "messages": _to_openai(messages), "stream": True,
            "temperature": opts.get("temperature", LLM.temperature)}
    if opts.get("num_predict"):
        body["max_tokens"] = opts["num_predict"]
    if tools:
        body["tools"] = tools
    return body


class _Assembler:
    """Turns OpenAI SSE deltas into Ollama-shaped chunks."""

    def __init__(self) -> None:
        self.calls: dict[int, dict] = {}
        self.finish = ""

    def feed(self, line: str) -> dict | None:
        line = line.strip()
        if not line.startswith("data:"):
            return None
        data = line[5:].strip()
        if data == "[DONE]":
            return None
        try:
            evt = json.loads(data)
        except ValueError:
            return None
        if evt.get("error"):
            raise CloudError(str(evt["error"])[:300])
        choice = (evt.get("choices") or [{}])[0]
        delta = choice.get("delta") or {}
        self.finish = choice.get("finish_reason") or self.finish
        for tc in delta.get("tool_calls") or []:
            slot = self.calls.setdefault(tc.get("index", len(self.calls)), {"name": "", "arguments": ""})
            fn = tc.get("function") or {}
            slot["name"] += fn.get("name") or ""
            slot["arguments"] += fn.get("arguments") or ""
        text = delta.get("content") or ""
        return {"message": {"role": "assistant", "content": text}, "done": False} if text else None

    def final(self) -> dict:
        calls = []
        for _, c in sorted(self.calls.items()):
            try:
                args = json.loads(c["arguments"] or "{}")
            except ValueError:
                args = {}
            calls.append({"function": {"name": c["name"], "arguments": args}})
        msg = {"role": "assistant", "content": ""}
        if calls:
            msg["tool_calls"] = calls
        return {"message": msg, "done": True, "done_reason": "length" if self.finish == "length" else "stop"}


def _request_parts(messages, tools, options) -> tuple[str, dict, dict]:
    cfg = settings()
    headers = {"Authorization": f"Bearer {cfg['api_key']}", "Content-Type": "application/json"}
    return f"{cfg['base_url']}/chat/completions", headers, _body(messages, tools, options)


def _status_error(code: int, text: str) -> CloudError:
    if code in (401, 403):
        return CloudError("The cloud API key was rejected.")
    if code == 429:
        return CloudError("The free cloud limit is used up for now.")
    return CloudError(f"Cloud error {code}: {text[:200]}")


def stream(messages: list[dict], tools: list[dict] | None = None, options: dict | None = None, held: list[str] | None = None) -> Iterator[dict]:
    """Blocking stream of Ollama-shaped chunks from the cloud. Raises CloudError on failure."""
    url, headers, body = _request_parts(messages, tools, options)
    asm = _Assembler()
    _log(body, held or kinds(messages))
    try:
        with httpx.Client(timeout=httpx.Timeout(120.0, connect=10.0)) as c:
            with c.stream("POST", url, headers=headers, json=body) as r:
                if r.status_code != 200:
                    raise _status_error(r.status_code, r.read().decode(errors="replace"))
                for line in r.iter_lines():
                    chunk = asm.feed(line)
                    if chunk:
                        yield chunk
    except httpx.HTTPError as e:
        log.warning("cloud request failed: %s", e)
        raise CloudError("Couldn't reach the cloud brain.") from e
    yield asm.final()


async def astream(messages: list[dict], tools: list[dict] | None = None,
                  options: dict | None = None) -> AsyncIterator[dict]:
    url, headers, body = _request_parts(messages, tools, options)
    asm = _Assembler()
    _log(body, kinds(messages) + (["text from files, mail or services"] if _main_chat_private() else []))
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=10.0)) as c:
            async with c.stream("POST", url, headers=headers, json=body) as r:
                if r.status_code != 200:
                    raise _status_error(r.status_code, (await r.aread()).decode(errors="replace"))
                async for line in r.aiter_lines():
                    chunk = asm.feed(line)
                    if chunk:
                        yield chunk
    except httpx.HTTPError as e:
        log.warning("cloud request failed: %s", e)
        raise CloudError("Couldn't reach the cloud brain.") from e
    yield asm.final()


NO_OLLAMA = ("I can't reach Ollama, the program that runs the model. Open Ollama from the Start menu, then ask again. "
             "If it isn't installed, get it from ollama.com.")
GET_MODEL = "Open Tools & MCP and press Benchmark PC & recommend to download one."


class ReplyError(RuntimeError):
    """Ollama is running but could not turn the model's reply into an answer, for example because of a malformed tool call."""


# Ollama answers with 400, as if the request were wrong, when the model wrote a tool call that is not valid JSON.
_GARBLED = re.compile(r"invalid arguments in call|valid JSON arguments|parsing tool call|invalid character .{1,12} looking for", re.I)


def _reason(raw: bytes) -> str:
    try:
        return str(json.loads(raw).get("error") or "")[:300]
    except (ValueError, AttributeError):
        return raw.decode("utf-8", "replace")[:300]


def _local_stream(body: dict) -> Iterator[dict]:
    """Ollama's reply. If the engine stops before the first word, repair the placement and ask again."""
    from openpronto.models.fit import fitter

    net_policy.check_model(body.get("model"))
    model = str(body.get("model") or "")
    for attempt in range(3):
        sent, started = fitter.apply(body), False
        try:
            for chunk in _local_once(sent):
                msg = chunk.get("message") or {}
                started = started or bool(msg.get("content") or msg.get("tool_calls") or msg.get("thinking"))
                yield chunk
                if chunk.get("done"):
                    fitter.finished(model, chunk, sent.get("options"))
            return
        except (ReplyError, ConnectionResetError) as e:
            again = fitter.failed(model, str(e))
            if started or not again or attempt == 2:
                raise e if isinstance(e, ReplyError) else ReplyError(str(e)) from e
            log.warning("the engine did not answer (%s); trying again", e)


def _local_once(body: dict) -> Iterator[dict]:
    req = urllib.request.Request(f"{LLM.host.rstrip('/')}/api/chat", data=json.dumps(compute.final(body)).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        resp = urllib.request.urlopen(req, timeout=300)
    except urllib.error.HTTPError as e:
        why = _reason(e.read()) or f"HTTP {e.code}"
        if e.code == 404:
            why = f"{why}. {GET_MODEL}"
        raise (ReplyError if e.code >= 500 or _GARBLED.search(why) else RuntimeError)(why) from e
    except urllib.error.URLError as e:
        if isinstance(e.reason, ConnectionRefusedError) and not isinstance(e.reason, net_policy.OfflineBlocked):
            raise RuntimeError(NO_OLLAMA) from e
        raise
    with resp:
        for line in resp:
            if line.strip():
                chunk = json.loads(line)
                if chunk.get("error"):
                    raise ReplyError(str(chunk["error"])[:300])
                yield chunk


def chat_stream(body: dict, use_cloud: bool) -> Iterator[dict]:
    """Ollama /api/chat body in, Ollama-shaped chunks out. Cloud first when asked; local if the cloud fails
    before saying anything. A {"fallback": reason} chunk marks the switch. ``body["_held"]`` names private content that
    the caller knows of and that can't be seen from the messages, such as an earlier answer about a file."""
    held = list(body.get("_held") or [])
    body = {k: v for k, v in body.items() if not k.startswith("_")}
    if use_cloud and not _has_images(body.get("messages", [])) and keeps_private() and (held or private_kinds(body.get("messages", []))):
        yield {"fallback": STAYS_HERE}
    elif use_cloud and not _has_images(body.get("messages", [])):
        started = False
        try:
            for chunk in stream(body["messages"], body.get("tools"), body.get("options"), list(dict.fromkeys(kinds(body["messages"]) + held))):
                started = True
                yield chunk
            return
        except CloudError as e:
            if started:
                raise
            log.warning("cloud brain failed, using local model: %s", e)
            yield {"fallback": str(e)}
    yield from _local_stream(body)


def test() -> str:
    """One tiny request. Returns "" when it works, else a plain error."""
    try:
        text = "".join((c.get("message") or {}).get("content", "")
                       for c in stream([{"role": "user", "content": "Reply with just: ok"}], options={"num_predict": 20}))
        return "" if text.strip() else "The cloud brain answered with nothing. Try another model."
    except CloudError as e:
        return str(e)
