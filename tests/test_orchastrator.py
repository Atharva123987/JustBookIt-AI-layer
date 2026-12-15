from unittest.mock import MagicMock

import pytest

import orchastrator as orch


@pytest.fixture
def mov(monkeypatch):
    m = MagicMock()
    store = {}
    m.get_user_state.side_effect = lambda tok, dev: {"data": store.get(dev, {})}
    m.update_user_state.side_effect = lambda st, tok, dev: store.__setitem__(dev, dict(st))
    m.clear_state.side_effect = lambda tok, dev: store.pop(dev, None)
    m.store = store
    monkeypatch.setattr(orch, "mov", m)
    monkeypatch.setattr(orch.embedding_client, "generate_embedding", lambda t: [0.1, 0.2])
    return m


def movies(*ids):
    return {"data": {"movies": [{"id": i} for i in ids], "nextCursor": ""}}


def test_search_without_text_does_not_reuse_previous_search(mov):
    mov.search_movies_with_embedding.return_value = movies("inception")
    mov.search_movies.return_value = movies("a", "b", "c")
    orch.orchastrator("t", {"intent": "search_all_movies", "movie": "dreams"}, {}, "d1")
    res = orch.orchastrator("t", {"intent": "search_all_movies"}, {}, "d1")
    assert res.data == movies("a", "b", "c")
    mov.search_movies.assert_called_with(None)


def test_bare_movie_reply_still_fills_movie(mov):
    mov.search_movies.return_value = movies("dune")
    mov.get_movie_details.return_value = {"data": {}}
    mov.get_movie_shows.return_value = {"data": [{"x": 1}]}
    orch.orchastrator("t", {"intent": "movie_show_timetable"}, {}, "d2")
    res = orch.orchastrator("t", {"intent": "unknown", "movie": "Dune"}, {}, "d2")
    # The previous intent is kept and the bare reply supplies the movie.
    assert res.intent == "movie_show_timetable"
    mov.get_movie_shows.assert_called_with("dune")


def test_successful_booking_clears_state_and_saves_booking_id(mov):
    mov.book_movie.return_value = {"data": {"booking_id": "BK123"}}
    orch.orchastrator("t", {"intent": "book_movie"}, {"showId": "s1", "seatNumbers": ["A1"]}, "d3")
    saved = mov.store["d3"]
    assert saved["booking_id"] == "BK123"
    assert not saved.get("seatNumbers") and not saved.get("showId") and not saved.get("intent")
    mov.get_booking.return_value = {"data": {"booking_id": "BK123"}}
    res = orch.orchastrator("t", {"intent": "get_booking"}, {}, "d3")
    mov.get_booking.assert_called_with("BK123")
    assert res.intent == "get_booking"


def test_failed_booking_keeps_movie_and_show(mov):
    mov.book_movie.return_value = {"data": None, "error": "seat taken"}
    orch.orchastrator("t", {"intent": "book_movie"}, {"movieId": "m1", "showId": "s1", "seatNumbers": ["A1"]}, "d4")
    saved = mov.store["d4"]
    assert saved["showId"] == "s1" and saved["movieId"] == "m1"
    assert not saved.get("seatNumbers") and not saved.get("booking_id")


@pytest.mark.parametrize("intent", ["movie_show_timetable", "book_movie"])
def test_unknown_movie_name_asks_again_instead_of_crashing(mov, intent):
    mov.search_movies.return_value = movies()
    mov.search_movies_with_embedding.return_value = movies()
    res = orch.orchastrator("t", {"intent": intent, "movie": "xqzv"}, {}, "d5" + intent)
    assert res.intent == "need_more_info"
    assert res.data["missing_field"] == "movie"


def test_description_name_resolves_via_vector_search(mov):
    mov.search_movies.return_value = movies()
    mov.search_movies_with_embedding.return_value = movies("inception")
    mov.get_movie_details.return_value = {"data": {"id": "inception"}}
    mov.get_movie_shows.return_value = {"data": [{"x": 1}]}
    res = orch.orchastrator("t", {"intent": "movie_show_timetable", "movie": "the dream heist movie"}, {}, "d6")
    assert res.intent == "movie_show_timetable"
    mov.get_movie_shows.assert_called_with("inception")


def test_backend_error_during_name_search_asks_again(mov):
    mov.search_movies.side_effect = Exception("HTTP 500")
    mov.search_movies_with_embedding.side_effect = Exception("HTTP 500")
    res = orch.orchastrator("t", {"intent": "movie_show_timetable", "movie": "Dune"}, {}, "d7")
    assert res.intent == "need_more_info"
