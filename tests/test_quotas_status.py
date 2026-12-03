"""quotas/status 接口测试：每个功能当前周期的已用量、上限、比例与 reset_at。"""

from __future__ import annotations

from datetime import datetime

from fastapi.testclient import TestClient

QUOTAS_URL = "/api/gw/quotas/status"


def test_quota_status_returns_all_features(client: TestClient, admin_headers: dict) -> None:
    """四个功能都要返回配额状态。"""
    response = client.get(QUOTAS_URL, headers=admin_headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    by_feature = {item["feature_code"]: item for item in payload["quotas"]}
    assert set(by_feature) == {"doc_review", "chat_summary", "embedding", "voice_transcribe"}


def test_quota_used_counts_history_plus_today(client: TestClient, admin_headers: dict) -> None:
    """当前周期已用量 = 历史日期（gw_usage_daily）+ 当天实时计数。"""
    response = client.get(QUOTAS_URL, headers=admin_headers)
    assert response.status_code == 200, response.text
    by_feature = {item["feature_code"]: item for item in response.json()["quotas"]}

    # doc_review 日配额，周期起点 2026-03-10 00:00，当天实时 4 次
    doc_review = by_feature["doc_review"]
    assert doc_review["used_calls"] == 4
    assert doc_review["limit_calls"] == 100
    assert doc_review["used_cost_fen"] == 40
    assert doc_review["limit_cost_fen"] == 10_000
    assert doc_review["calls_ratio"] == 0.04
    assert doc_review["usage_ratio"] == 0.04
    assert doc_review["over_limit"] is False

    # embedding 月配额，周期起点 2026-03-01，累加 3-01 起的历史用量 + 当天实时 0
    embedding = by_feature["embedding"]
    assert embedding["used_calls"] == 58
    assert embedding["used_cost_fen"] == 72
    assert embedding["period_type"] == "monthly"


def test_quota_over_limit_is_flagged(client: TestClient, admin_headers: dict) -> None:
    """超过上限时 over_limit 为真，使用比例大于 1。"""
    response = client.get(QUOTAS_URL, headers=admin_headers)
    assert response.status_code == 200, response.text
    by_feature = {item["feature_code"]: item for item in response.json()["quotas"]}
    voice = by_feature["voice_transcribe"]
    assert voice["limit_calls"] == 3
    assert voice["used_calls"] == 5
    assert voice["over_limit"] is True
    assert voice["usage_ratio"] > 1.0


def test_quota_reset_at_is_iso_datetime(client: TestClient, admin_headers: dict) -> None:
    """reset_at 与 period_start 都是 ISO 时间戳。"""
    response = client.get(QUOTAS_URL, headers=admin_headers)
    assert response.status_code == 200, response.text
    for item in response.json()["quotas"]:
        reset_at = datetime.fromisoformat(item["reset_at"])
        assert reset_at.tzinfo is not None
        period_start = datetime.fromisoformat(item["period_start"])
        assert period_start < reset_at


def test_quota_status_data_source_is_reported(client: TestClient, admin_headers: dict) -> None:
    """响应里如实标注实时计数来源。"""
    response = client.get(QUOTAS_URL, headers=admin_headers)
    assert response.status_code == 200, response.text
    assert response.json()["data_source"] == "memory"