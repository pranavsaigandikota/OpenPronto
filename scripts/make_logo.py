"""Draws the logo files from the character in openpronto/ui/mascot.py, so that the app, the icon and the pages show the same one.

    python scripts/make_logo.py          (needs PyQt6 and Pillow)
"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from openpronto.ui.mascot import PRONTO_ID, PRONTO_LOOK, mascot_pixmap  # noqa: E402


def main() -> None:
    app = QApplication.instance() or QApplication([])
    big = ROOT / "assets" / "openpronto.png"
    mascot_pixmap(PRONTO_ID, PRONTO_LOOK, 1024).save(str(big))
    pic = Image.open(big).convert("RGBA")
    pic = pic.crop(pic.getbbox())
    side = round(max(pic.size) * 1.04)
    whole = Image.new("RGBA", (side, side))
    whole.paste(pic, ((side - pic.width) // 2, (side - pic.height) // 2))
    whole.resize((512, 512), Image.LANCZOS).save(big, optimize=True)
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    small = [whole.resize((n, n), Image.LANCZOS) for n in sizes]
    for ico in (ROOT / "assets" / "openpronto.ico", ROOT / "site" / "openpronto.ico"):
        small[-1].save(ico, sizes=[(n, n) for n in sizes], append_images=small[:-1])
    del app


if __name__ == "__main__":
    main()
