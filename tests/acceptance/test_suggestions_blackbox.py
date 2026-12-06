"""组 B：通过公开 API 独立验收建议和筛选，无需启用抢占。"""

import sys
from datetime import datetime
from importlib import import_module

import pytest
from fastapi.testclient import TestClient

DAY = "2030-01-15"
OTHER_DAY = "2030-01-16"
VENUE = 3
OTHER_VENUE = 4
BOOKINGS = "/api/bookings"
ORGANIZER = "QA 教研组"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SMART_BOOKING_DB_PATH", str(tmp_path / "suggestions.sqlite3"))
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


def minute(value, day=DAY):
    return f"{day}T{value}+08:00"


def slot(start, end, *, venue=VENUE, day=DAY):
    return {
        "venue_id": venue,
        "start_at": minute(start, day),
        "end_at": minute(end, day),
    }


def request(title, start, end, *, venue=VENUE, day=DAY, organizer=ORGANIZER):
    return {
        **slot(start, end, venue=venue, day=day),
        "title": title,
        "organizer": organizer,
        "attendees": 8,
    }


def create(http, payload):
    response = http.post(BOOKINGS, json=payload)
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["status"] == "active" and created["priority"] == "normal"
    for key, value in payload.items():
        assert created[key] == value
    return created


def cancel(http, item):
    response = http.post(f"{BOOKINGS}/{item['id']}/cancel")
    assert response.status_code == 200, response.text
    cancelled = {**item, "status": "cancelled"}
    assert response.json() == cancelled
    return cancelled


def conflict_suggestions(http, payload, conflict):
    response = http.post(BOOKINGS, json=payload)
    assert response.status_code == 409, response.text
    body = response.json()
    assert set(body) == {"error"}
    error = body["error"]
    assert set(error) == {"code", "message", "details"}
    assert error["code"] == "TIME_CONFLICT"
    assert isinstance(error["message"], str) and error["message"].strip()
    details = error["details"]
    conflict_keys = ("id", "venue_id", "title", "start_at", "end_at", "priority")
    assert details["conflicts"] == [{key: conflict[key] for key in conflict_keys}]
    suggestions = details["suggestions"]
    assert isinstance(suggestions, list) and len(suggestions) <= 3
    starts = [candidate["start_at"] for candidate in suggestions]
    assert starts == sorted(set(starts))
    requested_length = datetime.fromisoformat(
        payload["end_at"]
    ) - datetime.fromisoformat(payload["start_at"])
    for candidate in suggestions:
        assert set(candidate) == {"venue_id", "start_at", "end_at"}
        assert candidate["venue_id"] == payload["venue_id"]
        assert (
            minute("08:00")
            <= candidate["start_at"]
            < candidate["end_at"]
            <= minute("22:00")
        )
        assert (
            datetime.fromisoformat(candidate["end_at"])
            - datetime.fromisoformat(candidate["start_at"])
            == requested_length
        )
    return suggestions


def items(http, **filters):
    response = http.get(BOOKINGS, params=filters)
    assert response.status_code == 200, response.text
    result = response.json()
    assert set(result) == {"items", "total"}
    assert isinstance(result["items"], list)
    assert type(result["total"]) is int and result["total"] == len(result["items"])
    return result["items"]


def ordered(bookings):
    return sorted(bookings, key=lambda booking: (booking["start_at"], booking["id"]))


@pytest.mark.parametrize("candidate_index", [0, 1, 2], ids=["first", "second", "third"])
def test_each_suggested_slot_can_be_booked_independently(client, candidate_index):
    for start, end in (("09:00", "10:00"), ("15:00", "16:00"), ("19:00", "20:00")):
        create(client, request(f"占用 {start}", start, end))
    existing = create(client, request("发生普通冲突的预约", "12:00", "13:00"))
    cancel(client, create(client, request("已取消的预约", "08:00", "09:00")))
    create(client, request("其他场地占用", "08:00", "09:00", venue=OTHER_VENUE))
    create(client, request("其他日期占用", "08:00", "09:00", day=OTHER_DAY))

    payload = request("请求改期的普通预约", "12:00", "13:00")
    suggestions = conflict_suggestions(client, payload, existing)
    # 一共有五个够长的空闲窗口，返回前三个，各取最早能容纳完整时长的时段。
    assert suggestions == [
        slot("08:00", "09:00"),
        slot("10:00", "11:00"),
        slot("13:00", "14:00"),
    ]
    create(client, {**payload, **suggestions[candidate_index]})


def test_full_day_returns_an_empty_suggestion_list(client):
    existing = create(client, request("整日占用", "08:00", "22:00"))
    payload = request("当天无处改期", "09:00", "10:00")
    assert conflict_suggestions(client, payload, existing) == []


def test_accepting_a_stale_suggestion_rechecks_the_current_schedule(client):
    existing = create(client, request("已有预约", "10:00", "11:00"))
    payload = request("先询问建议的预约", "10:00", "11:00")
    candidates = conflict_suggestions(client, payload, existing)
    assert candidates == [slot("08:00", "09:00"), slot("11:00", "12:00")]
    assert items(client, venue_id=VENUE, date=DAY) == [existing]

    rival = create(
        client, {**request("先提交的另一预约", "08:00", "09:00"), **candidates[0]}
    )
    refreshed = conflict_suggestions(client, {**payload, **candidates[0]}, rival)
    assert refreshed == [slot("09:00", "10:00"), slot("11:00", "12:00")]
    assert items(client, venue_id=VENUE, date=DAY) == ordered([existing, rival])


def test_status_organizer_priority_filters_alone_and_as_five_way_intersection(client):
    seed = items(client)
    assert len(seed) == 2
    active = create(client, request("目标活动预约", "10:00", "11:00"))
    cancelled = cancel(
        client, create(client, request("同一组织已取消", "11:00", "12:00"))
    )
    other_case = create(
        client, request("组织方大小写不同", "12:00", "13:00", organizer="qa 教研组")
    )
    longer_name = create(
        client,
        request("组织方名称有后缀", "13:00", "14:00", organizer=f"{ORGANIZER}二组"),
    )
    other_venue = create(
        client, request("同组织其他场地", "10:00", "11:00", venue=OTHER_VENUE)
    )
    other_day = create(
        client, request("同组织其他日期", "10:00", "11:00", day=OTHER_DAY)
    )
    all_active = [*seed, active, other_case, longer_name, other_venue, other_day]

    assert items(client, status="active") == ordered(all_active)
    assert items(client, status="cancelled") == [cancelled]
    assert items(client, organizer=f"  {ORGANIZER} ") == ordered(
        [active, cancelled, other_venue, other_day]
    )
    assert items(client, organizer="qa 教研组") == [other_case]
    assert items(client, priority="normal") == ordered([*all_active, cancelled])
    # 组 B 可在 PR-A 合入前独立执行；高优正匹配由集成组覆盖。
    assert items(client, priority="urgent") == []

    scope = {"venue_id": VENUE, "date": DAY, "organizer": ORGANIZER}
    assert items(client, **scope, status="active", priority="normal") == [active]
    assert items(client, **scope, status="cancelled", priority="normal") == [cancelled]
    assert items(client, **scope, status="active", priority="urgent") == []
