from sqlite3 import Connection

from backend.errors import ApiError
from backend.schemas import BookingCreate, FlagMode

FLAG_NAME = "ENABLE_URGENT_PREEMPT"


def get_mode(_conn: Connection) -> FlagMode:
    return "off"


def set_mode(conn: Connection, mode: FlagMode) -> FlagMode:
    if mode != "off":
        raise ApiError(403, "FEATURE_DISABLED", "当前切片尚未启用高优抢占。")
    return get_mode(conn)


def require_urgent_enabled(conn: Connection, booking: BookingCreate) -> None:
    if booking.priority == "normal":
        return
    mode = get_mode(conn)
    raise ApiError(403, "FEATURE_DISABLED", f"当前高优预约不可用，开关模式为 {mode}。")
