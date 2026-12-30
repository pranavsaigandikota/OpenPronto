"""Movement: the end state is right with and without it, and nothing is left behind."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtCore import QEvent, QEventLoop, QTimer  # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel, QScrollArea, QVBoxLayout, QWidget  # noqa: E402

from openpronto.ui import look  # noqa: E402
from openpronto.ui import motion  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(params=[False, True], ids=["moving", "still"])
def still(request, monkeypatch):
    monkeypatch.setattr(motion, "still", lambda: request.param)
    return request.param


@pytest.fixture
def moving(monkeypatch):
    monkeypatch.setattr(motion, "still", lambda: False)


def wait(ms: int = 260) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


def box(app, rows: int = 3) -> tuple[QWidget, list[QLabel]]:
    w = QWidget()
    w.resize(300, 300)
    lay = QVBoxLayout(w)
    labels = [QLabel(f"Row {i}") for i in range(rows)]
    for one in labels:
        lay.addWidget(one)
    w.show()
    app.processEvents()
    return w, labels


def left_over(w: QWidget) -> list:
    return [x for x in w.findChildren(motion._Cover) if x.isVisible()] + w.findChildren(motion.QVariantAnimation)


def test_the_setting_of_the_app_turns_everything_off(monkeypatch):
    from openpronto.core import settings

    monkeypatch.setattr(settings.data if hasattr(settings, "data") else settings, "animations", False)
    assert motion.still()


@pytest.mark.parametrize("show", [motion.appear, motion.page])
def test_a_page_that_appears_takes_clicks_at_once_and_leaves_nothing(app, still, show):
    w, labels = box(app)
    for _ in range(5):
        show(w)                                 # quick changes: the last one counts
    covers = [c for c in w.findChildren(motion._Cover) if c.isVisible()]
    assert len(covers) == (0 if still else 1)
    assert w.childAt(labels[0].geometry().center()) is labels[0]
    wait()
    assert left_over(w) == []


def test_a_page_deleted_while_it_appears(app, moving):
    w, labels = box(app)
    motion.page(w)
    motion.appear(labels[1])
    motion.play(w, "own", 0.0, 1.0, lambda _v: labels[1].text())
    labels[1].deleteLater()
    wait(60)
    w.deleteLater()
    wait()                                      # nothing raises and nothing crashes


def test_nothing_moves_in_a_hidden_window(app, moving):
    w, seen = QWidget(), []
    motion.play(w, "x", 0.0, 1.0, seen.append, lambda: seen.append("done"))
    assert seen == [1.0, "done"] and not motion.running(w, "x")


def test_a_window_hidden_halfway_gets_the_end_state(app, moving):
    w, _ = box(app)
    seen = []
    motion.play(w, "x", 0.0, 1.0, seen.append)
    w.hide()
    wait(120)
    assert seen[-1] == 1.0 and not motion.running(w, "x")


def test_sections_open_and_close_also_when_changed_quickly(app, still):
    w, labels = box(app)
    part = labels[1]
    for on in (False, True, False):
        motion.unfold(part, on)
    wait()
    assert part.isHidden() and part.maximumHeight() > 10000
    motion.unfold(part, False)
    motion.unfold(part, True)
    assert not part.isHidden()
    wait()
    assert part.maximumHeight() > 10000 and part.height() > 5


def test_the_marker_follows_the_chosen_row(app, still):
    w, labels = box(app)
    marker = motion.Marker(w)
    marker.to(labels[0])
    assert marker.geometry() == labels[0].geometry()
    marker.to(labels[1])
    marker.to(labels[2])
    if still:
        assert marker.geometry() == labels[2].geometry()
    wait()
    assert marker.geometry() == labels[2].geometry()
    w.resize(400, 500)
    app.processEvents()
    assert marker.geometry() == labels[2].geometry()
    labels[2].deleteLater()
    wait(10)
    marker.to(labels[0])                        # the row before is gone
    wait()
    assert marker.geometry() == labels[0].geometry()
    marker.to(None)
    assert marker.isHidden()


def text_area(app) -> tuple[QScrollArea, QLabel, motion.Follow]:
    area, text = QScrollArea(), QLabel("line\n" * 60)
    area.setWidgetResizable(True)
    area.setWidget(text)
    area.resize(200, 200)
    follow = motion.Follow(area)
    area.show()
    app.processEvents()
    follow.to_end()
    return area, text, follow


def test_new_text_stays_in_view_until_the_user_scrolls_up(app, still):
    area, text, follow = text_area(app)
    follow.smooth = True
    bar = area.verticalScrollBar()
    text.setText("line\n" * 90)
    wait()
    assert bar.value() == bar.maximum()
    bar.setValue(bar.maximum() - 25)            # only a little up, and it must be left alone
    at = bar.value()
    text.setText("line\n" * 120)
    wait()
    assert bar.value() == at and not follow.on
    bar.setValue(bar.maximum())
    text.setText("line\n" * 150)
    wait()
    assert bar.value() == bar.maximum()


def test_scrolling_up_stops_a_movement_down(app, moving):
    area, text, follow = text_area(app)
    follow.smooth = True
    bar = area.verticalScrollBar()
    text.setText("line\n" * 100)
    wait(40)
    bar.setValue(bar.value() - 60)
    at = bar.value()
    wait()
    assert bar.value() == at


def test_a_beat_rests_out_of_sight_and_stops_without_animations(app, monkeypatch):
    off = [False]
    monkeypatch.setattr(motion, "still", lambda: off[0])
    w, _ = box(app)
    ticks = []
    beat = motion.Beat(w, 10, lambda: ticks.append(1))
    beat.start()
    wait(80)
    assert ticks
    w.hide()
    wait(40)
    assert beat.interval() == motion.Beat.REST
    n = len(ticks)
    wait(60)
    assert len(ticks) == n
    off[0] = True
    beat._tick()
    assert not beat.isActive()
    beat.start()
    assert not beat.isActive()


def test_a_later_message_is_shown_for_its_whole_time(app, still):
    w, _ = box(app)
    toast = motion.Toast(w)
    toast.say("One", 150)
    wait(100)
    toast.say("Two", 400)
    wait(200)
    assert toast.isVisible() and toast.text() == "Two" and toast.accessibleName() == "Two"
    assert w.rect().contains(toast.geometry())
    wait(500)
    assert toast.isHidden()


@pytest.mark.parametrize("name", ["black", "green", "aegean", "terracotta", "white"])
def test_text_can_be_read_in_every_look(app, name):
    ui = pytest.importorskip("workspace_ui")
    try:
        look.dress(*ui.LOOKS[name])
        m = look.MARKS
        for ground in ("APP", "SIDEBAR", "CARD", "FIELD"):
            for ink in ("TEXT", "MUTED", "LINK", "WARN", "BAD", "GOOD"):
                assert look.contrast(m[ink], m[ground]) >= 4.5, (ink, ground, m[ink], m[ground])
        assert look.contrast(look.readable("#3B82F6"), m["APP"]) >= 4.5
        assert "@" not in look.css(ui.CSS)
    finally:
        look.dress(*look.BLACK)


def test_a_long_answer_in_pieces_is_the_whole_answer(app):
    ui = pytest.importorskip("workspace_ui")
    text = "\n\n".join(f"Paragraph {i} " + "word " * 40 if i % 5 else f"```python\nx = {i}\n\ny = {i}\n```" for i in range(1, 60))
    row = ui.MessageRow("assistant", "Pronto", "#3B82F6", "jarvis-main", "", None)
    for end in range(50, len(text) + 50, 50):
        row.stream_text(text[:end])
    assert row.raw == text and len(row._parts) > 3
    shown = "".join(part.text() for part in row._parts) + row.body.text()
    assert all(f"Paragraph {i} " in shown for i in range(1, 60) if i % 5)
    assert all(f"x = {i}\n\ny = {i}" in shown for i in range(5, 60, 5))
    row.stream_text("Short")
    assert row._parts == [] and "Short" in row.body.text()
    row.deleteLater()


def test_pronto_turns_tan_once_and_a_chosen_colour_stays(tmp_path, monkeypatch):
    from openpronto.ui import mascot, workspace_ui as ui

    f = tmp_path / "bots.json"
    monkeypatch.setattr(ui, "BOTS_FILE", f)
    monkeypatch.setattr(ui, "DATA_DIR", tmp_path)

    def loaded(**saved):
        ui._save_json(f, [{"id": ui.JARVIS_ID, "name": "Pronto", "messages": [], **saved}])
        return next(b for b in ui.WorkspaceWindow._load_bots(None) if b["id"] == ui.JARVIS_ID)["color"]

    assert loaded(color=mascot.OLD_PRONTO_LOOK) == mascot.PRONTO_LOOK
    assert loaded(color=mascot.OLD_PRONTO_LOOK, tan=True) == mascot.OLD_PRONTO_LOOK      # chosen again after the change
    assert loaded(color="#D9508A") == "#D9508A"
