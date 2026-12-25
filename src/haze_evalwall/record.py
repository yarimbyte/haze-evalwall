"""The record of a test run: one file, one JSON object a line, only ever appended to (docs/format.md).

:class:`Record` writes it from a test, :func:`parse` reads it for the screen. Any program in any language can write the
same lines itself.
"""

from __future__ import annotations

import json
import sys
import threading
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

FORMAT = 1
STATES = ("done", "error", "running")
Key = tuple[str, int]  # a question's id, and which of its attempts


class FormatError(Exception):
    """A line that is not as the format says. ``code`` names a sentence of the language files ([problems]). ``value`` is
    what stood there, for the test that writes the line: the screen only names the line, a text of the run may be private."""

    def __init__(self, code: str, **about: Any) -> None:
        super().__init__(f"{code}: " + ", ".join(f"{name} {str(value)[:60]}" for name, value in about.items()))
        self.code, self.about = code, about


@dataclass(frozen=True)
class Question:
    id: str
    text: str
    follow_up: bool = False


@dataclass
class Answer:
    text: str
    thought: str
    steps: list[dict[str, str]]
    at: float


@dataclass
class Result:
    result: str
    seconds: float | None
    at: float
    reason: str = ""  # why there is no answer


@dataclass
class Run:
    """The current run of a file: its last ``start`` and what follows it."""

    name: str  # the same as long as it is the same run
    questions: list[Question]
    repeat: int
    began_at: float
    hide_words: list[str] = field(default_factory=list)
    hide_prompts: list[str] = field(default_factory=list)
    asked: dict[Key, float] = field(default_factory=dict)  # the open questions, the one asked last at the end
    answers: dict[Key, Answer] = field(default_factory=dict)
    results: dict[Key, Result] = field(default_factory=dict)  # in the order they came
    ended_at: float | None = None


# --------------------------------------------------------------------------- reading


class _Line:
    """One line's fields, each asked for with its type."""

    def __init__(self, number: int, values: dict[str, Any]) -> None:
        self.number, self.values = number, values

    def wrong(self, name: str, value: Any) -> FormatError:
        return FormatError("wrong", line=self.number, field=name, value=value)

    def get(self, name: str, kinds: type | tuple[type, ...], default: Any = ...) -> Any:
        value = self.values.get(name)
        if value is None:
            if default is ...:
                raise FormatError("missing", line=self.number, field=name)
            return default
        # In Python true is a number too; in the file it is not.
        if not isinstance(value, kinds) or (isinstance(value, bool) and kinds is not bool):
            raise self.wrong(name, value)
        return value

    def count(self, name: str, most: int | None = None) -> int:
        value = self.get(name, int, 1)
        if value < 1 or (most is not None and value > most):
            raise self.wrong(name, value)
        return value


def _constant(name: str) -> None:
    raise ValueError(name)  # NaN and Infinity are no JSON


class Reader:
    """Takes the lines one by one, in their order; ``run`` is what they say so far."""

    def __init__(self) -> None:
        self.run: Run | None = None
        self._known: set[str] = set()

    def read(self, number: int, raw: str) -> None:
        try:
            values = json.loads(raw, parse_constant=_constant)
        except ValueError:
            values = None
        if not isinstance(values, dict):
            raise FormatError("not_json", line=number)
        line = _Line(number, values)
        event, at = line.get("event", str), line.get("at", (int, float))
        if event == "start":
            self.run = _start(line, at)
            self._known = {question.id for question in self.run.questions}
            return
        if (run := self.run) is None:
            raise FormatError("no_start", line=number)
        if event == "end":
            run.asked, run.ended_at = {}, at
            return
        if event not in ("ask", "answer", "result"):
            raise line.wrong("event", event)
        key = line.get("id", str), line.count("attempt", run.repeat)
        if key[0] not in self._known:
            raise FormatError("unknown_id", line=number, value=key[0])
        if event == "ask":
            run.asked.pop(key, None)
            run.asked[key] = at
            if key not in run.results:
                run.answers.pop(key, None)  # asked once more: what came before does not count
        elif event == "answer":
            run.answers[key] = Answer(line.get("answer", str, ""), line.get("thought", str, ""), _steps(line), at)
        elif key in run.results:
            raise FormatError("again", line=number)
        else:
            seconds = line.get("seconds", (int, float), None)
            if seconds is not None and seconds < 0:
                raise line.wrong("seconds", seconds)
            run.results[key] = Result(line.get("result", str), seconds, at, line.get("reason", str, ""))
            run.asked.pop(key, None)


def parse(text: str) -> Run | None:
    """The file's last run, or ``None`` before its first ``start``. A line without its newline is still being written
    and is left for later. What was wrong in an earlier run does not matter to the one that began after it."""
    reader, problem = Reader(), None
    for number, raw in enumerate(text.split("\n")[:-1], 1):
        if not raw.strip():
            continue
        before = reader.run
        try:
            reader.read(number, raw)
        except FormatError as found:
            problem = problem or found
        else:
            problem = problem if reader.run is before else None
    if problem:
        raise problem
    return reader.run


