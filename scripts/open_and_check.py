"""Open the real window, look at every page and have one short chat. Used on GitHub's Macs, and works on Windows too.

    python scripts/open_and_check.py OUT_FOLDER [MODEL]

Without a model only the pages are opened. It uses its own empty data folder, so your chats and settings are not touched.
"""
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["JARVIS_DATA_DIR"] = tempfile.mkdtemp(prefix="pronto-check-")
os.environ["PRONTO_NO_SETUP_POPUP"] = "1"

PAGES = ("tools", "skills", "routines", "activity", "settings")


def main() -> int:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    model = sys.argv[2] if len(sys.argv) > 2 else ""

    from PyQt6.QtWidgets import QApplication

    from openpronto.ui import look

    app = QApplication(look.arguments(sys.argv[:1]))
    look.install(app)
    from openpronto.tools import pc_tools
    from openpronto.ui import workspace_ui

    def wait(seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.02)

    window = workspace_ui.WorkspaceWindow()
    window.resize(1180, 820)
    window.show()
    wait(2)
    for name in PAGES:
        window.show_page(name)
        wait(1.5)
        window.grab().save(str(out / f"{name}.png"))
        print("opened", name, flush=True)
    if not model:
        return 0

    note = Path(os.environ["JARVIS_DATA_DIR"]) / "note.txt"
    note.write_text("The meeting with Ada is on Friday at 14:30.", encoding="utf-8")
    pc_tools.set_chat_model(model)
    window.models = [model]
    for bot in window.bots:
        bot["model"] = model
    key = workspace_ui.JARVIS_KEY
    window.select(key)
    window.composer.setPlainText(f"Read {note} and tell me when the meeting with Ada is.")
    window._send()
    end = time.monotonic() + 600
    messages = window._conv(key)["messages"]
    while (window.busy or len(messages) < 2) and time.monotonic() < end:
        wait(0.5)
        messages = window._conv(key)["messages"]
    wait(2)
    window.grab().save(str(out / "chat.png"))
    answer = messages[-1]["content"] if len(messages) > 1 else ""
    print("answer:", answer or "none", flush=True)
    return 0 if "14:30" in answer or "2:30" in answer else 1


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)          # threads that wait for a model would keep the check open
