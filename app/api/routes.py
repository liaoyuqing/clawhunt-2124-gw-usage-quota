"""三个只读接口的路由定义。

1. GET /api/gw/usage/summary —— 区间内按功能汇总
2. GET /api/gw/usage/daily   —— 按日序列（缺数据补 0）
3. GET /api/gw/quotas/status —— 每个功能当前周期的配额状态

共用的入参校验放在 app.services.range.parse_range：
- 区间最长 92 天，超出 400；
- from > to 400。
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query

from ..config import Settings
from ..schemas import DailyUsageResponse, QuotaStatusResponse, UsageSummaryResponse
from ..security.iam import IdentityContext
from ..services.range import DateRange, parse_range
from ..services.usage_service import UsageService
from .dependencies import get_identity, get_settings, get_usage_service

router = APIRouter(prefix="/api/gw", tags=["网关用量与配额"])


def _resolve_span(settings: Settings, from_value: date | None, to_value: date | None,
                  today: date) -> DateRange:
    """校验并归一化查询区间。"""
    return parse_range(
        from_value,
        to_value,
        today=today,
        max_range_days=settings.max_range_days,
        default_window_days=settings.default_window_days,
    )


@router.get(
    "/usage/summary",
    response_model=UsageSummaryResponse,
    summary="按功能汇总区间用量",
    responses={400: {"description": "区间非法（超过 92 天或起始日晚于结束日）"}, 403: {"description": "角色无权读取"}},
)
def usage_summary(
    from_value: date | None = Query(default=None, alias="from", description="区间起始日（含），YYYY-MM-DD"),
    to_value: date | None = Query(default=None, alias="to", description="区间结束日（含），YYYY-MM-DD"),
    feature_code: str | None = Query(default=None, description="按功能编码过滤；不传表示全部功能"),
    model_id: str | None = Query(default=None, description="按模型过滤；不传表示全部模型"),
    identity: IdentityContext = Depends(get_identity),
    settings: Settings = Depends(get_settings),
    service: UsageService = Depends(get_usage_service),
) -> UsageSummaryResponse:
    """区间内按功能汇总 calls / success_rate / prompt_tokens / completion_tokens / cost_fen。"""
    span = _resolve_span(settings, from_value, to_value, service.today())
    return service.summary(span, feature_code, model_id, identity.org_id, identity.site_id)


@router.get(
    "/usage/daily",
    response_model=DailyUsageResponse,
    summary="按日返回用量序列",
    responses={400: {"description": "区间非法（超过 92 天或起始日晚于结束日）"}, 403: {"description": "角色无权读取"}},
)
def usage_daily(
    from_value: date | None = Query(default=None, alias="from", description="区间起始日（含），YYYY-MM-DD"),
    to_value: date | None = Query(default=None, alias="to", description="区间结束日（含），YYYY-MM-DD"),
    feature_code: str | None = Query(default=None, description="按功能编码过滤；不传表示全部功能合计"),
    identity: IdentityContext = Depends(get_identity),
    settings: Settings = Depends(get_settings),
    service: UsageService = Depends(get_usage_service),
) -> DailyUsageResponse:
    """按日序列；区间内每一天都有条目，没有数据的天数各数值为 0。"""
    span = _resolve_span(settings, from_value, to_value, service.today())
    return service.daily(span, feature_code, identity.org_id, identity.site_id)


@router.get(
    "/quotas/status",
    response_model=QuotaStatusResponse,
    summary="各功能当前周期配额状态",
    responses={403: {"description": "角色无权读取"}},
)
def quota_status(
    identity: IdentityContext = Depends(get_identity),
    service: UsageService = Depends(get_usage_service),
) -> QuotaStatusResponse:
    """每个功能当前周期的已用量、上限、使用比例与重置时刻。"""
    return service.quota_status(identity.org_id, identity.site_id)