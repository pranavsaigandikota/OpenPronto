"""What every window shares: one font, one base style, buttons that fade under the pointer and lists that glide.

Qt's style sheets can't animate, so the fade is drawn on top of a button while the pointer is on it. ``install`` runs once per
app; the style it sets gets to see every widget and attaches the two helpers where they belong.
"""
from __future__ import annotations

import ctypes
import html
import os
import re
import sys

from PyQt6.QtCore import QAbstractAnimation, QEasingCurve, QEvent, QObject, Qt, QVariantAnimation
from PyQt6.QtGui import QColor, QFont, QFontDatabase, QPainter, QPalette
from PyQt6.QtWidgets import QApplication, QComboBox, QFrame, QMenu, QProxyStyle, QPushButton, QScrollArea, QStyle, QStyledItemDelegate, QTextBrowser, QWidget

from config import ASSETS_DIR

TEXT_FONTS = ("Segoe UI Variable Text", "Segoe UI")
DISPLAY_FONTS = ("Segoe UI Variable Display", "Segoe UI")
FADE_MS = 130
GLIDE_MS = 190
HOVER, PRESSED = 0.09, 0.17         # how strongly the button lights up
_RADIUS = {"nav": 8, "navRow": 10, "suggestion": 14, "swatch": 12, "endCall": 16}
_ROWS = ("navRow", "suggestion")    # frames that act as buttons
_style: _Style | None = None        # Qt doesn't keep it alive for Python


def plain(text: object) -> str:
    """For tooltips and message boxes, which take a text with tags in it for HTML and open the pictures it names, also on other computers."""
    text = str(text)
    return f"<span style='white-space:pre-wrap'>{html.escape(text)}</span>" if Qt.mightBeRichText(text) else text


def _still() -> bool:
    """Whether Windows is set to show no animations."""
    if sys.platform != "win32":
        return False
    on = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)      # SPI_GETCLIENTAREAANIMATION
    return not on.value


def first_font(names: tuple[str, ...]) -> str:
    have = set(QFontDatabase.families())
    return next((f for f in names if f in have), names[-1])


def asset(name: str) -> str:
    """A path for ``url(...)`` in a style sheet."""
    return (ASSETS_DIR / "ui" / name).as_posix()


class _Film(QWidget):
    """A light layer on top of a button. A child widget, because a QGraphicsEffect written in Python can crash Qt."""

    def __init__(self, button: QWidget) -> None:
        super().__init__(button)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.strength, self.radius, self.ink = 0.0, 0.0, QColor("#FFFFFF")
        self._fade = QVariantAnimation(self)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.valueChanged.connect(self._step)

    def to(self, strength: float, ms: int = FADE_MS) -> None:
        self._fade.stop()
        self._fade.setDuration(0 if _still() else ms)
        self._fade.setStartValue(float(self.strength))
        self._fade.setEndValue(float(strength))
        self.setGeometry(self.parentWidget().rect())
        self.raise_()
        self.show()
        self._fade.start()

    def _step(self, value: float) -> None:
        self.strength = value
        self.update()
        if value <= 0.001 and self._fade.endValue() == 0.0:
            self.hide()

    def paintEvent(self, _e) -> None:
        ink = QColor(self.ink)
        ink.setAlphaF(max(0.0, min(1.0, self.strength)))
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ink)
        p.drawRoundedRect(self.rect(), self.radius, self.radius)
        p.end()


def _radius(w: QWidget) -> float:
    own = re.search(r"border-radius:\s*([\d.]+)px", w.styleSheet())
    size = float(own.group(1)) if own else _RADIUS.get(w.objectName(), 10)
    return min(size, w.height() / 2, w.width() / 2)


def _is_light(w: QWidget) -> bool:
    """A white button gets darker under the pointer, and so does everything in the white look."""
    if w.objectName() == "primary" or re.search(r"background:\s*#F5F5F5", w.styleSheet(), re.I):
        return True
    return w.palette().color(QPalette.ColorRole.Window).lightness() > 160


class _Hover(QObject):
    """Fades a button in and out."""

    def eventFilter(self, w: QObject | None, e: QEvent | None) -> bool:
        kind = e.type()
        if kind not in (QEvent.Type.Enter, QEvent.Type.Leave, QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.EnabledChange, QEvent.Type.Hide):
            return False
        film = w.findChild(_Film, options=Qt.FindChildOption.FindDirectChildrenOnly)
        if kind == QEvent.Type.Enter and w.isEnabled():
            film = film or _Film(w)
            film.radius, film.ink = _radius(w), QColor("#000000" if _is_light(w) else "#FFFFFF")
            film.to(HOVER)
        elif film is not None:
            if kind == QEvent.Type.MouseButtonPress and w.isEnabled():
                film.to(PRESSED, 60)
            elif kind == QEvent.Type.MouseButtonRelease and w.isEnabled():
                film.to(HOVER if w.underMouse() else 0.0)
            elif film.strength > 0 or kind == QEvent.Type.Leave:
                film.to(0.0)
        return False


