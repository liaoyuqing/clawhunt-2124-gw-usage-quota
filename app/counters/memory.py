"""内存计数器实现（默认回退实现，也用于测试）。"""

from __future__ import annotations

from datetime import date

from .base import CounterValue


class InMemoryUsageCounter:
    """把实时计数放在进程内存里；进程重启即丢失，仅作为 Redis 不可用时的回退。"""

    name = "memory"

    def __init__(self) -> None:
        self._data: dict[tuple[str, str, date], CounterValue] = {}

    def features(self, on_date: date) -> set[str]:
        return {feature for feature, _model, day in self._data if day == on_date}

    def models(self, feature_code: str, on_date: date) -> set[str]:
        return {
            model
            for feature, model, day in self._data
            if feature == feature_code and day == on_date
        }

    def fetch(self, feature_code: str, model_id: str, on_date: date) -> CounterValue | None:
        return self._data.get((feature_code, model_id, on_date))

    def incr(self, feature_code: str, model_id: str, on_date: date, delta: CounterValue) -> None:
        key = (feature_code, model_id, on_date)
        current = self._data.get(key, CounterValue())
        self._data[key] = CounterValue(
            calls=current.calls + delta.calls,
            success_count=current.success_count + delta.success_count,
            prompt_tokens=current.prompt_tokens + delta.prompt_tokens,
            completion_tokens=current.completion_tokens + delta.completion_tokens,
            cost_fen=current.cost_fen + delta.cost_fen,
        )