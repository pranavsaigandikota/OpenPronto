"""Which model-written Blender scripts Pronto refuses to run. Nothing here starts Blender."""
import pytest

from openpronto.tools import creative


@pytest.fixture(autouse=True)
def blender_added(monkeypatch):
    monkeypatch.setattr(creative.features, "is_enabled", lambda name: True)


def test_without_the_add_on_nothing_runs_and_nothing_is_asked(monkeypatch):
    monkeypatch.setattr(creative.features, "is_enabled", lambda name: False)
    assert "addons add blender" in creative.refusal({"action": "run", "script": "import bpy"})


@pytest.mark.parametrize("script", [
    "import os\nos.remove('x')", "import subprocess", "open('C:/a.txt', 'w').write('x')", "__import__('os')", "eval('1')",
    "getattr(bpy, 'ops')", "bpy.app.handlers.load_post.append(print)", "bpy.data.libraries.load('x.blend')",
])
def test_ways_out_of_the_scene_are_refused(script):
    assert creative.problem(creative.tidy("import bpy\n" + script))


@pytest.mark.parametrize("script", ["bpy.ops.wm.quit_blender()", "bpy.ops.wm.save_as_mainfile(filepath='C:/x.blend')", "bpy.ops.render.render(write_still=True)"])
def test_quitting_saving_and_rendering_are_taken_out(script):
    assert creative.tidy("x = 1\n" + script).splitlines()[1].startswith("pass ")


def test_an_ordinary_scene_script_passes():
    script = "```python\nimport bpy\nimport math\nbpy.ops.mesh.primitive_cube_add(size=2)\nob = bpy.context.object\nob.rotation_euler.z = math.pi / 4\n```"
    assert creative.problem(creative.tidy(script)) == ""


def test_one_yes_can_cover_the_other_scripts_of_an_answer_and_nothing_else():
    from openpronto.safety import file_guard

    script, command = file_guard.Ask("Run this script", "script"), file_guard.Ask("Run this command", "command")
    given = file_guard.ApproveAll()
    assert not given.covers(script)
    given.add(script)
    assert given.covers(file_guard.Ask("Another script", "script"))
    assert not given.covers(command) and not given.covers(file_guard.Ask("x", "delete"))
