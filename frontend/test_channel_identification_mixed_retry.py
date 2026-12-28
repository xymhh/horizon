"""Browser regression for retry controls on completed jobs with failed items."""
from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

try:
    from frontend.test_channel_identification import Channels, JOB, browser
except ModuleNotFoundError:
    from test_channel_identification import Channels, JOB, browser


@pytest.fixture
def ui(browser):
    page = browser.new_page()
    instance = Channels(page)
    yield instance
    page.close()


def test_completed_mixed_result_exposes_retry_failed_items(ui):
    ui.report = {
        "job_id": "mixed-1", "total": 5, "completed": 5, "queued": 0, "running": 0,
        "matched": 4, "needs_confirmation": 0, "failed": 1, "status": "completed",
        "stage": "complete", "last_error": "TMDB 查询超时",
    }
    # A retry can still leave the same single failed item. The UI should use
    # the job payload returned by the API rather than stale or fabricated counts.
    ui.post_report = dict(ui.report)
    ui.open()
    ui.visible(r"失败\D{0,4}1")
    retry = ui.button("重试失败项")
    retry.click()
    expect(ui.page.locator("body")).to_contain_text(re.compile("本轮识别完成，1 条失败"))
    assert ui.posts == [(JOB, {"retry_failed": True})]