class _Glide(QObject):
    """Turns the steps of a mouse wheel into one smooth movement. Touchpads are smooth already and pass through."""

    def eventFilter(self, viewport: QObject | None, e: QEvent | None) -> bool:
        if e.type() != QEvent.Type.Wheel or not e.pixelDelta().isNull() or e.modifiers() or abs(e.angleDelta().y()) < 60 or _still():
            return False
        area = viewport.parent()
        bar = area.verticalScrollBar()
        move = area.findChild(QVariantAnimation, "glide", Qt.FindChildOption.FindDirectChildrenOnly)
        running = move is not None and move.state() == QAbstractAnimation.State.Running
        start = move.endValue() if running else bar.value()
        lines = QApplication.wheelScrollLines()
        end = max(bar.minimum(), min(bar.maximum(), round(start - e.angleDelta().y() / 120 * lines * 36)))
        if end == bar.value() and not running:
            return False                    # at the end: let the list around it move
        if move is None:
            move = QVariantAnimation(area)
            move.setObjectName("glide")
            move.setDuration(GLIDE_MS)
            move.setEasingCurve(QEasingCurve.Type.OutCubic)
            move.valueChanged.connect(bar.setValue)
            bar.sliderPressed.connect(move.stop)
        move.stop()
        move.setStartValue(bar.value())
        move.setEndValue(end)
        move.start()
        e.accept()
        return True


class _Style(QProxyStyle):
    def __init__(self) -> None:
        super().__init__("Fusion")          # the same on Windows 10 and 11, and it follows our colours
        self.hover, self.glide = _Hover(self), _Glide(self)

    def polish(self, what):                 # Qt calls this for every widget before it is first shown
        if isinstance(what, QPushButton) or isinstance(what, QFrame) and what.objectName() in _ROWS:
            what.removeEventFilter(self.hover)
            what.installEventFilter(self.hover)
        elif isinstance(what, (QScrollArea, QTextBrowser)):
            what.viewport().removeEventFilter(self.glide)
            what.viewport().installEventFilter(self.glide)
        elif isinstance(what, QComboBox):
            what.setItemDelegate(QStyledItemDelegate(what))             # the default one ignores the style sheet's ::item rules
        if isinstance(what, QMenu) or isinstance(what, QWidget) and what.metaObject().className() == "QComboBoxPrivateContainer":
            for flag in (Qt.WindowType.FramelessWindowHint, Qt.WindowType.NoDropShadowWindowHint):
                what.setWindowFlag(flag, True)
            what.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)          # so that round corners are see-through
        return super().polish(what)

    def styleHint(self, hint, option=None, widget=None, returnData=None) -> int:
        if hint == QStyle.StyleHint.SH_ComboBox_Popup:
            return 0                        # a list below the box, not a menu on top of it
        return super().styleHint(hint, option, widget, returnData)


def arguments(argv: list[str]) -> list[str]:
    """Arguments for ``QApplication``. FreeType smooths letters in plain grey; the Windows default (ClearType) gives them
    red and blue edges, which show on black. An argument, not an environment variable: programs Pronto opens would inherit that.
    """
    if sys.platform != "win32" or "-platform" in argv or os.environ.get("QT_QPA_PLATFORM"):
        return argv
    return [*argv, "-platform", "windows:fontengine=freetype"]


def install(app: QApplication | None = None) -> None:
    """Set the font and the base style of the whole app. Later calls do nothing."""
    global _style
    app = app or QApplication.instance()
    if app is None or app.property("look"):
        return
    app.setProperty("look", True)
    font = QFont(first_font(TEXT_FONTS))
    font.setPointSizeF(10.5)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)      # letters keep their real shape and spacing
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    app.setFont(font)
    _style = _Style()
    app.setStyle(_style)
    colours(app, "#000000", "#0F0F0F", "#F5F5F5")


def colours(app: QApplication, window: str, card: str, text: str) -> None:
    """Colours for whatever no style sheet covers, such as message boxes. Without this they come from Windows."""
    p, role = QPalette(), QPalette.ColorRole
    for r, c in ((role.Window, window), (role.Base, card), (role.AlternateBase, card), (role.Button, card), (role.ToolTipBase, card),
                 (role.WindowText, text), (role.Text, text), (role.ButtonText, text), (role.ToolTipText, text), (role.BrightText, text),
                 (role.Highlight, "#0A84FF"), (role.HighlightedText, "#FFFFFF"), (role.Link, "#459FFE"), (role.PlaceholderText, "#8E8E93")):
        p.setColor(r, QColor(c))
    for r in (role.WindowText, role.Text, role.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, r, QColor("#6E6E73"))
    app.setPalette(p)
