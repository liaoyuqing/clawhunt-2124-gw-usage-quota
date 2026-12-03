"""真 Redis 计数路径实测（连接串只从环境变量 GW_REDIS_URL 读取）。

步骤：
1) 用 probe 前缀写入一条计数（incr），
2) 读回并断言数值一致，
3) 用同一 RedisUsageCounter 枚举当日功能/模型，
4) 清理本次写入的所有键（前缀 probe:2124:），不留垃圾。

连接串、口令一律不打印、不落盘；仅在进程内存中使用。
连不上时如实输出 SKIPPED 并退出 0（交付不依赖真 Redis 可达）。
"""

from __future__ import annotations

import os
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.counters.base import CounterValue  # noqa: E402
from app.counters.redis_counter import RedisUsageCounter  # noqa: E402

PREFIX = "probe:2124:"
PROBE_DATE = date(2026, 3, 10)


def mask_url(raw: str) -> str:
    """只保留协议与是否带口令，绝不回显口令或主机。"""
    scheme = raw.split("://", 1)[0] if "://" in raw else "<unknown>"
    has_password = "@" in raw
    return scheme + "://<redacted> password=" + ("set" if has_password else "none")


def main() -> int:
    lines: list[str] = []
    raw = os.environ.get("GW_REDIS_URL", "").strip()
    if not raw:
        lines.append("GW_REDIS_URL 未设置")
        lines.append("status=SKIPPED")
        _write(lines)
        return 0
    lines.append("redis_url=" + mask_url(raw))
    try:
        import redis

        client = redis.Redis.from_url(raw, decode_responses=True,
                                      socket_connect_timeout=5, socket_timeout=5)
        pong = client.ping()
        info = client.info()
    except Exception as exc:
        lines.append("connect_error=" + type(exc).__name__)
        lines.append("status=SKIPPED")
        _write(lines)
        return 0

    lines.append("ping=" + str(pong))
    lines.append("redis_version=" + str(info.get("redis_version")))
    counter = RedisUsageCounter(client, PREFIX)
    keys_used: list[str] = [
        counter._features_key(PROBE_DATE),
        counter._models_key("doc_review", PROBE_DATE),
        counter._counter_key("doc_review", "m-nova-mini", PROBE_DATE),
    ]
    try:
        client.delete(*keys_used)
        delta = CounterValue(calls=3, success_count=2, prompt_tokens=300,
                             completion_tokens=120, cost_fen=45)
        counter.incr("doc_review", "m-nova-mini", PROBE_DATE, delta)
        counter.incr("doc_review", "m-nova-mini", PROBE_DATE, delta)
        value = counter.fetch("doc_review", "m-nova-mini", PROBE_DATE)
        features = sorted(counter.features(PROBE_DATE))
        models = sorted(counter.models("doc_review", PROBE_DATE))
        lines.append("written_calls=" + str(value.calls if value else None))
        lines.append("written_cost_fen=" + str(value.cost_fen if value else None))
        lines.append("features=" + ",".join(features))
        lines.append("models=" + ",".join(models))
        ok = (value is not None and value.calls == 6 and value.success_count == 4
              and value.cost_fen == 90 and features == ["doc_review"]
              and models == ["m-nova-mini"])
        lines.append("counter_roundtrip_ok=" + str(ok))
        lines.append("status=" + ("PASS" if ok else "FAIL"))
        code = 0 if ok else 1
    finally:
        client.delete(*keys_used)
        left = sum(1 for key in client.scan_iter(match=PREFIX + "*"))
        lines.append("residual_keys_after_cleanup=" + str(left))
    _write(lines)
    return code


def _write(lines: list[str]) -> None:
    out_dir = ROOT / "docs" / "checks"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "redis-probe.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    with __import__("contextlib").suppress(AttributeError, ValueError):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print("\n".join(lines))


if __name__ == "__main__":
    raise SystemExit(main())