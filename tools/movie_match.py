import difflib
import re

_IGNORED = {"the", "a", "an", "part", "movie", "film"}
_NUMBERS = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5",
}


def _words(text):
    words = re.findall(r"\w+", (text or "").lower().replace("'", ""))
    kept = [_NUMBERS.get(w, w) for w in words if w not in _IGNORED]
    return kept or words


def _score(name, title):
    """How well a typed name fits a title: 3 exact, 2 part of it, 1 a typo, 0 no."""
    name_words, title_words = _words(name), _words(title)
    if not name_words or not title_words:
        return 0
    name_joined, title_joined = "".join(name_words), "".join(title_words)
    if name_joined == title_joined:
        return 3
    if set(name_words) <= set(title_words):
        return 2
    if len(name_joined) >= 4 and title_joined.startswith(name_joined):
        return 2
    # A different number is a different movie ("Dune 3"), not a typo.
    same_numbers = re.findall(r"\d+", name_joined) == re.findall(r"\d+", title_joined)
    ratio = difflib.SequenceMatcher(None, name_joined, title_joined).ratio()
    return 1 if same_numbers and ratio >= 0.85 else 0


def match_title(name, movies):
    """The movie whose title is the one the user named, or None. A movie that only
    looks similar (e.g. a vector search result) never counts as a match."""
    best = max(
        movies,
        key=lambda m: (_score(name, m.get("title")), -len(m.get("title") or "")),
        default=None,
    )
    return best if best and _score(name, best.get("title")) else None
