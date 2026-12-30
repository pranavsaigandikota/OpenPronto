"""Creative programs on this PC that Pronto works with itself. First Blender; OBS Studio is in ``obs.py``.

The model writes a script for Blender, and Pronto does the rest: it checks the script, shows it to the user, runs it in a Blender
without a window, saves the scene as a new file and makes a picture of it. The original scene is only read.

``problem`` refuses scripts that reach for files, programs, the network or Blender's own settings. It works from a short list of what is
allowed and lowers the risk a lot, but Blender has no sandbox: an approved script runs with the user's own rights, as an approved command
does. That is why every script is shown before it runs. ``pronto_scene.py`` holds a second, smaller set of limits inside Blender.
"""
from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from openpronto.safety import file_guard, net_policy
from openpronto.system import features

RUNNER = Path(__file__).resolve().parents[1] / "media" / "blender_kit" / "pronto_scene.py"
SECONDS = 180                       # for one job, the picture included
PICTURE = (960, 720)
LONGEST = 40_000                    # characters in a script
ACTIONS = ("look", "run", "render")
GET_BLENDER = "Blender is not installed, or Pronto can't find it. It is free: https://www.blender.org/download. If it is somewhere unusual, set BLENDER_EXE to the full path of blender.exe."

BLENDER = {"type": "function", "function": {
    "name": "blender",
    "description": (
        "Blender on this PC. Use it for every request to make or change something in 3D; don't give the user a script to paste.\n"
        "run: runs a Python (bpy) script that you write. Without file it starts in an empty scene; with file it works on a copy of that .blend. "
        "Pronto then saves a new .blend, adds camera and light if there are none, and makes a picture. So the script only builds: no saving, rendering, files or clearing the scene.\n"
        "look: lists objects, sizes and materials of a .blend. render: a picture through its own camera.\n"
        "Script facts: units are metres and z is up. primitive_cube_add(size=1, location=(x,y,z), scale=(sx,sy,sz)) is sx by sy by sz metres with its CENTRE at location. A cylinder has radius and depth, a cone radius1 (bottom), radius2 (top) and depth, "
        "also centred, so something standing on the ground has z = half its height. Parts must touch or overlap slightly. Work out positions from variables, never by eye. Rotations are in radians. Build it from all the parts and small details a person expects to see, in fitting colours, with bpy.ops.object.shade_smooth() on round things. After each add, take obj = bpy.context.active_object, "
        "name it and give it a material: mat = bpy.data.materials.new('Wood'); mat.use_nodes = True; mat.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (r, g, b, 1); "
        "obj.data.materials.append(mat). To recolour an object that has a material, use obj.data.materials.clear() first."),
    "parameters": {"type": "object", "properties": {
        "action": {"type": "string", "enum": list(ACTIONS)},
        "file": {"type": "string", "description": "full path of the .blend to open. Leave it out for a new scene"},
        "script": {"type": "string", "description": "for run: the whole bpy script"},
        "name": {"type": "string", "description": "for run without file: a short name for the new scene"}}, "required": ["action"]}}}

_3D = re.compile(r"\bblender\b|\.blend\b|\bbpy\b|\blow[- ]?poly\b|\b3-?d[- ](?:model|scene|object|mesh|render|animation|asset)\w*", re.I)
_KITCHEN = re.compile(r"\b(?:smoothies?|soups?|kitchen|recipes?|pur[eé]e|juices?|vitamix|ninja|immersion|hand blender|milkshakes?|buy|blades?)\b", re.I)
_HOW = re.compile(r"^\s*(?:how (?:do|can|would|should|to)\b|what(?:'s| is| are| does)\b|which\b|should i\b|why\b|can you explain|explain)", re.I)


def is_about_blender(text: str) -> bool:
    """The request could need the tool: it is about Blender the program, a scene file or 3D models."""
    text = text or ""
    return bool(_3D.search(text)) and (".blend" in text.lower() or not _KITCHEN.search(text))


