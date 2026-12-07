import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from backend.db import connect
from backend.main import create_app
from backend.timeutil import fixed_clock

DATE = "2030-01-15"
FIXED_NOW = f"{DATE}T09:00+08:00"
BOOKINGS = "/api/bookings"


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "unit.sqlite3"


@pytest.fixture
def client(db_path):
    with TestClient(create_app(db_path, fixed_clock(FIXED_NOW))) as browser:
        yield browser


def booking(start="11:00", end="12:00", *, date=DATE, **changes):
    return {
        "venue_id": 1,
        "title": "测试演示预约",
        "organizer": "测试教学组",
        "attendees": 8,
        "start_at": f"{date}T{start}+08:00",
        "end_at": f"{date}T{end}+08:00",
        **changes,
    }


def assert_error(response, status, code):
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error"}
    error = body["error"]
    assert set(error) == {"code", "message", "details"}
    assert error["code"] == code
    assert error["message"]
    assert isinstance(error["details"], dict)
    return error["details"]


def test_seed_venues(client):
    assert client.get("/api/venues").json() == {
        "total": 4,
        "items": [
            {"id": 1, "name": "行政楼301会议室", "capacity": 20},
            {"id": 2, "name": "AI实训室A", "capacity": 40},
            {"id": 3, "name": "学术报告厅", "capacity": 120},
            {"id": 4, "name": "创新研讨室", "capacity": 12},
        ],
    }


def test_seed_restarts_preserve_records_and_cancellation(db_path):
    with TestClient(create_app(db_path, fixed_clock(FIXED_NOW))) as client:
        result = client.get(BOOKINGS).json()
        assert result["total"] == 2
        first, second = result["items"]
        assert [
            (item["title"], item["start_at"], item["end_at"])
            for item in (first, second)
        ] == [
            ("教学协调会", f"{DATE}T10:00+08:00", f"{DATE}T11:00+08:00"),
            ("机器视觉实训", f"{DATE}T14:00+08:00", f"{DATE}T15:30+08:00"),
        ]
        assert all(
            item["priority"] == "normal" and item["status"] == "active"
            for item in (first, second)
        )
        cancelled = client.post(f"{BOOKINGS}/{first['id']}/cancel").json()
        assert cancelled["status"] == "cancelled"
    next_day = fixed_clock("2030-01-15T16:30+00:00")
    with TestClient(create_app(db_path, next_day)) as client:
        assert client.get("/api/venues").json()["total"] == 4
        assert client.get(BOOKINGS).json() == {"total": 2, "items": [cancelled, second]}
    with TestClient(create_app(db_path.with_name("other.sqlite3"), next_day)) as client:
        result = client.get(BOOKINGS).json()
        assert result["total"] == 2
        assert all(
            item["start_at"].startswith("2030-01-16T") for item in result["items"]
        )


def test_schedule_filters_and_order(client):
    later = client.post(BOOKINGS, json=booking("16:00", "17:00")).json()
    earlier = client.post(BOOKINGS, json=booking("09:00", "10:00")).json()
    client.post(BOOKINGS, json=booking("09:00", "10:00", date="2030-01-16"))
    result = client.get(BOOKINGS, params={"venue_id": 1, "date": DATE}).json()
    assert result["total"] == 3
    assert result["items"][0] == earlier and result["items"][-1] == later
    empty = client.get(BOOKINGS, params={"venue_id": 4, "date": DATE}).json()
    assert empty == {"total": 0, "items": []}


@pytest.mark.parametrize(("start", "end"), [("09:00", "10:00"), ("11:00", "12:00")])
def test_adjacent_half_open_slots_are_allowed(client, start, end):
    payload = booking(start, end)
    created = client.post(BOOKINGS, json=payload)
    assert created.status_code == 201, created.text
    item = created.json()
    assert item["id"] > 0
    assert item["status"] == "active" and item["priority"] == "normal"
    assert item["preempted_by"] is None and item["preempt_reason"] is None
    assert (
        item["start_at"] == payload["start_at"] and item["end_at"] == payload["end_at"]
    )


def test_overlap_reports_all_conflicts_sorted(client):
    assert (
        client.post(
            BOOKINGS, json=booking("11:00", "12:00", title="第二项")
        ).status_code
        == 201
    )
    failures = assert_error(
        client.post(BOOKINGS, json=booking("10:59", "11:59")), 409, "TIME_CONFLICT"
    )
    assert set(failures) == {"conflicts", "suggestions"}
    assert failures["suggestions"] == [
        {
            "venue_id": 1,
            "start_at": f"{DATE}T08:00+08:00",
            "end_at": f"{DATE}T09:00+08:00",
        },
        {
            "venue_id": 1,
            "start_at": f"{DATE}T12:00+08:00",
            "end_at": f"{DATE}T13:00+08:00",
        },
    ]
    assert [conflict["title"] for conflict in failures["conflicts"]] == [
        "教学协调会",
        "第二项",
    ]
    assert set(failures["conflicts"][0]) == {
        "id",
        "venue_id",
        "title",
        "start_at",
        "end_at",
        "priority",
    }
    assert (
        client.post(BOOKINGS, json=booking("10:59", "11:59", venue_id=3)).status_code
        == 201
    )


def test_cancel_is_logical_idempotent_and_releases_slot(client):
    created = client.post(BOOKINGS, json=booking()).json()
    path = f"{BOOKINGS}/{created['id']}/cancel"
    first = client.post(path, json={})
    assert first.status_code == 200 and first.json()["status"] == "cancelled"
    assert client.post(path).json() == first.json()
    replacement = client.post(BOOKINGS, json=booking(title="重新预约"))
    assert replacement.status_code == 201
    assert replacement.json()["id"] != created["id"]
    assert first.json() in client.get(BOOKINGS).json()["items"]


