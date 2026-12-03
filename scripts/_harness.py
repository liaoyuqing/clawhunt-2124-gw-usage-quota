"""验收检查用的应用夹具：虚构数据 + 固定当天 + 内存计数器。

与 tests/conftest.py 用同一套虚构数据口径（历史表 + 当天实时计数 + 配额配置）。
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, date, datetime
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.counters.base import CounterValue
from app.counters.memory import InMemoryUsageCounter
from app.db_models import Base, GwFeatureQuota, GwUsageDaily
from app.main import create_app

#: 验收脚本显式启用角色桩（应用默认 fail-closed）；AC5 会单独构造默认模式的应用做对照。
os.environ.setdefault("GW_IAM_MODE", "stub")

FIXED_TODAY = date(2026, 3, 10)
ORG_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")
SITE_ID = uuid.UUID("22222222-2222-4222-8222-222222222222")

HISTORY_ROWS = [
    (date(2026, 3, 1), "doc_review", "m-nova-mini", 10, 9, 1200, 300, 120),
    (date(2026, 3, 2), "doc_review", "m-nova-mini", 20, 18, 2400, 700, 240),
    (date(2026, 3, 3), "doc_review", "m-nova-pro", 5, 5, 500, 150, 90),
    (date(2026, 3, 4), "chat_summary", "m-nova-mini", 30, 24, 3000, 1800, 300),
    (date(2026, 3, 6), "chat_summary", "m-nova-mini", 12, 12, 1500, 900, 150),
    (date(2026, 3, 7), "embedding", "m-nova-mini", 50, 50, 800, 0, 60),
    (date(2026, 3, 9), "embedding", "m-nova-mini", 8, 6, 100, 0, 12),
]

TODAY_COUNTER = [
    ("doc_review", "m-nova-mini", CounterValue(calls=4, success_count=3, prompt_tokens=400,
                                          completion_tokens=100, cost_fen=40)),
    ("chat_summary", "m-nova-mini", CounterValue(calls=6, success_count=6, prompt_tokens=700,
                                            completion_tokens=400, cost_fen=70)),
    ("voice_transcribe", "m-nova-mini", CounterValue(calls=5, success_count=4, prompt_tokens=900,
                                                completion_tokens=200, cost_fen=95)),
]

QUOTA_ROWS = [
    ("doc_review", "daily", 100, 10_000, datetime(2026, 3, 11, 0, 0, tzinfo=UTC)),
    ("chat_summary", "daily", 50, 5_000, datetime(2026, 3, 11, 0, 0, tzinfo=UTC)),
    ("embedding", "monthly", 100, 1_000, datetime(2026, 4, 1, 0, 0, tzinfo=UTC)),
    ("voice_transcribe", "daily", 3, 300, datetime(2026, 3, 11, 0, 0, tzinfo=UTC)),
]

ADMIN_HEADERS = {"X-GW-Roles": "gw_admin"}
SUPERVISOR_HEADERS = {"X-GW-Roles": "ops_supervisor"}
DENIED_ROLES = ("sales_rep", "member", "auditor")


def build_harness(work_dir: Path, name: str = "gw_usage_checks") -> tuple[TestClient, dict]:
    """构造一个带虚构数据的测试客户端，返回（客户端, 应用状态）。

    name 用于区分同一目录下多次构造的库文件（例如默认 IAM 模式与 stub 模式的对照）。
    """
    db_path = (work_dir / f"{name}.db").as_posix()
    engine = create_engine(f"sqlite+pysqlite:///{db_path}", future=True,
                           connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False, class_=Session)
    with factory() as session:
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

    settings = Settings(
        database_url=f"sqlite+pysqlite:///{db_path}",
        redis_url=None,
        redis_key_prefix="check:gw:usage:",
        max_range_days=92,
        default_window_days=30,
        role_header="X-GW-Roles",
        allow_counter_fallback=True,
        scope_by_org=False,
    )
    counter = InMemoryUsageCounter()
    for feature, model, value in TODAY_COUNTER:
        counter.incr(feature, model, FIXED_TODAY, value)

    application = create_app(settings=settings, create_tables=False, counter=counter,
                              today_provider=lambda: FIXED_TODAY)
    application.state.session_factory = factory
    client = TestClient(application)
    return client, {"app": application, "engine": engine, "settings": settings}