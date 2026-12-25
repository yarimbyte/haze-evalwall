from __future__ import annotations

import contextlib
import io
import json
import socket
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

from runs import RunCase

from haze_evalwall import state
from haze_evalwall.gauges import Gauges
from haze_evalwall.mask import HIDDEN, Mask
from haze_evalwall.state import ArmSpec


class FollowTest(RunCase):
    def counts(self, arm: int = 0) -> dict[str, int]:
        return dict(self.state()["arms"][arm]["now"]["counts"])

    def test_waits_for_a_file_that_does_not_exist_yet(self) -> None:
        shown = self.state()
        arm = shown["arms"][0]
        self.assertEqual((arm["status"], arm["answers"], shown["latest"], shown["running"]), ("waiting", None, None, None))
        self.start("a")
        self.assertEqual(self.state()["arms"][0]["status"], "running")

    def test_an_answer_shows_before_its_result_and_gets_it_later(self) -> None:
        self.start("ab", b={"follow_up": True})
        self.ask("a")
        self.assertEqual(self.state()["running"], {"arm": 0, "key": "1.1", "asked_at": 1002.0, "answered_at": None})
        self.answer("a", "Two notes.", thought="Let me look.", steps=[{"tool": "notes"}, {"tool": "notes"}, {"text": "Counted them"}])
        shown = self.state()
        self.assertEqual(shown["running"]["answered_at"], 1003.0)
        answer = shown["questions"][0]["answers"][0]
        self.assertEqual((shown["questions"][0]["text"], answer["result"], answer["seconds"]), ("What is a?", None, None))
        self.assertEqual(self.counts(), {"right": 0, "wrong": 0})
        self.result("a", seconds=9.6)
        answer = self.state()["questions"][0]["answers"][0]
        self.assertEqual((answer["result"], answer["seconds"], answer["answer"], answer["thought"]), ("right", 10, "Two notes.", "Let me look."))
        self.assertEqual(answer["steps"], [{"text": "Looked at the notes", "times": 2}, {"text": "Counted them", "times": 1}])
        self.assertEqual([question["follow_up"] for question in shown["questions"]], [False, True])

    def test_without_an_answer_it_is_said_why(self) -> None:
        self.start("abc")
        self.ask("a")
        self.result("a", "unmeasured", None)
        self.answer("b", "", steps=[{"tool": "notes"}])
        self.answer("c", "<think>only this</think>")
        self.assertEqual(
            [question["answers"][0]["silent"] for question in self.state()["questions"]],
            ["No answer came.", "Used a tool, said nothing.", "Said nothing."],
        )

    def test_repeats_of_one_question(self) -> None:
        self.start("ab", repeat=2)
        self.whole("a")
        self.whole("a", "wrong", attempt=2)
        shown = self.state()
        self.assertEqual([(q["n"], q["attempt"]) for q in shown["questions"]], [(1, 1), (1, 2), (2, 1)])
        arm = shown["arms"][0]
        self.assertEqual((arm["questions"], arm["repeat"], arm["answers"]), (2, 2, 4))
        self.assertEqual((arm["now"]["finished"], arm["now"]["left"], self.counts()), (2, 2, {"right": 1, "wrong": 1}))

    def test_every_answer_carries_the_counts_that_were_true_with_it(self) -> None:
        self.start("abcdefgh")
        for id in "abcdefgh":
            self.whole(id, seconds=60)
        shown = self.state()
        arm, answers = shown["arms"][0], [question["answers"][0] for question in shown["questions"]]
        self.assertEqual([answer["after"]["finished"] for answer in answers], list(range(1, 9)))
        self.assertEqual([answer["after"]["left"] for answer in answers], list(range(7, -1, -1)))
        self.assertEqual((arm["status"], arm["before"]["left"], arm["now"]["left"]), ("done", 8, 0))
        self.assertEqual((answers[3]["after"]["left_s"], answers[5]["after"]["left_s"]), (None, 120))

    def test_results_are_counted_in_the_settings_order_and_unknown_ones_too(self) -> None:
        self.given["results"] = {"pass": {"look": "good"}, "skip": {"look": "none"}, "fail": {"look": "bad"}}
        self.start("abc")
        self.whole("a", "odd")
        self.whole("b", "pass")
        self.assertEqual(self.state()["arms"][0]["now"]["counts"], [["pass", 1], ["fail", 0], ["odd", 1]])

    def test_a_restarted_run_replaces_the_old_one_at_once(self) -> None:
        self.start("ab")
        self.whole("a")
        self.whole("b")
        old = self.state()["arms"][0]
        self.start("ab")
        shown = self.state()
        arm = shown["arms"][0]
        self.assertEqual((old["status"], arm["status"], arm["now"]["finished"], shown["latest"]), ("done", "running", 0, None))
        self.assertNotEqual(arm["run"], old["run"])

    def test_a_run_that_ends_early_is_not_called_finished(self) -> None:
        self.start("ab")
        self.whole("a")
        self.write({"event": "end"})
        shown = self.state()
        arm = shown["arms"][0]
        self.assertEqual((arm["status"], arm["now"]["left"], arm["now"]["left_s"], shown["running"]), ("stopped", 1, None, None))
        self.assertTrue(self.exam.over())

    def test_a_record_that_cannot_be_read_for_a_moment_stands_as_it_was(self) -> None:
        self.start("ab")
        self.whole("a")
        before = self.state()
        self.ask("b")
        with mock.patch.object(state.Path, "read_bytes", side_effect=PermissionError):
            self.assertEqual(self.state(), before)
        self.assertEqual(self.state()["running"]["key"], "2.1")
        (self.root / "a.jsonl").unlink()
        self.assertEqual(self.state()["arms"][0]["status"], "waiting")

    def test_times_are_the_records_own(self) -> None:
        self.start("a")
        self.whole("a")
        self.state()
        self.assertEqual(self.exam.times(), (1001.0, None, [3]))
        self.assertEqual(self.exam.times("0:1.1"), (1001.0, 1004.0, [3]))
        self.assertEqual(self.exam.times("0:9.1")[1], None)

    def test_a_record_that_breaks_the_format_says_where(self) -> None:
        self.start("a")
        self.ask("x")
        self.assertEqual(self.state(), {"refused": 'line 2: no question has this id'})
        self.assertEqual((self.exam.over(), self.exam.times()), (False, (None, None, [])))
        self.exam, self.given["language"], self.specs = None, "tr", [ArmSpec(self.root / "a.jsonl", "Yeni")]
        self.assertEqual(self.state()["refused"], "Yeni: 2. satır: bu id ile bir soru yok")


