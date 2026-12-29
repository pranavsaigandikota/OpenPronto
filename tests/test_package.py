"""The openpronto package: one version number, complete package data, and an installer that cleans up after the flat layout."""
from __future__ import annotations

import fnmatch
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import openpronto
import pytest

ROOT = Path(__file__).resolve().parents[1]
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
ISS = (ROOT / "installer/OpenProntoSetup.iss").read_text(encoding="utf-8")


def _tracked(folder: str) -> list[str]:
    out = subprocess.run(["git", "ls-files", folder], cwd=ROOT, capture_output=True, text=True).stdout.split("\n")
    if out == [""]:
        pytest.skip("needs a Git checkout")
    return [f for f in out if f]


def test_the_installer_and_the_package_have_the_same_version():
    assert re.search(r"^AppVersion=(.+)$", ISS, re.M).group(1).strip() == openpronto.__version__


def test_pip_and_the_installer_ask_for_the_same_core_packages():
    core = [line.split("#")[0].strip().replace('"', "'") for line in (ROOT / "requirements/core.txt").read_text(encoding="utf-8").splitlines()]
    assert PROJECT["project"]["dependencies"] == [line for line in core if line]


def test_every_folder_with_code_is_in_the_package():
    folders = {Path(f).parent.as_posix().replace("/", ".") for f in _tracked("openpronto") if f.endswith(".py")}
    listed = set(PROJECT["tool"]["setuptools"]["packages"])
    assert folders == listed - {"openpronto.assets", "openpronto.skills", "openpronto.docs"}


@pytest.mark.parametrize("folder", ["assets", "skills"])
def test_pip_gets_the_published_assets_and_skills_and_nothing_else(folder):
    patterns = PROJECT["tool"]["setuptools"]["package-data"][f"openpronto.{folder}"]
    files = [f.split("/", 1)[1] for f in _tracked(folder)]
    assert [f for f in files if not any(fnmatch.fnmatch(f, p) for p in patterns)] == []
    # Voice clips of other people and downloaded skills may lie here on a developer's PC. A wildcard would publish them.
    assert not [p for p in patterns if "*" in p]


def test_an_update_removes_the_old_flat_files_and_nothing_of_the_user():
    gone = [n.replace("\\", "/") for n in re.findall(r'^Type: \w+; Name: "\{app\}\\(.+)"', ISS.split("[InstallDelete]")[1].split("[Icons]")[0], re.M)]
    modules = {n[:-3] for n in gone if re.fullmatch(r"\w+\.py", n)}
    assert len(modules) >= 70 and {"brain", "config", "core", "workspace_ui", "pc_tools", "net_policy"} <= modules and "main" not in modules
    assert {"orchestrator", "blender_kit", "__pycache__"} <= set(gone)
    assert not [n for n in gone if (ROOT / n).is_file()]                  # nothing that is still shipped
    assert not [n for n in gone if re.match(r"(data|logs|models|skills|\.venv)(/|$)", n)]
    assert {n for n in gone if n.startswith("assets")} == {"assets/buddy.ico", "assets/voices/buddy.wav", "assets/voices/buddy.txt"}


def _where(site: Path, local: Path) -> list[str]:
    env = {k: v for k, v in os.environ.items() if k not in ("JARVIS_DATA_DIR", "PRONTO_DATA_DIR", "BUDDY_DATA_DIR")}
    code = "from openpronto import config as c; print(c.ROOT, c.DATA_DIR, c.LOG_DIR, c.ASSETS_DIR, sep='\\n')"
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code], cwd=site, env={**env, "LOCALAPPDATA": str(local)}, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return r.stdout.splitlines()


def test_data_stays_in_the_install_folder_and_leaves_the_package_folder_of_pip(tmp_path):
    site = (tmp_path / "site").resolve()
    (site / "openpronto").mkdir(parents=True)
    for name in ("__init__.py", "config.py"):
        shutil.copy(ROOT / "openpronto" / name, site / "openpronto" / name)
    local = tmp_path.resolve() / "local"
    # OpenProntoSetup.exe, the ZIP file and a Git checkout: next to the package, as in older versions
    assert _where(site, local) == [str(site), str(site / "data"), str(site / "logs"), str(site / "assets")]
    # pip: assets are inside the package, and data goes to the user's folder
    (site / "openpronto/assets").mkdir()
    home = local / "OpenPronto"
    assert _where(site, local) == [str(home), str(home / "data"), str(home / "logs"), str(site / "openpronto/assets")]


def test_the_starter_in_the_top_folder_opens_the_window_or_answers_in_the_terminal(monkeypatch):
    import main

    from openpronto import __main__ as as_module
    from openpronto import cli
    from openpronto.ui import main as window

    called = []
    monkeypatch.setattr(window, "main", lambda: called.append("window"))
    monkeypatch.setattr(cli, "main", lambda: called.append("terminal"))
    for start in (main.main, as_module.main):
        for words, wanted in (([], "window"), (["--workspace"], "window"), (["ask", "x"], "terminal"), (["--version"], "terminal")):
            monkeypatch.setattr(sys, "argv", ["main.py", *words])
            start()
            assert called.pop() == wanted, words
