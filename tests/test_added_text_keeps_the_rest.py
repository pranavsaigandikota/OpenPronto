"""Asked to add a line, a small model replaced the whole file with it. Found while trying the terminal commands with a real model."""
from __future__ import annotations

from openpronto.tools import pc_tools
import pytest


def write(path, content, request):
    asked = []
    out = pc_tools.run("write_file", {"path": str(path), "content": content}, approve=lambda *a, **k: asked.append(a) or True, user_text=request, typed=request)
    return out, asked


@pytest.mark.parametrize("request_text", ["add butter to shopping.txt", "Append butter to the list in shopping.txt", "put butter on my list shopping.txt"])
def test_adding_never_throws_the_rest_away(tmp_path, request_text):
    f = tmp_path / "shopping.txt"
    f.write_text("milk\neggs\n")
    out, asked = write(f, "butter", request_text)
    assert "withheld" in out and "append_text" in out and f.read_text() == "milk\neggs\n"
    assert not asked        # refused before anybody has to notice it in a question


@pytest.mark.parametrize("request_text, content", [
    ("add butter to shopping.txt", "milk\neggs\nbutter\n"),
    ("replace the list in shopping.txt with butter", "butter"),
    ("add butter and remove the rest from shopping.txt", "butter"),
    ("write butter into a new file", "butter"),
])
def test_what_was_really_asked_still_works(tmp_path, request_text, content):
    f = tmp_path / "shopping.txt"
    f.write_text("milk\neggs\n")
    out, _asked = write(f, content, request_text)
    assert "withheld" not in out and f.read_text().split() == content.split()
