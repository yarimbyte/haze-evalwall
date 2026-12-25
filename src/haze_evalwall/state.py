"""The state of a test run while it goes, or of a finished one, for the screen that shows it.

This only reads files: the record of each arm (``record.py``). It never calls a model and never touches the run. The
one thing it asks another computer for, and only with ``--gauges-ssh``, is what that computer's gauges say
(``gauges.py``). The record need not exist yet.

What a screen gets is made in one place, :func:`build_state`, its counts too: a screen shows them, it does not count.
Every text of the run goes through :class:`~haze_evalwall.mask.Mask` first, a result's name and what a broken line held too.
"""

from __future__ import annotations

import contextlib
import getpass
import hashlib
import json
import platform
import re
import sys
import threading
import time
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .gauges import Gauges
from .mask import Mask, prompt_shingles
from .record import Answer, FormatError, Key, Question, Result, Run, parse
from .settings import Settings

THOUGHT_CHARS = 700
# Fewer measured answers than this give no estimate.
ETA_MIN_ANSWERS = 5

# --------------------------------------------------------------------------- one arm's answers, in order


@dataclass
class ArmSpec:
    path: Path
    name: str = ""  # only where two arms are compared


@dataclass
class Entry:
    key: Key
    result: Result | None
    answer: Answer | None


@dataclass
class Arm:
    name: str
    status: str  # waiting, running, stopped, done
    entries: list[Entry]
    questions: list[Question]
    repeat: int = 1
    began_at: float | None = None
    ended_at: float | None = None
    run: str = ""
    asked: dict[Key, float] = field(default_factory=dict)
    changed_at: float = 0.0
    hide_words: list[str] = field(default_factory=list)
    hide_prompts: list[Path] = field(default_factory=list)

    @property
    def answers(self) -> int | None:
        """How many answers this test will have: each question ``repeat`` times."""
        return len(self.questions) * self.repeat if self.questions else None


class Files:
    """The records, read again only when their size or time changed."""

    def __init__(self) -> None:
        self._seen: dict[Path, tuple[tuple[int, int], Run | None]] = {}

    def get(self, path: Path) -> tuple[Run | None, float]:
        """The run in the file, and when the file last changed."""
        try:
            stat = path.stat()
            stamp = (stat.st_size, stat.st_mtime_ns)
            if path not in self._seen or self._seen[path][0] != stamp:
                self._seen[path] = (stamp, parse(path.read_bytes().decode("utf-8-sig", errors="replace")))
        except FileNotFoundError:
            self._seen.pop(path, None)
        except OSError:
            pass  # Another program holds it for a moment: what was read last still stands.
        stamp, run = self._seen.get(path, ((0, 0), None))
        return run, stamp[1] / 1e9


def hidden_by(spec: ArmSpec, run: Run) -> tuple[list[str], list[Path]]:
    """What the run itself says to hide; its paths are relative to the record's folder."""
    return run.hide_words, [spec.path.parent / Path(place).expanduser() for place in run.hide_prompts]


def read_arm(spec: ArmSpec, files: Files) -> Arm:
    run, changed_at = files.get(spec.path)
    if run is None:
        return Arm(spec.name, "waiting", [], [], changed_at=changed_at)
    entries = [Entry(key, result, run.answers.get(key)) for key, result in run.results.items()]
    # Then the answer whose result is not written yet.
    entries += [Entry(key, None, answer) for key, answer in run.answers.items() if key not in run.results]
    arm = Arm(
        spec.name, "running", entries, run.questions, run.repeat, run.began_at, None, run.name, run.asked, changed_at
    )  # fmt: skip
    arm.hide_words, arm.hide_prompts = hidden_by(spec, run)
    if len(run.results) == arm.answers:
        arm.status, arm.asked, arm.ended_at = "done", {}, list(run.results.values())[-1].at
    elif run.ended_at is not None:
        arm.status, arm.ended_at = "stopped", run.ended_at
    return arm


# --------------------------------------------------------------------------- the screen's state


