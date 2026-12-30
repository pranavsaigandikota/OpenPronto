"""Runs inside Blender for the ``blender`` tool: looks at a scene, runs one checked script in it, saves a copy and makes a picture.

    blender --background --factory-startup --disable-autoexec [scene.blend] --python pronto_scene.py -- job.json

``openpronto/tools/creative.py`` checks the script before it gets here, and this file writes only into the temporary folder of the
job. The limits below are a second line, for a trick that the check did not know. They are no sandbox.
"""
import builtins
import difflib
import json
import re
import sys
import traceback

import bmesh
import bpy
import mathutils
from mathutils import Vector

SHOWN = 60              # objects named in a report
ALLOWED = {"bpy", "bmesh", "mathutils", "math", "random", "colorsys", "itertools", "collections"}
REFUSED = ("open", "exec", "eval", "compile", "input", "breakpoint", "getattr", "setattr", "delattr", "vars", "globals", "locals", "help", "exit", "quit", "memoryview")
SOLID = {"MESH", "CURVE", "SURFACE", "META", "FONT", "CURVES", "VOLUME", "GPENCIL", "GREASEPENCIL", "POINTCLOUD"}


# ------------------------------------------------------------------ running the script
def _import(name, *args, **kwargs):
    if name.split(".")[0] not in ALLOWED:
        raise ImportError(f"{name} can't be used here")
    return builtins.__import__(name, *args, **kwargs)


_running = False


def _watch(event, args):
    """Python tells about files, programs and connections before it opens them. Blender's own scripts may be read."""
    if not _running:
        return
    if event == "open":
        mode = args[1] if len(args) > 1 else "r"
        if isinstance(mode, str) and not set(mode) & set("wax+") and str(args[0]).endswith((".py", ".pyc")):
            return
        raise PermissionError("a script can't open files here")
    if event.startswith(("subprocess.", "socket.", "ctypes.", "winreg.", "shutil.", "urllib.", "ftplib.", "smtplib.", "webbrowser.")) or event in (
            "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.startfile", "os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.truncate", "os.link", "os.symlink"):
        raise PermissionError(f"a script can't do this here: {event}")


def _operator(line):
    """The operator that a line of the script calls, to say what it really takes."""
    m = re.search(r"bpy\.ops\.(\w+)\.(\w+)", line)
    return (m.group(1), m.group(2)) if m else ("", "")


def _hint(error, line):
    """What a small model needs to repair the line: the names that do exist in this version of Blender."""
    text = str(error)
    group, op = _operator(line)
    if op and ("could not be found" in text or "keyword" in text or "unrecognized" in text or "enum" in text):
        names = dir(getattr(bpy.ops, group))
        if op not in names:
            home = next((g for g in dir(bpy.ops) if not g.startswith("_") and op in dir(getattr(bpy.ops, g))), "")
            if home:
                return f"It is called bpy.ops.{home}.{op}."
            near = difflib.get_close_matches(op, names, 4, 0.5)
            return f"There is no bpy.ops.{group}.{op}." + (f" There is: {', '.join(near)}." if near else "")
        if "enum" not in text:
            takes = [p.identifier for p in getattr(getattr(bpy.ops, group), op).get_rna_type().properties if p.identifier != "rna_type"]
            return f"bpy.ops.{group}.{op} takes only: {', '.join(takes)}."
    if isinstance(error, KeyError) and "key" in text and ("inputs" in line or "Principled" in line or "bsdf" in line.lower()):
        for mat in bpy.data.materials:
            node = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None) if mat.use_nodes else None
            if node:
                return f"The inputs of the Principled BSDF are: {', '.join(i.name for i in node.inputs)}."
    if isinstance(error, AttributeError):
        m = re.search(r"attribute '(\w+)'", text)
        thing = getattr(error, "obj", None)
        if "'NoneType'" in text:
            return "The thing before the dot is None. After adding an object, take it from bpy.context.active_object at once. A new material needs mat.use_nodes = True before mat.node_tree."
        if m and thing is not None:
            near = difflib.get_close_matches(m.group(1), [n for n in dir(thing) if not n.startswith("_")], 5, 0.5)
            return f"It has: {', '.join(near)}." if near else ""
    if "context is incorrect" in text or "poll() failed" in text:
        return "The object must be the active one, selected, and in the right mode. Changing the object's data or using a modifier needs none of that."
    if isinstance(error, KeyError) and "bpy.data.objects" in line:
        return f"The objects are: {', '.join(o.name for o in bpy.data.objects) or 'none'}."
    return ""


