"""Enforced offline mode for the whole OpenPronto process.

If each call site had to ask "is the network allowed?", any module that forgot to ask could still reach the
internet. This module installs one Python audit hook instead. While the policy is offline it refuses every DNS
lookup, TCP connection, UDP send and listening socket that is not on this PC or on an explicitly trusted host,
whichever library made the call. Audit hooks cannot be removed once installed. asyncio on Windows connects
without raising an audit event, so its proactor is guarded separately.

A second rule is on unless the user turns it off: requests come from this PC only (``pc_only``). Pronto then opens no port that
another device could reach, whether or not it is offline, and the phone page does not start.

What decides the policy, strongest first:

1. ``%ProgramData%\\OpenPronto\\policy.json`` (``/etc/openpronto/policy.json`` elsewhere), written by an administrator.
2. Locked down mode (``modes.py``).
3. The user's own switch, ``data/network_policy.json``.

Anything unreadable fails closed: the policy becomes offline and says why.

Limits: the hook covers this Python process. Child processes (PowerShell, MCP servers,
browsers) and Ollama are separate programs, so tools that start them are refused at the tool layer, and
an administrator who needs a hard boundary should add an OS firewall rule. See docs/OFFLINE_AND_ADMIN.md.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
import socket
import sys
import threading
import time
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from openpronto.config import DATA_DIR, _env

log = logging.getLogger("jarvis.netpolicy")



def _admin_policy_file() -> Path:
    """The administrator's file. One written for the app's old name, BuddyAI, still counts."""
    if sys.platform != "win32":
        new, old = Path("/etc/openpronto/policy.json"), Path("/etc/buddyai/policy.json")
    else:
        base = Path(os.environ.get("ProgramData") or r"C:\ProgramData")
        new, old = base / "OpenPronto" / "policy.json", base / "BuddyAI" / "policy.json"
    # The old one wins while it exists: any user can create a new folder in ProgramData, and with it could switch a policy off.
    return old if old.exists() else new


ADMIN_POLICY_FILE = _admin_policy_file()
USER_POLICY_FILE = DATA_DIR / "network_policy.json"
AUDIT_FILE = DATA_DIR / "network_audit.jsonl"
AUDIT_MAX_BYTES = 1_000_000
_POLICY_KEYS = {"offline": bool, "trusted_hosts": list, "allow_shell_offline": bool, "mode": str, "pc_only": bool}


class OfflineBlocked(ConnectionRefusedError):
    """Raised instead of opening a connection. An OSError, so network libraries report it as a failed connection."""


@dataclass(frozen=True)
class NetworkPolicy:
    """What this process may connect to, and who decided it."""
    offline: bool = False
    reason: str = ""
    managed: bool = False                      # set by an administrator; the user cannot change it
    trusted_hosts: tuple[str, ...] = ()        # reachable while offline, e.g. a LAN Ollama host
    allow_shell_offline: bool = False          # PowerShell and MCP programs can open their own connections
    mode: str = ""                             # setup mode an administrator requires, or ""
    pc_only: bool = True                       # nothing outside this PC can send Pronto a request
    pc_only_managed: bool = False              # an administrator requires that


def _read(path: Path) -> dict[str, Any] | None:
    """The policy at ``path``; None when there is no file. Raises ValueError when it exists but is not valid."""
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return None
    except OSError as e:
        raise ValueError(f"cannot read {path}: {e}") from e
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    for key, value in data.items():
        if key not in _POLICY_KEYS:
            raise ValueError(f"unknown setting {key!r} in {path}")   # a typo must not silently weaken a policy
        if not isinstance(value, _POLICY_KEYS[key]):
            raise ValueError(f"{key!r} in {path} must be a {_POLICY_KEYS[key].__name__}")
    if data.get("mode", "") not in ("", "open", "custom", "developer", "regulated"):
        raise ValueError(f"unknown mode {data['mode']!r} in {path}")
    if not all(isinstance(h, str) and h.strip() for h in data.get("trusted_hosts", [])):
        raise ValueError(f"'trusted_hosts' in {path} must be a list of host names, addresses or networks")
    return data


def resolve(admin_file: Path, user_file: Path, regulated: bool = False, mode_error: str = "") -> NetworkPolicy:
    """Combine the policy sources. Pure, so every precedence rule can be tested."""
    def wants(path: Path) -> bool | None:
        try:
            return (_read(path) or {}).get("pc_only")
        except ValueError:
            return True             # unreadable: stay closed

    admin, user = wants(admin_file), wants(user_file)
    return replace(_resolve(admin_file, user_file, regulated, mode_error), pc_only=bool(admin) or user is not False, pc_only_managed=bool(admin))


def _resolve(admin_file: Path, user_file: Path, regulated: bool, mode_error: str) -> NetworkPolicy:
    """Strongest source first; any file that can't be trusted means offline."""
    try:
        admin = _read(admin_file)
    except ValueError as e:
        return NetworkPolicy(True, f"The administrator policy is not valid, so Pronto stays offline ({e}).", managed=True)
    try:
        user = _read(user_file) or {}
        user_error = ""
    except ValueError as e:
        user, user_error = {}, str(e)
    if admin is not None:
        # An administrator's file is the only source of exceptions. A user may still choose to be stricter.
        hosts, shell = tuple(admin.get("trusted_hosts", ())), bool(admin.get("allow_shell_offline", False))
        mode = str(admin.get("mode", ""))
        if admin.get("offline", False):
            return NetworkPolicy(True, "Offline mode is set by your administrator.", True, hosts, shell, mode)
        if regulated or mode == "regulated":
            return NetworkPolicy(True, "Locked down mode is offline.", True, hosts, shell, mode)
        if user.get("offline") or user_error or mode_error:
            return NetworkPolicy(True, user_error or mode_error or "You turned on offline mode.", False, hosts, shell, mode)
        return NetworkPolicy(False, "", False, hosts, shell, mode)
    hosts, shell = tuple(user.get("trusted_hosts", ())), bool(user.get("allow_shell_offline", False))
    if regulated:
        return NetworkPolicy(True, "Locked down mode is offline.", True, hosts, False)
    if user_error:
        return NetworkPolicy(True, f"Your network settings are not valid, so Pronto stays offline ({user_error}).")
    if mode_error:
        return NetworkPolicy(True, mode_error, False, hosts, shell)
    if user.get("offline"):
        return NetworkPolicy(True, "You turned on offline mode.", False, hosts, shell)
    return NetworkPolicy(False, "", False, hosts, shell)


