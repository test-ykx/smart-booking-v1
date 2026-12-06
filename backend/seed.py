from datetime import date
from pathlib import Path

from backend.db import SCHEMA, write_transaction
from backend.timeutil import parse_local_minute, to_utc

VENUES = (
    (1, "行政楼301会议室", 20),
    (2, "AI实训室A", 40),
    (3, "学术报告厅", 120),
    (4, "创新研讨室", 12),
)
DEMO_BOOKINGS = (
    (1, "教学协调会", "教务科", 12, "10:00", "11:00"),
    (2, "机器视觉实训", "实训中心", 24, "14:00", "15:30"),
)


def initialize(path: Path, today: date) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with write_transaction(path) as conn:
        for statement in SCHEMA:
            conn.execute(statement)
        inserted = conn.execute(
            "INSERT OR IGNORE INTO demo_metadata VALUES ('v1_seed')"
        )
        if not inserted.rowcount:
            return
        conn.executemany(
            "INSERT INTO venues(id, name, capacity) VALUES (?, ?, ?)", VENUES
        )
        for venue_id, title, organizer, attendees, start, end in DEMO_BOOKINGS:
            start_utc = to_utc(parse_local_minute(f"{today}T{start}+08:00"))
            end_utc = to_utc(parse_local_minute(f"{today}T{end}+08:00"))
            conn.execute(
                """INSERT INTO bookings(venue_id, title, organizer, attendees, start_at, end_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (venue_id, title, organizer, attendees, start_utc, end_utc),
            )