def run_script(source, report):
    """Run the script, or note in the report which line failed and why."""
    global _running
    printed = []

    def say(*what, sep=" ", end="\n", **_other):
        if len(printed) < 400:
            printed.append(str(sep or " ").join(map(str, what))[:500] + str(end or ""))

    safe = {k: v for k, v in vars(builtins).items() if k not in REFUSED}
    safe.update(__import__=_import, print=say)
    import math
    import random

    room = {"__name__": "__main__", "__builtins__": safe, "bpy": bpy, "bmesh": bmesh, "mathutils": mathutils, "Vector": Vector, "math": math, "random": random}
    code = compile(source, "script", "exec")
    try:
        _running = True
        exec(code, room)
    except BaseException as e:          # SystemExit too: nothing of the script may end the job without a report
        _running = False
        lines = source.splitlines()
        at = [f.lineno for f in traceback.extract_tb(e.__traceback__) if f.filename == "script"]
        line = lines[at[-1] - 1].strip() if at and at[-1] <= len(lines) else ""
        said = " ".join(str(e).split())[:400]
        try:
            hint = _hint(e, line)
        except Exception:
            hint = ""
        report.update(error=f"{type(e).__name__}: {said}", line=at[-1] if at else 0, code=line[:200], hint=hint)
    finally:
        _running = False
        report["printed"] = "".join(printed)[-3000:]
    return "error" not in report


# ------------------------------------------------------------------ what is in the scene
def corners(ob, graph):
    """Points that hold the whole object. For a mesh its own, because the box around a turned object is larger than the object."""
    done = ob.evaluated_get(graph)
    if ob.type == "MESH" and 0 < len(done.data.vertices) <= 200_000:
        import numpy

        flat = numpy.empty(len(done.data.vertices) * 3, dtype=numpy.float32)
        done.data.vertices.foreach_get("co", flat)
        turn = numpy.array(done.matrix_world)
        points = flat.reshape(-1, 3) @ turn[:3, :3].T + turn[:3, 3]
        return [Vector(points.min(axis=0).tolist()), Vector(points.max(axis=0).tolist())]
    return [done.matrix_world @ Vector(c) for c in done.bound_box]


def box_of(points):
    return Vector(map(min, zip(*points))), Vector(map(max, zip(*points)))


def solids(scene):
    """{object: (low corner, high corner)} for what can be seen in a picture."""
    bpy.context.view_layer.update()
    graph = bpy.context.evaluated_depsgraph_get()
    found = {}
    for ob in scene.objects:
        if ob.type in SOLID and not ob.hide_render and ob.visible_get():
            low, high = box_of(corners(ob, graph))
            if (high - low).length > 1e-6 or ob.instance_type != "NONE":
                found[ob] = (low, high)
    return found


def _num(value):
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _color(mat):
    if mat.use_nodes and mat.node_tree:
        node = next((n for n in mat.node_tree.nodes if n.type in ("BSDF_PRINCIPLED", "BSDF_DIFFUSE", "EMISSION")), None)
        if node:
            given = node.inputs.get("Base Color") or node.inputs.get("Color")
            if given and given.is_linked:
                return "colour from a texture or node"
            return "colour (" + ", ".join(_num(v) for v in given.default_value[:3]) + ")" if given else ""
    return "colour (" + ", ".join(_num(v) for v in mat.diffuse_color[:3]) + ")"


def describe(scene):
    seen = solids(scene)
    rows = []
    for ob in list(scene.objects)[:SHOWN]:
        row = f"{ob.name}: {ob.type.lower()}"
        if ob in seen:
            low, high = seen[ob]
            row += f", size {' x '.join(_num(v) for v in high - low)} m, from z {_num(low.z)} to {_num(high.z)}"
        row += f", at ({', '.join(_num(v) for v in ob.matrix_world.translation)})"
        mats = [s.material.name for s in ob.material_slots if s.material]
        rows.append(row + (f", material {', '.join(mats[:4])}" if mats else ", no material" if ob.type == "MESH" else ""))
    if len(scene.objects) > SHOWN:
        rows.append(f"and {len(scene.objects) - SHOWN} more objects")
    return {"objects": rows, "count": len(scene.objects), "materials": [f"{m.name}: {_color(m)}" for m in bpy.data.materials if m.users][:40],
            "cameras": sum(o.type == "CAMERA" for o in scene.objects), "lights": sum(o.type == "LIGHT" for o in scene.objects),
            "scripts": len(bpy.data.texts), "engine": scene.render.engine, "frames": [scene.frame_start, scene.frame_end]}


def apart(scene):
    """Names of parts that touch nothing of the main body, such as a table top that hangs above its legs."""
    boxes = [(ob.name, low, high) for ob, (low, high) in solids(scene).items()]
    if not 1 < len(boxes) <= 400:
        return []
    size = max((high - low).length for _n, low, high in boxes)
    give = 0.01 * size
    groups = []
    for box in boxes:
        joined = [g for g in groups if any(all(box[1][i] <= o[2][i] + give and o[1][i] <= box[2][i] + give for i in range(3)) for o in g)]
        groups = [g for g in groups if g not in joined] + [[box] + [o for g in joined for o in g]]
    groups.sort(key=lambda g: -len(g))
    return [name for g in groups[1:] for name, _low, _high in g] if len(groups) > 1 and len(groups[0]) > 1 else []


