"""Load starter movies, theatres and shows into the UAT MongoDB database.

Usage (from the repo root):
    pip install pymongo python-dotenv
    MONGO_URI="mongodb+srv://..." MONGO_DB_NAME=ticket-booking-system-uat python scripts/seed_uat.py
    python scripts/seed_uat.py --days 3 --vector-dims 2048     # also create the vector index

Safe to run more than once: movies are upserted by title, theatres by name and
shows by (movie, theatre, start time, screen), so a second run on the same day
adds nothing and never resets seats that are already reserved.

Refuses to write to a database whose name does not end in "-uat" unless
--force is given, so it can't seed production by accident.

After seeding, run PATCH /ai/embeddings on the UAT AI layer so movie search
(vector + description) works.
"""

import argparse
import os
import sys
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))

MOVIES = [
    {"title": "Dune: Part Two", "duration": 166, "genres": ["Sci-Fi", "Adventure"],
     "cast": ["Timothee Chalamet", "Zendaya"], "release_date": "2024-03-01",
     "description": "Paul Atreides unites with the Fremen on the desert planet Arrakis to wage war against House Harkonnen."},
    {"title": "Inception", "duration": 148, "genres": ["Sci-Fi", "Thriller"],
     "cast": ["Leonardo DiCaprio", "Joseph Gordon-Levitt"], "release_date": "2010-07-16",
     "description": "A thief who steals corporate secrets through dream-sharing technology is given the task of planting an idea."},
    {"title": "Interstellar", "duration": 169, "genres": ["Sci-Fi", "Drama"],
     "cast": ["Matthew McConaughey", "Anne Hathaway"], "release_date": "2014-11-07",
     "description": "A team of explorers travel through a wormhole in space in an attempt to ensure humanity's survival."},
    {"title": "The Dark Knight", "duration": 152, "genres": ["Action", "Crime"],
     "cast": ["Christian Bale", "Heath Ledger"], "release_date": "2008-07-18",
     "description": "Batman faces the Joker, a criminal mastermind who plunges Gotham City into chaos."},
    {"title": "Spirited Away", "duration": 125, "genres": ["Animation", "Fantasy"],
     "cast": ["Rumi Hiiragi", "Miyu Irino"], "release_date": "2001-07-20",
     "description": "A girl wanders into a world of spirits and must work in a bathhouse to free her parents."},
]

# The backend currently hard-codes the user at lat 19.2151, lng 72.8405 (north Mumbai)
# and lists theatres within 10 km, so the UAT theatres sit near that point.
THEATRES = [
    {"name": "UAT Cinema Borivali", "address": "SV Road, Borivali West, Mumbai", "coordinates": [72.8410, 19.2160]},
    {"name": "UAT Cinema Kandivali", "address": "Link Road, Kandivali West, Mumbai", "coordinates": [72.8350, 19.2050]},
    {"name": "UAT Cinema Malad", "address": "Mindspace, Malad West, Mumbai", "coordinates": [72.8340, 19.1860]},
]

SHOW_HOURS = [13, 18, 21]  # IST start times
SHOW_TYPES = ["2D", "3D", "IMAX", "4DX"]
ROWS = "ABCDEFGH"
SEATS_PER_ROW = 12
VIP_ROWS = 2
PRICE = {"VIP": 250, "Regular": 150}


def check_db_name(db_name, force):
    """Return an error message if seeding db_name is not allowed, else None."""
    if not db_name or not db_name.strip():
        return "MONGO_DB_NAME is not set. Set it to the UAT database name, e.g. ticket-booking-system-uat."
    if not db_name.endswith("-uat") and not force:
        return (f"Refusing to seed '{db_name}': the name doesn't end in '-uat'. "
                "Pass --force if you really mean this database.")
    return None


def seat_rows():
    rows = []
    for ri, row in enumerate(ROWS):
        seat_type = "VIP" if ri < VIP_ROWS else "Regular"
        rows.append({"row": row, "seats": [
            {"type": seat_type, "status": "available", "booking_id": "",
             "seat_number": f"{row}{i}", "cost": PRICE[seat_type]}
            for i in range(1, SEATS_PER_ROW + 1)
        ]})
    return rows