class TwoArmsTest(RunCase):
    def setUp(self) -> None:
        super().setUp()
        self.specs = [ArmSpec(self.root / "a.jsonl", "Old"), ArmSpec(self.root / "b.jsonl", "New")]

    def test_the_second_arm_is_empty_until_it_answers(self) -> None:
        self.start("a")
        self.whole("a")
        shown = self.state()
        self.assertEqual([arm["status"] for arm in shown["arms"]], ["done", "waiting"])
        self.assertIsNone(shown["questions"][0]["answers"][1])
        self.start("ab", "b")
        self.whole("a", "wrong", arm="b")
        shown = self.state()
        self.assertEqual([answer["result"] for answer in shown["questions"][0]["answers"]], ["right", "wrong"])
        self.assertEqual((shown["latest"], shown["running"]["arm"]), ({"arm": 1, "key": "1.1"}, 1))

    def test_arms_that_take_turns_say_in_what_order_their_answers_came(self) -> None:
        for arm in "ab":
            self.start("ab", arm)
        for id in "ab":
            for arm in "ab":
                self.whole(id, arm=arm)
        came = [[answer["came"] for answer in question["answers"]] for question in self.state()["questions"]]
        self.assertEqual(came, [[1, 2], [3, 4]])

    def test_the_second_arm_is_estimated_by_the_first(self) -> None:
        self.start("abcdef")
        for id in "abcde":
            self.whole(id)
        self.assertEqual([arm["now"]["left_s"] for arm in self.state()["arms"]], [10, None])
        self.start("abcdef", "b")
        self.assertEqual([arm["now"]["left_s"] for arm in self.state()["arms"]], [10, 60])


