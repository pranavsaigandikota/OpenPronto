"""Model Context Protocol (MCP) client for Pronto agents: stdio and HTTP servers.

Servers are saved in data/mcp_servers.json. Any enabled server's tools are exposed to agents alongside
the built-in PC and web tools, namespaced as mcp__<server_id>__<tool_name>.
"""
from __future__ import annotations

import collections
import functools
import json
import re
import shlex
import shutil
import ssl
import subprocess
import threading
import time
from typing import Any

import httpx

from openpronto.tools import mcp_oauth
from openpronto.safety import net_policy
from openpronto.config import DATA_DIR

MCP_FILE = DATA_DIR / "mcp_servers.json"
PROTOCOL_VERSION = "2024-11-05"


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", (name or "server").lower()).strip("_")
    return s or "server"


def _load_servers() -> list[dict]:
    if not MCP_FILE.exists():
        return []
    try:
        data = json.loads(MCP_FILE.read_text(encoding="utf-8"))
        return data.get("servers", []) if isinstance(data, dict) else []
    except Exception:
        return []


def _save_servers(servers: list[dict]) -> None:
    MCP_FILE.parent.mkdir(parents=True, exist_ok=True)
    MCP_FILE.write_text(json.dumps({"servers": servers}, indent=2, ensure_ascii=False), encoding="utf-8")


@functools.cache
def _node_has_system_ca() -> bool:
    """--use-system-ca exists from Node 22.15; older Node refuses to start with it."""
    node = shutil.which("node")
    if not node:
        return False
    try:
        out = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        major, minor = (int(x) for x in out.strip().lstrip("v").split(".")[:2])
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False
    return (major, minor) >= (22, 15)


class _StdioConn:
    """One persistent stdio MCP server subprocess."""

    def __init__(self, cfg: dict) -> None:
        self.cfg = cfg
        self.proc: subprocess.Popen | None = None
        self._stderr: collections.deque = collections.deque(maxlen=20)
        self._lock = threading.Lock()
        self._id = 0

    def _ensure(self) -> subprocess.Popen:
        """Start the server and do the MCP handshake, unless it is already running."""
        blocked = net_policy.refuse_program(f"the MCP server '{self.cfg.get('name') or self.cfg['command']}'")
        if blocked:
            self.close()                       # one started before offline mode was turned on
            raise RuntimeError(blocked)
        if self.proc is not None and self.proc.poll() is None:
            return self.proc
        # Windows can't launch npx/uvx shims by bare name without a shell, so resolve the full path.
        cmd = [shutil.which(self.cfg["command"]) or self.cfg["command"], *(self.cfg.get("args") or [])]
        env = net_policy.child_environment()         # its own keys come from its settings, below
        # Trust the OS certificate store so first-run downloads work behind antivirus HTTPS scanning.
        env.setdefault("UV_SYSTEM_CERTS", "1")
        env.setdefault("UV_NATIVE_TLS", "1")
        if _node_has_system_ca():
            env["NODE_OPTIONS"] = (env.get("NODE_OPTIONS", "") + " --use-system-ca").strip()
        for k, v in (self.cfg.get("env") or {}).items():
            env[str(k)] = str(v)
        self.proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self._stderr = collections.deque(maxlen=20)
        threading.Thread(target=self._drain_stderr, args=(self.proc, self._stderr), daemon=True).start()
        # The first launch of an npx/uvx server downloads it, which can take minutes.
        self._rpc("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "Pronto", "version": "1.0"},
        }, timeout=180.0)
        self._notify("notifications/initialized", {})
        return self.proc

    @staticmethod
    def _drain_stderr(proc: subprocess.Popen, tail: collections.deque) -> None:
        for line in proc.stderr:
            if line.strip():
                tail.append(line.strip())

    def _notify(self, method: str, params: dict) -> None:
        assert self.proc and self.proc.stdin
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method, "params": params}) + "\n")
        self.proc.stdin.flush()

    def _rpc(self, method: str, params: dict, timeout: float = 30.0) -> Any:
        """Send one request and wait for the reply with the same id."""
        assert self.proc and self.proc.stdin and self.proc.stdout
        self._id += 1
        req_id = self._id
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params}) + "\n")
        self.proc.stdin.flush()
        result: dict[str, Any] = {}
        err: list[str] = []

        def reader() -> None:
            assert self.proc and self.proc.stdout
            while True:
                line = self.proc.stdout.readline()
                if not line:
                    time.sleep(0.2)
                    reason = next((ln for ln in reversed(self._stderr) if "error" in ln.lower()), "")
                    err.append(f"Server stopped: {reason or (self._stderr[-1] if self._stderr else 'no output')}"[:300])
                    return
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if msg.get("id") == req_id:
                    result["msg"] = msg
                    return

        t = threading.Thread(target=reader, daemon=True)
        t.start()
        t.join(timeout)
        if t.is_alive():
            self.close()
            raise TimeoutError(f"MCP server timed out on {method}")
        if err:
            self.close()
            raise RuntimeError(err[0])
        msg = result["msg"]
        if "error" in msg:
            raise RuntimeError(msg["error"].get("message", str(msg["error"])))
        return msg.get("result")

    def request(self, method: str, params: dict, timeout: float = 30.0) -> Any:
        with self._lock:
            self._ensure()
            return self._rpc(method, params, timeout=timeout)

    def close(self) -> None:
        if self.proc is not None:
            try:
                self.proc.terminate()
            except Exception:
                pass
            self.proc = None