def tool_steps(steps: list[dict[str, str]], settings: Settings, mask: Mask) -> list[dict[str, Any]]:
    """What was done, in the settings' words for each tool, the same thing once with how often."""
    counts: Counter[str] = Counter()
    for step in steps:
        if "text" in step:
            text = mask(step["text"])
        else:
            # A name may be one the model made up.
            unnamed = "unnamed_tool_error" if step["state"] == "error" else "unnamed_tool"
            text = settings.tools.get(step["tool"], {}).get(step["state"]) or settings.say(unnamed, tool=mask(step["tool"]))
        counts[text] += 1
    return [{"text": text, "times": times} for text, times in counts.items()]


def clean_answer(text: str) -> str:
    return re.sub(r"<think>.*?(?:</think>|$)", "", text, flags=re.DOTALL).strip()


def result_name(result: Result, settings: Settings, mask: Mask) -> str:
    """One the settings do not know is shown under its own name."""
    return result.result if result.result in settings.results else mask(result.result)


def show_entry(entry: Entry, mask: Mask, settings: Settings) -> dict[str, Any]:
    came = entry.answer or Answer("", "", [], 0.0)
    # Masked before it is cut: half a name would no longer be known.
    thought = mask(came.thought.strip(), thought=True)
    cut = len(thought) > THOUGHT_CHARS
    answer = mask(clean_answer(came.text))
    steps = tool_steps(came.steps, settings, mask)
    silent = "no_answer" if entry.answer is None else "only_tools" if steps else "silent"
    seconds = entry.result.seconds if entry.result else None
    return {
        "result": result_name(entry.result, settings, mask) if entry.result else None,
        "thought": thought[:THOUGHT_CHARS].rsplit(None, 1)[0] if cut else thought,
        "thought_cut": cut,
        "thought_words": len(thought.split()),
        "steps": steps,
        "answer": answer,
        "silent": None if answer else settings.say(silent),
        "seconds": None if seconds is None else round(seconds),
    }


def measured(entries: list[Entry]) -> list[float]:
    return [entry.result.seconds for entry in entries if entry.result and entry.result.seconds is not None]


def tally(arm: Arm, upto: int, earlier: list[float], settings: Settings, mask: Mask) -> dict[str, Any]:
    """What the test's counts were with the arm's first ``upto`` answers in. A screen that shows an older answer
    shows the counts that belong to it. ``earlier``: what the answers of the arms before it took."""
    results = [result_name(entry.result, settings, mask) for entry in arm.entries[:upto] if entry.result]
    finished = len(results)
    left = None if arm.answers is None else arm.answers - finished
    said = Counter(results)
    always = [name for name, about in settings.results.items() if about["look"] in ("good", "bad")]
    own = measured(arm.entries[:upto])
    # An arm with too few answers of its own yet is estimated by those of the arms before it too.
    times = own if len(own) >= ETA_MIN_ANSWERS else earlier + own
    guess = left is not None and arm.status != "stopped" and len(times) >= ETA_MIN_ANSWERS
    return {
        "finished": finished,
        "left": left,
        # A result the settings do not name is counted too, under its own name.
        "counts": [[name, said[name]] for name in dict.fromkeys([*settings.results, *said]) if said[name] or name in always],
        "mean_s": round(sum(own) / len(own)) if own else None,
        "fastest_s": round(min(own)) if own else None,
        "slowest_s": round(max(own)) if own else None,
        "left_s": 0 if left == 0 else round(left * sum(times) / len(times)) if guess and left is not None else None,
    }


def arrivals(arms: list[Arm]) -> dict[tuple[int, int], int]:
    """The place of each arm's each answer among all of them, in the order they came: arms may take turns."""
    came = []
    for index, arm in enumerate(arms):
        at = 0.0
        for order, entry in enumerate(arm.entries, 1):
            # An answer without a result came after the one before it.
            at = max(at, entry.result.at) if entry.result else at
            came.append((at, index, order))
    return {(index, order): place for place, (_, index, order) in enumerate(sorted(came), 1)}


def question_places(arms: list[Arm]) -> dict[str, int]:
    """A question's place in the test, which the arms share."""
    return {id: at for at, id in enumerate(dict.fromkeys(question.id for arm in arms for question in arm.questions))}


def row_key(place: int, attempt: int) -> str:
    return f"{place + 1}.{attempt}"


