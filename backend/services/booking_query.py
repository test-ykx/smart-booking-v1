from datetime import date as calendar_date
from sqlite3 import Connection, Row

from backend.errors import ApiError
from backend.timeutil import local_day_bounds


def get_venue(conn: Connection, venue_id: int) -> Row:
    venue = conn.execute(
        "SELECT id, name, capacity FROM venues WHERE id = ?", (venue_id,)
    ).fetchone()
    if venue is None:
        raise ApiError(404, "VENUE_NOT_FOUND", "所选场地不存在。")
    return venue


def list_bookings(
    conn: Connection,
    venue_id: int | None,
    date: str | None,
    status: str | None,
    organizer: str | None,
    priority: str | None,
) -> list[Row]:
    if venue_id is not None:
        get_venue(conn, venue_id)
    start, end = (
        local_day_bounds(calendar_date.fromisoformat(date)) if date else (None, None)
    )
    return conn.execute(
        """SELECT * FROM bookings
           WHERE (:venue_id IS NULL OR venue_id = :venue_id)
             AND (:day_start IS NULL OR (start_at >= :day_start AND start_at < :day_end))
             AND (:status IS NULL OR status = :status)
             AND (:organizer IS NULL OR organizer COLLATE BINARY = :organizer)
             AND (:priority IS NULL OR priority = :priority)
           ORDER BY start_at, id""",
        {
            "venue_id": venue_id,
            "day_start": start,
            "day_end": end,
            "status": status,
            "organizer": organizer.strip() if organizer is not None else None,
            "priority": priority,
        },
    ).fetchall()
