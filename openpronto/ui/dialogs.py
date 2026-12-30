"""The app's own dialogs: a rounded card with a creature on it, over a dimmed window.

``Sheet`` is the frame, and anything can be put in its layout. ``Box`` asks or tells something and has the few methods of
``QMessageBox`` that the app uses. ``Ask`` asks for a line, a text or one of several things, like ``QInputDialog``.
"""
from __future__ import annotations

from PyQt6.QtCore import QEvent, QPoint, QRectF, Qt
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PyQt6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from openpronto.ui import look, motion
from openpronto.ui.mascot import PRONTO_ID, PRONTO_LOOK, Mascot

SHADOW = 28         # px around the card
HEAD = 64           # px at the top of the card for the creature and the title
RADIUS = 18
PRONTO = (PRONTO_ID, PRONTO_LOOK)


class _Dim(QWidget):
    """Darkens the window behind a dialog."""

    def __init__(self, on: QWidget) -> None:
        super().__init__(on)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.depth = 0.0
        self.setGeometry(on.rect())
        on.installEventFilter(self)
        self.raise_()
        self.show()
        motion.play(self, "dim", 0.0, 1.0, self._to, ms=motion.SLOW)

    def _to(self, value: float) -> None:
        self.depth = value
        self.update()

    def eventFilter(self, on, e) -> bool:
        if e.type() == QEvent.Type.Resize:
            self.setGeometry(on.rect())
        return False

    def end(self) -> None:
        motion.play(self, "dim", self.depth, 0.0, self._to, self.deleteLater, ms=motion.FAST)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, int(150 * self.depth)))
        p.end()


