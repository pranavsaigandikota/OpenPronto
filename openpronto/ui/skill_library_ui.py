"""The Skills page: the library, the search on ClawHub, what a skill may do and says before it is added, and the skills this PC has."""
from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Callable

from PyQt6.QtCore import QRectF, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QPainter, QPen
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QPlainTextEdit, QProgressBar, QPushButton,
    QScrollArea, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from openpronto.ui.dialogs import Box
from openpronto.ui import look
from openpronto.ui import motion
from openpronto.tools import pc_tools
from openpronto.tools import skill_library as lib
from openpronto.tools import skills
from openpronto.tools import skills_online as hub
from openpronto.ui.workspace_ui import Switch, clear_layout, group_label, label, make_card

log = logging.getLogger("jarvis.workspace")
WIDE = 620          # from this width on, two cards fit next to each other
STYLE = """
QPlainTextEdit { padding: 10px 12px; }
QProgressBar { max-height: 6px; min-height: 6px; border-radius: 3px; }
QProgressBar::chunk { border-radius: 3px; }
"""


def button(text: str, act: Callable[[], Any], name: str = "", about: str = "") -> QPushButton:
    b = QPushButton(text)
    b.setObjectName(name)
    b.setAccessibleName(about or text)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFocusPolicy(Qt.FocusPolicy.TabFocus)           # so that the blue line shows for the keyboard and not after a click
    b.clicked.connect(lambda _checked=False: act())
    return b


def plain(text: str, name: str = "caption") -> QLabel:
    """Words from outside: shown as they are, never as rich text."""
    lbl = label("", name, wrap=True)
    lbl.setTextFormat(Qt.TextFormat.PlainText)
    lbl.setText(text)
    return lbl


class KeySwitch(Switch):
    """A switch that shows when the keyboard is on it."""

    def __init__(self, on: bool, about: str) -> None:
        super().__init__(on)
        self.setAccessibleName(about)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        if self.hasFocus():
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(QColor(look.css("@ACCENT@")), 2))
            p.drawRoundedRect(QRectF(1, 1, 40, 22), 11, 11)
            p.end()


