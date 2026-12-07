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
        assert os.getenv("SMART_BOOKING_DB_PATH"), (
            "外部测试服务必须配置独立 SQLite 路径。"
        )
        assert os.getenv("SMART_BOOKING_FIXED_NOW"), (
            "外部测试服务必须配置固定测试时钟。"
        )
        yield external.rstrip("/")
        return

    monkeypatch.setenv("SMART_BOOKING_DB_PATH", str(tmp_path / "smoke.sqlite3"))
    monkeypatch.setenv("SMART_BOOKING_FIXED_NOW", FIXED_NOW)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from backend.main import create_app

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        address, port = listener.getsockname()
        server = uvicorn.Server(uvicorn.Config(create_app(), log_level="error"))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = monotonic() + 10
            while not server.started and thread.is_alive() and monotonic() < deadline:
                sleep(0.02)
            assert server.started, "Uvicorn 未能启动真实本机服务。"
            yield f"http://{address}:{port}"
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            assert not thread.is_alive(), "Uvicorn 未在测试结束后退出。"


def test_booking_conflict_and_cancellation_in_chromium(base_url):
    headed = os.getenv("DEMO_HEADED") == "1"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=not headed, slow_mo=600 if headed else 0
        )
        try:
            page = browser.new_page()
            console_errors = []
            page_errors = []

            def collect_console(message):
                if message.type == "error":
                    console_errors.append((message.location.get("url"), message.text))

            page.on("console", collect_console)
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.goto(base_url)
            venues = page.locator(".venue-card")
            expect(venues).to_have_count(4)
            expect(venues).to_have_text(
                [
                    "行政楼301会议室20 人",
                    "AI实训室A40 人",
                    "学术报告厅120 人",
                    "创新研讨室12 人",
                ]
            )
            page.get_by_role("button", name="创新研讨室 12 人").click()
            expect(page.locator("#selected-venue")).to_have_text("创新研讨室")

            title = "演示预约 · 学科交流"
            organizer = "演示教学组"
            booking_url = f"{base_url}/api/bookings"

            def submit(title):
                page.get_by_role("button", name="新建预约").click()
                page.get_by_label("预约标题").fill(title)
                page.get_by_label("组织方", exact=True).last.fill(organizer)
                page.get_by_label("开始时间").fill("11:00")
                page.get_by_label("结束时间").fill("12:00")
                with page.expect_response(
                    lambda response: (
                        response.url == booking_url
                        and response.request.method == "POST"
                    )
                ) as response:
                    page.get_by_role("button", name="提交预约").click()
                return response.value

            created = submit(title)
            assert created.status == 201
            booking = created.json()
            expect(page.locator("#day-track")).to_contain_text(title)
            my_row = page.locator("#my-bookings-rows tr").filter(has_text=title)
            expect(my_row).to_contain_text("有效")

            conflict = submit("演示冲突预约")
            assert conflict.status == 409
            assert conflict.json()["error"]["code"] == "TIME_CONFLICT"
            expect(page.locator("#booking-error")).to_contain_text("TIME_CONFLICT")
            expect(page.locator("#booking-error")).to_contain_text(title)
            page.get_by_role("button", name="关闭新建预约").click()

            my_row.get_by_role("button", name=f"取消{title}").click()
            expect(page.get_by_role("dialog", name="确认取消预约")).to_be_visible()
            expect(my_row).to_contain_text("有效")
            page.get_by_role("button", name="确认取消", exact=True).click()
            expect(my_row).to_contain_text("已取消")
            expect(page.locator("#day-track")).not_to_contain_text(title)

            take_slot = page.request.post(
                booking_url,
                data={
                    **{
                        field: booking[field]
                        for field in (
                            "venue_id",
                            "organizer",
                            "attendees",
                            "start_at",
                            "end_at",
                        )
                    },
                    "title": "验证释放后可重订",
                },
            )
            assert take_slot.status == 201, take_slot.text()
            assert (
                page.request.post(
                    f"{booking_url}/{take_slot.json()['id']}/cancel"
                ).status
                == 200
            )

            # Chromium logs failed resources independently of application console calls.
            # Allow only the single transport log for the verified TIME_CONFLICT response.
            expected_transport_log = (
                booking_url,
                "Failed to load resource: the server responded with a status of 409",
            )
            assert (
                sum(
                    url == expected_transport_log[0]
                    and text.startswith(expected_transport_log[1])
                    for url, text in console_errors
                )
                <= 1
            )
            unexpected = [
                (url, text)
                for url, text in console_errors
                if url != expected_transport_log[0]
                or not text.startswith(expected_transport_log[1])
            ]
            assert not unexpected, unexpected
            assert not page_errors, page_errors
        finally:
            browser.close()


