"""The shared look: black by default, one font, buttons that fade, lists that glide."""
import json
import sys
import time
from unittest.mock import patch

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows Workspace UI")


@pytest.fixture(scope="module")
def app():
    from PyQt6.QtWidgets import QApplication
    from openpronto.ui import look

    app = QApplication.instance() or QApplication([])
    look.install(app)
    return app


def wait(app, until, seconds=2.0):
    end = time.time() + seconds
    while not until() and time.time() < end:
        app.processEvents()
        time.sleep(0.01)
    assert until()


@pytest.mark.parametrize("saved, shown", [("olive", "black"), ("green", "green"), ("white", "white")])
def test_the_old_default_becomes_black(tmp_path, saved, shown):
    from openpronto.core import SettingsStore

    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"app_palette": saved}))
    with patch.object(SettingsStore, "path", path):
        assert SettingsStore().app_palette == shown


def test_every_look_fills_in_the_whole_style_sheet(app):
    from openpronto.ui import workspace_ui as w

    window = w.QWidget()
    for name in w.LOOKS:
        w.WorkspaceWindow._apply_app_palette(window, name)
        assert "@" not in window.styleSheet()
    w.WorkspaceWindow._apply_app_palette(window, "a look that is gone")
    assert "QWidget#app { background: #000000" in window.styleSheet()


def test_a_button_fades_in_and_out(app):
    from PyQt6.QtCore import QEvent, QPointF
    from PyQt6.QtGui import QEnterEvent
    from PyQt6.QtWidgets import QPushButton
    from openpronto.ui import look

    with patch.object(look, "_still", return_value=False):
        button = QPushButton("Save")
        button.ensurePolished()
        app.sendEvent(button, QEnterEvent(QPointF(), QPointF(), QPointF()))
        glow = button.findChild(look._Film)
        assert glow.strength < look.HOVER
        wait(app, lambda: glow.strength == look.HOVER)
        app.sendEvent(button, QEvent(QEvent.Type.Leave))
        wait(app, lambda: glow.isHidden())


def test_a_button_that_is_off_does_not_light_up(app):
    from PyQt6.QtCore import QPointF
    from PyQt6.QtGui import QEnterEvent
    from PyQt6.QtWidgets import QPushButton
    from openpronto.ui import look

    button = QPushButton("Save")
    button.setEnabled(False)
    button.ensurePolished()
    app.sendEvent(button, QEnterEvent(QPointF(), QPointF(), QPointF()))
    assert button.findChild(look._Film) is None


def test_the_mouse_wheel_glides_and_stops_at_the_end(app):
    from PyQt6.QtCore import QPoint, QPointF, Qt
    from PyQt6.QtGui import QWheelEvent
    from PyQt6.QtWidgets import QScrollArea, QWidget
    from openpronto.ui import look

    def turn(area):
        app.sendEvent(area.viewport(), QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, -120), Qt.MouseButton.NoButton,
                                                   Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))

    with patch.object(look, "_still", return_value=False):
        area, inside = QScrollArea(), QWidget()
        inside.setFixedSize(100, 400)
        area.setWidget(inside)
        area.resize(120, 200)
        area.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        area.show()
        bar = area.verticalScrollBar()
        turn(area)
        assert bar.value() < 100
        for _ in range(4):
            turn(area)
        wait(app, lambda: bar.value() == bar.maximum())


def test_only_pronto_itself_gets_the_text_setting(monkeypatch):
    import os
    from openpronto.ui import look

    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    assert look.arguments(["pronto"])[1:] == ["-platform", "windows:fontengine=freetype"]
    assert "QT_QPA_PLATFORM" not in os.environ
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    assert look.arguments(["pronto"]) == ["pronto"]


def test_the_light_layer_is_drawn_over_the_button(app):
    from PyQt6.QtWidgets import QPushButton
    from openpronto.ui import look

    button = QPushButton()
    button.setStyleSheet("background: #202020; border: none;")
    button.resize(60, 30)
    before = button.grab().toImage().pixelColor(30, 15).lightness()
    film = look._Film(button)
    film.strength = look.PRESSED
    film.setGeometry(button.rect())
    film.show()
    assert button.grab().toImage().pixelColor(30, 15).lightness() > before
