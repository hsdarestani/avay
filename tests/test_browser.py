import os
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from playwright.sync_api import expect, sync_playwright

from avay import security
from avay.config import Settings
from avay.main import create_app
from conftest import PASSWORD


@pytest.mark.skipif(
    os.getenv("AVAY_TEST_BROWSER") != "1",
    reason="Enable real Chromium checks explicitly",
)
def test_mobile_desktop_themes_and_admin(database):
    engine, url = database
    with engine.begin() as connection:
        security.make_admin(connection, "owner", PASSWORD, "owner")
    with socket.socket() as bound:
        bound.bind(("127.0.0.1", 0))
        port = bound.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        settings = Settings(database_url=url, public_url=origin, mode="test")
        server = uvicorn.Server(
            uvicorn.Config(create_app(settings, engine), log_level="warning")
        )
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [bound]}, daemon=True
        )
        thread.start()
        try:
            for _ in range(60):
                try:
                    if httpx.get(
                        f"{origin}/readyz", timeout=1, trust_env=False
                    ).is_success:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.1)
            else:
                pytest.fail("Uvicorn did not become ready")
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    executable_path=os.getenv("AVAY_TEST_CHROMIUM") or None
                )
                for width in (390, 1440):
                    page = browser.new_page(
                        viewport={"width": width, "height": 900},
                        color_scheme="light",
                        reduced_motion="reduce",
                    )
                    problems = []
                    page.on("pageerror", lambda exc: problems.append(str(exc)))
                    assert page.goto(origin).ok
                    assert page.locator("html").get_attribute("dir") == "rtl"
                    assert page.get_by_role("heading", level=1).count() == 1
                    assert page.evaluate(
                        "document.documentElement.scrollWidth === innerWidth"
                    )
                    assert page.locator(".model-card").count() == 8
                    assert (
                        page.locator(".signal-bars i").first.evaluate(
                            "(el) => getComputedStyle(el).animationName"
                        )
                        == "none"
                    )
                    mode = page.get_by_role("button", name="تغییر پوسته")
                    mode.click()
                    assert mode.get_attribute("aria-pressed") == "true"
                    assert (
                        page.evaluate(
                            "getComputedStyle(document.documentElement).colorScheme"
                        )
                        == "dark"
                    )
                    page.reload()
                    assert mode.get_attribute("aria-pressed") == "true"
                    mode.click()
                    page.get_by_label("جست‌وجوی مدل").fill("gpt-6.2-sol")
                    page.get_by_role("button", name="جست‌وجو").click()
                    assert page.locator(".model-card").count() == 1
                    page.get_by_text("JavaScript", exact=True).click()
                    assert page.get_by_text(
                        "import OpenAI from", exact=False
                    ).is_visible()
                    if screenshot_dir := os.getenv("AVAY_TEST_SCREENSHOTS"):
                        page.goto(origin)
                        page.screenshot(
                            path=f"{screenshot_dir}/landing-{width}.png", full_page=True
                        )
                    assert page.goto(f"{origin}/admin/login").ok
                    page.get_by_label("نام کاربری").fill("owner")
                    page.get_by_label("رمز عبور").fill(PASSWORD)
                    page.get_by_role("button", name="ورود", exact=True).click()
                    expect(
                        page.get_by_role("heading", name="هدف دوره آزمایشی")
                    ).to_be_visible(timeout=6000)
                    page.get_by_role("link", name="مالی", exact=True).click()
                    expect(
                        page.get_by_role("heading", name="دفتر تغییرات اعتبار")
                    ).to_be_visible(timeout=6000)
                    assert page.evaluate(
                        "document.documentElement.scrollWidth === innerWidth"
                    )
                    assert not problems
                    page.close()
                browser.close()
        finally:
            server.should_exit = True
            thread.join(timeout=10)
