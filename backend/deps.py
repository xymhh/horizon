"""独立版适配器依赖注入：路由通过 Depends 拿到应用服务。"""
from __future__ import annotations

from fastapi import Request


def get_services(request: Request):
    return request.app.state.services
