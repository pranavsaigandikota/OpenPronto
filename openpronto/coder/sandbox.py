"""Runs code the model wrote inside a Windows AppContainer, the same isolation Store apps get.

The code gets one empty folder and nothing else: no network (not even this PC's own ports), no access to the user's
files, a memory and time limit, and every process it starts ends with it. Nothing has to be downloaded and no admin
rights are needed. Files it should work on are copied in; files it makes stay in its folder for the user to look at.

There is no fallback. If Windows can't isolate the code, it is not run.
"""
from __future__ import annotations

import ctypes
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

log = logging.getLogger("jarvis.sandbox")

PROFILE = "OpenPronto.CodeSandbox"
SECONDS = 60
MEMORY_MB = 1024
PROCESSES = 16
MAX_OUTPUT = 20_000_000          # bytes written to the screen before a runaway loop is stopped
MAX_FOLDER = 500_000_000         # bytes in its folder
MAX_COPY_IN = 200_000_000
KEEP_RUNS = 20

_lock = threading.Lock()
_sid_text = ""
_granted: set[str] = set()

if os.name == "nt":
    from ctypes import wintypes as w

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _adv = ctypes.WinDLL("advapi32", use_last_error=True)

    class _SidAttr(ctypes.Structure):
        _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", w.DWORD)]

    class _SecurityCapabilities(ctypes.Structure):
        _fields_ = [("AppContainerSid", ctypes.c_void_p), ("Capabilities", ctypes.POINTER(_SidAttr)),
                    ("CapabilityCount", w.DWORD), ("Reserved", w.DWORD)]

    class _StartupInfo(ctypes.Structure):
        _fields_ = [("cb", w.DWORD), ("lpReserved", w.LPWSTR), ("lpDesktop", w.LPWSTR), ("lpTitle", w.LPWSTR),
                    ("dwX", w.DWORD), ("dwY", w.DWORD), ("dwXSize", w.DWORD), ("dwYSize", w.DWORD),
                    ("dwXCountChars", w.DWORD), ("dwYCountChars", w.DWORD), ("dwFillAttribute", w.DWORD), ("dwFlags", w.DWORD),
                    ("wShowWindow", w.WORD), ("cbReserved2", w.WORD), ("lpReserved2", ctypes.c_void_p),
                    ("hStdInput", w.HANDLE), ("hStdOutput", w.HANDLE), ("hStdError", w.HANDLE)]

    class _StartupInfoEx(ctypes.Structure):
        _fields_ = [("StartupInfo", _StartupInfo), ("lpAttributeList", ctypes.c_void_p)]

    class _ProcessInfo(ctypes.Structure):
        _fields_ = [("hProcess", w.HANDLE), ("hThread", w.HANDLE), ("dwProcessId", w.DWORD), ("dwThreadId", w.DWORD)]

    class _SecurityAttributes(ctypes.Structure):
        _fields_ = [("nLength", w.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p), ("bInheritHandle", w.BOOL)]

    class _BasicLimits(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64), ("LimitFlags", w.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", w.DWORD), ("Affinity", ctypes.c_size_t), ("PriorityClass", w.DWORD), ("SchedulingClass", w.DWORD)]

    class _ExtendedLimits(ctypes.Structure):
        _fields_ = [("Basic", _BasicLimits), ("IoInfo", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    _k32.CreateJobObjectW.restype = _k32.CreateFileW.restype = w.HANDLE
    _k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
    _k32.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.c_void_p, w.DWORD, w.DWORD, w.HANDLE]
    _k32.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    _k32.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    _k32.TerminateJobObject.argtypes = [w.HANDLE, w.UINT]
    _k32.TerminateProcess.argtypes = [w.HANDLE, w.UINT]
    _k32.ResumeThread.argtypes = [w.HANDLE]
    _k32.CloseHandle.argtypes = [w.HANDLE]
    _k32.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    _k32.GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]
    _k32.InitializeProcThreadAttributeList.argtypes = [ctypes.c_void_p, w.DWORD, w.DWORD, ctypes.POINTER(ctypes.c_size_t)]
    _k32.UpdateProcThreadAttribute.argtypes = [ctypes.c_void_p, w.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p]
    _k32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
    _k32.CreateProcessW.argtypes = [w.LPCWSTR, w.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, w.BOOL, w.DWORD, ctypes.c_void_p, w.LPCWSTR,
                                    ctypes.c_void_p, ctypes.POINTER(_ProcessInfo)]
    _k32.LocalFree.argtypes = [ctypes.c_void_p]
    _adv.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(w.LPWSTR)]
    _adv.ConvertStringSidToSidW.argtypes = [w.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
    _adv.FreeSid.argtypes = [ctypes.c_void_p]


class SandboxError(RuntimeError):
    """Windows would not isolate the code, so it was not run."""


def _container_sid() -> str:
    """The security ID of Pronto's container, made on first use."""
    global _sid_text
    if _sid_text:
        return _sid_text
    userenv = ctypes.WinDLL("userenv")
    sid = ctypes.c_void_p()
    hr = userenv.CreateAppContainerProfile(w.LPCWSTR(PROFILE), w.LPCWSTR("Pronto code sandbox"), w.LPCWSTR("Runs code Pronto wrote, without network or file access"),
                                           None, 0, ctypes.byref(sid)) & 0xFFFFFFFF
    if hr == 0x800700B7:         # it exists already
        hr = userenv.DeriveAppContainerSidFromAppContainerName(w.LPCWSTR(PROFILE), ctypes.byref(sid)) & 0xFFFFFFFF
    if hr or not sid:
        raise SandboxError(f"Windows could not make an isolated container (0x{hr:08X})")
    text = w.LPWSTR()
    try:
        if not _adv.ConvertSidToStringSidW(sid, ctypes.byref(text)):
            raise SandboxError("Windows could not name the isolated container")
        _sid_text = str(text.value)
        _k32.LocalFree(ctypes.cast(text, ctypes.c_void_p))
    finally:
        _adv.FreeSid(sid)
    return _sid_text


def _grant(folder: Path, rights: str) -> None:
    """Let the container, and nothing else new, into one folder."""
    r = subprocess.run(["icacls", str(folder), "/grant", f"*{_container_sid()}:(OI)(CI){rights}", "/Q"],
                       capture_output=True, text=True, errors="replace", creationflags=subprocess.CREATE_NO_WINDOW, timeout=120)
    if r.returncode:
        raise SandboxError(f"Windows did not give the container access to {folder}")


def _take_back(folder: Path) -> None:
    """End the container's access to a finished run. Every run has the same ID, so a later one could read and change these files."""
    try:
        r = subprocess.run(["icacls", str(folder), "/remove:g", f"*{_container_sid()}", "/Q"],
                           capture_output=True, text=True, errors="replace", creationflags=subprocess.CREATE_NO_WINDOW, timeout=120)
        if r.returncode:
            log.warning("the sandbox still has access to %s", folder)
    except (OSError, subprocess.TimeoutExpired) as e:
        log.warning("the sandbox still has access to %s: %s", folder, e)


def _python() -> Path:
    base = getattr(sys, "_base_executable", "") or sys.executable
    exe = Path(base)
    plain = exe.with_name("python.exe")          # Pronto itself runs on pythonw.exe, which prints nothing
    return (plain if plain.is_file() else exe).resolve()        # uv's folder is a link, and rights given to a link don't reach its target


# Python makes temporary folders for their owner alone, which on Windows shuts out the container that made them.
_AT_START = """import os
_mkdir = os.mkdir


def mkdir(path, mode=0o777, *, dir_fd=None):
    return _mkdir(path, 0o777 if mode == 0o700 else mode, dir_fd=dir_fd)


os.mkdir = mkdir
"""


def _at_start(root: Path) -> dict[str, str]:
    """The setting that makes Python in the container run ``_AT_START`` first. The container can read that file and not change it."""
    folder = root / "start"
    file = folder / "sitecustomize.py"
    if not file.is_file() or file.read_text(encoding="utf-8") != _AT_START:
        folder.mkdir(exist_ok=True)
        file.write_text(_AT_START, encoding="utf-8", newline="\n")
    if str(folder) not in _granted:
        _grant(folder, "RX")
        _granted.add(str(folder))
    return {"PYTHONPATH": str(folder)}


def _shared_with_apps(folder: Path) -> bool:
    """Windows lets every app container read Program Files and its own folder."""
    roots = [os.environ.get(k) for k in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "SystemRoot")]
    return any(r and folder.is_relative_to(Path(r)) for r in roots)