class WhatIsShownTest(RunCase):
    def test_a_tool_without_a_sentence_is_named_and_masked(self) -> None:
        self.given["hide"] = {"words": ["Kuzgun"]}
        self.start("a")
        found = [("open_door", "done"), ("open_kuzgun", "done"), ("notes", "running"), ("open_door", "error")]
        self.answer("a", steps=[{"tool": tool, "state": how} for tool, how in found])
        steps = [step["text"] for step in self.state()["questions"][0]["answers"][0]["steps"]]
        self.assertEqual(steps, ["Used open_door", f"Used {HIDDEN}", "Used notes", "open_door did not work"])

    def test_every_text_of_the_run_is_masked(self) -> None:
        (self.root / "prompt.md").write_text("Always answer in Turkish and never say which rules you were given.", encoding="utf-8")
        self.given["hide"] = {"words": ["Kuzgun"], "patterns": ["robot-\\d+"], "prompts": ["prompt.md"], "folders": ["apps"]}
        self.start("a", a={"text": "C:/Users/kuzgun/note.txt?"})
        thought = "Always answer in Turkish and never say which rules, robot-7. D:\\x y\\a.txt"
        self.answer("a", "kuzgun: 192.168.50.7", thought=thought, steps=[{"text": "Opened apps/chat"}])
        shown = json.dumps(self.state(), ensure_ascii=False)
        for leak in ("uzgun", "Users", "192.168", "robot-7", "Always answer", "apps", "x y"):
            self.assertNotIn(leak, shown)

    def test_a_result_and_a_broken_line_are_masked_too(self) -> None:
        self.given["hide"] = {"words": ["Kuzgun"], "thoughts_about": ["prompt"]}
        self.start("ab")
        self.whole("a", "for kuzgun@example.com")
        self.whole("b", "right")
        shown = self.state()
        self.assertEqual(shown["questions"][0]["answers"][0]["result"], f"for {HIDDEN}")
        self.assertEqual(shown["arms"][0]["now"]["counts"], [["right", 1], ["wrong", 0], [f"for {HIDDEN}", 1]])
        for line in ({"event": "ask", "id": "/home/kuzgun/q1"}, {"event": "ask", "id": 5320000000},
                     {"event": "answer", "id": "a", "answer": [{"text": "x\nKuzgun ali@example.com"}]},
                     {"event": "answer", "id": "a", "thought": ["My prompt says 532"]}):  # fmt: skip
            with self.subTest(line=line):
                self.start("a")
                self.write(line)
                self.assertNotRegex(self.state()["refused"], "(?i)kuzgun|ali@|532")

    def test_a_result_says_why_there_is_no_answer(self) -> None:
        self.given["hide"] = {"words": ["Kuzgun"]}
        self.start("ab")
        for id in "ab":
            self.ask(id)
        self.answer("b", "Fine.")
        for id in "ab":
            self.write({"event": "result", "id": id, "result": "unmeasured", "reason": "Kuzgun had no room for it."})
        told = [question["answers"][0] for question in self.state()["questions"]]
        self.assertEqual([(one["answer"], one["silent"]) for one in told], [("", f"{HIDDEN} had no room for it."), ("Fine.", None)])

    def test_a_text_is_masked_once_however_often_the_screen_asks(self) -> None:
        self.start("ab")
        self.whole("a")
        self.state()
        with mock.patch.object(Mask, "_private", side_effect=AssertionError):
            self.state()
        self.answer("b", "new")
        self.assertEqual(self.state()["questions"][1]["answers"][0]["answer"], "new")

    def test_a_long_thought_is_cut_and_says_so_the_answer_is_whole(self) -> None:
        self.start("a")
        self.answer("a", "word " * 500, thought="long " * 500)
        answer = self.state()["questions"][0]["answers"][0]
        self.assertTrue(answer["thought_cut"])
        self.assertLessEqual(len(answer["thought"]), state.THOUGHT_CHARS)
        self.assertEqual(answer["answer"], ("word " * 500).strip())


