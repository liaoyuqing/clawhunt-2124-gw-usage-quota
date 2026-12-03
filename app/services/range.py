"""查询区间的解析与校验。

规则（来自需求）：
- 区间最长 92 天，超出返回 400。
- from > to 返回 400。

错误一律抛 ApiError(400, ...)，由统一异常处理器转成响应。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from ..errors import ApiError


@dataclass(frozen=True)
class DateRange:
    """一个闭区间 [start, end]（按自然日）。"""

    start: date
    end: date

    @property
    def days(self) -> int:
        """区间包含的自然日天数（首尾都算）。"""
        return (self.end - self.start).days + 1

    def dates(self) -> list[date]:
        """展开成逐日列表。"""
        return [self.start + timedelta(days=offset) for offset in range(self.days)]

    def is_empty(self) -> bool:
        return self.start > self.end


def parse_range(from_value: date | None, to_value: date | None, today: date,
                max_range_days: int, default_window_days: int) -> DateRange:
    """解析并校验区间。

    - from/to 缺省时：to = today，from = today 往前 default_window_days - 1 天。
    - from > to → 400（INVALID_RANGE）。
    - 天数 > max_range_days → 400（RANGE_TOO_LONG）。
    """
    end = to_value if to_value is not None else today
    start = from_value if from_value is not None else end - timedelta(days=default_window_days - 1)
    if start > end:
        raise ApiError(
            400,
            "INVALID_RANGE",
            "查询区间的起始日不能晚于结束日",
            range_from=start.isoformat(),
            range_to=end.isoformat(),
        )
    span = (end - start).days + 1
    if span > max_range_days:
        raise ApiError(
            400,
            "RANGE_TOO_LONG",
            f"查询区间最长 {max_range_days} 天，当前请求 {span} 天",
            max_range_days=max_range_days,
            requested_days=span,
        )
    return DateRange(start=start, end=end)