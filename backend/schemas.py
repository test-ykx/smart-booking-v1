from datetime import date
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from backend.timeutil import LOCAL_MINUTE_PATTERN, parse_local_minute, to_local

Priority = Literal["normal", "urgent"]
BookingStatus = Literal["active", "cancelled", "preempted"]
FlagMode = Literal["off", "canary", "all"]
PositiveId = Annotated[int, Field(gt=0, le=2**63 - 1)]
BodyPositiveInt = Annotated[int, Field(strict=True, gt=0)]
NonBlankText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


def real_minute(value: str) -> str:
    parse_local_minute(value)
    return value


def real_date(value: str) -> str:
    date.fromisoformat(value)
    return value


LocalMinute = Annotated[
    str, StringConstraints(pattern=LOCAL_MINUTE_PATTERN), AfterValidator(real_minute)
]
LocalDate = Annotated[
    str,
    StringConstraints(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"),
    AfterValidator(real_date),
]


class EmptyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BookingCreate(EmptyInput):
    venue_id: Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]
    title: NonBlankText
    organizer: NonBlankText
    attendees: BodyPositiveInt
    start_at: LocalMinute
    end_at: LocalMinute
    priority: Priority = "normal"
    role: str = ""
    confirm_preempt: bool = Field(default=False, strict=True)
    preempt_reason: str = ""


class BookingFilters(EmptyInput):
    venue_id: PositiveId | None = None
    date: LocalDate | None = None
    status: BookingStatus | None = None
    organizer: NonBlankText | None = None
    priority: Priority | None = None


class FlagInput(EmptyInput):
    ENABLE_URGENT_PREEMPT: FlagMode


def booking_record(row) -> dict:
    record = dict(row)
    record["start_at"] = to_local(row["start_at"])
    record["end_at"] = to_local(row["end_at"])
    return record


def conflict_record(row) -> dict:
    record = booking_record(row)
    return {
        key: record[key]
        for key in ("id", "venue_id", "title", "start_at", "end_at", "priority")
    }
