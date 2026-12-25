from unittest.mock import MagicMock

from api_client.movie_client import MovieClient


def resp(movies, cursor):
    r = MagicMock(status_code=200)
    r.json.return_value = {"data": {"movies": movies, "nextCursor": cursor}}
    return r


def test_list_all_movies_follows_cursor_past_first_page():
    c = MovieClient()
    pages = [resp([{"id": str(i)} for i in range(99)], "98"),
             resp([{"id": str(i)} for i in range(99, 150)], "149")]
    c.session = MagicMock()
    c.session.get.side_effect = pages
    got = c.list_all_movies()
    assert len(got) == 150
    assert c.session.get.call_args_list[1].kwargs["params"]["lastId"] == "98"
