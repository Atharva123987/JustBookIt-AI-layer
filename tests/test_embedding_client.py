from types import SimpleNamespace

import pytest

from api_client import embedding_client


def test_provider_error_says_why(monkeypatch):
    response = SimpleNamespace(ok=False, status_code=400, text='{"error": "DEGRADED function cannot be invoked"}')
    monkeypatch.setattr(embedding_client.requests, "post", lambda *a, **kw: response)
    with pytest.raises(RuntimeError, match="HTTP 400.*DEGRADED"):
        embedding_client.generate_embedding("space travel")
