import os
import socket
from pathlib import Path
from threading import Thread
from time import monotonic, sleep
from urllib.parse import urlsplit

import pytest
import uvicorn
from playwright.sync_api import expect, sync_playwright

FIXED_NOW = "2030-01-15T09:00+08:00"


@pytest.fixture
def base_url(tmp_path, monkeypatch):
    external = os.getenv("SMART_BOOKING_BASE_URL")
    if external:
        parsed = urlsplit(external)
        assert parsed.scheme == "http" and parsed.hostname == "127.0.0.1"
        assert os.getenv("SMART_BOOKING_DB_PATH") and os.getenv(
            "SMART_BOOKING_FIXED_NOW"
        )
        yield external.rstrip("/")
        return

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from backend.main import create_app
    from backend.timeutil import fixed_clock

    app = create_app(tmp_path / "suggestions-e2e.sqlite3", fixed_clock(FIXED_NOW))
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        address, port = listener.getsockname()
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = monotonic() + 10
            while not server.started and thread.is_alive() and monotonic() < deadline:
                sleep(0.02)
            assert server.started, "Uvicorn 未能启动。"
            yield f"http://{address}:{port}"
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            assert not thread.is_alive(), "Uvicorn 未能退出。"


def test_adopt_conflict_suggestion_and_filter_booking_list(base_url):
    fixed_day = os.getenv("SMART_BOOKING_FIXED_NOW", FIXED_NOW)[:10]
    url = f"{base_url}/api/bookings"
    organizer = "改期验收教研组"
    title = "采纳改期验收"
    collision = {
        "venue_id": 4,
        "title": "改期验收占用",
        "organizer": organizer,
        "attendees": 8,
        "start_at": f"{fixed_day}T10:00+08:00",
        "end_at": f"{fixed_day}T11:00+08:00",
    }
    history = {
        **collision,
        "title": "改期验收历史",
        "start_at": f"{fixed_day}T15:00+08:00",
        "end_at": f"{fixed_day}T16:00+08:00",
    }

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page()
            page_errors = []
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            for record in (collision, history):
                created = page.request.post(url, data=record)
                assert created.status == 201, created.text()
            assert (
                page.request.post(f"{url}/{created.json()['id']}/cancel").status == 200
            )

            page.goto(base_url)
            page.get_by_role("button", name="创新研讨室 12 人").click()
            page.get_by_role("button", name="新建预约").click()
            dialog = page.get_by_role("dialog", name="新建预约")
            dialog.get_by_label("预约标题").fill(title)
            dialog.get_by_label("组织方").fill(organizer)
            dialog.get_by_label("预约日期").fill(fixed_day)
            dialog.get_by_label("开始时间").fill("10:00")
            dialog.get_by_label("结束时间").fill("11:00")

            def is_booking_post(response):
                return response.url == url and response.request.method == "POST"

            with page.expect_response(is_booking_post) as failure:
                dialog.get_by_role("button", name="提交预约").click()
            assert failure.value.status == 409
            error = failure.value.json()["error"]
            assert error["code"] == "TIME_CONFLICT"
            expected_slot = error["details"]["suggestions"][0]
            choice = dialog.get_by_role("button", name="采纳 08:00–09:00")
            expect(choice).to_be_visible()
            with page.expect_response(is_booking_post) as retried:
                choice.click()
            assert retried.value.status == 201
            assert retried.value.request.post_data_json == {
                **collision,
                **expected_slot,
                "title": title,
            }
            expect(dialog).not_to_be_visible()
            expect(page.locator("#day-track")).to_contain_text(title)

            rows = page.locator("#my-bookings-rows")
            filters = page.get_by_role("form", name="预约筛选")
            status = filters.get_by_label("状态")
            priority = filters.get_by_label("优先级")
            expect(rows).to_contain_text(title)
            expect(rows).to_contain_text(history["title"])
            status.select_option("active")
            expect(rows).to_contain_text(title)
            expect(rows).not_to_contain_text(history["title"])
            priority.select_option("urgent")
            expect(rows).to_contain_text("没有匹配的预约")
            priority.select_option("normal")
            expect(rows).to_contain_text(title)
            status.select_option("cancelled")
            expect(rows).to_contain_text(history["title"])
            expect(rows).not_to_contain_text(title)
            assert not page_errors, page_errors
        finally:
            browser.close()
