"""Quiet movement for the windows: short fades, a selection that slides, text that scrolls into view.

Three rules hold for everything here. The end state is right from the first moment and only the way there is drawn, so a click
or a key never waits. Nothing moves when Windows' "Animation effects" or the app's own setting is off, or when nobody can see it.
And every timer belongs to the widget it moves, so it ends with it.

Fades are painted, because a QGraphicsOpacityEffect draws the whole widget twice for each step and breaks some children.
"""
from __future__ import annotations

import ctypes
import math
import sys
import time

from PyQt6.QtCore import QAbstractAnimation, QEasingCurve, QEvent, QObject, QPointF, QRect, QRectF, Qt, QTimer, QVariantAnimation
from PyQt6.QtGui import QColor, QPainter, QPalette
from PyQt6.QtWidgets import QAbstractScrollArea, QApplication, QLabel, QWidget

FAST, BASE, SLOW = 120, 160, 200        # ms
NEAR = 40                               # px from the end that count as "at the end" when scrolling down
RISE = 6                                # px a new page moves up


def still() -> bool:
    """Whether nothing should move: the user's setting in the app or in Windows."""
    from openpronto.core import settings

    if not getattr(settings, "animations", True):
        return True
    if sys.platform != "win32":
        return False
    on = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)      # SPI_GETCLIENTAREAANIMATION
    return not on.value


def seen(w: QWidget) -> bool:
    return w.isVisible() and not w.window().isMinimized()


def halt(owner: QWidget, name: str) -> None:
    """Stop a movement where it is."""
    old = owner.findChild(QVariantAnimation, name, Qt.FindChildOption.FindDirectChildrenOnly)
    if old is not None:
        old.stop()
        old.setObjectName("")
        old.deleteLater()


def play(owner: QWidget, name: str, start, end, step, done=None, ms: int = BASE) -> None:
    """Call ``step`` with values from ``start`` to ``end``. A second call with the same name replaces the first one."""
    halt(owner, name)

    def finish() -> None:
        step(end)
        if done is not None:
            done()

    if still() or not seen(owner):
        finish()
        return
    run = QVariantAnimation(owner)
    run.setObjectName(name)
    run.setDuration(ms)
    run.setEasingCurve(QEasingCurve.Type.OutCubic)
    run.setStartValue(start)
    run.setEndValue(end)

    def tick(value) -> None:
        if run.state() != QAbstractAnimation.State.Running:
            return                      # setEndValue and stop() also report a value
        try:
            if seen(owner):
                step(value)
            else:
                run.setCurrentTime(ms)  # the window was hidden: go to the end
        except RuntimeError:            # something it moves was deleted
            run.stop()

    def over() -> None:
        run.setObjectName("")
        run.deleteLater()
        try:
            finish()
        except RuntimeError:
            pass

    run.valueChanged.connect(tick)
    run.finished.connect(over)
    run.start()


def running(owner: QWidget, name: str) -> bool:
    return owner.findChild(QVariantAnimation, name, Qt.FindChildOption.FindDirectChildrenOnly) is not None


# ---------------------------------------------------------------------------- appearing
class _Cover(QWidget):
    """Lies on a widget while it appears. Clicks go through, so what is below works at once.

    With a picture it is an opaque stand-in for a whole page, and the page itself is not painted for each step. Without one it is
    a layer in the colour of the window that gets thinner, which is cheap for something small.
    """

    def __init__(self, on: QWidget, picture=None) -> None:
        super().__init__(on)
        self.setObjectName("cover")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, picture is not None)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.picture, self.shown = picture, 0.0
        self.back = QApplication.palette().color(QPalette.ColorRole.Window)
        self.setGeometry(on.rect())
        on.installEventFilter(self)
        self.raise_()
        self.show()

    def eventFilter(self, on: QObject | None, e: QEvent | None) -> bool:
        if e.type() == QEvent.Type.Resize:
            if self.picture is not None:
                self.hide()             # the picture no longer fits
            else:
                self.setGeometry(on.rect())
        return False

    def step(self, value: float) -> None:
        self.shown = value
        self.update()

    def end(self) -> None:
        self.parentWidget().removeEventFilter(self)
        self.setObjectName("")
        self.hide()
        self.deleteLater()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        if self.picture is None:
            self.back.setAlphaF(max(0.0, min(1.0, 1.0 - self.shown)))
            p.fillRect(self.rect(), self.back)
        else:
            p.fillRect(self.rect(), self.back)
            p.setOpacity(self.shown)
            p.drawPixmap(QPointF(0, RISE * (1 - self.shown)), self.picture)
        p.end()