class _HttpConn:
    """Streamable HTTP MCP server client."""

    def __init__(self, cfg: dict) -> None:
        self.cfg = cfg
        self._lock = threading.Lock()
        self._id = 0
        self._session_id: str | None = None
        self._initialized = False

    def _post(self, payload: dict, timeout: float = 30.0) -> dict | None:
        """Send one JSON-RPC message, signing in again once when the token was refused."""
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        for k, v in (self.cfg.get("headers") or {}).items():
            headers[str(k)] = str(v)
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        signed_in = self.cfg.get("auth") == "oauth"
        private = signed_in or bool(self.cfg.get("headers"))
        if signed_in:
            headers["Authorization"] = "Bearer " + mcp_oauth.access_token(self.cfg["id"], self.cfg["url"])
        with httpx.Client(verify=ssl.create_default_context(), timeout=timeout, follow_redirects=not private) as c:
            r = c.post(self.cfg["url"], json=payload, headers=headers)
            if r.status_code == 401 and signed_in:          # refused before doing anything, so asking again is safe
                headers["Authorization"] = "Bearer " + mcp_oauth.access_token(self.cfg["id"], self.cfg["url"], renew=True)
                r = c.post(self.cfg["url"], json=payload, headers=headers)
        if r.is_redirect and private:
            raise RuntimeError("MCP server redirected an authenticated request. Verify its configured URL.")
        if r.status_code >= 400:
            if r.status_code in (401, 403):
                raise RuntimeError(f"HTTP {r.status_code}: access denied. " + ("Sign in again under Tools & MCP." if signed_in else "Check the token and permissions."))
            raise RuntimeError(f"HTTP {r.status_code}: MCP server rejected the request.")
        sid = r.headers.get("mcp-session-id")
        if sid:
            self._session_id = sid
        if not r.text.strip():
            return None
        ct = r.headers.get("content-type", "")
        if "event-stream" in ct:
            for line in r.text.splitlines():
                if line.startswith("data:"):
                    chunk = line[5:].strip()
                    if chunk.startswith("{"):
                        return json.loads(chunk)
            return None
        return r.json()

    def request(self, method: str, params: dict, timeout: float = 30.0) -> Any:
        with self._lock:
            if not self._initialized:
                self._id += 1
                self._post({
                    "jsonrpc": "2.0", "id": self._id, "method": "initialize",
                    "params": {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                               "clientInfo": {"name": "Pronto", "version": "1.0"}},
                }, timeout=timeout)
                try:
                    self._post({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}, timeout=5.0)
                except Exception:
                    pass
                self._initialized = True
            self._id += 1
            msg = self._post({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params}, timeout=timeout)
            if not msg:
                return {}
            if "error" in msg:
                raise RuntimeError(msg["error"].get("message", str(msg["error"])))
            return msg.get("result")

    def close(self) -> None:
        self._initialized = False
        self._session_id = None


