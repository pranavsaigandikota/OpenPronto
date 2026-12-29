"""Starts Pronto. The code is in openpronto/ui/main.py.

This file stays in the top folder: OpenPronto.exe, the .bat files, and shortcuts and autostart tasks from older versions run it.
"""
import sys


def main() -> int:
    if len(sys.argv) > 1 and (not sys.argv[1].startswith("-") or sys.argv[1] in ("--version", "--help", "-h")):
        from openpronto.cli import main as start        # "main.py ask ..." answers in the terminal, without loading the window
    else:
        from openpronto.ui.main import main as start
    return start()


if __name__ == "__main__":
    sys.exit(main())
