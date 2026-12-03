"""Redis 计数器实现（默认实现）。

键位约定（前缀由环境变量 GW_REDIS_KEY_PREFIX 指定）：
- {prefix}features:{date}            SET，当日出现过的功能
- {prefix}{feature}:models:{date}     SET，当日该功能下出现过的模型
- {prefix}{feature}:{model}:{date}    HASH，当日该功能该模型的计数（字段名见 CounterValue）
"""

from __future__ import annotations

from datetime import date
from typing import Any

from .base import CounterValue


class RedisUsageCounter:
    """基于 redis-py 的实时计数读取器。连接串由调用方从环境变量读出后传入。"""

    name = "redis"

    def __init__(self, client: Any, prefix: str = "gw:usage:") -> None:
        self._client = client
        self._prefix = prefix

    def _features_key(self, on_date: date) -> str:
        return f"{self._prefix}features:{on_date.isoformat()}"

    def _models_key(self, feature_code: str, on_date: date) -> str:
        return f"{self._prefix}{feature_code}:models:{on_date.isoformat()}"

    def _counter_key(self, feature_code: str, model_id: str, on_date: date) -> str:
        return f"{self._prefix}{feature_code}:{model_id}:{on_date.isoformat()}"

    def features(self, on_date: date) -> set[str]:
        members = self._client.smembers(self._features_key(on_date))
        return {str(item) for item in (members or [])}

    def models(self, feature_code: str, on_date: date) -> set[str]:
        members = self._client.smembers(self._models_key(feature_code, on_date))
        return {str(item) for item in (members or [])}

    def fetch(self, feature_code: str, model_id: str, on_date: date) -> CounterValue | None:
        raw = self._client.hgetall(self._counter_key(feature_code, model_id, on_date))
        if not raw:
            return None
        return CounterValue(
            calls=int(raw.get("calls", 0)),
            success_count=int(raw.get("success_count", 0)),
            prompt_tokens=int(raw.get("prompt_tokens", 0)),
            completion_tokens=int(raw.get("completion_tokens", 0)),
            cost_fen=int(raw.get("cost_fen", 0)),
        )

    def incr(self, feature_code: str, model_id: str, on_date: date, delta: CounterValue) -> None:
        key = self._counter_key(feature_code, model_id, on_date)
        pipe = self._client.pipeline()
        for field_name, value in delta.to_dict().items():
            pipe.hincrby(key, field_name, value)
        pipe.sadd(self._features_key(on_date), feature_code)
        pipe.sadd(self._models_key(feature_code, on_date), model_id)
        pipe.execute()