import datetime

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
