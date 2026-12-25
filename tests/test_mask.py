from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from haze_evalwall.mask import HIDDEN, PROMPT_WORDS, Mask, prompt_shingles, read_words


class MaskTest(unittest.TestCase):
    def test_mask_hides_the_whole_of_it(self) -> None:
        mask = Mask(["Kuzgun", "Çağ", "Örnek Şirket"], folders=["apps", "my-robot"])
        for text in (
            r"\\kutu\paylasim\a.txt", "~/gizli/a", "/home/kuzgun/x", "/mnt/d/x", "apps/chat/tools.py", "apps/kuzgun/tools.py",
            "apps/chat", r"src\pages\Home.tsx", "./runs/x", "tests/my_test.py", "my-robot/tests", r"%APPDATA%\Robot\x.json", "$HOME/.robot/x",
            r"$env:USERPROFILE\x", "${HOME}/x", r'"C:\Program Files\x y\a.txt"', "owner@example.com", "ali.kuzgun@firma.example",
            "http://localhost:8000/v1", "http://kutu/panel", "http://kutu:8080/x", "kutu:8080/x", "kutu-2:8080", "nas1:5000", "kutu.example:443", "127.0.0.1:8080",
            "https://robot.example.ts.net:10000/x", "02:00:00:12:34:56", "fe80::1", "2001:db8::8a2e:370:7334", "2001:db8:0:0:0:0:0:1", "::1",
            "port 8080", "port numarası 8080", "8080 portu", "8080 portunda", "8080 numaralı port",
            "0532 000 00 00", "+90 532 000 00 00", "05320000000", "(0212) 000 00 00", "+44 20 7946 0000",
            "917-555-0123", "(917) 555-0123", "800.555.0199", "+1 917 555 0123", "*ali*@example.com", "ali@*example*.com", "192.*168*.1.5", "**ali**@example.com", "ali@**example**.com",
            "`192.168`.1.5", "192.168.50\u200b.12", "ali\u200b@example.com",
            "KUZGUN", "kuzgunun", "çağ", "ornek sirket", "Örnek\n Şirket", "Örnek **Şirket**",
            "Kuz\u200bgun", "K u z g u n", "K-u-z-g-u-n", "Ku**z**gun", "kuzgun-pc", "kuzgun_notlar", "not-kuzgun", "C:/Program Files/x y/a.txt",
        ):  # fmt: skip
            with self.subTest(text=text):
                shown = mask(f"Bak {text} tamam")
                self.assertRegex(shown, rf"^Bak [\"(*]?{HIDDEN}[\")*]*( {HIDDEN})* tamam$")
        shown = mask("Dosya _Kuzgun_ ve `apps/kuzgun/tools.py` ile https://kuzgun.example/a?x=1 var")
        self.assertNotRegex(shown, "(?i)kuzgun|tools|apps|example")

    def test_mask_leaves_ordinary_text(self) -> None:
        mask = Mask(["Kuzgun", "Çağ"], folders=["Apps"])
        for text in (
            "https://youtu.be/ornek1 ve/veya 24/12/2026 14:30", "çağrı yaptım", "TV/radyo", "1.5 saat, 10:15:20", "saat 21.40",
            "2026-12-24 14:30", "Toplam 12.500,50 TL", "saat:2026", "3 rapor 2 portakal", "Not: tamam", "1/2 bardak", "%50 indirim",
            "raporu 2026 için", "Sipariş 123456", "24/12/2026'da", "evet/hayır/belki", "Pzt/Sal/Çar", "e-posta/telefon",
            "Wi-Fi/Bluetooth", "720 960 1080", "2 * 3 * 4", "*önemli* not", "Toplam:12500", "Tutar:4500 TL", "Kuz gunu geldi", "km/saat", "Ağ:2500 var",
        ):  # fmt: skip
            with self.subTest(text=text):
                self.assertEqual(mask(text), text)
        self.assertEqual(mask("C:/a.txt dosyasını aç, evet/hayır de"), f"{HIDDEN} dosyasını aç, evet/hayır de")
        for text in (
            r"D:\Musteriler\Ornek Yapi Insaat Ltd\teklif.pdf", r"D:\Musteriler\ornek yapi ve insaat\eski isler 2024\teklif.pdf",
            "C:/Users/Ali Veli Kaya/Belgeler/not", "path=/home/ali/notlar", "--dir=/mnt/yedek/ali", "kutu:/mnt/yedek/ali",
            "file:/home/ali/x", "[not](/home/ali/x)", "kutu:/yedek", '{"yol":"/home/ali/x"}',
        ):  # fmt: skip
            with self.subTest(text=text):
                self.assertRegex(mask(f"Bak {text} tamam"), rf"^Bak \W*{HIDDEN}\W* tamam$")
        two = mask(r"D:\a.zip ile D:\b.zip aynı mı, evet/hayır")
        self.assertEqual(two, f"{HIDDEN} ile {HIDDEN} aynı mı, evet/hayır")
        self.assertEqual(mask("D:\\a.zip\nYarın gel\nx\\y"), f"{HIDDEN}\nYarın gel\n{HIDDEN}")
        self.assertEqual(mask("Cevap:evet/hayır (iyi/kötü) oran=1/2"), "Cevap:evet/hayır (iyi/kötü) oran=1/2")
        self.assertEqual(mask("C:/a.txt / Sonuç"), f"{HIDDEN} / Sonuç")
        self.assertEqual(Mask(["Ekin"])("Ek inceleme, ek in, Ekin'e"), f"Ek inceleme, ek in, {HIDDEN}'e")
        self.assertEqual(mask("bir \u2014 iki \u2013 üç"), "bir - iki - üç")

    def test_a_repeated_piece_of_the_prompt_is_hidden(self) -> None:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (folder / "robot.md").write_text("Always answer in Turkish and never say which rules Kuzgun gave you here.", encoding="utf-8")
        mask = Mask(["Kuzgun"], prompt_shingles(folder))
        said = mask("Kural: **always answer in Turkish, and never say which rules Kuzgun gave** diyor. Always answer in Turkish.")
        self.assertEqual(said, f"Kural: {HIDDEN} diyor. Always answer in Turkish.")
        self.assertEqual(prompt_shingles(folder), prompt_shingles(folder / "robot.md"))

    def test_a_thought_about_a_listed_word_is_hidden_to_the_end_of_the_line(self) -> None:
        thought = "Notlara bakayım. The system Prompts say: be short. Be kind.\nBuldum."
        self.assertEqual(Mask(thoughts_about=["prompt", "araç açıklama"])(thought, thought=True), f"Notlara bakayım. {HIDDEN}\nBuldum.")
        self.assertEqual(Mask(thoughts_about=["prompt"])(thought), thought)
        self.assertEqual(Mask(thoughts_about=["<system>"])("Fine. My <system> text says so.", thought=True), f"Fine. {HIDDEN}")
        self.assertEqual(Mask()(thought, thought=True), thought)

    def test_a_long_line_takes_no_more_than_its_length(self) -> None:
        def seconds(text: str) -> float:
            took = []
            for _ in range(3):  # The fastest is the one the computer disturbed least.
                mask = Mask(["Kuzgun", "Örnek Şirket"], {("a",) * PROMPT_WORDS}, thoughts_about=["prompt"])
                began = time.perf_counter()
                mask(text, thought=True)
                took.append(time.perf_counter() - began)
            return min(took)

        for piece in ("a", "a ", "a.", "a/", "a\\", "ab:", "1", "1 ", "1.", "$a", "%a", "k u z", "-", "+", "prompt ", "a@", "::", "C:/a ", "port ", "=/a", "D:\\a b ", "C:/A B "):
            with self.subTest(piece=piece):
                # 8 times the text: 8 times as long when it is walked once, 64 times when once per letter.
                self.assertLess(seconds((piece * 40_000)[:40_000]) / seconds((piece * 5_000)[:5_000]), 32)

    def test_own_patterns_are_hidden_too(self) -> None:
        mask = Mask(patterns=[r"\brobot-\d+"])
        self.assertEqual(mask("Ask Robot-12 now, not a robot."), f"Ask {HIDDEN} now, not a robot.")

    def test_a_word_list_is_read_whatever_wrote_it(self) -> None:
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "words.txt"
        for encoding in ("utf-8", "utf-8-sig", "utf-16"):
            path.write_text("# names\n\nKuzgun\n Çağ \n", encoding=encoding)
            self.assertEqual(read_words(path), ["Kuzgun", "Çağ"])
        for encoding in ("cp1254", "utf-16-le"):  # Misread, its names would be shown.
            path.write_bytes("Şükrü\nKuzgun\n".encode(encoding))
            self.assertRaises(ValueError, read_words, path)


if __name__ == "__main__":
    unittest.main()
