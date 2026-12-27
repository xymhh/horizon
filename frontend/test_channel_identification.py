"""Browser checks for examples 36–38 and 49, against the real Vite production bundle.

From frontend, run npm ci && npm run build, then in the backend test environment
run python -m playwright install chromium --only-shell and python -m pytest -q test_channel_identification.py.
All requests are served by Playwright, including the static assets.
"""
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect, sync_playwright


DIST = Path(__file__).parent / "dist"
JOB = "/api/channel-identification"
ACTION = "/api/channel-actions"
REF = {"channel_id": "a", "message_id": 1}
MESSAGE = {**REF, "title": "示例剧 EP08", "text": "原始正文 第二季", "link": "https://example.invalid/share",
           "match_status": "needs_confirmation", "match_reason": "年份冲突",
           "match_candidates": [{"title": "示例剧", "tmdb_id": 101, "year": "2024", "media_type": "tv"}]}
RUNNING = {"job_id": "j1", "total": 100, "completed": 38, "queued": 1, "running": 1,
           "matched": 25, "needs_confirmation": 10, "failed": 3, "ai_waiting": 2, "status": "running",
           "stage": "tmdb", "last_error": "TMDB 查询超时"}
DONE = {**RUNNING, "completed": 100, "matched": 87, "running": 0, "queued": 0, "status": "completed"}


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        instance = playwright.chromium.launch()
        yield instance
        instance.close()


class Channels:
    def __init__(self, page):
        self.page = page
        self.report = {"status": "idle", "total": 0, "completed": 0}
        self.post_report = DONE
        self.error = None
        self.posts = []
        self.messages = [MESSAGE]
        self.aborted = []
        self.reads = 0
        page.route("**/*", self.respond)

    def respond(self, route):
        request = route.request
        url = urlsplit(request.url)
        if url.hostname != "horizon.invalid":
            return route.abort()
        path = url.path
        if not path.startswith("/api/"):
            asset = DIST / (path.lstrip("/") or "index.html")
            if asset.is_file() and DIST.resolve() in asset.resolve().parents:
                return route.fulfill(path=asset)
            return route.fulfill(status=404)
        if request.method == "POST":
            self.posts.append((path, request.post_data_json))
        if self.error == (request.method, path):
            self.aborted.append(self.error)
            return route.abort("internetdisconnected")
        if path == JOB:
            self.reads += request.method == "GET"
            if request.method == "POST":
                if not request.post_data_json.get("retry_failed"):
                    self.messages = []
                self.report = self.post_report
            return route.fulfill(json=self.report)
        if path == ACTION:
            self.messages = []
            return route.fulfill(json={"ok": True, "action": "rematch"})
        if path == "/api/channel-messages":
            query = parse_qs(url.query)
            items = self.messages if query.get("tab") == ["unmatched"] else []
            return route.fulfill(json={"items": items, "total": len(items), "pages": len(items), "page": 1,
                                       "counts": {"unmatched": len(self.messages), "matched": 1-len(self.messages)}})
        return route.fulfill(json={"/api/session": {"authenticated": True},
                                   "/api/channels": {"a": {"title": "样本频道"}}}.get(path, {}))

    def open(self):
        self.page.goto("https://horizon.invalid/#/channels/unmatched")
        expect(self.page.get_by_text(MESSAGE["title"], exact=True)).to_be_visible()

    def button(self, label):
        button = self.page.get_by_role("button", name=re.compile(label)).first
        expect(button).to_be_visible(timeout=1200)
        return button

    def details(self):
        self.page.get_by_text(MESSAGE["title"], exact=True).click()
        detail = self.page.get_by_label("频道消息详情")
        expect(detail).to_contain_text("年份冲突")
        return detail

    def visible(self, pattern, timeout=1200):
        expect(self.page.locator("body")).to_contain_text(re.compile(pattern), timeout=timeout)


@pytest.fixture
def ui(browser):
    page = browser.new_page()
    yield Channels(page)
    page.close()


def test_36_progress_refresh(ui):
    ui.report = RUNNING
    ui.open()
    for _ in range(2):
        ui.visible(r"38\s*/\s*100")
        for pattern in [r"(?:成功|已匹配)\D{0,4}25", r"待确认\D{0,4}10", r"失败\D{0,4}3", r"AI 等待\D{0,4}2", "TMDB 查询超时", "运行中|识别中|进行中"]:
            ui.visible(pattern)
        if _ == 0:
            ui.page.reload()
    assert ui.reads >= 2


@pytest.mark.parametrize("outcome", ["completed", "failed"])
def test_37_completion_and_retry(ui, outcome):
    ui.post_report = {**DONE, "job_id": "retry", "completed": 3, "total": 3, "matched": 3,
                      "failed": 0, "needs_confirmation": 0, "last_error": ""}
    ui.report = DONE if outcome == "completed" else {**RUNNING, "status": "failed", "queued": 0, "running": 0}
    ui.open()
    if outcome == "completed":
        ui.visible("识别已完成（部分失败）")
        for pattern in [r"(?:成功|已匹配)\D{0,4}87", r"待确认\D{0,4}10", r"失败\D{0,4}3"]:
            ui.visible(pattern)
    else:
        ui.visible("TMDB 查询超时")
        assert "已完成" not in ui.page.locator("body").inner_text()
    ui.button("^重试失败项$").click()
    ui.visible(r"识别已完成\s*·\s*3\s*/\s*3.*失败\s*0")
    expect(ui.page.get_by_role("button", name="重试失败项")).to_have_count(0)
    assert ui.posts == [(JOB, {"retry_failed": True})]


