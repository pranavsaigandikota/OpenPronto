"""Writes assets/ui/pronto-icons.ttf: the icons for computers without Windows' own icon font.

Every icon is drawn below on a 24 by 24 grid and sits at the same place as in "Segoe Fluent Icons", so the rest of the
code doesn't have to know which font is in use. Only needed again after changing an icon:

    python scripts/make_icon_font.py
"""
from __future__ import annotations

import math
import struct
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "assets" / "ui" / "pronto-icons.ttf"
UNITS, GRID, PEN = 2048, 24, 1.5
Point = tuple[float, float]
Shape = list[list[Point]]


# ------------------------------------------------------------------ drawing: every function gives closed outlines
def dot(x: float, y: float, r: float) -> Shape:
    return [[(x + r * math.cos(a * math.pi / 12), y + r * math.sin(a * math.pi / 12)) for a in range(24)]]


def line(*points: Point) -> Shape:
    """A line with round ends. The pieces overlap, which a font may do as long as all of them turn the same way."""
    out: Shape = []
    r = PEN / 2
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        at = math.atan2(y2 - y1, x2 - x1)
        out.append([(x1 + r * math.cos(at + a), y1 + r * math.sin(at + a)) for a in (math.pi / 2 + i * math.pi / 8 for i in range(9))]
                   + [(x2 + r * math.cos(at + a), y2 + r * math.sin(at + a)) for a in (-math.pi / 2 + i * math.pi / 8 for i in range(9))])
    return out


def arc(x: float, y: float, r: float, start: float = 0, end: float = 360, squash: float = 1) -> Shape:
    """Part of a circle, in degrees, clockwise from the right. ``squash`` makes it narrower."""
    n = max(4, int(abs(end - start) / 15))
    turn = [math.radians(start + (end - start) * i / n) for i in range(n + 1)]
    return line(*((x + r * squash * math.cos(a), y + r * math.sin(a)) for a in turn))


def oval(x: float, y: float, rx: float, ry: float, start: float = 0, end: float = 360) -> Shape:
    return arc(x, y, ry, start, end, rx / ry)


def box(x: float, y: float, w: float, h: float, r: float = 2) -> Shape:
    x2, y2 = x + w, y + h
    corners = ((x2 - r, y2 - r, 0), (x + r, y2 - r, 90), (x + r, y + r, 180), (x2 - r, y + r, 270))
    points = [(cx + r * math.cos(math.radians(a + i * 22.5)), cy + r * math.sin(math.radians(a + i * 22.5))) for cx, cy, a in corners for i in range(5)]
    return line(*points, points[0])


def solid(*points: Point) -> Shape:
    return [list(points)] + line(*points, points[0])


def gear() -> Shape:
    points = []
    for i in range(8):
        at = i * 45
        points += [(12 + r * math.cos(math.radians(at + a)), 12 + r * math.sin(math.radians(at + a))) for r, a in ((6.6, -13), (9, -8), (9, 8), (6.6, 13))]
    return line(*points, points[0]) + arc(12, 12, 2.9)


