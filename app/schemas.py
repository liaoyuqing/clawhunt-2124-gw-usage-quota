"""Pydantic 响应模型（OpenAPI 文档即由此生成）。

金额约定：所有金额字段一律是整数分（cost_fen / limit_cost_fen），
模型层用 strict=True 锁定为 int，响应中不可能出现浮点金额。
比率字段（success_rate / usage_ratio 等）是比例不是金额，用 float 并保留 4 位小数。
"""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    """禁止字段被静默强转，便于在响应层锁死整数金额。"""

    model_config = ConfigDict(extra="forbid", protected_namespaces=())


class UsageTotals(StrictModel):
    """用量汇总（按功能或整体）。金额字段是整数分。"""

    calls: int = Field(ge=0, description="调用次数")
    success_rate: float = Field(ge=0.0, le=1.0, description="成功率（比率，非金额）")
    prompt_tokens: int = Field(ge=0, description="输入 token 数")
    completion_tokens: int = Field(ge=0, description="输出 token 数")
    cost_fen: int = Field(ge=0, description="费用，整数分")


class FeatureUsage(StrictModel):
    """单个功能的区间内用量汇总。"""

    feature_code: str = Field(description="功能编码")
    calls: int = Field(ge=0)
    success_rate: float = Field(ge=0.0, le=1.0)
    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)
    cost_fen: int = Field(ge=0, description="费用，整数分")


class UsageSummaryResponse(StrictModel):
    """GET /api/gw/usage/summary 的响应体。"""

    range_from: date = Field(description="区间起始日（含）")
    range_to: date = Field(description="区间结束日（含）")
    feature_code: str | None = Field(default=None, description="功能过滤条件，未传表示全部功能")
    model_id: str | None = Field(default=None, description="模型过滤条件，未传表示全部模型")
    features: list[FeatureUsage] = Field(description="按功能汇总的用量")
    totals: UsageTotals = Field(description="区间整体汇总")
    data_source: str = Field(description="实时计数来源标记（redis / memory 等）")


class DailyUsageItem(StrictModel):
    """某一天的用量；当天无调用时各数值均为 0（缺数据补 0）。"""


    stat_date: date = Field(description="统计日")
    calls: int = Field(ge=0)
    success_rate: float = Field(ge=0.0, le=1.0)
    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)
    cost_fen: int = Field(ge=0, description="费用，整数分")


class DailyUsageResponse(StrictModel):
    """GET /api/gw/usage/daily 的响应体。"""

    range_from: date
    range_to: date
    feature_code: str | None = Field(default=None)
    daily: list[DailyUsageItem] = Field(description="按日序列，区间内每一天都有条目，缺数据补 0")
    data_source: str = Field(description="实时计数来源标记（redis / memory 等）")


class QuotaStatusItem(StrictModel):
    """单个功能在当前周期的配额状态。"""

    feature_code: str
    period_type: str = Field(description="配额周期类型（daily / weekly / monthly 等）")
    period_start: datetime = Field(description="当前周期起始时刻")
    reset_at: datetime = Field(description="当前周期重置时刻")
    used_calls: int = Field(ge=0)
    limit_calls: int = Field(ge=0)
    used_cost_fen: int = Field(ge=0, description="当前周期已用费用，整数分")
    limit_cost_fen: int = Field(ge=0, description="当前周期费用上限，整数分")
    calls_ratio: float = Field(ge=0.0, description="调用量使用比例（比率，非金额）")
    spend_ratio: float = Field(ge=0.0, description="费用使用比例（比率，非金额）")
    usage_ratio: float = Field(ge=0.0, description="使用比例，取调用量与费用比例的较大者（比率，非金额）")
    over_limit: bool = Field(description="是否已超过上限")


class QuotaStatusResponse(StrictModel):
    """GET /api/gw/quotas/status 的响应体。"""

    quotas: list[QuotaStatusItem] = Field(description="每个功能的当前周期配额状态")
    data_source: str = Field(description="实时计数来源标记（redis / memory 等）")


class ErrorBody(StrictModel):
    """统一错误响应体。"""

    code: str
    message: str


class ErrorResponse(StrictModel):
    """统一错误响应包装。"""

    error: ErrorBody