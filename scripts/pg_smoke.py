"""在真实 PostgreSQL 16 上跑一遍三接口冒烟（连接串只从环境变量 GW_DATABASE_URL 读取）。

步骤：建表（幂等）-> 清空 -> 灌入与单测同口径的虚构数据 -> 用 TestClient 打三个接口 ->
断言 AC1/AC2/AC3/AC4 的关键行为 -> 落盘 docs/checks/pg-smoke.log。

不打印、不落盘连接串；未设置 GW_DATABASE_URL 时输出 SKIPPED 并退出 0。
"""

from __future__ import annotations

import contextlib
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, delete, text  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.config import Settings  # noqa: E402
from app.counters.memory import InMemoryUsageCounter  # noqa: E402
from app.db_models import Base, GwFeatureQuota, GwUsageDaily  # noqa: E402
from app.main import create_app  # noqa: E402
from scripts._harness import (  # noqa: E402
    ADMIN_HEADERS,
    FIXED_TODAY,
    HISTORY_ROWS,
    ORG_ID,
    QUOTA_ROWS,
    SITE_ID,
    SUPERVISOR_HEADERS,
    TODAY_COUNTER,
)


def main() -> int:
    lines: list[str] = []
    raw = os.environ.get("GW_DATABASE_URL", "").strip()
    if not raw:
        lines.append("GW_DATABASE_URL 未设置")
        lines.append("status=SKIPPED")
        _write(lines)
        return 0

    engine = create_engine(raw, future=True)
    with engine.connect() as conn:
        version = conn.execute(text("select version()")).scalar_one()
    lines.append("server=" + str(version).split(",")[0])
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False, class_=Session)
    with factory() as session:
        session.execute(delete(GwUsageDaily))
        session.execute(delete(GwFeatureQuota))
        for stat_date, feature, model, calls, success, prompt, completion, cost_fen in HISTORY_ROWS:
            session.add(GwUsageDaily(
                org_id=ORG_ID, site_id=SITE_ID, feature_code=feature, model_id=model,
                stat_date=stat_date, calls=calls, success_count=success,
                prompt_tokens=prompt, completion_tokens=completion, cost_fen=cost_fen,
            ))
        for feature, period_type, limit_calls, limit_cost_fen, reset_at in QUOTA_ROWS:
            session.add(GwFeatureQuota(
                org_id=ORG_ID, site_id=SITE_ID, feature_code=feature, period_type=period_type,
                limit_calls=limit_calls, limit_cost_fen=limit_cost_fen, reset_at=reset_at,
            ))
        session.commit()
    lines.append("rows_inserted=" + str(len(HISTORY_ROWS) + len(QUOTA_ROWS)))

    settings = Settings(
        database_url=raw, redis_url=None, redis_key_prefix="gw:usage:",
        max_range_days=92, default_window_days=30, role_header="X-GW-Roles",
        allow_counter_fallback=True, scope_by_org=False,
    )
    counter = InMemoryUsageCounter()
    for feature, model, value in TODAY_COUNTER:
        counter.incr(feature, model, FIXED_TODAY, value)
    application = create_app(settings=settings, create_tables=False, counter=counter,
                              today_provider=lambda: FIXED_TODAY)
    application.state.session_factory = factory
    client = TestClient(application)

    checks: list[tuple[str, bool]] = []

    res = client.get("/api/gw/usage/summary",
                     params={"from": "2026-03-01", "to": "2026-03-10"}, headers=ADMIN_HEADERS)
    body = res.json()
    lines.append("summary_status=" + str(res.status_code))
    lines.append("summary_totals_calls=" + str(body["totals"]["calls"]))
    lines.append("summary_totals_cost_fen=" + str(body["totals"]["cost_fen"]))
    checks.append(("summary_200", res.status_code == 200))
    checks.append(("summary_calls_150", body["totals"]["calls"] == 150))
    checks.append(("summary_cost_fen_1177", body["totals"]["cost_fen"] == 1177))

    res = client.get("/api/gw/usage/daily",
                     params={"from": "2026-03-01", "to": "2026-03-10"}, headers=ADMIN_HEADERS)
    daily = {item["stat_date"]: item for item in res.json()["daily"]}
    empty_ok = all(daily[day]["calls"] == 0 and daily[day]["cost_fen"] == 0
                   for day in ("2026-03-05", "2026-03-08"))
    lines.append("daily_items=" + str(len(daily)))
    lines.append("daily_empty_days_zero=" + str(empty_ok))
    checks.append(("daily_10_items", len(daily) == 10))
    checks.append(("daily_zero_fill", empty_ok))

    res = client.get("/api/gw/usage/summary",
                     params={"from": "2026-01-01", "to": "2026-04-03"}, headers=ADMIN_HEADERS)
    lines.append("range_93_status=" + str(res.status_code))
    checks.append(("range_93_400", res.status_code == 400))

    res = client.get("/api/gw/quotas/status", headers=ADMIN_HEADERS)
    quotas = {item["feature_code"]: item for item in res.json()["quotas"]}
    money_all_int = all(
        isinstance(item[key], int)
        for item in quotas.values()
        for key in ("used_cost_fen", "limit_cost_fen")
    )
    lines.append("quota_features=" + ",".join(sorted(quotas)))
    lines.append("quota_over_limit_voice=" + str(quotas["voice_transcribe"]["over_limit"]))
    checks.append(("quota_money_int", money_all_int))
    checks.append(("quota_over_limit", quotas["voice_transcribe"]["over_limit"] is True))

    denied = [
        client.get(url, params=params, headers={"X-GW-Roles": role}).status_code
        for role in ("sales_rep", "member", "auditor")
        for url, params in (
            ("/api/gw/usage/summary", {"from": "2026-03-01", "to": "2026-03-10"}),
            ("/api/gw/usage/daily", {"from": "2026-03-01", "to": "2026-03-10"}),
            ("/api/gw/quotas/status", {}),
        )
    ]
    lines.append("denied_statuses=" + ",".join(str(code) for code in denied))
    checks.append(("denied_all_403", all(code == 403 for code in denied)))

    allowed = [
        client.get(url, params=params, headers=headers).status_code
        for headers in (ADMIN_HEADERS, SUPERVISOR_HEADERS)
        for url, params in (
            ("/api/gw/usage/summary", {"from": "2026-03-01", "to": "2026-03-10"}),
            ("/api/gw/usage/daily", {"from": "2026-03-01", "to": "2026-03-10"}),
            ("/api/gw/quotas/status", {}),
        )
    ]
    lines.append("allowed_statuses=" + ",".join(str(code) for code in allowed))
    checks.append(("allowed_all_200", all(code == 200 for code in allowed)))

    with factory() as session:
        session.execute(delete(GwUsageDaily))
        session.execute(delete(GwFeatureQuota))
        session.commit()

    failed = [name for name, ok in checks if not ok]
    lines.append("checks_total=" + str(len(checks)))
    lines.append("checks_failed=" + str(len(failed)))
    for name in failed:
        lines.append("  failed=" + name)
    lines.append("status=" + ("PASS" if not failed else "FAIL"))
    _write(lines)
    return 0 if not failed else 1


def _write(lines: list[str]) -> None:
    out_dir = ROOT / "docs" / "checks"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "pg-smoke.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    with contextlib.suppress(AttributeError, ValueError):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print("\n".join(lines))


if __name__ == "__main__":
    raise SystemExit(main())