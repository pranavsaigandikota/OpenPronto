"""What every window shares: one font, one style sheet, buttons that fade under the pointer and lists that glide.

The rules, so that a new page fits without thinking about it:

- Four text sizes: ``TITLE`` for the name of a page, ``HEAD`` for a heading, ``BODY`` for everything one reads, ``SMALL`` for notes.
- Two corners: ``CORNER`` for what one clicks or types in, ``CARD`` for the surfaces around that. Round things are fully round.
- One line colour (``@LINE@``) and one accent (``@ACCENT@``) for focus, switches, ticks and links. Red, yellow and green only say something.
- Distances are 4, 8, 12, 16, 24 or 32. A control is ``CONTROL`` high, a small one ``SMALL_CONTROL``.
- Name a widget (``title``, ``caption``, ``card``, ``primary``, ...) and ``SHEET`` styles it. For a style of its own, ``css`` fills in the marks.

Movement is in motion.py. Qt's style sheets can't animate, so the fade is drawn on top of a button while the pointer is on it. ``install`` runs once per
app; the style it sets gets to see every widget and attaches the helpers where they belong.
"""
from __future__ import annotations

import html
import os
import re
import sys

from PyQt6.QtCore import QAbstractAnimation, QEasingCurve, QEvent, QObject, QRectF, Qt, QVariantAnimation
from PyQt6.QtGui import QColor, QFont, QFontDatabase, QPainter, QPalette, QPen
from PyQt6.QtWidgets import (
    QAbstractButton, QApplication, QCheckBox, QComboBox, QDialog, QFrame, QMenu, QProxyStyle, QRadioButton, QScrollArea,
    QStyledItemDelegate, QTextBrowser, QWidget,
)

from openpronto.ui import motion
from openpronto.config import ASSETS_DIR
from openpronto.system.platform_utils import MAC, WINDOWS

TEXT_FONTS = ("Segoe UI Variable Text", "Segoe UI")
DISPLAY_FONTS = ("Segoe UI Variable Display", "Segoe UI")
ICON_FONTS = ("Segoe Fluent Icons", "Segoe MDL2 Assets")
CODE_FONTS = "'Cascadia Code','Consolas'"
if not WINDOWS:
    TEXT_FONTS = DISPLAY_FONTS = (".AppleSystemUIFont",) if MAC else ("Noto Sans", "DejaVu Sans")
    ICON_FONTS = ("Pronto Icons",)              # assets/ui/pronto-icons.ttf, drawn for Pronto with the same places as Windows' icons
    CODE_FONTS = "'SF Mono','Menlo','DejaVu Sans Mono'"
TITLE, HEAD, BODY, SMALL = 22, 13, 10.5, 9       # pt
CORNER, CARD = 8, 14
CONTROL, SMALL_CONTROL = 34, 28
ACCENT = "#0A84FF"
FADE_MS = 130
GLIDE_MS = 180
HOVER, PRESSED = 0.09, 0.17         # how strongly the button lights up
_RADIUS = {"suggestion": CARD, "swatch": 12, "pill": 99, "talk": 99, "endCall": 99}
_ROWS = ("navRow", "suggestion", "option")      # frames that act as buttons
_style: _Style | None = None        # Qt doesn't keep it alive for Python


def plain(text: object) -> str:
    """For tooltips and message boxes, which take a text with tags in it for HTML and open the pictures it names, also on other computers."""
    text = str(text)
    return f"<span style='white-space:pre-wrap'>{html.escape(text)}</span>" if Qt.mightBeRichText(text) else text


def _still() -> bool:
    return motion.still()


def first_font(names: tuple[str, ...]) -> str:
    have = set(QFontDatabase.families())
    return next((f for f in names if f in have), names[-1])


def asset(name: str) -> str:
    """A path for ``url(...)`` in a style sheet."""
    return (ASSETS_DIR / "ui" / name).as_posix()


