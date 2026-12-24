"""Takes out of the texts what must not be seen by whoever looks at the screen, or at a recording of it."""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_right
from collections.abc import Iterable, Iterator
from pathlib import Path

from .drawing import clean

HIDDEN = "•••"
FOLD = str.maketrans("ıİIşŞğĞüÜöÖçÇâÂîÎûÛ", "iiissgguuooccaaiiuu")
PORT_WORD = r"port(?:un|unu|una|unda|undan|u|ta|tan|a|lar\w{0,6})?"
# Each begins only where a word begins, so a long unbroken line is walked once and not once per letter.
PATTERNS = (
    r"(?<=[\"'`])[A-Za-z]:[\\/](?!/)[^\"'`\n]*(?=[\"'`])",  # in quotes a path may hold spaces
    # From a drive, a share, a variable or the home folder to the next space (Mask._private goes on from there).
    r"(?:(?<![A-Za-z])[A-Za-z]:(?![\\/]{2}\w+\.)|\\\\[^\s\\/]+|%\w+%|\$\{?(?:env:)?[A-Za-z_]\w*\}?|(?<!\w)~)"
    r"[\\/]+[^\s\"'`<>|,;)]*",
    r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)*",
    r"(?<![\w.-])[\w.-]+\.(?:ts\.net|local|lan|home|internal)\b(?::\d+)?",
    r"\blocalhost\b(?::\d+)?",
    r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.]*\d)(?::\d+)?",
    r"(?<![\w:])(?:[0-9a-f]{1,4}(?::[0-9a-f]{1,4}){0,6})?::(?:[0-9a-f]{1,4}(?::[0-9a-f]{1,4}){0,6})?(?![\w:])",  # IPv6
    r"(?<![\w:])[0-9a-f]{1,4}(?::[0-9a-f]{1,4}){7}(?![\w:])",
    r"(?<![\w:-])[0-9a-f]{2}(?:[:-][0-9a-f]{2}){5}(?![\w:-])",  # MAC
    # host:port. A bare word before a number is a label (``Toplam:12500``); a computer's name has a dot, a hyphen or
    # a digit in it, or its address goes on after the port.
    r"(?<![\w.:/-])(?=[A-Za-z][A-Za-z.-]*[\d.-])[A-Za-z][\w.-]*\w:\d{2,5}\b(?!:)",
    r"(?<![\w.:/-])[A-Za-z]\w*:\d{2,5}/\w",
    r"\b" + PORT_WORD + r"(?:\s+numara\w{0,6})?[\s:=#]{1,3}\d{2,5}\b",
    r"\b\d{2,5}(?:\s+numaral\w{1,3})?\s+" + PORT_WORD + r"\b",
    r"(?<![\w+])(?:\+|00)?(?:90[\s.-]?)?\(?0?[2-5]\d{2}\)?[\s.-]?\d{3}[\s.-]?\d{2}[\s.-]?\d{2}(?!\d)",  # phone
    # North American; with spaces alone it would be three ordinary numbers.
    r"(?<![\w+])(?:\+?1[\s.-]?)?(?:\([2-9]\d{2}\)[\s.-]?[2-9]\d{2}[\s.-]|[2-9]\d{2}([.-])[2-9]\d{2}\1)\d{4}(?!\d)",
    r"(?<![\w+])\+\d{1,3}(?:[\s.()-]{0,2}\d{2,4}){2,5}(?!\d)",
)
PRIVATE = [re.compile(pattern, re.IGNORECASE) for pattern in PATTERNS]
PROMPT_WORDS = 8
TOKEN = re.compile(r"\S+")
BEFORE, AFTER = "\"'`*_()[]{}<>,;:!?", "\"'`*_()[]{}<>,;:.!?"
IDENTIFIER = re.compile(r"[A-Za-z0-9]_[A-Za-z0-9]")
FILE_NAME = re.compile(
    r"\w\.(?:py|cs|[jt]sx?|mjs|css|html?|jsonl?|ya?ml|toml|ini|cfg|conf|env|md|txt|log|csv|xml|sql|sh|ps1|bat|cmd|exe|dll|"
    r"apk|zip|7z|tar|gz|pdf|docx?|xlsx?|pptx?|png|jpe?g|gif|webp|svg|ico|mp[34]|wav|ogg|m4a|mov|mkv|db|bak|lock|gguf)\b",
    re.IGNORECASE,
)
# A path of its own begins in this word, it does not go on from an earlier one.
OWN_START = re.compile(
    r"(?<![A-Za-z])[A-Za-z]:[\\/]|(?<![\w\\])\\\\[^\s\\/]|%\w+%[\\/]|\$\{?(?:env:)?[A-Za-z_]\w*\}?[\\/]|(?<!\w)~[\\/]|^/"
)
# A root inside a word: ``path=/home/x``, ``[x](/home/x)`` and scp's ``host:/x``.
INNER_ROOT = re.compile(r"[=(\[{,;\"'`<>|]/[^\s/]+/[^\s/]|\w:/[\w.]")
NAME_WORD = re.compile(r"[A-Z\u00c7\u011e\u0130\u00d6\u015e\u00dc0-9][\w-]*")
Span = tuple[int, int]


