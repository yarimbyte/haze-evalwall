"""The two windows of a test; ``app.py`` opens them.

``right`` asks the state server and plays the questions, ``left`` shows the computer's gauges and the list of
questions beside it. Every count and every word for a result is the server's. ``right`` leaves what is on its
screen for ``left``, so ``left`` never tells a result before it is shown on the right.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any
from urllib.request import ProxyHandler, build_opener

from .drawing import Piece, Screen, cells, clean, cut, pad
from .exchange import SETTINGS, SHARED, leave, left_there
from .settings import Settings

POLL_S = 2.0
STALE_S = 15
FRAME_S = 0.05

# One colour, one meaning, on both terminals.
WHITE, LABEL, FAINT = "#ffffff", "#8b9490", "#363d3a"  # numbers and what is now; labels; lines and what is to come
QUESTION, QUESTION_OLD = "#ffd21f", "#b99a2e"
ANSWER, ANSWER_OLD = "#9fdcff", "#6f9cb6"
THOUGHT, DID = "#3f9e68", "#c9a7ff"
RIGHT, FLAWED, WRONG = "#2dff7a", "#b5e853", "#ff4a42"
HEAT, LOAD = "#f08a4b", "#7f93b2"
# How each kind of result looks (settings.RESULT_LOOKS).
LOOKS = {"good": (RIGHT, "✓"), "fair": (FLAWED, "~"), "bad": (WRONG, "×"), "none": (LABEL, "-"), "unknown": (LABEL, "?")}
NO_LOOK = (LABEL, "-")
EMPTY: dict[str, Any] = {"arms": [], "questions": [], "running": None, "latest": None}


# --------------------------------------------------------------------------- words


class Words:
    """The settings' words, as the screens put them together."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.name = clean(settings.name)

    def __call__(self, word: str, **values: Any) -> str:
        return self.settings.say(word, **values)

    def upper(self, text: str) -> str:
        return text.replace("i", "İ").replace("ı", "I").upper() if self.settings.language == "tr" else text.upper()

    def steps(self, found: list[dict[str, Any]]) -> list[str]:
        """The sentence for each tool, and how often."""
        told: dict[str, int] = {}
        for step in found:
            text = one_line(step["text"]).rstrip("…")
            told[text] = told.get(text, 0) + step["times"]
        return [text + (self("times", n=times) if times > 1 else "") for text, times in told.items()]

    def length(self, seconds: float) -> str:
        seconds = round(seconds)
        return self.seconds(seconds) if seconds < 60 else self("minutes", m=seconds // 60, s=seconds % 60)

    def seconds(self, seconds: int, word: str = "seconds") -> str:
        """Whole seconds; ``0`` came in less than half of one."""
        return self(word, n=seconds or "<1")

    def percent(self, value: float) -> str:
        return self.settings.percent.format(n=round(value))

    def number(self, value: float) -> str:
        return (f"{value:.1f}" if value < 10 else f"{value:.0f}").replace(".", self.settings.decimal)

    def result(self, name: str | None) -> tuple[str, str, str]:
        """A result's word, colour and mark. One the settings do not know has its own name."""
        about = self.settings.results.get(name or "")
        if about is None:
            return clean(name) or self("no_result"), *NO_LOOK
        return about["word"], *LOOKS[about["look"]]


def one_line(text: str | None) -> str:
    return " ".join(clean(text).split())


def wrap(text: str, width: int) -> list[str]:
    lines: list[str] = []
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split():
            while cells(word) > width:  # a link, or a script without spaces: broken where the line ends
                room = width - cells(line) - (1 if line else 0)
                if room < 8 and line:
                    lines.append(line)
                    line, room = "", width
                part = cut(word, room) or word[0]
                lines.append(f"{line} {part}" if line else part)
                line, word = "", word[len(part) :]
            if not line:
                line = word
            elif cells(line) + 1 + cells(word) <= width:
                line += " " + word
            else:
                lines.append(line)
                line = word
        if line:
            lines.append(line)
    return lines


def dots(line: str, width: int) -> str:
    while cells(line) + 3 > width and " " in line:
        line = line.rsplit(" ", 1)[0]
    return cut(line, width - 3).rstrip(" .,;:") + "..."


def fit(text: str, width: int, rows: int) -> list[str]:
    """Wrapped to at most ``rows`` lines; what does not fit ends with "..." after a whole word."""
    lines = wrap(text, width)
    return lines if len(lines) <= rows else [*lines[: rows - 1], dots(lines[rows - 1], width)]


def clock(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def rule(screen: Screen, row: int, title: str, more: str = "", number: str = "") -> None:
    """A thin line with the section's name in it; the section begins under it."""
    told = [(FAINT, "── "), (LABEL, title + " "), (WHITE, number), (LABEL, more + " " if more else "")]
    screen.put(row, *told, (FAINT, "─" * screen.cols))


# --------------------------------------------------------------------------- the state, asked for in one place


class Source(threading.Thread):
    def __init__(self, port: int) -> None:
        super().__init__(daemon=True)
        self.url = f"http://127.0.0.1:{port}/state"
        self._open = build_opener(ProxyHandler({})).open  # this computer is never asked through a proxy
        self.state: dict[str, Any] | None = None
        self.gauges: dict[str, Any] | None = None
        self.at = 0.0
        self.moment: str | None = None  # a replay's: the answer whose clock and gauges are wanted
        self._clocks: tuple[str | None, list[int | None]] = (None, [])
        self._version = ""

    def ask(self) -> None:
        moment = self.moment
        with self._open(f"{self.url}?have={self._version}" + (f"&moment={moment}" if moment else ""), timeout=5) as reply:
            answer = json.load(reply)
        if "state" in answer:
            self.state, self._version = answer["state"], answer["version"]
        self.gauges, self._clocks, self.at = answer["gauges"], (moment, answer["clocks"]), time.time()

    def run(self) -> None:
        while True:
            began = time.time()
            try:
                self.ask()
            except (OSError, ValueError, KeyError):
                pass  # Older readings are told as old by their time.
            time.sleep(max(0.1, POLL_S - (time.time() - began)))

    def clock(self, arm: int) -> int | None:
        """How long the arm had been going at the moment on the screen."""
        moment, clocks = self._clocks
        return clocks[arm] if moment == self.moment and arm < len(clocks) else None


# --------------------------------------------------------------------------- the right terminal


class Right:
    def __init__(self, args: argparse.Namespace, screen: Screen, source: Source, shared: Path, words: Words) -> None:
        self.args, self.s, self.source, self.shared, self.w = args, screen, source, shared, words
        self.old = bool(args.replay or args.question)
        self.arm = 0
        self.shown_of: dict[int, int] = {}  # answers of each arm whose result was on the screen
        self.runs: list[str | None] = []  # the run each arm was on when they were
        self.current: str | None = None  # the key of the question on the screen
        self.told_at = 0.0
        self.y = 0
        self.take()

    def take(self) -> None:
        """The state every part of the next picture is drawn from; another one may come at any time."""
        state = self.source.state or {}
        self.refused = state.get("refused")
        self.state = EMPTY if self.refused or not state else state

    @property
    def shown(self) -> int:
        return self.shown_of.get(self.arm, 0)

    @shown.setter
    def shown(self, count: int) -> None:
        self.shown_of[self.arm] = count

    def run_of(self, arm: int) -> str | None:
        return self.state["arms"][arm]["run"] if arm < len(self.state["arms"]) else None

    def items(self, arm: int | None = None) -> list[dict[str, Any]]:
        """The arm's answers that have their result, in the order they were asked."""
        arm = self.arm if arm is None else arm
        if arm >= len(self.state["arms"]):
            return []
        over = self.state["arms"][arm]["status"] in ("done", "stopped")
        found = [{"q": question, "a": question["answers"][arm], "arm": arm} for question in self.state["questions"]]
        return sorted((i for i in found if i["a"] and (i["a"]["result"] or over)), key=lambda item: item["a"]["order"])

    def told(self) -> dict[str, str]:
        """The result of each answer that was on the screen, by its key."""
        return {item["q"]["key"]: item["a"]["result"] or "none" for item in self.items()[: self.shown]}

    def tally(self) -> dict[str, Any]:
        """The server's counts as of the last answer shown."""
        items = self.items()
        return items[min(self.shown, len(items)) - 1]["a"]["after"] if self.shown and items else self.state["arms"][self.arm]["before"]

    def frame(self) -> None:
        self.s.show()
        if time.time() - self.told_at > 0.5:
            self.tell()
        time.sleep(FRAME_S)
        self.take()

    def tell(self) -> None:
        """Leaves what is on this screen for the left one: a line a question, with a result for each attempt."""
        self.told_at = time.time()
        told = self.told()
        questions: dict[int, dict[str, Any]] = {}
        for row in self.state["questions"]:
            question = questions.setdefault(row["n"], {"n": row["n"], "text": one_line(row["text"]), "results": [], "now": False, "open": False})
            if row["key"] in told:
                question["results"].append(told[row["key"]])
            if row["key"] == self.current:
                question["now"], question["open"] = True, row["key"] not in told
        whole = {"at": self.source.at, "gauges": self.source.gauges, "questions": list(questions.values()), "note": self.note()}
        whole["repeat"] = max((arm["repeat"] for arm in self.state["arms"]), default=1)
        leave(self.shared, whole)

    # ---- pieces of the screen

    def note(self) -> str:
        """What keeps old answers from being taken for live ones."""
        parts = [self.w("replay")] if self.old else []
        if self.state["arms"] and self.state["arms"][self.arm]["status"] == "stopped":
            parts.append(self.w("stopped_note"))
        if self.source.at and time.time() - self.source.at > STALE_S:
            parts.append(self.w("no_connection"))
        return ", ".join(parts)

    def name(self, arm: int | None = None) -> str:
        """The AI's name, with the arm's where two are compared."""
        own = clean(self.state["arms"][self.arm if arm is None else arm]["name"])
        return self.w.upper(self.w.settings.arm.format(arm=own, name=self.w.name) if own else self.w.name)

    def counts(self, tally: dict[str, Any]) -> list[Piece]:
        told = [(count, *self.w.result(key)) for key, count in tally["counts"]]
        return [(color if count else LABEL, f"{count} {word}") for count, word, color, _ in told]

    def rule(self, title: str, more: str = "", number: str = "") -> None:
        rule(self.s, self.y, title, more, number)
        self.y += 1

    def line(self, *pieces: Piece) -> None:
        self.s.put(self.y, (WHITE, "  "), *pieces)
        self.y += 1

    def sized(self, text: str, rows: int, tall: int) -> tuple[list[str], int]:
        """The lines and the rows each takes: twice as tall when ``tall`` such lines are enough."""
        lines = wrap(text, self.s.cols // 2 - 1)
        return (lines, 2) if len(lines) <= tall else (fit(text, self.s.cols - 3, rows), 1)

    def text(self, color: str, text: str, rows: int, tall: int = 2, count: int | None = None) -> None:
        """``count`` letters are typed so far; the room it takes is the whole text's from the start, so nothing
        under it moves."""
        lines, high = self.sized(text, rows, tall)
        left = count if count is not None else len(text) + 1
        for line in lines:
            part = line[: max(0, left)]
            left -= len(line) + 1
            (self.s.big if high == 2 else self.s.put)(self.y, (color, (" " if high == 2 else "  ") + part))
            self.y += high

    def head(self, question: dict[str, Any] | None, upcoming: dict[str, Any] | None = None) -> None:
        """``upcoming``: the counts this question will end with. The head is as tall as those need, from the start."""
        s, arm, tally = self.s, self.state["arms"][self.arm], self.tally()
        self.y = 0
        where = self.w("exam")
        if question:
            where = f"{self.w('question')} {question['n']}" + (f" / {arm['questions']}" if arm["questions"] else "")
            where += "   " + self.w("attempt", n=question["attempt"]) if arm["repeat"] > 1 else ""

        def told(counts: dict[str, Any]) -> list[Piece]:
            pieces = [piece for color, text in self.counts(counts) for piece in ((WHITE, "   "), (color, text))]
            if counts["left"] is not None:
                pieces += [(WHITE, f"   {counts['left']}"), (LABEL, self.w("answers_left" if arm["repeat"] > 1 else "questions_left"))]
            return pieces

        def wide(counts: dict[str, Any]) -> int:
            return cells(where) + 1 + sum(cells(text) for _, text in told(counts)) + 3 + cells(self.name())

        room, counts = s.cols - 3, told(tally)
        if max(wide(tally), wide(upcoming or tally)) <= room:
            gap = room - wide(tally) + 3
            self.line((WHITE, where + " "), *counts, (WHITE, " " * gap + self.name()))
        else:
            self.line((WHITE, where + " " * (room - cells(where) - cells(self.name())) + self.name()))
            self.line(*counts[1:])
        self.strip(room, arm["answers"], question is not None and question["key"] not in self.told())
        told_times: list[tuple[str, str]] = []
        if (gone := self.source.clock(self.arm)) is not None:
            told_times.append((self.w("elapsed"), clock(gone)))
        if tally["mean_s"] is not None:
            told_times += [(self.w(word), self.w.length(tally[f"{word}_s"])) for word in ("mean", "fastest", "slowest")]
        if tally["left_s"]:
            told_times.append((self.w("left"), self.w("left_minutes", n=max(1, round(tally["left_s"] / 60)))))
        self.line(*[piece for label, value in told_times for piece in ((LABEL, label + " "), (WHITE, value + "   "))])
        if note := self.note():
            s.put(s.rows - 2, (FAINT, "── "), (LABEL, note + " "), (FAINT, "─" * s.cols))

    def strip(self, room: int, total: int | None, asking: bool) -> None:
        """A piece for each answer the test will have, coloured by its result."""
        items, pieces = self.items()[: self.shown], []
        for at in range(total or 0):
            size = room * (at + 1) // total - room * at // total if total else 0
            result = items[at]["a"]["result"] if at < len(items) else None
            color = self.w.result(result)[1] if at < len(items) else WHITE if asking and at == len(items) else FAINT
            pieces.append((color, "▄" * size))
        self.line(*pieces)

    def question(self, question: dict[str, Any]) -> None:
        self.rule(self.w("question"), self.w("follow_up") if question["follow_up"] else "")
        self.text(QUESTION, clean(question["text"]) or "...", 3)

    def verdict(self, answer: dict[str, Any]) -> tuple[str, str, str]:
        word, color, mark = self.w.result(answer["result"])
        return self.w.upper(word), color, mark

    def said(self, answer: dict[str, Any]) -> str:
        return clean(answer["answer"]) or answer["silent"] or self.w("silent")

    def took(self, answer: dict[str, Any]) -> str:
        return self.w.seconds(answer["seconds"], "seconds_long") if answer["seconds"] is not None else ""

    def recent(self, skip: int = 0) -> None:
        """The last finished answers, the newest at the bottom; as many as there is room for, six at most."""
        s = self.s
        end = s.rows - (2 if self.note() else 1)
        items = self.items()[: max(0, self.shown - skip)]
        items = items[-min(6, max(0, end - self.y - 1)) :] if end - self.y > 2 else []
        if not items:
            return
        self.y = end - len(items) - 1
        repeats = self.state["arms"][self.arm]["repeat"] > 1
        self.rule(self.w("recent_answers" if repeats else "recent_questions"))
        numbers = [f"{item['q']['n']}" + (f" ({item['q']['attempt']})" if repeats else "") for item in items]
        wide = max(2, *map(len, numbers))
        room = s.cols - 17 - wide
        asked = room * 45 // 100
        for item, number in zip(items, numbers, strict=True):
            _, color, mark = self.verdict(item["a"])
            q = (fit(one_line(item["q"]["text"]), asked, 1) or [""])[0]
            a = fit(" ".join(self.said(item["a"]).split()), room - asked, 1)[0]
            took = self.w.seconds(item["a"]["seconds"]) if item["a"]["seconds"] is not None else ""
            texts = ((QUESTION_OLD, pad(q, asked) + "  "), (ANSWER_OLD, pad(a, room - asked)))
            self.line((color, mark), (WHITE, f" {number:>{wide}} "), *texts, (WHITE, f"{took:>7}"))

    # ---- the moments

    def thinking(self, question: dict[str, Any], seconds: float, word: str = "thinking") -> None:
        self.current = question["key"]
        s = self.s
        s.clear()
        self.head(question)
        self.question(question)
        self.rule(self.w(word))
        s.big(self.y, (WHITE, f" {clock(seconds)} "), (THOUGHT, "▌" * (1 + int(time.time() * 2) % 3)))
        self.y += 2
        items = self.items()
        if 0 < self.shown <= len(items):
            # The last answer stays readable, under its own number and question.
            item = items[self.shown - 1]
            word, color, mark = self.verdict(item["a"])
            attempt = self.w("attempt", n=item["q"]["attempt"]) if self.state["arms"][self.arm]["repeat"] > 1 else ""
            self.rule(self.w("previous"), attempt, f"{item['q']['n']} ")
            for line in fit(clean(item["q"]["text"]), s.cols - 3, 2):
                self.line((QUESTION_OLD, line))
            self.rule(self.w("answer"))
            for line in fit(self.said(item["a"]), s.cols - 3, 6):
                self.line((ANSWER, line))
            self.line((color, f"{mark} {word}"), (WHITE, f"   {self.took(item['a'])}"))
        self.recent(skip=1)

    def answered(self, item: dict[str, Any], t: float) -> bool:
        """The finished question ``t`` seconds into its telling; True once everything is on the screen."""
        s, question, answer = self.s, item["q"], item["a"]
        self.current = question["key"]
        s.clear()
        wide = s.cols - 3
        thought = fit(one_line(answer["thought"]), wide, 6)
        if thought and answer["thought_cut"] and not thought[-1].endswith("..."):
            thought[-1] = dots(thought[-1], wide)
        did = self.w.steps(answer["steps"])
        did = did if len(did) <= 4 else [*did[:3], self.w("more_steps", n=len(did) - 3)]
        said = self.said(answer)
        letters = sum(map(len, thought))
        thought_s, did_s, said_s = min(4.0, letters / 80), 0.4 * len(did), min(2.5, len(said) / 45)
        whole = t >= thought_s + did_s + said_s + 0.5
        if whole:
            keys = [one["q"]["key"] for one in self.items()]
            self.shown = max(self.shown, keys.index(question["key"]) + 1)
        self.head(question, answer["after"])
        self.question(question)

        # Where the answer begins and ends is known from the start: it is as tall as its room allows, and the
        # log stands where it will stay while the rest is typed.
        begins = self.y + (1 + len(thought) if thought else 0) + (1 + len(did) if did else 0) + 1
        tall = max(1, min(4, (s.rows - 7 - begins) // 2))
        lines, high = self.sized(said, 5, tall)
        ends = begins + len(lines) * high + 2
        if thought:
            english = self.w("thought_english") if " the " in f" {answer['thought'].lower()} " else ""
            self.rule(self.w("thought"), self.w("thought_words") + english, f"- {answer['thought_words']} ")
            left = letters if t >= thought_s else int(letters * t / thought_s)
            for line in thought:
                part = line[: max(0, left)]
                self.line((THOUGHT, part), (WHITE, "█" if t < thought_s and 0 <= left < len(line) else ""))
                left -= len(line)
        t -= thought_s
        if did:
            if t > 0:
                self.rule(self.w("did"))
                count = len(did) if t >= did_s else 1 + int(t / 0.4)
                for place, step in enumerate(did[:count], 1):
                    self.line((WHITE, f"{place} "), (DID, step))
                self.y += len(did) - min(count, len(did))
            else:
                self.y += 1 + len(did)
        t -= did_s
        if t > 0:
            self.rule(self.w("answer"))
            self.text(ANSWER if answer["answer"] else LABEL, said, 5, tall, None if t >= said_s else int(len(said) * t / said_s))
        if whole:
            word, color, mark = self.verdict(answer)
            s.big(self.y, (color, f" {mark} {word}"), (WHITE, f"  {self.took(answer)}"))
        self.y = ends
        self.recent()
        return whole

    def play(self, item: dict[str, Any], hold: float, pace: float = 1.0) -> None:
        began, ready, run = time.time(), None, self.run_of(self.arm)
        # A run started again in the same folder takes the answer away with it.
        while (ready is None or time.time() - ready < hold) and self.state["arms"] and self.run_of(self.arm) == run:
            if self.answered(item, (time.time() - began) * pace) and ready is None:
                ready = time.time()
            self.frame()

    def message(self, *lines: Piece) -> None:
        self.current = None
        self.s.clear()
        if self.state["arms"]:
            self.head(None)
        y, half = 7, self.s.cols // 2
        for color, text in lines:
            for line in wrap(text, half - 1):
                self.s.big(y, (color, " " * ((half - cells(line)) // 2) + line))
                y += 2
            y += 1

    def result(self, arm: int) -> list[Piece]:
        stopped = self.state["arms"][arm]["status"] == "stopped"
        return [(WHITE, self.name(arm)), *([(LABEL, self.w("stopped"))] if stopped else []), *self.counts(self.state["arms"][arm]["now"])]

    def wait(self, seconds: float, *lines: Piece) -> None:
        until = time.time() + seconds
        while time.time() < until:
            self.message(*lines)
            self.frame()

    def between(self, arm: int) -> list[Piece]:
        return [(WHITE, self.w("next_arm", name=self.name(arm))), (LABEL, self.w("next_waiting"))]

    def final(self) -> list[Piece]:
        lines = [(WHITE, self.w("over"))]
        for arm, about in enumerate(self.state["arms"]):
            lines += [(LABEL, self.name(arm)), (WHITE, ", ".join(text for _, text in self.counts(about["now"])))]
        return lines

    # ---- live and replay

    def renew(self) -> None:
        """A run started again in the same folder begins from nothing."""
        now = [arm["run"] for arm in self.state["arms"]]
        for arm, run in enumerate(now):
            if arm < len(self.runs) and self.runs[arm] != run:
                self.shown_of[arm] = 0
        self.runs = now or self.runs

    def untold(self) -> list[dict[str, Any]]:
        """The answers not told yet, of all arms, in the order they came."""
        found = [item for arm in range(len(self.state["arms"])) for item in self.items(arm)[self.shown_of.get(arm, 0) :]]
        return sorted(found, key=lambda item: item["a"]["came"])

    def live(self) -> None:
        self.renew()
        # Opened halfway: the last answer is told, not all of them.
        for item in self.untold()[:-1]:
            self.shown_of[item["arm"]] = self.shown_of.get(item["arm"], 0) + 1
        self.arm = next((item["arm"] for item in self.untold()), 0)
        # The runs whose end was told, or was long past when this opened.
        closed = {arm["run"] for at, arm in enumerate(self.state["arms"]) if at != self.arm and arm["status"] in ("done", "stopped")}
        while True:
            self.renew()
            self.step(closed)

    def step(self, closed: set[str | None]) -> None:
        """The next thing to show: an answer that came, the question asked now, or how far the test is. Which arm it
        is about is what the server says, never read from the arms' order."""
        state, untold, running = self.state, self.untold(), self.state["running"]
        arms = state["arms"]
        if not arms:
            self.message(*([(WHITE, self.w("not_shown")), (LABEL, clean(self.refused))] if self.refused else [(WHITE, self.w("waiting"))]))
            self.frame()
            return
        about = untold[0]["arm"] if untold else running["arm"] if running else state["latest"]["arm"] if state["latest"] else 0
        over = [arm["status"] in ("done", "stopped") for arm in arms]
        if about != self.arm and over[self.arm] and not any(i["arm"] == self.arm for i in untold) and arms[self.arm]["run"] not in closed:
            closed.add(arms[self.arm]["run"])
            self.wait(15, *self.result(self.arm))
            return
        self.arm = about
        if untold:
            # Behind the test the telling gets shorter; nothing is left out.
            waiting = len(untold)
            self.play(untold[0], *((6.0, 1.0) if waiting == 1 else (3.0, 1.6) if waiting == 2 else (1.5, 3.0)))
            return
        question = next((q for q in state["questions"] if running and q["key"] == running["key"]), None)
        following = next((arm for arm, about_it in enumerate(arms) if about_it["status"] == "waiting"), None)
        if question:
            came = running["answered_at"]
            self.thinking(question, (came or time.time()) - running["asked_at"], "grading" if came else "thinking")
        elif running and self.shown:
            pass  # Between two questions: the answer stays.
        elif over[self.arm] and following is not None:
            if arms[self.arm]["run"] not in closed:
                closed.add(arms[self.arm]["run"])
                self.wait(15, *self.result(self.arm))
                return
            self.message(*self.between(following))
        elif all(over):
            self.message(*(self.final() if all(arm["status"] == "done" for arm in arms) else self.result(self.arm)))
        else:
            asked = arms[self.arm]["questions"]
            self.message((WHITE, self.w("starting")), *([(LABEL, self.w("question_count", n=asked))] if asked else []))
        self.frame()

    def replay(self) -> None:
        """Returns when a run was started again: what was being played is gone."""
        wanted = self.args.question and (self.args.question if "." in self.args.question else self.args.question + ".1")
        self.shown_of, runs = {}, [arm["run"] for arm in self.state["arms"]]

        def gone() -> bool:
            return [arm["run"] for arm in self.state["arms"]] != runs

        def finished() -> int:
            return sum(arm["now"]["finished"] for arm in self.state["arms"])

        arms = [i for i, arm in enumerate(self.state["arms"]) if arm["now"]["finished"] and self.args.only in (None, i + 1)]
        there = finished()
        for arm in arms:
            self.arm = arm
            for at, item in enumerate(self.items()):
                if wanted and item["q"]["key"] != wanted:
                    continue
                self.shown, self.source.moment = at, f"{arm}:{item['q']['key']}"
                # The clock runs through the time the question really took, only faster.
                began, took = time.time(), item["a"]["seconds"] or 0
                while not self.args.still and not gone() and (passed := time.time() - began) < self.args.think:
                    self.thinking(item["q"], took * passed / self.args.think)
                    self.frame()
                if not gone():
                    self.play(item, float("inf") if wanted else self.args.pause, 1000.0 if self.args.still else 1.0)
                if gone():
                    return
            if not wanted:
                self.wait(10, *self.result(arm))
                if arm != arms[-1] and not gone():
                    self.wait(8, *self.between(arms[arms.index(arm) + 1]))
            if gone():
                return
        while not gone():
            if finished() != there and (wanted or not arms):
                return  # What there was nothing to show of may be there now.
            if wanted:
                self.wait(1, (LABEL, self.w("no_such_answer")))
            else:
                self.wait(1, *(self.final() if len(arms) > 1 else self.result(arms[0]) if arms else [(LABEL, self.w("nothing_finished"))]))


# --------------------------------------------------------------------------- the left terminal

BLOCKS = " ▁▂▃▄▅▆▇█"
LIST_ROW = 24  # the gauges stand above it, whatever the window's size; the questions take the rest


def area(values: list[float | None], low: float, high: float, rows: int) -> list[str]:
    """A filled curve, one column a value, eight steps to a row; an unknown value leaves its column empty."""
    lines = []
    for row in reversed(range(rows)):
        line = ""
        for value in values:
            eighths = 0 if value is None else max(1, round((value - low) / (high - low) * rows * 8))
            line += BLOCKS[max(0, min(8, eighths - 8 * row))]
        lines.append(line)
    return lines


def along(lines: list[list[list[float]]], width: int) -> list[float | None]:
    """The curve's value at each column; a gap in the readings stays a gap."""
    end = max((line[-1][0] for line in lines), default=0)
    values: list[float | None] = []
    for column in range(width):
        t = end * column / max(1, width - 1)
        value = None
        for line in lines:
            if line[0][0] <= t <= line[-1][0]:
                after = next(point for point in line if point[0] >= t)
                before = [point for point in line if point[0] <= t][-1]
                share = (t - before[0]) / (after[0] - before[0]) if after[0] > before[0] else 0
                value = before[1] + share * (after[1] - before[1])
        values.append(value)
    return values


def latest(points: list[list[float]], width: int, every: float = 5.0) -> list[float | None]:
    """The last readings, one a column, the newest at the right."""
    values: list[float | None] = [None] * width
    for t, value in points:
        column = width - 1 - round((points[-1][0] - t) / every)
        if column >= 0:
            values[column] = value
    return values


class Left:
    def __init__(self, screen: Screen, shared: Path, words: Words) -> None:
        self.s, self.shared, self.w = screen, shared, words

    def gauge(self, row: int, name: str, words: str, share: float | None, value: str) -> None:
        width = max(0, self.s.cols - 18 - 13)
        full = round(width * min(1.0, share)) if share is not None else 0
        bar = ((LABEL, "▄" * full), (FAINT, "▄" * (width - full)))
        self.s.put(row, (WHITE, f" {name:<5}"), (LABEL, f"{words:<12}"), *bar, (WHITE, value.rjust(12)))

    def draw(self, told: dict[str, Any] | None) -> None:
        s = self.s
        s.clear()
        wide = max(2, s.cols - 7)
        shown = (told or {}).get("gauges") or {}
        old = not told or time.time() - told["at"] > STALE_S
        values = [value for line in shown.get("lines", []) for _, value in line]
        gauges = {} if old else shown.get("gauges") or {}
        # Kept readings without a connection: the last of them, called so.
        kept = bool(values) and not old and not shown["live"]
        now = None if old else shown.get("now") if not kept else values[-1]
        missing = " " + self.w("not_measured" if kept or (told and not old and not shown) else "no_reading")

        rule(s, 0, self.w("heat"))
        if now is not None and values:
            start = shown["start"] if shown["start"] is not None else values[0]
            s.big(1, (HEAT, f" {now}°"))
            s.put(3, (LABEL, f" {self.w('at_start' if shown['start'] is not None else 'first_reading')} "), (WHITE, f"{start}°"),
                  (LABEL, f"   {self.w('highest')} "), (WHITE, f"{shown['highest']}°"), (LABEL, "   " + self.w("last_reading") if kept else ""))  # fmt: skip
        else:
            s.big(1, (LABEL, missing))
        if values:
            low, high = (min(values) - 5) // 10 * 10, -(-(max(values) + 3) // 10) * 10
            for at, line in enumerate(area(along(shown["lines"], wide), low, high, 5)):
                label = f"{high:.0f}°" if at == 0 else f"{low:.0f}°" if at == 4 else ""
                s.put(4 + at, (LABEL, f"{label:>4} "), (HEAT, line))
            seconds = shown["lines"][-1][-1][0]
            left = self.w("ago", t=self.w.length(seconds)) if seconds else ""
            s.put(9, (LABEL, "     " + left + self.w("now").rjust(wide - len(left))))

        rule(s, 10, self.w("load"))
        load, points = gauges.get("load"), shown.get("load") or []
        if load is not None:
            s.big(11, (WHITE, " " + self.w.percent(load)), (LOAD, " " + self.w("idle" if load < 10 else "working" if load < 70 else "working_hard")))
        else:
            s.big(11, (LABEL, missing))
        if points:
            for at, line in enumerate(area(latest(points, wide), 0, 100, 4)):
                s.put(13 + at, (LABEL, f"{self.w.percent(100) if at == 0 else self.w.percent(0) if at == 3 else '':>4} "), (LOAD, line))
            left = self.w("minutes_ago", n=round(wide * 5 / 60))
            most = self.w("load_highest", p=self.w.percent(shown["load_highest"]))
            s.put(17, (LABEL, "     " + left + most.center(wide - len(left) - len(self.w("now"))) + self.w("now")))

        def share(used: str, total: str) -> float | None:
            return gauges[used] / gauges[total] if gauges.get(total) and used in gauges else None

        def sizes(used: str, total: str, unit: float) -> str:
            return f"{self.w.number(gauges[used] / unit)}/{self.w.number(gauges[total] / unit)} GB" if share(used, total) is not None else "-"

        cpu, full = gauges.get("cpu"), share("disk_used", "disk_total")
        rule(s, 18, self.w("computer"))
        self.gauge(19, "VRAM", self.w("card_memory"), share("card_used", "card_total"), sizes("card_used", "card_total", 1024))
        self.gauge(20, "RAM", self.w("main_memory"), share("mem_used", "mem_total"), sizes("mem_used", "mem_total", 1024**2))
        self.gauge(21, "CPU", self.w("processor"), cpu / 100 if cpu is not None else None, self.w.percent(cpu) if cpu is not None else "-")
        self.gauge(22, "SSD", self.w("disk"), full, self.w("disk_full", p=self.w.percent(full * 100)) if full is not None else "-")
        if "disk_read" in gauges:
            read, write = (f"{gauges[key] / 1e6:.0f} MB" for key in ("disk_read", "disk_write"))
            s.put(23, (LABEL, f"      {self.w('per_second')} "), (WHITE, read), (LABEL, self.w("reads")), (WHITE, write), (LABEL, self.w("writes")))

        last = s.rows - 1
        if told and told["note"] and shown and not shown["then"] and not kept:
            last -= 1
            s.put(last, (LABEL, " " + self.w("old_questions")))
        self.asked((told or {}).get("questions") or [], (told or {}).get("repeat", 1), LIST_ROW, last)

    def asked(self, questions: list[dict[str, Any]], wide: int, top: int, end: int) -> None:
        """One line a question; before it the result of each of its ``wide`` attempts told so far, and an arrow for the
        one being asked."""
        rule(self.s, top, self.w("questions"))
        rows = max(0, end - top - 1)
        here = next((i for i, q in enumerate(questions) if q["now"]), None)
        if here is None:
            here = max((i for i, q in enumerate(questions) if q["results"]), default=0)
        first = max(0, min(here - rows // 2, len(questions) - rows))

        def marks(question: dict[str, Any]) -> list[Piece]:
            found = [self.w.result(result)[1:] for result in question["results"]]
            return [*found, (WHITE, "►")] if question["open"] else found

        for at, q in enumerate(questions[first : first + rows]):
            begun, found = q["now"] or bool(q["results"]), marks(q)
            color = QUESTION if q["now"] else QUESTION_OLD if begun else LABEL
            number_color = WHITE if begun else LABEL
            text = fit(q["text"], self.s.cols - 6 - wide, 1) or [""]
            place = " " * max(0, wide - len(found)) + f" {q['n']:>2} "
            self.s.put(top + 1 + at, (WHITE, " "), *found, (number_color, place), (color, text[0]))

    def run(self, report: Path) -> None:
        told = None
        while True:
            told = left_there(self.shared) or told
            try:
                self.draw(told)
            except Exception:
                note_error(report)  # One odd reading must not close the screen in the middle of a recording.
            self.s.show()
            time.sleep(0.3)


def note_error(report: Path) -> None:
    report.write_text(traceback.format_exc(), encoding="utf-8")


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """What the right terminal shows, for the command and its windows alike."""
    parser.add_argument("--question", metavar="N[.ATTEMPT]", help="replay this one and stay on it")
    parser.add_argument("--still", action="store_true", help="with --question: its finished picture at once")
    parser.add_argument("--only", type=int, choices=(1, 2), help="replay: the first or the second arm alone")
    parser.add_argument("--think", type=float, default=4, help="replay: seconds of thinking shown")
    parser.add_argument("--pause", type=float, default=6, help="replay: seconds a finished question stays")


def main() -> None:
    from . import window  # Windows only; everything above draws anywhere

    parser = argparse.ArgumentParser(description="One of the two windows; haze-evalwall starts it.")
    parser.add_argument("side", choices=("left", "right"))
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--parent", type=int, required=True)
    parser.add_argument("--state-port", type=int, required=True)
    parser.add_argument("--replay", action="store_true")
    add_arguments(parser)
    args = parser.parse_args()
    report, shared = args.folder / f"{args.side}-error.txt", args.folder / SHARED
    try:
        sys.stdout.reconfigure(encoding="utf-8", newline="")  # type: ignore[union-attr]
        window.real_pixels()
        words = Words(Settings.from_screens((args.folder / SETTINGS).read_text(encoding="utf-8")))
        left = args.side == "left"
        cols, title = (window.LEFT_COLS, "window_left") if left else (window.RIGHT_COLS, "window_right")
        own = window.ConsoleWindow(args.side, cols, words(title), args.folder, args.parent)
        while not own.fitted:
            own.tend()
            time.sleep(FRAME_S)
        screen = Screen(own)
        if left:
            Left(screen, shared, words).run(report)
        source = Source(args.state_port)
        source.start()
        while source.state is None:
            own.tend()
            time.sleep(0.1)
        right = Right(args, screen, source, shared, words)
        while True:
            try:
                (right.replay if right.old else right.live)()
            except Exception:
                note_error(report)
                time.sleep(1)
    except (KeyboardInterrupt, SystemExit):
        pass
    except Exception:
        note_error(report)
        raise


if __name__ == "__main__":
    main()
