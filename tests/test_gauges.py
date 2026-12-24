from __future__ import annotations

import subprocess
import sys
import tempfile
import threading
import time
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

from haze_evalwall import gauges


class GaugesTest(unittest.TestCase):
    LINE = "45, 90, 1000, 2000, {busy}, {ticks}, 800, 200, {read}, 0, 30, 100\n"

    def test_a_line_is_numbers_and_rates_need_two(self) -> None:
        lines = gauges.Lines()
        first = lines.read(self.LINE.format(busy=10, ticks=100, read=0), 0.0)
        self.assertEqual((first["c"], first["load"], first["mem_used"], "cpu" in first), (45, 90, 600, False))
        second = lines.read(self.LINE.format(busy=60, ticks=200, read=2000), 5.0)
        self.assertEqual((second["cpu"], second["disk_read"]), (50, 204800))
        self.assertIsNone(lines.read("no such file\n", 6.0))

    def test_a_replay_shows_the_kept_readings_of_that_moment(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            keep = Path(folder) / "readings.jsonl"
            kept = gauges.Gauges(keep)
            for at, degrees in ((1000, 40), (1005, 50), (1010, 70)):
                kept.add({"c": degrees}, at)
            again = gauges.Gauges(keep).state(1000, 1006)
        self.assertEqual((again["now"], again["start"], again["highest"], again["then"]), (50, 40, 50, True))
        self.assertIsNone(gauges.Gauges().state(None))


SLEEPER = [sys.executable, "-c", "import time; print('ready', flush=True); time.sleep(60)"]


class ReaderTest(unittest.TestCase):
    """With a harmless local process in the place of the connection."""

    def reader(self, over: Callable[[], bool] = lambda: False) -> gauges.Reader:
        reader = gauges.Reader(gauges.Gauges(), "unused", over)
        reader.command = SLEEPER
        return reader

    def test_stop_ends_the_query_and_waits_for_the_thread(self) -> None:
        reader = self.reader()
        reader.start()
        until = time.time() + 20
        while reader._query is None and time.time() < until:
            time.sleep(0.01)
        reader.stop()
        self.assertFalse(reader.is_alive())
        self.assertIsNotNone(reader._query.poll())

    def test_nothing_is_asked_while_the_test_is_over_and_again_with_the_next_one(self) -> None:
        over = threading.Event()
        over.set()
        reader = self.reader(over.is_set)
        self.addCleanup(reader.stop)

        def soon(true: Callable[[], bool]) -> bool:
            until = time.time() + 20
            while not true() and time.time() < until:
                time.sleep(0.01)
            return true()

        with mock.patch.object(gauges, "RETRY_S", 0):
            reader.start()
            time.sleep(1.2)
            self.assertEqual((reader._query, reader.gauges.live), (None, False))
            over.clear()
            self.assertTrue(soon(lambda: reader._query is not None and reader.gauges.live))
            first = reader._query
            over.set()
            self.assertTrue(soon(lambda: first.poll() is not None and not reader.gauges.live))
            over.clear()
            self.assertTrue(soon(lambda: reader._query is not first))

    def test_a_query_being_begun_when_stop_comes_is_ended_too(self) -> None:
        reader, real, begun, stopper = self.reader(), subprocess.Popen, [], []

        def begin(*args: object, **more: object) -> subprocess.Popen:
            stopper.append(threading.Thread(target=reader.stop))
            stopper[0].start()
            self.assertTrue(reader._stop_asked.wait(10))
            begun.append(real(*args, **more))
            return begun[0]

        with mock.patch.object(gauges.subprocess, "Popen", side_effect=begin):
            reader.start()
            reader.join(20)
        stopper[0].join(20)
        self.assertEqual((reader.is_alive(), stopper[0].is_alive(), len(begun)), (False, False, 1))
        self.assertIsNotNone(begun[0].poll())
        self.assertIsNone(reader._begin())


if __name__ == "__main__":
    unittest.main()