# @INK@ is the colour of the text as three numbers, so that lines and quiet surfaces fit a dark and a light look alike.
# Buttons have no :hover here, because _Hover fades them, and no :focus, because _Ring shows it to people who use the keyboard.
SHEET = """
QWidget#app { background: @APP@; color: @TEXT@; font-family: '@FONT@'; font-size: @BODY@pt; }
QWidget#sidebar { background: @SIDEBAR@; border-right: 1px solid @LINE@; }
QWidget#main { background: @APP@; }
QScrollArea#inspector { background: @APP@; border-left: 1px solid @LINE@; }
QFrame#studyList { background: transparent; border-right: 1px solid @LINE@; }
QWidget#topbar { background: transparent; }
QWidget#windowControls { background: @FIELD@; border: 1px solid @LINE@; border-radius: 8px; }
QWidget#windowControls QPushButton { background: transparent; border-radius: 6px; padding: 2px 8px; }

QLabel, QCheckBox, QRadioButton { background: transparent; color: @TEXT@; }
QLabel#largeTitle, QLabel#hero { font-family: '@DISPLAY@'; font-size: @TITLE@pt; font-weight: 600; }
QLabel#h2, QLabel#brand, QLabel#question { font-family: '@DISPLAY@'; font-size: @HEAD@pt; font-weight: 600; }
QLabel#title, QLabel#speaker, QLabel#groupLabel { font-size: @BODY@pt; font-weight: 600; }
QLabel#heroSub, QLabel#muted { font-size: @BODY@pt; color: @MUTED@; }
QLabel#caption, QLabel#kbd { font-size: @SMALL@pt; color: @MUTED@; }
QLabel#section { font-size: @SMALL@pt; font-weight: 600; color: @MUTED@; }
QLabel#warning { font-size: @SMALL@pt; color: @WARN@; }
QLabel#note { font-size: @SMALL@pt; background: @SOFT@; border-radius: 8px; padding: 8px 12px; }
QLabel#glyph { font-family: '@ICON@'; font-size: 12pt; color: @MUTED@; }
QLabel#smallGlyph { font-family: '@ICON@'; font-size: @SMALL@pt; color: @MUTED@; }

QFrame#userBubble { border-radius: 14px; }
QFrame#botBubble { background: transparent; border: none; }
QFrame#card, QFrame#suggestion { background: @CARD@; border: 1px solid @LINE@; border-radius: 14px; }
QFrame#checkCard { background: transparent; border: none; border-top: 1px solid @LINE@; }
QFrame#option { background: @SOFT@; border: 1px solid @LINE@; border-radius: 8px; }
QFrame#sep { background: @LINE@; border: none; }
QFrame#composer { background: @FIELD@; border: 1px solid @LINE@; border-radius: 26px; }
QFrame#voiceBar { background: @FIELD@; border: 1px solid @LINE@; border-radius: 14px; }
QFrame#palette { background: @FIELD@; border: 1px solid @LINE@; border-radius: 14px; }
QFrame#chip { background: @SOFT@; border: 1px solid @LINE@; border-radius: 15px; min-height: 28px; }
QFrame#navRow { background: transparent; border-radius: 8px; }

QCheckBox, QRadioButton { spacing: 10px; padding: 7px 4px; font-size: @BODY@pt; }
QCheckBox:disabled, QRadioButton:disabled { color: rgba(@INK@,0.4); }
QCheckBox::indicator, QRadioButton::indicator {
    width: 18px; height: 18px; border: 1px solid rgba(@INK@,0.45); border-radius: 6px; background: transparent;
}
QRadioButton::indicator { border-radius: 10px; }
QCheckBox::indicator:hover, QRadioButton::indicator:hover { border-color: rgba(@INK@,0.7); }
QCheckBox::indicator:checked { background: @ACCENT@; border-color: @ACCENT@; image: url(@CHECK@); }
QRadioButton::indicator:checked { background: #FFFFFF; border: 6px solid @ACCENT@; width: 8px; height: 8px; }

QPlainTextEdit, QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTimeEdit {
    background: @SOFT@; color: @TEXT@; border: 1px solid @LINE@; border-radius: 8px; padding: 6px 10px;
    selection-background-color: rgba(10,132,255,0.45); selection-color: @TEXT@;
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTimeEdit { min-height: 20px; }
QPlainTextEdit:hover, QLineEdit:hover, QComboBox:hover { border-color: rgba(@INK@,0.24); }
QPlainTextEdit:focus, QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QTimeEdit:focus { border-color: @ACCENT@; }
QPlainTextEdit:disabled, QLineEdit:disabled, QComboBox:disabled { color: rgba(@INK@,0.4); }
QPlainTextEdit#composerEdit { background: transparent; border: none; padding: 0; }
QLineEdit#paletteEdit { background: transparent; border: none; font-size: @HEAD@pt; padding: 6px 2px; }
QLineEdit#flatTitle {
    background: transparent; border: 1px solid transparent; font-family: '@DISPLAY@'; font-size: @HEAD@pt; font-weight: 600; padding: 3px 6px;
}
QLineEdit#flatTitle:hover { border-color: @LINE@; }
QLineEdit#flatTitle:focus { border-color: @ACCENT@; }
QComboBox { combobox-popup: 0; }          /* a list below the box, not a menu on top of it */
QComboBox::drop-down { border: none; width: 28px; }
QComboBox::down-arrow { image: url(@CHEVRON@); width: 12px; height: 12px; }
QComboBoxPrivateContainer { background: transparent; border: none; }
QComboBox QAbstractItemView {
    background: @FIELD@; color: @TEXT@; border: 1px solid @LINE@; border-radius: 14px; outline: none; padding: 6px;
    selection-background-color: rgba(@INK@,0.11); selection-color: @TEXT@;
}
QComboBox QAbstractItemView::item { min-height: 28px; padding: 2px 8px; border-radius: 8px; color: @TEXT@; }
QComboBox QAbstractItemView::item:hover, QComboBox QAbstractItemView::item:selected { background: rgba(@INK@,0.11); }

QPushButton {
    background: rgba(@INK@,0.09); color: @TEXT@; border: none; border-radius: 8px; padding: 7px 14px; font-weight: 500;
}
QPushButton:disabled { color: rgba(@INK@,0.4); background: @SOFT@; }
QPushButton#primary, QPushButton[accent="true"] { background: @TEXT@; color: @APP@; font-weight: 600; }
QPushButton#primary:disabled, QPushButton[accent="true"]:disabled { background: rgba(@INK@,0.11); color: rgba(@INK@,0.4); }
QPushButton#destructive { background: transparent; color: @BAD@; }
QPushButton#endCall { background: rgba(255,69,58,0.18); color: @BAD@; border-radius: 17px; padding: 6px 16px; font-weight: 600; }
QPushButton#nav { background: transparent; text-align: left; padding: 5px 10px; color: @TEXT@; }
QPushButton#nav:checked { background: rgba(@INK@,0.11); }
QWidget#marked QPushButton#nav:checked { background: transparent; }
QPushButton#search { background: @SOFT@; border: 1px solid @LINE@; padding: 0; }
QPushButton#pill { padding: 0 12px; border-radius: 17px; border: 1px solid @LINE@; background: @SOFT@; }
QPushButton#pill:checked { background: rgba(10,132,255,0.26); border-color: @ACCENT@; }
QPushButton#icon {
    background: transparent; font-family: '@ICON@'; font-size: 11pt; color: @MUTED@; padding: 0;
}
QPushButton#icon:checked { background: rgba(@INK@,0.11); color: @TEXT@; }
QPushButton#swatch { border-radius: 12px; padding: 0; }

QListWidget { background: transparent; border: none; outline: none; }
QListWidget::item { padding: 9px 10px; border-radius: 8px; color: @TEXT@; margin: 0; }
QListWidget::item:hover { background: @SOFT@; }
QListWidget::item:selected { background: rgba(@INK@,0.11); color: @TEXT@; }
QTextBrowser { background: @CARD@; color: @TEXT@; border: 1px solid @LINE@; border-radius: 14px; padding: 12px; }
QDialog, QMessageBox, QInputDialog { background: @APP@; color: @TEXT@; }
QMessageBox QLabel#qt_msgbox_label { min-width: 360px; }
QMessageBox QLabel#qt_msgbox_informativelabel { color: @MUTED@; min-width: 360px; }
QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }
QScrollBar:vertical { width: 10px; background: transparent; margin: 2px; }
QScrollBar:horizontal { height: 10px; background: transparent; margin: 2px; }
QScrollBar::handle { background: rgba(@INK@,0.18); border-radius: 3px; }
QScrollBar::handle:vertical { min-height: 34px; }
QScrollBar::handle:horizontal { min-width: 34px; }
QScrollBar::handle:hover { background: rgba(@INK@,0.34); }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }
QProgressBar { background: rgba(@INK@,0.09); border: none; border-radius: 4px; text-align: center; color: @TEXT@; }
QProgressBar::chunk { background: @ACCENT@; border-radius: 4px; }
QToolTip { background: @FIELD@; color: @TEXT@; border: 1px solid @LINE@; border-radius: 8px; padding: 6px 10px; font-size: @SMALL@pt; }
QMenu { background: @FIELD@; color: @TEXT@; border: 1px solid @LINE@; border-radius: 14px; padding: 6px; font-size: @BODY@pt; }
QMenu::item { padding: 7px 20px 7px 12px; border-radius: 8px; }
QMenu::item:selected { background: rgba(@INK@,0.11); }
QMenu::item:disabled { color: rgba(@INK@,0.4); }
QMenu::separator { height: 1px; background: @LINE@; margin: 6px; }
"""

