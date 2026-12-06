from sqlite3 import Connection


def compute_suggestions(
    conn: Connection, venue_id: int, start_utc: str, end_utc: str, date_str: str
):
    """Reserved for the Slice 2 implementation using the caller's transaction."""
    return []


def suggestion_details(
    conn: Connection, venue_id: int, start_utc: str, end_utc: str, date_str: str
):
    candidates = compute_suggestions(conn, venue_id, start_utc, end_utc, date_str)
    return {"suggestions": candidates} if candidates else {}
