"""A test with two questions that writes its record. Put your own AI into my_ai()."""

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
