from types import SimpleNamespace

import pytest

from api_client import embedding_client


def test_provider_error_says_why(monkeypatch):
    response = SimpleNamespace(ok=False, status_code=400, text='{"error": "DEGRADED function cannot be invoked"}')
    monkeypatch.setattr(embedding_client.requests, "post", lambda *a, **kw: response)
    with pytest.raises(RuntimeError, match="HTTP 400.*DEGRADED"):
        embedding_client.generate_embedding("space travel")


def test_searches_and_movies_are_sent_with_their_prefix(monkeypatch):
    sent = []
    response = SimpleNamespace(ok=True, status_code=200, json=lambda: {"data": [{"embedding": [0.1]}]})
    monkeypatch.setattr(
        embedding_client.requests, "post", lambda *a, **kw: sent.append(kw["json"]["input"]) or response
    )
    assert embedding_client.embed_query("space travel", timeout=5, max_attempts=1) == [0.1]
    assert embedding_client.embed_passage("Interstellar is a movie") == [0.1]
    assert sent == ["query: space travel", "passage: Interstellar is a movie"]