def _uncover(w: QWidget) -> None:
    old = w.findChild(_Cover, "cover", Qt.FindChildOption.FindDirectChildrenOnly)
    if old is not None:
        old.end()


def appear(w: QWidget, ms: int = BASE) -> None:
    """Fade in something small that is already in its place, such as a new message."""
    _uncover(w)
    if still() or not seen(w):
        return
    cover = _Cover(w)
    play(cover, "appear", 0.0, 1.0, cover.step, cover.end, ms)


def page(w: QWidget, ms: int = BASE) -> None:
    """Fade in a whole page, a few pixels upwards."""
    _uncover(w)
    if still() or not seen(w) or w.width() < 2:
        return
    for _ in range(2):                  # a new page is laid out first: it may get a scroll bar, and that moves everything
        QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest.value)
    cover = _Cover(w, w.grab())
    play(cover, "appear", 0.0, 1.0, cover.step, cover.end, ms)


def unfold(w: QWidget, on: bool, ms: int = BASE) -> None:
    """Open or close a section by its height."""
    w.setProperty("unfolded", on)
    if still() or w.parentWidget() is None or not seen(w.parentWidget()):
        halt(w, "unfold")
        w.setMaximumHeight(16777215)
        w.setVisible(on)
        return
    start = w.height() if w.isVisible() else 0
    if on:
        w.setMaximumHeight(max(1, start))
        w.show()
        if w.parentWidget().layout() is not None:
            w.parentWidget().layout().activate()        # now it has its width, and the height follows from that
    full = w.heightForWidth(w.width()) if w.hasHeightForWidth() else w.sizeHint().height()

    def done() -> None:
        w.setVisible(on)
        w.setMaximumHeight(16777215)

    play(w, "unfold", float(start), float(full if on else 0), lambda v: w.setMaximumHeight(max(1, round(v))), done, ms)


class _Opening(QObject):
    """Menus, lists and dialogs fade in as windows. They take clicks and keys from the first moment."""

    def eventFilter(self, w: QObject | None, e: QEvent | None) -> bool:
        if e.type() == QEvent.Type.Show and not e.spontaneous() and not still():
            w.setWindowOpacity(0.0)
            play(w, "opening", 0.0, 1.0, w.setWindowOpacity, ms=FAST)
        return False


def fade_window(w: QWidget) -> None:
    if w.findChild(_Opening, options=Qt.FindChildOption.FindDirectChildrenOnly) is None:
        w.installEventFilter(_Opening(w))


# ---------------------------------------------------------------------------- things that go on for a while
class Beat(QTimer):
    """A steady tick for a widget while there is something to show. Out of sight it rests, and it stops when animations are off."""

    REST = 500

    def __init__(self, w: QWidget, ms: int, tick) -> None:
        super().__init__(w)
        self.pace, self._w, self._do = ms, w, tick
        self.timeout.connect(self._tick)

    def start(self, *_a) -> None:
        if not self.isActive() and not still():
            super().start(self.pace)

    def _tick(self) -> None:
        if still():
            self.stop()
        elif seen(self._w) and not self._w.visibleRegion().isEmpty():
            if self.interval() != self.pace:
                self.setInterval(self.pace)
            self._do()
        elif self.interval() != self.REST:
            self.setInterval(self.REST)


