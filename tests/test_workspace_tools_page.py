"""The Tools page, and reply length."""
import sys
from unittest.mock import patch

import pytest


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Workspace UI")
def test_tools_and_mcp_page_opens_and_refreshes():
    from PyQt6.QtWidgets import QApplication, QCheckBox, QComboBox, QPushButton
    from openpronto.phone import phone_chat
    from openpronto.ui import workspace_ui as workspace

    app = QApplication.instance() or QApplication([])
    with (
        patch.object(workspace, "list_chat_models", return_value=[]),
        patch("openpronto.models.auto_runtime.list_models_detailed", return_value=[]),
        patch.object(workspace.WorkspaceWindow, "_check_ollama"),
        patch.object(workspace.resource_monitor.monitor, "subscribe"),
        patch.object(workspace.resource_monitor.monitor, "start"),
        patch.object(workspace.instant, "warm"),
        patch.object(phone_chat, "detect_tailscale_ip", return_value=None),
        patch.object(phone_chat, "phone_chat_token", return_value=""),
    ):
        window = workspace.WorkspaceWindow()
        try:
            for _ in range(2):
                window.show_page("tools")
                assert window.pages.currentWidget() is window.tools_page
                labels = [box.text() for box in window.tools_page.findChildren(QCheckBox)]
                assert any("Hide OpenPronto" in text for text in labels)
                assert any("Enable global keyboard shortcuts" in text for text in labels)
                app.processEvents()
            window.nav["settings"].click()
            assert window.pages.currentWidget() is window.settings_page
            assert any(button.text() == "Forget past chats" for button in window.settings_page.findChildren(QPushButton))
            choices = window.settings_page.findChildren(QComboBox)
            assert any(box.findData("detailed") >= 0 for box in choices)
            assert any(box.count() >= 8 for box in choices)
            palette = next(box for box in choices if box.findData("white") >= 0 and box.findData("black") >= 0)
            with patch.object(workspace.settings, "set") as set_setting:
                palette.setCurrentIndex(palette.findData("white"))
                assert "QWidget#app { background: #ffffff" in window.styleSheet()
                set_setting.assert_called_with("app_palette", "white")
                palette.setCurrentIndex(palette.findData("black"))
                assert "QWidget#app { background: #000000;" in window.styleSheet()
        finally:
            window.close()


def test_balanced_replies_scale_with_request():
    from openpronto.chat.brain import wants_detail

    assert not wants_detail("What's the time?")
    assert wants_detail("Write a Python function with unit tests")
    assert wants_detail("Explain the result", "detailed")
    assert not wants_detail("Briefly explain this Python code", "detailed")


def test_the_search_finds_a_service_and_the_button_shows_them_all():
    from PyQt6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton
    from openpronto.phone import phone_chat
    from openpronto.tools import mcp_catalog
    from openpronto.ui import workspace_ui as ui

    app = QApplication.instance() or QApplication([])
    with patch.object(ui.WorkspaceWindow, "_check_ollama"), patch.object(ui.instant, "warm"), patch.object(phone_chat, "detect_tailscale_ip", return_value=None):
        window = ui.WorkspaceWindow()
        try:
            window.show()
            window.show_page("tools")
            app.processEvents()
            names = {s.name for s in mcp_catalog.CATALOG}

            def seen():
                app.processEvents()
                return {x.text() for x in window.tools_page.findChildren(QLabel) if x.isVisible() and x.text() in names}
            find = next(e for e in window.tools_page.findChildren(QLineEdit) if e.accessibleName() == "Search services")
            assert seen() == {s.name for s in mcp_catalog.CATALOG if s.id in mcp_catalog.FIRST}
            find.setText("todo")
            assert seen() == {"Todoist"}
            find.setText("jira ticket")
            assert seen() == {"Jira and Confluence"}
            find.setText("zzz")
            assert not seen()
            find.setText("")
            next(b for b in window.tools_page.findChildren(QPushButton) if b.text().startswith("Show all")).click()
            assert seen() == names
        finally:
            window.close()
            window.deleteLater()


def test_no_status_dots_only_the_creature():
    from pathlib import Path

    from openpronto.ui import main, workspace_ui
    for module in (main, workspace_ui):
        code = Path(module.__file__).read_text(encoding="utf-8")
        assert "StatusDot" not in code and "_orb_icon" not in code and "\\u25cf" not in code
    assert "foot_mascot.force_working = busy" in code
