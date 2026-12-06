from functools import partial
from sqlite3 import Connection, Row
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from backend.db import connect, find_conflicts, write_transaction
from backend.errors import ApiError
from backend.schemas import (
    BookingCreate,
    BookingFilters,
    EmptyInput,
    PositiveId,
    booking_record,
    conflict_record,
)
from backend.services import booking_query, preemption, suggestions
from backend.timeutil import parse_local_minute, to_utc, within_booking_hours

router = APIRouter(prefix="/api/bookings")


@router.get("")
def list_bookings(request: Request, filters: Annotated[BookingFilters, Query()]):
    with connect(request.app.state.db_path) as conn:
        rows = booking_query.list_bookings(conn, **filters.model_dump())
    return {"items": [booking_record(row) for row in rows], "total": len(rows)}


def insert_booking(
    conn: Connection, payload: BookingCreate, start_utc: str, end_utc: str
) -> Row:
    return conn.execute(
        """INSERT INTO bookings(venue_id, title, organizer, attendees, start_at, end_at, priority)
           VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING *""",
        (
            payload.venue_id,
            payload.title,
            payload.organizer,
            payload.attendees,
            start_utc,
            end_utc,
            payload.priority,
        ),
    ).fetchone()


@router.post("", status_code=201)
def create_booking(request: Request, payload: BookingCreate):
    start = parse_local_minute(payload.start_at)
    end = parse_local_minute(payload.end_at)
    if start >= end:
        raise ApiError(422, "INVALID_TIME_RANGE", "结束时间须晚于开始时间。")
    if not within_booking_hours(start, end):
        raise ApiError(422, "OUTSIDE_BOOKING_HOURS", "预约须在同日 08:00–22:00 内。")
    start_utc, end_utc = to_utc(start), to_utc(end)

    with write_transaction(request.app.state.db_path) as conn:
        venue = booking_query.get_venue(conn, payload.venue_id)
        if payload.attendees > venue["capacity"]:
            raise ApiError(
                422,
                "CAPACITY_EXCEEDED",
                "参与人数超出场地容量。",
                {
                    "capacity": venue["capacity"],
                    "attendees": payload.attendees,
                },
            )
        preemption.check_creation_allowed(conn, payload)
        conflicts = find_conflicts(conn, payload.venue_id, start_utc, end_utc)
        if payload.priority == "normal" and conflicts:
            details = {"conflicts": [conflict_record(row) for row in conflicts]}
            details.update(
                suggestions.suggestion_details(
                    conn, payload.venue_id, start_utc, end_utc, start.date().isoformat()
                )
            )
            raise ApiError(409, "TIME_CONFLICT", "该场地已有重叠预约。", details)
        insert = partial(insert_booking, conn, payload, start_utc, end_utc)
        row = preemption.arbitrate(conn, payload, conflicts, insert)
        if row is None:
            row = insert()
    return booking_record(row)


async def validate_cancel_body(
    request: Request, payload: EmptyInput | None = None
) -> None:
    if payload is None and await request.body():
        raise ApiError(
            422, "VALIDATION_ERROR", "取消请求须为空或为空对象。", {"fields": ["body"]}
        )


@router.post("/{booking_id}/cancel", dependencies=[Depends(validate_cancel_body)])
def cancel_booking(request: Request, booking_id: PositiveId):
    with write_transaction(request.app.state.db_path) as conn:
        row = conn.execute(
            "SELECT * FROM bookings WHERE id = ?", (booking_id,)
        ).fetchone()
        if row is None:
            raise ApiError(404, "BOOKING_NOT_FOUND", "预约不存在。")
        if row["status"] == "preempted":
            raise ApiError(409, "BOOKING_PREEMPTED", "已抢占记录保留原状态。")
        if row["status"] == "active":
            row = conn.execute(
                "UPDATE bookings SET status = 'cancelled' WHERE id = ? RETURNING *",
                (booking_id,),
            ).fetchone()
    return booking_record(row)
