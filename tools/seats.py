import re


def normalize_seat_numbers(seats):
    """["a1", "B 2"] -> ["A1", "B2"], without repeats."""
    if isinstance(seats, str):
        seats = re.split(r",|\band\b", seats)
    cleaned = (re.sub(r"\s+", "", str(seat)).upper() for seat in seats or [])
    return list(dict.fromkeys(seat for seat in cleaned if seat)) or None


def count_available_seats(show_data):
    count = 0

    rows = show_data["data"]["seat_rows"]

    for row in rows:
        for seat in row["seats"]:
            if seat["type"] != "AISLE" and seat["status"] == "available":
                count += 1

    return count