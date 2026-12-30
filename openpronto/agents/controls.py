"""What is on the screen, asked from Windows instead of guessed from a picture: every button, field and line with its real name and place.

Programs tell Windows about their controls so that screen readers work. One question for a whole window takes 20 to 250 ms.
A model that picks a number from this list hits what it means; one that names coordinates often misses. Programs that paint
their own controls (games, some drawing programs) say nothing here, and there the picture is all there is.
"""
from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass
from typing import Any

log = logging.getLogger("jarvis.controls")

KINDS = {50000: "button", 50002: "checkbox", 50003: "dropdown", 50004: "field", 50005: "link", 50007: "item", 50011: "menu item", 50013: "option", 50015: "slider",
         50016: "number field", 50019: "tab", 50020: "text", 50024: "tree item", 50029: "cell", 50030: "document", 50031: "button"}
PRESSABLE = frozenset(KINDS.values()) - {"field", "number field", "dropdown", "document", "text", "slider", "cell"}
WRITABLE = frozenset({"field", "number field", "document"})
MOST = 110                  # lines shown to the model
_NAME, _KIND, _BOX, _ENABLED, _FOCUS, _PASSWORD, _HIDDEN, _VALUE, _PICKED, _TICKED = 30005, 30003, 30001, 30010, 30008, 30019, 30022, 30045, 30079, 30086
_here = threading.local()