CLOCK = arc(12, 12, 8.5) + line((12, 7), (12, 12), (15.5, 13.8))
PAGE = line((13.5, 3), (6, 3), (6, 21), (18, 21), (18, 7.5), (13.5, 3), (13.5, 7.5), (18, 7.5))
ICONS: dict[int, Shape] = {
    0xE765: box(2.5, 6, 19, 12) + line((8, 14.5), (16, 14.5)) + [d for x in (6.5, 10.2, 13.8, 17.5) for d in dot(x, 10, 0.9)],        # keyboard
    0xE769: line((8.5, 5), (8.5, 19)) + line((15.5, 5), (15.5, 19)),                                                                     # pause
    0xE722: line((3, 8), (7, 8), (8.7, 5.2), (15.3, 5.2), (17, 8), (21, 8), (21, 19), (3, 19), (3, 8)) + arc(12, 13, 3.4),                # camera
    0xE710: line((12, 4.5), (12, 19.5)) + line((4.5, 12), (19.5, 12)),                                                                   # add
    0xE721: arc(10.3, 10.3, 6.3) + line((14.9, 14.9), (20.3, 20.3)),                                                                      # search
    0xE720: box(9, 2.8, 6, 11.4, 3) + arc(12, 11.3, 6.4, 0, 180) + line((12, 17.7), (12, 21)) + line((8.8, 21), (15.2, 21)),              # microphone
    0xE71A: box(5.5, 5.5, 13, 13),                                                                                                        # stop
    0xE7F4: box(2.8, 4, 18.4, 12.5) + line((12, 16.5), (12, 20.3)) + line((8, 20.3), (16, 20.3)),                                          # screen
    0xE8C8: box(8.5, 7.5, 11.5, 13.5) + line((5, 16.5), (4, 16), (4, 5), (5, 3.5), (14.5, 3.5), (15.5, 4.5)),                              # copy
    0xE946: arc(12, 12, 8.8) + line((12, 11), (12, 16.3)) + dot(12, 7.8, 1.05),                                                            # information
    0xE823: CLOCK,
    0xE81C: arc(12.3, 12, 8.3, -160, 160) + line((4, 4.6), (4.4, 9), (8.8, 8.8)) + line((12.3, 7.5), (12.3, 12.3), (15.6, 14)),            # history
    0xE8A5: PAGE,
    0xE7C3: PAGE + line((9, 12), (15, 12)) + line((9, 16), (15, 16)),                                                                     # memory
    0xE70F: line((4, 20), (5, 15.4), (16.3, 4.1), (19.9, 7.7), (8.6, 19), (4, 20)) + line((13.8, 6.6), (17.4, 10.2)),                      # pencil
    0xE716: arc(9, 8, 3.7) + oval(9, 20, 6.2, 6, 180, 360) + arc(16.2, 8, 3.4, -100, 100) + oval(16, 20, 5.4, 6, 290, 360),                 # people
    0xE774: arc(12, 12, 8.8) + arc(12, 12, 8.8, squash=0.45) + line((3.6, 9), (20.4, 9)) + line((3.6, 15), (20.4, 15)),                    # globe
    0xE787: box(3.5, 5, 17, 15.5) + line((3.5, 9.8), (20.5, 9.8)) + line((8, 2.8), (8, 6.6)) + line((16, 2.8), (16, 6.6)),                 # calendar
    0xE99A: box(4, 8, 16, 11.5, 3) + line((12, 8), (12, 4.6)) + dot(12, 4, 1.3) + dot(9, 13, 1.2) + dot(15, 13, 1.2) + line((9.5, 16.5), (14.5, 16.5)),  # robot
    0xE768: line((7, 4.5), (19, 12), (7, 19.5), (7, 4.5)),                                                                                 # play
    0xE8BD: line((3, 4.5), (21, 4.5), (21, 16.8), (11.5, 16.8), (7, 20.8), (7, 16.8), (3, 16.8), (3, 4.5)),                                 # chat
    0xE723: line((17.8, 7.5), (17.8, 16), (17.2, 18), (15.7, 19.8), (13.5, 21), (11, 21), (8.8, 19.8), (7.3, 18), (6.7, 16), (6.7, 6.5), (7.4, 4.5), (9, 3.2),
                 (11, 3.2), (12.7, 4.5), (13.4, 6.5), (13.4, 15), (12.9, 16.3), (11.8, 16.3), (10.6, 15.5), (10.4, 8.3)),                   # paper clip
    0xE711: line((5.5, 5.5), (18.5, 18.5)) + line((18.5, 5.5), (5.5, 18.5)),                                                              # close
    0xE8B1: line((3, 7), (7, 7), (16, 17), (21, 17)) + line((3, 17), (7, 17), (16, 7), (21, 7)) + line((18, 4), (21, 7), (18, 10)) + line((18, 14), (21, 17), (18, 20)),  # shuffle
    0xE767: line((3, 9), (7, 9), (12, 4.6), (12, 19.4), (7, 15), (3, 15), (3, 9)) + arc(11.8, 12, 4.4, -48, 48) + arc(11.8, 12, 8.4, -48, 48),  # voice
    0xE82D: line((12, 6.5), (9.5, 5), (3, 5), (3, 18.5), (9.5, 18.5), (12, 20), (14.5, 18.5), (21, 18.5), (21, 5), (14.5, 5), (12, 6.5), (12, 20)),  # book
    0xECAA: box(3.5, 3.5, 7.2, 7.2, 1.2) + box(3.5, 13.3, 7.2, 7.2, 1.2) + box(13.3, 13.3, 7.2, 7.2, 1.2) + line((16.9, 3), (21, 7.1), (16.9, 11.2), (12.8, 7.1), (16.9, 3)),  # skills
    0xEA18: line((12, 2.8), (19.5, 5.6), (19.5, 11.5), (18, 15.8), (15.4, 19), (12, 21.2), (8.6, 19), (6, 15.8), (4.5, 11.5), (4.5, 5.6), (12, 2.8)),  # shield
    0xE8B7: line((3, 5.2), (9.3, 5.2), (11.6, 7.8), (21, 7.8), (21, 19), (3, 19), (3, 5.2)),                                               # folder
    0xE943: line((8, 6.5), (2.8, 12), (8, 17.5)) + line((16, 6.5), (21.2, 12), (16, 17.5)) + line((13.6, 4.6), (10.4, 19.4)),               # code
    0xE713: gear(),                                                                                                                       # settings
    0xE964: oval(12, 6, 7.5, 2.7) + line((4.5, 6), (4.5, 18)) + line((19.5, 6), (19.5, 18)) + oval(12, 18, 7.5, 2.7, 0, 180) + oval(12, 12, 7.5, 2.7, 0, 180),  # database
    0xE715: box(2.8, 5, 18.4, 14) + line((3.6, 6.3), (12, 12.8), (20.4, 6.3)),                                                             # mail
    0xE756: box(2.8, 4, 18.4, 16) + line((6.5, 9), (10, 12), (6.5, 15)) + line((12.5, 15.5), (17, 15.5)),                                   # terminal
    0xE70D: line((5, 8.5), (12, 15.5), (19, 8.5)),                                                                                         # down
    0xE70E: line((5, 15.5), (12, 8.5), (19, 15.5)),                                                                                        # up
    0xE724: line((3.5, 4), (21, 12), (3.5, 20), (6.3, 12), (3.5, 4)) + line((6.3, 12), (13, 12)),                                           # send
    0xE74C: box(3.5, 3.5, 17, 17) + line((3.5, 9.3), (20.5, 9.3)) + line((9.5, 9.3), (9.5, 20.5)),                                          # workspace
}


