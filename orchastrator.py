from api_client import movie_client, embedding_client
from tools.seats import count_available_seats

state = {}
mov = movie_client.MovieClient()


class OrchastratorResponse:
    def __init__(self, data: dict, intent: str):
        self.data = data
        self.intent = intent


def safe_get(obj, key):
    if not obj:
        return None
    return obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None)


def get_state(user_token, device_id):
    res = mov.get_user_state(user_token, device_id)
    data = res.get("data", {}) if res else {}
    return State.from_dict(data)


def update_state(user_token, state, device_id):
    mov.update_user_state(state.to_dict(), user_token, device_id)


def _is_movie_search_response(res):
    data = res.get("data") if isinstance(res, dict) else None
    return isinstance(data, dict) and isinstance(data.get("movies"), list)


def search_movies_with_vectors(search_text):
    """Search movies by text and by embedding similarity.
    Falls back to the text-only search if the embedding can't be generated
    or the combined search fails, so the response is never affected."""
    if not search_text:
        return mov.search_movies(search_text)
    try:
        embedding = embedding_client.generate_embedding(search_text)
    except Exception as e:
        print(f"Embedding generation failed, falling back to text search: {e}")
        return mov.search_movies(search_text)

    try:
        res = mov.search_movies_with_embedding(search_text, embedding)
    except Exception as e:
        print(f"Vector search request failed, falling back to text search: {e}")
        return mov.search_movies(search_text)
    if not _is_movie_search_response(res):
        print(f"Vector search returned an error, falling back to text search: {res}")
        return mov.search_movies(search_text)
    return res


def _first_movie_id(res):
    if not _is_movie_search_response(res):
        return None
    movies = res["data"]["movies"]
    return movies[0].get("id") if movies else None


def resolve_movie_id(name):
    """Find a movie id from a name or description: text search first, then the
    combined text + vector search. Returns None when nothing matches."""
    try:
        movie_id = _first_movie_id(mov.search_movies(name))
    except Exception as e:
        print(f"Text search failed for '{name}': {e}")
        movie_id = None
    if movie_id:
        return movie_id
    try:
        return _first_movie_id(search_movies_with_vectors(name))
    except Exception as e:
        print(f"Vector search failed for '{name}': {e}")
        return None


def should_reset(old_intent, new_intent):
    INVALID = {"unknown", "small_talk", "unsupported_feature"}

    if not new_intent or new_intent in INVALID:
        return False

    return old_intent and old_intent != new_intent


class State:
    def __init__(self):
        self.movie = None
        self.noOfSeats = None
        self.seatNumbers = None
        self.movieId = None
        self.intent = None
        self.showId = None
        self.bookingId = None

    def SetMovie(self, movie):
        self.movie = movie

    def SetNoOfSeats(self, noOfSeats):
        self.noOfSeats = noOfSeats

    def SetSeatNumbers(self, seatNumbers):
        self.seatNumbers = seatNumbers

    def SetMovieId(self, movieId):
        self.movieId = movieId

    def SetShowId(self, showId):
        self.showId = showId

    def SetBookingId(self, bookingId):
        self.bookingId = bookingId

    def SetIntent(self, intent):
        self.intent = intent

    def to_dict(self):
        return {
            "movie": self.movie,
            "noOfSeats": self.noOfSeats,
            "seatNumbers": self.seatNumbers,
            "movieId": self.movieId,
            "intent": self.intent,
            "showId": self.showId,
            # The backend stores this under the "booking_id" JSON key.
            "booking_id": self.bookingId,
        }

    @staticmethod
    def from_dict(data):
        s = State()
        if not data:
            return s

        s.movie = data.get("movie")
        s.noOfSeats = data.get("noOfSeats")
        s.seatNumbers = data.get("seatNumbers")
        s.movieId = data.get("movieId")
        s.intent = data.get("intent")
        s.showId = data.get("showId")
        s.bookingId = data.get("booking_id") or data.get("bookingId")
        return s