_current = NetworkPolicy(True, "The network policy has not loaded yet.")   # closed until reload() succeeds
_loaded = False
_installed = False
_lock = threading.RLock()
_guard = threading.local()          # set while this module itself resolves or logs
_resolved: dict[str, set[str]] = {}
_last_logged: dict[tuple[str, str], float] = {}


def current() -> NetworkPolicy:
    """The policy in force. Scripts that never call install() still get the real policy at their first question."""
    return _current if _loaded else reload()


def offline() -> bool:
    return current().offline


def reload() -> NetworkPolicy:
    global _current, _loaded
    with _lock:
        try:
            from openpronto.safety.modes import mode_manager

            regulated, mode_error = mode_manager.chosen_regulated(), mode_manager.load_error
        except Exception as e:
            log.exception("setup mode unavailable")
            regulated, mode_error = False, f"The setup mode could not be read, so Pronto stays offline ({e})."
        _current = resolve(ADMIN_POLICY_FILE, USER_POLICY_FILE, regulated, mode_error)
        _resolved.clear()
        _loaded = True
        if _current.offline:
            # Native download helpers do not go through Python sockets; these make them give up on their own.
            os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", OLLAMA_NO_CLOUD="1")
        else:
            for key in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "OLLAMA_NO_CLOUD"):
                os.environ.pop(key, None)
        return _current


