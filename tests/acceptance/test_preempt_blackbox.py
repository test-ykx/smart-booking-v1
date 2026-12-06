"""组 A：仅通过公开 API 验收高优抢占、模拟灰度和并发仲裁。"""

import sys
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

DAY = "2030-01-15"
VENUE = 3
BOOKINGS = "/api/bookings"
FLAGS = "/api/feature-flags"
FLAG = "ENABLE_URGENT_PREEMPT"
CONFLICT_FIELDS = ("id", "venue_id", "title", "start_at", "end_at", "priority")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SMART_BOOKING_DB_PATH", str(tmp_path / "preempt.sqlite3"))
    monkeypatch.setenv("SMART_BOOKING_FIXED_NOW", f"{DAY}T09:00+08:00")
    # CI 单独运行各文件。每例重新装载公开 ASGI 入口及其包，模拟独立启动。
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


def booking(title, start, end, **options):
    return {
        "venue_id": VENUE,
        "title": title,
        "organizer": "验收教学组",
        "attendees": 8,
        "start_at": f"{DAY}T{start}+08:00",
        "end_at": f"{DAY}T{end}+08:00",
        **options,
    }


def assert_error(response, status, code):
    assert response.status_code == status, response.text
    payload = response.json()
    assert set(payload) == {"error"}
    error = payload["error"]
    assert set(error) == {"code", "message", "details"}
    assert error["code"] == code
    assert isinstance(error["message"], str) and error["message"].strip()
    assert isinstance(error["details"], dict)
    return error["details"]


def create(http, payload):
    response = http.post(BOOKINGS, json=payload)
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["status"] == "active"
    assert result["priority"] == payload.get("priority", "normal")
    for field in ("venue_id", "title", "organizer", "attendees", "start_at", "end_at"):
        assert result[field] == payload[field]
    assert result["preempted_by"] is None and result["preempt_reason"] is None
    return result


def records(http):
    response = http.get(BOOKINGS, params={"venue_id": VENUE, "date": DAY})
    assert response.status_code == 200, response.text
    result = response.json()
    assert set(result) == {"items", "total"}
    assert result["total"] == len(result["items"])
    by_id = {item["id"]: item for item in result["items"]}
    assert len(by_id) == result["total"]
    return by_id


def assert_mode(http, mode):
    response = http.get(FLAGS)
    assert response.status_code == 200, response.text
    assert response.json() == {FLAG: mode}


def set_mode(http, mode):
    response = http.post(FLAGS, json={FLAG: mode})
    assert response.status_code == 200, response.text
    assert response.json() == {FLAG: mode}


def summary(item):
    return {field: item[field] for field in CONFLICT_FIELDS}


def test_default_off_canary_allowlist_and_immediate_switch_off(client):
    request = booking("高优演示", "09:00", "10:00", priority="urgent")
    admin = {**request, "role": "教务处管理员"}
    assert_mode(client, "off")
    assert_error(client.post(BOOKINGS, json=admin), 403, "FEATURE_DISABLED")
    assert records(client) == {}

    set_mode(client, "canary")
    assert_mode(client, "canary")
    assert_error(
        client.post(BOOKINGS, json={**request, "role": "普通教师"}),
        403,
        "FEATURE_DISABLED",
    )
    assert_error(client.post(BOOKINGS, json=request), 403, "FEATURE_DISABLED")
    admitted = create(client, admin)

    set_mode(client, "off")
    free_slot = booking(
        "切回关闭后提交", "11:00", "12:00", priority="urgent", role="教务处管理员"
    )
    assert_error(client.post(BOOKINGS, json=free_slot), 403, "FEATURE_DISABLED")
    assert_mode(client, "off")
    assert records(client) == {admitted["id"]: admitted}
    create(client, booking("普通预约照常受理", "11:00", "12:00"))


def test_adjacent_urgent_does_not_preempt_normal(client):
    regular = create(client, booking("先行普通预约", "09:00", "10:00"))
    set_mode(client, "all")
    urgent = create(
        client, booking("紧接的高优预约", "10:00", "11:00", priority="urgent")
    )
    assert records(client) == {regular["id"]: regular, urgent["id"]: urgent}


@pytest.mark.parametrize(
    "confirmation", [{}, {"confirm_preempt": False}], ids=["omitted", "false"]
)
def test_unconfirmed_preemption_lists_conflicts_without_mutating(client, confirmation):
    later = create(client, booking("较晚的普通预约", "11:00", "12:00"))
    earlier = create(client, booking("较早的普通预约", "09:00", "10:00"))
    set_mode(client, "all")
    request = booking(
        "未确认的抢占", "09:30", "11:30", priority="urgent", **confirmation
    )
    details = assert_error(
        client.post(BOOKINGS, json=request), 409, "PREEMPT_CONFIRM_REQUIRED"
    )
    assert details["conflicts"] == [summary(earlier), summary(later)]
    assert records(client) == {earlier["id"]: earlier, later["id"]: later}


