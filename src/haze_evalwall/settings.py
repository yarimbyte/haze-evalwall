"""What the screen is told by the person who opens it: names, texts, results, the sentences of the tools, what to hide.

A settings file is TOML and changes only what it names; the rest is the language's own file in ``languages/``.
"""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from .mask import PROMPT_WORDS, name_pattern, prompt_shingles, read_words

LANGUAGES = Path(__file__).resolve().parent / "languages"
# How a result looks: a colour and a mark (screens.LOOKS).
RESULT_LOOKS = ("good", "fair", "bad", "none", "unknown")
TOOL_STATES = ("done", "error", "running")


class SettingsError(Exception):
    pass


def languages() -> list[str]:
    return sorted(path.stem for path in LANGUAGES.glob("*.toml"))


@dataclass
class Hide:
    """What :class:`~haze_evalwall.mask.Mask` hides besides what it knows by its form. The files are read already."""

    words: list[str] = field(default_factory=list)
    shingles: set[tuple[str, ...]] = field(default_factory=set)  # of the AI's instructions
    folders: list[str] = field(default_factory=list)  # a path that begins with one of these names is hidden
    patterns: list[str] = field(default_factory=list)  # regular expressions, upper and lower case alike
    # Words a thought is hidden from: the sentence with one in it, and the rest of its line.
    thoughts_about: list[str] = field(default_factory=list)


@dataclass
class Settings:
    language: str
    name: str
    arm: str
    decimal: str
    percent: str
    words: dict[str, str]
    problems: dict[str, str]
    # Each result's word and look, in the order they are counted.
    results: dict[str, dict[str, str]]
    # What is said of a tool: {"weather": {"done": "Looked at the weather", "error": "...", "running": "..."}}.
    tools: dict[str, dict[str, str]] = field(default_factory=dict)
    hide: Hide = field(default_factory=Hide)

    def say(self, word: str, **values: Any) -> str:
        return self.words[word].format(**{"name": self.name, **values})

    def for_screens(self) -> str:
        """What the two windows need, as text; what is to be hidden stays here."""
        kept = (one.name for one in fields(self) if one.name not in ("hide", "tools", "problems"))
        return json.dumps({name: getattr(self, name) for name in kept})

    @classmethod
    def from_screens(cls, text: str) -> Settings:
        return cls(problems={}, **json.loads(text))


def load(path: Path | None = None, language: str | None = None, name: str | None = None) -> Settings:
    """The settings of a file; ``language`` and ``name`` go before the file's."""
    try:
        given = tomllib.loads(path.read_text(encoding="utf-8-sig")) if path else {}
        return make(given, path.parent if path else Path(), language, name)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, SettingsError) as problem:
        raise SettingsError(f"{path}: {problem}" if path else str(problem)) from None


def make(given: Mapping[str, Any], base: Path = Path(), language: str | None = None, name: str | None = None) -> Settings:
    """``given``: what a settings file holds. ``base``: the folder its paths are relative to."""
    parts = {"language", "name", "results", "words", "tools", "hide"}
    _known(given, parts, "")
    language = language or _text(given, "language", "en")
    if language not in languages():
        raise SettingsError(f"language {language!r} is not one of: {', '.join(languages())}")
    own = tomllib.loads((LANGUAGES / f"{language}.toml").read_text(encoding="utf-8"))
    words = {**own["words"], "arm": own["arm"], "decimal": own["decimal"], "percent": own["percent"]}
    changed = _table(given, "words")
    _known(changed, words, "words.")
    for word in changed:
        words[word] = _sentence(_text(changed, word), own.get(word) or own["words"][word] + "{name}", f"words.{word}")
    return Settings(
        language=language,
        name=name or _text(given, "name", own["name"]),
        arm=words.pop("arm"),
        decimal=words.pop("decimal"),
        percent=words.pop("percent"),
        words=words,
        problems=own["problems"],
        results=_results(_table(given, "results")) or own["results"],
        tools=_tools(_table(given, "tools")),
        hide=_hide(_table(given, "hide"), base),
    )


