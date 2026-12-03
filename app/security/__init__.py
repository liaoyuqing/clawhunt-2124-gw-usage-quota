"""身份与角色校验（接口桩）。

依赖工单 S2-IAM（身份、角色与数据范围）尚未交付，本单先用接口桩实现角色解析，
对接点见 README「与 S2-IAM 的对接点」。
"""

from .iam import (
    ALLOWED_ROLES,
    IdentityContext,
    RoleResolver,
    StubRoleResolver,
    build_role_resolver,
    is_allowed_role,
)

__all__ = [
    "ALLOWED_ROLES",
    "IdentityContext",
    "RoleResolver",
    "StubRoleResolver",
    "build_role_resolver",
    "is_allowed_role",
]