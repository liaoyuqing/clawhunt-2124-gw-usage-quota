"""计数器抽象的协议与值对象。

数据来源约定（写方由网关调用链维护）：
- 计数粒度是（功能 feature_code, 模型 model_id, 日期）。
- 计数器以 Redis Hash 存放当日增量，Hash 字段为 calls / success_count / prompt_tokens / completion_tokens / cost_fen。
- 计数器同时维护当日的功能集合与每功能下的模型集合，便于读方枚举当日出现的功能与模型。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Protocol, runtime_checkable


@dataclass(frozen=True)
class CounterValue:
    """某一（功能, 模型, 日期）的实时计数快照。金额字段同样是整数分。"""

    calls: int = 0
    success_count: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_fen: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "calls": self.calls,
            "success_count": self.success_count,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "cost_fen": self.cost_fen,
        }


@runtime_checkable
class UsageCounter(Protocol):
    """计数器接口；换实现（内存 / Redis / 其它中间件）不影响上层服务。"""

    name: str

    def features(self, on_date: date) -> set[str]:
        """返回某日出现过的功能集合。"""

    def models(self, feature_code: str, on_date: date) -> set[str]:
        """返回某日某功能下出现过的模型集合。"""

    def fetch(self, feature_code: str, model_id: str, on_date: date) -> CounterValue | None:
        """读取某日某功能某模型的实时计数；无数据时返回 None。"""

    def incr(self, feature_code: str, model_id: str, on_date: date, delta: CounterValue) -> None:
        """累加实时计数（供测试与联调使用）。"""