def is_blender_job(text: str) -> bool:
    """The user wants something done, and doesn't ask how to do it themselves."""
    return is_about_blender(text) and not _HOW.search(text or "")


def is_change(args: dict) -> bool:
    return str((args or {}).get("action") or "") in ("run", "render")


# ------------------------------------------------------------------ the script, read before it is shown
_MODULES = {"bpy", "bmesh", "mathutils", "math", "random", "colorsys", "itertools", "collections"}
_SUBMODULES = {"mathutils.noise", "mathutils.geometry", "mathutils.bvhtree", "mathutils.kdtree", "mathutils.interpolate", "collections.abc"}
_BPY = {"data", "context", "ops", "types", "props", "app"}
_OPS = {"object", "mesh", "curve", "curves", "surface", "mball", "font", "lattice", "armature", "pose", "transform", "material", "uv", "node", "geometry", "collection", "anim", "graph", "constraint", "rigidbody",
        "particle", "texture", "world", "scene", "sculpt", "paint", "ed", "view3d"}
# As whole words of a name: load, use_file_extension, export_layout, drop_named_image
_FILES = re.compile(r"(?:^|_)(?:open|load|save|saved?|import|export|write|unpack|filepaths?|filename|files?|directory|dir|cache|bake|image_add|external|autoexec)(?:_|$)|named_image|filepath", re.I)
_CLOSED = {
    "wm", "window_manager", "window_managers", "script", "text", "texts", "as_module", "libraries", "handlers", "timers", "driver_namespace", "driver_add", "drivers", "driver", "preferences", "user_preferences",
    "clipboard", "path_resolve", "path_from_id", "binary_path", "base_path", "file_slots", "utils", "msgbus", "new_movie", "new_image", "new_sound", "new_clip", "keyconfigs", "addons", "sounds", "movieclips", "cache_files",
    "run_script", "mro", "asset_libraries", "expression", "bl_rna", "rna_type", "sys", "os", "extensions", "url_open"}
_FRAMES = re.compile(r"^(?:gi|cr|ag|tb|co|f)_\w+$|^func_\w+$")
_NAMES = {"open", "exec", "eval", "compile", "input", "breakpoint", "getattr", "setattr", "delattr", "vars", "globals", "locals", "help", "exit", "quit", "memoryview"}
_ONLY_BUILDS = "The script only builds the scene; Pronto opens, saves and renders by itself."


