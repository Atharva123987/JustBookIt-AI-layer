"""Add dummy shows for every movie that has no upcoming show.

A movie is a target when it has no show whose show_timing_epoch is in the future
(movies with only past shows count as missing). For each target movie this creates
shows for each of the next 7 days (tomorrow .. tomorrow+6, IST), 2-3 per day, at
every theatre in the `location` collection.

Show documents are generated with the same logic as
scripts/generate_shows_from_movie_id.js (time slots, seat grid 8-10 rows x 6-8
seats, VIP front rows, aisles, exits, show types, prices, screen numbers), with
one difference: every seat starts "available" (the JS script randomly
pre-books/reserves ~5% of seats with fake booking ids).

Re-runnable: movies that already have upcoming shows are skipped. If a run dies
part way through a movie, that movie is listed in the journal file as in
progress; the next run picks it up again and only fills the (theatre, day) slots
that still have no show, so no duplicates are created.

Existing shows, bookings, user_state, movies and theatres are never modified or
deleted. No new fields are added to show documents.

Usage:
    python scripts/add_missing_shows.py --dry-run
    python scripts/add_missing_shows.py

Needs pymongo + python-dotenv. Reads MONGO_URI from the environment or from
../JustBookIt-BE/.env (override with --env-file).
"""
import argparse
import datetime
import json
import os
import random
import sys
import time

from bson import Int64
from dotenv import dotenv_values
from pymongo import MongoClient

DB_NAME = "ticket-booking-system"
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ENV = os.path.join(HERE, "..", "..", "JustBookIt-BE", ".env")
DEFAULT_JOURNAL = os.path.join(HERE, ".add_missing_shows_journal.json")

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
DAYS = 7
MIN_SHOWS_PER_DAY, MAX_SHOWS_PER_DAY = 2, 3

# Same options as generate_shows_from_movie_id.js
POSSIBLE_TIMES = [(10, 0), (11, 30), (13, 0), (14, 30), (16, 0),
                  (17, 30), (19, 0), (20, 30), (22, 0), (23, 0)]
SHOW_TYPES = ["2D", "2D", "2D", "IMAX 2D", "IMAX 3D", "3D"]
EXITS = ["bottom-left", "bottom-right", "middle-left", "middle-right", "top-left", "top-right"]


def price_for(show_type):
    if show_type == "IMAX 3D":
        return random.choice([180, 200, 220, 250])
    if show_type == "IMAX 2D":
        return random.choice([150, 170, 180, 200])
    if show_type == "3D":
        return random.choice([130, 150, 170])
    return random.choice([100, 120, 140])


def generate_seats():
    row_count = random.randint(8, 10)
    seats_per_row = random.randint(6, 8)
    rows = []
    for r in range(row_count):
        seat_type = "VIP" if r < 2 else "Regular"
        rows.append({"row": chr(65 + r),
                     "seats": [{"type": seat_type, "status": "available"} for _ in range(seats_per_row)]})
    return rows, row_count * seats_per_row


def generate_aisles(row_count, seats_per_row):
    vertical_opts = [2, 3, 5] if seats_per_row >= 6 else []
    horizontal_opts = ["B", "D", "F", "H"] if row_count >= 8 else []
    random.shuffle(vertical_opts)
    random.shuffle(horizontal_opts)
    return {"vertical_after_seat_indexes": vertical_opts[:random.randint(1, 2)],
            "horizontal_after_rows": horizontal_opts[:random.randint(1, 2)]}


def epoch_ist(day, hour, minute):
    return int(datetime.datetime(day.year, day.month, day.day, hour, minute, tzinfo=IST).timestamp())


