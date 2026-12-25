import requests
from dotenv import load_dotenv
import os
from urllib.parse import quote
from typing import List

load_dotenv()

BACKEND_URL = os.getenv("BACKEND_URL")
if not BACKEND_URL:
    raise Exception("BACKEND_URL is not set in environment")


class MovieClient:
    def __init__(self):
        self.base_url = BACKEND_URL
        self.session = requests.Session()

    def _request(self, response):
        try:
            data = response.json()
        except Exception:
            data = response.text

        if response.status_code == 500:
            raise Exception(f"HTTP {response.status_code}: {data}")
        return data

    def search_movies(self, searchText=None, limitResults=True, lastId=None):
        """Text search only, or every movie without a search text."""
        if searchText:
            # GET /movie would embed the text itself, which is slow or fails when the
            # embedding provider is down. This endpoint searches by text alone.
            return self.search_movies_with_embedding(
                searchText, limitResults=limitResults, lastId=lastId
            )
        url = f"{self.base_url}/movie"
        print("Listing movies")
        query_params = {"pageSize": 99 if not limitResults else None}
        if lastId:
            query_params["lastId"] = lastId

        response = self.session.get(url, params=query_params, timeout=15)
        return self._request(response)

    def list_all_movies(self, page_size=99):
        """Every movie, following the backend's lastId/nextCursor paging."""
        url = f"{self.base_url}/movie"
        movies, last_id = [], None
        while True:
            params = {"pageSize": page_size}
            if last_id:
                params["lastId"] = last_id
            res = self._request(self.session.get(url, params=params, timeout=15))
            data = (res or {}).get("data") or {}
            page = data.get("movies") or []
            movies.extend(page)
            last_id = data.get("nextCursor")
            if not page or not last_id or len(page) < page_size:
                return movies

    def search_movies_with_embedding(
        self, searchText=None, embedding=None, limitResults=True, lastId=None
    ):
        """Text search + vector search. Text results come first, then vector results.
        Response shape is the same as search_movies."""
        url = f"{self.base_url}/movie/search"
        print(f"Searching for movies (text + vector): {searchText}")
        body = {
            "searchText": searchText or "",
            "embedding": embedding or [],
        }
        if not limitResults:
            body["pageSize"] = 99
        if lastId:
            body["lastId"] = lastId

        response = self.session.post(url, json=body, timeout=15)
        return self._request(response)

    def get_movie_details(self, movieId: str):
        url = f"{self.base_url}/movie/{movieId}"
        print(f"Searching for movie details for movie id: {movieId}")
        response = self.session.get(url, timeout=15)
        return self._request(response)

    def get_movie_shows(self, movieId: str):
        url = f"{self.base_url}/movie/{movieId}/shows"
        print(f"Searching for movie shows for movie id: {movieId}")
        response = self.session.get(url, timeout=15)
        return self._request(response)

    def get_seat_availability(self, showId: str):
        url = f"{self.base_url}/movie/seats/{showId}"
        print(f"Searching seat availibility for show id: {showId}")
        response = self.session.get(url, timeout=15)
        return self._request(response)

    def book_movie(self, showId: str, noOfSeats: int, seatNumbers: List[str]):
        url = f"{self.base_url}/movie/book"
        body = {"showId": showId, "noOfSeats": noOfSeats, "seatNumbers": seatNumbers}
        print(f"Booking movie for id: {showId}")
        response = self.session.post(url, json=body, timeout=15)
        return self._request(response)

    def get_user_state(self, user_token: str, device_id: str):
        url = f"{self.base_url}/state"
        print(f"Searching state for user")
        headers = {"Authorization": f"Bearer {user_token}", "X-Device-Id": device_id}
        response = self.session.get(url, headers=headers, timeout=15)
        return self._request(response)

    def update_user_state(self, state, user_token: str, device_id: str):
        url = f"{self.base_url}/state"
        print(f"Updating state for user")
        headers = {"Authorization": f"Bearer {user_token}", "X-Device-Id": device_id}
        response = self.session.post(
            url, json=state, headers=headers, timeout=15
        )  # ✅ important
        return self._request(response)

    def get_booking(self, bookingId: str):
        url = f"{self.base_url}/movie/book/{bookingId}"
        print(f"Getting booking for booking id: {bookingId}")
        response = self.session.get(url, timeout=15)
        return self._request(response)

    def cancel_booking(self, bookingId: str):
        """Release an unpaid booking. Returns the status code with the response, since
        "not found" and "try again" need different answers."""
        url = f"{self.base_url}/movie/book/{quote(bookingId, safe='')}/cancel"
        print(f"Cancelling booking for booking id: {bookingId}")
        response = self.session.post(url, timeout=30)
        return response.status_code, self._request(response)

    def clear_state(self, user_token, device_id):
        url = f"{self.base_url}/state/clear"
        print(f"Clearing state for user")
        headers = {"Authorization": f"Bearer {user_token}", "X-Device-Id": device_id}
        response = self.session.delete(url, headers=headers, timeout=15)
        return self._request(response)

    def create_or_update_knowledge_chunk(self, chunk):
        url = f"{self.base_url}/knowledge"
        print(f"Creating/Updating knowledge chunk")

        response = self.session.patch(url, json=chunk, timeout=15)
        return self._request(response)