# ------------------------------------------------------------------ the picture
def main_points(scene):
    """The corners to fit into the picture. A ground that is far larger than everything on it would make the rest a dot."""
    boxes = list(solids(scene).values())
    if not boxes:
        return []
    def wide(b):
        return max(b[1].x - b[0].x, b[1].y - b[0].y)
    thick = [b for b in boxes if b[1].z - b[0].z > 0.05 * wide(b)]
    if thick:
        low, high = box_of([p for b in thick for p in b])
        reach = max((high - low).length, 1e-3)
        boxes = [b for b in boxes if b in thick or wide(b) < 3 * reach]
    return [Vector((b[i].x, b[j].y, b[k].z)) for b in boxes for i in (0, 1) for j in (0, 1) for k in (0, 1)]


def add_camera(scene, name="Camera"):
    data = bpy.data.cameras.new(name)
    data.lens = 65
    cam = bpy.data.objects.new(name, data)
    scene.collection.objects.link(cam)
    aim_camera(scene, cam)
    return cam


def aim_camera(scene, cam):
    points = main_points(scene)
    low, high = box_of(points) if points else (Vector((-1, -1, 0)), Vector((1, 1, 1)))
    if not points:
        points = [low, high]
    middle, reach = (low + high) / 2, max((high - low).length, 0.01)
    view = Vector((0.62, -1.0, 0.55)).normalized()
    cam.rotation_mode = "QUATERNION"
    cam.rotation_quaternion = (-view).to_track_quat("-Z", "Y")
    cam.location = middle + view * reach * 3
    bpy.context.view_layer.update()
    place, _scale = cam.camera_fit_coords(bpy.context.evaluated_depsgraph_get(), [v for p in points for v in p])
    away = (place - middle).length
    cam.location = middle + (place - middle) * 1.05
    cam.data.clip_start, cam.data.clip_end = max(away / 1000, 0.0001), max(1000, away * 10)
    bpy.context.view_layer.update()


def add_light(scene, strength=2.0):
    sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
    sun.data.energy, sun.data.angle = strength, 0.1
    sun.rotation_euler = (0.75, 0.1, 0.6)
    scene.collection.objects.link(sun)
    return sun


def set_world(scene, color=(0.72, 0.8, 0.9), strength=0.5):
    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True
    node = next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None)
    if node:
        node.inputs[0].default_value, node.inputs[1].default_value = (*color, 1), strength


def _plain_world(scene):
    """The dark grey that every new scene starts with, so nobody chose it."""
    if scene.world is None or not scene.world.use_nodes or not scene.world.node_tree:
        return scene.world is None or max(scene.world.color) < 0.06
    node = next((n for n in scene.world.node_tree.nodes if n.type == "BACKGROUND"), None)
    return bool(node) and not node.inputs[0].is_linked and max(node.inputs[0].default_value[:3]) < 0.06


def add_floor(scene):
    """Something to stand on and to throw a shadow on, for the picture only. Not when the scene has a ground of its own."""
    boxes = list(solids(scene).values())
    low, high = box_of([p for b in boxes for p in b])
    wide = max(high.x - low.x, high.y - low.y, high.z - low.z)
    if any(b[0].z <= low.z + 0.02 * wide and min(b[1].x - b[0].x, b[1].y - b[0].y) >= 0.95 * max(high.x - low.x, high.y - low.y) and b[1].z - b[0].z < 0.1 * wide for b in boxes):
        return
    data, far = bpy.data.meshes.new("Pronto floor"), wide * 200
    middle, z = (low + high) / 2, low.z - 0.002 * wide
    data.from_pydata([(middle.x + x * far, middle.y + y * far, z) for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))], [], [(0, 1, 2, 3)])
    mat = bpy.data.materials.new("Pronto floor")
    mat.use_nodes = True
    node = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    node.inputs["Base Color"].default_value, node.inputs["Roughness"].default_value = (0.55, 0.58, 0.62, 1), 1
    data.materials.append(mat)
    scene.collection.objects.link(bpy.data.objects.new("Pronto floor", data))


def engines():
    names = [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items]
    names += ["BLENDER_EEVEE", "BLENDER_EEVEE_NEXT"]         # the list is not always complete in the background
    eevee = [n for n in dict.fromkeys(names) if "EEVEE" in n]
    return [*eevee, "BLENDER_WORKBENCH"]


