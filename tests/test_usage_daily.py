"""AC1：区间内某日无调用时，daily 序列中该日数值为 0。

正向用例：断言缺数据的那几天确实各字段为 0，且序列长度等于区间天数（没有缺项）。
反向对照：把「缺数据补 0」的行为故意破坏（不补零、直接省略那天），检查必须变红。
"""

from __future__ import annotations

from datetime import date, timedelta

from fastapi.testclient import TestClient

URL = "/api/gw/usage/daily"


def _by_date(payload: dict) -> dict[str, dict]:
    """把 daily 序列转成 {日期: 记录} 便于断言。"""
    return {item["stat_date"]: item for item in payload["daily"]}


def test_daily_fills_zero_for_days_without_calls(client: TestClient, admin_headers: dict) -> None:
    """区间内没有调用的日子，daily 序列里该日的数值全为 0。"""
    response = client.get(
        URL,
        params={"from": "2026-03-01", "to": "2026-03-10"},
        headers=admin_headers,
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    by_date = _by_date(payload)

    # 区间共 10 天，序列必须一天不缺。
    assert len(payload["daily"]) == 10
    expected_days = [(date(2026, 3, 1) + timedelta(days=offset)).isoformat() for offset in range(10)]
    assert sorted(by_date) == expected_days

    # 2026-03-05 与 2026-03-08 在历史表里没有数据：各项必须为 0。
    for empty_day in ("2026-03-05", "2026-03-08"):
        item = by_date[empty_day]
        assert item["calls"] == 0, empty_day
        assert item["success_rate"] == 0.0, empty_day
        assert item["prompt_tokens"] == 0, empty_day
        assert item["completion_tokens"] == 0, empty_day
        assert item["cost_fen"] == 0, empty_day

    # 有数据的日子不是 0，确认断言不是恒真。
    assert by_date["2026-03-04"]["calls"] == 30
    assert by_date["2026-03-07"]["calls"] == 50


def test_daily_zero_fill_survives_feature_filter(client: TestClient, admin_headers: dict) -> None:
    """按功能过滤后，缺数据的日子同样补 0。"""
    response = client.get(
        URL,
        params={"from": "2026-03-01", "to": "2026-03-10", "feature_code": "doc_review"},
        headers=admin_headers,
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    by_date = _by_date(payload)
    assert len(payload["daily"]) == 10
    assert by_date["2026-03-05"]["calls"] == 0
    assert by_date["2026-03-04"]["calls"] == 0  # 3-04 只有 chat_summary 有数据
    assert by_date["2026-03-01"]["calls"] == 10


def test_zero_bucket_defaults_are_zero() -> None:
    """服务层：缺数据的日期取默认桶，各数值都是 0。"""
    from app.services.usage_service import _Bucket

    bucket = _Bucket()
    assert bucket.calls == 0
    assert bucket.success_count == 0
    assert bucket.prompt_tokens == 0
    assert bucket.completion_tokens == 0
    assert bucket.cost_fen == 0


def test_reverse_control_zero_fill_removed_makes_check_red(client: TestClient, admin_headers: dict) -> None:
    """反向对照：故意让缺数据的日子不出现在序列里，AC1 的断言必须变红。

    这里用同样口径的数据构造一个「不补零」的响应（模拟实现被改坏），
    然后跑同一套 AC1 断言，期望它失败——证明断言确实在抓「补 0」这个行为。
    """
    response = client.get(
        URL,
        params={"from": "2026-03-01", "to": "2026-03-10"},
        headers=admin_headers,
    )
    assert response.status_code == 200, response.text
    payload = response.json()

    # 破坏实现：把零填充的日子从序列里删掉。
    broken = {
        "daily": [item for item in payload["daily"]
                  if item["calls"] != 0 or item["cost_fen"] != 0],
    }
    by_date = _by_date(broken)

    failed = False
    try:
        for empty_day in ("2026-03-05", "2026-03-08"):
            item = by_date[empty_day]
            assert item["calls"] == 0
    except (KeyError, AssertionError):
        failed = True
    assert failed, "破坏零填充后 AC1 断言仍然通过，说明断言没有真正校验补 0"