"""用量与配额的读取与聚合逻辑。

数据来源（来自需求）：
- 历史日期（早于当天）从 gw_usage_daily 表读取。
- 当天数据从实时计数器（默认 Redis）读取。

聚合口径：
- summary 按 feature_code 聚合；可再按 model_id 过滤。
- daily 按日聚合；区间内每一天都出一条记录，缺数据的天数补 0。
- quotas/status 按功能的当前周期汇总已用量，并与配额上限算使用比例。

金额口径：cost_fen / limit_cost_fen 全程是整数分，不做任何除法。
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from ..config import Settings
from ..counters.base import CounterValue, UsageCounter
from ..db_models import GwFeatureQuota, GwUsageDaily
from ..schemas import (
    DailyUsageItem,
    DailyUsageResponse,
    FeatureUsage,
    QuotaStatusItem,
    QuotaStatusResponse,
    UsageSummaryResponse,
    UsageTotals,
)
from .range import DateRange


@dataclass
class _Bucket:
    """聚合桶：把散落的（日期, 功能, 模型）行汇总成按功能/按日的数值。"""

    calls: int = 0
    success_count: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_fen: int = 0

    def add(self, other: _Bucket) -> None:
        self.calls += other.calls
        self.success_count += other.success_count
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.cost_fen += other.cost_fen

    @classmethod
    def from_counter(cls, value: CounterValue) -> _Bucket:
        return cls(
            calls=value.calls,
            success_count=value.success_count,
            prompt_tokens=value.prompt_tokens,
            completion_tokens=value.completion_tokens,
            cost_fen=value.cost_fen,
        )


@dataclass
class _Row:
    """一行原始数据。"""

    stat_date: date
    feature_code: str
    model_id: str
    calls: int
    success_count: int
    prompt_tokens: int
    completion_tokens: int
    cost_fen: int


def _success_rate(calls: int, success_count: int) -> float:
    """成功率（比率，非金额）。无调用时返回 0.0。"""
    if calls <= 0:
        return 0.0
    return round(success_count / calls, 4)


def _ratio(used: int, limit: int) -> float:
    """使用比例（比率，非金额）。上限为 0 时返回 0.0。"""
    if limit <= 0:
        return 0.0
    return round(used / limit, 4)


def _shift_month(moment: datetime, months: int) -> datetime:
    """把时间往前推若干月；目标月没有该日时取该月最后一天。"""
    month_index = moment.month - 1 + months
    year = moment.year + month_index // 12
    month = month_index % 12 + 1
    day = moment.day
    while True:
        try:
            return moment.replace(year=year, month=month, day=day)
        except ValueError:
            day -= 1


def _period_start(reset_at: datetime, period_type: str) -> datetime:
    """按周期类型推算当前周期的起始时刻。"""
    kind = (period_type or "daily").strip().lower()
    if kind == "hourly":
        return reset_at - timedelta(hours=1)
    if kind == "weekly":
        return reset_at - timedelta(days=7)
    if kind == "monthly":
        return _shift_month(reset_at, -1)
    return reset_at - timedelta(days=1)


class UsageService:
    """只读查询服务。所有公开方法都不写库。"""

    def __init__(self, session: Session, counter: UsageCounter, settings: Settings,
                 data_source: str, today_provider: Callable[[], date] | None = None) -> None:
        self._session = session
        self._counter = counter
        self._settings = settings
        self._data_source = data_source
        self._today_provider = today_provider or (lambda: datetime.now(UTC).date())

    @property
    def data_source(self) -> str:
        """实时计数来源标记（redis / memory:...）。"""
        return self._data_source

    def today(self) -> date:
        """当天日期（UTC）。注入 today_provider 便于测试确定性。"""
        return self._today_provider()

    # ---------- 数据读取 ----------

    def _history_rows(self, start: date, end: date, feature_code: str | None,
                      model_id: str | None, org_id: str | None, site_id: str | None) -> list[_Row]:
        """从 gw_usage_daily 读历史区间（闭区间）。"""
        if start > end:
            return []
        stmt: Select = select(
            GwUsageDaily.feature_code,
            GwUsageDaily.model_id,
            GwUsageDaily.stat_date,
            func.sum(GwUsageDaily.calls).label("calls"),
            func.sum(GwUsageDaily.success_count).label("success_count"),
            func.sum(GwUsageDaily.prompt_tokens).label("prompt_tokens"),
            func.sum(GwUsageDaily.completion_tokens).label("completion_tokens"),
            func.sum(GwUsageDaily.cost_fen).label("cost_fen"),
        ).where(
            GwUsageDaily.deleted_at.is_(None),
            GwUsageDaily.stat_date >= start,
            GwUsageDaily.stat_date <= end,
        )
        if feature_code:
            stmt = stmt.where(GwUsageDaily.feature_code == feature_code)
        if model_id:
            stmt = stmt.where(GwUsageDaily.model_id == model_id)
        if self._settings.scope_by_org:
            if org_id:
                stmt = stmt.where(GwUsageDaily.org_id == org_id)
            if site_id:
                stmt = stmt.where(GwUsageDaily.site_id == site_id)
        stmt = stmt.group_by(GwUsageDaily.feature_code, GwUsageDaily.model_id, GwUsageDaily.stat_date)
        return [
            _Row(
                stat_date=row.stat_date,
                feature_code=row.feature_code,
                model_id=row.model_id,
                calls=int(row.calls or 0),
                success_count=int(row.success_count or 0),
                prompt_tokens=int(row.prompt_tokens or 0),
                completion_tokens=int(row.completion_tokens or 0),
                cost_fen=int(row.cost_fen or 0),
            )
            for row in self._session.execute(stmt)
        ]

    def _today_rows(self, today: date, feature_code: str | None, model_id: str | None) -> list[_Row]:
        """从实时计数器读当天的行。"""
        rows: list[_Row] = []
        for feature in sorted(self._counter.features(today)):
            if feature_code and feature != feature_code:
                continue
            for model in sorted(self._counter.models(feature, today)):
                if model_id and model != model_id:
                    continue
                value = self._counter.fetch(feature, model, today)
                if value is None:
                    continue
                rows.append(_Row(
                    stat_date=today,
                    feature_code=feature,
                    model_id=model,
                    calls=value.calls,
                    success_count=value.success_count,
                    prompt_tokens=value.prompt_tokens,
                    completion_tokens=value.completion_tokens,
                    cost_fen=value.cost_fen,
                ))
        return rows

    def _collect_rows(self, span: DateRange, feature_code: str | None, model_id: str | None,
                      org_id: str | None, site_id: str | None) -> list[_Row]:
        """合并历史表与当天实时计数。历史部分截止到昨天，当天部分来自计数器。"""
        today = self.today()
        history_end = min(span.end, today - timedelta(days=1))
        rows = self._history_rows(span.start, history_end, feature_code, model_id, org_id, site_id)
        if span.start <= today <= span.end:
            rows.extend(self._today_rows(today, feature_code, model_id))
        return rows

    # ---------- 对外接口 ----------

    def summary(self, span: DateRange, feature_code: str | None, model_id: str | None,
                org_id: str | None = None, site_id: str | None = None) -> UsageSummaryResponse:
        """按功能汇总区间内用量。"""
        rows = self._collect_rows(span, feature_code, model_id, org_id, site_id)
        buckets: dict[str, _Bucket] = defaultdict(_Bucket)
        for row in rows:
            buckets[row.feature_code].add(_Bucket(
                calls=row.calls,
                success_count=row.success_count,
                prompt_tokens=row.prompt_tokens,
                completion_tokens=row.completion_tokens,
                cost_fen=row.cost_fen,
            ))
        features = [
            FeatureUsage(
                feature_code=code,
                calls=bucket.calls,
                success_rate=_success_rate(bucket.calls, bucket.success_count),
                prompt_tokens=bucket.prompt_tokens,
                completion_tokens=bucket.completion_tokens,
                cost_fen=bucket.cost_fen,
            )
            for code, bucket in sorted(buckets.items())
        ]
        total = _Bucket()
        for bucket in buckets.values():
            total.add(bucket)
        return UsageSummaryResponse(
            range_from=span.start,
            range_to=span.end,
            feature_code=feature_code,
            model_id=model_id,
            features=features,
            totals=UsageTotals(
                calls=total.calls,
                success_rate=_success_rate(total.calls, total.success_count),
                prompt_tokens=total.prompt_tokens,
                completion_tokens=total.completion_tokens,
                cost_fen=total.cost_fen,
            ),
            data_source=self._data_source,
        )

    def daily(self, span: DateRange, feature_code: str | None, org_id: str | None = None,
              site_id: str | None = None) -> DailyUsageResponse:
        """按日序列；区间内每一天都有一条记录，缺数据补 0。"""
        rows = self._collect_rows(span, feature_code, None, org_id, site_id)
        by_day: dict[date, _Bucket] = defaultdict(_Bucket)
        for row in rows:
            by_day[row.stat_date].add(_Bucket(
                calls=row.calls,
                success_count=row.success_count,
                prompt_tokens=row.prompt_tokens,
                completion_tokens=row.completion_tokens,
                cost_fen=row.cost_fen,
            ))
        items: list[DailyUsageItem] = []
        for day in span.dates():
            bucket = by_day.get(day, _Bucket())
            items.append(DailyUsageItem(
                stat_date=day,
                calls=bucket.calls,
                success_rate=_success_rate(bucket.calls, bucket.success_count),
                prompt_tokens=bucket.prompt_tokens,
                completion_tokens=bucket.completion_tokens,
                cost_fen=bucket.cost_fen,
            ))
        return DailyUsageResponse(
            range_from=span.start,
            range_to=span.end,
            feature_code=feature_code,
            daily=items,
            data_source=self._data_source,
        )

    def quota_status(self, org_id: str | None = None, site_id: str | None = None) -> QuotaStatusResponse:
        """每个功能当前周期的配额状态。"""
        today = self.today()
        stmt = select(GwFeatureQuota).where(GwFeatureQuota.deleted_at.is_(None))
        if self._settings.scope_by_org:
            if org_id:
                stmt = stmt.where(GwFeatureQuota.org_id == org_id)
            if site_id:
                stmt = stmt.where(GwFeatureQuota.site_id == site_id)
        stmt = stmt.order_by(GwFeatureQuota.feature_code)
        quotas = list(self._session.execute(stmt).scalars())

        items: list[QuotaStatusItem] = []
        for quota in quotas:
            reset_at = quota.reset_at
            if reset_at.tzinfo is None:
                reset_at = reset_at.replace(tzinfo=UTC)
            period_start = _period_start(reset_at, quota.period_type)
            used_calls, used_cost_fen = self._period_usage(quota.feature_code, period_start, today, org_id, site_id)
            calls_ratio = _ratio(used_calls, quota.limit_calls)
            spend_ratio = _ratio(used_cost_fen, quota.limit_cost_fen)
            items.append(QuotaStatusItem(
                feature_code=quota.feature_code,
                period_type=quota.period_type,
                period_start=period_start,
                reset_at=reset_at,
                used_calls=used_calls,
                limit_calls=quota.limit_calls,
                used_cost_fen=used_cost_fen,
                limit_cost_fen=quota.limit_cost_fen,
                calls_ratio=calls_ratio,
                spend_ratio=spend_ratio,
                usage_ratio=max(calls_ratio, spend_ratio),
                over_limit=quota.limit_calls > 0 and used_calls > quota.limit_calls,
            ))
        return QuotaStatusResponse(quotas=items, data_source=self._data_source)

    def _period_usage(self, feature_code: str, period_start: datetime, today: date,
                      org_id: str | None = None, site_id: str | None = None) -> tuple[int, int]:
        """当前周期已用量：历史日期取 gw_usage_daily，当天取实时计数器。"""
        start_day = period_start.date()
        history_end = min(today - timedelta(days=1), today)
        calls = 0
        cost_fen = 0
        if start_day <= history_end:
            rows = self._history_rows(start_day, history_end, feature_code, None, org_id, site_id)
            for row in rows:
                calls += row.calls
                cost_fen += row.cost_fen
        if start_day <= today:
            for row in self._today_rows(today, feature_code, None):
                calls += row.calls
                cost_fen += row.cost_fen
        return calls, cost_fen