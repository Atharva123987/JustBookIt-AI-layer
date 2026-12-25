"""Show dates in India time. India has no daylight saving, so a fixed offset is enough
and needs no time zone database on the server."""

import datetime

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))


def now_ist():
    return datetime.datetime.now(IST)


def parse_day(value):
    """The India-time day of an ISO date or datetime from the LLM, or None."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo:
        parsed = parsed.astimezone(IST)
    return parsed.date()


def _show_day(show):
    return datetime.datetime.fromtimestamp(show["show_timing_epoch"], IST).date()


def filter_shows_by_day(venues, day):
    """Keep only the shows on the given day. Returns the venues that still have shows,
    and the first later day that has any (None if there is none)."""
    kept, later = [], []
    for venue in venues or []:
        groups = []
        for group in venue.get("shows") or []:
            on_day = {}
            for show_type, shows in group.items():
                later += [d for d in map(_show_day, shows) if d > day]
                matching = [s for s in shows if _show_day(s) == day]
                if matching:
                    on_day[show_type] = matching
            if on_day:
                groups.append(on_day)
        if groups:
            kept.append({**venue, "shows": groups})
    return kept, min(later, default=None)
