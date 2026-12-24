"""Two framed console windows that share a screen: where they go and how they follow a person's hand.

Windows only. Every place and size is in real pixels and read from Windows, per screen: nothing here knows a screen.
A window's place is the one a person sees: Windows' own includes an invisible edge around the frame.
"""

from __future__ import annotations

import ctypes
import msvcrt
import sys
import time
from ctypes import wintypes
from pathlib import Path
from typing import NamedTuple

from .exchange import LAYOUT, leave, left_there

# The layout is drawn for this many rows, and for at least this many columns: the font follows from them.
ROWS = 36
LEFT_COLS, RIGHT_COLS = 46, 92
FACE = "Cascadia Mono"
CELL_SHAPE = 13 / 30  # a letter's width by its height in that font
SETTLE_S = 0.05


class Area(NamedTuple):
    left: int
    top: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.left + self.width


class Display(NamedTuple):
    area: Area
    work: Area  # without the taskbar
    primary: bool


# --------------------------------------------------------------------------- where the two windows go


def choose(displays: list[Display], number: int | None) -> Display:
    """The screen a person means: the primary one, or the ``number``-th from the left."""
    ordered = sorted(displays, key=lambda display: display.area[:2])
    if number is None:
        return next((display for display in ordered if display.primary), ordered[0])
    if not 1 <= number <= len(ordered):
        raise ValueError(f"there are {len(ordered)} screens, numbered from the left")
    return ordered[number - 1]


def split(area: Area) -> tuple[Area, Area]:
    """The screen shared by the two windows: a third and the rest, with nothing between them."""
    third = area.width // 3
    return Area(area.left, area.top, third, area.height), Area(area.left + third, area.top, area.width - third, area.height)


def screen_of(area: Area, displays: list[Display]) -> Display | None:
    x, y = area.left + area.width // 2, area.top + area.height // 2
    inside = (d for d in displays if 0 <= x - d.area.left < d.area.width and 0 <= y - d.area.top < d.area.height)
    return next(inside, None)


