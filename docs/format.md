# The record

One file for one test run. Each line is a JSON object, the file is UTF-8, and lines are only added at the end. Every line
ends with a newline, the last one too: without it the screen takes the line for one still being written. Close or flush
the file after every line, so that the screen sees it at once.

```json
{"event": "start", "at": 1766600000, "format": 1, "questions": [{"id": "q1", "text": "Will it rain tomorrow?"}]}
{"event": "ask", "at": 1766600001, "id": "q1"}
{"event": "answer", "at": 1766600013, "id": "q1", "thought": "I need the forecast.", "steps": [{"tool": "weather"}], "answer": "Yes, in the afternoon."}
{"event": "result", "at": 1766600013, "id": "q1", "result": "right", "seconds": 12.4}
{"event": "end", "at": 1766600014}
```

Every line has `event` and `at`, the moment in seconds since 1970 (Unix time).

## `start`: a run begins

| Field | What |
|---|---|
| `format` | `1` |
| `questions` | All questions of the run, in order. Each has an `id` of its own and a `text`. With `"follow_up": true` the screen says that the question goes on from the one before |
| `repeat` | How often each question is asked. Without it, once |
| `hide` | What the screen hides in this run besides its [settings](settings.md#what-is-hidden): `{"words": ["my-model-7b"], "prompts": ["prompts"]}`. Paths of `prompts` are relative to the record's folder. When one cannot be read, the screen shows nothing of the run |

A file may hold several runs, one after the other. The screen shows the last one.

## `ask`: a question goes to the AI

`id`, and `attempt` when questions are repeated: `1` for the first time, `2` for the second. Without it, `1`. The other
lines name their question the same way.

Ask one question at a time. When several are open, the screen shows the one asked last of them. A question is open from
its `ask` to its `result`; asked once more before that, it starts over; the clock on the screen runs from the `at` of `ask` to the `at` of `answer`.

## `answer`: what came back

| Field | What |
|---|---|
| `answer` | The answer. Without it, the screen says that the AI said nothing |
| `thought` | What it thought before that |
| `steps` | What it did on the way, in order: `{"tool": "weather", "state": "done"}` or a sentence of your own, `{"text": "Looked at the weather"}`. `state` is `done`, `error` or `running`; without it, `done` |

Leave the line out when no answer came, for example after a timeout.

## `result`: how it went

| Field | What |
|---|---|
| `result` | `right`, `flawed`, `wrong`, `skipped`, `unmeasured`, or a name from your [settings](settings.md#results) |
| `seconds` | How long the answer took. Without it, the answer does not count for the average |
| `reason` | Why there is no answer, in a sentence, such as `"The time was up."`. The screen shows it where the answer would stand |

Each answer has one result. Your test decides it; the screen only counts.

## `end`: the run is over

Write it also when the test stops early. The screen then says so instead of waiting.

## When a line is not like this

The screen says in which line something is wrong, without quoting it, until a later run begins in the file. Fields of a line that are not listed here are left alone, so you can add your own; inside `hide` an unknown name is a mistake.