# ------------------------------------------------------------------ the TrueType file
def _glyph(shape: Shape) -> tuple[bytes, tuple[int, int, int, int]]:
    scale = UNITS / GRID
    outlines = []
    for one in shape:
        points = [(round(x * scale), round((GRID - y) * scale) - UNITS // 8) for x, y in one]
        points = [p for p, before in zip(points, [points[-1], *points]) if p != before]
        area = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(points, [*points[1:], points[0]]))
        outlines.append(points if area < 0 else points[::-1])           # clockwise with y going up: filled
    flat = [p for o in outlines for p in o]
    bounds = min(x for x, _ in flat), min(y for _, y in flat), max(x for x, _ in flat), max(y for _, y in flat)
    ends, n = [], 0
    for o in outlines:
        n += len(o)
        ends.append(n - 1)
    out = struct.pack(">hhhhh", len(outlines), *bounds) + struct.pack(f">{len(ends)}HH", *ends, 0)
    out += bytes([0x41]) + bytes([0x01]) * (len(flat) - 1)              # on the curve, long offsets; 0x40: the pieces overlap
    for axis in (0, 1):
        last = 0
        for p in flat:
            out += struct.pack(">h", p[axis] - last)
            last = p[axis]
    return out + b"\0" * (-len(out) % 4), bounds


def _cmap(codes: list[int]) -> bytes:
    """Format 4, one segment for each icon."""
    codes = [*codes, 0xFFFF]
    n = len(codes)
    power = 2 ** int(math.log2(n))
    delta = [(i + 1 - c) & 0xFFFF for i, c in enumerate(codes[:-1])] + [1]
    body = struct.pack(">HHHH", n * 2, power * 2, int(math.log2(power)), (n - power) * 2)
    body += struct.pack(f">{n}H", *codes) + b"\0\0" + struct.pack(f">{n}H", *codes) + struct.pack(f">{n}H", *delta) + b"\0\0" * n
    table = struct.pack(">HHH", 4, len(body) + 6, 0) + body
    return struct.pack(">HHHHLHHL", 0, 2, 0, 3, 20, 3, 1, 20) + table


def _name() -> bytes:
    texts = {0: "Drawn for OpenPronto. MIT licence.", 1: "Pronto Icons", 2: "Regular", 3: "Pronto Icons 1.0", 4: "Pronto Icons", 5: "Version 1.0", 6: "ProntoIcons-Regular"}
    rows, store = b"", b""
    for i, text in texts.items():
        data = text.encode("utf-16-be")
        rows += struct.pack(">6H", 3, 1, 0x409, i, len(data), len(store))
        store += data
    return struct.pack(">HHH", 0, len(texts), 6 + len(rows)) + rows + store


def _sum(data: bytes) -> int:
    data += b"\0" * (-len(data) % 4)
    return sum(struct.unpack(f">{len(data) // 4}L", data)) & 0xFFFFFFFF


def build() -> bytes:
    codes = sorted(ICONS)
    drawn = [_glyph(box(4, 4, 16, 16)), *(_glyph(ICONS[c]) for c in codes)]
    glyf, loca = b"", [0]
    for data, _ in drawn:
        glyf += data
        loca.append(len(glyf))
    edge = [f(b[i] for _, b in drawn) for i, f in enumerate((min, min, max, max))]
    top, bottom, n = UNITS * 7 // 8, UNITS // 8, len(drawn)
    points = [struct.unpack(">H", d[10 + 2 * (k - 1):12 + 2 * (k - 1)])[0] + 1 for d, _ in drawn for k in [struct.unpack(">h", d[:2])[0]]]
    outlines = [struct.unpack(">h", d[:2])[0] for d, _ in drawn]
    tables = {
        b"OS/2": struct.pack(">HhHHHhhhhhhhhhhh10sLLLL4sHHHhhhHHLLhhHHH", 4, UNITS, 400, 5, 0, 1000, 1000, 0, 300, 1000, 1000, 0, 700, 100, 800, 0, b"\0" * 10, 0, 0x10000000, 0, 0,
                             b"OPRO", 0x40, codes[0], codes[-1], top, -bottom, 0, top, bottom, 1, 0, 1000, 1400, 0, 32, 1),
        b"cmap": _cmap(codes),
        b"glyf": glyf,
        b"head": struct.pack(">LLLLHHqqhhhhHHhhh", 0x10000, 0x10000, 0, 0x5F0F3CF5, 0x000B, UNITS, 3_800_000_000, 3_800_000_000, *edge, 0, 8, 2, 1, 0),
        b"hhea": struct.pack(">LhhhHhhhhhhhhhhhH", 0x10000, top, -bottom, 0, UNITS, edge[0], UNITS - edge[2], edge[2], 1, 0, 0, 0, 0, 0, 0, 0, n),
        b"hmtx": b"".join(struct.pack(">Hh", UNITS, b[0]) for _, b in drawn),
        b"loca": struct.pack(f">{n + 1}L", *loca),
        b"maxp": struct.pack(">L14H", 0x10000, n, max(points), max(outlines), 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0),
        b"name": _name(),
        b"post": struct.pack(">LLhhLLLLL", 0x30000, 0, -200, 100, 1, 0, 0, 0, 0),
    }
    count = len(tables)
    power = 2 ** int(math.log2(count))
    head = struct.pack(">LHHHH", 0x10000, count, power * 16, int(math.log2(power)), (count - power) * 16)
    at, rows, body = 12 + 16 * count, b"", b""
    for tag, data in sorted(tables.items()):
        rows += tag + struct.pack(">LLL", _sum(data), at + len(body), len(data))
        body += data + b"\0" * (-len(data) % 4)
    font = bytearray(head + rows + body)
    place = font.index(struct.pack(">L", 0x5F0F3CF5)) - 4
    font[place:place + 4] = struct.pack(">L", (0xB1B0AFBA - _sum(bytes(font))) & 0xFFFFFFFF)
    return bytes(font)


if __name__ == "__main__":
    OUT.write_bytes(build())
    print(f"{len(ICONS)} icons, {OUT.stat().st_size:,} bytes: {OUT}")