def brightness(path):
    import numpy

    img = bpy.data.images.load(path)
    try:
        px = numpy.empty(len(img.pixels), dtype=numpy.float32)
        img.pixels.foreach_get(px)
        return float(px.reshape(-1, 4)[:, :3].mean())
    finally:
        bpy.data.images.remove(img)


def draw(scene, path, size):
    r = scene.render
    r.resolution_x, r.resolution_y, r.resolution_percentage = *size, 100
    r.use_sequencer = r.use_file_extension = r.use_stamp = False
    r.image_settings.file_format, r.filepath = "PNG", path
    for tree in [t for t in [getattr(scene, "node_tree", None), *bpy.data.node_groups] if t]:
        for node in tree.nodes:
            if node.type == "OUTPUT_FILE":          # would write files wherever the scene says
                node.mute = True
    why = ""
    for engine in engines():
        try:
            r.engine = engine
            if hasattr(scene, "eevee"):
                for key, value in (("taa_render_samples", 32), ("use_gtao", True), ("gtao_distance", 0.4), ("use_soft_shadows", True)):
                    if hasattr(scene.eevee, key):
                        setattr(scene.eevee, key, value)
            bpy.ops.render.render(write_still=True)
            return ""
        except Exception as e:
            why = " ".join(str(e).split())[:200]
    return why or "no picture could be made"


def picture(scene, job, report):
    """A picture of everything in the scene, or through the scene's own camera when it is asked for. Runs after the scene is saved."""
    own = scene.camera if job.get("camera") == "scene" else None
    if own is None:
        points = main_points(scene)
        if not points:
            report["picture_error"] = "there is nothing in the scene to show"
            return
        scene.render.resolution_x, scene.render.resolution_y = job["size"]
        scene.camera = add_camera(scene, "Pronto preview")
        scene.view_settings.view_transform = "Standard"
        scene.view_settings.exposure, scene.view_settings.gamma = 0, 1
        scene.render.film_transparent = False
        r = scene.render
        r.use_border = r.use_compositing = False
        r.pixel_aspect_x = r.pixel_aspect_y = 1
        if _plain_world(scene):
            set_world(scene)
        if not any(ob.type == "LIGHT" and not ob.hide_render for ob in scene.objects):
            add_light(scene)
        add_floor(scene)
    why = draw(scene, job["picture"], job["size"])
    if not why and own is None and not 0.06 < brightness(job["picture"]) < 0.93:
        for ob in scene.objects:
            if ob.type == "LIGHT":
                ob.hide_render = True
        add_light(scene)
        set_world(scene)
        why = draw(scene, job["picture"], job["size"])
        report["relit"] = True
    if why:
        report["picture_error"] = why


def main():
    job = json.load(open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8"))
    report = {}
    scene = bpy.context.scene
    fresh = not job.get("file")
    try:
        if fresh:
            for ob in list(bpy.data.objects):
                bpy.data.objects.remove(ob)
            for kind in (bpy.data.meshes, bpy.data.lights, bpy.data.cameras, bpy.data.materials):
                for one in list(kind):
                    kind.remove(one)
        if job["action"] == "run":
            before, kinds = {o.name for o in scene.objects}, {o.type for o in scene.objects}
            sys.addaudithook(_watch)
            if run_script(job["script"], report):
                scene = bpy.context.scene
                if bpy.context.object and bpy.context.object.mode != "OBJECT":
                    bpy.ops.object.mode_set(mode="OBJECT")
                after = {o.name for o in scene.objects}
                report["new"], report["gone"] = sorted(after - before)[:SHOWN], sorted(before - after)[:SHOWN]
                report["apart"] = apart(scene)[:12]
                # So that the saved scene can be rendered in Blender as it is. "Delete everything" at the start of a script means the objects, not the light.
                if (fresh or "LIGHT" in kinds) and not any(o.type == "LIGHT" for o in scene.objects):
                    add_light(scene)
                if fresh and _plain_world(scene):
                    set_world(scene)
                if fresh or "CAMERA" in kinds:
                    if scene.camera is None or scene.camera.name not in scene.objects:
                        scene.camera = next((o for o in scene.objects if o.type == "CAMERA"), None) or add_camera(scene)
                if job.get("absolute"):
                    bpy.ops.file.make_paths_absolute()
                bpy.ops.wm.save_as_mainfile(filepath=job["save"], copy=True, relative_remap=False, check_existing=False)
        if "error" not in report:
            report["scene"] = describe(scene)
            if job.get("picture"):
                picture(scene, job, report)
    except Exception as e:
        report["failed"] = f"{type(e).__name__}: {' '.join(str(e).split())[:300]}"
    with open(job["report"], "w", encoding="utf-8") as out:
        json.dump(report, out, ensure_ascii=False)


main()