# What the marks stand for now. ``dress`` fills it in for the chosen look.
MARKS: dict[str, str] = {"FONT": TEXT_FONTS[-1], "DISPLAY": DISPLAY_FONTS[-1], "ICON": ICON_FONTS[-1]}


def _light(c: QColor) -> float:
    part = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in (c.redF(), c.greenF(), c.blueF())]
    return 0.2126 * part[0] + 0.7152 * part[1] + 0.0722 * part[2]


def contrast(a: QColor | str, b: QColor | str) -> float:
    one, two = sorted((_light(QColor(a)), _light(QColor(b))), reverse=True)
    return (one + 0.05) / (two + 0.05)


def readable(colour: str, on: str = "") -> str:
    """The same colour, moved towards black or white until it can be read on the window (or on ``on``)."""
    on = on or MARKS["APP"]
    c, end = QColor(colour), QColor("#000000" if QColor(on).lightness() > 128 else "#FFFFFF")
    for k in range(20):
        t = k / 20
        mixed = QColor(*(round(a + (b - a) * t) for a, b in zip(c.getRgb()[:3], end.getRgb()[:3])))
        if contrast(mixed, on) >= 4.6:
            return mixed.name()
    return end.name()


def css(text: str) -> str:
    """Fill in the @MARKS@ with the colours, fonts and sizes of the chosen look."""
    return re.sub(r"@([A-Z]+)@", lambda m: MARKS[m[1]], text)


