"""The Mac version: every icon exists, texts name the right computer, and what needs Windows says so."""
import re
import sys
from pathlib import Path

import pytest

from openpronto.system import platform_utils

ROOT = Path(__file__).resolve().parents[1]
ON_A_MAC = pytest.mark.skipif(sys.platform != "darwin", reason="only on a Mac")


def test_every_icon_of_the_window_is_in_the_mac_font():
    from PyQt6.QtGui import QGuiApplication, QRawFont

    app = QGuiApplication.instance() or QGuiApplication([])
    assert app
    font = QRawFont(str(ROOT / "assets/ui/pronto-icons.ttf"), 16)
    used = set()
    for path in (ROOT / "openpronto").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        used |= {int(h, 16) for h in re.findall(r"\\u([eEfF][0-9a-fA-F]{3})", text)} | {ord(c) for c in text if "\ue700" <= c <= "\uf8ff"}
    used = {c for c in used if 0xE700 <= c <= 0xF8FF}
    assert used and not [hex(c) for c in sorted(used) if not font.supportsCharacter(chr(c))]


def test_the_texts_name_a_mac(monkeypatch):
    monkeypatch.setattr(platform_utils, "WINDOWS", False)
    assert platform_utils.here("Everything stays on this PC.") == "Everything stays on this Mac."


@ON_A_MAC
def test_commands_and_code_are_off():
    from openpronto.tools import pc_tools

    for name, args in (("run_powershell", {"command": "ls"}), ("run_code", {"code": "print(1)"})):
        said = pc_tools.run(name, args, approve=lambda _a: True)
        assert "Mac" in said and "Windows" in said


@ON_A_MAC
def test_files_can_be_written_and_read(tmp_path):
    from openpronto.tools import pc_tools

    target = tmp_path / "Notes" / "a.txt"
    pc_tools.run("write_file", {"path": str(target), "content": "hello"}, approve=lambda _a: True)
    assert target.read_text(encoding="utf-8") == "hello"
    assert "hello" in pc_tools.run("read_file", {"path": str(target)}, approve=lambda _a: True)