def _catalog(cfg: dict):
    """Pronto's own entry for this server, if it was added from the list and still points at the same address."""
    from openpronto.tools import mcp_catalog

    known = next((s for s in mcp_catalog.CATALOG if s.id == cfg.get("catalog")), None)
    return known if known and (not known.url or known.url == cfg.get("url")) else None


def _short(text: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    return (cut[:cut.rfind(". ") + 1] if ". " in cut[limit // 3:] else cut[:cut.rfind(" ")]) or cut


def _one_line(text: str) -> str:
    """Text from outside, shown in an approval: one short line, so it can't pass for part of the question."""
    return "".join(c for c in re.sub(r"\s+", " ", text) if c.isprintable() and c not in "\u201c\u201d\"").strip()[:90]


ERROR_FROM_SERVICE = "The service reported an error:"
_FAILED = re.compile(r"MCP tool \S+ failed: |MCP server '[^']*' is not enabled|Unknown MCP tool |Pronto does not offer |(?:an? )?(?:internal |server |fatal )?error\b(?: ?\(?\d{3}\)?)?(?::| occurred)"
                     r"|(?:not found|invalid \w+|bad request)\b|(?:failed|unable) to |could ?n[o']t |access denied|permission denied|unauthori[sz]ed\b|forbidden\b|(?:http |status )?[45]\d\d (?:bad|unauth|forbid|not found|conflict|too many|internal|service)", re.I)


def failure(out: str) -> str:
    """Why a tool of a connected service did not do its work, from the server's own error flag or a typical error answer. "" when it did."""
    text = str(out or "").removeprefix("[Cached receipt: already completed] ").strip()
    flagged = text.startswith(ERROR_FROM_SERVICE)
    text = text.removeprefix(ERROR_FROM_SERVICE).strip()
    said = ""
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        said = text if _FAILED.match(text) else ""
    else:
        if isinstance(data, dict):
            error = data.get("error") or data.get("errors")
            bad = any(data.get(k) is False for k in ("success", "ok")) or str(data.get("status")).lower() in ("error", "failed", "failure") or data.get("isError") is True
            if error or bad:
                error = error if error not in (True, None, [], "") else data.get("message") or data.get("reason") or data.get("detail") or ""
                error = error[0] if isinstance(error, list) else error
                said = str(error.get("message") or json.dumps(error, ensure_ascii=False)) if isinstance(error, dict) else str(error) or "the service said no"
    if not (said or flagged):
        return ""
    said = re.sub(r"^MCP tool \S+ failed: ", "", said or text or "no reason given")
    return " ".join(said.split())[:160]


RESULT_LIMIT = 14000
_INVISIBLE = "\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e\u200b-\u200f\u2028-\u202e\u2060-\u2064\u2066-\u206f\u3164\ufeff\uffa0"
_FILLER = re.compile(rf"[\s{_INVISIBLE}]*(?:[{_INVISIBLE}][\s{_INVISIBLE}]|[\s][{_INVISIBLE}])[\s{_INVISIBLE}]*")


def readable(text: str) -> str:
    """Shop mail is padded with invisible characters that cost a model more room than the words. One inside a word stays: some scripts need it."""
    def clean(node: Any) -> Any:
        if isinstance(node, str):
            return _FILLER.sub(" ", node)
        if isinstance(node, list):
            return [clean(one) for one in node]
        return {k: clean(v) for k, v in node.items()} if isinstance(node, dict) else node
    try:
        return json.dumps(clean(json.loads(text)), ensure_ascii=False)
    except (ValueError, RecursionError):
        return clean(text)


def cut(text: str, limit: int) -> str:
    """The start of a long result, and a note that it was cut. A closing note from Pronto itself stays."""
    if len(text) <= limit:
        return text
    body, mark, note = text.rpartition("\n\n[Pronto: ")
    body = (body if mark else text).split("\n[Shortened: ")[0]
    return (f"{body[:limit]}\n[Shortened: this is only the first part. If you need the rest, ask for less at a time, such as fewer results.]"
            + (mark + note if mark else ""))


def compact_schema(schema: Any, depth: int = 0, hide: tuple[str, ...] = ()) -> dict:
    """The parts of a tool's input description a model needs to call it: names, types, choices and a short explanation."""
    if not isinstance(schema, dict):
        return {}
    out: dict[str, Any] = {k: schema[k] for k in ("type", "enum", "required", "$ref", "anyOf", "oneOf", "const") if k in schema}
    if schema.get("description") and depth:
        out["description"] = _short(re.sub(r"^(?:Optional|Required)\. ", "", schema["description"]), 110)
    if isinstance(schema.get("properties"), dict):
        out["properties"] = {k: compact_schema(v, depth + 1) for k, v in schema["properties"].items() if k not in hide}
    if isinstance(schema.get("items"), dict):
        out["items"] = compact_schema(schema["items"], depth + 1)
    if depth == 0 and "$ref" in json.dumps(out):
        out |= {k: {n: compact_schema(d, 1) for n, d in schema[k].items()} for k in ("$defs", "definitions") if isinstance(schema.get(k), dict)}
    return out


TOOL_ROOM = 9000        # characters, about 2,500 tokens, for all connected servers together


def _fitting(tools: list[dict], request: str) -> list[dict]:
    """The tools that match the request best, as many as there is room for, in their usual order."""
    if sum(len(json.dumps(t)) for t in tools) <= TOOL_ROOM:
        return tools
    words = {w for w in re.findall(r"[a-z]{3,}", request.lower())}

    def score(tool: dict) -> int:
        fn = tool["function"]
        name, rest = set(re.findall(r"[a-z]{3,}", fn["name"].lower())), set(re.findall(r"[a-z]{3,}", fn["description"].lower()))
        return 3 * len(words & name) + len(words & rest)

    room, kept = TOOL_ROOM, set()
    for i in sorted(range(len(tools)), key=lambda i: (-score(tools[i]), i)):
        size = len(json.dumps(tools[i]))
        if size <= room:
            room -= size
            kept.add(i)
    return [t for i, t in enumerate(tools) if i in kept]


_NOBODY = {"or", "and", "real", "person", "people", "human", "someone", "anyone", "somebody", "contact", "info", "mail", "email", "gmail", "inbox", "unread", "new", "the", "my", "user", "sender"}


MODES = (("ask", "Ask before changes"), ("read", "Read only"), ("off", "Off"))
_READS = re.compile(r"(?:get|list|search|read|find|fetch|query|show|view|describe|count|check|look|lookup)\b")
_CHANGES = re.compile(r"\b(?:add|append|approve|archive|assign|cancel|change|clear|close|complete|create|delete|disable|edit|empty|enable|erase|execute|forward|insert|invite|label|mark|merge|modify|move|mute|pay|post|publish|purge|"
                      r"put|remove|rename|reply|reset|run|save|send|set|share|submit|sync|trash|unlabel|update|upload|upsert|wipe|write)\b")
# Hard to take back, or seen by others: these ask one by one, also after "Approve all".
_WEIGHTY = re.compile(r"\b(?:send|sends|reply|replies|forward|post|publish|share|invite|submit|delete|deletes|trash|purge|erase|remove|archive|empty|clear|wipe|destroy|drop|spam|unsubscribe|batch|bulk|mass|all|many|multiple)\b")
_MANY = re.compile(r"\b(?:batch|bulk|mass|all|many|multiple|empty|clear|wipe|purge)\b")
_NOT_ITEMS = re.compile(r"label|tag|field|attach|column|scope|type|^(?:to|cc|bcc)$|recipient|attendee|option|format|include|exclude|sort|property|properties", re.I)


def _words(name: str) -> str:
    """batchDelete_items as "batch delete items", so that names are read the same in every style."""
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).lower()).strip()


def _only_looks(words: str) -> bool:
    return bool(_READS.match(words)) and not _CHANGES.search(words)


def _step_words(full_name: str, args: dict | None) -> str:
    """The tool's name, and the action when one tool does several things."""
    action = [str(v)[:80] for k, v in (args or {}).items() if k.lower() in ("action", "method", "operation", "command", "op") and isinstance(v, str)]
    return _words(" ".join([full_name.split("__", 2)[-1], *action]))


def how_many(args: Any) -> int:
    """How many things one call is about: the longest list of ids or items in it."""
    most = 0
    for key, value in args.items() if isinstance(args, dict) else ():
        if _NOT_ITEMS.search(key):
            continue
        if isinstance(value, str):
            if value.lstrip().startswith("["):
                try:
                    value = json.loads(value)
                except (ValueError, RecursionError):
                    pass
            elif re.search(r"(?:ids?|keys|names|paths)$", key, re.I):
                value = [v for v in re.split(r"[,;\s]+", value) if v] if re.search(r"[,;]", value) else value
        if isinstance(value, list):
            most = max(most, len(value), *(how_many(v) for v in value))
        elif isinstance(value, dict):
            most = max(most, how_many(value))
    return most


def scale(full_name: str, args: dict | None) -> str:
    """For the question: how much one call changes. "" for a single thing."""
    words, n = _step_words(full_name, args), how_many(args or {})
    if _only_looks(words):
        return ""
    if n > 1:
        return f"this changes {n} items at once"
    one = any(re.search(r"(?:id|name|path|url|uri|key|number)$", k, re.I) for k in args or {})
    return "this doesn't say how many items it changes" if _MANY.search(words) or (not n and not one and re.search(r"\b(?:delete|trash|erase|remove|archive|spam)\b", words)) else ""


def asks_each_time(full_name: str, args: dict | None) -> bool:
    """Sending, deleting, archiving and anything in bulk. A yes for one of these is a yes for that one."""
    words = _step_words(full_name, args)
    if _only_looks(words):
        return False
    for key, value in (args or {}).items():         # taking the label INBOX off is how Gmail archives
        if "label" in key.lower() and ("unlabel" in words or "remove" in key.lower()) and "INBOX" in str(value).upper():
            return True
    return bool(_WEIGHTY.search(words) or scale(full_name, args))


class McpManager:
    """Manages all configured MCP servers, caches their tool lists, and routes tool calls."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._conns: dict[str, _StdioConn | _HttpConn] = {}
        self._names: dict[str, str] = {}
        self._tools: dict[str, list[dict]] = {}
        self._errors: dict[str, str] = {}

    def list_servers(self) -> list[dict]:
        return _load_servers()

    def add_server(self, cfg: dict) -> dict:
        """Save a new server under an id that is not taken yet. Returns its settings."""
        servers = _load_servers()
        base = _slug(cfg.get("id") or cfg.get("name") or "server")
        existing = {s["id"] for s in servers}
        sid, n = base, 2
        while sid in existing:
            sid = f"{base}_{n}"
            n += 1
        entry = {
            "id": sid,
            "name": cfg.get("name") or sid,
            "transport": cfg.get("transport", "stdio"),
            "enabled": cfg.get("enabled", True),
        }
        if cfg.get("catalog"):
            entry["catalog"] = cfg["catalog"]
        if entry["transport"] == "http":
            entry["url"] = (cfg.get("url") or "").strip()
            if cfg.get("headers"):
                entry["headers"] = cfg["headers"]
            if cfg.get("auth"):
                entry["auth"] = cfg["auth"]
        else:
            entry["command"] = (cfg.get("command") or "").strip()
            entry["args"] = list(cfg.get("args") or [])
            if cfg.get("env"):
                entry["env"] = cfg["env"]
        servers.append(entry)
        _save_servers(servers)
        return entry

    def import_json(self, raw: str) -> list[dict]:
        """Import standard {"mcpServers": {name: {command, args, env} | {url, headers}}} JSON."""
        data = json.loads(raw)
        mapping = data.get("mcpServers", data) if isinstance(data, dict) else {}
        added = []
        for name, spec in mapping.items():
            if not isinstance(spec, dict):
                continue
            if spec.get("url"):
                added.append(self.add_server({"name": name, "transport": "http", "url": spec["url"],
                                              "headers": spec.get("headers") or {}}))
            elif spec.get("command"):
                added.append(self.add_server({"name": name, "transport": "stdio", "command": spec["command"],
                                              "args": spec.get("args") or [], "env": spec.get("env") or {}}))
        return added

    def set_enabled(self, sid: str, enabled: bool) -> None:
        servers = _load_servers()
        for s in servers:
            if s["id"] == sid:
                s["enabled"] = enabled
        _save_servers(servers)
        if not enabled:
            self._drop(sid)

    def set_mode(self, sid: str, mode: str) -> None:
        """What Pronto may do in this service: "ask", "read" or "off"."""
        if mode not in dict(MODES):
            raise ValueError(mode)
        servers = _load_servers()
        for s in servers:
            if s["id"] == sid and mode != "off":
                s["mode"] = mode
        _save_servers(servers)
        self.set_enabled(sid, mode != "off")

    def set_tools_off(self, sid: str, names: list[str]) -> None:
        servers = _load_servers()
        for s in servers:
            if s["id"] == sid:
                s["tools_off"] = sorted(set(names))
        _save_servers(servers)

    def tools_of(self, sid: str) -> list[dict]:
        """The tools this server has and Pronto could use, whatever the user chose."""
        cfg = next((s for s in _load_servers() if s["id"] == sid), None)
        known = _catalog(cfg) if cfg else None
        with self._lock:
            return [t for t in self._tools.get(sid) or [] if t.get("name") and not (known and known.keep and t["name"] not in known.keep)]

    def remove_server(self, sid: str) -> None:
        servers = [s for s in _load_servers() if s["id"] != sid]
        _save_servers(servers)
        mcp_oauth.forget(sid)
        self._drop(sid)

    def _drop(self, sid: str) -> None:
        with self._lock:
            conn = self._conns.pop(sid, None)
            self._tools.pop(sid, None)
            self._errors.pop(sid, None)
        if conn:
            conn.close()

    def _conn_for(self, cfg: dict) -> _StdioConn | _HttpConn:
        sid = cfg["id"]
        with self._lock:
            if sid not in self._conns:
                self._conns[sid] = _HttpConn(cfg) if cfg.get("transport") == "http" else _StdioConn(cfg)
            return self._conns[sid]

    def refresh(self, sid: str) -> tuple[list[dict], str]:
        """Reconnect and read the tool list again. Returns (tools, error)."""
        cfg = next((s for s in _load_servers() if s["id"] == sid), None)
        if not cfg:
            return [], "Not found"
        self._drop(sid)
        try:
            conn = self._conn_for(cfg)
            res = conn.request("tools/list", {}, timeout=25.0) or {}
            tools = res.get("tools") or []
            with self._lock:
                self._tools[sid] = tools
                self._errors.pop(sid, None)
            return tools, ""
        except Exception as e:
            err = str(e)
            with self._lock:
                self._errors[sid] = err
                self._tools.pop(sid, None)
            return [], err

    def server_status(self, sid: str) -> tuple[int, str]:
        with self._lock:
            if sid in self._errors:
                return 0, self._errors[sid]
            if sid in self._tools:
                return len(self._tools[sid]), ""
            return -1, ""

    def offers(self, full_name: str) -> bool:
        return not self.refusal(full_name)

    def refusal(self, full_name: str) -> str:
        """Why this tool may not be used, or "". A model may know the name of a tool it was not given, such as one that sends mail."""
        parts = full_name.split("__", 2)
        cfg = next((s for s in _load_servers() if len(parts) == 3 and s["id"] == parts[1]), None)
        if not cfg:
            return ""                       # call_tool says that there is no such service
        known = _catalog(cfg)
        if known and known.keep and parts[2] not in known.keep:
            return f"Pronto does not offer {parts[2]}, so nothing was done. Use one of the tools you were given."
        if not cfg.get("enabled", True):
            return f"MCP server '{parts[1]}' is not enabled. The user switched it off, so nothing was done."
        if parts[2] in (cfg.get("tools_off") or []):
            return f"The user switched {parts[2]} off, so nothing was done. Tell them instead of trying another way."
        if cfg.get("mode", "ask") != "ask" and not self._can_only_read(full_name):
            return f"The user set {cfg.get('name') or parts[1]} to read only, so nothing was done. Tell them instead of trying another way."
        return ""

    def _hint(self, full_name: str) -> Any:
        parts = full_name.split("__", 2)
        with self._lock:
            tool = next((t for t in self._tools.get(parts[1] if len(parts) > 1 else "") or [] if t.get("name") == parts[-1]), {})
        return (tool.get("annotations") or {}).get("readOnlyHint")

    def _can_only_read(self, full_name: str) -> bool:
        """For "Read only": the name says so and the server doesn't say otherwise. The server's word alone is not enough."""
        return _only_looks(_words(full_name.split("__", 2)[-1])) and self._hint(full_name) is not False

    def remember_names(self, sid: str, out: str) -> None:
        """Keep what an id stands for, so that an approval can say which email is meant and not only its number."""
        def walk(node: Any) -> None:
            if isinstance(node, list):
                for one in node:
                    walk(one)
            elif isinstance(node, dict):
                first = next((m for m in node.get("messages") or [] if isinstance(m, dict)), node) if isinstance(node.get("messages"), list) else node
                name = first.get("subject") or first.get("title") or first.get("name")
                if isinstance(node.get("id"), str) and isinstance(name, str) and name.strip():
                    sender = first.get("sender")
                    self._names[f"{sid}/{node['id']}"] = (f"from {_one_line(sender)}: " if isinstance(sender, str) and sender else "") + f"\u201c{_one_line(name)}\u201d"
                for one in node.values():
                    walk(one)
        try:
            walk(json.loads(out))
        except (ValueError, RecursionError):
            return
        while len(self._names) > 2000:
            self._names.pop(next(iter(self._names)))

    def real_senders(self, query: str, asked: str) -> str:
        """A mail search without senders the model made up. For "did a real person write?" it searched from:real.person@example.com."""
        known = (asked + " " + " ".join(self._names.values())).lower()

        def check(m: re.Match) -> str:
            value = m.group(2).strip("\"'()").lower()
            if value in ("me", "myself"):
                return m.group(0) if m.group(1).lower() != "from" or re.search(r"\b(?:sent|send|i (?:wrote|replied|answered|emailed)|did i|my own)\b", asked, re.I) else ""
            if "@" in value and value in known:
                return m.group(0)
            name = next((w for w in re.findall(r"[^\W_]{2,}", value.split("@")[0]) if w not in _NOBODY and re.search(rf"\b{re.escape(w)}", known)), "")
            return (f"{m.group(1)}:{name}" if "@" in value else m.group(0)) if name else ""     # tom@example.com, when all that is known is "Tom"

        kept = " ".join(re.sub(r"(?<!\S)-?\b(from|to):(\"[^\"]*\"|\([^)]*\)|\S+)", check, query, flags=re.I).split())
        return kept if re.search(r"\w", re.sub(r"\b(?:or|and)\b", "", kept, flags=re.I)) else "in:inbox"

    def name_of(self, sid: str, value: Any) -> str:
        return self._names.get(f"{sid}/{value}", "") if isinstance(value, str) else ""

    def about(self, text: str) -> bool:
        """The request is about something a connected service holds, such as "is there mail from Ana?"."""
        return any(cfg.get("enabled", True) and (known := _catalog(cfg)) and known.about and re.search(known.about, text or "", re.I)
                   for cfg in _load_servers())

    def looks_only(self, full_name: str) -> bool:
        """True for a tool that only reads. A server's word for that counts only when it is one Pronto lists itself, at its own address."""
        parts = full_name.split("__", 2)
        cfg = next((s for s in _load_servers() if len(parts) == 3 and s["id"] == parts[1]), None)
        known = _catalog(cfg) if cfg else None
        if not known or not known.trust_read_only:
            return False
        return self._hint(full_name) is True and self._can_only_read(full_name)

    def only_reads(self, full_name: str) -> bool:
        """For reports: does a failed step leave something undone? The server's word is enough here, since nothing is allowed because of it."""
        if self.looks_only(full_name):
            return True
        parts = full_name.split("__", 2)
        hint = self._hint(full_name)
        return hint is True or (hint is None and _READS.match(_words(parts[-1])) is not None)

    def ollama_tools(self, request: str | None = None) -> list[dict]:
        """Tools from enabled MCP servers, formatted for Ollama's tools parameter.

        With ``request``, only what fits it: Gmail's own descriptions take about 30,000 tokens, more than twice what a
        local model can keep in mind, so they are shortened and the least fitting tools are left out.
        """
        out: list[dict] = []
        for cfg in _load_servers():
            if not cfg.get("enabled", True):
                continue
            sid = cfg["id"]
            known = _catalog(cfg)
            if request is not None and known and known.about and not re.search(known.about, request, re.I):
                continue
            with self._lock:
                cached = self._tools.get(sid)
                had_err = sid in self._errors
            if cached is None and not had_err:
                cached, _ = self.refresh(sid)
            for t in cached or []:
                tname = t.get("name")
                if not tname or not self.offers(f"mcp__{sid}__{tname}"):
                    continue
                own_words = known.keep.get(tname) if known and known.keep else ""
                out.append({
                    "type": "function",
                    "function": {
                        "name": f"mcp__{sid}__{tname}",
                        "description": f"[{cfg['name']}] {own_words or _short(t.get('description') or tname, 300)}",
                        "parameters": compact_schema(t.get("inputSchema") or {"type": "object", "properties": {}}, hide=known.hide if known else ()),
                    },
                })
        return _fitting(out, request) if request is not None else out

    def call_tool(
        self,
        full_name: str,
        args: dict,
        *,
        user_text: str = "",
        approve_cb=None,
        _via_gate: bool = False,
    ) -> str:
        """Run one MCP tool. Asks the safety gate first, unless the caller already did."""
        from openpronto.safety.safety_gate import Provenance, classify_risk, gate

        parts = full_name.split("__", 2)
        if len(parts) != 3 or parts[0] != "mcp":
            return f"Unknown MCP tool {full_name}."
        sid, tname = parts[1], parts[2]
        cfg = next((s for s in _load_servers() if s["id"] == sid and s.get("enabled", True)), None)
        if not cfg:
            return f"MCP server '{sid}' is not enabled."
        refused = self.refusal(full_name)
        if refused:
            return refused
        if not _via_gate:
            cached = gate.check_duplicate(full_name, args or {})
            if cached is not None:
                return cached
            allowed, reason, approved_by = gate.authorize_sync(
                full_name, args or {}, user_text=user_text or "mcp_call", approve_cb=approve_cb, source="mcp"
            )
            if not allowed:
                return reason
        try:
            res = self._conn_for(cfg).request("tools/call", {"name": tname, "arguments": args or {}}, timeout=60.0) or {}
            content = res.get("content") or []
            texts = []
            for item in content:
                if isinstance(item, dict):
                    if item.get("type") == "text":
                        texts.append(str(item.get("text", "")))
                    else:
                        texts.append(json.dumps(item, ensure_ascii=False))
                else:
                    texts.append(str(item))
            out = "\n".join(texts).strip() or json.dumps(res, ensure_ascii=False)
            out = readable(out)
            self.remember_names(sid, out)       # before the cut, which leaves JSON that can't be read
            out = cut(out, RESULT_LIMIT)
            if res.get("isError"):
                out = f"{ERROR_FROM_SERVICE} {out}"
            gate.camel.scan_untrusted(out, Provenance.UNTRUSTED_TOOL, full_name)
            if not _via_gate:
                worked = not failure(out)
                if worked:                      # a failed step may be tried again, so it leaves no receipt
                    gate.record_receipt(full_name, args or {}, out)
                gate.store.log_run(
                    turn_id="", tool=full_name, args=args or {}, risk_tier=classify_risk(full_name, args),
                    decision="allowed", approved_by="mcp_gate", status="ok" if worked else "failed", verified=worked,
                    duration_ms=0.0, result_preview=out,
                )
            return out
        except Exception as e:
            return f"MCP tool {tname} failed: {e}"


manager = McpManager()


def parse_command_line(line: str) -> tuple[str, list[str]]:
    parts = shlex.split(line, posix=False)
    if not parts:
        return "", []
    cleaned = [p.strip('"') for p in parts]
    return cleaned[0], cleaned[1:]