def folded(text: str) -> str:
    """Lower case without Turkish letters, the same length."""
    return "".join(char.lower() if len(char.lower()) == 1 else char for char in text.translate(FOLD))


def bare(word: str) -> str:
    return "".join(char for char in folded(word) if char.isalnum())


def read_text(path: Path) -> str:
    """``ValueError`` when it cannot be read for certain: a misread name would be shown, and nobody would notice."""
    data = path.read_bytes()
    # Windows PowerShell's own redirection writes UTF-16.
    text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
    if "\0" in text:
        raise ValueError("not a text in UTF-8")
    return text


def read_words(path: Path) -> list[str]:
    """A list of words to hide: one a line, ``#`` comments."""
    lines = (line.strip() for line in read_text(path).splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def name_pattern(word: str) -> str | None:
    """A listed name as it may be written: markup inside it, space or markup between its words, or every letter apart.
    A space inside one of its words is a border between two other words."""
    parts = re.findall(r"[^\W_]+", folded(unicodedata.normalize("NFC", word)))
    if not parts:
        return None
    marks = r"*_`~\u00ad\u200b-\u200d\u2060"
    whole = r"[\W_]{0,6}".join(rf"[{marks}]{{0,3}}".join(part) for part in parts)
    letters = "".join(parts)
    if len(letters) < 4:
        # A suffix written without an apostrophe is not taken for one after so short a name.
        return whole + r"(?![^\W_])"
    apart = rf"[\s.{marks}-]{{1,3}}".join(letters)
    return rf"(?:{apart}(?![^\W_])|{whole}[^\W_]*)"


def prompt_shingles(place: Path) -> set[tuple[str, ...]]:
    """Every run of ``PROMPT_WORDS`` words in the AI's instructions, a file or a folder, to know them again in a thought."""
    found: set[tuple[str, ...]] = set()
    paths = [place] if place.is_file() else [path for path in place.rglob("*") if path.suffix.lower() in (".md", ".txt")]
    for path in paths:
        words = [word for word in map(bare, read_text(path).split()) if word]
        found.update(tuple(words[i : i + PROMPT_WORDS]) for i in range(len(words) - PROMPT_WORDS + 1))
    return found


def is_place(token: str, folders: set[str]) -> bool:
    """Whether a word with a separator in it is a path or a local address. A slash alone says nothing: Turkish writes
    choices and dates with it. A path starts at a root or in a folder named to us, or names a file or an identifier."""
    if INNER_ROOT.search(token):
        return True
    if "://" in token:
        scheme, _, rest = token.partition("://")
        host = re.split(r"[/?#:]", rest, maxsplit=1)[0]
        return scheme.lower() not in ("http", "https") or "." not in host
    if "\\" in token:
        return True
    parts = token.split("/")
    return (
        parts[0] in (".", "..", "~")
        or (parts[0] == "" and len(parts) > 2)
        or parts[0].lower() in folders
        or any(IDENTIFIER.search(part) for part in parts)
        or FILE_NAME.search(parts[-1]) is not None
    )


class Mask:
    """Takes out of a text paths, addresses, ports, phone numbers, the given words and patterns, and passages of the
    prompts repeated in a thought or an answer.

    All of it is looked for in the text as it was, and cut together: nothing cut first can hide the rest from
    another rule. Then once more in what the screen will draw of it, where no markup stands inside an address any more.
    What has no such form and is on no list is not known here."""

    def __init__(
        self,
        words: Iterable[str] = (),
        shingles: set[tuple[str, ...]] | None = None,
        folders: Iterable[str] = (),
        patterns: Iterable[str] = (),
        thoughts_about: Iterable[str] = (),
    ) -> None:
        self.shingles = shingles or set()
        self.folders = {folder.lower() for folder in folders}
        self.patterns = [*PRIVATE, *(re.compile(pattern, re.IGNORECASE) for pattern in patterns)]
        names = [pattern for word in sorted(set(words), key=len, reverse=True) if (pattern := name_pattern(word))]
        self.names = re.compile(r"(?<![^\W_])(?:" + "|".join(names) + ")") if names else None
        # A thought that turns to its instructions quotes them, a tool's description too, which is in no file here.
        about = [(r"(?<!\w)" if word[0].isalnum() else "") + r"\s+".join(map(re.escape, folded(word).split())) for word in thoughts_about]
        self.about = re.compile("|".join(about)) if about else None
        # A run's texts come again with every change of its files; each is worked through once.
        self._done: dict[tuple[str, bool], str] = {}

    def __call__(self, text: str, thought: bool = False) -> str:
        key = (text, thought)
        if key not in self._done:
            shown = self._cut(unicodedata.normalize("NFC", text), thought)
            self._done[key] = self._cut(clean(shown), thought)
        return self._done[key]

    def _cut(self, text: str, thought: bool) -> str:
        return cut_out(text, [*self._private(text), *self._prompts(text), *(self._turns(text) if thought else ())])

    def _private(self, text: str) -> Iterator[Span]:
        hits = [match.span() for pattern in self.patterns for match in pattern.finditer(text) if match[0]]
        if "*" in text:  # An address with a part of it in italics is looked for without the stars.
            places = [at for at, char in enumerate(text) if char != "*"]
            plain = text.replace("*", "")
            found = (match.span() for pattern in self.patterns for match in pattern.finditer(plain) if match[0])
            hits += [(places[start], places[end - 1] + 1) for start, end in found]
        if self.names:
            hits += [match.span() for match in self.names.finditer(folded(text))]
        yield from hits
        tokens = [match.span() for match in TOKEN.finditer(text)]
        starts = [start for start, _ in tokens]
        # A part of a path, an address or a compound name gives the rest away: the whole word goes.
        touched = {bisect_right(starts, at) - 1 for start, end in hits for at in (start, end - 1)}
        # Folder names hold spaces, so a path may go on in a later word of its line. A backslash there says so, prose
        # has none. A slash does not, so there only the next word or words written like a name are taken with it.
        open_end: int | None = None
        named_end: int | None = None
        line_end = 0
        for index, (start, end) in enumerate(tokens):
            word = text[start:end]
            core = word.lstrip(BEFORE).rstrip(AFTER)
            if "\n" in text[line_end:start]:
                open_end = named_end = None
            line_end = end
            slashed = re.search(r"\w[\\/]|[\\/][\w.]", core) is not None
            compound = slashed or re.search(r"\w[@._-]+\w", core) is not None
            own = OWN_START.search(core) is not None
            goes_on = None if own else open_end if "\\" in core else named_end if slashed else None
            place = slashed and (index in touched or goes_on is not None or is_place(core, self.folders))
            if core and (place or (index in touched and compound)):
                at = start + word.index(core)
                yield at if goes_on is None else goes_on, at + len(core)
            if place and "://" not in core:
                open_end = end if "\\" in core else None
                named_end = end if own or goes_on is not None else None
            elif not NAME_WORD.fullmatch(word):
                named_end = None

    def _prompts(self, text: str) -> Iterator[Span]:
        words = [(match.span(), bare(match[0])) for match in TOKEN.finditer(text)] if self.shingles else []
        words = [(span, word) for span, word in words if word]
        for i in range(len(words) - PROMPT_WORDS + 1):
            if tuple(word for _, word in words[i : i + PROMPT_WORDS]) in self.shingles:
                yield words[i][0][0], words[i + PROMPT_WORDS - 1][0][1]

    def _turns(self, text: str) -> Iterator[Span]:
        """From a sentence with one of the ``thoughts_about`` in it to the end of its line."""
        at = 0
        for line in text.split("\n") if self.about else ():
            if self.about and (match := self.about.search(folded(line))):
                sentence = max(line.rfind(mark, 0, match.start()) for mark in ".!?") + 1
                sentence += len(line[sentence:]) - len(line[sentence:].lstrip())
                yield at + sentence, at + len(line)
            at += len(line) + 1


def cut_out(text: str, spans: list[Span]) -> str:
    shown: list[str] = []
    at = 0
    for start, end in sorted(spans):
        if start > at or not shown:
            shown += [text[at:start], HIDDEN]
        at = max(at, end)
    return "".join(shown) + text[at:]
