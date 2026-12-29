"""Where AI models are kept, and moving that to another drive.

Ollama keeps every model in one folder (OLLAMA_MODELS), so this is one choice for all models, not one per model. Changing it
never deletes anything: models are copied, each file is checked against the checksum in its name, and the old folder stays.
"""
from __future__ import annotations

import hashlib
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

log = logging.getLogger("jarvis.models")
GB = 1024 ** 3
CHUNK = 8 * 1024 * 1024


def drives() -> list[dict]:
    """Drives a model folder could go on: {"root", "free_gb", "total_gb", "external"}, most free space first."""
    import psutil

    found = []
    for part in psutil.disk_partitions(all=False):
        if "cdrom" in part.opts or not part.fstype or "ro" in part.opts.split(","):
            continue
        try:
            use = shutil.disk_usage(part.mountpoint)
        except OSError:
            continue            # an empty card reader or a locked drive
        found.append({"root": part.mountpoint, "free_gb": use.free / GB, "total_gb": use.total / GB, "external": is_external(part.mountpoint)})
    return sorted(found, key=lambda d: -d["free_gb"])


def is_external(root: str) -> bool:
    """USB and other removable drives: slower to load from, and they can be unplugged."""
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes

    letter = os.path.splitdrive(str(root))[0]
    if ctypes.windll.kernel32.GetDriveTypeW(letter + "\\") == 2:
        return True

    class Query(ctypes.Structure):
        _fields_ = [("PropertyId", wintypes.DWORD), ("QueryType", wintypes.DWORD), ("Extra", ctypes.c_byte * 1)]

    create = ctypes.windll.kernel32.CreateFileW
    create.restype = wintypes.HANDLE
    handle = create(f"\\\\.\\{letter}", 0, 3, None, 3, 0, None)
    if handle in (None, wintypes.HANDLE(-1).value):
        return False
    try:
        out, got = ctypes.create_string_buffer(1024), wintypes.DWORD()
        ok = ctypes.windll.kernel32.DeviceIoControl(wintypes.HANDLE(handle), 0x2D1400, ctypes.byref(Query(0, 0)), ctypes.sizeof(Query),
                                                    out, len(out), ctypes.byref(got), None)
        return bool(ok) and int.from_bytes(out.raw[28:32], "little") == 7       # STORAGE_BUS_TYPE: BusTypeUsb
    finally:
        ctypes.windll.kernel32.CloseHandle(wintypes.HANDLE(handle))


def model_files(folder: Path) -> list[tuple[Path, int]]:
    """Finished model files in a models folder, without half-finished downloads."""
    out = []
    for sub in ("blobs", "manifests"):
        base = folder / sub
        if base.is_dir():
            out += [(f, f.stat().st_size) for f in sorted(base.rglob("*")) if f.is_file() and "-partial" not in f.name and f.suffix != ".part"]
    return out


def size_gb(folder: Path) -> float:
    return sum(n for _f, n in model_files(folder)) / GB


def problem_with(target: Path, current: Path, need_gb: float) -> str:
    """Why the models can't go in this folder, in words for the user, or "" when they can."""
    if not target.is_absolute() or not Path(target.anchor).exists():
        return f"{target.anchor or target} isn't connected."
    a, b = target.resolve(), current.resolve()
    if a == b:
        return "Your models are already in this folder."
    if a == Path(a.anchor):
        return "Choose a folder on the drive, not the whole drive."
    if a.is_relative_to(b) or b.is_relative_to(a):
        return "Choose a folder that is not inside the current models folder, or around it."
    windows = Path(os.environ.get("SystemRoot") or r"C:\Windows").resolve()
    if a.is_relative_to(windows) or (target.exists() and not target.is_dir()):
        return "Models can't be kept there. Choose another folder."
    try:
        existed = target.exists()
        target.mkdir(parents=True, exist_ok=True)
        probe = target / ".pronto-write-test"
        probe.write_bytes(b"ok")
        probe.unlink()
        if not existed:
            target.rmdir()
    except OSError as e:
        return f"Pronto can't write to that folder ({e.strerror or e})."
    here = target if target.exists() else Path(target.anchor)
    free = shutil.disk_usage(here).free / GB
    already = size_gb(target) if target.exists() else 0.0
    if need_gb and free < need_gb - already + 1:
        return f"Your models need {need_gb:.0f} GB and {target.anchor} has {free:.0f} GB free."
    return ""


