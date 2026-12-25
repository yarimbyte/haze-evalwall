from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from haze_evalwall import Record
from haze_evalwall.record import Answer, FormatError, parse

QUESTIONS = [{"id": "a", "text": "One?"}, {"id": "b", "text": "Two?", "follow_up": True}]
START = {"event": "start", "at": 1000, "format": 1, "questions": QUESTIONS}


def text(*lines: dict | str) -> str:
    return "".join((line if isinstance(line, str) else json.dumps(line)) + "\n" for line in lines)


class ReadTest(unittest.TestCase):
    def refused(self, *lines: dict | str) -> FormatError:
        with self.assertRaises(FormatError) as caught:
            parse(text(*lines))
        return caught.exception

    def test_the_smallest_record(self) -> None:
        run = parse(text(START, {"event": "ask", "at": 1001, "id": "a"}, {"event": "result", "at": 1002, "id": "a", "result": "right"}))
        self.assertEqual((run.repeat, run.asked, run.results["a", 1].result, run.results["a", 1].seconds), (1, {}, "right", None))
        self.assertEqual([question.follow_up for question in run.questions], [False, True])

    def test_nothing_yet(self) -> None:
        self.assertIsNone(parse(""))
        self.assertIsNone(parse("\n"))
        self.assertIsNone(parse(text(START)[:-1]))  # still being written

    def test_a_line_still_being_written_is_left_for_later(self) -> None:
        whole = text(START, {"event": "ask", "at": 1, "id": "a"})
        for cut in (1, 10):
            self.assertEqual(parse(whole[:-cut]).asked, {})
        self.assertEqual(parse(whole).asked, {("a", 1): 1})

    def test_the_last_start_is_the_run(self) -> None:
        first = parse(text(START, {"event": "result", "at": 1, "id": "a", "result": "right"}))
        again = parse(text(START, {"event": "result", "at": 1, "id": "a", "result": "right"}, START))
        self.assertEqual((len(first.results), len(again.results)), (1, 0))
        self.assertNotEqual(first.name, again.name)

    def test_a_result_ends_only_its_own_question(self) -> None:
        asks = [{"event": "ask", "at": at, "id": id} for at, id in enumerate("ab")]
        for id, still in (("a", {("b", 1): 1}), ("b", {("a", 1): 0})):
            run = parse(text(START, *asks, {"event": "result", "at": 2, "id": id, "result": "right"}))
            self.assertEqual(run.asked, still)

    def test_a_question_asked_once_more_has_no_answer_yet(self) -> None:
        ask, answer = {"event": "ask", "at": 1, "id": "a"}, {"event": "answer", "at": 5, "id": "a"}
        run = parse(text(START, ask, answer, {**ask, "at": 6}))
        self.assertEqual((run.asked, run.answers), ({("a", 1): 6}, {}))

    def test_a_mistake_in_an_earlier_run_ends_with_it(self) -> None:
        wrong = {"event": "ask", "at": 1, "id": "c"}
        for before in ((START, wrong), (START, '{"event": "ans'), (wrong,)):
            self.assertEqual(parse(text(*before, START)).results, {})
        self.assertEqual(self.refused(START, wrong, START, START, wrong, "x").about["line"], 5)
        self.assertEqual(self.refused(START, wrong, {**START, "format": 2}).about["line"], 2)

    def test_fields_it_does_not_know_are_left_alone(self) -> None:
        self.assertIsNotNone(parse(text({**START, "model": "x"}, {"event": "end", "at": 2, "why": []})))

    def test_what_is_wrong_is_said_with_its_line(self) -> None:
        ask = {"event": "ask", "at": 1, "id": "a"}
        for lines, code, field in (
            (("no json",), "not_json", None), (("[1]",), "not_json", None), ((ask,), "no_start", None),
            (({"at": 1},), "missing", "event"), (({**START, "at": None},), "missing", "at"),
            (({**START, "format": 2},), "wrong", "format"), (({**START, "questions": []},), "wrong", "questions"),
            (({**START, "repeat": 0},), "wrong", "repeat"), (({**START, "questions": [{"id": 1, "text": "x"}]},), "wrong", "id"),
            (({**START, "questions": QUESTIONS * 2},), "twice", None),
            ((START, {**ask, "event": "asked"}), "wrong", "event"), ((START, {**ask, "id": "c"}), "unknown_id", None),
            ((START, {**ask, "attempt": 2}), "wrong", "attempt"), ((START, {**ask, "attempt": True}), "wrong", "attempt"),
            ((START, {"event": "result", "at": 1, "id": "a"}), "missing", "result"),
            ((START, {"event": "result", "at": 1, "id": "a", "result": "x", "seconds": -1}), "wrong", "seconds"),
            ((START, '{"event": "result", "at": 1, "id": "a", "result": "x", "seconds": NaN}'), "not_json", None),
            ((START, *[{"event": "result", "at": 1, "id": "a", "result": "x"}] * 2), "again", None),
            ((START, {"event": "answer", "at": 1, "id": "a", "steps": [{"tool": "x", "state": "ok"}]}), "wrong", "state"),
            ((START, {"event": "answer", "at": 1, "id": "a", "steps": [{}]}), "missing", "tool"),
        ):  # fmt: skip
            with self.subTest(lines=lines):
                problem = self.refused(*lines)
                self.assertEqual((problem.code, problem.about["line"], problem.about.get("field")), (code, len(lines), field))


class WriteTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "new" / "run.jsonl"

    def test_what_is_written_is_read_back(self) -> None:
        with Record(self.path, QUESTIONS, repeat=2) as record:
            record.ask("a", 2)
            record.answer("a", "Yes, ğ.", "Hm.", [{"tool": "notes"}, {"text": "Counted"}], attempt=2)
            record.result("a", "right", attempt=2)
            record.result("b", "wrong", 1.26, reason="Time was up.")
        run = parse(self.path.read_text(encoding="utf-8"))
        steps = [{"tool": "notes", "state": "done"}, {"text": "Counted"}]
        self.assertEqual(run.answers, {("a", 2): Answer("Yes, ğ.", "Hm.", steps, run.answers["a", 2].at)})
        self.assertEqual((run.results["a", 2].seconds, run.results["b", 1].seconds), (0.0, 1.3))
        self.assertEqual((run.results["a", 2].reason, run.results["b", 1].reason), ("", "Time was up."))
        self.assertIsNotNone(run.ended_at)

    def test_a_run_can_say_what_to_hide(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "run.jsonl"
            questions = [{"id": "a", "text": "One?"}]
            Record(path, questions, hide={"words": ["my-model-7b"], "prompts": ["prompts"]})
            run = parse(path.read_text(encoding="utf-8"))
            self.assertEqual((run.hide_words, run.hide_prompts), (["my-model-7b"], ["prompts"]))
            for wrong in ({"words": "my-model-7b"}, {"words": ["..."]}, {"word": ["my-model-7b"]}, {"prompts": [""]}, {"words": [7]}):
                line = {"event": "start", "at": 1, "format": 1, "questions": questions, "hide": wrong}
                with self.assertRaises(FormatError):
                    parse(json.dumps(line) + "\n")
                with self.assertRaises(ValueError):
                    Record(path, questions, hide=wrong)

    def test_every_line_can_be_read_at_once(self) -> None:
        record = Record(self.path, QUESTIONS)
        record.ask("a")
        self.assertEqual(parse(self.path.read_text(encoding="utf-8")).asked.keys(), {("a", 1)})

    def test_a_file_a_killed_test_left_within_a_line_is_gone_on_with(self) -> None:
        Record(self.path, QUESTIONS)
        with self.path.open("ab") as handle:
            handle.write(b'{"event": "ans')
        Record(self.path, QUESTIONS).ask("b")
        self.assertEqual(parse(self.path.read_text(encoding="utf-8")).asked.keys(), {("b", 1)})

    def test_a_wrong_call_is_told_and_not_written(self) -> None:
        with self.assertRaises(ValueError):
            Record(self.path, [])
        self.assertFalse(self.path.exists())
        record = Record(self.path, QUESTIONS)
        record.result("a", "right")
        before = self.path.read_bytes()
        for call in (
            lambda: record.ask("c"), lambda: record.ask("a", 2), lambda: record.result("a", "right"),
            lambda: record.result("b", None), lambda: record.result("b", "right", float("nan")),
        ):  # fmt: skip
            self.assertRaises(ValueError, call)
        self.assertEqual(self.path.read_bytes(), before)

    def test_a_file_that_cannot_be_written_does_not_stop_the_test(self) -> None:
        self.path.mkdir(parents=True)  # a folder in the file's place
        said = io.StringIO()
        with contextlib.redirect_stderr(said), Record(self.path, QUESTIONS) as record:
            record.ask("a")
            record.result("a", "right")
        self.assertEqual(said.getvalue().count("no longer recorded"), 1)


if __name__ == "__main__":
    unittest.main()
