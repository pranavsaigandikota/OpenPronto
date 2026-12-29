"""The app's own dialogs: closing one is never a yes, and nothing on them is cut off."""
from __future__ import annotations

import os
import sys

import pytest

if sys.platform != "win32":
    pytest.skip("Windows window", allow_module_level=True)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt, QTimer  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QLineEdit, QWidget  # noqa: E402

from openpronto.ui import dialogs, look  # noqa: E402

app = QApplication.instance() or QApplication([])


@pytest.fixture
def window():
    look.install(app)
    w = QWidget()
    w.setStyleSheet(look.css(look.SHEET))
    w.resize(900, 700)
    w.show()
    yield w
    w.close()


def when_open(act) -> None:
    def go() -> None:
        box = app.activeModalWidget()
        QTimer.singleShot(20, go) if box is None else act(box)

    QTimer.singleShot(20, go)


@pytest.mark.parametrize("key, gone, yes", [(Qt.Key.Key_Escape, False, False), (Qt.Key.Key_Return, False, True), (Qt.Key.Key_Return, True, False)])
def test_escape_is_a_no_and_enter_deletes_nothing(window, key, gone, yes):
    when_open(lambda box: QTest.keyClick(app.focusWidget() or box, key))
    assert dialogs.Box.question(window, "Delete it?", "Really", yes="Delete", gone=gone) is yes


def test_the_right_button_is_a_yes_and_the_cross_is_a_no(window):
    when_open(lambda box: box.buttons()[0].click())
    assert dialogs.Box.question(window, "Go on?", "Text")
    when_open(lambda box: box.closer.click())
    assert not dialogs.Box.question(window, "Go on?", "Text")


def test_long_labels_and_long_texts_fit(window):
    seen = {}

    def look_at(box):
        seen["cut"] = [b.text() for b in box.buttons() if b.width() < b.sizeHint().width()]
        shown = [w for w in (box._scroll, box._code, box._more, box._toggle) if w.isVisible()]
        seen["over"] = [i for i, (a, b) in enumerate(zip(shown, shown[1:])) if b.geometry().top() - a.geometry().bottom() < 8]
        seen["low"] = box.height() <= box.screen().availableGeometry().height() + 2 * dialogs.SHADOW
        seen["default"] = box.defaultButton().text()
        box.reject()

    box = dialogs.Box(window)
    box.setText("Pronto wants to do this:")
    box.setCode("a very long command " * 400)
    box.setInformativeText("Why " * 60)
    box.setDetailedText("all of it\n" * 500)
    for text in ("Approve once", "Approve all for this task", "Always for this folder"):
        box.addButton(text, box.ButtonRole.AcceptRole)
    box.setDefaultButton(box.addButton("Deny", box.ButtonRole.RejectRole))
    when_open(look_at)
    box.exec()
    assert seen == {"cut": [], "over": [], "low": True, "default": "Deny"} and box.clickedButton() is None
    assert box.text().startswith("Pronto wants") and "very long command" in box.text()


def test_a_command_is_shown_as_text_and_not_as_html(window):
    box = dialogs.Box(window)
    box.setCode("<b>del</b> x")
    assert box._code.toPlainText() == "<b>del</b> x"


def test_asking_for_a_line(window):
    def fill(box):
        box.findChild(QLineEdit).setText("Nora")
        box.buttons()[0].click()

    when_open(fill)
    assert dialogs.Ask.getText(window, "New agent", "Name") == ("Nora", True)
    when_open(lambda box: box.reject())
    assert dialogs.Ask.getItem(window, "Pick", "One", ["a", "b"], 1) == ("b", False)


def test_the_window_is_bright_again_afterwards(window):
    when_open(lambda box: box.reject())
    dialogs.Box.information(window, "Done", "Text")
    QTest.qWait(400)
    assert not [w for w in window.findChildren(QWidget) if isinstance(w, dialogs._Dim) and w.depth > 0]
