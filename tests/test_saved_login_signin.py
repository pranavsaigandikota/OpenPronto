"""A web agent fills in a saved login on its own site only. Runs on made-up pages in an installed browser; nothing reaches the internet."""
from __future__ import annotations

import asyncio
import os
from types import SimpleNamespace

import pytest

pytest.importorskip("playwright.async_api")
pytestmark = pytest.mark.skipif(os.name != "nt", reason="the passwords are encrypted by Windows")

ONE_PAGE = "<form action='/home' method=get><input type=email name=user><input type=password name=pw><button>Go</button></form>"
FIRST = "<form action='/second'><input name=username autocomplete=username><button>Next</button></form>"
SECOND = "<form action='/home' method=get><input type=password name=pw><button>Go</button></form>"
WRONG = "<form action='/login' method=get><input type=email name=user><input type=password name=pw><button>Go</button></form>"


def test_sign_in(tmp_path, monkeypatch):
    from playwright.async_api import async_playwright

    from openpronto.safety import safety_gate
    from openpronto.agents import swarm
    from openpronto.safety import vault

    monkeypatch.setattr(vault, "FILE", tmp_path / "logins.json")
    agent_class = next(c for c in vars(swarm).values() if isinstance(c, type) and hasattr(c, "_sign_in"))
    asked, answer, posted = [], [True], []
    monkeypatch.setattr(safety_gate.gate, "ask_user", lambda q, *a, **k: (asked.append(q), answer[0])[1])

    async def scenario():
        async with async_playwright() as p:
            browser = None
            for channel in ("msedge", "chrome"):
                try:
                    browser = await p.chromium.launch(channel=channel, headless=True)
                    break
                except Exception:
                    continue
            if browser is None:
                pytest.skip("no Edge or Chrome here")
            page = await browser.new_page()

            async def serve(route):
                url = route.request.url
                host, path = url.split("/")[2], url.split("/", 3)[3].split("?")[0]
                if "pw=" in url:                # the forms send by address, which every browser reports
                    posted.append((host, url.split("?")[1]))
                login = WRONG if host == "wrong.example" else FIRST if host == "two.example" else ONE_PAGE
                await route.fulfill(body={"login": login, "second": SECOND}.get(path, "<h1>Welcome</h1>"), content_type="text/html")

            await page.route("**/*", serve)

            def agent(quiet=False):
                a = object.__new__(agent_class)
                a.page, a.job, a.name, a._signed_in = page, SimpleNamespace(quiet=quiet), "test", set()
                return a

            async def visit(url, a):
                posted.clear()
                asked.clear()
                await page.goto(url)
                return await a._sign_in()

            one = vault.save("one.example", "me@x.y", "S3cret!")
            vault.save("two.example", "bob", "pw2")
            vault.save("wrong.example", "w@x.y", "bad")

            assert await visit("https://one.example/login", agent())
            assert posted == [("one.example", "user=me%40x.y&pw=S3cret%21")] and page.url.split("?")[0].endswith("/home")
            assert len(asked) == 1 and "one.example" in asked[0] and "S3cret" not in asked[0]

            assert await visit("https://two.example/login", agent()) and posted == [("two.example", "pw=pw2")]      # name first, password on the next page

            for elsewhere in ("https://one.example.evil.net/login", "https://notone.example/login", "http://one.example/login"):
                assert not await visit(elsewhere, agent()) and not posted and not asked, elsewhere

            answer[0] = False
            assert not await visit("https://one.example/login", agent()) and not posted           # the user said no
            assert not await visit("https://one.example/login", agent(quiet=True)) and not asked   # a background job doesn't ask
            vault.set_auto(one, True)
            assert await visit("https://one.example/login", agent(quiet=True)) and posted and not asked

            answer[0], a = True, agent()
            await visit("https://wrong.example/login", a)
            assert len(posted) == 1 and not await a._sign_in() and len(posted) == 1                # one try: a wrong password must not lock the account
            await browser.close()

    asyncio.run(scenario())
