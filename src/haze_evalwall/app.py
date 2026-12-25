"""The command: opens the two windows of a test on one screen, and closes only them."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import example, gauges, screens, settings, state
from .exchange import LAYOUT, SETTINGS, leave, left_there

if TYPE_CHECKING:
    from .window import Area

SIDES = ("left", "right")
LOOK_S = 0.2
STILL = 3  # looks at one place before a move counts as finished
CLOSE_S = 5


class Windows:
    """The two windows of this command, by the processes it started itself."""

    def __init__(self, folder: Path, arguments: list[str], told: tuple[Area, Area]) -> None:
        self.folder, self.seq = folder, 0
        self._still = 0
        self._last: Any = None  # where both were at the last look
        self._moved: int | None = None  # which of them was moved last
        self.lay(told)
        # They show themselves once they stand in their place. A console opened hidden is the plain console window,
        # whatever the default terminal is, and does not take the focus (one started by conhost.exe does).
        hidden = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=0)
        self.started = [
            subprocess.Popen(
                [sys.executable, "-P", "-X", "utf8", "-m", screens.__name__, side, "--folder", str(folder), *arguments],
                startupinfo=hidden, creationflags=subprocess.CREATE_NEW_CONSOLE,
            )
            for side in SIDES
        ]  # fmt: skip

    def lay(self, told: tuple[Area, Area], was: Any = (None, None)) -> None:
        self.told, self.seq = told, self.seq + 1
        self._last, self._moved = None, None
        sides = {side: [area, before] for side, area, before in zip(SIDES, told, was, strict=True)}
        while not leave(self.folder / LAYOUT, {"seq": self.seq, **sides}):
            time.sleep(0.02)

    def open(self) -> bool:
        return all(process.poll() is None for process in self.started)

    def look(self) -> None:
        """Lays both out again once a person has moved or resized one."""
        from . import window

        one, two = (left_there(self.folder / f"{side}.json") for side in SIDES)
        if one is None or two is None or one["seq"] != self.seq or two["seq"] != self.seq:
            return  # Still going to their place.
        first, second = window.window_area(one["window"]), window.window_area(two["window"])
        if first is None or second is None:
            return  # One is minimised: it is left alone, and follows once it is open again.
        seen = first, second
        if self._last:
            moved = [side for side in (0, 1) if seen[side][:2] != self._last[side][:2]]
            self._moved = moved[0] if len(moved) == 1 else None if moved else self._moved
        self._still = self._still + 1 if seen == self._last else 0
        self._last = seen
        # A console may end in a size a little off, which is no person's doing. It never moves by itself: a window
        # that ended in another place than it was sent to was moved on the way.
        stood = window.Area(*self.told[0][:2], *one["area"][2:]), window.Area(*self.told[1][:2], *two["area"][2:])
        if seen != stood and self._still >= STILL:
            self.lay(window.follow(stood, seen, window.displays(), self._moved), seen)

    def close(self) -> None:
        until = time.time() + CLOSE_S
        while not leave(self.folder / LAYOUT, {"close": True}) and time.time() < until:
            time.sleep(0.02)
        for process in self.started:
            try:
                process.wait(max(0.1, until - time.time()))
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait()

    def errors(self) -> str:
        reports = [self.folder / f"{side}-error.txt" for side in SIDES]
        return "\n".join(report.read_text(encoding="utf-8") for report in reports if report.is_file())


def arguments() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="haze-evalwall", description="Watch the test of your own AI while it runs, or play a finished one again.")
    parser.add_argument("run", type=Path, nargs="?", help="the test's record, a file of one JSON object a line; it need not be there yet")
    parser.add_argument(
        "--arm", nargs=2, action="append", default=[], metavar=("NAME", "RUN"), help="twice, to compare two tests: a name and its record"
    )
    parser.add_argument("--example", action="store_true", help="a made-up test, to see the screen")
    parser.add_argument("--settings", type=Path, metavar="FILE", help="a TOML file with names, texts and what to hide")
    parser.add_argument("--language", choices=settings.languages(), help="the language of the screen (en)")
    parser.add_argument("--name", help="what your AI is called on the screen")
    parser.add_argument("--screen", type=int, metavar="N", help="the N-th screen from the left; the primary one without it")
    parser.add_argument("--gauges-ssh", metavar="HOST", help="read the gauges of the AI's Linux computer over this SSH alias (NVIDIA)")
    parser.add_argument("--gauges-file", type=Path, metavar="FILE", help="keep the readings here; without --gauges-ssh, show the kept ones")
    parser.add_argument("--replay", action="store_true", help="play the finished answers again")
    screens.add_arguments(parser)
    return parser


def main(argv: list[str] | None = None, given: settings.Settings | None = None, ports: Iterable[int] = (0,)) -> int:
    """``given``: a program's own settings, in the place of a settings file. ``ports``: the ports of this computer the
    two windows may get their data from, the first free one; 0 is any."""
    parser = arguments()
    args = parser.parse_args(argv)
    if sum((args.run is not None, bool(args.arm), args.example)) != 1:
        parser.error("give the test's record, or two with --arm, or --example")
    if len(args.arm) > 2:
        parser.error("at most two arms")
    if args.still and not args.question:
        parser.error("--still wants a --question")
    again = args.replay or args.question
    if args.only and not (again and len(args.arm) == 2):
        parser.error("--only wants two arms and --replay or --question")
    if args.example and (args.replay or args.question or args.gauges_ssh or args.gauges_file):
        parser.error("--example only runs live")
    if (args.gauges_ssh or "").startswith("-"):
        parser.error("--gauges-ssh wants a host alias")
    for path in [Path(run) for _, run in args.arm] or [args.run]:
        if again and not path.is_file():
            parser.error(f"{path} is not there, so there is nothing to play again")
    if given and (args.settings or args.language or args.name):
        parser.error("--settings, --language and --name are set by the program that opened the screen")
    try:
        chosen = given or settings.load(args.settings, args.language, args.name)
    except settings.SettingsError as problem:
        parser.error(str(problem))
    if sys.platform != "win32":
        parser.error("the two windows need Windows; a record can be written on any system")
    return show(parser, args, chosen, ports)


def show(parser: argparse.ArgumentParser, args: argparse.Namespace, chosen: settings.Settings, ports: Iterable[int]) -> int:
    from . import window

    window.real_pixels()
    try:
        screen = window.choose(window.displays(), args.screen)
    except ValueError as problem:
        parser.error(str(problem))
    with tempfile.TemporaryDirectory(prefix=f"{__package__}-", ignore_cleanup_errors=True) as name:
        folder = Path(name)
        specs = [state.ArmSpec(Path(path), arm) for arm, path in args.arm] or [state.ArmSpec(args.run or folder / "example.jsonl")]
        meters = gauges.Gauges(args.gauges_file) if args.gauges_ssh or args.gauges_file else None
        if args.example:
            chosen.tools = {**example.TOOLS.get(chosen.language, example.TOOLS["en"]), **chosen.tools}
            meters = example.begin(specs[0].path, chosen.language)
        exam = state.Exam(specs, chosen)
        if refused := exam.state().get("refused"):
            print(refused, file=sys.stderr)
            return 1
        try:
            server = state.serve(exam, meters, ports)
        except OSError as problem:
            parser.error(str(problem))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        reader = gauges.Reader(meters, args.gauges_ssh, exam.over) if meters and args.gauges_ssh else None
        if reader:
            reader.start()
        (folder / SETTINGS).write_text(chosen.for_screens(), encoding="utf-8")
        passed = ["--parent", str(os.getpid()), "--state-port", str(server.server_address[1])]
        passed += ["--think", str(args.think), "--pause", str(args.pause)]
        passed += [f"--{name}" for name in ("replay", "still") if getattr(args, name)]
        passed += [part for name in ("question", "only") if getattr(args, name) for part in (f"--{name}", str(getattr(args, name)))]
        windows = Windows(folder, passed, window.split(screen.work))
        print("Close a window, or press Esc in it or Ctrl+C here: both close.", flush=True)
        try:
            while windows.open():
                windows.look()
                time.sleep(LOOK_S)
        except KeyboardInterrupt:
            pass
        finally:
            windows.close()
            server.shutdown()
            if reader:
                reader.stop()
            server.server_close()
        if errors := windows.errors():
            print(errors, file=sys.stderr)
            return 1
    return 0
