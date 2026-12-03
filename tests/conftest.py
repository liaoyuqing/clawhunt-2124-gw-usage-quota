"""测试夹具：一个固定「当天」的内存计数��� + 临时数据库 + 虚构用量数据。

数据全部是虚构的，不含任何真实个人信息或企业信息。
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.counters.base import CounterValue
from app.counters.memory import InMemoryUsageCounter
from app.db_models import Base, GwFeatureQuota, GwUsageDaily
from app.main import create_app

#: 本套用例显式启用「请求头角色桩」；应用默认是 fail-closed（未设置即全部 403），
#: 这里必须 opt-in，否则 AC1–AC4 的授权路径无法在测试里复现。
os.environ.setdefault("GW_IAM_MODE", "stub")

#: 测试里固定的「当天」，保证用例确定性
FIXED_TODAY = date(2026, 3, 10)

ORG_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")
SITE_ID = uuid.UUID("22222222-2222-4222-8222-222222222222")

#: 允许读取的角色
READ_ROLES = ("gw_admin", "ops_supervisor")

#: 无权读取的角色
DENIED_ROLES = ("sales_rep", "member", "auditor")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """清掉可能影响角色判定与计数器选择的环境变量。"""
    for key in ("GW_READ_ROLES", "GW_ROLE_HEADER", "GW_REDIS_URL", "GW_SCOPE_BY_ORG"):
        monkeypatch.delenv(key, raising=False)


def _row(stat_date: date, feature: str, model: str, calls: int, success: int,
         prompt: int, completion: int, cost_fen: int) -> dict:
    """构造一行历史用量。金额一律整数分。"""
    return {
        "org_id": ORG_ID,
        "site_id": SITE_ID,
        "feature_code": feature,
        "model_id": model,
        "stat_date": stat_date,
        "calls": calls,
        "success_count": success,
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "cost_fen": cost_fen,
    }


#: 固定的历史用量数据。2026-03-05 与 2026-03-08 故意没有数据（零填充目标）。
HISTORY_ROWS = [
    _row(date(2026, 3, 1), "doc_review", "m-nova-mini", 10, 9, 1200, 300, 120),
    _row(date(2026, 3, 2), "doc_review", "m-nova-mini", 20, 18, 2400, 700, 240),
    _row(date(2026, 3, 3), "doc_review", "m-nova-pro", 5, 5, 500, 150, 90),
    _row(date(2026, 3, 4), "chat_summary", "m-nova-mini", 30, 24, 3000, 1800, 300),
    _row(date(2026, 3, 6), "chat_summary", "m-nova-mini", 12, 12, 1500, 900, 150),
    _row(date(2026, 3, 7), "embedding", "m-nova-mini", 50, 50, 800, 0, 60),
    _row(date(2026, 3, 9), "embedding", "m-nova-mini", 8, 6, 100, 0, 12),
]


#: 当天（FIXED_TODAY）的实时计数，只存在于计数器里，不落历史表。
TODAY_COUNTER = [
    ("doc_review", "m-nova-mini", CounterValue(calls=4, success_count=3, prompt_tokens=400,
                                          completion_tokens=100, cost_fen=40)),
    ("chat_summary", "m-nova-mini", CounterValue(calls=6, success_count=6, prompt_tokens=700,
                                            completion_tokens=400, cost_fen=70)),
    ("voice_transcribe", "m-nova-mini", CounterValue(calls=5, success_count=4, prompt_tokens=900,
                                                completion_tokens=200, cost_fen=95)),
]


#: 配额配置（limit_calls / limit_cost_fen 都是整数）。
QUOTA_ROWS = [
    ("doc_review", "daily", 100, 10_000, datetime(2026, 3, 11, 0, 0, tzinfo=UTC)),
    ("chat_summary", "daily", 50, 5_000, datetime(2026, 3, 11, 0, 0, tzinfo=UTC)),
    ("embedding", "monthly", 100, 1_000, datetime(2026, 4, 1, 0, 0, tzinfo=UTC)),
    ("voice_transcribe", "daily", 3, 300, datetime(2026, 3, 11, 0, 0, tzinfo=UTC)),
]


@pytest.fixture()
def db_session_factory(tmp_path: Path):
    """建一个临时 SQLite 库并灌入虚构数据，返回会话工厂。"""
    db_path = tmp_path / "gw_usage_test.db"
    engine = create_engine(f"sqlite+pysqlite:///{db_path.as_posix()}", future=True,
                           connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False, class_=Session)
    with factory() as session:
        for payload in HISTORY_ROWS:
            session.add(GwUsageDaily(**payload))
        for feature, period_type, limit_calls, limit_cost_fen, reset_at in QUOTA_ROWS:
            session.add(GwFeatureQuota(
                org_id=ORG_ID,
                site_id=SITE_ID,
                feature_code=feature,
                period_type=period_type,
                limit_calls=limit_calls,
                limit_cost_fen=limit_cost_fen,
                reset_at=reset_at,
            ))
        session.commit()
    yield factory
    engine.dispose()


@pytest.fixture()
def counter() -> InMemoryUsageCounter:
    """内存计数器，写入当天的实时计数。"""
    instance = InMemoryUsageCounter()
    for feature, model, value in TODAY_COUNTER:
        instance.incr(feature, model, FIXED_TODAY, value)
    return instance


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    """测试用配置：临时 SQLite，不连 Redis。"""
    db_path = (tmp_path / "gw_usage_test.db").as_posix()
    return Settings(
        database_url=f"sqlite+pysqlite:///{db_path}",
        redis_url=None,
        redis_key_prefix="test:gw:usage:",
        max_range_days=92,
        default_window_days=30,
        role_header="X-GW-Roles",
        allow_counter_fallback=True,
        scope_by_org=False,
    )


@pytest.fixture()
def client(settings: Settings, db_session_factory, counter) -> TestClient:
    """带夹具数据的测试客户端。"""
    application = create_app(settings=settings, create_tables=False, counter=counter,
                              today_provider=lambda: FIXED_TODAY)
    application.state.session_factory = db_session_factory
    with TestClient(application) as test_client:
        yield test_client


@pytest.fixture()
def admin_headers() -> dict[str, str]:
    """网关管理员角色的请求头。"""
    return {"X-GW-Roles": "gw_admin"}


@pytest.fixture()
def supervisor_headers() -> dict[str, str]:
    """运营主管角色的请求头。"""
    return {"X-GW-Roles": "ops_supervisor"}