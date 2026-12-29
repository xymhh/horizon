"""P0 核心抽取守卫：core/ 不依赖宿主、不直读环境变量；独立版只读接口冒烟。"""
import ast
from pathlib import Path

CORE_DIR = Path(__file__).resolve().parent.parent / "core"
FORBIDDEN_IMPORT_ROOTS = {"fastapi", "starlette", "backend"}
FORBIDDEN_ENV_ATTRS = {"environ", "getenv"}


def _core_python_files():
    return [p for p in CORE_DIR.rglob("*.py") if "cd2_proto" not in p.parts]


def test_core_has_no_host_or_fastapi_imports():
    offenders = []
    for path in _core_python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:  # 相对导入只在 core 内部
                    continue
                roots = [(node.module or "").split(".")[0]]
            else:
                continue
            for root in roots:
                if root in FORBIDDEN_IMPORT_ROOTS or root == "app":
                    offenders.append(f"{path.relative_to(CORE_DIR)}:{node.lineno} import {root}")
    assert not offenders, "core/ 出现宿主依赖:\n" + "\n".join(offenders)


def test_core_does_not_read_environment():
    offenders = []
    for path in _core_python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_ENV_ATTRS:
                if isinstance(node.value, ast.Name) and node.value.id == "os":
                    offenders.append(f"{path.relative_to(CORE_DIR)}:{node.lineno} os.{node.attr}")
    assert not offenders, "core/ 直读环境变量:\n" + "\n".join(offenders)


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
