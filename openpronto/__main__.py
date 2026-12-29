"""``python -m openpronto`` opens the app window. With a command, such as ``ask``, it answers in the terminal."""
import sys


def main() -> int:
    if len(sys.argv) > 1 and (not sys.argv[1].startswith("-") or sys.argv[1] in ("--version", "--help", "-h")):
        from openpronto.cli import main as start

        return start()
    if len(sys.argv) == 1:
        sys.argv.append("--workspace")
    from openpronto.ui.main import main as start

    return start()


if __name__ == "__main__":
    sys.exit(main())