def set_user_offline(on: bool) -> tuple[bool, str]:
    """The switch in Settings. Returns (changed, message)."""
    if current().managed and not on:
        return False, _current.reason
    try:
        data = _read(USER_POLICY_FILE) or {}
    except ValueError:
        data = {}
    data["offline"] = bool(on)
    _save_user(data)
    if on:
        return True, "Offline mode is on. Restart Pronto to close connections that were already open."
    return (True, "Offline mode is off.") if not _current.offline else (False, _current.reason)


def _save_user(data: dict[str, Any]) -> None:
    USER_POLICY_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = USER_POLICY_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, USER_POLICY_FILE)
    from openpronto.safety import audit

    audit.record("network rules", ", ".join(f"{k}={v}" for k, v in sorted(data.items())), "changed", path=USER_POLICY_FILE.with_name("audit.jsonl"))
    reload()


def set_pc_only(on: bool) -> tuple[bool, str]:
    """The "Requests from this PC only" switch. Returns (changed, message)."""
    if current().pc_only_managed and not on:
        return False, "Your administrator allows requests from this PC only."
    try:
        data = _read(USER_POLICY_FILE) or {}
    except ValueError as e:
        return False, f"Your network settings can't be read, so nothing was changed ({e})."
    data["pc_only"] = bool(on)
    _save_user(data)
    phone = sys.modules.get("openpronto.phone.phone_chat")
    if on and phone is not None:
        phone.stop_phone_chat()         # it may be running from when this was off
    return True, ("Pronto now takes requests from this PC only." if on else
                  "Your own devices can now reach Pronto through Tailscale, with the phone link and its token. Restart Pronto to start the phone page.")


# ------------------------------------------------------------------ decisions
def _host_text(host: Any) -> str:
    if isinstance(host, (bytes, bytearray)):
        host = bytes(host).decode("ascii", "replace")
    return str(host or "").strip().strip("[]").split("%")[0].rstrip(".").lower()


def _address(host: str):
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return None
    return getattr(ip, "ipv4_mapped", None) or ip


def host_allowed(host: Any, policy: NetworkPolicy | None = None) -> bool:
    """True when ``host`` may be contacted under ``policy``."""
    p = policy or current()
    if not p.offline:
        return True
    name = _host_text(host)
    if name == "localhost":
        return True
    ip = _address(name)
    if ip is not None and ip.is_loopback:
        return True
    for trusted in p.trusted_hosts:
        t = _host_text(trusted)
        if name and name == t:
            return True
        if ip is None:
            continue
        try:
            if ip in ipaddress.ip_network(t, strict=False):
                return True
        except ValueError:
            if str(ip) in _addresses_of(t):
                return True
    return False


def _addresses_of(name: str) -> set[str]:
    """Addresses of a trusted host name, so connecting to what it resolved to is allowed."""
    if name not in _resolved:
        previous, _guard.busy = getattr(_guard, "busy", False), True
        try:
            _resolved[name] = {info[4][0] for info in socket.getaddrinfo(name, None)}
        except OSError:
            return set()
        finally:
            _guard.busy = previous
    return _resolved[name]


def url_allowed(url: str) -> bool:
    if not offline():
        return True
    text = (url or "").strip()
    host = urlsplit(text if "://" in text else f"//{text}").hostname
    return bool(host) and host_allowed(host)


# ------------------------------------------------------------------ addresses on this PC and in the home network
_HOME_NAMES = (".local", ".localhost", ".localdomain", ".internal", ".intranet", ".lan", ".home", ".home.arpa", ".corp", ".private")
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _inside(ip) -> bool:
    """True for an address that is not out on the internet: this PC, the home network, link-local, multicast, reserved."""
    if ip.version == 6:
        carried = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None) or (
            ipaddress.ip_address(int(ip) & 0xFFFFFFFF) if ip in _NAT64 else None)
        if carried is not None:
            return _inside(carried)
        if ip.is_site_local:
            return True
    return not ip.is_global or ip.is_multicast or ip.is_reserved