def build_state(arms: list[Arm], mask: Mask, settings: Settings) -> dict[str, Any]:
    """Everything the screen gets."""
    places = question_places(arms)
    asked = {question.id: question for arm in reversed(arms) for question in arm.questions}
    rows: dict[Key, dict[str, Any]] = {}

    def row_at(key: Key) -> dict[str, Any]:
        if key not in rows:
            place, question = places[key[0]], asked[key[0]]
            rows[key] = {
                "key": row_key(place, key[1]),
                "n": place + 1,
                "attempt": key[1],
                "text": mask(question.text),
                "follow_up": question.follow_up,
                "answers": [None] * len(arms),
            }
        return rows[key]

    for id in places:
        row_at((id, 1))
    shown = []
    came = arrivals(arms)
    for index, arm in enumerate(arms):
        earlier = [seconds for before in arms[:index] for seconds in measured(before.entries)]
        for upto, entry in enumerate(arm.entries, 1):
            # ``order``: which of the arm's answers this is, ``came``: which of all arms'. ``after``: the counts with
            # it in them.
            row_at(entry.key)["answers"][index] = {
                **show_entry(entry, mask, settings),
                "order": upto,
                "came": came[index, upto],
                "after": tally(arm, upto, earlier, settings, mask),
            }
        shown.append(
            {
                "name": arm.name,
                "run": arm.run,
                "status": arm.status,
                "questions": len(arm.questions) or None,
                "repeat": arm.repeat,
                "answers": arm.answers,
                "before": tally(arm, 0, earlier, settings, mask),
                "now": tally(arm, len(arm.entries), earlier, settings, mask),
            }
        )

    # Two arms may be running at once; the one with a question open is the one to look at.
    going = [i for i, arm in enumerate(arms) if arm.asked] or [i for i, arm in enumerate(arms) if arm.status == "running"]
    active = max(going, key=lambda i: arms[i].changed_at) if going else None
    running: dict[str, Any] | None = None
    if active is not None:
        running = {"arm": active, "key": None}
        if arms[active].asked:
            # The question asked last of the open ones, and when its answer came if only the result is missing.
            now, asked_at = list(arms[active].asked.items())[-1]
            answered_at = next((entry.answer.at for entry in arms[active].entries if entry.key == now and entry.answer), None)
            running |= {"key": row_at(now)["key"], "asked_at": asked_at, "answered_at": answered_at}
    latest = None
    told = [i for i, arm in enumerate(arms) if arm.entries]
    if told:
        index = active if active in told else max(told, key=lambda i: arms[i].changed_at)
        latest = {"arm": index, "key": row_at(arms[index].entries[-1].key)["key"]}
    questions = sorted(rows.values(), key=lambda row: (row["n"], row["attempt"]))
    return {"arms": shown, "questions": questions, "running": running, "latest": latest}


def quoted(value: Any, mask: Mask, thought: bool) -> str:
    """The beginning of a value of the record. Its texts are masked before they are quoted, where a border may be ``\\n``,
    and the whole again, for a number."""

    def masked(part: Any) -> Any:
        if isinstance(part, str):
            return mask(part, thought)
        if isinstance(part, dict):
            return {mask(name): masked(one) for name, one in part.items()}
        return [masked(one) for one in part] if isinstance(part, list) else part

    return mask(json.dumps(masked(value), ensure_ascii=False))[:60]