def copy_models(source: Path, target: Path, on_progress: Callable[[int, str], None] | None = None,
                stop: threading.Event | None = None) -> tuple[int, int]:
    """Copy every model file that is not there yet. Returns (files copied, files already there). The source is only read."""
    files = model_files(source)
    # Manifests go last: Ollama lists a model as soon as it sees one, so its weights have to be there first.
    files.sort(key=lambda f: "manifests" in f[0].relative_to(source).parts[:1])
    total, done, copied, there, last = sum(n for _f, n in files) or 1, 0, 0, 0, -1
    for f, size in files:
        out = target / f.relative_to(source)
        if out.is_file() and out.stat().st_size == size:
            there, done = there + 1, done + size
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        part, digest = out.with_name(out.name + ".part"), hashlib.sha256()
        try:
            with f.open("rb") as src, part.open("wb") as dst:
                while block := src.read(CHUNK):
                    if stop is not None and stop.is_set():
                        raise InterruptedError("Stopped. Nothing was changed, and your models are where they were.")
                    dst.write(block)
                    digest.update(block)
                    done += len(block)
                    pct = int(done * 100 / total)
                    if on_progress and pct != last:
                        last = pct
                        on_progress(pct, f"Copying models: {done / GB:.1f} of {total / GB:.1f} GB")
            if f.name.startswith("sha256-") and digest.hexdigest() != f.name[7:]:
                raise OSError(f"{f.name[:20]} was damaged while copying. Nothing was changed. Check the drive and try again.")
            os.replace(part, out)
        finally:
            part.unlink(missing_ok=True)
        copied += 1
    return copied, there


def remember(folder: Path) -> None:
    """Make Ollama use this folder from now on, also when it is started without Pronto."""
    os.environ["OLLAMA_MODELS"] = str(folder)
    if os.name != "nt":
        return
    import ctypes
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "OLLAMA_MODELS", 0, winreg.REG_SZ, str(folder))
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x1A, 0, "Environment", 2, 2000, None)      # tell running programs


def own_setting() -> str:
    """The models folder chosen inside the Ollama app itself. It wins over ours when that app starts Ollama."""
    import sqlite3

    db = Path(os.path.expandvars(r"%LOCALAPPDATA%\Ollama\db.sqlite"))
    if os.name != "nt" or not db.is_file():
        return ""
    try:
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=1)
        try:
            row = con.execute("select models from settings").fetchone()
        finally:
            con.close()
        return str(row[0] or "") if row else ""
    except sqlite3.Error:
        return ""


def restart_ollama() -> tuple[bool, str]:
    """Close Ollama and start it again so that it reads the new folder. The user has agreed to this in the window."""
    import psutil

    from openpronto.models import auto_runtime

    names = {"ollama.exe", "ollama app.exe"} if os.name == "nt" else {"ollama"}
    running = [p for p in psutil.process_iter(["name", "exe"]) if (p.info["name"] or "").lower() in names]
    tray = next((p.info["exe"] for p in running if (p.info["name"] or "").lower() == "ollama app.exe" and p.info["exe"]), None)
    # The tray app first, or it starts its server again.
    for p in sorted(running, key=lambda p: (p.info["name"] or "").lower() != "ollama app.exe"):
        try:
            p.terminate()
        except psutil.Error:
            pass
    psutil.wait_procs(running, timeout=10)
    if tray and not own_setting():
        try:
            subprocess.Popen([tray], env=dict(os.environ), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                try:
                    auto_runtime._http_json(f"{auto_runtime.LLM.host.rstrip('/')}/api/tags", timeout=1.5)
                    return True, "Ollama restarted."
                except Exception:
                    time.sleep(0.5)
        except OSError as e:
            log.warning("could not start the Ollama app again: %s", e)
    ok, said = auto_runtime.ensure_ollama_healthy(wait_s=25)
    return ok, said[-1] if said else "Ollama restarted."


def change_folder(target: Path, current: Path, copy: bool, on_progress: Callable[[int, str], None] | None = None,
                  stop: threading.Event | None = None) -> str:
    """Do the whole change and return a sentence for the user. If Ollama won't start with the new folder, the old one comes back."""
    if copy:
        copy_models(current, target, on_progress, stop)
    target.mkdir(parents=True, exist_ok=True)
    if on_progress:
        on_progress(-1, "Restarting Ollama…")
    remember(target)
    ok, said = restart_ollama()
    if not ok:
        remember(current)
        restart_ollama()
        raise RuntimeError(f"Ollama didn't start with the new folder, so the old one is in use again. ({said})")
    text = f"New models go to {target} from now on."
    if copy and model_files(current):
        text += f" Your old copies are still in {current}. Once everything works, you can delete that folder to free {size_gb(current):.0f} GB."
    other = own_setting()
    if other and Path(other) != target:
        text += f" The Ollama app has its own setting ({other}). Change it there too, or it will use that folder after a restart."
    return text


if __name__ == "__main__":
    for d in drives():
        print(f"{d['root']}  {d['free_gb']:.0f} of {d['total_gb']:.0f} GB free{'  external' if d['external'] else ''}", file=sys.stdout)
