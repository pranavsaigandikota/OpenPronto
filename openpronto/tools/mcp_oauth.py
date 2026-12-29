"""Browser sign-in for MCP servers that need an account, such as Gmail.

Follows the MCP authorization rules: find out from the server who handles its sign-in, open that page in the user's own
browser, and receive the answer on a local address. Pronto never sees the password. The resulting tokens are encrypted for
this Windows account and only ever sent to the server they were issued for.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import ssl
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from openpronto.safety import net_policy
from openpronto.config import DATA_DIR
from openpronto.system import platform_utils

TOKEN_FILE = DATA_DIR / "mcp_signins.json"
WAIT_SECONDS = 300
_lock = threading.RLock()            # the file
_renewing = threading.Lock()         # held while a server is asked, so never by the window


class SignInError(RuntimeError):
    """A message that can be shown to the user as it is."""


# ------------------------------------------------------------------ storage
def _dpapi(data: bytes, protect: bool) -> bytes:
    """Encrypt or decrypt with the key Windows keeps for this account."""
    if not platform_utils.WINDOWS:
        raise OSError(platform_utils.NO_KEYCHAIN)
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    crypt, kernel = ctypes.WinDLL("crypt32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    source, out = Blob(len(data), ctypes.create_string_buffer(data, len(data))), Blob()
    call = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    if not call(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(out)):       # 1: never show a window
        raise OSError(ctypes.get_last_error(), "Windows could not protect the sign-in")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        kernel.LocalFree(ctypes.cast(out.data, ctypes.c_void_p))


def _read_all(path: Path | None = None) -> dict[str, str]:
    try:
        data = json.loads((path or TOKEN_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_all(data: dict[str, str]) -> None:
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = TOKEN_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, TOKEN_FILE)


def load(sid: str) -> dict[str, Any] | None:
    with _lock:
        sealed = _read_all().get(sid)
    if not sealed:
        return None
    try:
        return json.loads(_dpapi(base64.b64decode(sealed), False))
    except (OSError, ValueError):
        return None         # copied from another PC or account: sign in again


def save(sid: str, record: dict[str, Any]) -> None:
    sealed = base64.b64encode(_dpapi(json.dumps(record).encode(), True)).decode()
    with _lock:
        _write_all({**_read_all(), sid: sealed})


def forget(sid: str) -> None:
    with _lock:
        data = _read_all()
        if data.pop(sid, None) is not None:
            _write_all(data)


def move(old: str, new: str) -> None:
    with _lock:
        data = _read_all()
        if old in data:
            data[new] = data.pop(old)
            _write_all(data)


# ------------------------------------------------------------------ discovery
def _client() -> httpx.Client:
    return httpx.Client(verify=ssl.create_default_context(), timeout=20.0, follow_redirects=False)


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}".lower()


def _https(url: Any, what: str) -> str:
    if not isinstance(url, str) or urlsplit(url).scheme != "https" or not urlsplit(url).netloc:
        raise SignInError(f"The server gave an unsafe address for its {what}, so Pronto stopped.")
    return url


def _get_json(client: httpx.Client, url: str) -> dict[str, Any] | None:
    if not net_policy.url_allowed(url):
        raise SignInError(net_policy.refuse("signing in", url))
    try:
        r = client.get(url, headers={"Accept": "application/json"})
        data = r.json() if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def discover(server_url: str, client: httpx.Client | None = None) -> dict[str, Any]:
    """Who handles the sign-in for this MCP server, and where."""
    _https(server_url, "MCP server")
    client = client or _client()
    parts = urlsplit(server_url)
    root, path = _origin(server_url), parts.path.rstrip("/")
    places = []
    try:
        r = client.post(server_url, json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                        headers={"Accept": "application/json, text/event-stream"})
        named = re.search(r'resource_metadata="([^"]+)"', r.headers.get("www-authenticate", ""))
        if r.status_code == 401 and named and _origin(named[1]) == root:
            places.append(named[1])
    except httpx.HTTPError:
        pass
    places += [f"{root}/.well-known/oauth-protected-resource{path}", f"{root}/.well-known/oauth-protected-resource"]
    resource = next((d for d in (_get_json(client, p) for p in dict.fromkeys(places)) if d and d.get("authorization_servers")), None)
    if not resource and (_get_json(client, f"{root}/.well-known/oauth-authorization-server") or {}).get("issuer", "").rstrip("/") == root:
        resource = {"authorization_servers": [root]}        # the older way: the server itself is the sign-in service, as with Jira
    if not resource:
        raise SignInError("This server does not say how to sign in, so Pronto can't connect to it this way.")
    named = str(resource.get("resource") or server_url)
    if _origin(named) != root:
        raise SignInError("The server's sign-in details belong to a different address, so Pronto stopped.")
    issuer = _https(resource["authorization_servers"][0], "sign-in page").rstrip("/")
    i_root, i_path = _origin(issuer), urlsplit(issuer).path.rstrip("/")
    for at in (f"{i_root}/.well-known/oauth-authorization-server{i_path}", f"{i_root}/.well-known/openid-configuration{i_path}",
               f"{issuer}/.well-known/openid-configuration"):
        meta = _get_json(client, at)
        if meta and meta.get("authorization_endpoint") and meta.get("token_endpoint"):
            break
    else:
        raise SignInError("Pronto could not find the sign-in page for this server.")
    if str(meta.get("issuer", "")).rstrip("/") != issuer:
        raise SignInError("The sign-in page does not match the one the server named, so Pronto stopped.")
    if "S256" not in (meta.get("code_challenge_methods_supported") or []):
        raise SignInError("This sign-in page lacks a protection that Pronto requires (PKCE).")
    return {
        "resource": named, "issuer": issuer,
        "authorize": _https(meta["authorization_endpoint"], "sign-in page"), "token": _https(meta["token_endpoint"], "sign-in service"),
        "register": _https(meta["registration_endpoint"], "sign-in service") if meta.get("registration_endpoint") else "",
        "scopes": [s for s in resource.get("scopes_supported") or [] if isinstance(s, str)],
    }


def read_client_file(path: str | Path) -> dict[str, str]:
    """The client id and secret from the file Google Cloud lets you download for a Desktop app."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raise SignInError("That file could not be read. Choose the .json file you downloaded from Google Cloud.") from None
    if isinstance(data, dict) and "web" in data and "installed" not in data:
        raise SignInError("That file is for a Web application. In Google Cloud, create the client as a Desktop app and download its file.")
    inner = data.get("installed") if isinstance(data, dict) else None
    if not isinstance(inner, dict) or not inner.get("client_id"):
        raise SignInError("That file has no Desktop app client in it. Choose the .json file you downloaded from Google Cloud.")
    return {"client_id": str(inner["client_id"]), "client_secret": str(inner.get("client_secret") or "")}


