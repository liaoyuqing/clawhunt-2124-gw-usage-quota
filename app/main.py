"""FastAPI 应用装配。

启动示例（连接串与口令只从环境变量读取）：
    set GW_DATABASE_URL=postgresql+psycopg://<user>:<password>@<host>:5432/<db>
    set GW_REDIS_URL=redis://:<password>@<host>:6379/5
    uvicorn app.main:app --host <bind-address> --port 8000

注意：OpenAPI 文档在 /docs 与 /openapi.json 上可读，无需登录。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import date

from fastapi import FastAPI

from .api.routes import router
from .config import Settings
from .counters.base import UsageCounter
from .counters.factory import build_usage_counter
from .db import build_engine, build_session_factory
from .db_models import Base
from .errors import ApiError, api_error_handler
from .security.iam import build_role_resolver

DESCRIPTION = (
    "会员空间平台 · 模型网关用量与配额查询接口（只读）。\n\n"
    "- /api/gw/usage/summary：区间内按功能汇总用量\n"
    "- /api/gw/usage/daily：按日序列，缺数据补 0\n"
    "- /api/gw/quotas/status：各功能当前周期配额状态\n\n"
    "金额字段一律是整数分（cost_fen），比率字段是 0~1 之间的比例。\n"
    "可读角色：网关管理员、运营主管；其它角色返回 403。"
)


def create_app(settings: Settings | None = None, create_tables: bool = False,
               counter: UsageCounter | None = None, today_provider: Callable[[], date] | None = None) -> FastAPI:
    """构造应用。

    create_tables=True 时按 SQLAlchemy 元数据建表（本地快速自测用）；
    counter / today_provider 供测试注入可替换的计数器实现与固定当天日期。
    """
    resolved = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        yield

    application = FastAPI(
        title="会员空间平台 · 网关用量与配额查询接口",
        version="1.0.0",
        description=DESCRIPTION,
        lifespan=lifespan,
    )
    application.add_exception_handler(ApiError, api_error_handler)

    engine = build_engine(resolved.database_url)
    if create_tables:
        Base.metadata.create_all(engine)
    if counter is None:
        counter, data_source = build_usage_counter(resolved)
    else:
        data_source = getattr(counter, "name", "injected")

    application.state.settings = resolved
    application.state.engine = engine
    application.state.session_factory = build_session_factory(engine)
    application.state.counter = counter
    application.state.data_source = data_source
    application.state.role_resolver = build_role_resolver()
    application.state.today_provider = today_provider

    application.include_router(router)

    @application.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, str]:
        """存活探针：返回实时计数来源标记，便于运维确认计数器后端。"""
        return {"status": "ok", "data_source": data_source}

    return application


app = create_app()