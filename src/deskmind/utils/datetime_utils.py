"""日期时间处理工具函数。"""

from datetime import datetime

# 统一使用的本地时间字符串格式
DATETIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def now_dt() -> datetime:
    """返回当前本地时间（去掉微秒，便于与持久化格式对齐）。"""
    return datetime.now().replace(microsecond=0)


def format_datetime(dt: datetime) -> str:
    """将 datetime 对象格式化为统一字符串。"""
    return dt.strftime(DATETIME_FORMAT)


def now_str() -> str:
    """返回当前本地时间的格式化字符串。"""
    return format_datetime(now_dt())


def parse_datetime(value: str | None) -> datetime | None:
    """将时间字符串解析为 datetime 对象，空值或无效值返回 None。"""
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    for fmt in (DATETIME_FORMAT, "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def is_today(value: str | None, reference: datetime | None = None) -> bool:
    """判断时间字符串是否属于当天。"""
    parsed = parse_datetime(value)
    if parsed is None:
        return False
    ref = reference or now_dt()
    return parsed.date() == ref.date()


def is_overdue(
    due_at: str | None,
    is_open: bool = True,
    reference: datetime | None = None,
) -> bool:
    """判断截止时间是否已逾期（仅未完结任务计入逾期）。"""
    if not is_open:
        return False
    parsed = parse_datetime(due_at)
    if parsed is None:
        return False
    ref = reference or now_dt()
    return parsed < ref


def format_display_time(value: str | None, fallback: str = "未设置") -> str:
    """将时间字符串格式化为简洁展示格式（YYYY-MM-DD HH:MM）。"""
    parsed = parse_datetime(value)
    if parsed is None:
        return fallback
    return parsed.strftime("%Y-%m-%d %H:%M")