def _dotted(node: ast.AST) -> list[str]:
    """["bpy", "ops", "mesh", "x"] for bpy.ops.mesh.x, or [] when it doesn't start with a plain name."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return [node.id, *reversed(parts)] if isinstance(node, ast.Name) else []


def _is_extra(node: ast.stmt) -> bool:
    """A line that saves, renders or empties the scene. Models add them out of habit, and Pronto does all three itself."""
    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
        name = ".".join(_dotted(node.value.func))
        return name in ("bpy.ops.render.render", "bpy.ops.wm.save_as_mainfile", "bpy.ops.wm.save_mainfile", "bpy.ops.wm.read_factory_settings", "bpy.ops.wm.read_homefile", "bpy.ops.wm.quit_blender")
    if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Attribute) and isinstance(node.value, (ast.Constant, ast.Name)):
        return node.targets[0].attr == "filepath" and bool(re.search(r"\brender$|^(?:r|rd|rnd|render)$", ast.unparse(node.targets[0].value)))
    return False


def tidy(script: str) -> str:
    """The script that is checked, shown and run: without a Markdown fence, and with the lines of ``_is_extra`` taken out."""
    text = str(script or "").replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    fence = re.fullmatch(r"\s*```[\w-]*\n(.*?)\n?```\s*", text, re.S)
    text = fence.group(1) if fence else text
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return text
    lines = text.split("\n")
    used: dict[int, int] = {}
    statements = [n for n in ast.walk(tree) if isinstance(n, ast.stmt)]
    for n in statements:
        used[n.lineno] = used.get(n.lineno, 0) + 1
    for n in statements:
        # Only a statement that has its lines to itself
        if _is_extra(n) and used[n.lineno] == 1 and not lines[n.end_lineno - 1].encode()[n.end_col_offset:].split(b"#")[0].strip():
            first = lines[n.lineno - 1]
            indent = first[:len(first) - len(first.lstrip())]
            if first.lstrip() == first[len(indent):] and len(indent.encode()) == n.col_offset:
                lines[n.lineno - 1] = f"{indent}pass  # Pronto does this itself: {' '.join(ast.unparse(n).split())[:80]}"
                for i in range(n.lineno, n.end_lineno):
                    lines[i] = ""
    return "\n".join(lines)


def problem(script: str) -> str:
    """Why Pronto doesn't run this script, with the line, or "". Unknown names are fine; ways out of the scene are not."""
    if not script.strip():
        return "there is no script. Put the whole bpy script in script."
    if len(script) > LONGEST:
        return f"the script is longer than {LONGEST:,} characters. Use loops and functions."
    if file_guard.hidden_marks(script):
        return "it has characters in it that nobody can see. Write it without them."
    try:
        tree = ast.parse(script)
    except SyntaxError as e:
        return f"line {e.lineno}: this is not valid Python: {e.msg}: {(e.text or '').strip()[:120]}"
    except (ValueError, RecursionError, MemoryError):
        return "it can't be read as Python."
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(tree):
        if why := _closed(node, parents):
            return f"line {getattr(node, 'lineno', '?')}: {why}"
    return ""


def _bad_name(name: str) -> str:
    if name.startswith("_") or _FRAMES.match(name):
        return f"{name} reaches into Python itself, which is not allowed."
    if name in _CLOSED or _FILES.search(name):
        return f"{name} is not allowed. {_ONLY_BUILDS}"
    return ""


