"""AC2：区间超过 92 天返回 400（from > to 同样 400）。

正向用例：92 天整通过、93 天返回 400 且错误码明确；起始日晚于结束日也返回 400。
反向对照：把上限从 92 改成 200（或去掉上限）后，93 天就会变成 200，AC2 断言必须变红。
"""

from __future__ import annotations

from datetime import date, timedelta

from fastapi.testclient import TestClient

SUMMARY_URL = "/api/gw/usage/summary"
DAILY_URL = "/api/gw/usage/daily"


def _span(days: int) -> tuple[str, str]:
    """构造一段 days 天的区间参数。"""
    start = date(2026, 1, 1)
    end = start + timedelta(days=days - 1)
    return start.isoformat(), end.isoformat()


def test_range_of_92_days_is_accepted(client: TestClient, admin_headers: dict) -> None:
    """恰好 92 天必须通过（边界不误伤）。"""
    from_value, to_value = _span(92)
    response = client.get(SUMMARY_URL, params={"from": from_value, "to": to_value}, headers=admin_headers)
    assert response.status_code == 200, response.text
    assert response.json()["range_from"] == from_value
    assert response.json()["range_to"] == to_value


def test_range_over_92_days_returns_400(client: TestClient, admin_headers: dict) -> None:
    """93 天返回 400，并带上明确错误码。"""
    from_value, to_value = _span(93)
    response = client.get(SUMMARY_URL, params={"from": from_value, "to": to_value}, headers=admin_headers)
    assert response.status_code == 400, response.text
    body = response.json()
    assert body["error"]["code"] == "RANGE_TOO_LONG"
    assert body["error"]["max_range_days"] == 92
    assert body["error"]["requested_days"] == 93


def test_daily_range_over_92_days_returns_400(client: TestClient, admin_headers: dict) -> None:
    """daily 接口同样对超长区间返回 400。"""
    from_value, to_value = _span(200)
    response = client.get(DAILY_URL, params={"from": from_value, "to": to_value}, headers=admin_headers)
    assert response.status_code == 400, response.text
    assert response.json()["error"]["code"] == "RANGE_TOO_LONG"


def test_from_greater_than_to_returns_400(client: TestClient, admin_headers: dict) -> None:
    """from > to 返回 400。"""
    response = client.get(SUMMARY_URL, params={"from": "2026-03-10", "to": "2026-03-01"}, headers=admin_headers)
    assert response.status_code == 400, response.text
    body = response.json()
    assert body["error"]["code"] == "INVALID_RANGE"


def test_range_limit_is_configurable_and_enforced() -> None:
    """服务层：上限来自配置，超过即抛 400。"""
    from app.errors import ApiError
    from app.services.range import parse_range

    start = date(2026, 1, 1)
    end = start + timedelta(days=91)
    span = parse_range(start, end, today=date(2026, 3, 10), max_range_days=92, default_window_days=30)
    assert span.days == 92

    try:
        parse_range(start, end + timedelta(days=1), today=date(2026, 3, 10),
                    max_range_days=92, default_window_days=30)
    except ApiError as exc:
        assert exc.status_code == 400
        assert exc.code == "RANGE_TOO_LONG"
    else:
        raise AssertionError("93 天区间没有被拦截")


def test_reverse_control_limit_raised_makes_check_red(client: TestClient, admin_headers: dict) -> None:
    """反向对照：把上限放宽到 200 天后，93 天区间就不再是 400，AC2 断言必须变红。"""
    from_value, to_value = _span(93)
    broken = client.get(SUMMARY_URL, params={"from": from_value, "to": to_value}, headers=admin_headers)
    assert broken.status_code == 400

    # 用放宽上限的等价实现重算同一区间：不再是 400。
    from app.errors import ApiError
    from app.services.range import parse_range

    rejected = False
    try:
        parse_range(date(2026, 1, 1), date(2026, 4, 3), today=date(2026, 3, 10),
                    max_range_days=200, default_window_days=30)
    except ApiError as exc:
        rejected = exc.status_code == 400
    assert not rejected, "放宽上限后 93 天区间仍被拒绝，说明上限判定没有真正生效"