from datetime import date, datetime
from sqlite3 import Connection

from backend.timeutil import CLOSE_TIME, LOCAL_TZ, OPEN_TIME, to_utc

MAX_SUGGESTIONS = 3


def compute_suggestions(
    conn: Connection, venue_id: int, start_utc: str, end_utc: str, date_str: str
) -> list[dict[str, int | str]]:
    """Return the first fit in each free window using the caller's transaction."""
    duration = datetime.fromisoformat(end_utc) - datetime.fromisoformat(start_utc)
    day = date.fromisoformat(date_str)
    cursor = datetime.combine(day, OPEN_TIME, LOCAL_TZ)
    closing = datetime.combine(day, CLOSE_TIME, LOCAL_TZ)
    occupied = conn.execute(
        """SELECT start_at, end_at FROM bookings
           WHERE venue_id = ? AND status = 'active' AND start_at < ? AND end_at > ?
           ORDER BY start_at, id""",
        (venue_id, to_utc(closing), to_utc(cursor)),
    )

    candidates = []
    for busy_start, busy_end in occupied:
        if datetime.fromisoformat(busy_start) - cursor >= duration:
            candidates.append(suggested_slot(venue_id, cursor, cursor + duration))
            if len(candidates) == MAX_SUGGESTIONS:
                return candidates
        cursor = max(cursor, datetime.fromisoformat(busy_end))

    if closing - cursor >= duration:
        candidates.append(suggested_slot(venue_id, cursor, cursor + duration))
    return candidates


def suggested_slot(
    venue_id: int, start: datetime, end: datetime
) -> dict[str, int | str]:
    return {
        "venue_id": venue_id,
        "start_at": start.astimezone(LOCAL_TZ).isoformat(timespec="minutes"),
        "end_at": end.astimezone(LOCAL_TZ).isoformat(timespec="minutes"),
    }


def suggestion_details(
    conn: Connection, venue_id: int, start_utc: str, end_utc: str, date_str: str
):
    return {
        "suggestions": compute_suggestions(conn, venue_id, start_utc, end_utc, date_str)
    }
