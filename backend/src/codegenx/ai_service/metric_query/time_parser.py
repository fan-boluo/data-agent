"""时间语义解析：preset → [start, end)，纯标准库实现（docs/问答设计.md §3）。

规则：
  - 一律左闭右开；自然周以周一为起点；
  - 时区默认 Asia/Shanghai，Windows 缺少 tzdata 时回落固定 +08:00；
  - 同环比基期：yoy 取去年同区间（2/29 回退 2/28），mom/wow 取上一相邻周期。
"""

from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]

from codegenx.ai_service.metric_query.constants import ErrorCode, QAError
from codegenx.ai_service.metric_query.intention.intent import TimeSpec

DEFAULT_TIMEZONE = "Asia/Shanghai"
# 滚动预设标记（basis=rolling），其余为自然周期
_ROLLING_PRESETS = frozenset({"last_7d", "last_30d"})


def _get_tz(tz_name: str):
    name = (tz_name or DEFAULT_TIMEZONE).strip()
    if ZoneInfo is not None:
        try:
            return ZoneInfo(name)
        except Exception:
            pass
    # 无 tzdata 环境（如部分 Windows）回落固定偏移
    return timezone(timedelta(hours=8), name or DEFAULT_TIMEZONE)


def _at(day: date, tz) -> datetime:
    """把自然日锚定到当日 00:00 的时区时刻。"""
    return datetime(day.year, day.month, day.day, tzinfo=tz)


def _add_months(day: date, months: int) -> date:
    total = day.year * 12 + (day.month - 1) + months
    year, month0 = divmod(total, 12)
    month = month0 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def _shift_year(dt: datetime, years: int) -> datetime:
    """按年偏移；2/29 在目标年不存在时回退 2/28。"""
    try:
        return dt.replace(year=dt.year + years)
    except ValueError:
        return dt.replace(year=dt.year + years, day=28)


def _shift_months(dt: datetime, months: int) -> datetime:
    total = dt.year * 12 + (dt.month - 1) + months
    year, month0 = divmod(total, 12)
    month = month0 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def _preset_range(preset: str, today: date, tz) -> tuple[datetime, datetime]:
    """14 个预设 → 左闭右开区间。"""
    if preset == "today":
        return _at(today, tz), _at(today + timedelta(days=1), tz)
    if preset == "yesterday":
        return _at(today - timedelta(days=1), tz), _at(today, tz)

    week_start = today - timedelta(days=today.weekday())  # 周一
    if preset == "this_week":
        return _at(week_start, tz), _at(week_start + timedelta(days=7), tz)
    if preset == "last_week":
        return _at(week_start - timedelta(days=7), tz), _at(week_start, tz)

    month_start = today.replace(day=1)
    if preset == "this_month":
        return _at(month_start, tz), _at(_add_months(month_start, 1), tz)
    if preset == "last_month":
        prev = _add_months(month_start, -1)
        return _at(prev, tz), _at(month_start, tz)

    quarter_start = today.replace(month=((today.month - 1) // 3) * 3 + 1, day=1)
    if preset == "this_quarter":
        return _at(quarter_start, tz), _at(_add_months(quarter_start, 3), tz)
    if preset == "last_quarter":
        prev = _add_months(quarter_start, -3)
        return _at(prev, tz), _at(quarter_start, tz)

    year_start = today.replace(month=1, day=1)
    if preset == "this_year":
        return _at(year_start, tz), _at(year_start.replace(year=year_start.year + 1), tz)
    if preset == "last_year":
        prev = year_start.replace(year=year_start.year - 1)
        return _at(prev, tz), _at(year_start, tz)

    if preset == "mtd":
        return _at(month_start, tz), _at(today + timedelta(days=1), tz)
    if preset == "ytd":
        return _at(year_start, tz), _at(today + timedelta(days=1), tz)
    if preset == "last_7d":
        return _at(today - timedelta(days=6), tz), _at(today + timedelta(days=1), tz)
    if preset == "last_30d":
        return _at(today - timedelta(days=29), tz), _at(today + timedelta(days=1), tz)

    raise QAError(ErrorCode.E_TIME_UNDEFINED, f"不支持的时间预设: {preset}")


def _parse_absolute(raw: str, tz) -> datetime:
    """解析绝对时间：接受 date 或 ISO datetime；朴素时间按目标时区解释。"""
    text = str(raw or "").strip()
    if not text:
        raise QAError(ErrorCode.E_TIME_UNDEFINED, "时间起止为空")
    try:
        if len(text) == 10:
            return _at(date.fromisoformat(text), tz)
        value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise QAError(ErrorCode.E_TIME_UNDEFINED, f"时间格式非法: {raw}") from exc
    return value.replace(tzinfo=tz) if value.tzinfo is None else value.astimezone(tz)


def parse_time(
    spec: TimeSpec | None,
    now: datetime | None = None,
    tz_name: str = DEFAULT_TIMEZONE,
) -> tuple[datetime, datetime, dict]:
    """把 TimeSpec 解析为 (start, end, resolved)；resolved 用于回显与指纹。"""
    if spec is not None and spec.timezone:
        tz_name = spec.timezone  # 槽位显式时区优先于平台默认
    tz = _get_tz(tz_name)
    current = now or datetime.now(tz)
    if current.tzinfo is None:
        current = current.replace(tzinfo=tz)
    current = current.astimezone(tz)

    if spec is None:
        raise QAError(ErrorCode.E_TIME_UNDEFINED, "未提供时间槽位")

    preset = str(spec.preset or "").strip()
    if preset:
        start, end = _preset_range(preset, current.date(), tz)
        basis = str(spec.basis or ("rolling" if preset in _ROLLING_PRESETS else "natural"))
    else:
        if not spec.start or not spec.end:
            raise QAError(
                ErrorCode.E_TIME_UNDEFINED,
                "时间既无 preset 也无 start/end",
                hint="请给出预设（如 last_month）或明确的起止日期",
            )
        start = _parse_absolute(spec.start, tz)
        end = _parse_absolute(spec.end, tz)
        basis = str(spec.basis or "natural")

    if start >= end:
        raise QAError(ErrorCode.E_TIME_UNDEFINED, "时间区间起点必须早于终点")

    resolved = {
        "preset": preset,
        "basis": basis,
        "grain": str(spec.grain or ""),
        "timezone": tz_name or DEFAULT_TIMEZONE,
        "start": start.isoformat(),
        "end": end.isoformat(),
    }
    return start, end, resolved


def previous_period(start: datetime, end: datetime, compare_type: str) -> tuple[datetime, datetime]:
    """同环比基期：yoy / mom / wow。"""
    kind = str(compare_type or "").strip().lower()
    if kind == "yoy":
        return _shift_year(start, -1), _shift_year(end, -1)
    if kind == "mom":
        return _shift_months(start, -1), _shift_months(end, -1)
    if kind == "wow":
        return start - timedelta(days=7), end - timedelta(days=7)
    raise QAError(ErrorCode.E_INTENT_INCOMPLETE, f"不支持的对比类型: {compare_type}")
