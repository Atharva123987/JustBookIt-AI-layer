import asyncio
import datetime

import pytest

import agent
from tools import show_dates


def test_intent_prompt_uses_todays_date_in_india(monkeypatch):
    # 19:00 UTC on the 25th is already the 26th in India.
    now = datetime.datetime(2026, 12, 25, 19, 0, tzinfo=datetime.timezone.utc).astimezone(show_dates.IST)
    monkeypatch.setattr(agent, "now_ist", lambda: now)
    prompt = agent.intent_prompt()
    assert "Saturday 2026-12-26 00:30" in prompt
    assert '"time": "2026-12-26"' in prompt and '"time": "2026-12-27"' in prompt
    assert "{{" not in prompt


@pytest.mark.parametrize(
    "text, intent, count, seats",
    [
        ("book movie", "book_movie", None, None),
        ("show seats", "query_seats", None, None),
        ("show movie timetable", "movie_show_timetable", None, None),
        ("2 seats", "book_movie", 2, None),
        ("Book seats H11, H12", "book_movie", None, ["H11", "H12"]),
        ("book seat a1 and B 2", "book_movie", None, ["A1", "B2"]),
    ],
)
def test_button_texts_have_a_fixed_meaning(text, intent, count, seats):
    result = agent.button_intent(text)
    assert (result["intent"], result["noOfSeats"], result["seatNumbers"]) == (intent, count, seats)


@pytest.mark.parametrize("text", ["", None, "hello", "book movie Dune", "0 seats", "book seats for Dune", "A2, J2"])
def test_other_texts_are_left_to_the_llm(text):
    assert agent.button_intent(text) is None


def test_seat_confirmation_books_without_asking_the_llm(monkeypatch):
    seen = {}
    monkeypatch.setattr(agent, "call_llm", lambda q: pytest.fail("LLM asked to read a button text"))
    monkeypatch.setattr(agent, "generate_chatbot_response", lambda o, q: "ok")

    def fake(token, intent, user_input, device):
        seen.update(intent)
        return agent.OrchastratorResponse({"data": 1}, intent["intent"])

    monkeypatch.setattr(agent, "orchastrator", fake)
    res = asyncio.run(agent.process_query("book movie", "t", {"seatNumbers": ["H11"], "showId": "s"}, "d"))
    assert res.intent == "book_movie" and seen["intent"] == "book_movie"