def dress(window: str, side: str, card: str, field: str, text: str, quiet: str) -> None:
    """Take over the colours of a look."""
    ink = ",".join(map(str, QColor(text).getRgb()[:3]))
    light = QColor(window).lightness() > 128
    MARKS.update(APP=window, SIDEBAR=side, CARD=card, FIELD=field, TEXT=text, MUTED=quiet, INK=ink, LINE=f"rgba({ink},0.12)", SOFT=f"rgba({ink},0.05)",
                 ACCENT=ACCENT, CODE="#F0F0EE" if light else field, TITLE=str(TITLE), HEAD=str(HEAD), BODY=str(BODY), SMALL=str(SMALL),
                 CHECK=asset("check.svg"), CHEVRON=asset("chevron.svg"))
    for mark, colour in (("LINK", "#459FFE"), ("GOOD", "#30D158"), ("WARN", "#FFD60A"), ("BAD", "#FF453A")):
        MARKS[mark] = readable(colour, min((window, side, card, field), key=lambda ground: contrast(text, ground)))
    if QApplication.instance() is not None:
        colours(QApplication.instance(), window, card, text)


BLACK = ("#000000", "#000000", "#0C0C0C", "#141414", "#F5F5F5", "#A1A1A6")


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
    size = float(own.group(1)) if own else 99 if getattr(w, "round", False) is True else _RADIUS.get(w.objectName(), CORNER)
    return min(size, w.height() / 2, w.width() / 2)


