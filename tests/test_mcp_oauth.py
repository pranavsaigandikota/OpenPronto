"""Browser sign-in for MCP servers, against a fake sign-in service."""
import base64
import hashlib
import json
import sys
import threading
import time
import urllib.request
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))
from openpronto.tools import mcp_oauth  # noqa: E402

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="tokens are protected by Windows")
SERVER = "https://mail.example/mcp/v1"


class Service:
    """The MCP server and its sign-in service in one."""

    def __init__(self, **change):
        self.forms, self.challenge, self.change = [], "", change
        self.client = httpx.Client(transport=httpx.MockTransport(self.answer), follow_redirects=False)

    def answer(self, request):
        url = str(request.url)
        if url == SERVER:
            return httpx.Response(401, headers={"WWW-Authenticate": 'Bearer resource_metadata="https://mail.example/.well-known/oauth-protected-resource/mcp/v1"'})
        if url.endswith("/.well-known/oauth-protected-resource/mcp/v1"):
            return httpx.Response(200, json={"resource": self.change.get("resource", SERVER), "authorization_servers": ["https://login.example"], "scopes_supported": ["read"]})
        if url == "https://login.example/.well-known/oauth-authorization-server":
            return httpx.Response(200, json={"issuer": self.change.get("issuer", "https://login.example"), "authorization_endpoint": "https://login.example/auth",
                                             "token_endpoint": self.change.get("token", "https://login.example/token"), "code_challenge_methods_supported": ["S256"],
                                             **({"registration_endpoint": "https://login.example/register"} if self.change.get("register") else {})})
        if url == "https://login.example/register":
            return httpx.Response(201, json={"client_id": "made-for-pronto"})
        if url == "https://login.example/token":
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            self.forms.append(form)
            if form["grant_type"] == "authorization_code":
                assert base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode() == self.challenge
            if self.change.get("withdrawn"):
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(200, json={"access_token": f"access-{len(self.forms)}", "refresh_token": "renew-me", "expires_in": 3600, "token_type": "Bearer"})
        return httpx.Response(404)

    def browser(self, **reply):
        """Stands in for the user's browser: signs in and is sent back to Pronto."""
        def go(url):
            self.asked = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
            self.challenge = self.asked["code_challenge"]
            back = {"code": "one-time", "state": self.asked["state"], **reply}
            target = self.asked["redirect_uri"] + "?" + urlencode({k: v for k, v in back.items() if v is not None})
            threading.Thread(target=lambda: urllib.request.urlopen(target, timeout=5).read(), daemon=True).start()
        return go


@pytest.fixture(autouse=True)
def own_file(monkeypatch, tmp_path):
    monkeypatch.setattr(mcp_oauth, "TOKEN_FILE", tmp_path / "signins.json")


def test_signing_in_and_renewing():
    s = Service()
    mcp_oauth.sign_in("mail", SERVER, client_id="mine", client_secret="hush", open_browser=s.browser(), client=s.client, wait=10)
    assert s.asked["resource"] == SERVER and s.asked["redirect_uri"].startswith("http://127.0.0.1:") and s.forms[0]["client_secret"] == "hush"
    assert mcp_oauth.access_token("mail", SERVER, client=s.client) == "access-1"
    raw = mcp_oauth.TOKEN_FILE.read_text()
    assert not [word for word in ("access-1", "renew-me", "hush") if word in raw], "tokens must be encrypted on disk"
    record = mcp_oauth.load("mail")
    mcp_oauth.save("mail", {**record, "until": time.time() + 5})
    assert mcp_oauth.access_token("mail", SERVER, client=s.client) == "access-2" and s.forms[1]["grant_type"] == "refresh_token"
    mcp_oauth.forget("mail")
    with pytest.raises(mcp_oauth.SignInError, match="Not signed in"):
        mcp_oauth.access_token("mail", SERVER, client=s.client)


def test_signing_in_again_needs_no_new_file():
    s = Service()
    mcp_oauth.sign_in("mail", SERVER, client_id="mine", client_secret="hush", open_browser=s.browser(), client=s.client, wait=10)
    mcp_oauth.sign_in("mail", SERVER, open_browser=s.browser(), client=s.client, wait=10)
    assert s.asked["client_id"] == "mine" and s.forms[1]["client_secret"] == "hush"
    # A client Pronto registered by itself belongs to one return address, so that one is made anew.
    r = Service(register=True)
    mcp_oauth.sign_in("notes", SERVER, open_browser=r.browser(), client=r.client, wait=10)
    assert mcp_oauth.load("notes")["own_client"] is None


