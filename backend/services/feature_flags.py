from sqlite3 import Connection

from backend.errors import ApiError
from backend.schemas import BookingCreate, FlagMode

FLAG_NAME = "ENABLE_URGENT_PREEMPT"
CANARY_ROLES = frozenset({"教务处管理员"})


def get_mode(conn: Connection) -> FlagMode:
    saved = conn.execute(
        "SELECT value FROM feature_flags WHERE name = ?", (FLAG_NAME,)
    ).fetchone()
    return saved[0] if saved is not None else "off"


def set_mode(conn: Connection, mode: FlagMode) -> FlagMode:
    conn.execute(
        """INSERT INTO feature_flags(name, value) VALUES (?, ?)
           ON CONFLICT(name) DO UPDATE SET value = excluded.value""",
        (FLAG_NAME, mode),
    )
    return mode


def require_urgent_enabled(conn: Connection, booking: BookingCreate) -> None:
    if booking.priority == "normal":
        return
    mode = get_mode(conn)
    if mode == "all" or (mode == "canary" and booking.role in CANARY_ROLES):
        return
    raise ApiError(
        403, "FEATURE_DISABLED", "当前模拟灰度模式不允许该角色提交高优预约。"
    )
