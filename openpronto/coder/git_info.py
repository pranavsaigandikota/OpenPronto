"""What changed in a Git project, read without running anything the project itself defines."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

LIMIT = 12_000
# A project's own settings can name programs for Git to run while it only looks (a file monitor, a diff viewer, a content filter).
_QUIET = ["-c", "core.fsmonitor=false", "-c", "core.hooksPath=", "-c", "core.pager=cat", "-c", "diff.external=", "-c", "log.showSignature=false", "--no-optional-locks"]
_RUNS_PROGRAMS = re.compile(r"filter\..+\.(?:clean|smudge|process)|include\.path|includeif\..+", re.I | re.S)
_GIT_LFS = re.compile(r"git-lfs (?:(?:clean|smudge)(?: --skip)? -- %f|filter-process(?: --skip)?)")     # the whole value, or a command could hide behind it
_THIS_ONLY = "--ignore-submodules=all"         # a submodule has settings of its own, which can name programs too
ASKS = re.compile(r"\bgit\b|\b(?:un)?commit(?:s|ted)?\b|\bdiffs?\b|\b(?:un)?staged\b|\bbranch(?:es)?\b|\bpull request\b|\bwhat (?:have i |did i |has )?changed?\b[^.?!]{0,40}\b(?:code|project|repo(?:sitory)?)\b", re.I)


def project_of(path: Path) -> Path | None:
    p = path if path.is_dir() else path.parent
    for folder in (p, *p.parents):
        if (folder / ".git").exists():
            return folder
    return None


def _git(root: Path, *args: str) -> str:
    git = shutil.which("git")
    if not git:
        raise RuntimeError("Git is not installed on this PC")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {"GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "GIT_ALLOW_PROTOCOL": "none"}      # nothing is fetched
    r = subprocess.run([git, *_QUIET, "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20,
                       env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode:
        raise RuntimeError((r.stderr or "Git failed").strip().splitlines()[-1][:300])
    return r.stdout


def _refuse(root: Path) -> str:
    """Why this project is not looked at, or ""."""
    # Every setting with where it comes from: a project has a second settings file, config.worktree, that --local leaves out.
    listed = _git(root, "config", "--list", "--show-scope", "--no-includes", "-z").split("\0")
    odd = []
    for scope, setting in zip(listed[::2], listed[1::2]):
        name, _, value = setting.partition("\n")
        if scope in ("local", "worktree") and _RUNS_PROGRAMS.fullmatch(name) and not (name.lower().startswith("filter.") and _GIT_LFS.fullmatch(value)):
            odd.append(f"{name}={value}")
    if odd:
        return f"This project's own Git settings start a program ({odd[0][:80]}), so Pronto did not look at it."
    # core.worktree makes any folder look like the project's files, so "what changed" would show what is in it.
    top = _git(root, "rev-parse", "--show-toplevel").strip()
    return "" if os.path.normcase(os.path.realpath(top)) == os.path.normcase(os.path.realpath(root)) else f"This project's own Git settings point to another folder ({top}), so Pronto did not look at it."


def changes(folder: str) -> str:
    """Branch, changed files, the changes themselves and the last commits."""
    from openpronto.tools.pc_tools import _path

    root = project_of(_path(folder))
    if root is None:
        return f"{_path(folder)} is not in a Git project."
    try:
        if why := _refuse(root):
            return why
        status = _git(root, "status", "--short", "--branch", "--untracked-files=normal", _THIS_ONLY)
        first, _, files = status.partition("\n")
        parts = [f"Git project {root}", f"Branch: {first.removeprefix('## ')}", f"Changed files:\n{files.rstrip()[:3000]}" if files.strip() else "No uncommitted changes."]
        try:
            log = _git(root, "log", "-8", "--date=short", "--format=%h %ad %s")
        except RuntimeError:
            return "\n\n".join(parts + ["No commits yet."])
        parts.append(f"Last commits:\n{log.rstrip()}")
        diff = _git(root, "diff", "HEAD", "--no-ext-diff", "--no-textconv", "--no-color", _THIS_ONLY, "--stat-width=100", "--patch-with-stat")
        if diff.strip():
            parts.append("Changes since the last commit:\n" + (diff if len(diff) <= LIMIT else diff[:LIMIT] + f"\n[{len(diff) - LIMIT:,} more characters; use read_file for the rest]"))
        return "\n\n".join(parts)
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        return f"Git could not read {root}: {e}"


def one_line(path: Path) -> str:
    """The state of the project around ``path``, short enough to add to a request about its code."""
    root = project_of(path)
    if root is None:
        return ""
    try:
        if _refuse(root):
            return ""
        first, _, files = _git(root, "status", "--short", "--branch", "--untracked-files=no", _THIS_ONLY).partition("\n")
    except (RuntimeError, OSError, subprocess.TimeoutExpired):
        return ""
    names = [line[3:] for line in files.splitlines() if line.strip()]
    changed = f"{len(names)} uncommitted: {', '.join(names[:8])}{' and more' if len(names) > 8 else ''}" if names else "nothing uncommitted"
    return f"{root} is a Git project on branch {first.removeprefix('## ').split('...')[0]}, {changed}."


_ABOUT = re.compile(r"\bgit (?:status|log|diff|history|branch)\b|\b(?:since|in|from) (?:my|the|your) last commit\b|\b(?:un)?committed (?:changes|files|work)\b|\bwhat(?:'s| is| has| have| did)?\b[^.?!]{0,40}\b(?:commit(?:ted)?|staged)\b", re.I)


def about_project(text: str) -> bool:
    """A question about the state of a repository, not every sentence with the word "commit" or "branch" in it."""
    return bool(_ABOUT.search(text or ""))
