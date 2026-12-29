"""P1 MP 插件版：手动搜索用例、插件骨架加载、core 打包冒烟。"""
import importlib.util
import json
import subprocess
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.app.manual_search import ManualSearchService  # noqa: E402
from core.ports.channel import ChannelSearchRequest, ResourceItem  # noqa: E402


class FakeChannel:
    def __init__(self, name, items=None, error=None, enabled=True):
        self.name = name
        self.label = name
        self._items = items or []
        self._error = error
        self._enabled = enabled

    def enabled(self):
        return self._enabled

    def search(self, request):
        if self._error:
            raise RuntimeError(self._error)
        return self._items

    def unlock(self, ref, request, declared_points=0):
        return ResourceItem(source=self.name, title="解锁后", provider="115",
                            share_url="https://115.com/s/abc", unlocked=True)


class FakeDownloader:
    name = "gopeed"

    def submit_share(self, share_url, name, download_path=None):
        return "task-1"

    def list_tasks(self):
        return []


class FakeDrive:
    name = "115"

    def save_share(self, share_url, password, target_path):
        return {"ok": True, "already": False, "target_path": target_path}


def _service(channels):
    return ManualSearchService(channels, FakeDownloader(), FakeDrive())


def test_aggregate_search_isolates_channel_failure():
    svc = _service({
        "gying": FakeChannel("gying", [ResourceItem(
            source="gying", title="凡人修仙传", provider="夸克",
            share_url="https://pan.quark.cn/s/x", unlocked=True)]),
        "re0": FakeChannel("re0", error="Re0 登录已失效"),
        "hdhaven": FakeChannel("hdhaven", enabled=False),
    })
    result = svc.search(ChannelSearchRequest(media_type="tv", tmdb_id=1, title="凡人修仙传"))
    assert result["channels"]["gying"]["ok"] is True
    assert result["channels"]["re0"] == {"ok": False, "error": "Re0 登录已失效"}
    assert result["channels"]["hdhaven"]["error"] == "渠道已停用"
    assert len(result["items"]) == 1 and result["items"][0]["provider"] == "夸克"


def test_transfer_dispatches_by_provider_and_unlocks():
    svc = _service({"dian115": FakeChannel("dian115")})
    req = ChannelSearchRequest(media_type="tv", tmdb_id=1)
    locked = ResourceItem(source="dian115", title="x", ref="1:2", points=5)
    result = svc.transfer(locked, req)
    assert result["provider"] == "115" and result["target"] == "/Alist/影视/MP/转存"
    quark = ResourceItem(source="gying", title="y", provider="夸克",
                         share_url="https://pan.quark.cn/s/x", unlocked=True)
    result = svc.transfer(quark, req)
    assert result["task_id"] == "task-1" and result["target"] == "/app/Downloads/mp-incoming"


def _load_plugin():
    """以 stub app.sdk 加载插件骨架，验证契约面完整。"""
    sdk = types.ModuleType("app.sdk.plugin")

    class StubBase:
        def __init__(self):
            self._data = {}

        def save_data(self, key, value, plugin_id=None):
            self._data[key] = value

        def get_data(self, key=None, plugin_id=None):
            return self._data.get(key)

        def update_config(self, config, plugin_id=None):
            return True

        def post_message(self, **kwargs):
            pass

    sdk._PluginBase = StubBase
    for name in ("app", "app.sdk"):
        sys.modules.setdefault(name, types.ModuleType(name))
    sys.modules["app.sdk.plugin"] = sdk
    plugin_dir = ROOT / "mp-plugin" / "plugins.v3" / "horizon"
    sys.path.insert(0, str(plugin_dir))
    try:
        spec = importlib.util.spec_from_file_location(
            "horizon_plugin", plugin_dir / "__init__.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(plugin_dir))


def test_plugin_skeleton_contract():
    module = _load_plugin()
    plugin = module.Horizon()
    plugin.init_plugin({"enabled": True, "pan115_cookie": "secret-cookie"})
    assert plugin.get_state() is True
    form, defaults = plugin.get_form()
    assert form and defaults["target_115"] == "/Alist/影视/MP/转存"
    apis = {a["path"] for a in plugin.get_api()}
    assert apis == {"/search", "/transfer", "/status"}
    status = plugin.api_status()
    assert status["config"]["pan115_cookie"] == ""
    assert status["config"]["pan115_cookie_configured"] is True
    assert "secret-cookie" not in json.dumps(status)
    assert plugin.get_page() == []  # Vue 模式 Page.vue 承载外壳，get_page 返回空
    assert plugin.get_render_mode() == ("vue", "dist/assets")
    form_text = json.dumps(form, ensure_ascii=False)
    assert "search_once" not in form_text and "立即搜索" not in form_text


def test_package_manifest_and_build_script():
    manifest = json.loads((ROOT / "mp-plugin" / "package.v3.json").read_text("utf-8"))
    info = manifest["Horizon"]
    assert info["version"] == "0.3.4" and info["system_version"].startswith(">=3.3.5")
    assert (ROOT / "mp-plugin" / "plugins.v3" / "horizon" / "icon.png").exists()
    subprocess.run([sys.executable, str(ROOT / "mp-plugin" / "scripts" / "build_mp_plugin.py")],
                   check=True, capture_output=True)
    packaged = ROOT / "mp-plugin" / "plugins.v3" / "horizon" / "horizon_core"
    assert (packaged / "app" / "manual_search.py").exists()
    # 打包产物可独立 import（模拟 MP 进程内只有插件目录）
    code = ("import sys; sys.path.insert(0, %r); "
            "from horizon_core.app.manual_search import ManualSearchService; "
            "from horizon_core.infra.channels.adapter import build_channels; "
            "print('ok')") % str(ROOT / "mp-plugin" / "plugins.v3" / "horizon")
    out = subprocess.run([sys.executable, "-c", code], check=True,
                         capture_output=True, text=True)
    assert out.stdout.strip() == "ok"