def test_a_service_that_lets_pronto_register_needs_no_file():
    s = Service(register=True)
    mcp_oauth.sign_in("mail", SERVER, open_browser=s.browser(), client=s.client, wait=10)
    assert s.asked["client_id"] == "made-for-pronto"
    with pytest.raises(mcp_oauth.SignInError, match="client file"):
        mcp_oauth.sign_in("mail", SERVER, open_browser=s.browser(), client=Service().client, wait=10)


@pytest.mark.parametrize("reply, says", [({"state": "someone-else"}, "did not come from"), ({"iss": "https://evil.example"}, "did not come from"),
                                         ({"code": None, "error": "access_denied"}, "cancelled")])
def test_a_wrong_answer_is_not_accepted(reply, says):
    s = Service()
    with pytest.raises(mcp_oauth.SignInError, match=says):
        mcp_oauth.sign_in("mail", SERVER, client_id="mine", open_browser=s.browser(**reply), client=s.client, wait=10)
    assert not s.forms and mcp_oauth.load("mail") is None


@pytest.mark.parametrize("change", [{"resource": "https://other.example/mcp"}, {"issuer": "https://evil.example"}, {"token": "http://login.example/token"}])
def test_details_that_do_not_match_stop_the_sign_in(change):
    s = Service(**change)
    with pytest.raises(mcp_oauth.SignInError):
        mcp_oauth.sign_in("mail", SERVER, client_id="mine", open_browser=lambda _u: pytest.fail("no page may open"), client=s.client, wait=2)


def test_a_token_never_goes_to_another_address_and_a_withdrawn_one_says_so():
    s = Service()
    mcp_oauth.sign_in("mail", SERVER, client_id="mine", open_browser=s.browser(), client=s.client, wait=10)
    with pytest.raises(mcp_oauth.SignInError, match="address has changed"):
        mcp_oauth.access_token("mail", "https://evil.example/mcp", client=s.client)
    s.change["withdrawn"] = True
    with pytest.raises(mcp_oauth.SignInError, match="expired or was withdrawn"):
        mcp_oauth.access_token("mail", SERVER, renew=True, client=s.client)


def test_waiting_ends(monkeypatch):
    s = Service()
    with pytest.raises(mcp_oauth.SignInError, match="stopped waiting"):
        mcp_oauth.sign_in("mail", SERVER, client_id="mine", open_browser=lambda _u: None, client=s.client, wait=0.6)


def test_the_google_client_file(tmp_path):
    f = tmp_path / "client.json"
    f.write_text(json.dumps({"installed": {"client_id": "a", "client_secret": "b"}}))
    assert mcp_oauth.read_client_file(f) == {"client_id": "a", "client_secret": "b"}
    f.write_text(json.dumps({"web": {"client_id": "a"}}))
    with pytest.raises(mcp_oauth.SignInError, match="Desktop app"):
        mcp_oauth.read_client_file(f)


def test_a_connection_that_sends_nothing_does_not_block_the_sign_in():
    import socket

    s, real = Service(), None

    def browser(url):
        port = urlsplit(parse_qs(urlsplit(url).query)["redirect_uri"][0]).port
        nonlocal real
        real = socket.create_connection(("127.0.0.1", port))        # opened first and silent
        threading.Timer(0.3, s.browser(), (url,)).start()
    t0 = time.monotonic()
    mcp_oauth.sign_in("mail", SERVER, client_id="mine", open_browser=browser, client=s.client, wait=15)
    real.close()
    assert time.monotonic() - t0 < 8 and mcp_oauth.load("mail")


def test_removing_a_service_while_its_sign_in_is_renewed_keeps_it_removed():
    s = Service()
    mcp_oauth.sign_in("mail", SERVER, client_id="mine", open_browser=s.browser(), client=s.client, wait=10)
    answer = s.answer
    s.client = httpx.Client(transport=httpx.MockTransport(lambda r: (mcp_oauth.forget("mail"), answer(r))[1]))
    with pytest.raises(mcp_oauth.SignInError):
        mcp_oauth.access_token("mail", SERVER, renew=True, client=s.client)
    assert mcp_oauth.load("mail") is None