def test_canary_preemption_audit_and_stop_in_chromium(base_url):
    headed = os.getenv("DEMO_HEADED") == "1"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=not headed, slow_mo=600 if headed else 0
        )
        try:
            page = browser.new_page()
            script_errors = []
            page.on("pageerror", lambda error: script_errors.append(str(error)))
            flags_url = f"{base_url}/api/feature-flags"
            booking_url = f"{base_url}/api/bookings"
            assert page.request.post(
                flags_url, data={"ENABLE_URGENT_PREEMPT": "off"}
            ).ok
            page.goto(base_url)
            hall = page.get_by_role("button", name="学术报告厅 120 人")
            expect(hall).to_be_visible()
            day = page.get_by_label("排期日期").input_value()
            normal = {
                "venue_id": 3,
                "title": "待抢占排课",
                "organizer": "演示抢占教学组",
                "attendees": 10,
                "start_at": f"{day}T11:00+08:00",
                "end_at": f"{day}T12:00+08:00",
            }
            original = page.request.post(booking_url, data=normal)
            assert original.status == 201, original.text()
            hall.click()
            mode = page.get_by_label("高优抢占发布范围")
            role = page.get_by_label("模拟操作角色")
            choice = page.get_by_label("高优预约", exact=True)
            editor = page.get_by_role("dialog", name="新建预约")
            open_editor = page.get_by_role("button", name="新建预约")
            expect(mode).to_be_enabled()
            mode.select_option("canary")
            expect(page.locator("#urgent-status")).to_have_text("模拟灰度已保存。")
            open_editor.click()
            expect(choice).to_be_hidden()
            page.get_by_role("button", name="关闭新建预约").click()
            role.select_option(label="教务处管理员")
            open_editor.click()
            expect(choice).to_be_visible()
            choice.check()
            editor.get_by_label("预约标题").fill("高优教学调度")
            editor.get_by_label("组织方").fill(normal["organizer"])
            editor.get_by_label("开始时间").fill("11:00")
            editor.get_by_label("结束时间").fill("12:00")
            editor.get_by_role("button", name="提交预约").click()
            feedback = page.locator("#booking-error")
            expect(feedback).to_contain_text("PREEMPT_CONFIRM_REQUIRED")
            expect(feedback).to_contain_text(normal["title"])
            reason = editor.get_by_label("抢占原因")
            expect(reason).to_be_visible()
            expect(reason).to_have_attribute("required", "")
            reason.fill("临时调整公开课")
            editor.get_by_role("button", name="确认抢占").click()
            expect(editor).to_be_hidden()
            history = page.locator("#my-bookings-rows tr").filter(
                has_text=normal["title"]
            )
            expect(history).to_have_class("history")
            expect(history).to_contain_text("已被抢占")
            expect(history).to_contain_text("临时调整公开课")
            expect(page.locator("#day-track")).to_contain_text("高优教学调度")
            expect(page.locator("#day-track")).not_to_contain_text(normal["title"])

            mode.select_option("off")
            expect(mode).to_be_enabled()
            open_editor.click()
            expect(choice).to_be_hidden()
            denied = page.request.post(
                booking_url,
                data={
                    **normal,
                    "title": "关闭后的高优请求",
                    "priority": "urgent",
                    "role": "教务处管理员",
                    "start_at": f"{day}T12:00+08:00",
                    "end_at": f"{day}T13:00+08:00",
                },
            )
            assert denied.status == 403
            assert denied.json()["error"]["code"] == "FEATURE_DISABLED"
            page.get_by_role("button", name="关闭新建预约").click()
            expect(history).to_contain_text("临时调整公开课")
            assert not script_errors, script_errors
        finally:
            browser.close()