@pytest.mark.parametrize("width", [390, 1280])
def test_channel_tabs_fit_and_message_detail_opens_in_view(ui, width):
    ui.page.set_viewport_size({"width": width, "height": 844})
    ui.open()
    tabs = ui.page.get_by_role("tab")
    expect(tabs).to_have_count(4)
    boxes = [tabs.nth(index).bounding_box() for index in range(4)]
    assert all(box is not None for box in boxes)
    assert abs(boxes[0]["y"] - boxes[1]["y"]) < 3
    if width <= 520:
        assert boxes[2]["y"] > boxes[0]["y"]
    else:
        assert abs(boxes[2]["y"] - boxes[0]["y"]) < 3
    for index in range(4):
        expect(tabs.nth(index)).to_be_visible()
    detail = ui.details()
    box = detail.bounding_box()
    assert box is not None and box["y"] <= 0 and box["height"] >= 844
    expect(detail.get_by_role("button", name="返回频道")).to_be_visible()


@pytest.mark.parametrize("single", [True, False])
def test_38_trigger_scope(ui, single):
    ui.open()
    if single:
        dialog = ui.details()
        expect(dialog).to_contain_text(MESSAGE["text"], timeout=1200)
        expect(dialog.get_by_role("link")).to_have_attribute("href", MESSAGE["link"])
        ui.button("重新识别|识别此条|识别本条").click()
    else:
        ui.button("识别未匹配").click()
    ui.visible("暂无未匹配消息")
    assert ui.posts == [(JOB, REF if single else {})]
    expect(ui.page.get_by_role("tab", name=re.compile("待识别|未匹配"))).to_contain_text("0")


@pytest.mark.parametrize("failure", ["start", "refresh", "confirm"])
def test_49_network_retry(ui, failure):
    if failure == "refresh":
        ui.report = RUNNING
    ui.open()
    if failure == "refresh":
        ui.visible(r"38\s*/\s*100")
        ui.error = ("GET", JOB)
    elif failure == "start":
        ui.error = ("POST", JOB)
        ui.button("识别未匹配").click()
    else:
        dialog = ui.details()
        ui.error = ("POST", ACTION)
        dialog.get_by_role("button", name=re.compile("示例剧.*2024")).click()
    ui.visible("网络|请求失败|连接失败|无法.*识别|读取失败|刷新失败|确认失败", timeout=7000 if failure == "refresh" else 1500)
    assert ui.error in ui.aborted
    body = ui.page.locator("body").inner_text()
    assert MESSAGE["title"] in body and "匹配已更新" not in body and "识别完成" not in body
    ui.error = None
    if failure == "confirm":
        expect(dialog).to_be_visible()
        dialog.get_by_role("button", name=re.compile("示例剧.*2024")).click()
        ui.visible("暂无未匹配消息")
        assert len(ui.posts) == 2 and ui.posts[0] == ui.posts[1]
        assert ui.posts[0][0] == ACTION and ui.posts[0][1]["tmdb_id"] == 101
    elif failure == "refresh":
        ui.visible(r"38\s*/\s*100")
        ui.report = DONE
        ui.button("重试|刷新进度").click()
        ui.visible(r"100\s*/\s*100")
        assert not ui.posts
    else:
        ui.button("重试|识别未匹配").click()
        ui.visible("识别完成|已完成")
        assert ui.posts == [(JOB, {}), (JOB, {})]


def test_ai_cooldown_refreshes_without_resubmitting(ui):
    ui.report = {**RUNNING, 'status': 'waiting', 'ai_waiting': 62, 'failed': 0, 'last_error': '',
                 'ai_usage': {'batch_size': 5, 'requests': 29, 'pending_titles': 12, 'remaining': 271,
                              'paused_reason': 'HTTP 429 限流暂停', 'retry_seconds': 58}}
    ui.open()
    for pattern in ['识别等待中', 'AI 等待 62', '失败 0', '每批目标 5', '待处理标题 12', '29 / 300', '等待重试', '429', '58 秒']:
        ui.visible(pattern)
    ui.report = {**DONE, 'ai_waiting': 0}
    ui.visible('100 / 100', timeout=4000)
    assert not ui.posts


@pytest.mark.parametrize('width', [390, 1280])
def test_ai_settings_validation_and_save(ui, width):
    page = ui.page
    page.set_viewport_size({'width': width, 'height': 850})
    writes = []

    def settings(route):
        if route.request.method == 'PUT':
            writes.append(route.request.post_data_json)
        route.fulfill(json={**(writes[-1] if writes else {}), 'ai_api_key_configured': True, 'ai_api_key': ''})

    page.route('**/api/settings', settings)
    page.goto('https://horizon.invalid/#/settings')
    page.get_by_label('搜索设置').fill('批量')
    initial = page.get_by_label(re.compile('初始批量'))
    expect(initial).to_have_value('10')
    expect(page.get_by_label(re.compile('读取超时'))).to_have_value('180')
    expect(page.get_by_label(re.compile('AI API Key'))).to_have_value('')
    save = page.get_by_role('button', name='保存设置', exact=True)
    initial.fill('51')
    expect(save).to_be_disabled()
    initial.fill('15')
    page.get_by_label(re.compile('最小批量')).fill('20')
    expect(page.get_by_role('alert')).to_contain_text('最小值')
    expect(save).to_be_disabled()
    initial.fill('25')
    expect(save).to_be_enabled()
    with page.expect_response('**/api/settings'):
        save.click()
    assert len(writes) == 1 and writes[0]['ai_batch_initial_size'] == 25 and not writes[0]['ai_api_key']
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
