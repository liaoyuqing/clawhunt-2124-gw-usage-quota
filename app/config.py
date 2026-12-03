"""运行期配置。

约定（来自需求「配置与密钥只从环境变量读取」）：
- 数据库连接串、Redis 连接串与口令一律只从环境变量读取，代码里不写死任何地址或口令。
- 本模块只用标准库 dataclass，不引入额外依赖。
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass

#: 区间允许的最大天数（需求：区间最长 92 天）
MAX_RANGE_DAYS = 92

#: 未指定 from/to 时默认回看的天数
DEFAULT_WINDOW_DAYS = 30


def _env_str(name: str, default: str | None = None) -> str | None:
    raw = os.environ.get(name)
    if raw is None:
        return default
    raw = raw.strip()
    return raw if raw else default


def _env_int(name: str, default: int) -> int:
    raw = _env_str(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = _env_str(name)
    if raw is None:
        return default
    return raw.lower() not in ("0", "false", "no", "off")


@dataclass(frozen=True)
class Settings:
    """一次性快照式配置对象。"""

    database_url: str
    redis_url: str | None
    redis_key_prefix: str
    max_range_days: int
    default_window_days: int
    role_header: str
    allow_counter_fallback: bool
    scope_by_org: bool

    @classmethod
    def from_env(cls) -> Settings:
        default_db = "sqlite+pysqlite:///" + os.path.join(tempfile.gettempdir(), "gw_usage_scratch.db")
        return cls(
            database_url=_env_str("GW_DATABASE_URL", default_db) or default_db,
            redis_url=_env_str("GW_REDIS_URL"),
            redis_key_prefix=_env_str("GW_REDIS_KEY_PREFIX", "gw:usage:") or "gw:usage:",
            max_range_days=_env_int("GW_MAX_RANGE_DAYS", MAX_RANGE_DAYS),
            default_window_days=_env_int("GW_DEFAULT_WINDOW_DAYS", DEFAULT_WINDOW_DAYS),
            role_header=_env_str("GW_ROLE_HEADER", "X-GW-Roles") or "X-GW-Roles",
            allow_counter_fallback=_env_bool("GW_ALLOW_COUNTER_FALLBACK", True),
            scope_by_org=_env_bool("GW_SCOPE_BY_ORG", False),
        )