class SkillsPage(QWidget):
    finished = pyqtSignal(object, object)       # what to call in the window's thread, and with what

    def __init__(self) -> None:
        super().__init__()
        self.setStyleSheet(STYLE)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)          # the page itself has the keyboard until Tab is pressed, so no button looks chosen
        self.finished.connect(lambda then, result: then(result))
        self.job = 0                            # a newer view makes older answers from the internet unimportant
        self.tab = "library"
        self.trouble = ""
        self.columns = 0
        self.stack = QStackedWidget()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.stack)
        self.list_view, body = self._scroll()
        self.detail_view, self.detail = self._scroll()
        self.stack.addWidget(self.list_view)
        self.stack.addWidget(self.detail_view)

        head = QHBoxLayout()
        head.addWidget(label("Skill library", "largeTitle"), 1)
        self.add_file = button("Add from a file", lambda: None)
        menu = QMenu(self.add_file)
        menu.addAction("File (.md or .zip)\u2026", self._choose_file)
        menu.addAction("Folder\u2026", self._choose_folder)
        self.add_file.setMenu(menu)
        self.add_file.setStyleSheet("QPushButton::menu-indicator { image: none; width: 0; }")
        head.addWidget(self.add_file, 0, Qt.AlignmentFlag.AlignVCenter)
        body.addLayout(head)
        body.addWidget(label("Small guides that teach Pronto a kind of task. Add the ones you need.", "muted", wrap=True))
        body.addSpacing(8)

        tabs = QHBoxLayout()
        tabs.setSpacing(4)
        self.tabs: dict[str, QPushButton] = {}
        for key, text in (("library", "Library"), ("online", "Online"), ("mine", "Your skills")):
            b = button(text, lambda k=key: self.show_tab(k), "nav")
            b.setCheckable(True)
            self.tabs[key] = b
            tabs.addWidget(b)
        tabs.addStretch(1)
        body.addLayout(tabs)
        self.filters = QWidget()
        row = QHBoxLayout(self.filters)
        row.setContentsMargins(0, 4, 0, 0)
        row.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search skills")
        self.search.setAccessibleName("Search skills")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _t: self._fill_cards())
        row.addWidget(self.search, 1)
        self.category = QComboBox()
        self.category.setAccessibleName("Category")
        self.category.addItems(["All categories", *lib.CATEGORIES])
        self.category.currentIndexChanged.connect(lambda _i: self._fill_cards())
        row.addWidget(self.category)
        body.addWidget(self.filters)
        body.addWidget(self._online_box())
        body.addSpacing(4)
        self.holder = QWidget()
        self.box = QVBoxLayout(self.holder)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(12)
        body.addWidget(self.holder)
        body.addStretch(1)

    def _scroll(self) -> tuple[QScrollArea, QVBoxLayout]:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        inner = QWidget()
        sides = QHBoxLayout(inner)
        sides.setContentsMargins(36, 28, 36, 28)
        column = QWidget()
        column.setMaximumWidth(860)
        column.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        sides.addStretch(1)
        sides.addWidget(column, 100)
        sides.addStretch(1)
        v = QVBoxLayout(column)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        area.setWidget(inner)
        return area, v

    # ------------------------------------------------------------------ work beside the window
    def _work(self, fn: Callable[[], Any], then: Callable[[Any], None]) -> None:
        """Run ``fn`` in a thread and give what it returns, or its LibraryError, to ``then``, unless the user has moved on."""
        self.job += 1
        job = self.job

        def run() -> None:
            try:
                result = fn()
            except lib.LibraryError as e:
                result = e
            except Exception as e:
                log.exception("skill library")
                result = lib.LibraryError(f"That did not work: {e}")
            try:
                self.finished.emit(lambda r: then(r) if job == self.job else None, result)
            except RuntimeError:
                pass                    # the window was closed meanwhile

        threading.Thread(target=run, daemon=True).start()

    # ------------------------------------------------------------------ the list
    def refresh(self) -> None:
        """The user opened the page. This is the only time, apart from its buttons, that Pronto looks at the library."""
        self.stack.setCurrentWidget(self.list_view)
        self.show_tab(self.tab, fetch=True)
        self.setFocus()

    def show_tab(self, name: str, fetch: bool = False) -> None:
        self.tab = name
        for key, b in self.tabs.items():
            b.setChecked(key == name)
        self.filters.setVisible(name == "library")
        self.online.setVisible(name == "online")
        self.tabs["mine"].setText(f"Your skills ({n})" if (n := len(skills.added())) else "Your skills")
        if name == "library" and (fetch or lib.library.entries is None):
            self.trouble = ""
            if lib.library.entries is None:
                clear_layout(self.box)
                self.box.addWidget(label("Getting the list\u2026", "caption"))
            self._work(lib.library.load, self._loaded)
        else:
            self.job += 1
            self._fill()

    def _loaded(self, result: Any) -> None:
        self.trouble = str(result) if isinstance(result, lib.LibraryError) else ""
        self._fill()

    def _fill(self) -> None:
        {"library": self._fill_cards, "online": self._fill_online, "mine": self._fill_mine}[self.tab]()

    def _fill_cards(self) -> None:
        if self.tab != "library" or lib.library.entries is None and not self.trouble:
            return
        clear_layout(self.box)
        if self.trouble:
            card, v = make_card()
            v.setContentsMargins(18, 16, 18, 16)
            v.setSpacing(12)
            v.addWidget(plain(self.trouble, "muted"))
            v.addWidget(button("Try again", lambda: self.show_tab("library", fetch=True)), 0, Qt.AlignmentFlag.AlignLeft)
            self.box.addWidget(card)
        found = lib.library.search(self.search.text(), self.category.currentText() if self.category.currentIndex() > 0 else "")
        if not found and not self.trouble:
            self.box.addWidget(label("No skill fits. Try another word, or write your own: it is one text file.", "caption", wrap=True))
        grid = QGridLayout()
        grid.setSpacing(12)
        self.columns = 2 if self._wide() else 1
        for i, entry in enumerate(found):
            grid.addWidget(self._card(entry), i // self.columns, i % self.columns)
        for c in range(self.columns):
            grid.setColumnStretch(c, 1)
        self.box.addLayout(grid)

    def _wide(self) -> bool:
        return self.width() - 72 >= WIDE

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if self.columns and self.columns != (2 if self._wide() else 1) and self.stack.currentWidget() is self.list_view:
            self._fill()

    def _card(self, entry: dict) -> QFrame:
        state, name = lib.library.state(entry), lib.title(entry["name"])
        card, v = make_card()
        card.setAccessibleName(name)
        v.setContentsMargins(18, 16, 14, 14)
        v.setSpacing(6)
        head = QHBoxLayout()
        head.addWidget(plain(name, "title"), 1)
        if state:
            head.addWidget(label("Added" if state == "added" else "Update ready", "caption"))
        v.addLayout(head)
        v.addWidget(plain(lib.one_sentence(entry["description"]), "muted"))
        v.addStretch(1)
        v.addSpacing(4)
        v.addWidget(plain(lib.needs_words(entry["needs"])))
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addStretch(1)
        row.addWidget(button("Details", lambda: self.open_skill(entry), "nav", f"Details of {name}"))
        if state == "added":
            row.addWidget(button("Remove", lambda: self._remove(entry["name"]), "", f"Remove {name}"))
        else:
            row.addWidget(button("Update" if state else "Add", lambda: self.open_skill(entry), "primary", f"{'Update' if state else 'Add'} {name}"))
        v.addLayout(row)
        return card

    # ------------------------------------------------------------------ skills from ClawHub
    def _online_box(self) -> QWidget:
        self.found: list[dict] | None = None    # None: nothing searched yet
        self.online_trouble = ""
        self.online = QWidget()
        v = QVBoxLayout(self.online)
        v.setContentsMargins(0, 4, 0, 0)
        v.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.words = QLineEdit()
        self.words.setPlaceholderText("Search ClawHub, for example meeting notes")
        self.words.setAccessibleName("Search ClawHub")
        self.words.setClearButtonEnabled(True)
        self.words.setMaxLength(200)
        self.words.returnPressed.connect(self._search_online)
        row.addWidget(self.words, 1)
        row.addWidget(button("Search", self._search_online, "primary", "Search on ClawHub"))
        v.addLayout(row)
        v.addWidget(label(hub.SENDS, "caption", wrap=True))
        return self.online

    def _search_online(self) -> None:
        words = self.words.text()
        if not words.strip():
            return
        clear_layout(self.box)
        self.box.addWidget(label("Searching\u2026", "caption"))

        def done(result: Any) -> None:
            self.online_trouble = str(result) if isinstance(result, lib.LibraryError) else ""
            self.found = None if self.online_trouble else result
            self._fill()

        self._work(lambda: hub.search(words), done)

    def _fill_online(self) -> None:
        clear_layout(self.box)
        self.columns = 0
        if self.online_trouble:
            card, v = make_card()
            v.setContentsMargins(18, 16, 18, 16)
            v.setSpacing(12)
            v.addWidget(plain(self.online_trouble, "muted"))
            v.addWidget(button("Try again", self._search_online), 0, Qt.AlignmentFlag.AlignLeft)
            self.box.addWidget(card)
        elif self.found is None and not pc_tools._network_allowed():
            self.box.addWidget(label("Pronto is offline, so ClawHub can't be searched. The skills you added keep working.", "caption", wrap=True))
        elif self.found is None:
            self.box.addWidget(label("ClawHub is a public website where anyone can publish skills. Many are written for OpenClaw, and not all of them work here. You see the full text before you add one, and you choose what it may do.", "caption", wrap=True))
        elif not self.found:
            self.box.addWidget(label("ClawHub found nothing. Try other words.", "caption", wrap=True))
        else:
            card, v = make_card()
            for e in self.found:
                self._online_row(v, e)
            self.box.addWidget(card)

    def _online_row(self, v: QVBoxLayout, e: dict) -> None:
        if v.count():
            line = QFrame()
            line.setObjectName("sep")
            line.setFixedHeight(1)
            v.addWidget(line)
        row = QHBoxLayout()
        row.setContentsMargins(18, 14, 14, 14)
        row.setSpacing(8)
        texts = QVBoxLayout()
        texts.setSpacing(4)
        texts.addWidget(plain(e["title"], "title"))
        about = lib.one_sentence(e["about"])
        texts.addWidget(plain(about[:150] + ("\u2026" if len(about) > 150 else ""), "muted"))
        texts.addWidget(plain(f"by {e['owner']}  \u00b7  {e['downloads']:,} downloads"))
        if e["flagged"]:
            texts.addWidget(plain("ClawHub marks it as suspicious, so it can't be added.", "warning"))
        row.addLayout(texts, 1)
        if hub.state(e["owner"], e["slug"]):
            row.addWidget(label("Added", "caption"))
        row.addWidget(button("Details", lambda: self.open_online(e["owner"], e["slug"], e["title"], e["about"]), "", f"Details of {e['title']} by {e['owner']}"))
        v.addLayout(row)

    def open_online(self, owner: str, slug: str, name: str, about: str = "") -> None:
        """A skill of ClawHub. Its text is downloaded and checked now, and what is shown here is exactly what is added."""
        facts = {"description": about, "author": owner}
        self._details(name, facts)
        self.detail.addWidget(label("Getting its text and what ClawHub's checks say\u2026", "caption"))
        self.detail.addStretch(1)
        self._show_details()

        def done(got: Any) -> None:
            if isinstance(got, hub.Found):
                self._show_online(got)
                return
            self._details(name, facts)
            self.detail.addWidget(plain(str(got), "warning"))
            self.detail.addWidget(self._page_button(owner, slug), 0, Qt.AlignmentFlag.AlignLeft)
            self.detail.addStretch(1)

        self._work(lambda: hub.look(owner, slug), done)

    def _page_button(self, owner: str, slug: str) -> QPushButton:
        return button("Open its page on clawhub.ai", lambda: QDesktopServices.openUrl(QUrl(hub.page(owner, slug))))

    def _show_online(self, got: hub.Found) -> None:
        why, ticks = hub.taken(got), {}
        act = None if why else ({"": "Add skill", "added": "Save", "update": "Update"}[got.state], lambda: self._add_online(got, [n for n, b in ticks.items() if b.isChecked()]))
        self._details(got.title, {"description": got.about, "version": got.version, "author": f"{got.owner} on ClawHub", "licence": got.licence, "category": f"{got.downloads:,} downloads"},
                      act, remove=got.name if got.before else "")
        if why:
            self.detail.addWidget(plain(why, "warning"))
        self.detail.addWidget(plain("A stranger wrote this. ClawHub's checks found nothing bad, which doesn't prove that it is harmless. Read it before you add it.", "warning"))
        for one in got.warnings:
            self.detail.addWidget(plain(one, "warning"))
        self.detail.addWidget(self._page_button(got.owner, got.slug), 0, Qt.AlignmentFlag.AlignLeft)
        self.detail.addWidget(group_label("What it may do"))
        card, v = make_card()
        v.setContentsMargins(18, 14, 18, 14)
        v.setSpacing(8)
        v.addWidget(plain("Write in the chat. Tick more only if you want it to:", "rowName"))
        both = plain("With both the web and your files, a bad skill could send away what it reads. Tick both only if you trust the author.", "warning")
        for n in hub.MAY:
            what = lib.NEEDS[n][0]
            ticks[n] = QCheckBox(what[:1].upper() + what[1:] + ("  (its text seems to want this)" if n in got.hints else ""))
            ticks[n].setAccessibleName(what)
            ticks[n].setChecked(n in got.may)
            ticks[n].toggled.connect(lambda _on: both.setVisible(ticks["web"].isChecked() and (ticks["read files"].isChecked() or ticks["change files"].isChecked())))
            v.addWidget(ticks[n])
        v.addWidget(both)
        both.setVisible("web" in got.may and bool({"read files", "change files"} & set(got.may)))
        v.addWidget(plain("Everything else is refused while it is in use, also your mail and your other services."))
        self.detail.addWidget(card)
        if got.state == "update":
            self.detail.addWidget(group_label(f"What changes from {got.before['version']} to {got.version}. Old lines start with -, new ones with +"))
            self.detail.addWidget(self._reader(got.changes or "Only its details, not its text.", 150))
        self.detail.addWidget(group_label("The full text"))
        self.detail.addWidget(self._reader(got.text))
        if got.left_out:
            self.detail.addWidget(group_label("Left out, because Pronto keeps only the text of the guide"))
            self.detail.addWidget(plain(", ".join(got.left_out[:20]) + (f" and {len(got.left_out) - 20} more" if len(got.left_out) > 20 else "") + "."))
        self.detail.addStretch(1)

    def _add_online(self, got: hub.Found, needs: list[str]) -> None:
        self.act.setEnabled(False)
        self._work(lambda: hub.add(got, needs), self._added)

    # ------------------------------------------------------------------ your skills
    def _fill_mine(self) -> None:
        clear_layout(self.box)
        self.columns = 0
        rows, found = lib.mine(), skills.found_on_pc()
        if rows:
            card, v = make_card()
            v.setContentsMargins(18, 14, 18, 16)
            v.setSpacing(10)
            self.room_text = plain("")
            self.room_bar = QProgressBar()
            self.room_bar.setTextVisible(False)
            self.room_bar.setAccessibleName("Share of the context")
            v.addWidget(self.room_text)
            v.addWidget(self.room_bar)
            self._show_room()
            self.box.addWidget(card)
        else:
            self.box.addWidget(label("You have added no skills yet. Pick one under Library, or drop a SKILL.md file, a folder or a zip here.", "caption", wrap=True))
        if rows:
            card, v = make_card()
            for r in rows:
                self._mine_row(v, r)
            self.box.addWidget(card)
        if found:
            names = ", ".join(p.name for p in found[:6]) + (f" and {len(found) - 6} more" if len(found) > 6 else "")
            card, v = make_card()
            row = QHBoxLayout()
            row.setContentsMargins(18, 14, 14, 14)
            texts = QVBoxLayout()
            texts.setSpacing(4)
            texts.addWidget(label("Skills already on this PC", "title"))
            texts.addWidget(plain(f"{names}. Pronto copies them. The originals stay as they are."))
            row.addLayout(texts, 1)
            row.addWidget(button(f"Add {len(found)}" if len(found) > 1 else "Add", lambda: self._take(found)))
            v.addLayout(row)
            self.box.addWidget(card)

    def _mine_row(self, v: QVBoxLayout, r: dict) -> None:
        if v.count():
            line = QFrame()
            line.setObjectName("sep")
            line.setFixedHeight(1)
            v.addWidget(line)
        row = QHBoxLayout()
        row.setContentsMargins(18, 14, 14, 14)
        row.setSpacing(8)
        texts = QVBoxLayout()
        texts.setSpacing(4)
        texts.addWidget(plain(r["title"], "title"))
        about = lib.one_sentence(r["description"])
        texts.addWidget(plain(about[:150] + ("\u2026" if len(about) > 150 else ""), "muted"))
        facts = [*([f"by {r['clawhub']['owner']} on ClawHub"] if r["clawhub"] else []), lib.needs_words(r["needs"]), f"about {r['tokens']:,} tokens", *(["used only when you name it"] if r["only_by_name"] else [])]
        texts.addWidget(plain(". ".join(f[:1].upper() + f[1:] for f in facts) + "."))
        for true, text in ((r["changed"], "Its files were changed on this PC since you added it."), (r["gone"], "It is no longer in the library. Remove it if you don't know why.")):
            if true:
                texts.addWidget(plain(text, "warning"))
        row.addLayout(texts, 1)
        right = QHBoxLayout()
        right.setSpacing(6)
        right.addWidget(button("Details", lambda: self.open_mine(r), "nav", f"Details of {r['title']}"))
        right.addWidget(button("Remove", lambda: self._remove(r["slug"]), "", f"Remove {r['title']}"))
        on = KeySwitch(r["on"], f"{r['title']} on or off")
        on.toggled.connect(lambda state: (skills.switch(r["slug"], state), self._show_room()))
        right.addSpacing(6)
        right.addWidget(on)
        row.addLayout(right)
        v.addLayout(row)

    def _show_room(self) -> None:
        text, share, much = lib.room(lib.mine(), pc_tools.effective_ctx())
        self.room_text.setText(text)
        self.room_text.setObjectName("warning" if much else "caption")
        self.room_text.style().unpolish(self.room_text)
        self.room_text.style().polish(self.room_text)
        self.room_bar.setValue(share)

    def _remove(self, name: str) -> None:
        skills.remove(name)
        self.stack.setCurrentWidget(self.list_view)
        self.show_tab(self.tab)

    # ------------------------------------------------------------------ one skill
    def open_skill(self, entry: dict) -> None:
        """Everything about a skill of the library. Its text is downloaded now, and what is shown here is exactly what is added."""
        self._details(lib.title(entry["name"]), entry)
        self.detail.addWidget(label("Getting its text\u2026", "caption"))
        self.detail.addStretch(1)
        self._show_details()
        self._work(lambda: lib.library.fetch(entry["name"]), lambda got: self._fetched(entry, got))

    def _fetched(self, entry: dict, got: Any) -> None:
        state = lib.library.state(entry)
        if isinstance(got, lib.LibraryError):
            self._details(lib.title(entry["name"]), entry)
            self.detail.addWidget(plain(str(got), "warning"))
            self.detail.addStretch(1)
            return
        why = lib.taken(entry["name"])
        act = None if why or state == "added" else ("Update" if state else "Add skill", lambda: self._add(got))
        self._details(lib.title(entry["name"]), entry, act, remove=entry["name"] if state else "")
        if why:
            self.detail.addWidget(plain(why, "warning"))
        if state == "update":
            if got.more_needs:
                self.detail.addWidget(plain("New in this version, it also wants to: " + "; ".join(lib.NEEDS[n][0] for n in got.more_needs) + ".", "warning"))
            self.detail.addWidget(group_label(f"What changes from {got.before['version']} to {entry['version']}. Old lines start with -, new ones with +"))
            self.detail.addWidget(self._reader(got.changes or "Only its details, not its text.", 150))
        self._needs(entry["needs"])
        self._examples(entry["examples"])
        self.detail.addWidget(group_label("The full text"))
        self.detail.addWidget(self._reader(got.text))
        self.detail.addStretch(1)

    def open_mine(self, r: dict) -> None:
        entry = next((e for e in lib.library.entries or [] if e["name"] == r["slug"]), None) if r["library"] else None
        if entry and lib.library.state(entry) == "update":
            return self.open_skill(entry)
        self.job += 1
        self._details(r["title"], {"description": r["description"], "version": r["version"]}, remove=r["slug"])
        self._needs(r["needs"])
        if r["clawhub"]:
            self.detail.addWidget(button("Look for a new version, or change what it may do", lambda: self.open_online(**r["clawhub"], name=r["title"], about=r["description"])), 0, Qt.AlignmentFlag.AlignLeft)
        self.detail.addWidget(group_label("The full text"))
        self.detail.addWidget(self._reader(lib._text(Path(r["path"]))))
        self.detail.addStretch(1)
        self._show_details()

    def open_file(self, source: str) -> None:
        """A file or folder the user chose or dropped. The same page as for the library, before anything is copied."""
        try:
            seen = lib.look_at(source)
        except OSError as e:
            Box.information(self, "Skills", look.plain(f"That can't be opened: {e}"))
            return
        if not seen["text"]:                    # a zip, or a folder with several or none
            self._take([source])
            return
        self.job += 1
        safe = skills.scan_skill_content(seen["text"])[0]
        self._details(seen["names"][0], {"description": f"From {source}"}, ("Add skill", lambda: self._take([source])) if safe else None)
        self.detail.addWidget(plain("Only add skills you trust. Nobody has checked this one for you." if safe else "This text tries to give Pronto harmful orders, so it can't be added.", "warning"))
        for note in seen["notes"][:6]:
            self.detail.addWidget(plain(f"Look at this first. {note}.", "warning"))
        self._needs(seen["needs"])
        self.detail.addWidget(group_label("The full text"))
        self.detail.addWidget(self._reader(seen["text"]))
        self.detail.addStretch(1)
        self._show_details()

    def _show_details(self) -> None:
        self.stack.setCurrentWidget(self.detail_view)
        self.detail_view.verticalScrollBar().setValue(0)
        motion.page(self.detail_view)

    def _details(self, name: str, about: dict, act: tuple[str, Callable[[], None]] | None = None, remove: str = "") -> None:
        clear_layout(self.detail)
        back = button("\u2039  All skills", self._back, "nav")
        self.detail.addWidget(back, 0, Qt.AlignmentFlag.AlignLeft)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(plain(name, "largeTitle"), 1)
        if remove:
            head.addWidget(button("Remove", lambda: self._remove(remove)))
        if act:
            self.act = button(act[0], act[1], "primary")
            head.addWidget(self.act)
        self.detail.addLayout(head)
        self.detail.addWidget(plain(about["description"], "muted"))
        facts = [f"Version {about['version']}" if about.get("version") else "", f"by {about['author']}" if about.get("author") else "", about.get("licence", ""), about.get("category", "")]
        if any(facts):
            self.detail.addWidget(plain("  \u00b7  ".join(f for f in facts if f)))
        self.detail.addSpacing(8)
        self.setFocus()

    def _needs(self, needs: list[str] | None) -> None:
        self.detail.addWidget(group_label("What it may do"))
        card, v = make_card()
        v.setContentsMargins(18, 14, 18, 14)
        v.setSpacing(6)
        if needs is None:
            v.addWidget(plain("It doesn't say. Pronto can use all of its tools, and asks you before changes as always.", "muted"))
        else:
            for n in needs or []:
                v.addWidget(plain(lib.NEEDS[n][0][:1].upper() + lib.NEEDS[n][0][1:] if n in lib.NEEDS else f"{n} (Pronto doesn't know this, so it is refused)", "rowName"))
            if not needs:
                v.addWidget(plain("Only write in the chat.", "rowName"))
            v.addWidget(plain("Everything else is refused while it is in use."))
        self.detail.addWidget(card)

    def _examples(self, examples: list[str]) -> None:
        self.detail.addWidget(group_label("You could ask"))
        for one in examples:
            self.detail.addWidget(plain(f"\u201c{one}\u201d", "muted"))

    def _reader(self, text: str, high: int = 380) -> QPlainTextEdit:
        box = QPlainTextEdit()
        box.setReadOnly(True)
        box.setTabChangesFocus(True)
        box.setPlainText(text)
        box.setMinimumHeight(high)
        box.setAccessibleName("The text of the skill")
        return box

    def _back(self) -> None:
        self.stack.setCurrentWidget(self.list_view)
        self.show_tab(self.tab)
        self.setFocus()
        motion.page(self.list_view)

    # ------------------------------------------------------------------ adding
    def _add(self, package: lib.Package) -> None:
        self.act.setEnabled(False)
        self._work(lambda: lib.library.add(package), self._added)

    def _added(self, result: Any) -> None:
        if isinstance(result, lib.LibraryError):
            self.act.setEnabled(True)
            Box.information(self, "Skills", look.plain(result))
            return
        self.tab = "mine"
        self._back()

    def _take(self, sources: list) -> None:
        done, left = [], []
        for one in sources:
            names, why = lib.add_file(one)
            done += names
            left += why
        if left or not done:
            Box.information(self, "Skills", look.plain((f"Added: {', '.join(done)}." if done else "Nothing was added.") + ("\n\nLeft out:\n" + "\n".join(left) if left else "")))
        if done:
            self.tab = "mine"
            self._back()

    def _choose_file(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Choose skill files", str(Path.home() / "Downloads"), "Skills (*.md *.zip *.skill)")
        self._chosen(files)

    def _choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose a skill folder, or a folder with several", str(Path.home()))
        self._chosen([folder] if folder else [])

    def _chosen(self, sources: list[str]) -> None:
        if len(sources) == 1:
            self.open_file(sources[0])
        elif sources:
            self._take(sources)

    def dragEnterEvent(self, e) -> None:
        if any(u.isLocalFile() for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        self._chosen([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])
        e.acceptProposedAction()

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape and self.stack.currentWidget() is self.detail_view:
            self._back()
        else:
            super().keyPressEvent(e)