def _is_light(w: QWidget) -> bool:
    """A light button gets darker under the pointer, and a dark one lighter."""
    light = QColor(MARKS["APP"]).lightness() > 128 and not w.window().property("dark")
    if fill := getattr(w, "fill_now", None):
        return fill().lightness() > 128
    if w.objectName() == "primary" or w.property("accent"):
        return not light                # it has the colours of the window the other way round
    return light or bool(re.search(r"background:\s*#F5F5F5", w.styleSheet(), re.I))


class _Ring(QWidget):
    """The line around what the keyboard is on. A click with the mouse doesn't show it."""

    KEYS = (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason, Qt.FocusReason.ShortcutFocusReason)

    def __init__(self, button: QWidget) -> None:
        super().__init__(button)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(button.rect())
        self.raise_()
        self.show()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(ACCENT), 2))
        radius = max(0.0, _radius(self.parentWidget()) - 1)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), radius, radius)
        p.end()


class _Hover(QObject):
    """Fades a button in and out, and shows where the keyboard is."""

    def eventFilter(self, w: QObject | None, e: QEvent | None) -> bool:
        kind = e.type()
        if kind in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            ring = w.findChild(_Ring, options=Qt.FindChildOption.FindDirectChildrenOnly)
            if ring is not None:
                ring.setParent(None)
                ring.deleteLater()
            if kind == QEvent.Type.FocusIn and e.reason() in _Ring.KEYS:
                _Ring(w)
            return False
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
        if isinstance(what, QAbstractButton) and not isinstance(what, (QCheckBox, QRadioButton)) or isinstance(what, QFrame) and what.objectName() in _ROWS:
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
            motion.fade_window(what)
        elif isinstance(what, QDialog):
            motion.fade_window(what)
            lay = what.layout()
            if lay is not None and 0 < lay.contentsMargins().left() < 16:           # the default of the base style is tight
                lay.setContentsMargins(24, 20, 24, 20)
        return super().polish(what)


def arguments(argv: list[str]) -> list[str]:
    """Arguments for ``QApplication``. FreeType smooths letters in plain grey; the Windows default (ClearType) gives them
    red and blue edges, which show on black. An argument, not an environment variable: programs Pronto opens would inherit that.
    """
    if MAC:
        os.environ.setdefault("QT_FONT_DPI", "96")          # a Mac counts 72 points to the inch, which would make every text a quarter smaller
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
    if not WINDOWS:
        QFontDatabase.addApplicationFont(str(ASSETS_DIR / "ui" / "pronto-icons.ttf"))
    font = QFont(first_font(TEXT_FONTS))
    font.setPointSizeF(BODY)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)      # letters keep their real shape and spacing
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    app.setFont(font)
    _style = _Style()
    app.setStyle(_style)
    MARKS.update(FONT=first_font(TEXT_FONTS), DISPLAY=first_font(DISPLAY_FONTS), ICON=first_font(ICON_FONTS))
    colours(app, MARKS["APP"], MARKS["CARD"], MARKS["TEXT"])


def colours(app: QApplication, window: str, card: str, text: str) -> None:
    """Colours for whatever no style sheet covers, such as message boxes. Without this they come from Windows."""
    p, role = QPalette(), QPalette.ColorRole
    for r, c in ((role.Window, window), (role.Base, card), (role.AlternateBase, card), (role.Button, card), (role.ToolTipBase, card),
                 (role.WindowText, text), (role.Text, text), (role.ButtonText, text), (role.ToolTipText, text), (role.BrightText, text),
                 (role.Highlight, ACCENT), (role.HighlightedText, "#FFFFFF"), (role.Link, MARKS["LINK"]), (role.PlaceholderText, MARKS["MUTED"])):
        p.setColor(r, QColor(c))
    for r in (role.WindowText, role.Text, role.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, r, QColor("#6E6E73"))
    app.setPalette(p)


dress(*BLACK)         # last, because it also colours an app that is already running
