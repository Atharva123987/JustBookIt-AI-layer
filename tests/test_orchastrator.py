import datetime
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
    monkeypatch.setattr(orch.embedding_client, "generate_embedding", lambda t, **kw: [0.1, 0.2])
    return m


def movies(*ids):
    return {"data": {"movies": [{"id": i, "title": i} for i in ids], "nextCursor": ""}}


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


def test_description_instead_of_a_name_offers_similar_movies(mov):
    mov.search_movies.return_value = movies()
    mov.search_movies_with_embedding.return_value = movies("inception")
    res = orch.orchastrator("t", {"intent": "movie_show_timetable", "movie": "the dream heist movie"}, {}, "d6")
    assert res.intent == "need_more_info"
    assert res.data["similar_movies"] == ["inception"]
    mov.get_movie_shows.assert_not_called()


def test_backend_error_during_name_search_asks_again(mov):
    mov.search_movies.side_effect = Exception("HTTP 500")
    mov.search_movies_with_embedding.side_effect = Exception("HTTP 500")
    res = orch.orchastrator("t", {"intent": "movie_show_timetable", "movie": "Dune"}, {}, "d7")
    assert res.intent == "need_more_info"


def llm(intent, **fields):
    return {"intent": intent, "movie": None, "time": None, "noOfSeats": None, "seatNumbers": None, **fields}


# ---- ordinary messages ----


@pytest.mark.parametrize("intent", ["small_talk", "unknown", "unsupported_feature"])
@pytest.mark.parametrize("saved_intent", ["book_movie", "search_all_movies", "movie_show_timetable", None])
def test_ordinary_message_never_runs_the_previous_intent(mov, intent, saved_intent):
    saved = {"intent": saved_intent, "movie": "Dune", "movieId": "m1", "showId": "s1", "noOfSeats": 2}
    mov.store["o1"] = dict(saved)
    res = orch.orchastrator("t", llm(intent), {"movieId": "m1", "showId": "s1", "bookingId": "BK1"}, "o1")
    assert res.intent == intent and res.data == {}
    assert mov.store["o1"] == saved
    mov.book_movie.assert_not_called()
    mov.search_movies.assert_not_called()


@pytest.mark.parametrize(
    "fields, booked", [({"noOfSeats": 3}, (3, None)), ({"seatNumbers": ["A2", "J2"]}, (None, ["A2", "J2"]))]
)
def test_bare_answer_continues_the_booking(mov, fields, booked):
    mov.store["o2"] = {"intent": "book_movie", "movieId": "m1", "showId": "s1"}
    mov.book_movie.return_value = {"data": {"booking_id": "BK1"}}
    orch.orchastrator("t", llm("small_talk"), {}, "o2")
    orch.orchastrator("t", llm("unknown", **fields), {}, "o2")
    mov.book_movie.assert_called_once_with("s1", *booked)


def test_new_seat_count_replaces_old_seats(mov):
    mov.store["o3"] = {"intent": "book_movie", "movieId": "m1", "showId": "s1", "seatNumbers": ["A1", "E3"]}
    mov.book_movie.return_value = {"data": {"booking_id": "BK1"}}
    orch.orchastrator("t", llm("book_movie", noOfSeats=2), {}, "o3")
    mov.book_movie.assert_called_once_with("s1", 2, None)


# ---- the movie, date and seats the user typed ----


def catalogue(mov, *titles):
    """Text search matches titles by substring, vector search returns everything."""
    everything = [{"id": t.lower(), "title": t} for t in titles]
    mov.search_movies.side_effect = lambda text: {
        "data": {"movies": [m for m in everything if text.lower() in m["title"].lower()]}
    }
    mov.search_movies_with_embedding.side_effect = lambda *a: {"data": {"movies": everything}}
    mov.get_movie_details.side_effect = lambda i: {"data": {"movie": {"id": i}}}
    mov.get_movie_shows.side_effect = lambda i: {"data": [{"id": "venue", "shows": [{"2D": []}]}]}


