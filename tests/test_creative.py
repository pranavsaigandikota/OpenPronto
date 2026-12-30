"""Which model-written Blender scripts Pronto refuses to run. Nothing here starts Blender."""
import pytest

from openpronto.tools import creative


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
