from __future__ import annotations

import argparse
import io
import re
import time
import unittest
from typing import Any
from unittest import mock

from runs import RunCase

from haze_evalwall import screens
from haze_evalwall.drawing import MARK, Screen, cells, cut, drawable, pad
from haze_evalwall.exchange import left_there
from haze_evalwall.settings import make
from haze_evalwall.state import ArmSpec

CODES = re.compile(r"\x1b(?:\[[\d;]*[A-Za-z]|#\d)")


class Holder:
    """A window of a given size, for the drawing alone."""

    def __init__(self, cols: int, rows: int) -> None:
        self.shape, self.fitted = (cols, rows), 1

    def size(self) -> tuple[int, int]:
        return self.shape

    def tend(self) -> None:
        pass


def seen(screen: Screen) -> list[str]:
    return [CODES.sub("", line) for _, line in screen._next]


class DrawingTest(unittest.TestCase):
    def test_a_full_line_keeps_its_last_letter(self) -> None:
        out = io.StringIO()
        screen = Screen(Holder(11, 4), out)
        screen.put(0, ("#ffffff", "x" * 10 + "Z"))
        screen.big(1, ("#ffffff", "en son"))
        screen.show()
        self.assertEqual(seen(screen)[:3], ["x" * 10 + "Z", "en so", "en so"])
        # Nothing is erased after a line was written: that is what took the last letter.
        self.assertNotIn("\x1b[K", out.getvalue())
        self.assertEqual({cells(line) for line in (seen(screen)[0], seen(screen)[3])}, {11})

    def test_only_what_changed_is_written_and_everything_after_a_new_size(self) -> None:
        out, holder = io.StringIO(), Holder(20, 3)
        screen = Screen(holder, out)
        for text, expected in (("bir", True), ("bir", False), ("iki", True)):
            out.truncate(0)
            screen.clear()
            screen.put(0, ("#ffffff", text))
            screen.show()
            self.assertEqual(text in out.getvalue(), expected)
        for change in ("shape", "fitted"):
            setattr(holder, change, (30, 5) if change == "shape" else 2)
            out.truncate(0)
            screen.clear()
            screen.put(0, ("#ffffff", "iki"))
            screen.show()
            self.assertIn("\x1b[2J", out.getvalue())
            self.assertIn("\x1b[5;1H", out.getvalue())
        self.assertEqual((screen.cols, screen.rows), (30, 5))

    def test_no_character_vanishes_silently(self) -> None:
        self.assertEqual(drawable("你好 😀 ⚠\ufe0f e\u0301"), "你好 😀 ⚠ é")
        self.assertEqual(drawable("a\ue000b x\u0338"), f"a{MARK}b x{MARK}")
        self.assertEqual((cells("你好a"), cut("你好a", 3), pad("你", 3)), (5, "你", "你 "))
        lines = screens.wrap("你好" * 10, 9)
        self.assertEqual("".join(lines), "你好" * 10)
        self.assertTrue(all(cells(line) <= 9 for line in lines))


class WordsTest(unittest.TestCase):
    def test_big_letters_are_the_languages_own(self) -> None:
        self.assertEqual(screens.Words(make({"language": "tr"})).upper("ışığı düşünüyor için"), "IŞIĞI DÜŞÜNÜYOR İÇİN")
        self.assertEqual(screens.Words(make({})).upper("thinking"), "THINKING")

    def test_numbers(self) -> None:
        english, turkish = screens.Words(make({})), screens.Words(make({"language": "tr"}))
        self.assertEqual((english.percent(45.4), english.number(1.25), english.length(75)), ("45%", "1.2", "1 min 15 s"))
        self.assertEqual((turkish.percent(45.4), turkish.number(1.25), turkish.length(75)), ("%45", "1,2", "1 dk 15 sn"))
        self.assertEqual((english.seconds(0), english.seconds(3)), ("<1 s", "3 s"))

    def test_clean_wrap_and_fit(self) -> None:
        self.assertEqual(screens.clean("s\u0327ig\u0306 **koyu** \u2014 `x`"), "şiğ koyu - x")
        link = "https://www.example.com/reel/a-long-address-here/"
        lines = screens.wrap("Add to the note: " + link, 20)
        self.assertTrue(all(len(line) <= 20 for line in lines))
        self.assertIn(link, "".join(lines))
        lines = screens.fit("one two three four five six seven", 10, 2)
        self.assertEqual((len(lines), lines[-1][-3:], len(lines[-1]) <= 10), (2, "...", True))

    def test_a_result_nobody_named_has_its_own_name(self) -> None:
        self.assertEqual(screens.Words(make({})).result("odd"), ("odd", *screens.NO_LOOK))