def test_named_movie_wins_over_the_selected_one(mov):
    catalogue(mov, "Interstellar", "Dune: Part Two")
    mov.store["n1"] = {"movieId": "interstellar", "showId": "s1", "intent": "book_movie"}
    selected = {"movieId": "interstellar", "showId": "s1"}
    res = orch.orchastrator("t", llm("movie_show_timetable", movie="Dune"), selected, "n1")
    assert res.data["movie_details"]["data"]["movie"]["id"] == "dune: part two"
    assert mov.store["n1"]["movieId"] == "dune: part two" and not mov.store["n1"]["showId"]


def test_unknown_movie_never_shows_another_movies_shows(mov):
    catalogue(mov, "Interstellar", "Inception")
    res = orch.orchastrator(
        "t", llm("movie_show_timetable", movie="The Matrix"), {"movieId": "inception"}, "n2"
    )
    assert res.intent == "need_more_info" and res.data["not_found"] == "The Matrix"
    mov.get_movie_shows.assert_not_called()


def test_naming_the_same_movie_or_none_keeps_the_show(mov):
    catalogue(mov, "Inception")
    mov.book_movie.return_value = {"data": {"booking_id": "BK1"}}
    for device, name in (("n3", None), ("n4", "inception")):
        mov.store[device] = {"movieId": "inception", "showId": "s1"}
        orch.orchastrator("t", llm("book_movie", noOfSeats=2, movie=name), {}, device)
        mov.book_movie.assert_called_with("s1", 2, None)


def test_booking_another_movie_asks_for_a_show_first(mov):
    catalogue(mov, "Inception", "Dune")
    mov.store["n5"] = {"movieId": "inception", "showId": "s1"}
    res = orch.orchastrator("t", llm("book_movie", noOfSeats=2, movie="Dune"), {"showId": "s1"}, "n5")
    assert res.intent == "movie_show_timetable"
    mov.book_movie.assert_not_called()


def test_tapping_another_movie_drops_the_old_show(mov):
    catalogue(mov, "Inception", "Dune")
    mov.store["n6"] = {"movieId": "inception", "showId": "s1"}
    orch.orchastrator("t", llm("movie_show_timetable"), {"movieId": "dune", "showId": "s1"}, "n6")
    assert mov.store["n6"]["movieId"] == "dune" and not mov.store["n6"]["showId"]


def test_typed_seats_are_normalised(mov):
    mov.book_movie.return_value = {"data": {"booking_id": "BK1"}}
    orch.orchastrator("t", llm("book_movie", seatNumbers=["a1", "B 2", "A1"]), {"showId": "s1"}, "n7")
    mov.book_movie.assert_called_once_with("s1", None, ["A1", "B2"])


def ist(text):
    return int(datetime.datetime.fromisoformat(text + "+05:30").timestamp())


def test_requested_day_filters_shows_in_india_time(mov):
    catalogue(mov, "Dune")
    late, midnight = ist("2026-12-25T23:55"), ist("2026-12-26T00:05")
    venue = {"id": "v", "shows": [{"2D": [{"show_timing_epoch": late}, {"show_timing_epoch": midnight}]}]}
    mov.get_movie_shows.side_effect = lambda i: {"data": [venue]}

    def shows_on(day):
        res = orch.orchastrator("t", llm("movie_show_timetable", movie="Dune", time=day), {}, "n8")
        assert res.intent == "movie_show_timetable"
        return res.data

    assert shows_on("2026-12-25")["show_timings"]["data"][0]["shows"] == [{"2D": [{"show_timing_epoch": late}]}]
    assert shows_on("2026-12-26T21:00:00")["show_timings"]["data"][0]["shows"] == [
        {"2D": [{"show_timing_epoch": midnight}]}
    ]
    empty = shows_on("2026-12-24")
    assert empty["show_timings"]["data"] == [] and empty["next_date_with_shows"] == "2026-12-25"


def test_next_page_continues_the_same_search(mov):
    mov.search_movies_with_embedding.return_value = movies("c")
    res = orch.search_page("space", "m10")
    mov.search_movies_with_embedding.assert_called_with("space", [0.1, 0.2], lastId="m10")
    assert res["search_text"] == "space"
