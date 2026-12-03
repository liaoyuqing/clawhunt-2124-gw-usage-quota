"""summary 接口的聚合口径测试（按功能汇总、过滤、当天取实时计数）。"""

from __future__ import annotations

from fastapi.testclient import TestClient

SUMMARY_URL = "/api/gw/usage/summary"


def test_summary_groups_by_feature(client: TestClient, admin_headers: dict) -> None:
    """区间内按功能汇总 calls / success_rate / prompt_tokens / completion_tokens / cost_fen。"""
    response = client.get(SUMMARY_URL, params={"from": "2026-03-01", "to": "2026-03-10"}, headers=admin_headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    by_feature = {item["feature_code"]: item for item in payload["features"]}

    assert set(by_feature) == {"doc_review", "chat_summary", "embedding", "voice_transcribe"}

    # doc_review = 历史(10+20+5=35 次, 成本 120+240+90=450 分) + 当天实时 4 次 40 分
    doc_review = by_feature["doc_review"]
    assert doc_review["calls"] == 39
    assert doc_review["cost_fen"] == 490
    assert doc_review["success_rate"] == round((9 + 18 + 5 + 3) / 39, 4)

    # embedding 只有历史数据（50 + 8 = 58 次，60 + 12 = 72 分）
    embedding = by_feature["embedding"]
    assert embedding["calls"] == 58
    assert embedding["cost_fen"] == 72

    # voice_transcribe 只有当天实时数据（5 次 95 分）
    voice = by_feature["voice_transcribe"]
    assert voice["calls"] == 5
    assert voice["cost_fen"] == 95

    # totals = 各功能之和
    assert payload["totals"]["calls"] == sum(item["calls"] for item in payload["features"])
    assert payload["totals"]["cost_fen"] == sum(item["cost_fen"] for item in payload["features"])
    assert payload["totals"]["calls"] == 150
    assert payload["totals"]["cost_fen"] == 1177


def test_summary_filters_by_feature_code(client: TestClient, admin_headers: dict) -> None:
    """按功能过滤只返回该功能。"""
    response = client.get(SUMMARY_URL, params={"from": "2026-03-01", "to": "2026-03-10",
                                               "feature_code": "embedding"}, headers=admin_headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert [item["feature_code"] for item in payload["features"]] == ["embedding"]
    assert payload["feature_code"] == "embedding"


def test_summary_filters_by_model_id(client: TestClient, admin_headers: dict) -> None:
    """按模型过滤只统计该模型的用量。"""
    response = client.get(SUMMARY_URL, params={"from": "2026-03-01", "to": "2026-03-10",
                                               "model_id": "m-nova-pro"}, headers=admin_headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["model_id"] == "m-nova-pro"
    assert [item["feature_code"] for item in payload["features"]] == ["doc_review"]
    assert payload["totals"]["calls"] == 5
    assert payload["totals"]["cost_fen"] == 90


def test_summary_defaults_to_last_30_days(client: TestClient, admin_headers: dict) -> None:
    """不传 from/to 时默认回看 30 天（含当天）。"""
    response = client.get(SUMMARY_URL, headers=admin_headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["range_to"] == "2026-03-10"
    assert payload["range_from"] == "2026-02-09"


def test_summary_on_future_range_returns_zero_features(client: TestClient, admin_headers: dict) -> None:
    """区间完全在未来时没有数据，features 为空且金额为 0。"""
    response = client.get(SUMMARY_URL, params={"from": "2026-04-01", "to": "2026-04-05"}, headers=admin_headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["features"] == []
    assert payload["totals"]["calls"] == 0
    assert payload["totals"]["cost_fen"] == 0