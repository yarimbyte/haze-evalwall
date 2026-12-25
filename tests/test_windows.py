from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

if sys.platform != "win32":
    raise unittest.SkipTest("the two windows are Windows consoles")

from haze_evalwall import app, exchange
from haze_evalwall import window as console
from haze_evalwall.settings import make

Area, Display = console.Area, console.Display


def display(left: int, width: int, height: int, primary: bool = False) -> Display:
    """A screen with a taskbar of 48 rows."""
    return Display(Area(left, 0, width, height), Area(left, 0, width, height - 48), primary)


WIDE = display(0, 2560, 1440, True)
LEFT = display(-2560, 2560, 1440)
SMALL = display(2560, 1920, 1080)
ALL = [SMALL, WIDE, LEFT]


class PlaceTest(unittest.TestCase):
    def test_the_primary_screen_unless_another_is_named(self) -> None:
        self.assertEqual(console.choose(ALL, None), WIDE)
        self.assertEqual([console.choose(ALL, n) for n in (1, 2, 3)], [LEFT, WIDE, SMALL])
        for number in (0, 4):
            with self.assertRaises(ValueError):
                console.choose(ALL, number)

    def test_the_two_windows_share_the_whole_screen(self) -> None:
        for screen in ALL:
            one, two = console.split(screen.work)
            self.assertEqual((one.left, one.right, two.right), (screen.work.left, two.left, screen.work.right))
            self.assertEqual({one.top, two.top, one.height, two.height}, {screen.work.top, screen.work.height})
        self.assertEqual(console.split(LEFT.work)[0], (-2560, 0, 853, 1392))

    def test_the_layouts_rows_and_columns_fit_on_every_screen(self) -> None:
        for size, height in (((1920, 1080), 30), ((2560, 1440), 40), ((3840, 2160), 60), ((1024, 768), 17), ((1080, 1920), 18)):
            for area, cols in zip(console.split(Area(0, 0, *size)), (console.LEFT_COLS, console.RIGHT_COLS), strict=True):
                with self.subTest(size=size, cols=cols):
                    letter = console.letter_height(area, cols)
                    self.assertLessEqual(abs(letter - height), 1)
                    self.assertGreaterEqual(area.height // letter, console.ROWS)
                    self.assertGreaterEqual(int(area.width / (letter * console.CELL_SHAPE)), cols)

    def test_a_scaled_screen_gets_the_same_letters_in_real_pixels(self) -> None:
        self.assertEqual([console.font_size(40, dpi) for dpi in (96, 144, 192)], [40, 26, 20])
        self.assertLessEqual(console.font_size(40, 144) * 1.5, 40)

    def test_a_move_takes_the_other_window_along(self) -> None:
        told = console.split(SMALL.work)
        for moved in (0, 1):
            seen = [*told]
            seen[moved] = Area(told[moved].left + 40, told[moved].top + 30, *told[moved][2:])
            one, two = console.follow(told, (seen[0], seen[1]), ALL)
            self.assertEqual((one, two), tuple(Area(a.left + 40, a.top + 30, a.width, a.height) for a in told))

    def test_a_move_to_another_screen_lays_both_out_there(self) -> None:
        told = console.split(SMALL.work)
        self.assertEqual(console.follow(told, (Area(-2000, 100, 640, 1080), told[1]), ALL), console.split(LEFT.work))
        self.assertEqual(console.follow(told, (told[0], Area(200, 100, 1280, 1080)), ALL), console.split(WIDE.work))

    def test_a_new_size_moves_the_edge_between_them(self) -> None:
        told = console.split(SMALL.work)
        one, two = console.follow(told, (Area(2560, 0, 800, 900), told[1]), ALL)
        self.assertEqual((one, two), ((2560, 0, 800, 900), (3360, 0, 1120, 900)))
        one, two = console.follow(told, (told[0], Area(3300, 0, 1180, 700)), ALL)
        self.assertEqual((one, two), ((2560, 0, 740, 700), (3300, 0, 1180, 700)))
        one, two = console.follow(told, (Area(2560, 0, 1900, 1080), told[1]), ALL)
        self.assertEqual((one.right, two.width), (two.left, 1280))
        self.assertEqual(console.follow(told, told, ALL), told)

    def test_a_late_change_of_size_does_not_decide_where_a_moved_window_went(self) -> None:
        told = console.split(SMALL.work)
        shorter = told[0]._replace(width=told[0].width - 1)
        self.assertEqual(console.follow(told, (shorter, Area(-2000, 100, 1280, 1080)), ALL), console.split(LEFT.work))
        # On the same screen the real move is the larger difference.
        self.assertEqual(console.follow(told, (shorter, told[1]._replace(top=50)), ALL)[1], told[1]._replace(top=50))

    def test_of_two_moved_windows_the_last_one_decides(self) -> None:
        told = console.split(SMALL.work)
        seen = Area(-2000, 0, 640, 1080), Area(100, 0, 1280, 1080)
        self.assertEqual(console.follow(told, seen, ALL, 0), console.split(LEFT.work))
        self.assertEqual(console.follow(told, seen, ALL, 1), console.split(WIDE.work))


class FakeUser:
    """The window calls a console window makes, for a window that is one rectangle."""

    def __init__(self, area: Area) -> None:
        self.area, self.minimised, self.shown = area, False, 0

    def place(self, _window: int, area: Area, flags: int = 0) -> None:
        self.area = area._replace(left=self.area.left, top=self.area.top) if flags & console.SWP_NOMOVE else area

    def GetDpiForWindow(self, _window: int) -> int:
        return 96

    def ShowWindow(self, _window: int, _how: int) -> None:
        self.shown, self.minimised = self.shown + 1, False


class ConsoleWindowTest(unittest.TestCase):
    """How a window goes where the command says, with a stand-in for the window itself."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.user = FakeUser(Area(100, 100, 500, 500))
        self.window = console.ConsoleWindow.__new__(console.ConsoleWindow)
        self.window.side, self.window.cols, self.window.folder, self.window.fitted = "left", console.LEFT_COLS, self.folder, 0
        self.window._window, self.window._out, self.window._parent = 7, None, None
        self.kernel = mock.Mock()
        self.kernel.WaitForSingleObject.return_value = console.STILL_RUNNING
        for name, value in (
            ("USER", self.user), ("KERNEL", self.kernel), ("displays", lambda: ALL), ("SETTLE_S", 0),
            ("window_area", lambda _window: None if self.user.minimised else self.user.area), ("place", self.user.place),
            ("room_in", lambda _window, area: area),
        ):  # fmt: skip
            patch = mock.patch.object(console, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.window.size = lambda: (47, console.ROWS)

    def lay(self, area: Area, was: Area | None = None, seq: int = 1) -> None:
        exchange.leave(self.folder / exchange.LAYOUT, {"seq": seq, "left": [area, was]})

    def ended(self) -> dict:
        return exchange.left_there(self.folder / "left.json")

    def test_a_layout_that_cannot_be_read_is_no_news(self) -> None:
        told = console.split(SMALL.work)[0]
        self.lay(told)
        self.window.tend()
        for broken in ("", "{"):
            (self.folder / exchange.LAYOUT).write_text(broken, encoding="utf-8")
            self.window.tend()
        (self.folder / exchange.LAYOUT).unlink()
        self.window.tend()
        self.assertEqual((self.user.area, self.window.fitted), (told, 1))
        exchange.leave(self.folder / exchange.LAYOUT, {"close": True})
        with self.assertRaises(SystemExit):
            self.window.tend()

    def test_the_consoles_own_change_of_size_is_undone(self) -> None:
        told = console.split(SMALL.work)[0]
        self.lay(told)
        self.kernel.SetCurrentConsoleFontEx.side_effect = lambda *_: setattr(self.user, "area", told._replace(width=600))
        self.window.tend()
        self.assertEqual((self.user.area, self.ended()["area"]), (told, [*told]))

    def test_a_move_while_it_is_fitted_is_kept_and_reported(self) -> None:
        for gone in (Area(-2000, 50, 640, 1032), Area(2700, 60, 640, 1032)):
            with self.subTest(gone=gone):
                self.window.fitted, self.user.area = 0, Area(100, 100, 500, 500)
                self.lay(console.split(SMALL.work)[0])
                self.kernel.SetCurrentConsoleFontEx.side_effect = lambda *_, gone=gone: setattr(self.user, "area", gone)
                self.window.tend()
                self.assertEqual((self.user.area, self.ended()["area"]), (gone, [*gone]))

    def test_a_move_made_before_the_layout_was_read_is_kept(self) -> None:
        self.user.area = Area(-2000, 50, 640, 1080)
        self.lay(console.split(SMALL.work)[0], was=Area(2560, 0, 640, 1080))
        self.window.tend()
        self.assertEqual(self.user.area, Area(-2000, 50, 640, 1080))

    def test_a_window_already_moved_onto_its_new_place_still_gets_its_size(self) -> None:
        told = console.split(SMALL.work)[0]
        self.user.area = Area(told.left, told.top, 853, 1440)
        self.lay(told, was=Area(-2560, 0, 853, 1392))
        self.window.tend()
        self.assertEqual((self.user.area, self.ended()["area"]), (told, [*told]))

    def test_a_minimised_window_stays_so_and_goes_to_its_place_once_it_is_opened(self) -> None:
        one, two = console.split(SMALL.work)[0], console.split(WIDE.work)[0]
        self.lay(one)
        self.window.tend()
        self.assertEqual((self.user.shown, self.window.fitted), (1, 1))
        self.user.minimised = True
        self.lay(two, seq=2)
        self.window.tend()
        self.assertEqual((self.user.minimised, self.window.fitted, self.user.area), (True, 1, one))
        self.user.minimised = False
        self.window.tend()
        self.assertEqual((self.user.area, self.window.fitted, self.user.shown), (two, 2, 1))

    def test_one_minimised_while_it_is_fitted_is_not_opened_again(self) -> None:
        self.lay(console.split(SMALL.work)[0])
        self.window.tend()
        self.kernel.SetCurrentConsoleFontEx.side_effect = lambda *_: setattr(self.user, "minimised", True)
        self.lay(console.split(WIDE.work)[0], seq=2)
        self.window.tend()
        self.assertEqual((self.user.minimised, self.window.fitted), (True, 1))


class CommandTest(unittest.TestCase):
    def test_what_the_opening_program_has_set_is_not_taken_from_the_command(self) -> None:
        for option in ("--settings", "--name"):
            with mock.patch.object(app, "show") as shown, contextlib.redirect_stderr(io.StringIO()) as said, self.assertRaises(SystemExit):
                app.main(["run.jsonl", option, "x"], make({}))
            shown.assert_not_called()
            self.assertIn("set by the program", said.getvalue())
        with mock.patch.object(app, "show", return_value=0) as shown:
            app.main(["run.jsonl"], make({}), (1, 2))
        self.assertEqual(shown.call_args.args[-1], (1, 2))

    def test_it_closes_only_what_it_started_and_no_window_is_asked_twice(self) -> None:
        started = [mock.Mock(), mock.Mock()]
        started[1].wait.side_effect = [app.subprocess.TimeoutExpired("x", 1), 0]
        told = console.split(WIDE.work)
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(app.subprocess, "Popen", side_effect=started):
            windows = app.Windows(Path(folder), [], told)
            self.assertEqual(exchange.left_there(Path(folder) / exchange.LAYOUT)["left"], [[*told[0]], None])
            with mock.patch.object(app, "CLOSE_S", 0):
                windows.close()
            self.assertEqual(exchange.left_there(Path(folder) / exchange.LAYOUT), {"close": True})
        self.assertEqual([process.terminate.called for process in started], [False, True])

    def test_the_place_a_window_really_ended_in_is_what_a_move_is_measured_from(self) -> None:
        told = console.split(SMALL.work)
        off = told[0]._replace(width=told[0].width - 3)
        now = [off, told[1]]
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(app.subprocess, "Popen"):
            windows = app.Windows(Path(folder), [], told)

            def settle() -> None:
                for at, side in enumerate(app.SIDES):
                    exchange.leave(Path(folder) / f"{side}.json", {"window": at, "seq": windows.seq, "area": now[at]})

            def look(times: int = 6) -> None:
                for _ in range(times):
                    windows.look()

            with mock.patch.object(console, "window_area", side_effect=lambda at: now[at]), mock.patch.object(console, "displays", return_value=ALL):
                settle()
                look()
                self.assertEqual(windows.seq, 1)  # A size a little off is not a person's.
                now[0] = None  # Minimised: neither window is laid out again, and the other can still be moved.
                look()
                now[1] = told[1]._replace(top=told[1].top + 30)
                look()
                self.assertEqual(windows.seq, 1)
                now[:] = [off, told[1]]
                look()
                self.assertEqual(windows.seq, 1)
                now[1] = Area(-2000, 30, 1280, 1080)
                look()
                self.assertEqual((windows.seq, windows.told), (2, console.split(LEFT.work)))
                # Taken back to the first screen while both were on their way.
                now[:] = [console.split(LEFT.work)[0], Area(3000, 10, 1707, 1440)]
                settle()
                look()
                self.assertEqual((windows.seq, windows.told), (3, console.split(SMALL.work)))


SLEEPER = [sys.executable, "-c", "import time; print('ready', flush=True); time.sleep(60)"]


class QueryTest(unittest.TestCase):
    def test_the_query_ends_with_a_viewer_that_is_killed(self) -> None:
        script = (
            "import time; from haze_evalwall import gauges\n"
            "reader = gauges.Reader(gauges.Gauges(), 'unused', lambda: False)\n"
            f"reader.command = {SLEEPER!r}\n"
            "reader.start()\n"
            "while reader._job is None: time.sleep(0.01)\n"
            "print(reader._query.pid, flush=True); time.sleep(60)\n"
        )
        command = [sys.executable, "-c", script]
        with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as viewer:
            query = console.wintypes.HANDLE(console.KERNEL.OpenProcess(console.SYNCHRONIZE, False, int(viewer.stdout.readline())))
            self.assertEqual(console.KERNEL.WaitForSingleObject(query, 0), console.STILL_RUNNING)
            viewer.kill()
            self.assertEqual(console.KERNEL.WaitForSingleObject(query, 10000), 0)
        console.KERNEL.CloseHandle(query)


if __name__ == "__main__":
    unittest.main()