def follow(old: tuple[Area, Area], seen: tuple[Area, Area], displays: list[Display], latest: int | None = None) -> tuple[Area, Area]:
    """Where both windows belong once a person has moved or resized one of them: on another screen they share that
    one, a move takes the other along, and a new size moves the edge between them.

    Both can differ, for a console may still change its size a little by itself, or both were moved. Then the one
    moved last (``latest``) decides, else one that went to another screen, else the one further from its place."""
    differ = [side for side in (0, 1) if seen[side] != old[side]]
    if not differ:
        return old

    def weight(side: int) -> tuple[bool, bool, int]:
        far = sum(abs(a - b) for a, b in zip(seen[side], old[side], strict=True))
        return side == latest, screen_of(seen[side], displays) != screen_of(old[side], displays), far

    moved = max(differ, key=weight)
    was, new, other = old[moved], seen[moved], old[1 - moved]
    screen = screen_of(new, displays)
    if screen and screen != screen_of(was, displays):
        return split(screen.work)
    if new[2:] == was[2:]:
        beside = Area(other.left + new.left - was.left, other.top + new.top - was.top, other.width, other.height)
    elif moved == 0:
        # The far edge stays where it was, unless that would leave the other window no room.
        width = other.right - new.right
        beside = Area(new.right, new.top, width if width >= other.width // 3 else other.width, new.height)
    else:
        width = new.left - other.left
        width = width if width >= other.width // 3 else other.width
        beside = Area(new.left - width, new.top, width, new.height)
    return (new, beside) if moved == 0 else (beside, new)


def letter_height(area: Area, cols: int) -> int:
    """The font's height in pixels at which the layout's rows, and at least ``cols`` columns, fit in ``area``."""
    return max(5, min(area.height // ROWS, int(area.width / cols / CELL_SHAPE)))


def font_size(pixels: int, dpi: int) -> int:
    """The console takes a size for an unscaled screen and scales it itself."""
    return max(5, pixels * 96 // dpi)


# --------------------------------------------------------------------------- Windows


class Font(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.ULONG), ("index", wintypes.DWORD), ("x", ctypes.c_short), ("y", ctypes.c_short),
        ("family", wintypes.UINT), ("weight", wintypes.UINT), ("face", ctypes.c_wchar * 32),
    ]  # fmt: skip


class BufferInfo(ctypes.Structure):
    _fields_ = [
        ("size", wintypes._COORD), ("cursor", wintypes._COORD), ("attributes", wintypes.WORD),
        ("view", wintypes.SMALL_RECT), ("largest", wintypes._COORD),
    ]  # fmt: skip


class MonitorInfo(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("whole", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


KERNEL, USER = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("user32", use_last_error=True)
DWM = ctypes.WinDLL("dwmapi")
MONITOR_CALL = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.c_void_p, wintypes.LPARAM)
KERNEL.GetStdHandle.restype = wintypes.HANDLE
KERNEL.GetConsoleWindow.restype = wintypes.HWND
KERNEL.OpenProcess.restype = wintypes.HANDLE
KERNEL.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
KERNEL.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
KERNEL.SetConsoleTitleW.argtypes = [wintypes.LPCWSTR]
KERNEL.SetCurrentConsoleFontEx.argtypes = [wintypes.HANDLE, wintypes.BOOL, ctypes.c_void_p]
KERNEL.GetConsoleScreenBufferInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
USER.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
USER.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
USER.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
USER.GetWindowRect.argtypes = [wintypes.HWND, ctypes.c_void_p]
USER.GetClientRect.argtypes = [wintypes.HWND, ctypes.c_void_p]
DWM.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
USER.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
USER.IsIconic.argtypes = [wintypes.HWND]
USER.GetDpiForWindow.argtypes = [wintypes.HWND]
USER.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.c_void_p]
USER.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.c_void_p, MONITOR_CALL, wintypes.LPARAM]
USER.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]

SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED = 0x2, 0x4, 0x10, 0x20
SWP_NOSENDCHANGING = 0x400  # the console's own say on its size
PLACE = SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED | SWP_NOSENDCHANGING
# The frame stays, without what has no use here: a scrollbar, and a maximise button, which would lay one window over
# the other.
GWL_STYLE, NOT_WANTED = -16, 0x00200000 | 0x00010000
SEEN_BOUNDS = 9  # DWMWA_EXTENDED_FRAME_BOUNDS
SW_SHOWNOACTIVATE = 4
SYNCHRONIZE, STILL_RUNNING = 0x100000, 0x102


def real_pixels() -> None:
    """This process sees each screen's own pixels, not ones scaled for it."""
    USER.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))


def area_of(rect: wintypes.RECT) -> Area:
    return Area(rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)


def displays() -> list[Display]:
    found: list[Display] = []

    def one(monitor: int, _dc: int, _rect: int, _data: int) -> bool:
        info = MonitorInfo(ctypes.sizeof(MonitorInfo))
        if USER.GetMonitorInfoW(monitor, ctypes.byref(info)):
            found.append(Display(area_of(info.whole), area_of(info.work), bool(info.flags & 1)))
        return True

    USER.EnumDisplayMonitors(None, None, MONITOR_CALL(one), 0)
    return found


def window_area(window: int) -> Area | None:
    """Where a person sees a window; ``None`` when it is gone or minimised."""
    rect = wintypes.RECT()
    if USER.IsIconic(window) or DWM.DwmGetWindowAttribute(window, SEEN_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect)):
        return None
    return area_of(rect)


def place(window: int, area: Area, flags: int = 0) -> None:
    """Puts what a person sees of the window onto ``area``."""
    whole, seen = wintypes.RECT(), window_area(window)
    if seen is None or not USER.GetWindowRect(window, ctypes.byref(whole)):
        return
    left, top = seen.left - whole.left, seen.top - whole.top
    wider, higher = whole.right - whole.left - seen.width, whole.bottom - whole.top - seen.height
    USER.SetWindowPos(window, None, area.left - left, area.top - top, area.width + wider, area.height + higher, PLACE | flags)


def room_in(window: int, area: Area) -> Area:
    """What the frame leaves of ``area`` for the letters."""
    inside, seen = wintypes.RECT(), window_area(window)
    if seen is None or not USER.GetClientRect(window, ctypes.byref(inside)):
        return area
    return area._replace(width=area.width - seen.width + inside.right, height=area.height - seen.height + inside.bottom)


