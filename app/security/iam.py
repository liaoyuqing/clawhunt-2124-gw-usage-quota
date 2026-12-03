"""角色解析接口桩。

本单只读接口的权限要求（来自需求）：
- 可读角色：网关管理员（gw_admin）、运营主管（ops_supervisor）。
- 其它角色一律 403。

实现方式：请求头携带角色清单（请求头名由环境变量 GW_ROLE_HEADER 配置，默认 X-GW-Roles），
多个角色用逗号分隔。这是 S2-IAM 的替身：生产环境把 StubRoleResolver 换成真实 IAM 客户端即可，
上层接口不感知差异（见 app.security.iam.RoleResolver 协议与 README 对接点）。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol

#: 允许读取网关用量与配额的角色（角色码 -> 中文名）
ALLOWED_ROLES: dict[str, str] = {
    "gw_admin": "网关管理员",
    "ops_supervisor": "运营主管",
}


#: 角色码的中文别名（请求头里可以写中文名，便于联调）
ROLE_ALIASES: dict[str, str] = {
    "网关管理员": "gw_admin",
    "运营主管": "ops_supervisor",
}


@dataclass(frozen=True)
class IdentityContext:
    """解析出的调用者身份。"""

    subject_id: str | None
    org_id: str | None
    site_id: str | None
    roles: tuple[str, ...]

    def has_any(self, candidates: tuple[str, ...]) -> bool:
        return any(role in candidates for role in self.roles)


class RoleResolver(Protocol):
    """角色解析接口；S2-IAM 落地后用真实实现替换（契约见 README）。"""

    def resolve(self, request: object) -> IdentityContext:
        """从请求解析调用者身份与角色。"""


def normalize_role(raw: str) -> str | None:
    """把请求头里的角色串规范成角色码；无法识别时返回 None。"""
    value = raw.strip()
    if not value:
        return None
    if value in ALLOWED_ROLES:
        return value
    return ROLE_ALIASES.get(value)


def is_allowed_role(identity: IdentityContext, allowed: tuple[str, ...]) -> bool:
    """判断身份是否命中可读角色集合。"""
    return identity.has_any(allowed)


class StubRoleResolver:
    """接口桩实现：从请求头解析角色。"""

    def __init__(self, role_header: str = "X-GW-Roles", subject_header: str = "X-GW-Subject",
                 org_header: str = "X-GW-Org", site_header: str = "X-GW-Site") -> None:
        self.role_header = role_header
        self.subject_header = subject_header
        self.org_header = org_header
        self.site_header = site_header

    def resolve(self, request: object) -> IdentityContext:
        headers = getattr(request, "headers", {})

        def _first(name: str) -> str | None:
            try:
                value = headers.get(name)
            except AttributeError:
                return None
            return value.strip() if isinstance(value, str) and value.strip() else None

        raw_roles = _first(self.role_header) or ""
        roles: list[str] = []
        for chunk in raw_roles.replace(";", ",").split(","):
            role = normalize_role(chunk)
            if role and role not in roles:
                roles.append(role)
        return IdentityContext(
            subject_id=_first(self.subject_header),
            org_id=_first(self.org_header),
            site_id=_first(self.site_header),
            roles=tuple(roles),
        )


def allowed_roles_from_env() -> tuple[str, ...]:
    """从环境变量 GW_READ_ROLES 读可读角色集合，默认网关管理员 + 运营主管。"""
    raw = os.environ.get("GW_READ_ROLES", "")
    roles: list[str] = []
    for chunk in raw.replace(";", ",").split(","):
        role = normalize_role(chunk)
        if role and role not in roles:
            roles.append(role)
    return tuple(roles) if roles else tuple(ALLOWED_ROLES.keys())


def build_role_resolver() -> RoleResolver:
    """构造角色解析器（当前只有接口桩实现）。"""
    role_header = os.environ.get("GW_ROLE_HEADER", "X-GW-Roles").strip() or "X-GW-Roles"
    return StubRoleResolver(role_header=role_header)