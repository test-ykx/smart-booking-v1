from collections.abc import Callable
from sqlite3 import Connection, Row

from backend.errors import ApiError
from backend.schemas import BookingCreate, conflict_record
from backend.services.feature_flags import require_urgent_enabled

check_creation_allowed = require_urgent_enabled


def arbitrate(
    conn: Connection,
    booking: BookingCreate,
    conflicts: list[Row],
    create_booking: Callable[[], Row],
) -> Row | None:
    """Resolve urgent conflicts using the same write transaction as the caller."""
    if booking.priority != "urgent" or not conflicts:
        return None

    urgent_conflicts = [row for row in conflicts if row["priority"] == "urgent"]
    if urgent_conflicts:
        raise ApiError(
            409,
            "URGENT_CONFLICT",
            "该场地已有重叠的高优预约。",
            {"conflicts": [conflict_record(row) for row in urgent_conflicts]},
        )
    if not booking.confirm_preempt:
        raise ApiError(
            409,
            "PREEMPT_CONFIRM_REQUIRED",
            "请确认抢占并说明原因。",
            {"conflicts": [conflict_record(row) for row in conflicts]},
        )
    reason = booking.preempt_reason.strip()
    if not reason:
        raise ApiError(422, "PREEMPT_REASON_REQUIRED", "抢占原因不能为空白。")

    # Insert first so each audit link references an existing booking in this transaction.
    urgent = create_booking()
    updated = conn.executemany(
        """UPDATE bookings SET status = 'preempted', preempted_by = ?, preempt_reason = ?
           WHERE id = ? AND status = 'active' AND priority = 'normal'""",
        [(urgent["id"], reason, row["id"]) for row in conflicts],
    )
    if updated.rowcount != len(conflicts):
        raise RuntimeError("未能更新所有待抢占预约。")
    return urgent
