"""Add-ons: the optional parts of Pronto, installed, updated and removed after setup.

The list is ``features.FEATURE_CATALOG`` and ships with the app, so no web page or model can add a package to it. An add-on
is Python packages in Pronto's own environment. Restart Pronto after a change.
"""
from __future__ import annotations

import importlib.metadata
import re
import shutil
import subprocess
import sys
from typing import Callable

from openpronto.safety import net_policy
from openpronto.system import features

# Resemblyzer asks for a package that has to be compiled on Windows. A ready-made one is installed first, then it alone.
ALONE = {"voice": ["resemblyzer>=0.1.4"]}
BEFORE = {"voice": ["webrtcvad-wheels>=2.0.14", "librosa>=0.9.1"]}


class AddonError(Exception):
    """Something the user can act on."""


def _name(requirement: str) -> str:
    return re.split(r"[\[<>=!~; ]", requirement, maxsplit=1)[0].lower().replace("_", "-")


def _packages(key: str) -> list[str]:
    if key not in features.FEATURE_CATALOG:
        raise AddonError(f"There is no add-on called {key!r}. There are: {', '.join(features.FEATURE_CATALOG)}.")
    return list(dict.fromkeys([*BEFORE.get(key, []), *features.FEATURE_CATALOG[key]["packages"]]))


def _has(requirement: str) -> bool:
    try:
        importlib.metadata.distribution(_name(requirement))
        return True
    except importlib.metadata.PackageNotFoundError:
        return False


def installed(key: str) -> bool:
    """Whether everything the add-on needs is there. One without packages is part of the app, unless it is a switch."""
    if features.FEATURE_CATALOG.get(key, {}).get("switch"):
        return features.is_enabled(key)
    return all(map(_has, _packages(key)))


def listing() -> list[dict]:
    return [{"name": k, "about": v["label"], "installed": installed(k), "built_in": not v["packages"] and not v.get("switch")} for k, v in features.FEATURE_CATALOG.items()]


def _installer() -> list[str]:
    uv = shutil.which("uv")
    if uv:
        return [uv, "pip"]
    try:
        importlib.metadata.distribution("pip")
    except importlib.metadata.PackageNotFoundError:
        raise AddonError("Neither uv nor pip is there to install with. Run Pronto's setup again and tick the add-on.") from None
    return [sys.executable, "-m", "pip"]


def _run(args: list[str], run: Callable) -> None:
    tool = _installer()
    where = ["--python", sys.executable] if tool[-1] == "pip" and "uv" in tool[0].lower() else []
    done = run([*tool, *args, *where], capture_output=True, text=True, errors="replace", timeout=3600,
               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))      # no console window flashes up
    if done.returncode:
        raise AddonError("The install did not finish:\n" + "\n".join((done.stderr or done.stdout or "").strip().splitlines()[-6:]))


def add(key: str, upgrade: bool = False, run: Callable = subprocess.run) -> None:
    """Install the add-on, or with ``upgrade`` bring it to the newest versions its limits allow."""
    packages = _packages(key)
    if packages:
        refused = net_policy.refuse(f"installing the {key} add-on")
        if refused:
            raise AddonError(refused)
        up = ["--upgrade"] if upgrade else []
        _run(["install", *up, *packages], run)
        for one in ALONE.get(key, []):
            _run(["install", *up, "--no-deps", one], run)
    features.set_feature(key, True)


def remove(key: str, run: Callable = subprocess.run) -> list[str]:
    """Uninstall the add-on's own packages. What the app or another add-on also needs stays."""
    mine = {_name(p) for p in _packages(key)}
    needed = {_name(p) for p in features.CORE_PACKAGES}
    for other in features.FEATURE_CATALOG:
        if other != key and installed(other):
            needed |= {_name(p) for p in _packages(other)}
    # Torch and friends arrive as somebody's dependency and are left: something else may use them.
    gone = sorted(n for n in mine - needed if _has(n))
    if gone:
        tool = _installer()
        _run(["uninstall", *([] if "uv" in tool[0].lower() else ["-y"]), *gone], run)
    features.set_feature(key, False)
    return gone