def runtimes() -> dict[str, Path]:
    """The languages this PC can run: name -> program."""
    if os.name != "nt":
        return {}
    found = {"python": _python()}
    node = shutil.which("node")
    if node and Path(node).suffix.lower() == ".exe" and _shared_with_apps(Path(node)):
        found["javascript"] = Path(node)
    shell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if shell.is_file():
        found["powershell"] = shell
    return found


def available() -> bool:
    """AppContainers exist since Windows 8."""
    return os.name == "nt" and sys.getwindowsversion() >= (6, 2)


_SCRIPT = {"python": "main.py", "javascript": "main.js", "powershell": "main.ps1"}
_NAMES = {"py": "python", "python3": "python", "js": "javascript", "node": "javascript", "nodejs": "javascript", "node.js": "javascript", "ps1": "powershell", "pwsh": "powershell"}


def language(name: str) -> str:
    name = (name or "python").strip().lower()
    return _NAMES.get(name, name)


def _command(lang: str, exe: Path, folder: Path) -> list[str]:
    script = str(folder / _SCRIPT[lang])
    if lang == "python":
        return [str(exe), "-P", "-s", "-X", "utf8", "-u", script]
    if lang == "powershell":
        return [str(exe), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", script]
    return [str(exe), "--preserve-symlinks", "--preserve-symlinks-main", script]     # else Node looks at C:\\ itself, which is closed to it


def _environment(folder: Path, exe: Path, extra: dict[str, str] | None = None) -> ctypes.Array:
    """Only what programs need to start. Pronto's own environment can hold keys and tokens."""
    keep = {k: os.environ[k] for k in ("SystemRoot", "SystemDrive", "windir", "ComSpec", "PATHEXT", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE") if k in os.environ}
    root = keep.get("SystemRoot", r"C:\Windows")
    here = str(folder)
    keep |= {"PATH": os.pathsep.join([str(exe.parent), rf"{root}\System32", root]), "TEMP": here, "TMP": here, "USERPROFILE": here,
             "HOME": here, "APPDATA": here, "LOCALAPPDATA": here, "PYTHONDONTWRITEBYTECODE": "1"} | (extra or {})
    return ctypes.create_unicode_buffer("".join(f"{k}={v}\0" for k, v in sorted(keep.items(), key=lambda kv: kv[0].upper())) + "\0")


def _folder_size(folder: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(folder):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def _launch(argv: list[str], folder: Path, exe: Path, out_path: Path, seconds: float, stopped,
            extra: dict[str, str] | None = None, cwd: Path | None = None) -> tuple[int, str]:
    """(exit code, why it was stopped or "")."""
    sid = ctypes.c_void_p()
    if not _adv.ConvertStringSidToSidW(_container_sid(), ctypes.byref(sid)):
        raise SandboxError("Windows could not read the container's ID")
    handles: list[int] = []
    attrs = None
    try:
        inherit = _SecurityAttributes(ctypes.sizeof(_SecurityAttributes), None, True)
        invalid = w.HANDLE(-1).value
        out = _k32.CreateFileW(str(out_path), 0x40000000, 3, ctypes.byref(inherit), 2, 0x80, None)
        nul = _k32.CreateFileW("NUL", 0x80000000, 3, ctypes.byref(inherit), 3, 0, None)
        if out == invalid or nul == invalid:
            raise SandboxError("Windows could not open the output file")
        handles += [out, nul]
        job = _k32.CreateJobObjectW(None, None)
        if not job:
            raise SandboxError("Windows could not limit the program")
        handles.append(job)
        limits = _ExtendedLimits()
        limits.Basic.LimitFlags = 0x2000 | 0x200 | 0x8 | 0x400      # end with the job, job memory, process count, no crash box
        limits.Basic.ActiveProcessLimit = PROCESSES
        limits.JobMemoryLimit = MEMORY_MB * 1024 * 1024
        if not _k32.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            raise SandboxError("Windows could not limit the program")
        no_screen = w.DWORD(0x1 | 0x2 | 0x4 | 0x8 | 0x10 | 0x20 | 0x40 | 0x80)      # no clipboard, other windows, shutdown or display settings
        if not _k32.SetInformationJobObject(job, 4, ctypes.byref(no_screen), ctypes.sizeof(no_screen)):
            raise SandboxError("Windows could not keep the program away from other windows")

        size = ctypes.c_size_t()
        _k32.InitializeProcThreadAttributeList(None, 2, 0, ctypes.byref(size))
        attrs = ctypes.create_string_buffer(size.value)
        if not _k32.InitializeProcThreadAttributeList(attrs, 2, 0, ctypes.byref(size)):
            attrs = None
            raise SandboxError("Windows could not prepare the container")
        caps = _SecurityCapabilities(sid, None, 0, 0)               # no capabilities at all, so no network
        shared = (w.HANDLE * 2)(out, nul)                           # and no other handle of Pronto's
        if not (_k32.UpdateProcThreadAttribute(attrs, 0, 0x00020009, ctypes.byref(caps), ctypes.sizeof(caps), None, None)
                and _k32.UpdateProcThreadAttribute(attrs, 0, 0x00020002, shared, ctypes.sizeof(shared), None, None)):
            raise SandboxError("Windows could not prepare the container")
        start = _StartupInfoEx()
        start.StartupInfo.cb = ctypes.sizeof(start)
        start.StartupInfo.dwFlags = 0x100
        start.StartupInfo.hStdInput, start.StartupInfo.hStdOutput, start.StartupInfo.hStdError = nul, out, out
        start.lpAttributeList = ctypes.cast(attrs, ctypes.c_void_p)
        info = _ProcessInfo()
        line = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
        flags = 0x00080000 | 0x00000400 | 0x00000004 | 0x08000000   # extended start info, unicode environment, suspended, no window
        if not _k32.CreateProcessW(str(exe), line, None, None, True, flags, _environment(folder, exe, extra), str(cwd or folder), ctypes.byref(start), ctypes.byref(info)):
            raise SandboxError(f"Windows did not start the isolated program (error {ctypes.get_last_error()})")
        handles += [info.hProcess, info.hThread]
        if not _k32.AssignProcessToJobObject(job, info.hProcess):   # it is still suspended, so nothing has run yet
            _k32.TerminateProcess(info.hProcess, 1)
            raise SandboxError("Windows could not limit the program")
        _k32.ResumeThread(info.hThread)
        end, why, checked = time.monotonic() + seconds, "", 0.0
        while _k32.WaitForSingleObject(info.hProcess, 100) == 0x102:
            now = time.monotonic()
            if now > end:
                why = f"it ran longer than {seconds:.0f} seconds"
            elif stopped is not None and stopped():
                why = "you stopped the task"
            elif now - checked > 1:
                checked = now
                if out_path.stat().st_size > MAX_OUTPUT:
                    why = "it printed without end"
                elif _folder_size(folder) > MAX_FOLDER:
                    why = "it filled its folder"
            if why:
                break
        _k32.TerminateJobObject(job, 1)                             # also ends anything it left running
        _k32.WaitForSingleObject(info.hProcess, 5000)
        code = w.DWORD()
        _k32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
        return ctypes.c_int32(code.value).value, why
    finally:
        if attrs is not None:
            _k32.DeleteProcThreadAttributeList(attrs)
        for h in handles:
            _k32.CloseHandle(h)
        _k32.LocalFree(sid)


def _tidy(root: Path) -> None:
    """Old runs go, except those that left a file behind."""
    runs = sorted((p for p in root.glob("run-*") if p.is_dir()), key=lambda p: p.name)
    for old in runs[:-KEEP_RUNS]:
        if not (old / ".kept").exists():
            shutil.rmtree(old, ignore_errors=True)


def run(code: str, lang: str = "python", files: list[Path] | None = None, root: Path | None = None, seconds: float = SECONDS, stopped=None, into: str = "",
        base: Path | None = None, dirs: list[Path] | None = None) -> dict:
    """Run ``code`` in the container, with copies of ``files`` beside it. With ``into`` they go into a folder of that name, where the code also starts,
    in the same subfolders as below ``base``; ``dirs`` are made there too. {"exit", "stopped", "output", "folder", "made"}; raises SandboxError if it can't be isolated."""
    if not available():
        raise SandboxError("Isolated runs need Windows 8 or newer")
    lang = language(lang)
    programs = runtimes()
    if lang not in programs:
        raise SandboxError(f"This PC can't run {lang} in the sandbox. Use one of: {', '.join(programs)}")
    root = Path(root or Path(tempfile.gettempdir()) / "pronto-sandbox")
    root.mkdir(parents=True, exist_ok=True)
    with _lock:
        exe = programs[lang]
        if lang == "python" and str(exe) not in _granted:
            if not _shared_with_apps(exe):
                _grant(exe.parent, "RX")            # reading Python itself, nothing more
            _granted.add(str(exe))
        folder = root / f"run-{time.strftime('%Y%m%d-%H%M%S')}-{os.urandom(2).hex()}"
        folder.mkdir()
        out_path = root / f"{folder.name}.txt"      # outside its folder, so the program can't change what it printed
        try:
            _grant(folder, "M")
            size = 0
            work = folder / Path(into).name if into else folder
            work.mkdir(exist_ok=True)
            for d in dirs or []:
                (work / d.relative_to(base)).mkdir(parents=True, exist_ok=True)
            for f in files or []:
                size += f.stat().st_size
                if size > MAX_COPY_IN:
                    raise SandboxError("Those files are too big to copy into the sandbox (200 MB at most)")
                copy = work / (f.relative_to(base) if base else f.name)
                copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, copy)
            (folder / _SCRIPT[lang]).write_text(code, encoding="utf-8-sig" if lang == "powershell" else "utf-8")
            before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in folder.rglob("*") if p.is_file()}
            exit_code, why = _launch(_command(lang, exe, folder), folder, exe, out_path, seconds, stopped,
                                     _at_start(root) if lang == "python" else None, work)
            with out_path.open("rb") as f:
                output = f.read(400_000).decode("utf-8", errors="replace")
            made = []
            for base, dirs, names in os.walk(folder):
                dirs[:] = [d for d in dirs if not _is_link(Path(base) / d)]
                for n in names:
                    p = Path(base) / n
                    if _is_link(p):
                        continue
                    st = os.lstat(p)
                    if before.get(p) != (st.st_mtime_ns, st.st_size):
                        made.append(p)
            if made:
                (folder / ".kept").touch()
            return {"exit": exit_code, "stopped": why, "output": output.replace("\r\n", "\n"), "folder": folder, "made": sorted(made)}
        finally:
            _take_back(folder)
            out_path.unlink(missing_ok=True)
            _tidy(root)


def run_copy(project: Path, lang: str, args: list[str], skip: set[str], root: Path | None = None, seconds: float = SECONDS, stopped=None,
             made: dict[str, bytes] | None = None) -> dict:
    """Run a program of a project on a copy of it, in the container: tests can't change the project. {"exit", "stopped", "output"}

    ``made`` holds the files earlier runs left behind. They are put into the copy, and it is brought up to date afterwards, so that
    a program that saves something can be tried in several steps.
    """
    if not available():
        raise SandboxError("Isolated runs need Windows 8 or newer")
    programs = runtimes()
    if lang not in programs:
        raise SandboxError(f"This PC can't run {lang} in the sandbox")
    root = Path(root or Path(tempfile.gettempdir()) / "pronto-sandbox")
    root.mkdir(parents=True, exist_ok=True)
    with _lock:
        exe = programs[lang]
        if lang == "python" and str(exe) not in _granted:
            if not _shared_with_apps(exe):
                _grant(exe.parent, "RX")
            _granted.add(str(exe))
        folder = root / f"copy-{time.strftime('%Y%m%d-%H%M%S')}-{os.urandom(2).hex()}"
        folder.mkdir()
        out_path = root / f"{folder.name}.txt"
        try:
            _grant(folder, "M")
            size = 0
            for base, dirs, names in os.walk(project):
                dirs[:] = [d for d in dirs if d not in skip and not _is_link(Path(base) / d)]
                to = folder / Path(base).relative_to(project)
                to.mkdir(exist_ok=True)
                for n in names:
                    p = Path(base) / n
                    if _is_link(p):
                        continue
                    size += p.stat().st_size
                    if size > MAX_COPY_IN:
                        raise SandboxError("The project is too big to copy into the sandbox (200 MB at most)")
                    shutil.copyfile(p, to / n)
            for name, data in (made or {}).items():
                (folder / name).parent.mkdir(parents=True, exist_ok=True)
                (folder / name).write_bytes(data)
            before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in folder.rglob("*") if p.is_file()} if made is not None else {}
            flags = ["-X", "utf8", "-u"] if lang == "python" else []
            extra = {"NODE_OPTIONS": "--preserve-symlinks --preserve-symlinks-main"} if lang == "javascript" else _at_start(root)
            exit_code, why = _launch([str(exe), *flags, *args], folder, exe, out_path, seconds, stopped, extra)
            if made is not None:
                _keep_made(folder, before, made)
            with out_path.open("rb") as f:
                output = f.read(400_000).decode("utf-8", errors="replace")
            return {"exit": exit_code, "stopped": why, "output": output.replace("\r\n", "\n").replace(str(folder) + os.sep, "").replace(str(folder), ".")}
        finally:
            out_path.unlink(missing_ok=True)
            shutil.rmtree(folder, ignore_errors=True)
            if folder.exists():             # a file was still in use
                _take_back(folder)


def _keep_made(folder: Path, before: dict, made: dict[str, bytes]) -> None:
    now = {}
    for base, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if d != "__pycache__" and not _is_link(Path(base) / d)]
        for n in names:
            p = Path(base) / n
            if not _is_link(p):
                now[p] = os.lstat(p)
    for p in before.keys() - now.keys():
        made.pop(p.relative_to(folder).as_posix(), None)
    for p, st in now.items():
        name = p.relative_to(folder).as_posix()
        if before.get(p) != (st.st_mtime_ns, st.st_size) and st.st_size < 5_000_000 and len(made) < 200:
            made[name] = p.read_bytes()


def _is_link(p: Path) -> bool:
    """A link the program made could point at the user's own files."""
    try:
        return bool(os.lstat(p).st_file_attributes & 0x400)
    except (OSError, AttributeError):
        return True