def _known(table: Mapping[str, Any], names: Any, where: str) -> None:
    if unknown := sorted(set(table) - set(names)):
        raise SettingsError(f"there is no setting {where}{unknown[0]}")


def _table(given: Mapping[str, Any], name: str) -> dict[str, Any]:
    value = given.get(name, {})
    if not isinstance(value, dict):
        raise SettingsError(f"{name} is not a table")
    return value


def _text(table: Mapping[str, Any], name: str, default: str | None = None) -> str:
    value = table.get(name, default)
    if not isinstance(value, str):
        raise SettingsError(f"{name} is not a text")
    return value


def _sentence(text: str, own: str, name: str) -> str:
    """A changed text may leave out a place the original has ({n}), not bring one of its own."""
    places = {place: "" for place in ("n", "m", "s", "t", "p", "name", "arm", "tool") if "{" + place + "}" in own}
    try:
        text.format(**places)
    except (KeyError, IndexError, ValueError, AttributeError):
        may = " ".join("{" + place + "}" for place in places) or "none"
        raise SettingsError(f"{name}: the places it may have are: {may}") from None
    return text


def _results(table: dict[str, Any]) -> dict[str, dict[str, str]]:
    found = {}
    for name in table:
        about = _table(table, name)
        _known(about, ("word", "look"), f"results.{name}.")
        look = _text(about, "look", "none")
        if look not in RESULT_LOOKS:
            raise SettingsError(f"results.{name}.look is not one of: {', '.join(RESULT_LOOKS)}")
        found[name] = {"word": _text(about, "word", name), "look": look}
    return found


def _tools(table: dict[str, Any]) -> dict[str, dict[str, str]]:
    for name in table:
        about = _table(table, name)
        _known(about, TOOL_STATES, f"tools.{name}.")
        for state in about:
            _text(about, state)
    return table


def _hide(table: dict[str, Any], base: Path) -> Hide:
    """An entry that would hide nothing is a mistake: the screen would open, and nobody would notice."""
    _known(table, ("words", "word_files", "folders", "patterns", "prompts", "thoughts_about"), "hide.")
    for name, value in table.items():
        if not isinstance(value, list) or not all(isinstance(one, str) for one in value):
            raise SettingsError(f"hide.{name} is not a list of texts")
    folders = [folder.strip("/\\") for folder in table.get("folders", [])]
    for folder in folders:
        if not folder or re.search(r"[\s/\\]", folder):
            raise SettingsError(f"hide.folders: {folder!r} is not the name of one folder without spaces, so it would hide nothing")
    for pattern in table.get("patterns", []):
        if not pattern:
            raise SettingsError("hide.patterns: an empty one would hide nothing")
        try:
            re.compile(pattern)
        except re.error as problem:
            raise SettingsError(f"hide.patterns: {pattern!r}: {problem}") from None
    thoughts_about = [word.strip() for word in table.get("thoughts_about", [])]
    for word in [*table.get("words", []), *thoughts_about]:
        if name_pattern(word) is None:
            raise SettingsError(f"hide: {word!r} has no letter or digit, so it would hide nothing")
    words, shingles = list(table.get("words", [])), set()
    for path in (base / Path(one).expanduser() for one in table.get("word_files", [])):
        found = _read(read_words, path)
        if not any(map(name_pattern, found)):
            raise SettingsError(f"{path} has no word in it, so it would hide nothing")
        words += found
    for path in (base / Path(one).expanduser() for one in table.get("prompts", [])):
        if not (passages := _read(prompt_shingles, path)):
            raise SettingsError(f"{path} has no .md or .txt text of {PROMPT_WORDS} words or more, so it would hide nothing")
        shingles |= passages
    return Hide(words, shingles, folders, table.get("patterns", []), thoughts_about)


def _read(read: Callable[[Path], Any], path: Path) -> Any:
    if not path.exists():
        raise SettingsError(f"{path} is not there, so what it should hide would be shown")
    try:
        return read(path)
    except (OSError, ValueError):
        raise SettingsError(f"{path} cannot be read, so what it should hide would be shown; save it as UTF-8") from None
