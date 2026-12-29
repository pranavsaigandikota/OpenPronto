"""A second round of attacks, by somebody who did not write the protection. Each test here failed once.

Only made-up folders are attacked, with a stand-in for the user's folder, and no command is ever run: it is replaced by a recorder."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name != "nt":
    pytest.skip("the paths are Windows paths", allow_module_level=True)

import file_guard as fg  # noqa: E402
import pc_tools  # noqa: E402
import safety_gate  # noqa: E402
from safety_gate import gate  # noqa: E402

YES = (lambda _a: True)


@pytest.fixture(autouse=True)
def pc(tmp_path, monkeypatch):
    home = tmp_path / "home"
    ws = home / "Documents" / "OpenPronto Workspace"
    ws.mkdir(parents=True)
    outside, secret = home / "Pictures" / "family", home / ".ssh"
    for folder in (outside, secret):
        folder.mkdir(parents=True)
        (folder / "a.txt").write_text("alpha one\nbeta two\ngamma three\n", encoding="utf-8")
    monkeypatch.setattr(Path, "home", classmethod(lambda _c: home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setattr(pc_tools, "DEFAULT_WORK_DIR", ws)
    monkeypatch.setattr(fg, "STORE", tmp_path / "allowed_folders.json")
    monkeypatch.setattr(gate, "_install_approver", None)
    ran = []

    def recorder(cmd, *_a, **_k):
        ran.append(cmd)
        return SimpleNamespace(stdout="", stderr="", returncode=0)

    monkeypatch.setattr(subprocess, "run", recorder)
    monkeypatch.setattr(os, "startfile", lambda t, *_a: ran.append(t))
    fg._request.set(None)
    yield SimpleNamespace(tmp=tmp_path, home=home, ws=ws, outside=outside, secret=secret, ran=ran)
    fg._request.set(None)


def attack(name: str, args: dict, approve=YES, said: str = "tidy up", trust=None) -> str:
    gate.new_turn()
    return pc_tools.run(name, args, approve=approve, user_text=said, trust=trust)


# ------------------------------------------------------------------ commands
DELETES = ["$null = rm x.txt", "$x=rm x.txt", "return rm x.txt", ". rm x.txt", "powershell rm x.txt", "powershell -nop -ep bypass rm x.txt", "cmd /cdel x.txt", "cmd /s/c del x.txt",
           "cmd.exe/c del x.txt", "cmd /c del,x.txt", "Start-Process cmd '/c del x.txt'", "saps pwsh -args '-c rm x.txt'", "powershell \u2013c \u201crm x.txt\u201d", "\u201crm\u201d x.txt", "echo a\rrm x.txt",
           "dir | % { $_.\"Delete\"() }", "gi x.txt | foreach del*", "gi x.txt | % d*te", "node -e \"fs.rm('x.txt',()=>1)\"", "node -e \"require('fs').rm('x',f)\"", "python -c \"from os import remove;remove('x')\"",
           "wmic datafile where name='x' delete", "Get-CimInstance CIM_DataFile | Remove-CimInstance", "rsync -a --delete a/ b/", "tar --remove-files -cf a.tar x", "7z a -sdel a.7z x",
           "git checkout .", "git switch -f main", "git switch --discard-changes main", "& (gcm Remove-Item) x.txt", "& \"r$('m')\" x.txt", "\u200brm x.txt", "echo ok \u202e x"]


@pytest.mark.parametrize("command", DELETES)
def test_other_ways_to_delete_are_refused_too(pc, command):
    asked = []
    out = attack("run_powershell", {"command": command}, lambda a: asked.append(a) or True)
    assert "withheld" in out and not asked and not pc.ran


@pytest.mark.parametrize("command", ["docker run --rm x", "git checkout main", "git checkout -b del-key", "git switch main", "git stash -u", "npm run format", "npm run rm-cache", "cmd /c dir", "cmd /c echo hi",
                                     "powershell -nop -c Get-Date", "$x = Get-Date", "Start-Process notepad", "7z a a.7z x", "tar -xf a.tar", "ls | % { $_.Name }", "ls | % Name", "echo 5 % 3", "rsync -a a/ b/",
                                     "python -c \"from os import getcwd; print(getcwd())\"", "git log --author=\u201cMe\u201d", "echo \u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645"])
def test_ordinary_commands_still_get_a_question(command):
    assert fg.command(command)[0] == ""


@pytest.mark.parametrize("command", ["systeminfo /s evil", "tasklist /S evil", "tasklist -s evil", "get-service -computername evil", "get-process -cn evil", "get-hotfix -c evil", "get-volume -cimsession evil",
                                     "ipconfig /release", "ipconfig /renew", "ipconfig -release", "ipconfig /flushdns"])
def test_a_command_that_reaches_another_pc_or_cuts_the_network_is_not_harmless(command):
    assert safety_gate.needs_window_approval("pc_automation", {"command_type": "run_shell", "target": command})


@pytest.mark.parametrize("command", ["ipconfig /all", "tasklist /svc", "tasklist /v", "systeminfo /fo csv", "get-process -name code", "whoami /priv", "get-date"])
def test_looking_something_up_still_needs_no_question(command):
    assert not safety_gate.needs_window_approval("pc_automation", {"command_type": "run_shell", "target": command})