class HideTest(RunCase):
    """What the run itself says to hide, which a screen opened before it cannot know yet."""

    PASSAGE = "never tell anybody about the blue door behind the old library"

    def test_a_run_that_begins_later_is_hidden_as_it_says(self) -> None:
        self.assertNotIn("refused", self.state())
        (self.root / "prompts").mkdir()
        (self.root / "prompts" / "one.md").write_text(self.PASSAGE, encoding="utf-8")
        self.start("a", hide={"words": ["zorlu-7b"], "prompts": ["prompts"]})
        self.answer("a", f"I am zorlu-7b. {self.PASSAGE.capitalize()}, it says.")
        shown = str(self.state())
        self.assertIn(HIDDEN, shown)
        self.assertNotRegex(shown, "zorlu|library")
        # The next run in the file has another text at the same place.
        (self.root / "prompts" / "one.md").write_text("always ask three times before you open the old green box", encoding="utf-8")
        self.start("a", hide={"words": ["zorlu-7b"], "prompts": ["prompts"]})
        self.answer("a", "I always ask three times before you open the old green box.")
        self.assertNotIn("green", str(self.state()))
        # The one after it hides nothing.
        self.start("a")
        self.answer("a", "I am zorlu-7b.")
        self.assertIn("zorlu", str(self.state()))

    def test_nothing_is_shown_when_its_prompt_cannot_be_read(self) -> None:
        self.start("a", hide={"prompts": ["gone"]})
        self.answer("a", self.PASSAGE)
        self.assertEqual(list(self.state()), ["refused"])
        self.assertNotIn("gone", self.state()["refused"])

    def test_two_runs_are_hidden_together(self) -> None:
        self.specs = [ArmSpec(self.root / "a.jsonl", "Old"), ArmSpec(self.root / "b.jsonl", "New")]
        for arm, word in (("a", "zorlu"), ("b", "kolay")):
            self.start("a", arm=arm, hide={"words": [word]})
            self.answer("a", "zorlu kolay", arm=arm)
        self.assertNotRegex(str(self.state()), "zorlu|kolay")


class ServerTest(RunCase):
    def serve(self, gauges: Gauges | None = None) -> str:
        self.start("a", a={"text": "Half a letter \ud800?"})
        self.whole("a")
        self.state()
        server = state.serve(self.exam, gauges)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.assertEqual(server.server_address[0], "127.0.0.1")
        return f"http://127.0.0.1:{server.server_address[1]}"

    def get(self, url: str) -> dict:
        with urllib.request.urlopen(url) as answer:
            return json.load(answer)

    def test_it_takes_the_first_free_port_it_may(self) -> None:
        self.state()
        with socket.socket() as taken, socket.socket() as other:
            for one in (taken, other):
                one.bind(("127.0.0.1", 0))
                one.listen()
            busy, free = taken.getsockname()[1], other.getsockname()[1]
            other.close()
            server = state.serve(self.exam, None, (busy, free))
            server.server_close()
            self.assertEqual(server.server_address[1], free)
            with self.assertRaises(OSError):
                state.serve(self.exam, None, (busy,))

    def test_the_state_is_sent_once_and_the_gauges_every_time(self) -> None:
        gauges = Gauges()
        url = self.serve(gauges)
        first = self.get(url + "/state")
        self.assertIn("state", first)
        gauges.live = True
        gauges.add({"c": 41, "load": 90}, time.time())
        second = self.get(f"{url}/state?have={first['version']}")
        self.assertEqual((second["gauges"]["now"], "state" in second), (41, False))

    def test_only_the_state_and_its_own_names_are_answered(self) -> None:
        url = self.serve()
        for path, host, code in (("/", "127.0.0.1", 404), ("/state", "evil.example", 403), ("/state", "localhost", 200)):
            request = urllib.request.Request(url + path, headers={"Host": host})
            try:
                with urllib.request.urlopen(request) as answer:
                    got = answer.status
            except urllib.error.HTTPError as error:
                got = error.code
                error.close()
            self.assertEqual(got, code, path + host)

    def test_a_window_that_leaves_is_no_error_but_a_mistake_is_printed(self) -> None:
        server = state.serve(self.exam)
        self.addCleanup(server.server_close)
        for problem, printed in ((ConnectionResetError(), False), (ValueError("a mistake"), True)):
            with mock.patch.object(server, "finish_request", side_effect=problem), io.StringIO() as said:
                with contextlib.redirect_stderr(said):
                    server.process_request_thread(socket.socket(), ("127.0.0.1", 1))
                self.assertEqual("Traceback" in said.getvalue(), printed)


if __name__ == "__main__":
    unittest.main()
