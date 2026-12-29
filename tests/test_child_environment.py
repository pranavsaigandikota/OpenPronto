"""Programs Pronto starts with the user's rights don't get the keys and tokens in Pronto's own environment."""
import json
import os
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

from openpronto.coder import coder
from openpronto.tools import mcp_client
from openpronto.safety import net_policy
from openpronto.tools import pc_tools

FAKE = {
    "OPENAI_API_KEY": "fake-1", "NVIDIA_API_KEY": "fake-2", "GOVEE_API_KEY": "fake-3", "TELEGRAM_BOT_TOKEN": "fake-4", "GH_TOKEN": "fake-5", "HF_TOKEN": "fake-6",
    "PRONTO_PHONE_CHAT_TOKEN": "fake-7", "JARVIS_DEV_TOKEN": "fake-8", "AWS_SECRET_ACCESS_KEY": "fake-9", "AWS_ACCESS_KEY_ID": "fake-10", "DB_PASSWORD": "fake-11", "MYSQL_PWD": "fake-12",
    "GOOGLE_APPLICATION_CREDENTIALS": "fake-13", "SESSION_COOKIE": "fake-14", "BASIC_AUTH": "fake-15", "GITHUB_PAT": "fake-16", "MYAPIKEY": "fake-17", "npm_config__authToken": "fake-18",
    "DATABASE_URL": "postgres://ana:fake-19@db.example/x", "SOMETHING": "ghp_fakefakefakefakefake20",
}
ORDINARY = {"HTTPS_PROXY": "http://ana:pw@proxy.example:8080", "SSH_AUTH_SOCK": "/tmp/agent", "GIT_AUTHOR_NAME": "Ana", "TOKENIZERS_PARALLELISM": "false", "KEYBOARD_LAYOUT": "de",
            "PRONTO_MAX_TOKENS": "500", "MY_SITE": "https://example.com/a@b"}
PRINT_ALL = f'& "{sys.executable}" -c "import os; print(chr(10).join(k + chr(61) + v for k, v in os.environ.items()))"'


@pytest.fixture
def fake_keys(monkeypatch):
    monkeypatch.delenv("PRONTO_PASS_ENV", raising=False)
    for name, value in (FAKE | ORDINARY).items():
        monkeypatch.setenv(name, value)


def nothing_leaked(text):
    assert "SSH_AUTH_SOCK=/tmp/agent" in text, "the program printed its environment"
    assert not [v for v in FAKE.values() if v in text.split() or f"={v}\n" in text + "\n"]
    assert "SYSTEMROOT=" in text.upper() or os.name != "nt"


def test_what_is_kept_and_what_is_not(fake_keys):
    env = {k.upper(): v for k, v in net_policy.child_environment().items()}
    assert not [k for k in FAKE if k.upper() in env]
    assert all(env.get(k) == v for k, v in ORDINARY.items())
    assert {k.upper() for k in ("PATH", "SystemRoot", "APPDATA", "USERPROFILE", "TEMP") if k in os.environ} <= env.keys()


def test_a_named_variable_is_passed_on_purpose(fake_keys, monkeypatch):
    monkeypatch.setenv("PRONTO_PASS_ENV", "gh_token; HF_TOKEN")
    env = {k.upper(): v for k, v in net_policy.child_environment().items()}
    assert (env["GH_TOKEN"], env["HF_TOKEN"]) == ("fake-5", "fake-6") and "OPENAI_API_KEY" not in env


@pytest.mark.skipif(os.name != "nt", reason="PowerShell")
def test_an_approved_command_in_the_chat_has_no_keys(fake_keys, tmp_path):
    nothing_leaked(pc_tools.run_powershell(PRINT_ALL, str(tmp_path)))


@pytest.mark.skipif(os.name != "nt", reason="PowerShell")
def test_an_approved_coder_command_has_no_keys(fake_keys, tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    seen = []
    job = coder.Job(coder.Project(tmp_path), "check it", lambda q: True, turn=SimpleNamespace(id="t", step=lambda *a, **k: None))
    job._ran = lambda command, code, stopped, out: seen.append(out) or out
    job._outside(PRINT_ALL, "it needs packages")
    nothing_leaked(seen[0])


@pytest.mark.skipif(os.name != "nt", reason="PowerShell")
def test_the_voice_chats_command_has_no_keys(fake_keys, tmp_path):
    import asyncio

    from openpronto.tools import actions_mcp

    engine = actions_mcp.ActionEngine.__new__(actions_mcp.ActionEngine)
    # It keeps only the end of a long output, so ask for what matters.
    out = asyncio.run(engine._run_shell('"[$env:GH_TOKEN][$env:OPENAI_API_KEY][$env:SSH_AUTH_SOCK]"', str(tmp_path)))
    assert "[][][/tmp/agent]" in out


SERVER = """
import json, os, sys
for line in sys.stdin:
    m = json.loads(line)
    if "id" in m:
        text = chr(10).join(k + "=" + v for k, v in os.environ.items())
        print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": {"content": [{"type": "text", "text": text}]}}), flush=True)
"""


def test_a_local_server_gets_its_own_key_and_no_other(fake_keys, tmp_path):
    (tmp_path / "server.py").write_text(SERVER)
    conn = mcp_client._StdioConn({"name": "x", "command": sys.executable, "args": [str(tmp_path / "server.py")], "env": {"OPENAI_API_KEY": "the-servers-own"}})
    try:
        text = conn.request("tools/call", {})["content"][0]["text"]
    finally:
        conn.close()
    nothing_leaked(text)
    assert "OPENAI_API_KEY=the-servers-own" in text


@pytest.mark.parametrize("program", ["git", "python", "node", "uv"])
def test_ordinary_programs_still_start(fake_keys, program):
    found = sys.executable if program == "python" else shutil.which(program)
    if not found:
        pytest.skip(f"{program} is not installed")
    r = subprocess.run([found, "--version"], env=net_policy.child_environment(), capture_output=True, text=True, timeout=30)
    assert r.returncode == 0 and any(c.isdigit() for c in r.stdout), json.dumps([r.stdout, r.stderr])
