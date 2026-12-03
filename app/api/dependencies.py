"""FastAPI 依赖：会话、计数器、角色校验、服务对象。

角色校验（AC4）：只有网关管理员（gw_admin）与运营主管（ops_supervisor）可读这三个接口，
其它角色一律 403。角色来自接口桩（见 app.security.iam）。
"""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from ..config import Settings
from ..counters.base import UsageCounter
from ..errors import ApiError
from ..security.iam import (
    IdentityContext,
    RoleResolver,
    allowed_roles_from_env,
    is_allowed_role,
)
from ..services.usage_service import UsageService


def get_settings(request: Request) -> Settings:
    """取应用级配置快照。"""
    return request.app.state.settings


def get_db(request: Request) -> Iterator[Session]:
    """请求级数据库会话。"""
    session_factory = request.app.state.session_factory
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


def get_counter(request: Request) -> UsageCounter:
    """取实时计数器（Redis 或内存实现）。"""
    return request.app.state.counter


def get_role_resolver(request: Request) -> RoleResolver:
    """取角色解析器。"""
    return request.app.state.role_resolver


def get_identity(
    request: Request,
    resolver: RoleResolver = Depends(get_role_resolver),
) -> IdentityContext:
    """解析调用者身份；角色不在可读集合内直接 403。"""
    identity = resolver.resolve(request)
    allowed = allowed_roles_from_env()
    if not is_allowed_role(identity, allowed):
        raise ApiError(
            403,
            "FORBIDDEN",
            "当前角色无权读取网关用量与配额",
            required_roles=list(allowed),
        )
    return identity


def get_usage_service(
    request: Request,
    session: Session = Depends(get_db),
    counter: UsageCounter = Depends(get_counter),
    settings: Settings = Depends(get_settings),
) -> UsageService:
    """构造只读查询服务。"""
    return UsageService(
        session=session,
        counter=counter,
        settings=settings,
        data_source=request.app.state.data_source,
        today_provider=request.app.state.today_provider,
    )