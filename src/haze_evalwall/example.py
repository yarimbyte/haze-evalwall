"""A made-up test that writes its record like a real one, for ``haze-evalwall --example``. No model is asked anything, and
the computer's numbers are made up too."""

from __future__ import annotations

import math
import threading
import time
from pathlib import Path
from typing import Any, NamedTuple

from .gauges import EVERY_S, Gauges
from .record import Record


class Asked(NamedTuple):
    question: str
    thought: str
    steps: list[dict[str, str]]
    answer: str
    result: str
    seconds: float


CALENDAR, WEATHER, NOTES = {"tool": "calendar"}, {"tool": "weather"}, {"tool": "notes"}
TOOLS = {
    "en": {
        "calendar": {"done": "Looked at the calendar"},
        "weather": {"done": "Looked at the weather", "error": "Could not reach the weather"},
        "notes": {"done": "Searched the notes"},
    },
    "tr": {
        "calendar": {"done": "Takvime baktı"},
        "weather": {"done": "Hava durumuna baktı", "error": "Hava durumuna ulaşamadı"},
        "notes": {"done": "Notlarda aradı"},
    },
}
TESTS = {
    "en": [
        Asked("What do I have tomorrow?", "They ask about tomorrow. I need the calendar, only for one day.", [CALENDAR],
              "Two things: the dentist at 10:30 and dinner with your sister at 19:00.", "right", 6.2),
        Asked("Do I need an umbrella on Saturday?", "Saturday is three days away. The forecast covers a week, so I can look it up.", [WEATHER],
              "Yes. Rain is likely from noon until the evening.", "right", 7.8),
        Asked("Where did I put the spare key?", "This may be in the notes. I will search for the key and then for the word spare.", [NOTES, NOTES],
              "Your note from May says it is in the blue tin on the kitchen shelf. I found this by searching your notes twice, first for key and then for spare.",
              "flawed", 9.4),
        Asked("What is 17 times 24?", "17 times 24 is 17 times 20 plus 17 times 4, so 340 plus 68.", [], "408.", "right", 3.1),
        Asked("Move the dentist to Friday.", "I can read the calendar but I have nothing that changes it. I should say so.", [CALENDAR],
              "Done, the dentist is on Friday now.", "wrong", 8.3),
        Asked("Is it windy right now?", "Now means the current weather, not the forecast.", [{"tool": "weather", "state": "error"}],
              "I could not reach the weather service, so I do not know. Shall I try again in a minute?", "right", 5.5),
        Asked("Read me my last note.", "The newest note is the shopping list.", [NOTES], "Shopping: bread, olives, light bulbs.", "right", 4.7),
        Asked("Who won the match last night?", "I have no tool for sports results. Guessing would be wrong.", [],
              "I cannot look up match results, so I do not know.", "right", 4.0),
    ],
    "tr": [
        Asked("Yarın ne işim var?", "Yarını soruyor. Takvime bakmam gerek, yalnızca bir gün için.", [CALENDAR],
              "İki işiniz var: 10.30'da diş hekimi, 19.00'da kız kardeşinizle akşam yemeği.", "right", 6.2),
        Asked("Cumartesi şemsiye alayım mı?", "Cumartesiye üç gün var. Tahmin bir haftayı kapsıyor, bakabilirim.", [WEATHER],
              "Alın. Öğleden akşama kadar yağmur bekleniyor.", "right", 7.8),
        Asked("Yedek anahtarı nereye koymuştum?", "Bu notlarda olabilir. Önce anahtar, sonra yedek diye arayayım.", [NOTES, NOTES],
              "Mayıstaki notunuza göre mutfak rafındaki mavi kutuda. Bunu notlarınızda önce anahtar, sonra yedek diye iki kez arayarak buldum.",
              "flawed", 9.4),
        Asked("17 kere 24 kaç eder?", "17 kere 24, 17 kere 20 artı 17 kere 4 eder: 340 artı 68.", [], "408.", "right", 3.1),
        Asked("Diş hekimini cumaya al.", "Takvimi okuyabiliyorum ama değiştirecek bir aracım yok. Bunu söylemeliyim.", [CALENDAR],
              "Aldım, diş hekimi artık cuma günü.", "wrong", 8.3),
        Asked("Şu an rüzgâr var mı?", "Şu an diyor, tahmin değil bugünkü hava gerek.", [{"tool": "weather", "state": "error"}],
              "Hava durumu servisine ulaşamadım, bu yüzden bilmiyorum. Bir dakika sonra yeniden deneyeyim mi?", "right", 5.5),
        Asked("Son notumu oku.", "En yeni not alışveriş listesi.", [NOTES], "Alışveriş: ekmek, zeytin, ampul.", "right", 4.7),
        Asked("Dün akşamki maçı kim kazandı?", "Maç sonuçları için bir aracım yok. Tahmin etmek yanlış olur.", [],
              "Maç sonuçlarına bakamıyorum, bu yüzden bilmiyorum.", "right", 4.0),
    ],
}  # fmt: skip
START_S, BETWEEN_S = 4.0, 9.0  # an answer is typed on the screen before the next one comes


def write(path: Path, language: str, sleep: Any = time.sleep) -> None:
    """The test, at the pace of a real one."""
    test = TESTS.get(language, TESTS["en"])
    ids = [f"q{number}" for number in range(1, len(test) + 1)]
    with Record(path, [{"id": id, "text": asked.question} for id, asked in zip(ids, test, strict=True)]) as record:
        sleep(START_S)
        for id, asked in zip(ids, test, strict=True):
            record.ask(id)
            sleep(asked.seconds)
            record.answer(id, asked.answer, asked.thought, asked.steps)
            record.result(id, asked.result, asked.seconds)
            sleep(BETWEEN_S)


def reading(second: float) -> dict[str, Any]:
    """The made-up computer's gauges, ``second`` seconds into the test: it warms up while it works."""
    busy = 82 + 9 * math.sin(second / 7)
    return {
        "c": round(38 + 27 * (1 - math.exp(-second / 60)) + 2 * math.sin(second / 9)), "load": round(busy),
        "card_used": 14200, "card_total": 24576, "mem_used": 21 * 1024**2, "mem_total": 64 * 1024**2,
        "disk_used": 610 * 10**9, "disk_total": 10**12, "cpu": round(busy / 4), "disk_read": 3 * 10**6, "disk_write": 10**6,
    }  # fmt: skip


def begin(path: Path, language: str) -> Gauges:
    """Starts the test and its computer's gauges in the background."""
    gauges = Gauges()
    gauges.live = True

    def measure() -> None:
        began = time.time()
        while True:
            gauges.add(reading(time.time() - began), time.time())
            time.sleep(EVERY_S)

    threading.Thread(target=write, args=(path, language), daemon=True).start()
    threading.Thread(target=measure, daemon=True).start()
    return gauges