@pytest.mark.parametrize(
    "reason",
    [{}, {"preempt_reason": ""}, {"preempt_reason": "   "}],
    ids=["omitted", "empty", "spaces"],
)
def test_confirmed_preemption_requires_nonblank_reason(client, reason):
    regular = create(client, booking("原普通预约", "09:00", "10:00"))
    set_mode(client, "all")
    request = booking(
        "原因无效的抢占",
        "09:00",
        "10:00",
        priority="urgent",
        confirm_preempt=True,
        **reason,
    )
    assert_error(client.post(BOOKINGS, json=request), 422, "PREEMPT_REASON_REQUIRED")
    assert records(client) == {regular["id"]: regular}


def test_one_urgent_preempts_both_normal_bookings_and_records_audit(client):
    first = create(client, booking("早场普通预约", "09:00", "10:00"))
    second = create(client, booking("晚场普通预约", "11:00", "12:00"))
    adjacent = create(client, booking("边界外预约", "12:00", "13:00"))
    set_mode(client, "all")
    urgent = create(
        client,
        booking(
            "覆盖两场的高优预约",
            "09:00",
            "12:00",
            priority="urgent",
            confirm_preempt=True,
            preempt_reason="  临时教学协调  ",
        ),
    )
    after = records(client)
    assert after == {
        urgent["id"]: urgent,
        adjacent["id"]: adjacent,
        **{
            item["id"]: {
                **item,
                "status": "preempted",
                "preempted_by": urgent["id"],
                "preempt_reason": "临时教学协调",
            }
            for item in (first, second)
        },
    }


def test_urgent_conflict_has_precedence_over_normal_preemption(client):
    regular = create(client, booking("邻续的普通预约", "10:00", "11:00"))
    set_mode(client, "all")
    existing = create(
        client, booking("已存在的高优预约", "09:00", "10:00", priority="urgent")
    )
    attempt = booking(
        "同时碰撞两种优先级",
        "09:30",
        "10:30",
        priority="urgent",
        confirm_preempt=True,
        preempt_reason="紧急调度",
    )
    details = assert_error(client.post(BOOKINGS, json=attempt), 409, "URGENT_CONFLICT")
    assert details["conflicts"] == [summary(existing)]
    assert records(client) == {regular["id"]: regular, existing["id"]: existing}


def test_cancelling_urgent_releases_slot_and_keeps_preempted_history(client):
    regular = create(client, booking("原普通预约", "09:00", "10:00"))
    set_mode(client, "all")
    urgent = create(
        client,
        booking(
            "先抢占后取消的高优预约",
            "09:00",
            "10:00",
            priority="urgent",
            confirm_preempt=True,
            preempt_reason="临时排课",
        ),
    )
    history = {
        **regular,
        "status": "preempted",
        "preempted_by": urgent["id"],
        "preempt_reason": "临时排课",
    }
    assert records(client)[regular["id"]] == history
    set_mode(client, "off")
    assert records(client) == {regular["id"]: history, urgent["id"]: urgent}
    response = client.post(f"{BOOKINGS}/{urgent['id']}/cancel")
    assert response.status_code == 200, response.text
    cancelled = {**urgent, "status": "cancelled"}
    assert response.json() == cancelled
    assert records(client) == {regular["id"]: history, urgent["id"]: cancelled}
    replacement = create(client, booking("释放后重新预约", "09:00", "10:00"))
    assert records(client) == {
        regular["id"]: history,
        urgent["id"]: cancelled,
        replacement["id"]: replacement,
    }
    assert_error(
        client.post(f"{BOOKINGS}/{regular['id']}/cancel"), 409, "BOOKING_PREEMPTED"
    )
    assert records(client)[regular["id"]] == history


def test_concurrent_urgent_preemption_has_exactly_one_winner(client):
    original = create(client, booking("共同冲突的普通预约", "09:00", "10:00"))
    set_mode(client, "all")
    barrier = Barrier(2, timeout=10)

    def attempt(index):
        request = booking(
            f"并发高优 {index}",
            "09:00",
            "10:00",
            priority="urgent",
            confirm_preempt=True,
            preempt_reason=f"独立调度原因 {index}",
        )
        barrier.wait()
        return request, client.post(BOOKINGS, json=request)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(
            pool.map(attempt, (1, 2)), key=lambda pair: pair[1].status_code
        )
    (winner_request, created), (_, rejected) = results
    assert created.status_code == 201, created.text
    winner = created.json()
    assert winner["title"] == winner_request["title"] and winner["priority"] == "urgent"
    assert winner["status"] == "active"
    details = assert_error(rejected, 409, "URGENT_CONFLICT")
    assert details["conflicts"] == [summary(winner)]
    assert records(client) == {
        winner["id"]: winner,
        original["id"]: {
            **original,
            "status": "preempted",
            "preempted_by": winner["id"],
            "preempt_reason": winner_request["preempt_reason"],
        },
    }