class Thinking(QWidget):
    """Three dots that light up one after the other, slowly."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(40, 20)
        self.setAccessibleName("Thinking")
        self.beat = Beat(self, 40, self.update)

    def showEvent(self, e) -> None:
        self.beat.start()
        super().showEvent(e)

    def hideEvent(self, e) -> None:
        self.beat.stop()
        super().hideEvent(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        ink, now, moving = self.palette().color(QPalette.ColorRole.WindowText), time.monotonic(), self.beat.isActive()
        for i in range(3):
            ink.setAlphaF(0.55 + (0.35 * math.sin(now * 4.2 - i * 0.9) if moving else 0.0))
            p.setBrush(ink)
            p.drawEllipse(QRectF(1 + i * 11, 7, 6, 6))
        p.end()


# ---------------------------------------------------------------------------- selection and scrolling
class Marker(QWidget):
    """The soft field behind the selected row of a list. It slides to the next one."""

    def __init__(self, box: QWidget, radius: float = 8) -> None:
        super().__init__(box)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.radius, self.target = radius, None
        self.hide()

    def _place(self) -> QRect:
        return QRect(self.target.mapTo(self.parentWidget(), self.target.rect().topLeft()), self.target.size())

    def to(self, target: QWidget | None) -> None:
        if target is self.target and target is not None:
            return
        if self.target is not None:
            try:
                self.target.removeEventFilter(self)
            except RuntimeError:
                pass                    # that row was deleted
        self.target = target
        if target is None:
            self.hide()
            return
        target.installEventFilter(self)
        if self.parentWidget().layout() is not None:
            self.parentWidget().layout().activate()
        start = self.geometry() if self.isVisible() else self._place()
        self.setGeometry(start)
        self.lower()
        self.show()
        play(self, "slide", start, self._place(), self.setGeometry)

    def eventFilter(self, o: QObject | None, e: QEvent | None) -> bool:
        if o is self.target and e.type() in (QEvent.Type.Move, QEvent.Type.Resize):
            halt(self, "slide")
            self.setGeometry(self._place())
        return False

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ink = self.palette().color(QPalette.ColorRole.WindowText)
        ink.setAlphaF(0.11)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ink)
        p.drawRoundedRect(QRectF(self.rect()), self.radius, self.radius)
        p.end()


class Follow(QObject):
    """Keeps the end of a growing text in view, until the user scrolls up. Back at the end, it goes on."""

    def __init__(self, area: QAbstractScrollArea) -> None:
        super().__init__(area)
        self.area, self.bar = area, area.verticalScrollBar()
        self.on, self.smooth, self._own, self._last, self._size = True, False, False, 0, area.viewport().size()
        self.bar.rangeChanged.connect(self._grown)
        self.bar.valueChanged.connect(self._moved)

    def _set(self, value) -> None:
        self._own = True
        try:
            self.bar.setValue(round(value))
        finally:
            self._own = False

    def _moved(self, value: int) -> None:
        down, self._last = value > self._last, value
        if not self._own:
            end = self.bar.maximum()
            self.on = value >= end - 1 or down and value >= end - NEAR
            if not self.on:
                halt(self.area, "follow")

    def _grown(self, _low: int, _high: int) -> None:
        resized, self._size = self.area.viewport().size() != self._size, self.area.viewport().size()
        if self.on:
            self.to_end(self.smooth and not resized)

    def to_end(self, smooth: bool = False) -> None:
        self.on, end = True, self.bar.maximum()
        if not smooth:
            halt(self.area, "follow")
            self._set(end)
            return
        start = max(self.bar.value(), end - self.area.viewport().height())      # a long way is a jump, and only the rest is a movement
        play(self.area, "follow", float(start), float(end), self._set)


# ---------------------------------------------------------------------------- a short message
class Toast(QLabel):
    """A short message at the bottom of the window that goes away by itself."""

    def __init__(self, parent: QWidget, above: int = 96) -> None:
        super().__init__(parent)
        self.setObjectName("toast")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setWordWrap(True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.above, self.left, self.shown = above, 0, 0.0
        self.away = QTimer(self, singleShot=True)
        self.away.timeout.connect(self.leave)
        parent.installEventFilter(self)
        self.hide()

    def eventFilter(self, _o: QObject | None, e: QEvent | None) -> bool:
        if e.type() == QEvent.Type.Resize and self.isVisible():
            self.place()
        return False

    def place(self) -> None:
        box = self.parentWidget().rect().adjusted(self.left, 0, 0, 0)
        self.setMaximumWidth(max(200, min(560, box.width() - 48)))
        room = self.maximumWidth()
        wide = min(room, self.fontMetrics().boundingRect(QRect(0, 0, room - 36, 2000), int(Qt.TextFlag.TextWordWrap), self.text()).width() + 40)
        self.resize(wide, max(36, self.heightForWidth(wide)))
        self.move(box.center().x() - self.width() // 2, box.bottom() - self.above - self.height())

    def say(self, text: str, ms: int = 6000) -> None:
        self.setText(text)
        self.setAccessibleName(text)
        self.ensurePolished()
        self.place()
        self.raise_()
        self.show()
        play(self, "toast", self.shown, 1.0, self._step, ms=BASE)
        self.away.start(ms)

    def leave(self) -> None:
        play(self, "toast", self.shown, 0.0, self._step, self.hide, ms=BASE)

    def _step(self, value: float) -> None:
        self.shown = value
        self.update()

    def paintEvent(self, _e) -> None:
        pal, box = self.palette(), QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(self.shown)
        line = QColor(pal.color(QPalette.ColorRole.WindowText))
        line.setAlphaF(0.16)
        p.setPen(line)
        p.setBrush(pal.color(QPalette.ColorRole.ToolTipBase))
        p.drawRoundedRect(box, 8, 8)
        p.setPen(pal.color(QPalette.ColorRole.WindowText))
        p.drawText(self.rect().adjusted(16, 6, -16, -6), int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap), self.text())
        p.end()