class ConsoleWindow:
    """This process's own console: placed where the command says, and closed with it or with Esc."""

    def __init__(self, side: str, cols: int, title: str, folder: Path, parent: int) -> None:
        self.side, self.cols, self.folder = side, cols, folder
        self.fitted = 0  # which layout it stands in; the screen is drawn anew after each
        self._parent = wintypes.HANDLE(KERNEL.OpenProcess(SYNCHRONIZE, False, parent))
        self._out = wintypes.HANDLE(KERNEL.GetStdHandle(-11))
        self._window = KERNEL.GetConsoleWindow()
        KERNEL.SetConsoleTitleW(title)
        # No text selection: a click on the window would freeze it.
        KERNEL.SetConsoleMode(wintypes.HANDLE(KERNEL.GetStdHandle(-10)), 0x0080)
        # Escape sequences, and no wrapping at the last column.
        KERNEL.SetConsoleMode(self._out, 0x0001 | 0x0004 | 0x0008)
        # The second screen buffer has no history, so no scrollbar; its size follows the window's.
        sys.stdout.write("\x1b[?1049h\x1b]11;rgb:00/00/00\x07\x1b[?25l\x1b[2J")
        sys.stdout.flush()
        USER.SetWindowLongW(self._window, GWL_STYLE, USER.GetWindowLongW(self._window, GWL_STYLE) & ~NOT_WANTED)

    def size(self) -> tuple[int, int]:
        info = BufferInfo()
        KERNEL.GetConsoleScreenBufferInfo(self._out, ctypes.byref(info))
        view = info.view
        return max(1, view.Right - view.Left + 1), max(1, view.Bottom - view.Top + 1)

    def tend(self) -> None:
        """Called with every picture: closes when asked, and goes where the command says."""
        while msvcrt.kbhit():
            if msvcrt.getwch() == "\x1b":
                raise SystemExit
        layout = left_there(self.folder / LAYOUT)
        if (layout and layout.get("close")) or KERNEL.WaitForSingleObject(self._parent, 0) != STILL_RUNNING:
            raise SystemExit
        # One that cannot be read just now is no news: the window stays as it is.
        if layout and layout["seq"] != self.fitted:
            area, was = layout[self.side]
            if window_area(self._window) is None:
                return  # Minimised: it goes there once a person has opened it again.
            self._fit(Area(*area), was and Area(*was))
            if (ended_in := window_area(self._window)) is None:
                return
            if not self.fitted:
                # Only the first time: this would also open a window that was minimised meanwhile.
                USER.ShowWindow(self._window, SW_SHOWNOACTIVATE)
            self.fitted = layout["seq"]
            ended = {"window": self._window, "seq": self.fitted, "area": ended_in}
            while not leave(self.folder / f"{self.side}.json", ended):
                time.sleep(SETTLE_S)

    def _fit(self, area: Area, was: Area | None) -> None:
        """Goes to ``area`` once. A person's move from then on, or one made before this was read, is left as it is
        for the command to see; moved right onto its new place, it still needs the size."""
        here = window_area(self._window)
        if was and here and here[:2] not in (was[:2], area[:2]):
            return
        # On its screen first: the font's pixels and the frame's follow the screen the window is on.
        place(self._window, area)
        place(self._window, area)
        height = letter_height(room_in(self._window, area), self.cols)
        while self._keep_size(area):
            font = Font(ctypes.sizeof(Font), 0, 0, font_size(height, USER.GetDpiForWindow(self._window)), 54, 400, FACE)
            KERNEL.SetCurrentConsoleFontEx(self._out, False, ctypes.byref(font))
            # What the console made of it decides, not the sum above: a scaled screen rounds a letter up.
            if not self._keep_size(area) or self.size()[1] >= ROWS or height <= 5:
                return
            height -= 1

    def _keep_size(self, area: Area) -> bool:
        """A new font makes the console resize its window a moment later: its size is held until it stays. False once
        the window is on another screen, or minimised: it has a size of its own there."""
        still, everywhere = 0, displays()
        for _ in range(40):
            here = window_area(self._window)
            if here is None or screen_of(here, everywhere) != screen_of(area, everywhere):
                return False
            if here[2:] != area[2:]:
                place(self._window, area, SWP_NOMOVE)
                still = 0
            still += 1
            if still > 4:
                break
            time.sleep(SETTLE_S)
        return True