@pytest.mark.parametrize(
    ("start", "end", "utc"),
    [
        ("08:00", "08:01", f"{DATE}T00:00+00:00"),
        ("21:59", "22:00", f"{DATE}T13:59+00:00"),
    ],
)
def test_boundary_minutes_store_utc(client, db_path, start, end, utc):
    response = client.post(BOOKINGS, json=booking(start, end))
    assert response.status_code == 201, response.text
    with connect(db_path) as conn:
        row = conn.execute(
            "SELECT start_at FROM bookings WHERE id = ?", (response.json()["id"],)
        ).fetchone()
    assert row["start_at"] == utc


@pytest.mark.parametrize(
    "payload",
    [
        booking("07:59", "08:30"),
        booking("21:59", "22:01"),
        booking("21:59", end_at="2030-01-16T08:00+08:00"),
    ],
)
def test_outside_hours_and_cross_day(client, payload):
    assert_error(client.post(BOOKINGS, json=payload), 422, "OUTSIDE_BOOKING_HOURS")
    assert client.get(BOOKINGS).json()["total"] == 2


@pytest.mark.parametrize(("start", "end"), [("11:00", "11:00"), ("23:00", "07:00")])
def test_invalid_time_range_takes_priority(client, start, end):
    assert_error(
        client.post(BOOKINGS, json=booking(start, end)), 422, "INVALID_TIME_RANGE"
    )


def test_capacity_boundary(client):
    assert client.post(BOOKINGS, json=booking(attendees=20)).status_code == 201
    details = assert_error(
        client.post(BOOKINGS, json=booking(attendees=21)), 422, "CAPACITY_EXCEEDED"
    )
    assert details == {"capacity": 20, "attendees": 21}
    assert client.get(BOOKINGS).json()["total"] == 3


@pytest.mark.parametrize(
    "start_at",
    [
        f"{DATE}T11:00:00+08:00",
        f"{DATE}T03:00Z",
        f"{DATE}T03:00+00:00",
        "2030-02-30T11:00+08:00",
    ],
)
def test_invalid_time_format_and_date(client, start_at):
    assert_error(
        client.post(BOOKINGS, json=booking(start_at=start_at)), 422, "VALIDATION_ERROR"
    )


def test_contract_rejects_extra_fields(client):
    for response in (
        client.post(BOOKINGS, json=booking(status="cancelled")),
        client.post(f"{BOOKINGS}/1/cancel", json={"status": "cancelled"}),
        client.get(BOOKINGS, params={"another": "unknown"}),
        client.get("/api/venues", params={"another": "unknown"}),
        client.get("/api/feature-flags", params={"another": "unknown"}),
    ):
        assert_error(response, 422, "VALIDATION_ERROR")
    assert client.get(BOOKINGS).json()["items"][0]["status"] == "active"


@pytest.mark.parametrize("body", ["", "null", "[]", "{"])
def test_invalid_root_body_has_body_field(client, body):
    response = client.post(
        BOOKINGS, content=body, headers={"content-type": "application/json"}
    )
    assert assert_error(response, 422, "VALIDATION_ERROR") == {"fields": ["body"]}


def test_bad_path_and_missing_records(client):
    assert_error(client.post(f"{BOOKINGS}/bad/cancel"), 422, "VALIDATION_ERROR")
    assert_error(client.post(f"{BOOKINGS}/999/cancel"), 404, "BOOKING_NOT_FOUND")
    assert_error(
        client.post(BOOKINGS, json=booking(venue_id=999)), 404, "VENUE_NOT_FOUND"
    )


def test_flags_default_off_and_urgent_is_disabled(client):
    assert client.get("/api/feature-flags").json() == {"ENABLE_URGENT_PREEMPT": "off"}
    response = client.post(
        BOOKINGS, json=booking(priority="urgent", role="教务处管理员")
    )
    assert_error(response, 403, "FEATURE_DISABLED")
    assert client.get(BOOKINGS).json()["total"] == 2


def test_five_concurrent_requests_allow_one_winner(client):
    barrier = Barrier(5, timeout=10)

    def attempt(index):
        barrier.wait()
        return client.post(
            BOOKINGS, json=booking(title=f"并发预约 {index}", venue_id=4)
        )

    with ThreadPoolExecutor(max_workers=5) as pool:
        responses = list(pool.map(attempt, range(5)))
    assert sorted(response.status_code for response in responses) == [
        201,
        409,
        409,
        409,
        409,
    ]
    for response in responses:
        if response.status_code == 409:
            assert_error(response, 409, "TIME_CONFLICT")
    assert (
        client.get(BOOKINGS, params={"venue_id": 4, "date": DATE}).json()["total"] == 1
    )


def test_other_database_failure_propagates_as_500(db_path):
    app = create_app(db_path, fixed_clock(FIXED_NOW))
    with TestClient(app) as client:
        with connect(db_path) as conn:
            conn.execute("""CREATE TRIGGER reject_new_booking BEFORE INSERT ON bookings
                            BEGIN SELECT RAISE(ABORT, 'injected database failure'); END""")
        with pytest.raises(sqlite3.IntegrityError, match="injected database failure"):
            client.post(BOOKINGS, json=booking())
    with TestClient(app, raise_server_exceptions=False) as client:
        assert_error(client.post(BOOKINGS, json=booking()), 500, "INTERNAL_ERROR")
        assert client.get(BOOKINGS).json()["total"] == 2