def _closed(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> str:
    if isinstance(node, ast.Import):
        for a in node.names:
            if a.name not in _MODULES | _SUBMODULES:
                return f"import {a.name} is not allowed. A script can use {', '.join(sorted(_MODULES))}."
            if a.asname and (a.name in ("bpy", "bmesh") or a.asname in _MODULES or a.asname.startswith("__")):
                return f"write import {a.name} without another name."
    elif isinstance(node, ast.ImportFrom):
        if node.level or node.module not in _MODULES | _SUBMODULES:
            return f"import from {node.module or '.'} is not allowed. A script can use {', '.join(sorted(_MODULES))}."
        for a in node.names:
            if a.name == "*" or a.name.startswith("_") or (a.asname or "") in _MODULES or (a.asname or "").startswith("__") or (node.module == "bpy" and a.name not in ("data", "context", "types", "props")):
                return f"from {node.module} import {a.name} is not allowed. Write bpy.ops, bpy.data and so on in full."
            if why := _bad_name(a.name):
                return why
    elif isinstance(node, ast.Name):
        if node.id in _NAMES:
            return f"{node.id} is not allowed. {_ONLY_BUILDS if node.id == 'open' else 'Write the attribute or value out.'}"
        if node.id.startswith("__") and node.id != "__name__":
            return f"{node.id} reaches into Python itself, which is not allowed."
        if node.id in _MODULES and not isinstance(node.ctx, ast.Load):
            return f"{node.id} can't be used as the name of something else."
        if node.id == "bpy":
            up = parents.get(node)
            if not (isinstance(up, ast.Attribute) and up.attr in _BPY):
                return f"bpy.{up.attr} is not allowed. {_ONLY_BUILDS}" if isinstance(up, ast.Attribute) else "bpy can only be used as bpy.data, bpy.context, bpy.ops or bpy.types."
    elif isinstance(node, ast.Attribute):
        path = _dotted(node)
        if node.attr == "ops" and path != ["bmesh", "ops"]:
            return _operator_problem(node, path, parents)
        if path[:2] == ["bpy", "app"] and len(path) == 2:
            up = parents.get(node)
            if not (isinstance(up, ast.Attribute) and up.attr in ("version", "version_string")):
                return "of bpy.app only the version can be read."
        return _bad_name(node.attr)
    elif isinstance(node, ast.Call):
        path = _dotted(node.func)
        if path[:2] == ["bpy", "ops"]:
            for k in node.keywords:
                if k.arg is None:
                    return "write the arguments of an operator out, without **."
                if _FILES.search(k.arg):
                    return f"{k.arg} is not allowed. {_ONLY_BUILDS}"
    elif isinstance(node, ast.arg) and (node.arg in _MODULES or node.arg.startswith("__")) or isinstance(node, ast.ExceptHandler) and node.name in _MODULES or isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name in _MODULES:
        return "the name of a module can't be used for something else."
    elif isinstance(node, (ast.Match, ast.Await, ast.AsyncFunctionDef, ast.AsyncFor, ast.AsyncWith)):
        return "write this with plain if, for and def."
    elif isinstance(node, ast.Constant) and isinstance(node.value, str) and re.search(r"^(?:CompositorNodeOutputFile|ShaderNodeScript|GeometryNodeImport\w+)$|^\s*(?:[\\/]{2}\w|[a-z]:[\\/])", node.value, re.I):
        return f"\u201c{node.value[:60]}\u201d is a file or something that works with files. {_ONLY_BUILDS}"
    return ""


def _operator_problem(node: ast.Attribute, path: list[str], parents: dict[ast.AST, ast.AST]) -> str:
    """An operator has to be called where it is named, bpy.ops.group.name(...), so that it can be read here."""
    group = parents.get(node)
    op = parents.get(group) if isinstance(group, ast.Attribute) else None
    call = parents.get(op) if isinstance(op, ast.Attribute) else None
    if isinstance(call, ast.Attribute) and call.attr == "poll":
        call = parents.get(call)
    if path != ["bpy", "ops"] or not isinstance(call, ast.Call):
        return "call operators directly, as bpy.ops.mesh.primitive_cube_add(...)."
    if group.attr not in _OPS or _FILES.search(op.attr):
        return f"bpy.ops.{group.attr}.{op.attr} is not allowed. {_ONLY_BUILDS}"
    return ""


# ------------------------------------------------------------------ where things are
def find_blender() -> Path | None:
    """BLENDER_EXE first, then the newest installed one, then the PATH."""
    named = os.environ.get("BLENDER_EXE", "").strip().strip('"')
    if named:
        return Path(named) if Path(named).is_file() else None
    if sys.platform == "darwin":
        found = [p for p in (Path("/Applications/Blender.app/Contents/MacOS/Blender"), Path.home() / "Applications/Blender.app/Contents/MacOS/Blender") if p.is_file()]
    else:
        found = [p for base in dict.fromkeys(os.environ.get(k, "") for k in ("ProgramFiles", "ProgramW6432")) if base for p in (Path(base) / "Blender Foundation").glob("Blender */blender.exe")]
        found.sort(key=lambda p: [int(n) for n in re.findall(r"\d+", p.parent.name)], reverse=True)
    if found:
        return found[0]
    other = shutil.which("blender")
    return Path(other) if other else None


def _source(args: dict) -> Path | None:
    from openpronto.tools import pc_tools

    raw = str((args or {}).get("file") or "").strip()
    return file_guard.real(pc_tools._path(raw)) if raw else None


def places(args: dict) -> tuple[list[Path], list[Path]]:
    """(files this step reads, files it makes). The original is never among the second."""
    from openpronto.tools import pc_tools

    file, action = _source(args), str((args or {}).get("action") or "")
    reads = [file] if file else []
    if action not in ("run", "render"):
        return reads, []
    home = file_guard.real(pc_tools.DEFAULT_WORK_DIR / "Blender")
    if file is None:
        stem = re.sub(r"[^\w-]+", "-", str(args.get("name") or "scene").removesuffix(".blend")).strip("-_")[:50].lower() or "scene"
        stem = stem if not file_guard.odd(stem) else "scene"
    else:
        # A scene that Pronto made itself just gets the next number
        stem = re.sub(r"-\d+$", "", file.stem)[:80] if file.parent == home else re.sub(r"-pronto(?:-\d+)?$", "", file.stem)[:80] + "-pronto"
        # Next to the original when the user is asked anyway. A picture alone is not worth a question, so it goes to the workspace.
        if not file_guard.never(file.parent) and (action == "run" or file_guard.may_change(file.parent)):
            home = file.parent
    kinds = (".blend", ".png") if action == "run" else (".png",)
    for n in range(1, 10_000):
        name = stem if n == 1 else f"{stem}-{n}"
        made = [home / f"{name}{kind}" for kind in kinds]
        # The .png is looked at too, and the other way round: a scene and its picture have one name
        if not any(os.path.lexists(home / f"{name}{kind}") for kind in (".blend", ".png")):
            return reads, made
    raise file_guard.Refused(f"There are too many scenes called {stem} in {home}.")


def refusal(args: dict) -> str:
    """Why this step is not even asked about, or "". The text goes to the model, so it says what to do instead."""
    if not features.is_enabled("blender"):
        return "Could not use Blender: its add-on is not added. Tell the user to add it under Settings, Add-ons, or with: openpronto addons add blender"
    action = str((args or {}).get("action") or "")
    if action not in ACTIONS:
        return f"Could not do this: there is no action {action[:40] or '(empty)'}. Use look, run or render."
    file = _source(args)
    if file is None and action != "run":
        return f"Could not do this: {action} needs file, the full path of a .blend."
    if file is not None and not re.fullmatch(r"\.blend\d*", file.suffix, re.I):
        return f"Could not do this: {file.name} is not a .blend file. For a new scene leave file out."
    if action == "run" and (why := problem(tidy(args.get("script") or ""))):
        return f"Could not run the script: {why} Nothing was run or saved. Repair it and call run again with the whole script."
    if find_blender() is None:
        return f"Could not use Blender: {GET_BLENDER} Tell the user this."
    return net_policy.refuse_program("Blender")


def question(args: dict, said: str = "") -> str:
    """What the user is asked. A script always, and in full; looking at a scene and making a picture only outside the allowed places."""
    reads, writes = places(args)
    unseen = [p for p in reads if not file_guard.may_look(p, said)]
    action = str(args.get("action") or "")
    if action == "run":
        note = (f"Blender runs it without a window, for {SECONDS // 60} minutes at most. "
                + (f"{reads[0]} is only read. " if reads else "") + "It makes these new files:\n" + "\n".join(map(str, writes)))
        return file_guard.Ask(f"Run this script in Blender{f' on a copy of {reads[0].name}' if reads else ''}:\n{tidy(args.get('script') or '')}", "script", note=note)
    if unseen:
        return file_guard.Ask(f"Open this scene in Blender (you have not named it or allowed it yet):\n{unseen[0]}", "look", file_guard._common([unseen[0].parent]))
    if writes and not all(map(file_guard.may_change, writes)):
        return file_guard.Ask(f"Make a picture of {reads[0].name}:\n{writes[0]}", "change", file_guard._common([writes[0].parent]), [writes[0].parent])
    return ""


# ------------------------------------------------------------------ the job
class _Stopped(RuntimeError):
    """The job ended early. The text says why."""


def _kill(proc: subprocess.Popen) -> None:
    """Blender and everything it started."""
    import psutil

    try:
        family = [*psutil.Process(proc.pid).children(recursive=True), psutil.Process(proc.pid)]
    except psutil.Error:
        family = []
    for p in family:
        try:
            p.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(family, timeout=10)


def _start(cmd: list[str], folder: Path, seconds: float) -> tuple[int, str]:
    """Run a program without a window. (exit code, the end of what it said). Raises _Stopped at the time limit, too much memory, or a stop by the user."""
    import psutil

    from openpronto.tools import skill_library

    empty = folder / "settings"             # no add-ons, start-up scripts or settings of the user
    empty.mkdir(exist_ok=True)
    env = {k: v for k, v in net_policy.child_environment().items() if not k.upper().startswith(("BLENDER_", "PYTHON"))}
    env |= {k: str(empty) for k in ("BLENDER_USER_RESOURCES", "BLENDER_USER_CONFIG", "BLENDER_USER_SCRIPTS", "BLENDER_USER_DATAFILES")} | {"TEMP": str(folder), "TMP": str(folder), "TMPDIR": str(folder)}
    proc = subprocess.Popen(cmd, cwd=str(folder), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
    kept = bytearray()

    def read() -> None:
        while chunk := proc.stdout.read1(65536):
            kept.extend(chunk)
            del kept[:-20_000]              # a script can print without end

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    most, end = max(4e9, psutil.virtual_memory().total * 0.5), time.monotonic() + seconds
    try:
        while True:
            try:
                proc.wait(0.2)
                break
            except subprocess.TimeoutExpired:
                pass
            if skill_library._stopped():
                raise _Stopped("The user stopped it.")
            if time.monotonic() > end:
                raise _Stopped(f"Blender took longer than {seconds:.0f} seconds and was stopped. Make fewer or simpler objects.")
            try:
                if psutil.Process(proc.pid).memory_info().rss > most:
                    raise _Stopped("Blender used too much memory and was stopped. Use fewer objects or fewer subdivisions.")
            except psutil.Error:
                continue
    finally:
        if proc.poll() is None:
            _kill(proc)
        reader.join(5)
    return proc.returncode, kept.decode("utf-8", "replace")


def _put(made: Path, place: Path) -> None:
    """Bring a finished file to its place, in a way that undo knows."""
    from openpronto.safety.safety_gate import gate

    file_guard.check(place)
    op_id = gate.undo_mgr.snapshot("write_file", place)
    file_guard.copy(made, place)
    gate.undo_mgr.record_post_state(op_id, place)


def blender(action: str, file: str = "", script: str = "", name: str = "") -> str:
    """The tool. ``refusal`` and ``question`` have had their say before this runs."""
    args = {"action": action, "file": file, "script": script, "name": name}
    if why := refusal(args):
        return why
    source, (_reads, writes) = _source(args), places(args)
    if source is not None and not source.is_file():
        return f"Not found: {source}."
    with tempfile.TemporaryDirectory(prefix="pronto-blender-", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        job: dict[str, Any] = {"action": action, "file": str(source or ""), "size": PICTURE, "report": str(work / "report.json")}
        if writes:
            job["picture"] = str(work / "picture.png")
        if action == "run":
            job.update(script=tidy(script), save=str(work / "scene.blend"), absolute=source is not None and writes[0].parent != source.parent)
        if action == "render":
            job["camera"] = "scene"
        (work / "job.json").write_text(json.dumps(job), encoding="utf-8")
        cmd = [str(find_blender()), "--background", "--factory-startup", "--disable-autoexec", *([str(source)] if source else []),
               "--python-exit-code", "3", "--python", str(RUNNER), "--", str(work / "job.json")]
        try:
            code, said = _start(cmd, work, SECONDS)
        except _Stopped as e:
            return f"Could not finish: {e} Nothing was saved."
        try:
            report = json.loads((work / "report.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            last = next((x.strip() for x in reversed(said.splitlines()) if re.search(r"error|cannot|can't|not a blend", x, re.I)), "")
            return f"Could not finish: Blender stopped with code {code}. {last[:300]}".strip() + " Nothing was saved."
        if report.get("error"):
            return _failure(report)
        if report.get("failed"):
            return f"Could not finish: {report['failed']} Nothing was saved."
        done = []
        for place in writes:
            made = work / ("scene.blend" if place.suffix == ".blend" else "picture.png")
            if made.is_file() and made.stat().st_size:
                _put(made, place)
                done.append(place)
    return _success(action, source, report, done)


def _failure(report: dict) -> str:
    at = f"line {report['line']}, {report['code']}: " if report.get("line") else ""
    printed = f"\nIt printed:\n{report['printed'].strip()[-800:]}" if (report.get("printed") or "").strip() else ""
    return (f"Could not run the script: {at}{report['error']}. {report.get('hint') or ''}".rstrip()
            + f" Nothing was saved. Repair it and call run again with the whole script.{printed}")


def _success(action: str, source: Path | None, report: dict, done: list[Path]) -> str:
    scene, out = report.get("scene") or {}, []
    blend, png = next((p for p in done if p.suffix == ".blend"), None), next((p for p in done if p.suffix == ".png"), None)
    if action == "render" and png is None:
        return f"Could not make the picture: {report.get('picture_error') or 'Blender gave no reason'}."
    if blend:
        out.append(f"Verified: the new scene is saved as {blend}")
    if png:
        out.append(f"Verified: the picture is saved as {png}")
    if source and action != "look":
        out.append(f"The original {source.name} is unchanged.")
    if report.get("picture_error") and action == "run":
        out.append(f"There is no picture: {report['picture_error']}.")
    if report.get("gone"):
        out.append(f"Removed: {', '.join(report['gone'])}.")
    if report.get("apart"):
        out.append(f"These parts touch nothing of the rest: {', '.join(report['apart'])}. Unless they are meant to float, their position or size is wrong.")
    if (report.get("printed") or "").strip():
        out.append(f"The script printed:\n{report['printed'].strip()}")
    if action != "render":
        out.append(f"{'In the scene' if blend else f'{source.name} holds'} ({scene.get('count', 0)} objects, {scene.get('cameras', 0)} cameras, {scene.get('lights', 0)} lights):")
        out += [f"- {row}" for row in scene.get("objects") or []]
        if scene.get("materials"):
            out.append("Materials: " + "; ".join(scene["materials"]))
    if action == "look" and scene.get("scripts"):
        out.append(f"It holds {scene['scripts']} text or script blocks. None of them was run.")
    if blend:
        out.append(f"To change this scene, call run with file={blend}")
    return "\n".join(out)


_SAVED = re.compile(r"^Verified: the (new scene|picture) is saved as (.+)$", re.M)


def made(result: str) -> dict[str, Path]:
    """{"scene": path, "picture": path} from the tool's own result."""
    return {"scene" if what == "new scene" else "picture": Path(path) for what, path in _SAVED.findall(str(result or ""))}


_LOOK = "This is the picture of the scene as it is now. The plain grey floor and background are only there for the picture. Look at it as a critical stranger would and compare it with my request. "
_TELL = "give the final answer in a few plain sentences: what you made and where it is. Say honestly what is not right in the picture. Don't mention this check."
REVIEW = (_LOOK + "Is every part I asked for there, in the right place, joined up, the right way round and in a fitting colour? Only if a person would call something a mistake, such as a missing, hidden, floating or misplaced part, repair it now with one more blender run: the whole "
          f"script again without file, or a script that changes only that part with file={{scene}}. If it is good, change nothing and {_TELL}")
LAST_LOOK = ("The first picture is the scene before your repair, {before}, and the second one after it, {after}. Look at both as a critical stranger would and compare them with my request. Change nothing more. "
             f"Choose the better one, name only that file, and {_TELL}")
NOTHING_MADE = ("Nothing was made in Blender yet: you did not call the blender tool. Call it now with action run and the whole script. I am asked before it runs, so don't ask me first. "
                "Only if I asked for no more than advice, give the answer again.")
