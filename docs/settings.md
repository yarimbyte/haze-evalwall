# Settings

`haze-evalwall run.jsonl --settings screen.toml`. Everything is optional.

```toml
language = "en"   # en or tr
name = "Kiki"     # what your AI is called on the screen

# What is said of a tool. Without a sentence, the screen says "Used weather", or "weather did not work".
[tools.weather]
done = "Looked at the weather"
error = "Could not reach the weather"

# Any text of the screen. The names are in src/haze_evalwall/languages/en.toml.
[words]
exam = "EXAM"
thinking = "{name} IS THINKING"
```

`--language` and `--name` on the command line go before the file.

## Results

Your own names in the place of the ready ones. `look` is `good`, `fair`, `bad`, `none` or `unknown`:

```toml
[results.pass]
word = "passed"
look = "good"

[results.fail]
word = "failed"
look = "bad"
```

## What is hidden

Useful when somebody else sees the screen or you record it. Hidden parts become `•••`.

Always hidden:

- file paths, e-mail addresses, IP and MAC addresses
- computer names that end in `.local`, `.lan`, `.home`, `.internal` or `.ts.net`, and `localhost`
- a port after the word port or after an address (`nas-1:5000`); a plain word with a number (`total:12500`) stays
- phone numbers that begin with `+` and the country code, and those written like `0532 000 00 00`, `(917) 555-0123` or
  `917-555-0123`; three ordinary numbers in a row can look like one
- the name of your computer and your user

Add your own:

```toml
[hide]
words = ["Example Ltd"]          # upper and lower case and spaces do not matter
word_files = ["names.txt"]       # the same, one a line; a line that begins with # is a comment
patterns = ["order-\\d+"]        # regular expressions
prompts = ["prompts"]            # your AI's instructions, .md and .txt: passages of them are hidden
folders = ["apps"]               # names of folders, to know a path such as apps/chat
thoughts_about = ["prompt"]      # when a thought turns to this, the rest of its line is hidden
```

A word of four letters or more is found with an ending too (`Kiki` hides `Kikis`); a shorter one only alone or before an
apostrophe.

Paths are relative to the settings file, and the files are UTF-8. When one is missing, cannot be read or has nothing to
hide in it, the screen does not open.

A test can also say itself what to hide, in the [`start`](format.md#start-a-run-begins) line of its record. That helps when
the screen is opened before the test and the test decides which model or instructions it uses.

**It knows forms and lists, nothing else.** A name that is on no list is shown. Look at the finished run yourself before
you show it to anybody. The record itself is not changed: everything is in it.