def _numbers(host: str):
    """The address behind 2130706433, 0x7f.1 or 127.1, which a browser and Windows accept too. None when ``host`` is a name."""
    parts = host.split(".")
    if len(parts) > 4 or not all(re.fullmatch(r"0x[0-9a-f]*|[0-9]+", p) for p in parts):
        return None
    if any(re.fullmatch(r"0[0-9]+", p) for p in parts):
        return ipaddress.ip_address(0)              # octal for some programs, decimal for others: never taken for a public one
    values = [int(p[2:] or "0", 16) if p.startswith("0x") else int(p) for p in parts]
    room = 256 ** (5 - len(parts))
    if any(v > 255 for v in values[:-1]) or values[-1] >= room:
        return ipaddress.ip_address(0)
    return ipaddress.ip_address(sum(v * 256 ** (3 - i) for i, v in enumerate(values[:-1])) + values[-1])


def local_host(host: Any) -> bool:
    """True when ``host``, however it is spelled, is this PC or something in the user's own network. Looks nothing up."""
    name = unicodedata.normalize("NFKC", unquote(_host_text(host))).replace("\u3002", ".").strip("[]").split("%")[0].rstrip(".").lower()
    ip = _address(name) or _numbers(name)
    if ip is not None:
        return _inside(ip)
    return "." not in name or name.endswith(_HOME_NAMES)


def local_url(url: str) -> bool:
    """Same for a web address. One that can't be read, or that programs read in different ways, counts as local."""
    text = re.sub(r"[\t\r\n]", "", (url or "").strip())
    for reading in {text, text.replace("\\", "/")}:
        try:
            host = urlsplit(reading if "://" in reading else f"//{reading}").hostname
        except ValueError:
            return True
        if not host or local_host(host):
            return True
    return False


def _lookup(host: str) -> list[str]:
    return list(dict.fromkeys(str(info[4][0]) for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)))


def where_it_leads(host: str) -> tuple[list[str], bool]:
    """The addresses a host name stands for right now, and whether any of them is on this PC or in the user's own network."""
    try:
        found = _lookup(_host_text(host))
    except (OSError, UnicodeError):
        found = []
    return found, local_host(host) or any(_inside(ipaddress.ip_address(a.split("%")[0])) for a in found)


_WEB_TARGET = re.compile(r"^(?:https?|ftp|wss?|mailto|ms-windows-store)[:]|^www\.", re.I)


def is_web_target(target: str) -> bool:
    return bool(_WEB_TARGET.match((target or "").strip()))


def is_remote_model(model: Any) -> bool:
    """Ollama can list models that run on ollama.com. They look local but send the conversation out."""
    if isinstance(model, dict):
        if model.get("remote_host") or model.get("remote_model"):
            return True
        model = model.get("name") or model.get("model")
    tag = str(model or "").lower().rpartition(":")[2]
    return tag == "cloud" or tag.endswith("-cloud")


def refuse(what: str, target: str = "", *, always: bool = False) -> str:
    """"" when ``what`` may go ahead, else a sentence for the user. The refusal is recorded."""
    if not offline() and not always:
        return ""
    _record("tool", f"{what} {target}".strip())
    return f"Blocked: {what} needs the network and Pronto is offline. {_current.reason}".strip()


def refuse_program(what: str) -> str:
    """For tools that start another program, whose own connections this process cannot see."""
    if not offline() or current().allow_shell_offline:
        return ""
    _record("program", what)
    return (f"Blocked: {what} starts a separate program that could reach the network, and Pronto is offline. "
            f"{_current.reason}").strip()


