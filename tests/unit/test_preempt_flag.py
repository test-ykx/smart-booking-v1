import pytest
from fastapi.testclient import TestClient

from backend.db import connect
from backend.main import create_app
from backend.timeutil import fixed_clock

DAY = "2030-01-15"
FLAGS = "/api/feature-flags"
BOOKINGS = "/api/bookings"
KEY = "ENABLE_URGENT_PREEMPT"


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path / "preempt.sqlite3", fixed_clock(f"{DAY}T09:00+08:00"))


def booking(title, start="09:00", end="10:00", **fields):
    return {
        "title": title,
        "venue_id": 3,
        "organizer": "测试教研组",
        "attendees": 8,
        "start_at": f"{DAY}T{start}+08:00",
        "end_at": f"{DAY}T{end}+08:00",
        **fields,
    }


def set_mode(client, mode):
    response = client.post(FLAGS, json={KEY: mode})
    assert response.status_code == 200, response.text
    assert response.json() == {KEY: mode}


def test_mode_persists_across_restart(app):
    with TestClient(app) as client:
        assert client.get(FLAGS).json() == {KEY: "off"}
        set_mode(client, "canary")
    restarted = create_app(app.state.db_path, fixed_clock(f"{DAY}T09:00+08:00"))
    with TestClient(restarted) as client:
        assert client.get(FLAGS).json() == {KEY: "canary"}
        set_mode(client, "all")
        set_mode(client, "off")
        assert client.get(FLAGS).json() == {KEY: "off"}


@pytest.mark.parametrize("role", ["", "普通教师", "教务处管理员 "])
def test_canary_requires_exact_role(app, role):
    with TestClient(app) as client:
        set_mode(client, "canary")
        rejected = client.post(
            BOOKINGS, json=booking("拒绝的高优", priority="urgent", role=role)
        )
        assert rejected.status_code == 403
        assert rejected.json()["error"]["code"] == "FEATURE_DISABLED"
        admitted = client.post(
            BOOKINGS, json=booking("允许的高优", priority="urgent", role="教务处管理员")
        )
        assert admitted.status_code == 201


def test_failure_on_second_update_rolls_back_all_changes(app):
    with TestClient(app, raise_server_exceptions=False) as client:
        set_mode(client, "all")
        for payload in (booking("第一场"), booking("第二场", "10:00", "11:00")):
            assert client.post(BOOKINGS, json=payload).status_code == 201
        params = {"venue_id": 3, "date": DAY}
        before = client.get(BOOKINGS, params=params).json()
        with connect(app.state.db_path) as conn:
            conn.execute(
                """CREATE TRIGGER fail_second_preemption BEFORE UPDATE OF status ON bookings
                   WHEN OLD.title = '第二场' AND NEW.status = 'preempted'
                   BEGIN SELECT RAISE(ABORT, 'test write failure'); END"""
            )
        payload = booking(
            "高优整场",
            "09:00",
            "11:00",
            priority="urgent",
            confirm_preempt=True,
            preempt_reason="调整课程",
        )
        failed = client.post(BOOKINGS, json=payload)
        assert failed.status_code == 500
        assert failed.json()["error"]["code"] == "INTERNAL_ERROR"
        assert client.get(BOOKINGS, params=params).json() == before

        with connect(app.state.db_path) as conn:
            conn.execute("DROP TRIGGER fail_second_preemption")
        retry = client.post(BOOKINGS, json=payload)
        assert retry.status_code == 201, retry.text
        winner = retry.json()
        records = client.get(BOOKINGS, params=params).json()
        assert records["total"] == 3
        assert {item["id"]: item for item in records["items"]} == {
            winner["id"]: winner,
            **{
                old["id"]: {
                    **old,
                    "status": "preempted",
                    "preempted_by": winner["id"],
                    "preempt_reason": "调整课程",
                }
                for old in before["items"]
            },
        }
