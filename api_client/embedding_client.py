import os
import time

import requests
from dotenv import load_dotenv
load_dotenv()

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL")
MAX_ATTEMPTS = 4
RETRY_BACKOFF_SECONDS = 0.5

# The embedding model ranks movies correctly only when it is told which side of the
# search a text is on. The backend sends the same query prefix (internal/embedding).
QUERY_PREFIX = "query: "
PASSAGE_PREFIX = "passage: "


def embed_query(text, **kwargs):
    """Embed what the user searched for."""
    return generate_embedding(QUERY_PREFIX + text, **kwargs)


def embed_passage(text, **kwargs):
    """Embed the text stored for a movie."""
    return generate_embedding(PASSAGE_PREFIX + text, **kwargs)


def generate_embedding(text, timeout=60, max_attempts=MAX_ATTEMPTS):
    url = "https://openrouter.ai/api/v1/embeddings"

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
    }

    payload = {
        "model": EMBEDDING_MODEL,
        "input": text,
        "encodingFormat": "float",
    }

    # The embedding provider intermittently returns 5xx/429, so retry
    # transient failures a few times before giving up.
    for attempt in range(max_attempts):
        try:
            response = requests.post(
                url,
                headers=headers,
                json=payload,
                timeout=timeout,
            )
        except (requests.ConnectionError, requests.Timeout):
            if attempt == max_attempts - 1:
                raise
            time.sleep(RETRY_BACKOFF_SECONDS * (attempt + 1))
            continue

        retryable = response.status_code == 429 or response.status_code >= 500
        if retryable and attempt < max_attempts - 1:
            time.sleep(RETRY_BACKOFF_SECONDS * (attempt + 1))
            continue
        break

    if not response.ok:
        # The provider explains the reason in the body, e.g. a model that is down.
        raise RuntimeError(
            f"{EMBEDDING_MODEL} returned HTTP {response.status_code}: {response.text[:300]}"
        )

    data = response.json()

    return data["data"][0]["embedding"]
