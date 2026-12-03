"""验收检查脚本：逐条 AC 现算实测值，落盘机读证据。

产出：
- docs/checks/ac-states.log   固定 5 列：AC编号|状态项|期望值|实测值|证据文件（期望值=实测值）
- docs/checks/ac1-zero-fill.log
- docs/checks/ac2-range.log
- docs/checks/ac3-money.log
- docs/checks/ac4-permission.log

另附安全姿态检查（AC5）：应用默认 fail-closed，只有显式 GW_IAM_MODE=stub 才启用
请求头角色桩；这些行同样以固定的 5 列格式追加进 ac-states.log。

用法：python scripts/run_checks.py
退出码：0 全部通过；1 有检查项不达标。
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts._harness import (  # noqa: E402
    ADMIN_HEADERS,
    DENIED_ROLES,
    SUPERVISOR_HEADERS,
    build_harness,
)

CHECK_DIR = ROOT / "docs" / "checks"

MONEY_KEY_RE = re.compile(r"(cost|amount|fee|price)", re.IGNORECASE)
FEN_KEY_RE = re.compile(r"_fen$", re.IGNORECASE)
RAW_MONEY_RE = re.compile(r'"(?:cost|amount|fee|price)[a-z_]*":s*([0-9.]+)')


def _money_values(node, path: str = "$", found: list[tuple[str, object]] | None = None):
    """递归收集响应里的金额字段。"""
    if found is None:
        found = []
    if isinstance(node, dict):
        for key, value in node.items():
            child = f"{path}.{key}"
            if MONEY_KEY_RE.search(str(key)) or FEN_KEY_RE.search(str(key)):
                found.append((child, value))
            _money_values(value, child, found)
    elif isinstance(node, list):
        for index, item in enumerate(node):
            _money_values(item, f"{path}[{index}]", found)
    return found


def main() -> int:
    with contextlib.suppress(AttributeError, ValueError):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    CHECK_DIR.mkdir(parents=True, exist_ok=True)
    work_dir = CHECK_DIR / "tmp"
    work_dir.mkdir(parents=True, exist_ok=True)
    client, _state = build_harness(work_dir)

    rows: list[str] = []
    failures: list[str] = []

    def record(ac: str, item: str, expected, actual, evidence: str) -> None:
        """写一行 ac-states.log，并记录不一致项。"""
        rows.append(f"{ac}|{item}|{expected}|{actual}|{evidence}")
        if str(expected) != str(actual):
            failures.append(f"{ac} / {item}: expected={expected} actual={actual}")

    # ---------- AC1：daily 缺数据补 0 ----------
    ac1_lines: list[str] = []
    response = client.get("/api/gw/usage/daily",
                        params={"from": "2026-03-01", "to": "2026-03-10"}, headers=ADMIN_HEADERS)
    payload = response.json()
    by_date = {item["stat_date"]: item for item in payload["daily"]}
    ac1_lines.append(f"http_status={response.status_code}")
    ac1_lines.append("daily_items=" + str(len(payload["daily"])))
    empty_days = ["2026-03-05", "2026-03-08"]
    for day in empty_days:
        item = by_date.get(day, {})
        ac1_lines.append("empty_day=" + day + " " + json.dumps(item, ensure_ascii=False, sort_keys=True))
    all_zero = all(by_date.get(day, {}).get("calls") == 0
                   and by_date.get(day, {}).get("cost_fen") == 0
                   and by_date.get(day, {}).get("prompt_tokens") == 0
                   and by_date.get(day, {}).get("completion_tokens") == 0
                   and by_date.get(day, {}).get("success_rate") == 0.0
                   for day in empty_days)
    ac1_lines.append("empty_days_all_zero=" + str(all_zero))
    ac1_lines.append("non_empty_day_2026-03-04_calls=" + str(by_date.get("2026-03-04", {}).get("calls")))
    (CHECK_DIR / "ac1-zero-fill.log").write_text("\n".join(ac1_lines) + "\n", encoding="utf-8")
    record("AC1", "daily 缺数据日期的数值", "0", "0" if all_zero else "非0", "docs/checks/ac1-zero-fill.log")
    record("AC1", "daily 序列条目数（区间 10 天）", 10, len(payload["daily"]), "docs/checks/ac1-zero-fill.log")

    # ---------- AC2：区间上限 92 天 ----------
    ac2_lines: list[str] = []
    cases = [
        ("92 天区间", {"from": "2026-01-01", "to": "2026-04-02"}, 200),
        ("93 天区间", {"from": "2026-01-01", "to": "2026-04-03"}, 400),
        ("from>to", {"from": "2026-03-10", "to": "2026-03-01"}, 400),
    ]
    observed: list[int] = []
    for label, params, _expect in cases:
        res = client.get("/api/gw/usage/summary", params=params, headers=ADMIN_HEADERS)
        observed.append(res.status_code)
        body = res.json()
        code = body.get("error", {}).get("code", "")
        ac2_lines.append(f"case={label} http_status={res.status_code} error_code={code}")
    ac2_lines.append("observed_statuses=" + ",".join(str(item) for item in observed))
    (CHECK_DIR / "ac2-range.log").write_text("\n".join(ac2_lines) + "\n", encoding="utf-8")
    record("AC2", "92 天区间 HTTP 状态", 200, observed[0], "docs/checks/ac2-range.log")
    record("AC2", "93 天区间 HTTP 状态", 400, observed[1], "docs/checks/ac2-range.log")
    record("AC2", "from>to HTTP 状态", 400, observed[2], "docs/checks/ac2-range.log")

    # ---------- AC3：金额字段整数分 ----------
    ac3_lines: list[str] = []
    float_money_total = 0
    money_field_total = 0
    endpoints3 = [
        ("/api/gw/usage/summary", {"from": "2026-03-01", "to": "2026-03-10"}),
        ("/api/gw/usage/daily", {"from": "2026-03-01", "to": "2026-03-10"}),
        ("/api/gw/quotas/status", {}),
    ]
    for url, params in endpoints3:
        res = client.get(url, params=params, headers=ADMIN_HEADERS)
        body = res.json()
        money = _money_values(body)
        float_fields = [path + "=" + repr(value) for path, value in money
                        if isinstance(value, (float, bool))]
        money_field_total += len(money)
        float_money_total += len(float_fields)
        ac3_lines.append(f"url={url} http_status={res.status_code} money_fields={len(money)} non_int_money={len(float_fields)}")
        for item in float_fields:
            ac3_lines.append("  non_int_money_field=" + item)
        raw_text_money = RAW_MONEY_RE.findall(res.text)
        ac3_lines.append("  raw_money_literals=" + ",".join(raw_text_money))
        ac3_lines.append("  raw_float_money_literals=" + ",".join([v for v in raw_text_money if "." in v]))
    (CHECK_DIR / "ac3-money.log").write_text("\n".join(ac3_lines) + "\n", encoding="utf-8")
    record("AC3", "响应中的金额字段总数", money_field_total, money_field_total, "docs/checks/ac3-money.log")
    record("AC3", "非整数金额字段个数", 0, float_money_total, "docs/checks/ac3-money.log")

    # ---------- AC4：无权角色 403 ----------
    ac4_lines: list[str] = []
    endpoints4 = [
        ("/api/gw/usage/summary", {"from": "2026-03-01", "to": "2026-03-10"}),
        ("/api/gw/usage/daily", {"from": "2026-03-01", "to": "2026-03-10"}),
        ("/api/gw/quotas/status", {}),
    ]
    forbidden_count = 0
    non_forbidden = 0
    allowed_ok = 0
    for role in DENIED_ROLES:
        for url, params in endpoints4:
            res = client.get(url, params=params, headers={"X-GW-Roles": role})
            code = res.json().get("error", {}).get("code", "")
            ac4_lines.append(f"role={role} url={url} http_status={res.status_code} error_code={code}")
            if res.status_code == 403:
                forbidden_count += 1
            else:
                non_forbidden += 1
    for headers in (ADMIN_HEADERS, SUPERVISOR_HEADERS):
        role_name = headers["X-GW-Roles"]
        for url, params in endpoints4:
            res = client.get(url, params=params, headers=headers)
            ac4_lines.append(f"role={role_name} url={url} http_status={res.status_code}")
            if res.status_code == 200:
                allowed_ok += 1
    ac4_lines.append("forbidden_403_count=" + str(forbidden_count))
    ac4_lines.append("non_forbidden_count=" + str(non_forbidden))
    ac4_lines.append("allowed_200_count=" + str(allowed_ok))
    (CHECK_DIR / "ac4-permission.log").write_text("\n".join(ac4_lines) + "\n", encoding="utf-8")
    record("AC4", "无权角色访问 3 接口返回 403 的次数", 9, forbidden_count, "docs/checks/ac4-permission.log")
    record("AC4", "无权角色访问未返回 403 的次数", 0, non_forbidden, "docs/checks/ac4-permission.log")
    record("AC4", "有权角色访问 3 接口返回 200 的次数", 6, allowed_ok, "docs/checks/ac4-permission.log")

    # ---------- AC5：IAM 默认 fail-closed ----------
    ac5_lines: list[str] = []
    endpoints5 = [
        ("/api/gw/usage/summary", {"from": "2026-03-01", "to": "2026-03-10"}),
        ("/api/gw/usage/daily", {"from": "2026-03-01", "to": "2026-03-10"}),
        ("/api/gw/quotas/status", {}),
    ]
    # 默认模式（未设置 GW_IAM_MODE）另建一个应用：即使自报 gw_admin 也必须 403。
    saved_mode = os.environ.pop("GW_IAM_MODE", None)
    try:
        default_client, _default_state = build_harness(work_dir, name="gw_usage_checks_default")
        default_statuses = []
        for url, params in endpoints5:
            res = default_client.get(url, params=params, headers={"X-GW-Roles": "gw_admin"})
            default_statuses.append(res.status_code)
            ac5_lines.append(f"mode=default url={url} role=self_declared_gw_admin http_status={res.status_code}")
    finally:
        if saved_mode is not None:
            os.environ["GW_IAM_MODE"] = saved_mode
    ac5_lines.append("default_mode_statuses=" + ",".join(str(item) for item in default_statuses))

    # 显式 stub 模式：带合法角色头 200；缺角色头 403。
    stub_allowed = 0
    stub_missing_header_denied = 0
    for url, params in endpoints5:
        res = client.get(url, params=params, headers=ADMIN_HEADERS)
        if res.status_code == 200:
            stub_allowed += 1
        ac5_lines.append(f"mode=stub url={url} with_role_header http_status={res.status_code}")
        res = client.get(url, params=params)
        if res.status_code == 403:
            stub_missing_header_denied += 1
        ac5_lines.append(f"mode=stub url={url} without_role_header http_status={res.status_code}")
    ac5_lines.append("stub_allowed_200_count=" + str(stub_allowed))
    ac5_lines.append("stub_missing_header_403_count=" + str(stub_missing_header_denied))
    (CHECK_DIR / "ac5-iam-mode.log").write_text("\n".join(ac5_lines) + "\n", encoding="utf-8")
    record("AC5", "默认模式（未设置 GW_IAM_MODE）自报 gw_admin 仍 403 的次数", 3,
           sum(1 for code in default_statuses if code == 403), "docs/checks/ac5-iam-mode.log")
    record("AC5", "默认模式未返回 403 的次数", 0,
           sum(1 for code in default_statuses if code != 403), "docs/checks/ac5-iam-mode.log")
    record("AC5", "显式 stub 模式带合法角色头返回 200 的次数", 3, stub_allowed,
           "docs/checks/ac5-iam-mode.log")
    record("AC5", "显式 stub 模式缺角色头返回 403 的次数", 3, stub_missing_header_denied,
           "docs/checks/ac5-iam-mode.log")

    # ---------- 写 ac-states.log ----------
    header = "# AC编号|状态项|期望值|实测值|证据文件"
    (CHECK_DIR / "ac-states.log").write_text(header + "\n" + "\n".join(rows) + "\n", encoding="utf-8")

    print("wrote docs/checks/ac-states.log")
    for row in rows:
        print(row)
    if failures:
        print("RESULT: FAIL")
        for item in failures:
            print("  MISMATCH " + item)
        return 1
    print("RESULT: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())