class ScreensTest(RunCase):
    """What the two windows show of a run, from its file to the letters."""

    def setUp(self) -> None:
        super().setUp()
        self.source = screens.Source(1)
        self.args = argparse.Namespace(replay=False, question=None, still=False, only=None, think=0, pause=0)
        self.shared = self.root / "screen.json"

    def words(self) -> screens.Words:
        return screens.Words(make(self.given, self.root))

    def right(self, cols: int = 97, rows: int = 36) -> screens.Right:
        self.source.state, self.source.at = self.state(), time.time()
        return screens.Right(self.args, Screen(Holder(cols, rows), io.StringIO()), self.source, self.shared, self.words())

    def left(self, cols: int = 48, rows: int = 36) -> str:
        screen = Screen(Holder(cols, rows), io.StringIO())
        screens.Left(screen, self.shared, self.words()).draw(left_there(self.shared))
        return "\n".join(seen(screen))

    def run_of(self, repeat: int, results: list[str]) -> None:
        self.start("abcdefgh", repeat=repeat)
        order = [(id, attempt) for id in "abcdefgh" for attempt in range(1, repeat + 1)]
        for (id, attempt), result in zip(order, results, strict=False):
            self.whole(id, result, 12, attempt=attempt)
        if len(results) < len(order):
            self.ask(order[len(results)][0], attempt=order[len(results)][1])

    def test_repeats_count_answers_and_name_the_attempt(self) -> None:
        self.given["name"] = "Robot"
        self.run_of(2, ["right", "wrong", "right", "flawed", "right"])
        right = self.right()
        right.shown = 5
        asked = next(q for q in self.source.state["questions"] if q["key"] == self.source.state["running"]["key"])
        right.thinking(asked, 3)
        shown = seen(right.s)
        for part in ("QUESTION 3 / 8   attempt 2", "3 right", "1 flawed", "1 wrong", "11 answers left", "ROBOT"):
            self.assertIn(part, shown[0] + shown[1])
        # Sixteen pieces, five of them told.
        strip = next(line for _, line in right.s._next if "▄" in line)
        self.assertEqual(strip.count("▄" * 5), 16)
        right.tell()
        listed = self.left().split("QUESTIONS")[1].splitlines()[1:]
        self.assertEqual([line.split()[:2] for line in listed[:4]], [["✓×", "1"], ["✓~", "2"], ["✓►", "3"], ["4", "What"]])

    def test_every_result_is_told_in_its_own_word(self) -> None:
        self.run_of(1, ["right", "flawed", "wrong", "skipped", "unmeasured", "odd"])
        right = self.right()
        for item, word in zip(right.items(), ("RIGHT", "FLAWED", "WRONG", "SKIPPED", "NOT MEASURED", "ODD"), strict=True):
            self.assertTrue(right.answered(item, 1000))
            self.assertIn(word, "\n".join(seen(right.s)))
        self.assertNotIn("attempt", "\n".join(seen(right.s)))

    def test_the_picture_fits_every_size_in_every_language(self) -> None:
        self.run_of(2, ["right"] * 9)
        for language, listed, took in (("en", "QUESTIONS", "12 s"), ("tr", "SORULAR", "12 sn")):
            self.given["language"], self.exam = language, None
            for cols, rows in ((92, 36), (97, 36), (150, 60), (92, 40)):
                right = self.right(cols, rows)
                right.shown = 8
                right.answered(right.items()[8], 1000)
                shown = seen(right.s)
                self.assertEqual(len(shown), rows)
                self.assertTrue(shown[rows - 2].strip().endswith(took))
                right.tell()
                for size in ((46, 36), (60, 50)):
                    self.assertIn(listed, self.left(*size))

    def test_the_gauges_are_drawn(self) -> None:
        self.run_of(1, ["right"])
        numbers = {"load": 74, "card_used": 14336, "card_total": 24576, "cpu": 18, "disk_used": 61, "disk_total": 100}
        self.source.gauges = {
            "live": True, "then": False, "now": 48, "start": 38, "highest": 50, "lines": [[[0, 38], [30, 48]]],
            "load": [[-5, 70], [0, 74]], "load_highest": 91, "gauges": numbers,
        }  # fmt: skip
        self.right().tell()
        shown = self.left()
        for part in ("48°", "at the start 38°   highest 50°", "30 s ago", "74% working hard", "highest 91%", "14/24 GB", "18%", "61% full"):
            self.assertIn(part, shown)

    def test_answers_are_told_in_the_order_they_came_whatever_arm_they_are_of(self) -> None:
        self.specs = [ArmSpec(self.root / f"{arm}.jsonl", name) for arm, name in (("a", "Old"), ("b", "New"))]
        for arm in "ab":
            self.start("ab", arm)
        self.ask("a")
        right = self.right()
        with mock.patch.object(right, "thinking") as thinking:
            right.step(set())
        self.assertEqual((right.arm, thinking.call_args.args[0]["key"], right.name()), (0, "1.1", "OLD AI"))
        for id in "ab":
            for arm in "ab":
                self.whole(id, arm=arm)
        self.source.state = self.state()
        right.take()
        told = []

        def play(item: dict[str, Any], *_: float) -> None:
            told.append((right.arm, item["q"]["key"]))
            right.shown += 1

        with mock.patch.object(right, "play", side_effect=play), mock.patch.object(right, "wait"):
            closed: set[str | None] = set()
            for _ in range(6):
                right.step(closed)
        self.assertEqual(told, [(0, "1.1"), (1, "1.1"), (0, "2.1"), (1, "2.1")])
        self.assertEqual(right.between(1)[0][1], "Next: NEW AI")

    def test_while_an_answer_waits_for_its_result_the_clock_stands(self) -> None:
        self.start("ab")
        self.ask("a")
        self.now += 30
        self.answer("a")
        right = self.right()
        with mock.patch.object(right, "frame"):
            right.step(set())
        shown = "\n".join(seen(right.s))
        self.assertIn("WAITING FOR THE RESULT", shown)
        self.assertIn("00:31", shown)

    def test_a_replay_with_nothing_to_play_looks_again_when_there_is(self) -> None:
        self.args.replay = True
        self.start("ab")
        right = self.right()

        def wait(_: float, *lines: Any) -> None:
            self.assertEqual(lines[0][1], "No question is finished yet")
            self.whole("a")
            self.source.state = self.state()
            right.take()

        with mock.patch.object(right, "wait", side_effect=wait) as waited:
            right.replay()
        self.assertEqual(waited.call_count, 1)

    def test_a_run_started_again_while_an_answer_is_told_ends_the_telling(self) -> None:
        self.run_of(1, ["right", "right"])
        right = self.right()
        item = right.items()[1]
        frames = []

        def frame() -> None:
            frames.append(1)
            if len(frames) == 3:
                self.run_of(1, [])
                self.source.state = self.state()
            right.take()

        with mock.patch.object(right, "frame", side_effect=frame):
            right.renew()
            right.play(item, float("inf"), 1000.0)
            right.renew()
        self.assertEqual((len(frames), right.shown, right.untold()), (3, 0, []))

    def test_a_broken_record_and_one_not_there_yet_are_told_apart(self) -> None:
        def first_picture() -> str:
            right = self.right()
            with mock.patch.object(right, "frame", side_effect=SystemExit), self.assertRaises(SystemExit):
                right.live()
            return "\n".join(seen(right.s))

        self.assertIn("The test is about to start", first_picture())
        self.write({"event": "what"})
        shown = first_picture()
        self.assertIn("The test cannot be shown", shown)
        self.assertIn("line 1", shown)


if __name__ == "__main__":
    unittest.main()