def orchastrator(user_token, llmIntent, userInput, device_id) -> OrchastratorResponse:
    state = get_state(user_token, device_id)

    intentFromLLM = llmIntent.get("intent")

    # ---- extract fields ----
    movie = safe_get(userInput, "movie") or safe_get(llmIntent, "movie")
    noOfSeats = safe_get(userInput, "noOfSeats") or safe_get(llmIntent, "noOfSeats")
    seatNumbers = safe_get(userInput, "seatNumbers") or safe_get(
        llmIntent, "seatNumbers"
    )
    movieId = safe_get(userInput, "movieId")
    showId = safe_get(userInput, "showId")
    bookingId = safe_get(userInput, "bookingId")

    INVALID_INTENTS = {"unknown", "small_talk", "unsupported_feature"}

    if intentFromLLM:
        if not state.intent or intentFromLLM not in INVALID_INTENTS:
            state.SetIntent(intentFromLLM)

    intent = state.intent
    print("state", state.__dict__)

    # ---- update state ----
    if intentFromLLM == "search_all_movies":
        # A new search uses only this query's text; a query with no movie text
        # lists all movies instead of re-running the previous search.
        state.SetMovie(movie)
    elif movie:
        state.SetMovie(movie)
    if noOfSeats:
        state.SetNoOfSeats(noOfSeats)
    if seatNumbers:
        state.SetSeatNumbers(seatNumbers)
    if movieId:
        state.SetMovieId(movieId)
    if showId:
        state.SetShowId(showId)

    # ---- handle intents ----
    if intent in {"unknown", "small_talk", "unsupported_feature"}:
        update_state(user_token, state, device_id)
        return OrchastratorResponse({}, intent)

    if intent == "search_all_movies":
        res = search_movies_with_vectors(state.movie)
        update_state(user_token, state, device_id)
        return OrchastratorResponse(res, intent)

    if intent == "need_more_info":
        update_state(user_token, state, device_id)
        return OrchastratorResponse(
            {"missing_fields": llmIntent.get("missing_fields")},
            intent,
        )

    if intent == "movie_show_timetable":
        if not state.movieId:
            if not state.movie:
                update_state(user_token, state, device_id)
                return OrchastratorResponse(
                    {"missing_field": "movie"}, "need_more_info"
                )

            found = resolve_movie_id(state.movie)
            if not found:
                update_state(user_token, state, device_id)
                return OrchastratorResponse(
                    {"missing_field": "movie", "not_found": state.movie},
                    "need_more_info",
                )
            state.SetMovieId(found)

        res1 = mov.get_movie_details(state.movieId)
        res2 = mov.get_movie_shows(state.movieId)
        if not res2["data"]:
            return OrchastratorResponse(res2, "movie_show_timetable")
        state.SetIntent("unknown")
        update_state(user_token, state, device_id)

        return OrchastratorResponse(
            {"movie_details": res1, "show_timings": res2},
            intent,
        )

    if intent == "query_seats":

        if not state.showId:
            update_state(user_token, state, device_id)
            return OrchastratorResponse({"missing_field": "showId"}, "need_more_info")

        res = mov.get_seat_availability(state.showId)

        state.SetIntent("book_movie")
        update_state(user_token, state, device_id)

        return OrchastratorResponse(
            {**res, "available_seats": count_available_seats(res)},
            intent,
        )

    if intent == "book_movie":
        if (not state.seatNumbers) and not state.noOfSeats:
            if not state.showId:
                if not state.movieId:
                    if not state.movie:
                        return OrchastratorResponse(
                            {"missing_field": "movie"}, "need_more_info"
                        )
                    found = resolve_movie_id(state.movie)
                    if not found:
                        update_state(user_token, state, device_id)
                        return OrchastratorResponse(
                            {"missing_field": "movie", "not_found": state.movie},
                            "need_more_info",
                        )
                    state.SetMovieId(found)
                res1 = mov.get_movie_details(state.movieId)
                res2 = mov.get_movie_shows(state.movieId)
                update_state(user_token, state, device_id)
                return OrchastratorResponse(
                    {"movie_details": res1, "show_timings": res2},
                    intent,
                )

            if not state.showId:
                return OrchastratorResponse(
                    {"missing_field": "showId"}, "need_more_info"
                )

            res = mov.get_seat_availability(state.showId)
            update_state(user_token, state, device_id)
            return OrchastratorResponse(
                {**res, "available_seats": count_available_seats(res)},
                "query_seats",
            )

        res = mov.book_movie(state.showId, state.noOfSeats, state.seatNumbers)
        booking = (res or {}).get("data")
        if not booking:
            # Booking rejected (e.g. seat already reserved/booked): keep movie/show
            # so the user can pick other seats, but drop the rejected seat choice.
            state.SetSeatNumbers(None)
            state.SetNoOfSeats(None)
            update_state(user_token, state, device_id)
            return OrchastratorResponse(
                res or {"data": None, "error": "booking failed"}, intent
            )

        # Clear the flow state and keep only the new booking id. Writing the old
        # state back here would undo the clear.
        mov.clear_state(user_token, device_id)
        cleared = State()
        cleared.SetBookingId(booking["booking_id"])
        update_state(user_token, cleared, device_id)
        return OrchastratorResponse(res, intent)

    if intent == "get_booking":
        bookingId = bookingId or state.bookingId
        if not bookingId:
            return OrchastratorResponse(
                {"missing_field": "bookingId"}, "need_more_info"
            )

        res = mov.get_booking(bookingId)
        state.SetIntent("unknown")
        update_state(user_token, state, device_id)
        return OrchastratorResponse(res, intent)
    raise Exception(f"Intent '{intent}' unhandled")
