"""可替换的用量计数器抽象。

默认实现读 Redis（连接串只从环境变量读）；Redis 不可用时退回内存实现并在 README 说明。
"""

from .base import CounterValue, UsageCounter
from .factory import build_usage_counter
from .memory import InMemoryUsageCounter
from .redis_counter import RedisUsageCounter

__all__ = [
    "CounterValue",
    "InMemoryUsageCounter",
    "RedisUsageCounter",
    "UsageCounter",
    "build_usage_counter",
]