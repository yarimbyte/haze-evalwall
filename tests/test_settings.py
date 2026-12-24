from __future__ import annotations

import string
import tempfile
import tomllib
import unittest
from pathlib import Path

from haze_evalwall import example, screens, settings
from haze_evalwall.settings import Settings, SettingsError, load, make


def places(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


class LanguagesTest(unittest.TestCase):
    def test_every_language_says_the_same_things(self) -> None:
        english = tomllib.loads((settings.LANGUAGES / "en.toml").read_text(encoding="utf-8"))
        self.assertEqual(settings.languages(), ["en", "tr"])
        for language in settings.languages():
            own = tomllib.loads((settings.LANGUAGES / f"{language}.toml").read_text(encoding="utf-8"))
            self.assertEqual(own.keys(), english.keys())
            for part in ("words", "problems", "results"):
                self.assertEqual(own[part].keys(), english[part].keys())
            for part in ("words", "problems"):
                for word, text in own[part].items():
                    self.assertEqual(places(text), places(english[part][word]), f"{language}: {word}")
            for name, about in own["results"].items():
                self.assertEqual(about["look"], english["results"][name]["look"])

    def test_the_example_is_there_in_every_language(self) -> None:
        for language in settings.languages():
            used = {step["tool"] for asked in example.TESTS[language] for step in asked.steps}
            self.assertEqual(used, set(example.TOOLS[language]))
            self.assertLessEqual({asked.result for asked in example.TESTS[language]}, set(make({}, language=language).results))

    def test_every_look_is_drawn(self) -> None:
        self.assertEqual(set(screens.LOOKS), set(settings.RESULT_LOOKS))


class LoadTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def load(self, text: str, **more: str) -> Settings:
        path = self.root / "screen.toml"
        path.write_text(text, encoding="utf-8")
        return load(path, **more)

    def test_a_file_changes_only_what_it_names(self) -> None:
        plain = load()
        self.assertEqual((plain.language, plain.name, plain.results["right"]["word"]), ("en", "AI", "right"))
        own = self.load('language = "tr"\nname = "Robot"\n[words]\nthinking = "{name} DÜŞÜNÜYOR"\n[tools.weather]\ndone = "Havaya baktı"\n')
        self.assertEqual((own.say("thinking"), own.say("question"), own.tools["weather"]["done"]), ("Robot DÜŞÜNÜYOR", "SORU", "Havaya baktı"))
        self.assertEqual(self.load('language = "tr"\nname = "Robot"', language="en", name="Kiki").name, "Kiki")

    def test_own_results_take_the_place_of_the_ready_ones(self) -> None:
        own = self.load('[results.pass]\nword = "passed"\nlook = "good"\n[results.fail]\nlook = "bad"\n')
        self.assertEqual(own.results, {"pass": {"word": "passed", "look": "good"}, "fail": {"word": "fail", "look": "bad"}})

    def test_what_to_hide_is_found_beside_the_file(self) -> None:
        (self.root / "names.txt").write_text("Kuzgun\n", encoding="utf-8")
        own = self.load('[hide]\nwords = ["x"]\nword_files = ["names.txt"]\nfolders = ["apps/"]\n')
        self.assertEqual(own.hide.folders, ["apps"])
        self.assertEqual(own.hide.words, ["x", "Kuzgun"])

    def test_a_mistake_is_told(self) -> None:
        (self.root / "empty.txt").write_text("# names\n", encoding="utf-8")
        (self.root / "ansi.txt").write_bytes("Şükrü\n".encode("cp1254"))
        (self.root / "prompts").mkdir()
        (self.root / "prompts" / "system.yaml").write_text("text: always answer in Turkish and say nothing else at all", encoding="utf-8")
        for text, told in (
            ("nmae = 'x'", "nmae"), ("name = 1", "name"), ("language = 'xx'", "en, tr"), ("[words]\nthinkin = 'x'", "words.thinkin"),
            ("[words]\nseconds = '{m} s'", "{n}"), ("[words]\nseconds = '{n'", "{n}"), ("[words]\nseconds = '{n.x}'", "{n}"),
            ("[words]\npercent = '{name}'", "{n}"),
            ("[results.ok]\nlook = 'green'", "good, fair"), ("[tools.x]\nfinished = 'x'", "tools.x.finished"),
            ("[hide]\nwords = 'x'", "hide.words"), ("[hide]\npatterns = ['(']", "hide.patterns"),
            ("[hide]\nword_files = ['gone.txt']", "gone.txt"), ("[hide]\nprompts = ['gone']", "gone"), ("= x", "screen.toml"),
            ("[hide]\nwords = ['***']", "***"), ("[hide]\npatterns = ['']", "hide.patterns"), ("[hide]\nfolders = ['/']", "hide.folders"),
            ("[hide]\nfolders = ['a/b']", "hide.folders"), ("[hide]\nword_files = ['empty.txt']", "empty.txt"),
            ("[hide]\nword_files = ['ansi.txt']", "UTF-8"), ("[hide]\nprompts = ['prompts']", "prompts"),
        ):  # fmt: skip
            with self.subTest(text=text), self.assertRaises(SettingsError) as caught:
                self.load(text)
            self.assertIn(told, str(caught.exception))
        with self.assertRaises(SettingsError):
            load(self.root / "gone.toml")

    def test_the_windows_get_no_list_of_what_is_hidden(self) -> None:
        own = make({"name": "Robot", "hide": {"words": ["Kuzgun"]}})
        self.assertNotIn("Kuzgun", own.for_screens())
        again = Settings.from_screens(own.for_screens())
        self.assertEqual((again.name, again.words, again.results, again.hide.words), ("Robot", own.words, own.results, []))


if __name__ == "__main__":
    unittest.main()
