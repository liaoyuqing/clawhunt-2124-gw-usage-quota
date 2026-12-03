"""计数器工厂：默认读 Redis，不可用时按配置退回内存实现。"""

from __future__ import annotations

from ..config import Settings
from .base import UsageCounter
from .memory import InMemoryUsageCounter
from .redis_counter import RedisUsageCounter


def build_usage_counter(settings: Settings) -> tuple[UsageCounter, str]:
    """返回（计数器实例, 来源标记）。

    来源标记形如 redis / memory:no-redis-url / memory:fallback:<异常类型>，
    便于在接口响应与日志里如实说明数据来源；异常消息本身可能含连接串，故只取异常类型名。
    """
    if not settings.redis_url:
        return InMemoryUsageCounter(), "memory:no-redis-url"
    try:
        import redis  # 延迟导入：未装 redis 时也能起服务

        client = redis.Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=3,
            socket_timeout=3,
        )
        client.ping()
        return RedisUsageCounter(client, settings.redis_key_prefix), "redis"
    except Exception as exc:
        if not settings.allow_counter_fallback:
            raise
        return InMemoryUsageCounter(), "memory:fallback:" + type(exc).__name__