class Exam:
    """The records of the arms, read on demand into the screen's state."""

    def __init__(self, specs: list[ArmSpec], settings: Settings) -> None:
        self.specs, self.settings = specs, settings
        self.files = Files()
        self._lock = threading.Lock()
        self._hidden: tuple[list[str], list[Path]] | None = None
        self._hide([], [])

    def _hide(self, words: list[str], prompts: list[Path]) -> bool:
        """Makes the mask of the settings and of what the runs say to hide. ``False`` when a prompt of theirs cannot be
        read: what it should hide would be shown."""
        if (words, prompts) == self._hidden:
            return True
        hide, shingles = self.settings.hide, set(self.settings.hide.shingles)
        try:
            for place in prompts:
                if not (passages := prompt_shingles(place)):
                    return False
                shingles |= passages
        except (OSError, ValueError):
            return False
        # This computer's own name and its user's are never shown.
        words_too = [*hide.words, *words, platform.node(), getpass.getuser()]
        self.mask = Mask(words_too, shingles, hide.folders, hide.patterns, hide.thoughts_about)
        self._hidden = words, prompts
        return True

    def _arms(self) -> list[Arm]:
        return [read_arm(spec, self.files) for spec in self.specs]

    def over(self) -> bool:
        """Whether every arm's run has ended."""
        with self._lock:
            try:
                return all(arm.status in ("done", "stopped") for arm in self._arms())
            except FormatError:
                return False

    def times(self, moment: str | None = None) -> tuple[float | None, float | None, list[int | None]]:
        """When the test began; when the answer ``moment`` ("<arm>:<the question's key>") came; and how long each arm
        had been going by then, or by now."""
        with self._lock:
            try:
                arms = self._arms()
            except FormatError:
                return None, None, []
        then = None
        if moment and (match := re.fullmatch(r"(\d):(\d+\.\d+)", moment)) and int(match[1]) < len(arms):
            places = question_places(arms)
            keys = {row_key(places[entry.key[0]], entry.key[1]): entry.result for entry in arms[int(match[1])].entries}
            result = keys.get(match[2])
            then = result.at if result else None
        now = then or time.time()
        clocks: list[int | None] = []
        for arm in arms:
            begun = arm.began_at is not None and arm.began_at <= now
            clocks.append(round(min(now, arm.ended_at or now) - (arm.began_at or 0)) if begun else None)
        return min((arm.began_at for arm in arms if arm.began_at is not None), default=None), then, clocks

    def state(self) -> dict[str, Any]:
        with self._lock:
            arms = []
            for spec in self.specs:
                try:
                    arms.append(read_arm(spec, self.files))
                except FormatError as problem:
                    code, about = problem.code, dict(problem.about)
                    if problem.run and not self._hide(*hidden_by(spec, problem.run)):
                        code, about = "no_prompt", {}
                    about["value"] = quoted(about.get("value"), self.mask, about.get("field") == "thought")
                    said = self.settings.problems[code].format(**about)
                    return {"refused": f"{spec.name}: {said}" if spec.name else said}
            if not self._hide([word for arm in arms for word in arm.hide_words], [place for arm in arms for place in arm.hide_prompts]):
                return {"refused": self.settings.problems["no_prompt"]}
            return build_state(arms, self.mask, self.settings)


# --------------------------------------------------------------------------- serving it


def handler(exam: Exam, gauges: Gauges | None) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            # Another site open in the browser must not read the state through a name pointing at 127.0.0.1.
            if self.headers.get("Host", "").rsplit(":", 1)[0].lower() not in ("127.0.0.1", "localhost"):
                return self._send(403, "text/plain", b"")
            url = urlsplit(self.path)
            if url.path == "/state":
                query = parse_qs(url.query)
                state = exam.state()
                version = hashlib.sha256(json.dumps(state).encode()).hexdigest()[:16]
                began, then, clocks = exam.times(query.get("moment", [None])[0])
                answer: dict[str, Any] = {"version": version, "clocks": clocks}
                answer["gauges"] = gauges.state(began, then) if gauges else None
                if query.get("have") != [version]:
                    answer["state"] = state
                return self._send(200, "application/json", json.dumps(answer).encode())
            return self._send(404, "text/plain", b"")

        def _send(self, code: int, kind: str, body: bytes) -> None:
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            pass

    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows this option would let two servers share one port instead of failing.
    allow_reuse_address = False

    def handle_error(self, request: Any, client_address: Any) -> None:
        # A window closed by its X can leave in the middle of a question; that is no error to print.
        if not isinstance(sys.exception(), ConnectionError):
            super().handle_error(request, client_address)


def serve(exam: Exam, gauges: Gauges | None = None, ports: Iterable[int] = (0,)) -> Server:
    """Only this computer reaches it, on the first of ``ports`` that is free; 0 is any free one."""
    for port in ports:
        with contextlib.suppress(OSError):
            return Server(("127.0.0.1", port), handler(exam, gauges))
    raise OSError("no port is free")
