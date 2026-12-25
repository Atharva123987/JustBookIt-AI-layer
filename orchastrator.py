from api_client import movie_client, embedding_client
from tools.movie_match import match_title
from tools.seats import count_available_seats, normalize_seat_numbers
from tools.show_dates import filter_shows_by_day, parse_day

state = {}
mov = movie_client.MovieClient()

# The user is waiting, so a slow embedding provider must not hold back the text results.
SEARCH_EMBEDDING_TIMEOUT_SECONDS = 6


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


def search_movies_with_vectors(search_text, last_id=None):
    """Search movies by text and by embedding similarity.
    Falls back to the text-only search if the embedding can't be generated
    or the combined search fails, so the response is never affected."""

    def text_only(reason=None):
        if reason:
            print(f"ERROR vector search skipped for '{search_text}', text search only: {reason}")
        if last_id:
            return mov.search_movies(search_text, lastId=last_id)
        return mov.search_movies(search_text)

    if not search_text:
        return text_only()
    try:
        embedding = embedding_client.generate_embedding(
            search_text, timeout=SEARCH_EMBEDDING_TIMEOUT_SECONDS, max_attempts=2
        )
    except Exception as e:
        return text_only(f"embedding failed: {e}")

    try:
        paging = {"lastId": last_id} if last_id else {}
        res = mov.search_movies_with_embedding(search_text, embedding, **paging)
    except Exception as e:
        return text_only(f"backend request failed: {e}")
    if not _is_movie_search_response(res):
        return text_only(f"backend returned an error: {res}")
    return res


def search_page(search_text, last_id=None):
    """One page of movie search results. The search text is returned with it so the
    app can ask for the next page of the same search."""
    res = search_movies_with_vectors(search_text, last_id)
    if search_text and isinstance(res, dict):
        return {**res, "search_text": search_text}
    return res


def find_movie(name):
    """Find the movie the user named: text search first, then the combined text +
    vector search. Returns (movie, similar_titles); movie is None unless a title
    matches, because showing a different movie's shows is worse than asking again."""
    similar = []
    for search in (mov.search_movies, search_movies_with_vectors):
        try:
            res = search(name)
        except Exception as e:
            print(f"Movie search failed for '{name}': {e}")
            continue
        movies = res["data"]["movies"] if _is_movie_search_response(res) else []
        found = match_title(name, movies)
        if found:
            return found, []
        similar = similar or [m["title"] for m in movies if m.get("title")][:3]
    return None, similar


NO_ACTION_INTENTS = {"unknown", "small_talk", "unsupported_feature"}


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


def cancel_booking(booking_id):
    return mov.cancel_booking(booking_id)


def ask_for_movie(not_found=None, similar=None):
    data = {"missing_field": "movie"}
    if not_found:
        data["not_found"] = not_found
        data["similar_movies"] = similar or []
    return OrchastratorResponse(data, "need_more_info")


def show_timetable(state, day=None):
    details = mov.get_movie_details(state.movieId)
    shows = mov.get_movie_shows(state.movieId)
    venues = shows.get("data") if isinstance(shows, dict) else None
    data = {"movie_details": details, "show_timings": shows}
    if day:
        on_day, next_day = filter_shows_by_day(venues, day)
        data["requested_date"] = day.isoformat()
        data["show_timings"] = {"data": on_day}
        if not on_day:
            data["show_timings"]["error"] = "no shows on the requested date"
            data["next_date_with_shows"] = next_day.isoformat() if next_day else None
    elif not venues:
        return OrchastratorResponse(shows, "movie_show_timetable")
    return OrchastratorResponse(data, "movie_show_timetable")


def orchastrator(user_token, llmIntent, userInput, device_id) -> OrchastratorResponse:
    state = get_state(user_token, device_id)

    intentFromLLM = llmIntent.get("intent") or "unknown"

    # ---- what the user typed ----
    movie = safe_get(llmIntent, "movie") or safe_get(userInput, "movie")
    noOfSeats = safe_get(userInput, "noOfSeats") or safe_get(llmIntent, "noOfSeats")
    seatNumbers = normalize_seat_numbers(
        safe_get(userInput, "seatNumbers") or safe_get(llmIntent, "seatNumbers")
    )
    day = parse_day(safe_get(llmIntent, "time"))
    # ---- what is selected in the app: sent with every message, not only button taps ----
    movieId = safe_get(userInput, "movieId")
    showId = safe_get(userInput, "showId")
    bookingId = safe_get(userInput, "bookingId")

    # A bare answer ("Dune", "3", "A2, J2") comes back as "unknown" with a field filled
    # in and continues the current step. Anything else without a request of its own must
    # not re-run the previous one: "hello" after a booking would book again.
    if intentFromLLM in NO_ACTION_INTENTS:
        is_answer = intentFromLLM == "unknown" and (movie or noOfSeats or seatNumbers)
        if not is_answer:
            return OrchastratorResponse({}, intentFromLLM)

    if not state.intent or intentFromLLM not in NO_ACTION_INTENTS:
        state.SetIntent(intentFromLLM)
    intent = state.intent

    # ---- update state ----
    previousMovieId = state.movieId
    if movieId:
        if state.movieId and state.movieId != movieId:
            state.SetShowId(None)
        state.SetMovieId(movieId)
    if showId:
        state.SetShowId(showId)
    # A new count replaces seats picked earlier, and the other way around.
    if seatNumbers:
        state.SetSeatNumbers(seatNumbers)
        state.SetNoOfSeats(None)
    elif noOfSeats:
        state.SetNoOfSeats(noOfSeats)
        state.SetSeatNumbers(None)

    if intent == "search_all_movies":
        # A new search uses only this query's text; a query with no movie text
        # lists all movies instead of re-running the previous search.
        state.SetMovie(movie)
    elif intent in {"movie_show_timetable", "query_seats", "book_movie"}:
        # A movie the user names wins over the one selected before.
        name = movie or (None if state.movieId or state.showId else state.movie)
        if name:
            found, similar = find_movie(name)
            if not found:
                update_state(user_token, state, device_id)
                return ask_for_movie(name, similar)
            if found["id"] != state.movieId:
                state.SetShowId(None)
                if not seatNumbers:
                    state.SetSeatNumbers(None)
            state.SetMovieId(found["id"])
            state.SetMovie(found.get("title") or name)
    elif movie:
        state.SetMovie(movie)

    # ---- handle intents ----
    if intent in NO_ACTION_INTENTS:
        update_state(user_token, state, device_id)
        return OrchastratorResponse({}, intent)

    if intent == "search_all_movies":
        res = search_page(state.movie)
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
            update_state(user_token, state, device_id)
            return ask_for_movie()

        if state.movieId != previousMovieId:
            # The app still sends the show picked for the previous movie.
            state.SetShowId(None)
        res = show_timetable(state, day)
        state.SetIntent("unknown")
        update_state(user_token, state, device_id)
        return res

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
        if not state.showId:
            # Seats only mean something for a show, so pick that first. The intent stays
            # book_movie and a seat count is kept for when a show is chosen.
            state.SetSeatNumbers(None)
            if not state.movieId:
                update_state(user_token, state, device_id)
                return ask_for_movie()
            res = show_timetable(state, day)
            update_state(user_token, state, device_id)
            return res

        if (not state.seatNumbers) and not state.noOfSeats:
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
