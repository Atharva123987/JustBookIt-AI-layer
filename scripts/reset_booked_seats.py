"""Reset every seat in every show to status "available" and remove booking_id.

Only show.seat_rows[].seats[].status / booking_id are touched. Bookings, user_state,
layout, seat types, costs, aisles and exits are left as they are; no shows are
created or deleted.

Before writing, the current seat_rows of every show that has a non-available seat
or a booking_id is saved to a JSON backup file (pass --backup-dir), so the reset
can be undone with --restore <file>.

Usage:
    python scripts/reset_booked_seats.py --dry-run
    python scripts/reset_booked_seats.py --backup-dir <folder>
    python scripts/reset_booked_seats.py --restore <backup.json>

Needs pymongo + python-dotenv. Reads MONGO_URI from the environment or from
../JustBookIt-BE/.env (override with --env-file).
"""
import argparse
import datetime
import json
import os
import sys

from bson import json_util
from dotenv import dotenv_values
from pymongo import MongoClient, UpdateOne

DB_NAME = "ticket-booking-system"
DEFAULT_ENV = os.path.join(os.path.dirname(__file__), "..", "..", "JustBookIt-BE", ".env")


def get_db(env_file):
    uri = os.environ.get("MONGO_URI") or dotenv_values(env_file).get("MONGO_URI")
    if not uri:
        sys.exit("MONGO_URI not set (env or %s)" % env_file)
    return MongoClient(uri, serverSelectionTimeoutMS=20000)[DB_NAME]


def has_booking_id(seat):
    v = seat.get("booking_id")
    return v is not None and str(v) != ""


def stats(db):
    out = {"shows": 0, "seats": 0, "not_available": 0, "reserved": 0,
           "with_booking_id": 0, "other_statuses": {}, "shows_needing_reset": 0}
    for show in db.show.find({}, {"seat_rows": 1}):
        out["shows"] += 1
        dirty = False
        for row in show.get("seat_rows") or []:
            for seat in row.get("seats") or []:
                out["seats"] += 1
                st = seat.get("status")
                if st != "available":
                    out["not_available"] += 1
                    dirty = True
                if st == "reserved":
                    out["reserved"] += 1
                if st not in ("available", "reserved"):
                    out["other_statuses"][str(st)] = out["other_statuses"].get(str(st), 0) + 1
                if has_booking_id(seat):
                    out["with_booking_id"] += 1
                    dirty = True
        if dirty:
            out["shows_needing_reset"] += 1
    out["booking_docs"] = db.booking.count_documents({})
    out["user_state_docs"] = db.user_state.count_documents({})
    return out


def reset(db, backup_dir, dry_run):
    # Only shows that actually have a non-available seat or a booking_id.
    # ($ne on an array path means "no element equals", so use $elemMatch per seat.)
    dirty_filter = {"seat_rows": {"$elemMatch": {"seats": {"$elemMatch": {"$or": [
        {"status": {"$ne": "available"}},
        {"booking_id": {"$exists": True}},
    ]}}}}}
    targets = list(db.show.find(dirty_filter, {"seat_rows": 1}))
    seats_changed = sum(
        1 for s in targets for r in s.get("seat_rows") or [] for seat in r.get("seats") or []
        if seat.get("status") != "available" or "booking_id" in seat
    )
    print(f"Shows to update: {len(targets)}, seats to change: {seats_changed}")
    if dry_run or not targets:
        return 0, seats_changed

    if backup_dir:
        os.makedirs(backup_dir, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        path = os.path.join(backup_dir, f"show_seat_rows_backup_{stamp}.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write(json_util.dumps(targets))
        print(f"Backup of {len(targets)} shows' seat_rows written to {path}")

    ops = []
    for s in targets:
        # Shows with an empty seat_rows array, or rows with no seats, match nothing
        # here; $[] over an empty array is a no-op, so nothing breaks.
        ops.append(UpdateOne(
            {"_id": s["_id"], "seat_rows.0.seats": {"$exists": True}},
            {"$set": {"seat_rows.$[].seats.$[].status": "available"},
             "$unset": {"seat_rows.$[].seats.$[].booking_id": ""}},
        ))
    res = db.show.bulk_write(ops, ordered=False)
    print(f"Matched {res.matched_count} shows, modified {res.modified_count} shows")
    return res.modified_count, seats_changed


def restore(db, path):
    with open(path, encoding="utf-8") as f:
        docs = json_util.loads(f.read())
    ops = [UpdateOne({"_id": d["_id"]}, {"$set": {"seat_rows": d["seat_rows"]}}) for d in docs]
    res = db.show.bulk_write(ops, ordered=False) if ops else None
    print(f"Restored seat_rows of {res.modified_count if res else 0} / {len(docs)} shows from {path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--env-file", default=DEFAULT_ENV)
    ap.add_argument("--backup-dir")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--restore")
    a = ap.parse_args()
    db = get_db(a.env_file)

    if a.restore:
        restore(db, a.restore)
        return

    before = stats(db)
    print("BEFORE:", json.dumps(before))
    if not a.dry_run and not a.backup_dir:
        sys.exit("Refusing to write without --backup-dir (or use --dry-run)")
    shows_modified, seats_changed = reset(db, a.backup_dir, a.dry_run)
    after = stats(db)
    print("AFTER:", json.dumps(after))
    print(f"SUMMARY: shows touched={shows_modified}, seats changed={seats_changed}, "
          f"seats reserved before={before['reserved']}, seats reserved now={after['reserved']}, "
          f"non-available now={after['not_available']}, booking_id now={after['with_booking_id']}, "
          f"booking docs {before['booking_docs']}->{after['booking_docs']}, "
          f"user_state docs {before['user_state_docs']}->{after['user_state_docs']}")


if __name__ == "__main__":
    main()