def show_epochs(days, today=None):
    """Start times (unix seconds) for the next `days` days, from tomorrow, in IST."""
    today = today or datetime.now(IST).date()
    out = []
    for d in range(1, days + 1):
        date = today + timedelta(days=d)
        for hour in SHOW_HOURS:
            out.append(int(datetime(date.year, date.month, date.day, hour, tzinfo=IST).timestamp()))
    return out


def seed(db, days, vector_dims=None, index_name="vector_index"):
    counts = {"movies": 0, "theatres": 0, "shows": 0}
    existing = set(db.list_collection_names())
    for name in ("movie", "show", "location", "booking", "user_state", "knowledge_chunks"):
        if name not in existing:
            db.create_collection(name)

    movie_ids = []
    for m in MOVIES:
        doc = dict(m, release_date=datetime.fromisoformat(m["release_date"]).replace(tzinfo=timezone.utc),
                   poster_url="")
        res = db.movie.update_one({"title": m["title"]}, {"$setOnInsert": doc}, upsert=True)
        counts["movies"] += 1 if res.upserted_id else 0
        movie_ids.append(str(db.movie.find_one({"title": m["title"]}, {"_id": 1})["_id"]))

    db.location.create_index([("location", "2dsphere")])
    theatre_ids = []
    for t in THEATRES:
        doc = {"name": t["name"], "address": t["address"],
               "location": {"type": "Point", "coordinates": t["coordinates"]}}
        res = db.location.update_one({"name": t["name"]}, {"$setOnInsert": doc}, upsert=True)
        counts["theatres"] += 1 if res.upserted_id else 0
        theatre_ids.append(str(db.location.find_one({"name": t["name"]}, {"_id": 1})["_id"]))

    epochs = show_epochs(days)
    for mi, (movie, movie_id) in enumerate(zip(MOVIES, movie_ids)):
        for li, location_id in enumerate(theatre_ids):
            screen = mi + 1
            for ei, epoch in enumerate(epochs):
                key = {"movie_id": movie_id, "location_id": location_id,
                       "show_timing_epoch": epoch, "screen_number": screen}
                doc = dict(key, movie_title=movie["title"], show_type=SHOW_TYPES[(mi + li + ei) % len(SHOW_TYPES)],
                           exits=["left", "right"], seat_rows=seat_rows(), price_label=PRICE["Regular"],
                           aisles={"vertical_after_seat_indexes": [3, 8], "horizontal_after_rows": ["B"]})
                res = db.show.update_one(key, {"$setOnInsert": doc}, upsert=True)
                counts["shows"] += 1 if res.upserted_id else 0

    if vector_dims:
        names = {ix.get("name") for ix in db.knowledge_chunks.list_search_indexes()}
        if index_name not in names:
            from pymongo.operations import SearchIndexModel
            db.knowledge_chunks.create_search_index(SearchIndexModel(
                name=index_name, type="vectorSearch",
                definition={"fields": [{"type": "vector", "path": "embedding",
                                        "numDimensions": vector_dims, "similarity": "cosine"}]}))
            counts["vector_index"] = f"created ({vector_dims} dims)"
        else:
            counts["vector_index"] = "already exists"
    return counts


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--days", type=int, default=3, help="days of shows to create, starting tomorrow (default 3)")
    p.add_argument("--vector-dims", type=int, help="also create the Atlas vector index with this many dimensions")
    p.add_argument("--index-name", default=os.getenv("VECTOR_INDEX_NAME", "vector_index"))
    p.add_argument("--force", action="store_true", help="allow a database name that doesn't end in -uat")
    args = p.parse_args(argv)

    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    uri = os.getenv("MONGO_URI")
    db_name = (os.getenv("MONGO_DB_NAME") or "").strip()
    err = check_db_name(db_name, args.force)
    if err:
        print(err, file=sys.stderr)
        return 2
    if not uri:
        print("MONGO_URI is not set.", file=sys.stderr)
        return 2

    from pymongo import MongoClient
    client = MongoClient(uri)
    counts = seed(client[db_name], args.days, args.vector_dims, args.index_name)
    print(f"Seeded '{db_name}': added {counts}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