# "TOKENIZERS_PARALLELISM", "GIT_AUTHOR_NAME" and "SSH_AUTH_SOCK" are ordinary, so whole parts of a name count, not any few letters in it.
_SECRET_NAME = re.compile(
    r"SECRET|PASSW(?:OR)?D|PASSPHRASE|CREDENTIAL|COOKIE|(?:TOKENS?|KEYS?|BEARER|JWT)(?![A-Z])|(?<![A-Z])(?:O?AUTH2?|PASS|PAT)(?![A-Z])|_PWD(?![A-Z])", re.I)
_ORDINARY = re.compile(r"SSH_AUTH_SOCK|\w*MAX_TOKENS", re.I)
_SECRET_VALUE = re.compile(r"^(?:sk-|gh[opsur]_|github_pat_|glpat-|hf_|nvapi-|xox[a-z]-|AIza|AKIA)[\w-]{12,}$")
_LOGIN_IN_ADDRESS = re.compile(r"^[\w+.-]+://[^\s/@]*:[^\s/@]+@")


def child_environment() -> dict[str, str]:
    """The environment for a program that runs with the user's rights: Pronto's own, without what looks like a key, token or password.

    ``PRONTO_PASS_ENV`` names variables to pass on all the same, such as ``GH_TOKEN,NPM_TOKEN``.
    """
    wanted = {n.upper() for n in re.split(r"[\s,;]+", _env("PASS_ENV", "")) if n}

    def secret(name: str, value: str) -> bool:
        if _ORDINARY.fullmatch(name):
            return False
        login = _LOGIN_IN_ADDRESS.match(value) and not name.upper().endswith("_PROXY")       # behind a proxy nothing works without it
        return bool(_SECRET_NAME.search(name) or _SECRET_VALUE.match(value.strip()) or login)

    return {k: v for k, v in os.environ.items() if k.upper() in wanted or not secret(k, v)}


def check_model(model: Any) -> None:
    """Raise when ``model`` would leave this PC while offline."""
    if offline() and is_remote_model(model):
        _record("model", str(model))
        raise OfflineBlocked(f"{model} runs on ollama.com, and Pronto is offline. Choose a model installed on this PC.")


# ------------------------------------------------------------------ audit trail
def _record(kind: str, target: str) -> None:
    now = time.time()
    key = (kind, target)
    if now - _last_logged.get(key, 0.0) < 10.0:   # a retry loop should not fill the disk
        return
    if len(_last_logged) > 500:
        _last_logged.clear()
    _last_logged[key] = now
    line = json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(now)), "blocked": kind,
                       "target": target[:300], "reason": _current.reason}, ensure_ascii=False)
    try:
        with _lock:
            AUDIT_FILE.parent.mkdir(parents=True, exist_ok=True)
            if AUDIT_FILE.exists() and AUDIT_FILE.stat().st_size > AUDIT_MAX_BYTES:
                os.replace(AUDIT_FILE, AUDIT_FILE.with_suffix(".1.jsonl"))
            with AUDIT_FILE.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        from openpronto.safety import audit

        audit.record("refused", kind, "blocked", target, AUDIT_FILE.with_name("audit.jsonl"))
    except OSError:
        pass            # a full disk must not turn a refusal into a crash or an allowed connection


def _deny(kind: str, target: str) -> None:
    _guard.busy = True
    try:
        _record(kind, target)
    finally:
        _guard.busy = False
    raise OfflineBlocked(f"Offline mode blocked {kind} to {target}. {_current.reason}")


def _from_outside(sock: Any, address: Any) -> bool:
    """A server socket that another device could connect to."""
    if not isinstance(address, tuple) or len(address) < 2 or getattr(sock, "type", None) != socket.SOCK_STREAM:
        return False
    host = _host_text(address[0])
    ip = _address(host)
    # Port 0 on every address is also the local end of an outgoing connection, so it only counts with a real port.
    return host != "localhost" and not (ip is not None and ip.is_loopback) and address[1] != 0


