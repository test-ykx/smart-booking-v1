from collections.abc import Callable
from sqlite3 import Connection, Row

from backend.schemas import BookingCreate
from backend.services.feature_flags import require_urgent_enabled

check_creation_allowed = require_urgent_enabled


def arbitrate(
    _conn: Connection,
    _booking: BookingCreate,
    _conflicts: list[Row],
    _create_booking: Callable[[], Row],
) -> Row | None:
    """Return a handled booking, or None for the caller to perform normal creation."""
    return None
