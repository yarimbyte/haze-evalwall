# 🖥️ haze-evalwall

[🇹🇷 Türkçe](docs/README.tr.md)

Watch the test of your own AI live on two terminal windows.

One window shows the question, what the AI thought, what it did, its answer and the result. The other shows the list of
questions and how hot the AI's graphics card is. A finished test can be played again.

![Two terminal windows: on the left the gauges and the questions, on the right a question with its answer](docs/images/screen.png)

The test and the numbers in the picture are made up. You can watch the same test on your computer:
`haze-evalwall --example --name Kiki`.

## Is it for you?

- You test an AI with your own questions and want to see how it answers, not only the score
- You record or show a test and want private details hidden
- You compare two versions of your AI

haze-evalwall only shows a test. Asking the questions and grading the answers stays in your own test.

## Install

You need Python 3.11 or newer and [git](https://git-scm.com), nothing else:

```sh
pip install "haze-evalwall @ git+https://github.com/yarimbyte/haze-evalwall@v0.2.0"
haze-evalwall --example
```

## Watch your own test

1. Let your test write a record. This one is [examples/my_test.py](examples/my_test.py). Change its questions and answers in
   `TEST` by hand and put your own AI into `my_ai`:

   ```python
   import time

   from haze_evalwall import Record

   # Your questions, each with a word the right answer has in it. Change them by hand.
   TEST = {
       "sum": ("What is 17 times 24?", "408"),
       "capital": ("What is the capital of Australia?", "Canberra"),
       "days": ("How many days does a leap year have?", "366"),
       "planet": ("Which planet is closest to the sun?", "Mercury"),
   }


   def my_ai(question):
       time.sleep(5)  # your AI thinks here
       return "I think it is 408."


   with Record("run.jsonl", [{"id": id, "text": question} for id, (question, _) in TEST.items()]) as record:
       for id, (question, expected) in TEST.items():
           record.ask(id)
           answer = my_ai(question)
           record.answer(id, answer)
           record.result(id, "right" if expected in answer else "wrong")
   ```

2. Open the screen, in the same folder. It waits until the test begins:

   ```sh
   haze-evalwall run.jsonl
   ```

3. Start your test in another terminal.

If your AI tells what it thought and which tools it used, give them too, and the screen shows them:
`record.answer(id, answer, thought="...", steps=[{"tool": "weather"}])`.

Your test is not in Python? The record is a text file with five kinds of lines: [docs/format.md](docs/format.md).

## What else it does

| Command | What it does |
|---|---|
| `haze-evalwall run.jsonl --replay` | Plays the finished test again |
| `haze-evalwall run.jsonl --question 3` | Shows the third question and stays on it |
| `haze-evalwall --arm Old a.jsonl --arm New b.jsonl` | Compares two tests with the same questions |
| `haze-evalwall run.jsonl --language tr --name Kiki` | Turkish texts, and your AI's name |
| `haze-evalwall run.jsonl --settings screen.toml` | Your own texts, results and [hidden words](docs/settings.md) |
| `haze-evalwall run.jsonl --screen 2` | Opens on the second screen from the left |
| `haze-evalwall run.jsonl --gauges-ssh myserver` | Shows the gauges of the computer the AI runs on |

The windows are ordinary ones: minimise, move, resize or close them. Moving one takes the other along, and closing one
closes both. Esc closes them too.

## What works where

| | Windows | Mac, Linux |
|---|---|---|
| The two windows | Yes, tried on Windows 11 | No |
| Writing a record with `Record` | Yes | Yes |

The gauges are read over SSH from a Linux computer with an NVIDIA card. Your SSH key has to open it without a password,
and `nvidia-smi` has to be there. A card in the Windows computer itself, and other cards, are not read; the left window
then says "not measured".

## Good to know

- **Private details are hidden by their form or by your list.** File paths, e-mail and network addresses and
  many phone numbers become `•••`. A name nobody listed is shown, so [set what to hide](docs/settings.md#what-is-hidden)
  before you show the screen to others.
- The record itself holds everything as it was. Treat it like your test data.
- Nothing leaves your computer. The two windows get their data from a port that only your computer can reach.
- Your test does not depend on the screen. Open it late or close it, and the test goes on.

Our own assistant's tests are why we built this screen.

We wrote the code with the help of AI.

## Taking part

[CONTRIBUTING.md](CONTRIBUTING.md) explains how a change gets in, [SECURITY.md](SECURITY.md) how to report a security
problem, and [CHANGELOG.md](CHANGELOG.md) what changed. Licensed under the [Apache License 2.0](LICENSE).

More projects and videos: [yarimbyte](https://github.com/yarimbyte) · [YouTube](https://www.youtube.com/@yarimbyte) · [Instagram](https://www.instagram.com/yarimbyte)
