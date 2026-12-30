"""The Coder and the skills in the window: who is added, what is asked first, what is undone, and what the cards show."""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows Workspace UI")
if sys.platform != "win32":
    pytest.skip("Windows Workspace UI", allow_module_level=True)

from PyQt6.QtWidgets import QApplication, QFileDialog, QLabel, QPushButton, QTextBrowser  # noqa: E402

from openpronto.safety import sealed
from openpronto.coder import coder  # noqa: E402
from openpronto.safety import file_guard  # noqa: E402
from openpronto.memory import library  # noqa: E402
from openpronto.phone import phone_chat  # noqa: E402
from openpronto.tools import skills  # noqa: E402
from openpronto.ui import workspace_ui as ui  # noqa: E402
from openpronto.chat.activity import ActivityLog  # noqa: E402
from openpronto.safety.safety_gate import gate  # noqa: E402

KEY = f"bot:{ui.CODER_ID}"
OLD_BOTS = [
    {"id": ui.JARVIS_ID, "kind": "jarvis", "name": "Pronto", "color": "#123456", "messages": [{"role": "user", "content": "hello", "ts": 1}]},
    {"id": "bot-7", "kind": "persona", "name": "Chef", "color": "#654321", "model": "cook:1b", "model_picked": True,
     "messages": [{"role": "user", "content": "soup?", "ts": 2}], "instructions": "You cook."},
]


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """No real data, no models, and no box that waits for a click."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(ui, "DATA_DIR", tmp_path)
    for name in ("BOTS_FILE", "GROUPS_FILE", "CHAT_BACKUPS_FILE"):
        monkeypatch.setattr(ui, name, tmp_path / f"{name.lower()}.json")
    ui.BOTS_FILE.write_text(json.dumps(OLD_BOTS), encoding="utf-8")
    monkeypatch.setattr(skills, "SKILLS_DIR", tmp_path / "skills")
    monkeypatch.setattr(skills, "BUILTIN_SKILLS_DIR", tmp_path / "builtin")
    monkeypatch.setattr(skills, "_vectors", {})
    monkeypatch.setattr(library, "embed", lambda _t: None)
    monkeypatch.setattr(ui, "list_chat_models", lambda: ["test:1b"])
    monkeypatch.setattr(ui.WorkspaceWindow, "_check_ollama", lambda _s: None)
    monkeypatch.setattr(ui.resource_monitor.monitor, "subscribe", lambda *_a: None)
    monkeypatch.setattr(ui.resource_monitor.monitor, "start", lambda: None)
    monkeypatch.setattr(type(ui.resource_monitor.monitor), "paused", False)
    monkeypatch.setattr(ui.instant, "warm", lambda: None)
    monkeypatch.setattr(ui.pc_tools, "chat_model", lambda: "test:1b")
    monkeypatch.setattr(ui.pc_tools, "installed_models", lambda: {"test:1b"})
    monkeypatch.setattr(ui.pc_tools, "make_room_for_research", lambda *_a, **_k: None)
    monkeypatch.setattr(phone_chat, "detect_tailscale_ip", lambda: None)
    monkeypatch.setattr(phone_chat, "phone_chat_token", lambda: "")
    monkeypatch.setattr(coder, "pick_model", lambda *_a, **_k: ("test:1b", 8192))
    monkeypatch.setattr(coder, "run", lambda *_a, **_k: pytest.fail("the coding job was started"))
    log = ActivityLog(tmp_path / "activity.db")
    monkeypatch.setattr(ui, "activity", lambda: log)
    yield
    log.db.close()


@pytest.fixture
def boxes(monkeypatch):
    """What message boxes said, and the folder the next folder dialog gives."""
    class Boxes:
        said: list[str] = []
        folder = ""
        files: list[str] = []
        opened = 0

    box = Boxes()
    box.said = []

    def folder(*_a, **_k):
        box.opened += 1
        return box.folder

    monkeypatch.setattr(ui.Box, "information", lambda *a, **_k: box.said.append(a[2]))
    monkeypatch.setattr(ui.Box, "warning", lambda *a, **_k: box.said.append(a[2]))
    monkeypatch.setattr(ui.Box, "question", lambda *_a, **_k: False)
    monkeypatch.setattr(ui.Box, "exec", lambda _s: pytest.fail("a box waited for a click"))
    monkeypatch.setattr(ui.QDialog, "exec", lambda _s: pytest.fail("a dialog waited for a click"))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", folder)
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_a, **_k: (box.files, ""))
    return box


@pytest.fixture
def window(boxes):
    global _app             # kept: without it Qt's application goes away here, and the next file that makes a window ends the whole run
    app = _app = QApplication.instance() or QApplication([])
    win = ui.WorkspaceWindow()
    yield win
    win.close()
    win.deleteLater()
    app.processEvents()


@pytest.fixture
def project(tmp_path):
    folder = tmp_path / "shop"
    folder.mkdir()
    (folder / "app.py").write_text("print(1)\n", encoding="utf-8")
    return folder


@pytest.fixture
def bot(window, project):
    b = window._bot(ui.CODER_ID)
    b["project"], b["project_since"] = str(project), 0
    window.select(KEY)
    return b


def ask(window, text: str) -> str:
    """One request, run here instead of in a thread. Returns the answer in the chat."""
    window._append(KEY, {"role": "user", "content": text})
    window._run_persona(KEY, text, [])
    last = window._bot(ui.CODER_ID)["messages"][-1]
    assert last["role"] == "assistant" and KEY not in window.busy
    return last["content"]


def report(*files) -> dict:
    return {"question": not files, "steps": 1, "fixes": 0, "proof": "", "passed": None, "files": list(files)}


def writes(project: Path, text: str):
    """A stand-in for the coding job that changes app.py the way the real one does."""
    def run(_request, _root, _model, _ctx, _ask, _stopped, _say, turn, *_a):
        target = project / "app.py"
        gate.undo_mgr.working_on(turn.id)
        op = gate.undo_mgr.snapshot("edit_file", target)
        target.write_text(text, encoding="utf-8")
        gate.undo_mgr.record_post_state(op, target)
        return "Changed it.", report(("app.py", 1, 1, "changed"))
    return run


def texts(widget) -> list[str]:
    return [w.text() for w in widget.findChildren(QLabel)] + [b.text() for b in widget.findChildren(QPushButton)]


# ------------------------------------------------------------------ who is in the list
def test_the_coder_is_added_once_and_the_others_stay_as_they_were(window):
    ids = [b["id"] for b in window.bots]
    assert ids.count(ui.CODER_ID) == 1 and ids[0] == ui.JARVIS_ID and "bot-7" in ids
    chef = window._bot("bot-7")
    assert {k: chef[k] for k in OLD_BOTS[1]} == OLD_BOTS[1]
    assert window._bot(ui.JARVIS_ID)["messages"] == OLD_BOTS[0]["messages"]
    on_disk = sealed.read_json(ui.BOTS_FILE)      # saved at once, as it is only added this one time
    assert ui.CODER_ID in [b["id"] for b in on_disk]
    assert [b["id"] for b in window._load_bots()] == ids


def test_a_removed_coder_does_not_come_back(window):
    window.bots = [b for b in window.bots if b["id"] != ui.CODER_ID]
    window._save_all()
    assert ui.CODER_ID not in [b["id"] for b in window._load_bots()]
    assert ui.CODER_ID not in [b["id"] for b in window._load_bots()]


def test_a_first_start_has_one_coder():
    ui.BOTS_FILE.unlink()
    assert [b["id"] for b in ui.WorkspaceWindow._load_bots(None)].count(ui.CODER_ID) == 1


def test_a_coder_that_is_there_already_is_kept():
    mine = {"id": ui.CODER_ID, "name": "My coder", "color": "#111111", "messages": [{"role": "user", "content": "x"}], "model": "m", "model_picked": True}
    ui.BOTS_FILE.write_text(json.dumps(OLD_BOTS + [mine]), encoding="utf-8")
    got = [b for b in ui.WorkspaceWindow._load_bots(None) if b["id"] == ui.CODER_ID]
    assert len(got) == 1 and got[0]["name"] == "My coder" and got[0]["messages"] == mine["messages"]


# ------------------------------------------------------------------ the project folder
def test_the_folder_button_shows_only_for_the_coder(window, bot, project):
    assert not window.btn_project.isHidden() and window.btn_project.text() == "shop" and str(project) in window.btn_project.toolTip()
    window.select("bot:bot-7")
    assert window.btn_project.isHidden()
    bot.pop("project")
    window.select(KEY)
    assert window.btn_project.text() == "Choose project"


def test_nothing_is_sent_without_a_folder(window, boxes, monkeypatch):
    monkeypatch.setattr(window, "_run_persona", lambda *_a: pytest.fail("sent"))
    window.select(KEY)
    window.composer.setPlainText("add a price page")
    window._send()
    assert boxes.opened == 1 and window.composer.toPlainText() == "add a price page"
    assert window._bot(ui.CODER_ID)["messages"] == []


@pytest.mark.parametrize("which", ["home", "documents", "drive"])
def test_a_folder_that_is_too_much_is_refused_with_the_reason(window, boxes, monkeypatch, which):
    monkeypatch.setattr(window, "_run_persona", lambda *_a: pytest.fail("sent"))
    (Path.home() / "Documents").mkdir()
    boxes.folder = {"home": str(Path.home()), "documents": str(Path.home() / "Documents"), "drive": Path.home().anchor}[which]
    window.select(KEY)
    window.composer.setPlainText("add a price page")
    window._send()
    assert len(boxes.said) == 1 and "one project" in boxes.said[0]
    assert not window._bot(ui.CODER_ID).get("project") and window.composer.toPlainText()


def sent(window, monkeypatch) -> tuple[list, threading.Event]:
    got, done = [], threading.Event()
    monkeypatch.setattr(window, "_run_persona", lambda *a: (got.append(a), done.set()))
    return got, done


def test_choosing_a_folder_sends_the_request(window, boxes, project, monkeypatch):
    got, done = sent(window, monkeypatch)
    boxes.folder = str(project)
    window.select(KEY)
    window.composer.setPlainText("add a price page")
    window._send()
    assert done.wait(5) and got[0][:2] == (KEY, "add a price page")
    bot = window._bot(ui.CODER_ID)
    assert bot["project"] == str(project) and [m["content"] for m in bot["messages"]] == ["add a price page"]
    assert window.composer.toPlainText() == "" and window.btn_project.text() == "shop"
    window.composer.setPlainText("now a contact page")
    done.clear()
    window._send()
    assert done.wait(5) and boxes.opened == 1             # asked only once


def test_coding_requests_about_logins_are_coding_requests(window, bot, monkeypatch):
    """The box that saves a login for a website is for logins of the user, not for the pages they build."""
    opened, got = [], []
    monkeypatch.setattr(window, "_login_dialog", lambda **_k: opened.append(1) or "")
    monkeypatch.setattr(window, "_copy_secret", lambda *_a: opened.append(2))
    monkeypatch.setattr(window, "_run_persona", lambda *a: got.append(a[1]))
    wanted = ["add a login page", "add a password field to the sign-up form", "save the login in a cookie", "store the password hash in the users table"]
    for text in wanted:
        window.composer.setPlainText(text)
        window._send()
    end = time.time() + 5
    while len(got) < len(wanted) and not opened and time.time() < end:
        time.sleep(0.01)
    assert sorted(got) == sorted(wanted) and not opened


def test_a_folder_that_is_gone_is_asked_for_again(window, boxes, bot, monkeypatch):
    monkeypatch.setattr(window, "_run_persona", lambda *_a: pytest.fail("sent"))
    bot["project"] += "-gone"
    window.composer.setPlainText("go on")
    window._send()
    assert boxes.opened == 1


def test_no_new_folder_while_it_works(window, boxes, bot, project):
    window.busy.add(KEY)
    assert not window._choose_project() and boxes.opened == 0
    window.busy.discard(KEY)


# ------------------------------------------------------------------ a job
def test_a_job_gets_the_folder_and_earlier_messages(window, bot, project, monkeypatch):
    seen = []
    monkeypatch.setattr(coder, "run", lambda *a: (seen.append(a), a[6]("Reading"), ("It prints 1.", report()))[-1])
    assert ask(window, "what does it print?") == "It prints 1."
    ask(window, "and why?")
    request, root, model, ctx, _ask, stopped, _say, turn, earlier, offers, guide = seen[1]
    assert (request, root, model, ctx, offers, guide) == ("and why?", project, "test:1b", 8192, None, "")
    assert earlier == "User: what does it print?\nYou: It prints 1." and not stopped()
    assert ui.activity().recent()[0]["id"] == turn.id and "last_job" not in bot


def test_messages_about_another_folder_are_left_out(window, boxes, bot, tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(coder, "run", lambda *a: (seen.append(a[8]), ("Fine.", report()))[-1])
    ask(window, "about the shop")
    boxes.folder = str(tmp_path / "other")
    Path(boxes.folder).mkdir()
    time.sleep(0.05)                    # the clock of some Windows PCs moves in steps of 16 ms
    assert window._choose_project()
    ask(window, "first here")
    ask(window, "second here")
    assert seen[1] == "" and "shop" not in seen[2] and "first here" in seen[2]


def test_a_new_chat_remembers_its_own_messages(window, boxes, bot, tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(coder, "run", lambda *a: (seen.append(a[8]), ("Fine.", report()))[-1])
    for i in range(3):
        ask(window, f"about the shop {i}")
    boxes.folder = str(tmp_path / "other")
    Path(boxes.folder).mkdir()
    window._choose_project()
    window._new_chat()
    ask(window, "make it blue")
    ask(window, "now green")
    assert "make it blue" in seen[-1]


def test_a_job_that_changed_files_can_be_undone(window, bot, project, monkeypatch):
    monkeypatch.setattr(coder, "run", writes(project, "print(2)\n"))
    assert "**undo**" in ask(window, "print 2")
    assert bot["last_job"] == ui.activity().recent()[0]["id"]
    monkeypatch.setattr(coder, "run", lambda *_a: pytest.fail("undo started a job"))
    assert ask(window, "undo").startswith("Undone: 1 file change of the last job.")
    assert (project / "app.py").read_text(encoding="utf-8") == "print(1)\n"
    assert "nothing left to undo" in ask(window, "undo")


def test_a_question_does_not_change_what_undo_takes_back(window, bot, project, monkeypatch):
    monkeypatch.setattr(coder, "run", writes(project, "print(2)\n"))
    ask(window, "print 2")
    job = bot["last_job"]
    monkeypatch.setattr(coder, "run", lambda *_a: ("It prints 2.", report()))
    assert "undo" not in ask(window, "what does it print?") and bot["last_job"] == job


def test_a_job_that_breaks_says_so_and_can_be_undone(window, bot, project, monkeypatch):
    change = writes(project, "print(2)\n")

    def breaks(*a):
        change(*a)
        raise RuntimeError("the model went away")

    monkeypatch.setattr(coder, "run", breaks)
    said = ask(window, "print 2")
    assert "the model went away" in said and "undo" in said
    assert ask(window, "undo that").startswith("Undone: 1")


def test_a_job_that_breaks_before_any_change_keeps_the_one_before_undoable(window, bot, project, monkeypatch):
    monkeypatch.setattr(coder, "run", writes(project, "print(2)\n"))
    ask(window, "print 2")
    monkeypatch.setattr(coder, "run", lambda *_a: 1 / 0)
    ask(window, "print 3")
    assert ask(window, "undo").startswith("Undone: 1")


def test_nothing_to_undo_and_paused(window, bot, monkeypatch):
    assert ask(window, "undo") == "There is nothing to undo yet."
    monkeypatch.setattr(type(ui.resource_monitor.monitor), "paused", True)
    assert "paused" in ask(window, "add a page")


UNDO = ["undo", "Undo!", "undo that", "please undo it", "Undo everything please", "revert that", "roll back", "rollback the last job", "undo the last change",
        "undo your changes", "undo your last changes"]
MORE_UNDO = ["undo all changes", "undo the changes", "undo all of it"]
WORK = ["undo the last commit in the code", "add an undo button", "undo button does not work", "make undo work with ctrl+z", "revert the commit abc123", "undo that and add a menu",
        "roll back the database migration", "please undo the rename of the class Shop", "undo the changes in app.py", "undo/redo", "why was that undone?"]


def undone(window, bot, monkeypatch, text: str) -> bool:
    took, started = [], []
    bot["last_job"] = "job-1"
    monkeypatch.setattr(gate.undo_mgr, "undo_turn", lambda turn: (took.append(turn), (2, ["b.py: changed since"]))[-1])
    monkeypatch.setattr(coder, "run", lambda *a: (started.append(a[0]), ("Done.", report()))[-1])
    said = ask(window, text)
    assert bool(took) != bool(started)
    if took:
        assert took == ["job-1"] and "2 file changes" in said and "- b.py: changed since" in said
    return bool(took)


def test_undo_phrases_take_the_last_job_back(window, bot, monkeypatch):
    assert [t for t in UNDO if not undone(window, bot, monkeypatch, t)] == []


def test_more_ways_to_say_undo(window, bot, monkeypatch):
    assert [t for t in MORE_UNDO if not undone(window, bot, monkeypatch, t)] == []


def test_work_that_mentions_undo_is_work(window, bot, monkeypatch):
    assert [t for t in WORK if undone(window, bot, monkeypatch, t)] == []


def test_yes_to_all_does_not_cover_installing(window, bot, monkeypatch):
    asked = []
    monkeypatch.setattr(window, "_approved", lambda _n, action, _k: (asked.append(action), "all")[-1])
    monkeypatch.setattr(coder, "run", lambda *a: ([a[4](x) for x in ("npm test", "npm run build", "npm install left-pad")], ("Done.", report()))[-1])
    ask(window, "tidy up")
    assert asked == ["npm test", "npm run build", "npm install left-pad"]


def test_yes_to_all_does_not_cover_deleting(window, bot, monkeypatch):
    asked, answers = [], iter(["all", "once", "deny", "once"])
    monkeypatch.setattr(window, "_approved", lambda _n, action, _k: (asked.append(action), next(answers))[-1])
    got = []
    monkeypatch.setattr(coder, "run", lambda *a: (got.extend(a[4](x) for x in (file_guard.Ask("Run npm test", "repeat"), file_guard.Ask("Run npm test", "repeat"), "Run npm build", "Delete a.py", "Delete b.py")), ("Done.", report()))[-1])
    ask(window, "tidy up")
    assert got == [True, True, True, False, True] and asked == ["Run npm test", "Run npm build", "Delete a.py", "Delete b.py"]


# ------------------------------------------------------------------ skills
def add_skill(tmp_path: Path, name: str, about: str = "Helps", extra: str = "") -> None:
    folder = tmp_path / "from" / name
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {about}\n{extra}---\nThe steps of {name}.\n", encoding="utf-8")
    assert skills.add(folder)[0] == [name]


def test_a_named_skill_goes_with_the_job_and_a_fitting_one_is_offered(window, bot, tmp_path, monkeypatch):
    add_skill(tmp_path, "tidy-code")
    seen = []
    monkeypatch.setattr(coder, "run", lambda *a: (seen.append(a), ("Done.", report()))[-1])
    monkeypatch.setattr(skills, "fitting", lambda _t, most=2: skills.added())
    ask(window, "use the tidy-code skill on app.py")
    assert seen[0][0] == "use the tidy-code skill on app.py" and seen[0][9] is None and "The steps of tidy-code." in seen[0][10]
    ask(window, "make app.py nicer")
    assert seen[1][0] == "make app.py nicer" and seen[1][9][0]["function"]["name"] == "use_skill" and seen[1][10] == ""


def test_sending_does_not_wait_for_the_embedding_model(window, tmp_path, monkeypatch):
    """Loading that model takes seconds, and its request may wait two minutes. The window must not stand still meanwhile."""
    add_skill(tmp_path, "writer", "Writes a letter")
    where = []
    monkeypatch.setattr(library, "embed", lambda _t: where.append(threading.current_thread() is threading.main_thread()))
    window.select(ui.JARVIS_KEY)
    window.composer.setPlainText("tell me something about old bridges")
    window._send()                                          # Pronto itself is not running here, so it stops at a hint
    assert True not in where


def test_the_skills_card_opens_the_library(window, tmp_path, monkeypatch):
    from openpronto.tools import skill_library

    monkeypatch.setattr(skill_library.Library, "load", lambda _s: [])       # no test looks at the library on the internet
    add_skill(tmp_path, "alpha")
    add_skill(tmp_path, "beta")
    skills.switch("beta", False)
    ui.clear_layout(window.tools_body)
    window._skills_card()
    card = window.tools_body.itemAt(window.tools_body.count() - 1).widget()
    assert any("1 skill on" in t for t in texts(card))
    next(b for b in card.findChildren(QPushButton) if b.text() == "Open the skill library").click()
    assert window.pages.currentWidget() is window.skills_page


def test_your_skills_can_be_switched_removed_and_taken_over(window, boxes, tmp_path):
    from openpronto.ui.skill_library_ui import SkillsPage

    add_skill(tmp_path, "alpha", "word " * 100)
    add_skill(tmp_path, "beta", "Short", "disable-model-invocation: true\n")
    skills.switch("beta", False)
    for name in ("one", "two"):
        folder = Path.home() / ".tool" / "skills" / name
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text("Do it.", encoding="utf-8")
    page = SkillsPage()
    page.show_tab("mine")

    def press(text: str) -> None:
        next(b for b in page.holder.findChildren(QPushButton) if b.text() == text).click()
        QApplication.sendPostedEvents(None, 52)             # the old rows go now and not later

    shown = texts(page.holder)
    assert {"alpha", "beta", "Add 2"} <= set(shown) and any("only when you name it" in t for t in shown)
    assert max(len(t) for t in shown if t.startswith("word")) <= 160
    switches = page.holder.findChildren(ui.Switch)
    assert [s.isChecked() for s in switches] == [True, False]
    switches[0].setChecked(False)
    switches[1].setChecked(True)
    assert skills.switched_off() == {"alpha"}
    press("Remove")
    assert [s["name"] for s in skills.added()] == ["beta"]
    press("Add 2")
    assert {s["name"] for s in skills.added()} == {"beta", "one", "two"} and boxes.said == []


def test_a_chosen_folder_without_a_skill_says_so(window, boxes, tmp_path):
    from openpronto.ui.skill_library_ui import SkillsPage

    page = SkillsPage()
    page._choose_folder()                                   # nothing chosen
    assert boxes.said == []
    boxes.folder = str(tmp_path / "pack")
    (tmp_path / "pack").mkdir()
    page._choose_folder()
    assert "Nothing was added" in boxes.said[-1] and "no SKILL.md" in boxes.said[-1]
    (tmp_path / "pack" / "SKILL.md").write_text("Do it.", encoding="utf-8")
    boxes.files = [str(tmp_path / "pack" / "SKILL.md")]
    page._choose_file()
    next(b for b in page.detail_view.findChildren(QPushButton) if b.text() == "Add skill").click()
    assert [s["name"] for s in skills.added()] == ["pack"]


# ------------------------------------------------------------------ activity
def details(window, monkeypatch, turn: dict, press: str = "") -> tuple[list[str], str]:
    """Open the details of one request, look, and press a button."""
    got = []

    def show(dlg):
        got.append((texts(dlg), dlg.findChild(QTextBrowser).toPlainText()))
        if press:
            next(b for b in dlg.findChildren(QPushButton) if b.text() == press).click()
        return 0

    monkeypatch.setattr(ui.QDialog, "exec", show)
    window._activity_details(turn)
    assert len(got) == 1
    return got[0]


def test_details_show_the_changes_and_undo_them(window, boxes, bot, project, monkeypatch):
    monkeypatch.setattr(coder, "run", writes(project, "print('<b>2</b>')\n"))
    ask(window, "print <i>2</i>")
    turn = ui.activity().recent()[0]
    buttons, text = details(window, monkeypatch, turn, press="Undo 1 change")
    assert "print <i>2</i>" in text and "File changes" in text and "app.py" in text
    assert "-print(1)" in text and "+print('<b>2</b>')" in text
    assert boxes.said == ["1 of 1 changes undone."]
    assert (project / "app.py").read_text(encoding="utf-8") == "print(1)\n"
    buttons, text = details(window, monkeypatch, turn)
    assert not any(b.startswith("Undo") for b in buttons) and "(undone)" in text


def test_details_without_changes_have_no_undo(window, bot, monkeypatch):
    monkeypatch.setattr(coder, "run", lambda *a: (a[7].step("tool", "read_file app.py", "print(1)", 120), a[7].step("check", "Tests", ok=False), ("Fine.", report()))[-1])
    ask(window, "look at it")
    buttons, text = details(window, monkeypatch, ui.activity().recent()[0])
    assert "Close" in buttons and not any(b.startswith("Undo") for b in buttons)
    assert "read_file app.py" in text and "did not work" in text and "File changes" not in text


def test_several_changes_are_counted_and_undone_in_order(window, boxes, bot, project, monkeypatch):
    first, second = writes(project, "print(2)\n"), writes(project, "print(3)\n")

    def both(*a):
        first(*a)
        time.sleep(0.02)                                    # the order is kept by time
        return second(*a)

    monkeypatch.setattr(coder, "run", both)
    ask(window, "print 3")
    details(window, monkeypatch, ui.activity().recent()[0], press="Undo 2 changes")
    assert boxes.said == ["2 of 2 changes undone."] and (project / "app.py").read_text(encoding="utf-8") == "print(1)\n"


# ------------------------------------------------------------------ what Pronto may do
def test_settings_show_the_real_rules_and_the_folders(window, tmp_path, monkeypatch):
    monkeypatch.setattr(file_guard, "STORE", tmp_path / "allowed.json")
    (tmp_path / "Invoices").mkdir()
    assert file_guard.allow(tmp_path / "Invoices", change=False) == ""
    window._fill_settings()
    shown = " ".join(w.text() for w in window.findChildren(QLabel))
    assert "What Pronto may do" in shown and "Invoices" in shown and all(title in shown for title, _words in file_guard.rules())


def test_the_processor_can_be_chosen_in_settings(window, monkeypatch):
    from openpronto.models import compute

    monkeypatch.delenv("PRONTO_COMPUTE", raising=False)
    monkeypatch.setattr(compute, "where", lambda _m: "Graphics card")
    window._fill_settings()
    box = next(b for b in window.settings_page.findChildren(ui.QComboBox) if b.accessibleName() == "What answers are computed on")
    assert box.currentData() == "auto" and not compute.cpu_only()
    try:
        box.setCurrentIndex(box.findData("cpu"))
        assert ui.settings.compute == "cpu" and compute.cpu_only()
    finally:
        ui.settings.set("compute", "auto")


@pytest.mark.parametrize("kind, folder, buttons", [("change", "C:/x", ["Approve once", "Approve all for this task", "Always for this folder", "Deny"]), ("look", "C:/x", ["Approve once", "Always for this folder", "Deny"]),
                                                   ("delete", "", ["Approve once", "Deny"]), ("command", "", ["Approve once", "Deny"]), ("repeat", "", ["Approve once", "Approve for this job", "Deny"]),
                                                   ("send", "", ["Approve once", "Approve all for this task", "Deny"])])
def test_the_question_offers_only_what_a_yes_can_cover(window, monkeypatch, kind, folder, buttons):
    seen = []
    monkeypatch.setattr(ui.Box, "exec", lambda box: seen.append(([b.text() for b in box.buttons()], box.text(), box.defaultButton().text())))
    req = {"key": "k", "bot": "Pronto", "event": threading.Event(), "text": file_guard.Ask("Do it\n" * 40, kind, folder, note="25 files, 100 KB in all.")}
    window._ask_approval(req)
    assert req["decision"] == "deny" and set(buttons) <= set(seen[0][0]) and len([b for b in seen[0][0] if "Details" not in b]) == len(buttons)
    assert "25 files, 100 KB" in seen[0][1] and seen[0][2] == "Deny"