class Sheet(QDialog):
    """A dialog without the Windows frame. Its title is the window title, and it can be moved by its upper edge."""

    def __init__(self, parent: QWidget | None = None, who: tuple[str, str] | None = None) -> None:
        super().__init__(parent, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog | Qt.WindowType.NoDropShadowWindowHint)
        self.setObjectName("sheet")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setContentsMargins(SHADOW, SHADOW + HEAD, SHADOW, SHADOW)
        window = parent.window() if parent is not None else None
        self.who = who or getattr(window, "pronto_look", lambda: PRONTO)()
        self._dim: _Dim | None = None
        self._placed = False
        self.creature = Mascot(*self.who, 36, self)
        self.heading = QLabel(self)
        self.heading.setObjectName("h2")
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        self.closer = QPushButton("\ue711", self)
        self.closer.setObjectName("icon")
        self.closer.setFixedSize(30, 30)
        self.closer.setAutoDefault(False)
        self.closer.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.closer.setAccessibleName("Close")
        self.closer.setCursor(Qt.CursorShape.PointingHandCursor)
        self.closer.clicked.connect(self.reject)
        self.windowTitleChanged.connect(lambda _t: self._place())

    # sizes are given for the card, without its shadow
    def setMinimumWidth(self, w: int) -> None:
        super().setMinimumWidth(w + 2 * SHADOW)

    def setMinimumSize(self, w: int, h: int) -> None:
        super().setMinimumSize(w + 2 * SHADOW, h + 2 * SHADOW + HEAD)

    def resize(self, w: int, h: int) -> None:
        super().resize(w + 2 * SHADOW, h + 2 * SHADOW + HEAD)

    def _place(self) -> None:
        left, right = SHADOW + 22, self.width() - SHADOW - 16
        self.creature.move(left, SHADOW + 16)
        self.closer.move(right - 30, SHADOW + 18)
        room = right - 38 - (left + 48)
        self.heading.setText(self.heading.fontMetrics().elidedText(self.windowTitle(), Qt.TextElideMode.ElideRight, max(40, room)))
        self.heading.setGeometry(left + 48, SHADOW + 16, max(40, room), 36)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._place()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._place()
        if self._placed:
            return
        self._placed = True
        lay, window = self.layout(), self.parentWidget().window() if self.parentWidget() is not None else None
        if lay is not None:
            lay.setContentsMargins(24, 4, 24, 22)
        self.adjustSize() if not self.testAttribute(Qt.WidgetAttribute.WA_Resized) else None
        if window is None or not window.isVisible():
            return
        self._dim = _Dim(window)
        middle = window.mapToGlobal(window.rect().center())
        room = window.screen().availableGeometry()
        end = QPoint(max(room.left() - SHADOW, min(middle.x() - self.width() // 2, room.right() - self.width() + SHADOW)),
                     max(room.top() - SHADOW, min(middle.y() - self.height() // 2, room.bottom() - self.height() + SHADOW)))
        self.move(end)
        motion.play(self, "rise", 14.0, 0.0, lambda v: self.move(end.x(), end.y() + round(v)), ms=motion.SLOW)

    def hideEvent(self, e) -> None:
        super().hideEvent(e)
        if self._dim is not None:
            self._dim.end()
            self._dim = None

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and e.position().y() < SHADOW + HEAD and self.windowHandle() is not None:
            motion.halt(self, "rise")
            self.windowHandle().startSystemMove()
        super().mousePressEvent(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        card = QRectF(self.rect()).adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(SHADOW, 0, -2):          # soft, and a little lower than the card
            p.setBrush(QColor(0, 0, 0, 9))
            p.drawRoundedRect(card.adjusted(-i, -i + 6, i, min(i + 6, SHADOW)), RADIUS + i, RADIUS + i)
        shape = QPainterPath()
        shape.addRoundedRect(card, RADIUS, RADIUS)
        ground = QLinearGradient(card.topLeft(), card.bottomLeft())
        ground.setColorAt(0.0, QColor(look.MARKS["FIELD"]))
        ground.setColorAt(1.0, QColor(look.MARKS["CARD"]))
        p.fillPath(shape, ground)
        tint, away = QColor(self.who[1]), QColor(self.who[1])       # a breath of the creature's own colour
        tint.setAlpha(34)
        away.setAlpha(0)
        light = QRadialGradient(card.topLeft() + QPoint(40, 0).toPointF(), max(260.0, card.width() * 0.6))
        light.setColorAt(0.0, tint)
        light.setColorAt(1.0, away)
        p.fillPath(shape, light)
        ink = QColor(look.MARKS["TEXT"])
        edge = QLinearGradient(card.topLeft(), card.bottomLeft())
        for at, strength in ((0.0, 56), (0.5, 26), (1.0, 20)):
            ink.setAlpha(strength)
            edge.setColorAt(at, QColor(ink))
        p.setPen(QPen(edge, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(card.adjusted(0.5, 0.5, -0.5, -0.5), RADIUS, RADIUS)
        p.end()


class Box(Sheet):
    """Tells something or asks a question. Closing it is never a yes."""

    StandardButton = QMessageBox.StandardButton
    ButtonRole = QMessageBox.ButtonRole
    WIDTH = 460

    def __init__(self, parent: QWidget | None = None, who: tuple[str, str] | None = None) -> None:
        super().__init__(parent, who)
        self._buttons: list[tuple[QPushButton, QMessageBox.ButtonRole, QMessageBox.StandardButton | None]] = []
        self._clicked: QPushButton | None = None
        self._default: QPushButton | None = None
        self._said, self._all = "", ""
        lay = QVBoxLayout(self)
        lay.setSpacing(12)
        lay.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)      # always as big as what is in it; adjustSize stops at two thirds of the screen
        self._text = self._label()
        self._scroll = QScrollArea()                # a long text scrolls and never pushes the buttons off the screen
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setWidget(self._text)
        self._code = self._plain()
        self._more = self._label("muted")
        self._details = self._plain()
        for w in (self._scroll, self._code, self._more, self._details):
            lay.addWidget(w)
        self._row = QHBoxLayout()
        self._row.setSpacing(8)
        self._row.setContentsMargins(0, 8, 0, 0)
        self._toggle = QPushButton("Show details")
        self._toggle.setAutoDefault(False)
        self._toggle.clicked.connect(self._show_details)
        self._row.addWidget(self._toggle)
        self._row.addStretch(1)
        lay.addLayout(self._row)
        for w in (self._code, self._more, self._details, self._toggle):
            w.hide()

    @staticmethod
    def _label(name: str = "") -> QLabel:
        one = QLabel()
        one.setObjectName(name)
        one.setWordWrap(True)
        one.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        one.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        return one

    @staticmethod
    def _plain() -> QPlainTextEdit:
        one = QPlainTextEdit()
        one.setReadOnly(True)
        one.setTabChangesFocus(True)
        one.setStyleSheet("font-family: 'Cascadia Mono', 'Consolas', monospace;")
        return one

    # ---------------------------------------------------------------- what it says
    def setTextFormat(self, kind: Qt.TextFormat) -> None:
        self._text.setTextFormat(kind)

    def setText(self, text: str) -> None:
        self._said = text
        self._text.setText(text)

    def setCode(self, text: str) -> None:
        """What exactly will be done, letter for letter."""
        self._all = text
        self._code.setPlainText(text)
        self._code.show()

    def text(self) -> str:
        return f"{self._said}\n\n{self._all}" if self._all else self._said

    def setInformativeText(self, text: str) -> None:
        self._more.setText(text)
        self._more.setVisible(bool(text))

    def setDetailedText(self, text: str) -> None:
        self._details.setPlainText(text)
        self._toggle.setVisible(bool(text))

    def _show_details(self) -> None:
        show = self._details.isHidden()
        self._details.setVisible(show)
        self._code.setVisible(bool(self._all) and not show)
        self._toggle.setText("Hide details" if show else "Show details")
        self._fit()

    # ---------------------------------------------------------------- the buttons
    def addButton(self, what: str | QMessageBox.StandardButton, role: QMessageBox.ButtonRole | None = None) -> QPushButton:
        kind = None if isinstance(what, str) else what
        text = what if isinstance(what, str) else what.name
        if role is None:
            role = self.ButtonRole.RejectRole if kind in (self.StandardButton.Cancel, self.StandardButton.No) else self.ButtonRole.AcceptRole
        b = QPushButton(text)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(lambda _c=False: self._press(b))
        self._buttons.append((b, role, kind))
        return b

    def setStandardButtons(self, wanted: QMessageBox.StandardButton) -> None:
        for one in (self.StandardButton.Ok, self.StandardButton.Yes, self.StandardButton.No, self.StandardButton.Cancel):
            if wanted & one:
                self.addButton(one)

    def button(self, kind: QMessageBox.StandardButton) -> QPushButton | None:
        return next((b for b, _r, k in self._buttons if k == kind), None)

    def buttons(self) -> list[QPushButton]:
        return [b for b, _r, _k in self._buttons]

    def setDefaultButton(self, button: QPushButton | QMessageBox.StandardButton) -> None:
        self._default = button if isinstance(button, QPushButton) else self.button(button)

    def defaultButton(self) -> QPushButton | None:
        return self._default

    def clickedButton(self) -> QPushButton | None:
        return self._clicked

    def _press(self, b: QPushButton) -> None:
        self._clicked = b
        role = next(r for one, r, _k in self._buttons if one is b)
        self.reject() if role == self.ButtonRole.RejectRole else self.accept()

    # ---------------------------------------------------------------- how it looks
    def _fit(self) -> None:
        shown = [b for b in (self._toggle, *self.buttons()) if b is not self._toggle or not b.isHidden()]
        inner = max(self.WIDTH, sum(max(b.minimumWidth(), b.sizeHint().width()) + 8 for b in shown))
        tall = self.screen().availableGeometry().height()
        self._scroll.setFixedSize(inner, min(self._text.heightForWidth(inner) + 2, int(tall * 0.4)))
        self._more.setFixedSize(inner, self._more.heightForWidth(inner) + 2)
        for one, most in ((self._code, 0.3), (self._details, 0.4)):
            one.ensurePolished()
            wide = one.fontMetrics().horizontalAdvance
            lines = max(1, sum(1 + wide(line) // max(1, inner - 40) for line in one.toPlainText().splitlines()))
            one.setFixedSize(inner, min(lines * one.fontMetrics().lineSpacing() + 38, int(tall * most)))

    def showEvent(self, e) -> None:
        if not self._placed:
            if not self._buttons:
                self.addButton(self.StandardButton.Ok)
            no = self.ButtonRole.RejectRole
            yes = [b for b, r, _k in self._buttons if r != no]
            for b in [*(b for b, r, _k in self._buttons if r == no), *reversed(yes)]:       # the main one is on the right
                self._row.addWidget(b)
            main = yes[0] if yes else None
            if main is not None and not main.objectName():
                main.setProperty("accent", True)
            first = self._default or main or self._buttons[0][0]
            self._default = first
            first.setDefault(True)
            self.ensurePolished()
            for b in self.buttons():
                b.ensurePolished()
                b.setMinimumWidth(max(84, b.sizeHint().width()))
            self._row.invalidate()
            self._fit()
            super().showEvent(e)
            first.setFocus()
        else:
            super().showEvent(e)

    # ---------------------------------------------------------------- in one call
    @classmethod
    def _tell(cls, parent: QWidget | None, title: str, text: str) -> QMessageBox.StandardButton:
        box = cls(parent)
        box.setWindowTitle(title)
        box.setText(text)
        box.addButton(cls.StandardButton.Ok)
        box.exec()
        return cls.StandardButton.Ok

    @classmethod
    def information(cls, parent: QWidget | None, title: str, text: str) -> QMessageBox.StandardButton:
        return cls._tell(parent, title, text)

    @classmethod
    def warning(cls, parent: QWidget | None, title: str, text: str) -> QMessageBox.StandardButton:
        return cls._tell(parent, title, text)

    @classmethod
    def question(cls, parent: QWidget | None, title: str, text: str, yes: str = "Continue", no: str = "Cancel", gone: bool = False,
                 careful: bool = False, who: tuple[str, str] | None = None) -> bool:
        """``yes`` says what happens. ``gone`` is for what can't be brought back: a red button, and Enter means no. So it does with ``careful``."""
        box = cls(parent, who)
        box.setWindowTitle(title)
        box.setText(text)
        go = box.addButton(yes, cls.ButtonRole.AcceptRole)
        stay = box.addButton(no, cls.ButtonRole.RejectRole)
        if gone:
            go.setObjectName("danger")
        if gone or careful:
            box.setDefaultButton(stay)
        box.exec()
        return box.clickedButton() is go


class Ask(Box):
    """Asks for something. Each call returns what was given and whether it was confirmed."""

    @classmethod
    def _run(cls, parent: QWidget | None, title: str, text: str, field: QWidget) -> bool:
        box = cls(parent)
        box.setWindowTitle(title)
        box.setText(text)
        field.setAccessibleName(text)
        field.setFixedWidth(cls.WIDTH)
        box.layout().insertWidget(1, field)
        ok = box.addButton("OK", cls.ButtonRole.AcceptRole)
        box.addButton("Cancel", cls.ButtonRole.RejectRole)
        box.setFocusProxy(field)
        box.first = field
        box.exec()
        return box.clickedButton() is ok

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self.first.setFocus()

    @classmethod
    def getText(cls, parent: QWidget | None, title: str, what: str, echo: QLineEdit.EchoMode = QLineEdit.EchoMode.Normal, text: str = "") -> tuple[str, bool]:
        line = QLineEdit(text)
        line.setEchoMode(echo)
        line.selectAll()
        ok = cls._run(parent, title, what, line)
        return line.text(), ok

    @classmethod
    def getMultiLineText(cls, parent: QWidget | None, title: str, what: str, text: str = "") -> tuple[str, bool]:
        field = QPlainTextEdit(text)
        field.setFixedHeight(200)
        ok = cls._run(parent, title, what, field)
        return field.toPlainText(), ok

    @classmethod
    def getItem(cls, parent: QWidget | None, title: str, what: str, items: list[str], current: int = 0, _editable: bool = False) -> tuple[str, bool]:
        pick = QComboBox()
        pick.addItems(items)
        pick.setCurrentIndex(current)
        ok = cls._run(parent, title, what, pick)
        return pick.currentText(), ok
