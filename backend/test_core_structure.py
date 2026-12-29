"""P0.5 架构守卫：分层依赖只能向内（见 docs/ARCHITECTURE.md）。

- domain：不 import 第三方/宿主、不读 env、不碰文件网络（只许标准库纯计算）
- ports：只定义接口，只许标准库与 domain
- app：只 import domain/ports（及 app 内部），不 import infra/适配器/宿主
- infra：只 import ports/domain（及 infra 内部），不 import app/适配器
- core 整体：不 import fastapi/starlette/backend/宿主 app.*，不直读环境变量
- core 内部模块无循环依赖
"""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORE_DIR = ROOT / "core"
STDLIB = set(sys.stdlib_module_names)
LAYERS = ("domain", "ports", "app", "infra")


def _files(layer=None):
    base = CORE_DIR / layer if layer else CORE_DIR
    return [p for p in base.rglob("*.py") if "cd2_proto" not in p.parts and "__pycache__" not in p.parts]


def _imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    mods = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods += [(a.name, node.lineno) for a in node.names]
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            mods.append((node.module, node.lineno))
    return mods


def _layer_of(module):
    parts = module.split(".")
    if parts[0] == "core" and len(parts) > 1 and parts[1] in LAYERS:
        return parts[1]
    return None


def test_core_has_no_host_or_fastapi_imports_or_env():
    offenders = []
    for path in _files():
        for module, lineno in _imports(path):
            root = module.split(".")[0]
            if root in {"fastapi", "starlette", "backend", "app"}:
                offenders.append(f"{path.relative_to(ROOT)}:{lineno} import {module}")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr in {"environ", "getenv"} \
                    and isinstance(node.value, ast.Name) and node.value.id == "os":
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno} os.{node.attr}")
    assert not offenders, "core/ 出现宿主依赖或直读环境变量:\n" + "\n".join(offenders)


def test_domain_is_pure():
    offenders = []
    for path in _files("domain"):
        for module, lineno in _imports(path):
            root = module.split(".")[0]
            if root not in STDLIB and root != "core":
                offenders.append(f"{path.relative_to(ROOT)}:{lineno} 第三方 import {module}")
            layer = _layer_of(module)
            if layer and layer != "domain":
                offenders.append(f"{path.relative_to(ROOT)}:{lineno} domain 依赖 {module}")
        text = path.read_text(encoding="utf-8")
        for banned in ("open(", "socket", "urllib.request", "httpx", "requests"):
            if banned in text:
                offenders.append(f"{path.relative_to(ROOT)} domain 碰文件/网络: {banned}")
    assert not offenders, "domain 不纯:\n" + "\n".join(offenders)


def test_layer_dependency_direction():
    allowed = {"ports": {"domain", "ports"}, "app": {"domain", "ports", "app"},
               "infra": {"domain", "ports", "infra"}, "domain": {"domain"}}
    offenders = []
    for layer in LAYERS:
        for path in _files(layer):
            for module, lineno in _imports(path):
                dep = _layer_of(module)
                if dep and dep not in allowed[layer]:
                    offenders.append(f"{path.relative_to(ROOT)}:{lineno} {layer} -> {module}")
    assert not offenders, "分层依赖方向违规:\n" + "\n".join(offenders)


def test_core_no_circular_dependencies():
    graph = {}
    for path in _files():
        mod = ".".join(path.relative_to(ROOT).with_suffix("").parts)
        if mod.endswith(".__init__"):
            mod = mod[: -len(".__init__")]
        deps = set()
        for module, _ in _imports(path):
            if module == "core" or module.startswith("core."):
                deps.add(module)
        graph[mod] = deps
    # 只保留图内节点，DFS 查环
    graph = {m: {d for d in deps if d in graph} for m, deps in graph.items()}
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {m: WHITE for m in graph}
    cycles = []

    def visit(node, stack):
        color[node] = GRAY
        for dep in graph[node]:
            if color[dep] == GRAY:
                cycles.append(" -> ".join(stack + [node, dep]))
            elif color[dep] == WHITE:
                visit(dep, stack + [node])
        color[node] = BLACK

    for node in graph:
        if color[node] == WHITE:
            visit(node, [])
    assert not cycles, "core 循环依赖:\n" + "\n".join(cycles)


def test_standalone_readonly_endpoints_smoke():
    from fastapi.testclient import TestClient

    from backend import main

    client = TestClient(main.app)
    assert client.get("/api/health").status_code == 200
    login = client.post(
        "/api/login",
        json={"username": main.ADMIN_USERNAME, "credential": main.ADMIN_PASSWORD},
    )
    assert login.status_code == 200, login.text
    for path in ("/api/channels", "/api/tasks", "/api/settings", "/api/session"):
        response = client.get(path)
        assert response.status_code == 200, f"{path}: {response.status_code} {response.text[:200]}"