def make_show(movie, location_id, day, hour, minute):
    rows, capacity = generate_seats()
    show_type = random.choice(SHOW_TYPES)
    exits = EXITS[:]
    random.shuffle(exits)
    return {
        "movie_id": str(movie["_id"]),
        "show_type": show_type,
        "location_id": location_id,
        "screen_number": random.randint(1, 6),
        "show_timing_epoch": Int64(epoch_ist(day, hour, minute)),
        "movie_title": movie.get("title", ""),
        "exits": exits[:random.randint(3, 4)],
        "status": "scheduled",
        "seating_capacity": capacity,
        "seat_rows": rows,
        "price_label": price_for(show_type),
        "aisles": generate_aisles(len(rows), len(rows[0]["seats"])),
    }


def load_journal(path):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {"in_progress": []}


def save_journal(path, journal):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(journal, f, indent=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--env-file", default=DEFAULT_ENV)
    ap.add_argument("--journal", default=DEFAULT_JOURNAL)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    uri = os.environ.get("MONGO_URI") or dotenv_values(a.env_file).get("MONGO_URI")
    if not uri:
        sys.exit("MONGO_URI not set (env or %s)" % a.env_file)
    db = MongoClient(uri, serverSelectionTimeoutMS=20000)[DB_NAME]

    location_ids = [str(l["_id"]) for l in db.location.find({}, {"_id": 1})]
    if not location_ids:
        sys.exit("`location` collection is empty: nothing to schedule shows at. Stopping.")

    now = int(time.time())
    with_upcoming = set(db.show.distinct("movie_id", {"show_timing_epoch": {"$gt": now}}))
    journal = load_journal(a.journal)
    movies = list(db.movie.find({}, {"title": 1}))
    targets = [m for m in movies
               if str(m["_id"]) not in with_upcoming or str(m["_id"]) in journal["in_progress"]]

    today_ist = datetime.datetime.now(IST).date()
    days = [today_ist + datetime.timedelta(days=i) for i in range(1, DAYS + 1)]
    print(f"Movies: {len(movies)}, theatres: {len(location_ids)}, days: {days[0]}..{days[-1]} (IST)")
    print(f"Target movies (no upcoming shows): {len(targets)}")

    done, total_created = [], 0
    for m in targets:
        mid = str(m["_id"])
        # Slots (theatre, day) that already have a show for this movie are left alone,
        # which only matters when resuming a movie that was interrupted.
        existing = set()
        for s in db.show.find({"movie_id": mid, "show_timing_epoch": {"$gt": now}},
                              {"location_id": 1, "show_timing_epoch": 1}):
            d = datetime.datetime.fromtimestamp(int(s["show_timing_epoch"]), IST).date()
            existing.add((s["location_id"], d))
        shows = []
        for loc in location_ids:
            for day in days:
                if (loc, day) in existing:
                    continue
                n = random.randint(MIN_SHOWS_PER_DAY, MAX_SHOWS_PER_DAY)
                for hour, minute in sorted(random.sample(POSSIBLE_TIMES, n)):
                    shows.append(make_show(m, loc, day, hour, minute))
        if a.dry_run:
            print(f"  [dry-run] {m.get('title')} ({mid}): would create {len(shows)} shows")
            continue
        try:
            if shows:
                if mid not in journal["in_progress"]:
                    journal["in_progress"].append(mid)
                    save_journal(a.journal, journal)
                db.show.insert_many(shows, ordered=True)
            if mid in journal["in_progress"]:
                journal["in_progress"].remove(mid)
                save_journal(a.journal, journal)
        except Exception as e:
            print(f"FAILED on {m.get('title')} ({mid}): {e}")
            print(f"Movies completed before the failure ({len(done)}): "
                  + ", ".join(t for t, _ in done))
            print("Re-run the script to finish; the interrupted movie is resumed from the journal.")
            sys.exit(1)
        done.append((m.get("title"), len(shows)))
        total_created += len(shows)
        print(f"  {m.get('title')} ({mid}): created {len(shows)} shows")

    print(f"DONE: movies processed={len(done) if not a.dry_run else 0}, shows created={total_created}")


if __name__ == "__main__":
    main()