def _start(line: _Line, at: float) -> Run:
    if (version := line.get("format", int)) != FORMAT:
        raise line.wrong("format", version)
    questions, seen = [], set()
    for value in line.get("questions", list):
        if not isinstance(value, dict):
            raise line.wrong("questions", value)
        about = _Line(line.number, value)
        question = Question(about.get("id", str), about.get("text", str), about.get("follow_up", bool, False))
        if question.id in seen:
            raise FormatError("twice", line=line.number, value=question.id)
        seen.add(question.id)
        questions.append(question)
    if not questions:
        raise line.wrong("questions", [])
    hide = line.get("hide", dict, {})
    # A name it does not know would hide nothing, and nobody would notice.
    if unknown := set(hide) - {"words", "prompts"}:
        raise line.wrong("hide", min(unknown))
    words, prompts = (_texts(_Line(line.number, hide), name) for name in ("words", "prompts"))
    return Run(f"{line.number}@{at}", questions, line.count("repeat"), at, words, prompts)


def _texts(line: _Line, name: str) -> list[str]:
    """One that has no letter or digit would hide nothing either."""
    found = line.get(name, list, [])
    for value in found:
        if not isinstance(value, str) or not any(map(str.isalnum, value)):
            raise line.wrong(name, value)
    return found


def _steps(line: _Line) -> list[dict[str, str]]:
    found = []
    for value in line.get("steps", list, []):
        if not isinstance(value, dict):
            raise line.wrong("steps", value)
        about = _Line(line.number, value)
        if (text := about.get("text", str, None)) is not None:
            found.append({"text": text})
            continue
        if (state := about.get("state", str, "done")) not in STATES:
            raise about.wrong("state", state)
        found.append({"tool": about.get("tool", str), "state": state})
    return found


# --------------------------------------------------------------------------- writing


def _cut_off(path: Path) -> bool:
    """Whether the file ends within a line, as a test that was killed leaves it."""
    if not path.exists() or not path.stat().st_size:
        return False
    with path.open("rb") as handle:
        handle.seek(-1, 2)
        return handle.read(1) != b"\n"


class Record:
    """Writes a run while it goes::

        with Record("run.jsonl", [{"id": "q1", "text": "What is 2 + 2?"}]) as record:
            record.ask("q1")
            answer = my_ai("What is 2 + 2?")
            record.answer("q1", answer)
            record.result("q1", "right" if "4" in answer else "wrong")

    A file that is already there is added to: the screen shows its last run. A wrong call raises ``ValueError``. The test
    does not depend on the file: the first write that fails is reported once and ends the record, not the test.

    ``hide``: what the screen hides in this run besides its settings, ``{"words": [...], "prompts": [...]}``.
    """

    def __init__(
        self,
        path: str | Path,
        questions: Iterable[Mapping[str, Any]],
        repeat: int = 1,
        hide: Mapping[str, list[str]] | None = None,
    ) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._lost = False
        self._asked: dict[Key, float] = {}
        self._took: dict[Key, float] = {}
        self._check, self._count = Reader(), 0
        line = {"event": "start", "format": FORMAT, "repeat": repeat, "questions": [dict(q) for q in questions]}
        self._write({**line, "hide": dict(hide)} if hide else line)

    def _write(self, line: dict[str, Any]) -> None:
        raw = json.dumps({"event": line["event"], "at": round(time.time(), 1), **line}, ensure_ascii=False, allow_nan=False)
        with self._lock:
            self._count += 1
            try:
                self._check.read(self._count, raw)
            except FormatError as problem:
                self._count -= 1
                raise ValueError(str(problem)) from None
            if self._lost:
                return
            try:
                data = (raw + "\n").encode("utf-8", errors="replace")
                self.path.parent.mkdir(parents=True, exist_ok=True)
                if self._count == 1 and _cut_off(self.path):
                    data = b"\n" + data
                # Opened and closed for every line: whoever follows the run reads it at once.
                with self.path.open("ab") as handle:
                    handle.write(data)
            except OSError as problem:
                self._lost = True
                print(f"warning: the run is no longer recorded in {self.path}: {problem}", file=sys.stderr)

    def ask(self, id: str, attempt: int = 1) -> None:
        """The question goes to the AI now."""
        self._write({"event": "ask", "id": id, "attempt": attempt})
        self._asked[id, attempt] = time.monotonic()

    def answer(
        self, id: str, answer: str, thought: str = "", steps: Iterable[Mapping[str, str]] = (), attempt: int = 1
    ) -> None:
        """What came back. ``steps``: what it did on the way, each ``{"tool": name, "state": "done"}`` or ``{"text": ...}``."""
        now = time.monotonic()
        line = {"id": id, "attempt": attempt, "thought": thought, "steps": [dict(step) for step in steps], "answer": answer}
        self._write({"event": "answer", **line})
        if (id, attempt) in self._asked:
            self._took[id, attempt] = now - self._asked[id, attempt]

    def result(self, id: str, result: str, seconds: float | None = None, attempt: int = 1, reason: str = "") -> None:
        """How it went. Without ``seconds`` it is the time from :meth:`ask` to :meth:`answer`, when both were called.
        ``reason``: why no answer came, shown in its place."""
        took = self._took.get((id, attempt)) if seconds is None else seconds
        line = {"id": id, "attempt": attempt, "result": result, "seconds": None if took is None else round(took, 1)}
        self._write({"event": "result", **line, **({"reason": reason} if reason else {})})

    def end(self) -> None:
        """The run is over, all of it or not."""
        self._write({"event": "end"})

    def __enter__(self) -> Record:
        return self

    def __exit__(self, *_: object) -> None:
        self.end()