# ------------------------------------------------------------------ sign in
_DONE_PAGE = ("<!doctype html><meta charset=utf-8><title>Pronto</title><body style='font:18px system-ui;margin:15vh auto;max-width:28em'>"
              "<p>{}</p>")


def _listen() -> tuple[HTTPServer, dict[str, str]]:
    """Open a one-time local address for the answer of the sign-in page."""
    got: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        timeout = 2         # a browser may open a connection and send nothing on it

        def do_GET(self) -> None:           # noqa: N802
            parts = urlsplit(self.path)
            if parts.path != "/callback":   # the browser also asks for an icon
                self.send_error(404)
                return
            if not got:
                got.update({k: v[0] for k, v in parse_qs(parts.query).items()})
            text = "You can close this tab and go back to Pronto." if "code" in got else "The sign-in was not completed. Go back to Pronto to try again."
            body = _DONE_PAGE.format(text).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_a: Any) -> None:       # the address holds the one-time code: never log it
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.timeout = 0.5
    return server, got


def _token_request(client: httpx.Client, url: str, form: dict[str, str]) -> dict[str, Any]:
    if not net_policy.url_allowed(url):
        raise SignInError(net_policy.refuse("signing in", url))
    try:
        r = client.post(url, data=form, headers={"Accept": "application/json"})
        data = r.json()
    except (httpx.HTTPError, ValueError):
        raise SignInError("The sign-in service did not answer. Check your connection and try again.") from None
    if r.status_code != 200 or not data.get("access_token"):
        code = str(data.get("error") or r.status_code) if isinstance(data, dict) else str(r.status_code)
        raise SignInError("Your sign-in has expired or was withdrawn. Sign in again." if code == "invalid_grant" else f"The sign-in service refused: {code}.")
    if str(data.get("token_type", "bearer")).lower() != "bearer":
        raise SignInError("The sign-in service gave a kind of token Pronto can't use.")
    return data


