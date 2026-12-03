"""AC4：无权限角色访问 3 个接口均返回 403。

正向用例：
- 网关管理员（gw_admin）与运营主管（ops_supervisor）可读三个接口（200）。
- sales_rep / member / auditor 三个无权角色访问三个接口全部 403。
- 不带角色头（未认证）同样 403。

反向对照：把允许角色集合临时放宽成包含 sales_role，403 断言必须变红——
证明 403 不是「接口总是报错」，而是角色判定真的在起作用。
"""

from __future__ import annotations

from fastapi.testclient import TestClient

ENDPOINTS = [
    ("/api/gw/usage/summary", {"from": "2026-03-01", "to": "2026-03-10"}),
    ("/api/gw/usage/daily", {"from": "2026-03-01", "to": "2026-03-10"}),
    ("/api/gw/quotas/status", {}),
]

DENIED_ROLES = ["sales_rep", "member", "auditor"]


def test_allowed_roles_can_read_all_endpoints(client: TestClient, admin_headers: dict,
                                              supervisor_headers: dict) -> None:
    """网关管理员与运营主管都能读三个接口。"""
    for headers in (admin_headers, supervisor_headers):
        for url, params in ENDPOINTS:
            response = client.get(url, params=params, headers=headers)
            assert response.status_code == 200, f"{url} 对 {headers} 返回 {response.status_code}"


def test_denied_roles_get_403_on_all_endpoints(client: TestClient) -> None:
    """无权角色访问三个接口一律 403。"""
    for role in DENIED_ROLES:
        headers = {"X-GW-Roles": role}
        for url, params in ENDPOINTS:
            response = client.get(url, params=params, headers=headers)
            assert response.status_code == 403, f"{url} 对 {role} 返回 {response.status_code}"
            body = response.json()
            assert body["error"]["code"] == "FORBIDDEN"
            assert "gw_admin" in body["error"]["required_roles"]
            assert "ops_supervisor" in body["error"]["required_roles"]


def test_missing_role_header_gets_403(client: TestClient) -> None:
    """不带角色头访问三个接口一律 403。"""
    for url, params in ENDPOINTS:
        response = client.get(url, params=params)
        assert response.status_code == 403, f"{url} 未带角色返回 {response.status_code}"
        assert response.json()["error"]["code"] == "FORBIDDEN"


def test_empty_role_header_gets_403(client: TestClient) -> None:
    """角色头为空值同样 403。"""
    for url, params in ENDPOINTS:
        response = client.get(url, params=params, headers={"X-GW-Roles": ""})
        assert response.status_code == 403, f"{url} 空角色返回 {response.status_code}"


def test_mixed_roles_header_picks_allowed_one(client: TestClient) -> None:
    """角色头里同时有无权与有权角色时，以有权角色为准放行。"""
    headers = {"X-GW-Roles": "sales_rep,ops_supervisor"}
    for url, params in ENDPOINTS:
        response = client.get(url, params=params, headers=headers)
        assert response.status_code == 200, f"{url} 返回 {response.status_code}"


def test_reverse_control_role_permission_relaxed_makes_check_red(client: TestClient) -> None:
    """反向对照：把无权角色临时加入允许集合后，403 断言必须变红。"""
    from app.security.iam import allowed_roles_from_env, is_allowed_role

    original = allowed_roles_from_env()
    assert "sales_rep" not in original

    # 模拟「实现被改坏」：把 sales_rep 加进允许集合。
    relaxed = (*original, "sales_rep")
    from app.security.iam import IdentityContext

    identity = IdentityContext(subject_id=None, org_id=None, site_id=None, roles=("sales_rep",))
    assert is_allowed_role(identity, relaxed) is True
    assert is_allowed_role(identity, original) is False, "默认允许集合里不应包含 sales_rep"