import re
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta, timezone

LOCAL_TZ = timezone(timedelta(hours=8))
LOCAL_MINUTE_PATTERN = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}\+08:00$"
OPEN_TIME = time(8)
CLOSE_TIME = time(22)
Clock = Callable[[], datetime]


def current_time() -> datetime:
    return datetime.now(UTC)


def fixed_clock(value: str) -> Clock:
    instant = datetime.fromisoformat(value)
    if instant.utcoffset() is None:
        raise ValueError("固定时钟必须包含时区偏移。")

    def now() -> datetime:
        return instant

    return now


def local_today(clock: Clock) -> date:
    return clock().astimezone(LOCAL_TZ).date()


def parse_local_minute(value: str) -> datetime:
    if not re.fullmatch(LOCAL_MINUTE_PATTERN, value):
        raise ValueError("时间须使用带 +08:00 偏移的 ISO 8601 分钟格式。")
    return datetime.fromisoformat(value)


def to_utc(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="minutes")


def to_local(value: str) -> str:
    return (
        datetime.fromisoformat(value).astimezone(LOCAL_TZ).isoformat(timespec="minutes")
    )


def local_day_bounds(day: date) -> tuple[str, str]:
    midnight = datetime.combine(day, time.min, LOCAL_TZ)
    start = datetime.min.replace(tzinfo=UTC) if day == date.min else midnight
    end = (
        datetime.max.replace(tzinfo=UTC)
        if day == date.max
        else midnight + timedelta(days=1)
    )
    return to_utc(start), to_utc(end)


def within_booking_hours(start: datetime, end: datetime) -> bool:
    return (
        start.date() == end.date()
        and OPEN_TIME <= start.time() < end.time() <= CLOSE_TIME
    )
