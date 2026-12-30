"""Looking for a newer Pronto, and installing it when the user has said so.

Off unless the user turns it on. A download is used only if its SHA-256 is the one GitHub lists for that release file.
That catches a broken or swapped download. It does not protect against somebody who takes over the GitHub account itself.
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import httpx

from openpronto import __version__
from openpronto.config import DATA_DIR
from openpronto.safety import net_policy

LATEST = "https://api.github.com/repos/pranavsaigandikota/OpenPronto/releases/latest"
DOWNLOADS = "https://github.com/pranavsaigandikota/OpenPronto/releases/download/"
SETUP = "OpenProntoSetup.exe"
MODES = ("off", "tell", "install")          # don't look; say when there is one; download it and install when Pronto closes
MOST = 500_000_000                          # bytes


class UpdateError(Exception):
    """Something the user can act on."""


def numbers(version: str) -> tuple[int, ...]:
    found = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", str(version).strip())
    return tuple(map(int, found.groups())) if found else ()


def installed_by_setup() -> bool:
    """The Windows setup put it there. A pip install or a copy of the source is updated its own way."""
    root = Path(__file__).resolve().parents[2]
    return os.name == "nt" and (root / "unins000.exe").is_file()


def newest(client: Any = None) -> dict | None:
    """The release that is newer than this one, or None."""
    refused = net_policy.refuse("looking for updates")
    if refused:
        raise UpdateError(refused)
    try:
        with client or httpx.Client(timeout=20, follow_redirects=True) as c:
            got = c.get(LATEST, headers={"Accept": "application/vnd.github+json", "User-Agent": "OpenPronto"})
            got.raise_for_status()
            release = got.json()
    except (httpx.HTTPError, ValueError) as error:
        raise UpdateError(f"Couldn't ask GitHub for the newest version ({type(error).__name__}).") from None
    version = numbers(release.get("tag_name", ""))
    if not version or version <= numbers(__version__):
        return None
    for asset in release.get("assets", []):
        url, digest = str(asset.get("browser_download_url", "")), str(asset.get("digest") or "")
        if asset.get("name") == SETUP and url.startswith(DOWNLOADS) and re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            return {"version": ".".join(map(str, version)), "url": url, "sha256": digest[7:]}
    raise UpdateError("The new release has no setup file with a checksum, so it was left alone.")


def download(release: dict, client: Any = None) -> Path:
    """Fetch the setup file and keep it only if it is exactly the one the release lists."""
    refused = net_policy.refuse("downloading the update")
    if refused:
        raise UpdateError(refused)
    folder = DATA_DIR / "update"
    folder.mkdir(parents=True, exist_ok=True)
    target, part = folder / f"OpenProntoSetup-{release['version']}.exe", folder / "download.part"
    seen, size = hashlib.sha256(), 0
    try:
        with client or httpx.Client(timeout=60, follow_redirects=True) as c, c.stream("GET", release["url"]) as got:
            got.raise_for_status()
            with part.open("wb") as f:
                for chunk in got.iter_bytes():
                    size += len(chunk)
                    if size > MOST:
                        raise UpdateError("The download is far larger than a setup file, so it was stopped.")
                    seen.update(chunk)
                    f.write(chunk)
    except (httpx.HTTPError, OSError) as error:
        raise UpdateError(f"The download did not finish ({type(error).__name__}).") from None
    if seen.hexdigest() != release["sha256"]:
        part.unlink(missing_ok=True)
        raise UpdateError("The downloaded file does not match the release's checksum, so it was deleted.")
    part.replace(target)
    return target


def install(setup: Path, release: dict, start: Any = subprocess.Popen) -> None:
    """Check the file once more and start the setup without its pages. It closes Pronto itself."""
    if hashlib.sha256(setup.read_bytes()).hexdigest() != release["sha256"]:
        raise UpdateError("The setup file changed after it was downloaded, so it was not run.")
    start([str(setup), "/SILENT"], close_fds=True)
