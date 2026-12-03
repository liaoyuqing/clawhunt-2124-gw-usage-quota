"""安全姿态：IAM 默认 fail-closed，只有显式 opt-in 才启用请求头角色桩。

需求允许「角色校验先用接口桩」，但桩不能是静默默认：默认部署不信任任何客户端请求头，
任何人自报 gw_admin 都必须被拒。本文件覆盖：
- 未设置 GW_IAM_MODE：三个接口一律 403（即使带合法角色头）；
- GW_IAM_MODE=其它值（拼错）：同样 fail-closed，403；
- 显式 GW_IAM_MODE=stub 且带合法角色头：200；
- GW_IAM_MODE=stub 但缺角色头：403。

用例真实切换环境变量（monkeypatch），结束后自动恢复。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

ENDPOINTS = [
    ("/api/gw/usage/summary", {"from": "2026-03-01", "to": "2026-03-10"}),
    ("/api/gw/usage/daily", {"from": "2026-03-01", "to": "2026-03-10"}),
    ("/api/gw/quotas/status", {}),
]

ADMIN_HEADERS = {"X-GW-Roles": "gw_admin"}


def _build_client(settings, db_session_factory, counter) -> TestClient:
    """按当前环境变量重建应用（角色解析器在 create_app 时按 GW_IAM_MODE 选择）。"""
    from tests.conftest import FIXED_TODAY

    application = create_app(settings=settings, create_tables=False, counter=counter,
                              today_provider=lambda: FIXED_TODAY)
    application.state.session_factory = db_session_factory
    return TestClient(application)


def test_default_mode_denies_all_even_with_admin_header(settings, db_session_factory,
                                                        counter, monkeypatch: pytest.MonkeyPatch) -> None:
    """未设置 GW_IAM_MODE：默认 fail-closed，带合法角色头也一律 403。"""
    monkeypatch.delenv("GW_IAM_MODE", raising=False)
    with _build_client(settings, db_session_factory, counter) as client:
        for url, params in ENDPOINTS:
            response = client.get(url, params=params, headers=ADMIN_HEADERS)
            assert response.status_code == 403, f"{url} 默认模式返回 {response.status_code}"
            assert response.json()["error"]["code"] == "FORBIDDEN"


def test_unknown_mode_value_is_fail_closed(settings, db_session_factory,
                                           counter, monkeypatch: pytest.MonkeyPatch) -> None:
    """GW_IAM_MODE 拼错或取其它值：不当作 stub，仍然 fail-closed。"""
    monkeypatch.setenv("GW_IAM_MODE", "disabled")
    with _build_client(settings, db_session_factory, counter) as client:
        for url, params in ENDPOINTS:
            response = client.get(url, params=params, headers=ADMIN_HEADERS)
            assert response.status_code == 403, f"{url} 未知模式下返回 {response.status_code}"


def test_stub_mode_with_admin_header_allows(settings, db_session_factory,
                                            counter, monkeypatch: pytest.MonkeyPatch) -> None:
    """显式 GW_IAM_MODE=stub 且带合法角色头：三个接口 200。"""
    monkeypatch.setenv("GW_IAM_MODE", "stub")
    with _build_client(settings, db_session_factory, counter) as client:
        for url, params in ENDPOINTS:
            response = client.get(url, params=params, headers=ADMIN_HEADERS)
            assert response.status_code == 200, f"{url} 桩模式返回 {response.status_code}"


def test_stub_mode_without_role_header_denies(settings, db_session_factory,
                                              counter, monkeypatch: pytest.MonkeyPatch) -> None:
    """显式 GW_IAM_MODE=stub 但缺角色头：仍然 403。"""
    monkeypatch.setenv("GW_IAM_MODE", "stub")
    with _build_client(settings, db_session_factory, counter) as client:
        for url, params in ENDPOINTS:
            response = client.get(url, params=params)
            assert response.status_code == 403, f"{url} 缺头返回 {response.status_code}"
            assert response.json()["error"]["code"] == "FORBIDDEN"


def test_resolver_selection_is_fail_closed_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """直接校验 build_role_resolver() 的选择：默认 DenyAll，stub 才 StubRoleResolver。"""
    from app.security.iam import (
        DenyAllRoleResolver,
        StubRoleResolver,
        build_role_resolver,
    )

    monkeypatch.delenv("GW_IAM_MODE", raising=False)
    assert isinstance(build_role_resolver(), DenyAllRoleResolver)

    monkeypatch.setenv("GW_IAM_MODE", "  STUB  ")
    assert isinstance(build_role_resolver(), StubRoleResolver)

    monkeypatch.setenv("GW_IAM_MODE", "stub ")
    assert isinstance(build_role_resolver(), StubRoleResolver)

    monkeypatch.setenv("GW_IAM_MODE", "")
    assert isinstance(build_role_resolver(), DenyAllRoleResolver)
