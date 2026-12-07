from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from backend.db import write_transaction
from backend.main import create_app
from backend.timeutil import fixed_clock, to_utc

DAY = "2030-01-15"
OTHER_DAY = "2030-01-16"
BOOKINGS = "/api/bookings"
VENUE = 3
ORG = "QA 教研组"


@pytest.fixture
def booking_app(tmp_path):
    path = tmp_path / "suggestions.sqlite3"
    app = create_app(path, fixed_clock(f"{DAY}T09:00+08:00"))
    with TestClient(app) as client:
        yield client, path


def slot(start, end, *, venue=VENUE, day=DAY):
    return {
        "venue_id": venue,
        "start_at": f"{day}T{start}+08:00",
        "end_at": f"{day}T{end}+08:00",
    }


def payload(start, end):
    return {**slot(start, end), "title": "改期申请", "organizer": ORG, "attendees": 8}


def add_row(
    conn,
    title,
    span,
    *,
    organizer=ORG,
    status="active",
    priority="normal",
    preempted_by=None,
):
    return conn.execute(
        """INSERT INTO bookings (
               venue_id, title, organizer, attendees, start_at, end_at,
               status, priority, preempted_by, preempt_reason
           ) VALUES (?, ?, ?, 8, ?, ?, ?, ?, ?, ?)""",
        (
            span["venue_id"],
            title,
            organizer,
            to_utc(datetime.fromisoformat(span["start_at"])),
            to_utc(datetime.fromisoformat(span["end_at"])),
            status,
            priority,
            preempted_by,
            "临时调度" if preempted_by is not None else None,
        ),
    ).lastrowid


def conflict_details(client, booking):
    response = client.post(BOOKINGS, json=booking)
    assert response.status_code == 409, response.text
    error = response.json()["error"]
    assert error["code"] == "TIME_CONFLICT"
    return error["details"]


def test_suggestions_ignore_history_and_limit_first_fit_per_gap(booking_app):
    client, path = booking_app
    with write_transaction(path) as conn:
        urgent = add_row(
            conn,
            "已取消高优",
            slot("08:00", "09:00"),
            status="cancelled",
            priority="urgent",
        )
        add_row(
            conn,
            "已抢占",
            slot("08:00", "09:00"),
            status="preempted",
            preempted_by=urgent,
        )
        add_row(conn, "另一场地", slot("08:00", "09:00", venue=4))
        add_row(conn, "次日", slot("08:00", "09:00", day=OTHER_DAY))
        add_row(conn, "首段占用", slot("09:00", "10:00"), priority="urgent")
        conflict = add_row(conn, "请求冲突", slot("12:00", "13:00"))
        add_row(conn, "中段占用", slot("15:00", "16:00"))
        add_row(conn, "晚段占用", slot("19:00", "20:00"))

    details = conflict_details(client, payload("12:00", "13:00"))
    assert [item["id"] for item in details["conflicts"]] == [conflict]
    assert details["suggestions"] == [
        slot("08:00", "09:00"),
        slot("10:00", "11:00"),
        slot("13:00", "14:00"),
    ]


def test_no_free_window_returns_explicit_empty_suggestions(booking_app):
    client, path = booking_app
    with write_transaction(path) as conn:
        add_row(conn, "紧邻的首段", slot("08:00", "15:00"))
        add_row(conn, "紧邻的尾段", slot("15:00", "22:00"))
    assert conflict_details(client, payload("14:30", "15:30"))["suggestions"] == []


def test_combined_filters_require_every_term_and_preserve_order(booking_app):
    client, path = booking_app
    with write_transaction(path) as conn:
        later = add_row(conn, "稍晚", slot("18:00", "19:00"), priority="urgent")
        early = add_row(conn, "最早", slot("08:00", "09:00"), priority="urgent")
        tied = add_row(
            conn,
            "同一开始时间的历史记录",
            slot("08:00", "09:00"),
            status="cancelled",
            priority="urgent",
        )
        normal = add_row(conn, "普通优先级", slot("09:00", "10:00"))
        add_row(conn, "不同场地", slot("08:00", "09:00", venue=4), priority="urgent")
        add_row(
            conn,
            "不同本地日期",
            slot("08:00", "09:00", day=OTHER_DAY),
            priority="urgent",
        )
        add_row(
            conn,
            "大小写不同",
            slot("10:00", "11:00"),
            organizer="qa 教研组",
            priority="urgent",
        )
        add_row(
            conn,
            "仅前缀匹配",
            slot("11:00", "12:00"),
            organizer=f"{ORG}二组",
            priority="urgent",
        )

    scope = {"venue_id": VENUE, "date": DAY, "organizer": f" {ORG}\t"}
    for filters, expected in (
        ({"status": "active", "priority": "urgent"}, [early, later]),
        ({"status": "cancelled", "priority": "urgent"}, [tied]),
        ({"status": "active", "priority": "normal"}, [normal]),
        ({"priority": "urgent"}, [early, tied, later]),
        ({"status": "preempted", "priority": "urgent"}, []),
    ):
        response = client.get(BOOKINGS, params={**scope, **filters})
        assert response.status_code == 200, response.text
        result = response.json()
        assert set(result) == {"items", "total"}
        assert result["total"] == len(expected)
        assert [item["id"] for item in result["items"]] == expected
