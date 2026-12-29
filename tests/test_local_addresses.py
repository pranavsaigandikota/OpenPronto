"""A web page must not be able to make Pronto open something on this PC or in the home network."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from openpronto.safety import net_policy
from openpronto.tools import pc_tools
from openpronto.safety.safety_gate import needs_window_approval

LOCAL = ["http://192.168.1.1/reboot", "127.0.0.1:11434", "http://localhost:3000/", "http://10.0.0.5", "http://172.16.3.4/x", "http://169.254.169.254/latest/meta-data", "http://0.0.0.0:8000",
         "http://100.64.1.1/", "http://224.0.0.1/", "http://240.0.0.1/", "http://255.255.255.255/", "http://[::1]:8080/", "http://[fe80::1%25eth0]/", "http://[fd00::1]/", "http://[ff02::1]/",
         "http://[::ffff:192.168.1.1]/", "http://[::ffff:7f00:1]/", "http://[64:ff9b::c0a8:101]/", "http://[2002:c0a8:0101::1]/", "http://2130706433/", "http://0x7f000001/", "http://0x7f.1/", "http://127.1/",
         "http://0177.0.0.1/", "http://010.0.0.1/", "http://3232235777/", "http://router/", "http://router.local/x", "http://nas.lan", "http://fritz.home.arpa/", "http://LOCALHOST./", "http://a.localhost/",
         "http://１２７.０.０.１/", "http://127。0。0。1/", "http://%31%32%37.0.0.1/", "http://user@192.168.1.1/", "http://example.com\\@192.168.1.1/", "http://192.168.1.1\\@example.com/", "http://1\t92.168.1.1/",
         "http:///192.168.1.1/", "http://[broken/", "http://999.1.1.1/"]
PUBLIC = ["https://example.com/a", "http://8.8.8.8/", "https://de.wikipedia.org/wiki/Katze?x=192.168.1.1", "https://[2606:4700::1111]/", "https://192.168.1.1.example.com/", "http://134744072/", "www.example.org",
          "http://[64:ff9b::808:808]/", "https://1password.com", "https://münchen.de/"]


@pytest.mark.parametrize("url", LOCAL)
def test_every_spelling_of_a_local_address_asks(url):
    assert net_policy.local_url(url)
    pc_tools._remember_links(f"Links:\n{url}")
    pc_tools._remember_links(f"see {url}", pc_tools._page_links)
    assert pc_tools.needs_approval("read_webpage", {"url": url}, "what does this page say?").startswith(pc_tools.LOCAL_ASK)
    assert pc_tools.needs_approval("open_app_or_url", {"target": url}, "what does this page say?")
    assert needs_window_approval("pc_automation", {"command_type": "open_url", "target": url}, "what does this page say?")


@pytest.mark.parametrize("url", PUBLIC)
def test_public_addresses_do_not(url):
    assert not net_policy.local_url(url)


def test_an_address_the_user_typed_does_not_ask_but_a_longer_one_does():
    for said in ("open http://192.168.1.1", "what is on 192.168.1.1?", "read (http://192.168.1.1/)."):
        assert not pc_tools.needs_approval("read_webpage", {"url": "http://192.168.1.1/"}, said)
        assert not pc_tools.needs_approval("open_app_or_url", {"target": "http://192.168.1.1"}, said)
        assert pc_tools.needs_approval("read_webpage", {"url": "http://192.168.1.1/reboot"}, said)
        assert pc_tools.needs_approval("read_webpage", {"url": "http://192.168.1.1:8080/"}, said)
    assert pc_tools.needs_approval("read_webpage", {"url": "http://192.168.1.1"}, "read http://192.168.1.10"), "part of another address is not that address"


def test_a_name_that_leads_home_asks(monkeypatch):
    monkeypatch.setattr(net_policy, "_lookup", lambda _host: ["93.184.216.34", "192.168.1.1"])
    assert pc_tools.needs_approval("open_app_or_url", {"target": "https://nice.example"}, "open nice").startswith(pc_tools.LOCAL_ASK)
    assert needs_window_approval("pc_automation", {"command_type": "open_url", "target": "https://nice.example"}, "open nice")


def test_a_link_in_a_page_or_a_snippet_is_no_search_result():
    for kept in (pc_tools._offered_links, pc_tools._page_links):
        kept.clear()
    pc_tools._remember_results("- Cats: see https://snippet.example/x\n\nLinks:\nhttps://found.example/a")
    pc_tools._remember_links("more at https://linked.example/b", pc_tools._page_links)
    assert list(pc_tools._offered_links) == ["https://found.example/a"] and list(pc_tools._page_links) == ["https://snippet.example/x", "https://linked.example/b"]
    assert not pc_tools.needs_approval("read_webpage", {"url": "https://linked.example/b"}, "look it up"), "an ordinary link on a page can be read"
    assert not pc_tools.known_site("https://linked.example/b", "look it up"), "but it doesn't open in the browser by itself"


# ------------------------------------------------------------------ what really gets opened
@pytest.fixture
def web(monkeypatch):
    """Names that all lead to a small server on this PC. ``web.home`` names those that Pronto should see as local."""
    hits, routes = [], {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append((self.headers["Host"].split(":")[0], self.path, self.headers.get("Cookie")))
            status, where = routes.get(self.path, (200, ""))
            body = b"<title>Hello</title><p>A page with some words in it.</p>"
            self.send_response(status)
            if where:
                self.send_header("Location", where)
                self.send_header("Set-Cookie", "seen=1")
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    web = type("Web", (), {"hits": hits, "routes": routes, "port": server.server_port, "home": set(), "lookups": []})

    def lead(host):
        web.lookups.append(host)
        return ["127.0.0.1"], host in web.home or net_policy.local_host(host)

    monkeypatch.setattr(net_policy, "where_it_leads", lead)
    monkeypatch.setattr(pc_tools, "_behind_proxy", lambda _url: False)
    for kept in (pc_tools._offered_links, pc_tools._page_links):
        kept.clear()
    yield web
    server.shutdown()
    server.server_close()


def read(web, url, approve=None, said="read it"):
    pc_tools._remember_links(url)
    return pc_tools.run("read_webpage", {"url": url}, approve=approve, user_text=said)


def test_the_page_is_fetched_from_the_address_that_was_checked(web):
    # good.example exists nowhere, so this can only work with the checked address. The site still sees its own name.
    out = read(web, f"http://good.example:{web.port}/a")
    assert "some words" in out and web.hits == [("good.example", "/a", None)] and web.lookups == ["good.example"]


def test_a_name_that_leads_home_is_asked_about_before_anything_is_sent(web):
    web.home.add("sly.example")
    asked = []
    out = read(web, f"http://sly.example:{web.port}/reboot", lambda q: asked.append(q) or False)
    assert out.startswith("Action withheld") and not web.hits and len(asked) == 1 and asked[0].startswith(pc_tools.LOCAL_ASK) and "/reboot" in asked[0]
    assert read(web, f"http://sly.example:{web.port}/reboot").startswith("Action withheld") and not web.hits, "no approver, no visit"
    assert "some words" in read(web, f"http://sly.example:{web.port}/reboot", lambda q: True)


@pytest.mark.parametrize("target", ["http://127.0.0.1:{port}/reboot", "http://localhost:{port}/reboot", "http://2130706433:{port}/reboot", "http://sly.example:{port}/reboot", "//127.1:{port}/reboot"])
def test_a_redirect_home_is_checked_first(web, target):
    web.home.add("sly.example")
    web.routes["/go"] = (302, target.format(port=web.port))
    asked = []
    out = read(web, f"http://good.example:{web.port}/go", lambda q: asked.append(q) or False)
    assert out.startswith("Action withheld") and [h[1] for h in web.hits] == ["/go"]
    assert len(asked) == 1 and "/reboot" in asked[0] and f"good.example:{web.port}/go" in asked[0]


def test_redirects_between_public_pages_work_and_end(web):
    web.routes.update({"/1": (301, "/2"), "/2": (302, f"http://other.example:{web.port}/3"), "/loop": (302, "/loop")})
    assert "some words" in read(web, f"http://good.example:{web.port}/1")
    assert [h[:2] for h in web.hits] == [("good.example", "/1"), ("good.example", "/2"), ("other.example", "/3")]
    assert web.hits[1][2] == "seen=1" and web.hits[2][2] is None, "a cookie stays with its site"
    web.hits.clear()
    assert "more than 5" in read(web, f"http://good.example:{web.port}/loop") and len(web.hits) == 6
    web.routes["/file"] = (302, "file:///C:/Windows/win.ini")
    assert "not a web address" in read(web, f"http://good.example:{web.port}/file")


def test_a_page_the_user_typed_may_move_within_the_same_device(web):
    web.routes["/"] = (302, "/login")
    said = f"what does http://127.0.0.1:{web.port} say?"
    assert "some words" in pc_tools.run("read_webpage", {"url": f"http://127.0.0.1:{web.port}/"}, user_text=said)
    web.routes["/"] = (302, "http://127.0.0.1:9/other")
    assert "withheld" in pc_tools.run("read_webpage", {"url": f"http://127.0.0.1:{web.port}/"}, user_text=said)


def test_the_answer_to_the_question_about_an_unknown_address_counts(web):
    url = f"http://unknown.example:{web.port}/?q=secret"
    asked = []
    assert "withheld" in pc_tools.run("read_webpage", {"url": url}, approve=lambda q: asked.append(q) or False, user_text="hi") and asked and not web.hits
    assert "some words" in pc_tools.run("read_webpage", {"url": url}, approve=lambda q: True, user_text="hi")


def test_arguments_from_the_model_cannot_switch_the_check_off(web):
    out = pc_tools.run("read_webpage", {"url": f"http://127.0.0.1:{web.port}/", "visit": True, "_visit": True}, approve=lambda q: False, user_text="hi")
    assert "withheld" in out and not web.hits