def _refuse_port(address: tuple) -> None:
    _guard.busy = True
    try:
        _record("listening socket", f"{address[0] or '*'}:{address[1]}")
    finally:
        _guard.busy = False
    raise OfflineBlocked("Pronto takes requests from this PC only, so it did not open a port to other devices. Settings has the switch.")


def _guard_listen() -> None:
    """Listening raises no audit event, and a socket bound to port 0 gets its real port only then, so check it here."""
    listen = socket.socket.listen

    def guarded_listen(self, *args):
        try:
            address = self.getsockname()
        except OSError:
            address = None              # not bound yet: the system refuses or picks an address, checked below
        if address is not None:
            check(self, address)
        listen(self, *args)
        if address is None or address[1] == 0:
            try:
                check(self, self.getsockname())
            except OfflineBlocked:
                self.close()
                raise

    def check(sock: Any, address: Any) -> None:
        if not isinstance(address, tuple) or len(address) < 2 or address[1] == 0:
            return
        if _current.pc_only and _from_outside(sock, address):
            _refuse_port(address)
        if _current.offline and not host_allowed(address[0]):
            _deny("listening socket", f"{address[0] or '*'}:{address[1]}")

    socket.socket.listen = guarded_listen


def _hook(event: str, args: tuple) -> None:
    """The audit hook: raises ``OfflineBlocked`` for a socket event the policy refuses."""
    if event == "socket.bind" and _current.pc_only and len(args) > 1 and not getattr(_guard, "busy", False) and _from_outside(args[0], args[1]):
        _refuse_port(args[1])
    if not event.startswith(("socket.", "os.startfile", "webbrowser.")) or not _current.offline or getattr(_guard, "busy", False):
        return
    if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        address = args[1] if len(args) > 1 else None
        if isinstance(address, tuple) and address and not host_allowed(address[0]):
            _deny("connection", f"{address[0]}:{address[1] if len(address) > 1 else ''}")
    elif event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"):
        host = args[0] if args else None
        if host and _host_text(host) != _host_text(socket.gethostname()) and _address(_host_text(host)) is None and not host_allowed(host):
            _deny("DNS lookup", _host_text(host))
    elif event == "socket.bind":
        address = args[1] if len(args) > 1 else None
        # Port 0 is the ordinary local end of an outgoing connection, which is checked when it connects.
        if isinstance(address, tuple) and len(address) > 1 and address[1] != 0 and not host_allowed(address[0]):
            _deny("listening socket", f"{address[0] or '*'}:{address[1]}")
    elif event in ("os.startfile", "webbrowser.open"):
        target = str(args[0]) if args else ""
        if is_web_target(target) and not url_allowed(target):
            _deny("browser", target)


def _guard_proactor() -> None:
    """asyncio on Windows connects with ConnectEx, which raises no audit event, so check at the proactor itself."""
    if sys.platform != "win32":
        return
    from asyncio.windows_events import IocpProactor

    connect, sendto = IocpProactor.connect, IocpProactor.sendto

    def check(address: Any) -> None:
        if _current.offline and isinstance(address, tuple) and address and not host_allowed(address[0]):
            _deny("connection", f"{address[0]}:{address[1] if len(address) > 1 else ''}")

    def guarded_connect(self, conn, address):
        check(address)
        return connect(self, conn, address)

    def guarded_sendto(self, conn, buf, flags=0, addr=None):
        check(addr)
        return sendto(self, conn, buf, flags, addr)

    IocpProactor.connect, IocpProactor.sendto = guarded_connect, guarded_sendto


def install() -> NetworkPolicy:
    """Load the policy and start enforcing it. Safe to call more than once."""
    global _installed
    with _lock:
        policy = reload()
        if not _installed:
            sys.addaudithook(_hook)
            _guard_proactor()
            _guard_listen()
            _installed = True
    if policy.offline:
        log.info("offline mode: %s", policy.reason)
    return policy
