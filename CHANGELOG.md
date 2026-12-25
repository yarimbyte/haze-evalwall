# Changelog

Versions follow semantic versioning. The version is in `VERSION` and in the git tag (`v0.1.0`).

## Unreleased

## 0.2.0

- A run can say itself what to hide: `hide` in the `start` line of the record, `hide=` of `Record`. It works too when the
  screen was opened before the run. Records without it stay as they are.
- A result can say why there is no answer: `reason` in its line, `reason=` of `Record.result`. The screen shows it where the
  answer would stand.
- For a program that opens the screen itself: `app.main` takes the ports it may use, and `--settings`, `--language` and
  `--name` are refused next to the program's own settings instead of being left aside.
- Both READMEs say that the code was written with the help of AI.

## 0.1.0

First version.

- Two windows show a test while it runs: the question, the thought, the answer, the result and the counts, with the list
  of questions and the gauges of the AI's computer beside them.
- `--replay` plays a finished test again, `--arm` compares two, `--example` shows a made-up one.
- `Record` writes the record from Python. The format is open, so any language can write it.
- English and Turkish. Every text, the results and what is hidden can be set.
