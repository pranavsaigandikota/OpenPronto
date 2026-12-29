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
