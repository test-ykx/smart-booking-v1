import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS venues (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        capacity INTEGER NOT NULL CHECK (capacity > 0)
    )""",
    """CREATE TABLE IF NOT EXISTS bookings (
        id INTEGER PRIMARY KEY,
        venue_id INTEGER NOT NULL REFERENCES venues(id),
        title TEXT NOT NULL,
        organizer TEXT NOT NULL,
        attendees INTEGER NOT NULL CHECK (attendees > 0),
        start_at TEXT NOT NULL,
        end_at TEXT NOT NULL CHECK (end_at > start_at),
        status TEXT NOT NULL DEFAULT 'active'
            CHECK (status IN ('active', 'cancelled', 'preempted')),
        priority TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('normal', 'urgent')),
        preempted_by INTEGER REFERENCES bookings(id),
        preempt_reason TEXT
    )""",
    """CREATE INDEX IF NOT EXISTS bookings_venue_status_start
       ON bookings(venue_id, status, start_at)""",
    """CREATE TABLE IF NOT EXISTS demo_metadata (
        key TEXT PRIMARY KEY
    )""",
    """CREATE TABLE IF NOT EXISTS feature_flags (
        name TEXT PRIMARY KEY,
        value TEXT NOT NULL CHECK (value IN ('off', 'canary', 'all'))
    )""",
)


@contextmanager
def connect(path: Path) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(path, timeout=15, isolation_level=None)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        yield conn
    finally:
        conn.close()


@contextmanager
def write_transaction(path: Path) -> Iterator[sqlite3.Connection]:
    with connect(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise


def find_conflicts(
    conn: sqlite3.Connection, venue_id: int, start_utc: str, end_utc: str
):
    # Half-open intervals overlap only when both strict inequalities hold.
    return conn.execute(
        """SELECT * FROM bookings
           WHERE venue_id = ? AND status = 'active' AND start_at < ? AND end_at > ?
           ORDER BY start_at, id""",
        (venue_id, end_utc, start_utc),
    ).fetchall()
