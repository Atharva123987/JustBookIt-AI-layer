import pytest

from tools.movie_match import match_title

TITLES = ["Dune: Part Two", "Inception", "Interstellar", "The Dark Knight", "Spider-Man: No Way Home"]


@pytest.mark.parametrize(
    "name, title",
    [
        ("dune", "Dune: Part Two"),
        ("Dune 2", "Dune: Part Two"),
        ("Dune 3", None),
        ("interstelar", "Interstellar"),
        ("Dark Knight", "The Dark Knight"),
        ("spiderman", "Spider-Man: No Way Home"),
        ("The Matrix", None),
        ("Inception 2", None),
        ("", None),
    ],
)
def test_match_title(name, title):
    found = match_title(name, [{"title": t} for t in TITLES])
    assert (found or {}).get("title") == title


def test_exact_title_beats_a_longer_one():
    assert match_title("Dune", [{"title": "Dune: Part Two"}, {"title": "Dune"}])["title"] == "Dune"
