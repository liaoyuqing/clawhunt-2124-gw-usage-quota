"""AC3：金额字段均为整数分，响应中不出现浮点金额。

断言方式：递归遍历响应 JSON，凡字段名含 cost / amount / fee / price 的，
其值必须是 Python int（bool 与 float 都算不合格）；另外含 _fen 后缀的字段必须是 int。
同时校验响应序列化后的原始文本里没有浮点形态的金额。

反向对照：故意把 cost_fen 换成浮点数（模拟实现被改坏），AC3 断言必须变红。
"""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

MONEY_KEY_RE = re.compile(r"(cost|amount|fee|price)", re.IGNORECASE)
FEN_KEY_RE = re.compile(r"_fen$", re.IGNORECASE)

SUMMARY_URL = "/api/gw/usage/summary"
DAILY_URL = "/api/gw/usage/daily"
QUOTAS_URL = "/api/gw/quotas/status"


def _collect_money_values(node, path: str = "$", found: list[tuple[str, object]] | None = None) -> list[tuple[str, object]]:
    """递归收集所有金额字段的 (路径, 值)。"""
    if found is None:
        found = []
    if isinstance(node, dict):
        for key, value in node.items():
            child = f"{path}.{key}"
            if MONEY_KEY_RE.search(str(key)) or FEN_KEY_RE.search(str(key)):
                found.append((child, value))
            _collect_money_values(value, child, found)
    elif isinstance(node, list):
        for index, item in enumerate(node):
            _collect_money_values(item, f"{path}[{index}]", found)
    return found


def _assert_all_money_are_int(payload: dict) -> list[tuple[str, object]]:
    """所有金额字段必须是 int；返回收集到的金额字段供调用方打印。"""
    money = _collect_money_values(payload)
    assert money, "响应里没有找到任何金额字段，断言可能失效"
    for path, value in money:
        assert not isinstance(value, bool), f"{path} 是布尔值而不是整数分"
        assert isinstance(value, int), f"{path} 不是整数分：{value!r}（类型 {type(value).__name__}）"
    return money


def test_summary_money_fields_are_integer_fen(client: TestClient, admin_headers: dict) -> None:
    """summary 响应里的金额字段全是整数分。"""
    response = client.get(SUMMARY_URL, params={"from": "2026-03-01", "to": "2026-03-10"}, headers=admin_headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    money = _assert_all_money_are_int(payload)
    assert payload["totals"]["cost_fen"] == 1177
    assert isinstance(payload["totals"]["cost_fen"], int)
    assert all(isinstance(item["cost_fen"], int) for item in payload["features"])
    assert money


def test_daily_money_fields_are_integer_fen(client: TestClient, admin_headers: dict) -> None:
    """daily 响应里的金额字段全是整数分。"""
    response = client.get(DAILY_URL, params={"from": "2026-03-01", "to": "2026-03-10"}, headers=admin_headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    _assert_all_money_are_int(payload)
    assert sum(item["cost_fen"] for item in payload["daily"]) == 1177


def test_quotas_money_fields_are_integer_fen(client: TestClient, admin_headers: dict) -> None:
    """quotas 响应里的金额字段（含上限）全是整数分。"""
    response = client.get(QUOTAS_URL, headers=admin_headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    _assert_all_money_are_int(payload)
    by_feature = {item["feature_code"]: item for item in payload["quotas"]}
    assert by_feature["doc_review"]["limit_cost_fen"] == 10_000
    assert isinstance(by_feature["doc_review"]["limit_cost_fen"], int)


def test_raw_response_text_has_no_float_money(client: TestClient, admin_headers: dict) -> None:
    """原始响应文本里不出现浮点形态的金额。"""
    response = client.get(SUMMARY_URL, params={"from": "2026-03-01", "to": "2026-03-10"}, headers=admin_headers)
    assert response.status_code == 200, response.text
    text = response.text
    # 形如 120.0 / 12.50 的浮点金额不应出现；比率字段是 0~1 的小数，允许。
    assert '"cost_fen": 120.0' not in text
    assert not re.search(r'"(?:cost|amount|fee|price)[a-z_]*":\s*\d+\.\d+', text)
    # 比率字段确实是小数（说明正则没有误伤正常字段）。
    assert re.search(r'"success_rate":\s*\d+\.\d+', text)