@dataclass
class Control:
    """One thing on the screen. ``box`` is left, top, right, bottom in pixels."""
    kind: str
    name: str
    box: tuple[int, int, int, int]
    value: str = ""
    state: str = ""             # ticked, selected, greyed out, has the cursor
    n: int = 0

    @property
    def at(self) -> tuple[int, int]:
        """Where to click. A tick box can be as wide as its row, and only its left end reacts."""
        left, top, right, bottom = self.box
        return (left + min(10, (right - left) // 2) if self.kind in ("checkbox", "option") else (left + right) // 2), (top + bottom) // 2

    def line(self) -> str:
        said = f'[{self.n}] {self.kind} "{self.name}"'
        if self.value and self.value != self.name:
            said += f' = "{self.value}"'
        elif self.kind in WRITABLE:
            said += " (empty)"
        return said + (f" ({self.state})" if self.state else "")


def _uia() -> tuple[Any, Any]:
    """Windows' accessibility service, one for each thread."""
    if not hasattr(_here, "uia"):
        import comtypes
        import comtypes.client

        comtypes.CoInitializeEx()
        module = comtypes.client.GetModule("UIAutomationCore.dll")
        service = comtypes.CoCreateInstance(module.CUIAutomation._reg_clsid_, interface=module.IUIAutomation, clsctx=comtypes.CLSCTX_INPROC_SERVER)
        _here.uia = (service, module)
    return _here.uia


def _wanted(service: Any) -> Any:
    ask = service.CreateCacheRequest()
    for prop in (_NAME, _KIND, _BOX, _ENABLED, _FOCUS, _PASSWORD, _VALUE, _PICKED, _TICKED):
        ask.AddProperty(prop)
    return ask


def _one(e: Any) -> Control | None:
    kind = KINDS.get(e.CachedControlType)
    box = e.CachedBoundingRectangle
    if kind is None or box.right - box.left < 3 or box.bottom - box.top < 3:
        return None
    get = e.GetCachedPropertyValue
    value = "" if get(_PASSWORD) or kind not in ("field", "number field", "document", "dropdown", "slider") else str(get(_VALUE) or "")
    state = [] if get(_ENABLED) else ["greyed out"]
    if kind == "checkbox":
        state.append("ticked" if get(_TICKED) == 1 else "not ticked")
    elif get(_PICKED):
        state.append("selected")
    if get(_FOCUS) and kind in WRITABLE:
        state.append("has the cursor")
    return Control(kind, " ".join(str(get(_NAME) or "").split()), (box.left, box.top, box.right, box.bottom), " ".join(value.split())[:300], ", ".join(state))


def tidy(found: list[Control], area: tuple[int, int, int, int]) -> list[Control]:
    """In reading order, cells of a row as one line, without what is off the screen, says nothing or is only the caption of the control around it."""
    left, top, right, bottom = area
    seen = [c for c in found if left <= c.at[0] < right and top <= c.at[1] < bottom and (c.name or c.value or c.kind in WRITABLE or c.kind == "dropdown")]
    pressable = [c for c in seen if c.kind not in ("text", "cell", "document")]
    out: list[Control] = []
    for c in sorted(seen, key=lambda c: (c.box[1] + c.box[3]) // 2 // 9 * 10000 + c.box[0]):
        if c.kind == "text" and any(c.name in (p.name, p.value) and p.box[0] - 2 <= c.box[0] and p.box[2] + 2 >= c.box[2] and p.box[1] - 2 <= c.box[1] and p.box[3] + 2 >= c.box[3] for p in pressable):
            continue
        last = out[-1] if out else None
        if last and c.kind in ("cell", "text") and last.kind in ("row", c.kind) and (last.kind == "row" or c.kind == "cell") and abs(last.box[1] - c.box[1]) < 6 and c.name:
            last.kind, last.name = "row", f"{last.name} | {c.name}"         # clicking the first cell picks the row
            last.state = last.state or c.state
            continue
        out.append(Control(c.kind, c.name, c.box, c.value, c.state))
    if len(out) > MOST:                                                     # words go first, never something to press
        spare = len(out) - MOST
        texts = [i for i, c in enumerate(out) if c.kind == "text"][::-1][:spare]
        out = [c for i, c in enumerate(out) if i not in set(texts)][:MOST]
    for n, c in enumerate(out, 1):
        c.n, c.name = n, c.name[:120]
    return out


def difference(before: list[Control], after: list[Control]) -> str:
    """What an action did, in a few words: a new value or state, or what appeared. "" when nothing did."""
    old = {(c.kind, c.name, c.box[:2]): c for c in before}
    said = []
    for c in after:
        was = old.get((c.kind, c.name, c.box[:2]))
        if was and c.value != was.value:
            said.append(f'{c.name or c.kind} is now "{c.value[:60]}"')
        elif was and c.state.replace("has the cursor", "") != was.state.replace("has the cursor", ""):
            said.append(f"{c.name or c.kind} is now {c.state or 'not selected'}")
    new = {(c.kind, c.name) for c in after} - {(c.kind, c.name) for c in before}
    if len(new) > 2:
        said.append("the page changed")
    elif new:
        said += [f'{kind} "{name[:60]}" appeared' for kind, name in new if name]
    elif not said and len(after) != len(before):
        said.append("something closed")
    return "; ".join(said[:3])


def read(hwnd: int, area: tuple[int, int, int, int]) -> list[Control]:
    """The controls of a window and of the menus, lists and dialogs that belong to it, or [] when it doesn't tell."""
    try:
        import win32gui
        import win32process

        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        windows: list[int] = []

        def add(h: int, _: Any) -> None:
            if win32gui.IsWindowVisible(h) and (h == hwnd or win32process.GetWindowThreadProcessId(h)[1] == pid and _belongs(win32gui, h, hwnd)):
                windows.append(h)

        win32gui.EnumWindows(add, None)
        service, _module = _uia()
        shown, found = service.CreatePropertyCondition(_HIDDEN, False), []
        for h in windows[:6]:
            all_of_it = service.ElementFromHandle(h).FindAllBuildCache(4, shown, _wanted(service))
            for i in range(min(all_of_it.Length, 900)):
                c = _one(all_of_it.GetElement(i))
                if c is not None:
                    on_top = win32gui.WindowFromPoint(c.at)
                    if on_top and win32gui.GetAncestor(on_top, 2) == h:          # not behind another window
                        found.append(c)
        return tidy(found, area)
    except Exception as e:
        log.info("this window tells nothing about its controls: %s", e)
        return []


def _belongs(win32gui: Any, h: int, main: int) -> bool:
    """A menu, an open list or a dialog of ``main``, and not another window of the same program."""
    left, top, right, bottom = win32gui.GetWindowRect(h)
    if right - left <= 5 or bottom - top <= 5:
        return False
    if not win32gui.GetWindowText(h) or win32gui.GetWindow(h, 4) == main:
        return True
    # An open list can carry the program's name and no owner. It has no title bar, and lies on its window without covering all of it.
    style, (l, t, r, b) = win32gui.GetWindowLong(h, -16), win32gui.GetWindowRect(main)
    bare = style & 0x80000000 and style & 0x00C00000 != 0x00C00000
    return bool(bare and left < r and right > l and top < b + 5 and bottom > t and (right - left) * (bottom - top) < (r - l) * (b - t))


def around(x: int, y: int, levels: int = 3) -> list[tuple[Any, Control]]:
    """The control at a point and the ones it is part of, from the inside out."""
    from ctypes.wintypes import POINT

    try:
        service, _module = _uia()
        ask = _wanted(service)
        e, out = service.ElementFromPointBuildCache(POINT(x, y), ask), []
        for _ in range(levels):
            if not e:
                break
            box, get = e.CachedBoundingRectangle, e.GetCachedPropertyValue
            kind = KINDS.get(e.CachedControlType, "")
            out.append((e, _one(e) or Control(kind, str(get(_NAME) or ""), (box.left, box.top, box.right, box.bottom))))
            e = service.ControlViewWalker.GetParentElementBuildCache(e, ask)
        return out
    except Exception as e:
        log.debug("nothing known at %s, %s: %s", x, y, e)
        return []


def _pattern(e: Any, number: int, name: str) -> Any:
    _service, module = _uia()
    got = e.GetCurrentPattern(number)
    return got.QueryInterface(getattr(module, name)) if got else None


def press(e: Any) -> bool:
    """Press, tick, pick or open it without the mouse. False when it can't be done that way."""
    for number, name, do in ((10000, "IUIAutomationInvokePattern", "Invoke"), (10015, "IUIAutomationTogglePattern", "Toggle"),
                             (10010, "IUIAutomationSelectionItemPattern", "Select"), (10005, "IUIAutomationExpandCollapsePattern", "")):
        try:
            can = _pattern(e, number, name)
            if can:
                (getattr(can, do) if do else can.Collapse if can.CurrentExpandCollapseState == 1 else can.Expand)()
                return True
        except Exception as why:
            log.debug("%s didn't work: %s", name, why)
    return False


def wanted(text: str, low: float, high: float) -> float | None:
    """The place on a slider that ``text`` asks for: "30", or "30 %" of the way when the slider counts in something else."""
    number = re.search(r"-?\d+(?:[.,]\d+)?", text)
    if not number:
        return None
    value = float(number.group().replace(",", "."))
    if "%" in text and (low, high) != (0, 100):
        value = low + (high - low) * value / 100
    return value if low <= value <= high else None


def slide(e: Any, text: str) -> str:
    """Set a slider to a number. What happened, in words."""
    try:
        can = _pattern(e, 10003, "IUIAutomationRangeValuePattern")
        if not can or can.CurrentIsReadOnly:
            return "this slider takes no number; click it and use the arrow keys"
        low, high = can.CurrentMinimum, can.CurrentMaximum
        value = wanted(text, low, high)
        if value is None:
            return f"this slider goes from {low:g} to {high:g}"
        can.SetValue(value)
        return f"set to {can.CurrentValue:g}"
    except Exception as why:
        log.debug("the slider takes no number: %s", why)
        return "this slider takes no number; click it and use the arrow keys"


def write(e: Any, text: str) -> bool:
    """Put ``text`` into a field without the keyboard, and check that it is there."""
    try:
        can = _pattern(e, 10002, "IUIAutomationValuePattern")
        if not can or can.CurrentIsReadOnly:
            return False
        can.SetValue(text)
        return can.CurrentValue == text
    except Exception as why:
        log.debug("the field takes no text this way: %s", why)
        return False
