"""A run's record for the tests, with moments of its own."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from haze_evalwall.settings import make
from haze_evalwall.state import ArmSpec, Exam


class RunCase(unittest.TestCase):
    language = "en"

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.now = 1000.0
        self.given: dict[str, Any] = {"language": self.language, "tools": {"notes": {"done": "Looked at the notes", "error": "No notes"}}}
        self.specs = [ArmSpec(self.root / "a.jsonl")]
        self.exam: Exam | None = None

    def write(self, line: dict[str, Any], arm: str = "a") -> None:
        self.now += 1
        with (self.root / f"{arm}.jsonl").open("a", encoding="utf-8", newline="") as handle:
            handle.write(json.dumps({"at": self.now, **line}) + "\n")

    def start(self, ids: str, arm: str = "a", repeat: int = 1, hide: dict[str, Any] | None = None, **about: Any) -> None:
        questions = [{"id": id, "text": f"What is {id}?", **about.get(id, {})} for id in ids]
        self.write({"event": "start", "format": 1, "repeat": repeat, "questions": questions, "hide": hide}, arm)

    def ask(self, id: str, arm: str = "a", attempt: int = 1) -> None:
        self.write({"event": "ask", "id": id, "attempt": attempt}, arm)

    def answer(self, id: str, answer: str = "Fine.", arm: str = "a", attempt: int = 1, **more: Any) -> None:
        self.write({"event": "answer", "id": id, "attempt": attempt, "answer": answer, **more}, arm)

    def result(self, id: str, result: str = "right", seconds: float | None = 10, arm: str = "a", attempt: int = 1) -> None:
        self.write({"event": "result", "id": id, "attempt": attempt, "result": result, "seconds": seconds}, arm)

    def whole(self, id: str, result: str = "right", seconds: float | None = 10, arm: str = "a", attempt: int = 1, **more: Any) -> None:
        self.ask(id, arm, attempt)
        self.answer(id, arm=arm, attempt=attempt, **more)
        self.result(id, result, seconds, arm, attempt)

    def state(self) -> dict[str, Any]:
        if self.exam is None:
            self.exam = Exam(self.specs, make(self.given, self.root))
        return self.exam.state()
