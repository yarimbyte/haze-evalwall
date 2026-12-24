"""What is drawn on a terminal: coloured pieces of text on lines, and only the lines that changed are written."""

from __future__ import annotations

import re
import sys
import unicodedata
from collections.abc import Iterable
from typing import Any, Protocol, TextIO

# --------------------------------------------------------------------------- letters, by the cells they take

MARK = "□"  # stands for a character that cannot be drawn: an answer never loses one silently


def drawable(text: str) -> str:
    """What the console can draw of ``text``: it finds a letter its font lacks in another font, Chinese and
    pictographs too. Only what has no picture of its own goes (joiners, variation selectors)."""
    kept = ""
    for char in unicodedata.normalize("NFC", text):
        kind = unicodedata.category(char)
        if char in "\n\t" or kind == "Zs":
            kept += "\n" if char == "\n" else " "
        elif kind in ("Cs", "Co", "Cn", "Me") or (kind == "Mn" and not 0xFE00 <= ord(char) <= 0xFE0F):
            kept += MARK
        elif kind not in ("Cc", "Cf", "Mn", "Zl", "Zp"):
            kept += char
    return kept


def clean(text: str | None) -> str:
    """The text as it is drawn: without its markdown marks and with one kind of dash."""
    text = drawable(text or "").replace("\u2014", "-").replace("\u2013", "-").replace("`", "")
    text = re.sub(r"\*\*|__", "", text)
    text = re.sub(r"(?m)^\s*#+\s+", "", text)
    return re.sub(r" +", " ", text).strip()


def cells(text: str) -> int:
    return len(text) if text.isascii() else sum(2 if unicodedata.east_asian_width(char) in "WF" else 1 for char in text)


def cut(text: str, room: int) -> str:
    """The beginning of ``text`` that fits in ``room`` cells."""
    if cells(text) <= room:
        return text
    at = 0
    while (room := room - cells(text[at])) >= 0:
        at += 1
    return text[:at]


def pad(text: str, room: int) -> str:
    return text + " " * (room - cells(text))


# --------------------------------------------------------------------------- drawing

Piece = tuple[str, str]  # a colour and what is written in it
# A full block is drawn as a coloured cell: the letter itself leaves a dark seam between two rows.
FULL = re.compile("█+")
NORMAL, UPPER_HALF, LOWER_HALF = "\x1b#5", "\x1b#3", "\x1b#4"


def rgb(color: str) -> str:
    return f"\x1b[0;38;2;{int(color[1:3], 16)};{int(color[3:5], 16)};{int(color[5:], 16)}m"


class Holder(Protocol):
    fitted: int

    def size(self) -> tuple[int, int]: ...

    def tend(self) -> None: ...


class Screen:
    """Lines of coloured pieces; only the lines that changed are written. ``big`` draws one at twice the size, over
    two rows and half the columns. Every line is written to its last column, so nothing is ever erased."""

    def __init__(self, window: Holder, out: TextIO | None = None) -> None:
        self.window, self.out = window, out or sys.stdout
        self.cols = self.rows = 0
        self._stands: tuple[Any, ...] = ()
        self._drawn: list[tuple[str, str] | None] = []
        self.clear()

    def clear(self) -> None:
        """Begins a picture, in the size the window has now."""
        stands = (*self.window.size(), self.window.fitted)
        if stands != self._stands:
            self._stands = stands
            self.cols, self.rows = stands[:2]
            self._drawn = [None] * self.rows
            self.out.write("\x1b[0m\x1b[2J")
        self._next = [(NORMAL, " " * self.cols)] * self.rows

    def _line(self, pieces: Iterable[Piece], width: int) -> str:
        said, room = "", width
        for color, text in pieces:
            text = cut(text, room)
            room -= cells(text)
            said += rgb(color) + FULL.sub(lambda run: f"\x1b[7m{' ' * len(run[0])}\x1b[27m", text)
        return said + "\x1b[0m" + " " * room

    def put(self, row: int, *pieces: Piece) -> None:
        if 0 <= row < self.rows:
            self._next[row] = (NORMAL, self._line(pieces, self.cols))

    def big(self, row: int, *pieces: Piece) -> None:
        if 0 <= row < self.rows - 1:
            line = self._line(pieces, self.cols // 2)
            self._next[row], self._next[row + 1] = (UPPER_HALF, line), (LOWER_HALF, line)

    def show(self) -> None:
        out = ""
        for row, line in enumerate(self._next):
            before = self._drawn[row]
            if line != before:
                # A line that changes its size leaves nothing of the other size behind.
                blank = "\x1b[0m\x1b[2K" if before is None or before[0] != line[0] else ""
                out += f"\x1b[{row + 1};1H{blank}{line[0]}{line[1]}"
                self._drawn[row] = line
        if out:
            self.out.write("\x1b[?25l" + out)
            self.out.flush()
        self.window.tend()