def sign_in(sid: str, server_url: str, *, client_id: str = "", client_secret: str = "", scopes: list[str] | None = None,
            open_browser: Callable[[str], Any] = webbrowser.open, stopped: Callable[[], bool] = lambda: False,
            client: httpx.Client | None = None, wait: float = WAIT_SECONDS) -> None:
    """Send the user to the sign-in page and keep the tokens it gives. Raises SignInError with a plain message."""
    if not platform_utils.WINDOWS:
        raise SignInError(platform_utils.NO_KEYCHAIN)           # before the user signs in for nothing
    client = client or _client()
    if not client_id and (before := load(sid)) and _origin(before["server"]) == _origin(server_url):
        client_id, client_secret = before.get("own_client") or ("", "")         # signing in again needs no new file
    own_client = [client_id, client_secret] if client_id else None
    where = discover(server_url, client)
    listener, got = _listen()
    try:
        redirect = f"http://127.0.0.1:{listener.server_port}/callback"
        if not client_id:
            if not where["register"]:
                raise SignInError("This service needs a client file from its own website first. Follow the setup steps, then choose the file.")
            try:
                r = client.post(where["register"], json={
                    "client_name": "Pronto", "redirect_uris": [redirect], "grant_types": ["authorization_code", "refresh_token"],
                    "response_types": ["code"], "token_endpoint_auth_method": "none"})
                made = r.json()
                client_id, client_secret = str(made["client_id"]), str(made.get("client_secret") or "")
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                raise SignInError("The service did not accept Pronto as a new app.") from None
        verifier, state = secrets.token_urlsafe(64), secrets.token_urlsafe(32)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        ask = {"response_type": "code", "client_id": client_id, "redirect_uri": redirect, "state": state, "code_challenge": challenge,
               "code_challenge_method": "S256", "resource": where["resource"]}
        wanted = scopes if scopes is not None else where["scopes"]
        if wanted:
            ask["scope"] = " ".join(wanted)
        if where["issuer"] == "https://accounts.google.com":
            ask |= {"access_type": "offline", "prompt": "consent"}      # otherwise Google gives nothing to renew the sign-in with
        if not net_policy.url_allowed(where["authorize"]):
            raise SignInError(net_policy.refuse("signing in", where["authorize"]))
        open_browser(where["authorize"] + ("&" if "?" in where["authorize"] else "?") + urlencode(ask))
        end = time.monotonic() + wait
        while not got:
            if stopped():
                raise SignInError("Sign-in stopped.")
            if time.monotonic() > end:
                raise SignInError("Nobody finished the sign-in in the browser, so Pronto stopped waiting.")
            listener.handle_request()
    finally:
        listener.server_close()
    if not secrets.compare_digest(got.get("state", ""), state) or got.get("iss", where["issuer"]).rstrip("/") != where["issuer"]:
        raise SignInError("The answer did not come from the sign-in that Pronto started, so it was ignored.")
    if "code" not in got:
        raise SignInError("The sign-in was cancelled." if got.get("error") == "access_denied" else f"The sign-in failed: {got.get('error', 'no answer')[:80]}.")
    form = {"grant_type": "authorization_code", "code": got["code"], "redirect_uri": redirect, "client_id": client_id,
            "code_verifier": verifier, "resource": where["resource"]}
    if client_secret:
        form["client_secret"] = client_secret
    data = _token_request(client, where["token"], form)
    save(sid, {"server": server_url, "resource": where["resource"], "token_url": where["token"], "client_id": client_id,
               "client_secret": client_secret, "own_client": own_client, "access": data["access_token"], "refresh": data.get("refresh_token", ""),
               "until": time.time() + float(data.get("expires_in") or 3600), "scope": data.get("scope", "")})


def access_token(sid: str, server_url: str, *, renew: bool = False, client: httpx.Client | None = None) -> str:
    """A working token for this server, renewed when it is about to run out."""
    with _renewing:
        record = load(sid)
        if not record:
            raise SignInError("Not signed in. Open Tools & MCP and choose Sign in.")
        if _origin(record["server"]) != _origin(server_url):
            raise SignInError("This server's address has changed since you signed in. Sign in again.")
        if not renew and record["until"] - time.time() > 60:
            return record["access"]
        if not record.get("refresh"):
            raise SignInError("Your sign-in has expired. Open Tools & MCP and choose Sign in.")
        form = {"grant_type": "refresh_token", "refresh_token": record["refresh"], "client_id": record["client_id"], "resource": record["resource"]}
        if record.get("client_secret"):
            form["client_secret"] = record["client_secret"]
        data = _token_request(client or _client(), record["token_url"], form)
        record |= {"access": data["access_token"], "refresh": data.get("refresh_token") or record["refresh"],
                   "until": time.time() + float(data.get("expires_in") or 3600)}
        with _lock:
            if sid not in _read_all():          # removed by the user in the meantime
                raise SignInError("Not signed in. Open Tools & MCP and choose Sign in.")
            save(sid, record)
        return record["access"]
