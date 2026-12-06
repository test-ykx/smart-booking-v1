"""组 A+B：通过公开 API 验收抢占历史、空闲建议与筛选的联合行为。"""

import sys
from importlib import import_module

import pytest
from fastapi.testclient import TestClient

DAY = "2030-01-15"
VENUE = 3
BOOKINGS = "/api/bookings"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SMART_BOOKING_DB_PATH", str(tmp_path / "integration.sqlite3"))
    monkeypatch.setenv("SMART_BOOKING_FIXED_NOW", f"{DAY}T09:00+08:00")
    loaded = [
        name for name in sys.modules if name == "backend" or name.startswith("backend.")
    ]
    for name in loaded:
        monkeypatch.delitem(sys.modules, name)
    try:
        with TestClient(import_module("backend.main").app) as http:
            yield http
    finally:
        for name in tuple(sys.modules):
            if name == "backend" or name.startswith("backend."):
                del sys.modules[name]


def slot(start, end):
    return {
        "venue_id": VENUE,
        "start_at": f"{DAY}T{start}+08:00",
        "end_at": f"{DAY}T{end}+08:00",
    }


def request(title, start, end, **fields):
    return {
        **slot(start, end),
        "title": title,
        "organizer": "语义集成验收组",
        "attendees": 8,
        **fields,
    }


def create(http, payload):
    response = http.post(BOOKINGS, json=payload)
    assert response.status_code == 201, response.text
    item = response.json()
    assert item["status"] == "active" and item["priority"] == payload.get(
        "priority", "normal"
    )
    assert (
        item["start_at"] == payload["start_at"] and item["end_at"] == payload["end_at"]
    )
    return item


def cancel(http, item):
    response = http.post(f"{BOOKINGS}/{item['id']}/cancel")
    assert response.status_code == 200, response.text
    cancelled = {**item, "status": "cancelled"}
    assert response.json() == cancelled
    return cancelled


def assert_list(http, expected, **filters):
    response = http.get(BOOKINGS, params=filters)
    assert response.status_code == 200, response.text
    expected = sorted(expected, key=lambda item: (item["start_at"], item["id"]))
    result = response.json()
    assert type(result["total"]) is int
    assert result == {"items": expected, "total": len(expected)}


@pytest.fixture
def audit_trail(client):
    regular = create(client, request("被抢占的普通预约", "10:00", "11:00"))
    response = client.post("/api/feature-flags", json={"ENABLE_URGENT_PREEMPT": "all"})
    assert response.status_code == 200, response.text
    assert response.json() == {"ENABLE_URGENT_PREEMPT": "all"}

    reason = "验证抢占及取消的审计历史"
    urgent = create(
        client,
        request(
            "抢占后取消的高优预约",
            "10:00",
            "11:00",
            priority="urgent",
            confirm_preempt=True,
            preempt_reason=reason,
        ),
    )
    history = {
        **regular,
        "status": "preempted",
        "preempted_by": urgent["id"],
        "preempt_reason": reason,
    }
    assert_list(client, [history, urgent], venue_id=VENUE, date=DAY)
    cancelled = cancel(client, urgent)
    assert_list(client, [history, cancelled], venue_id=VENUE, date=DAY)
    return history, cancelled


def test_released_slot_with_two_history_records_is_a_valid_suggestion(
    client, audit_trail
):
    history, cancelled = audit_trail
    first_block = create(client, request("堵住早时段", "08:00", "10:00"))
    second_block = create(client, request("紧邻已释放时段", "11:00", "12:00"))
    active_conflict = create(client, request("触发另一场普通冲突", "12:00", "13:00"))
    payload = request("申请改期", "12:00", "13:00")

    response = client.post(BOOKINGS, json=payload)
    assert response.status_code == 409, response.text
    body = response.json()
    assert set(body) == {"error"}
    error = body["error"]
    assert set(error) == {"code", "message", "details"}
    assert error["code"] == "TIME_CONFLICT"
    assert isinstance(error["message"], str) and error["message"].strip()
    conflict_keys = ("id", "venue_id", "title", "start_at", "end_at", "priority")
    assert error["details"]["conflicts"] == [
        {key: active_conflict[key] for key in conflict_keys}
    ]
    suggestions = error["details"]["suggestions"]
    assert suggestions == [slot("10:00", "11:00"), slot("13:00", "14:00")]

    replacement = create(client, {**payload, **suggestions[0]})
    assert_list(
        client,
        [history, cancelled, first_block, second_block, active_conflict, replacement],
        venue_id=VENUE,
        date=DAY,
    )


def test_audit_filter_intersects_status_and_priority(client, audit_trail):
    history, cancelled_urgent = audit_trail
    cancelled_normal = cancel(
        client, create(client, request("另一个已取消的普通预约", "13:00", "14:00"))
    )
    active_urgent = create(
        client, request("另一个有效的高优预约", "14:00", "15:00", priority="urgent")
    )

    assert_list(client, [history], status="preempted")
    assert_list(client, [cancelled_urgent, active_urgent], priority="urgent")
    assert_list(client, [cancelled_urgent, cancelled_normal], status="cancelled")
    # R14–R15：高优撞高优即拒绝，被抢占的原记录保留普通优先级。
    assert_list(client, [], status="preempted", priority="urgent")
    assert_list(client, [history], status="preempted", priority="normal")
    assert_list(client, [cancelled_urgent], status="cancelled", priority="urgent")
