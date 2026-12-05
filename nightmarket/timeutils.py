"""绝对分钟时间与地方时之间的换算。

整个世界只有一个时区，绝对时间用“自基准日 00:00 起的分钟数”表示，
因此跨夜（跨过午夜）只是普通的整数递增，不需要日期对象。
"""

MINUTES_PER_DAY = 24 * 60
MINUTES_PER_HOUR = 60


def day_of(abs_minute: int) -> int:
    """绝对分钟落在第几个地方日（基准日为第 0 日）。"""
    return abs_minute // MINUTES_PER_DAY


def time_of_day(abs_minute: int) -> int:
    """绝对分钟对应的地方时分（0..1439）。"""
    return abs_minute % MINUTES_PER_DAY


def abs_of(day: int, minute_of_day: int) -> int:
    """地方日 + 当日分钟 -> 绝对分钟。"""
    return day * MINUTES_PER_DAY + minute_of_day


def parse_hhmm(text: str) -> int:
    """解析 'HH:MM' 或 '24:00'（表示当日终点 1440）为分钟数。"""
    text = text.strip()
    hour_str, minute_str = text.split(":")
    hour, minute = int(hour_str), int(minute_str)
    value = hour * MINUTES_PER_HOUR + minute
    if not (0 <= value <= MINUTES_PER_DAY):
        raise ValueError(f"非法时刻: {text!r}")
    return value


def format_hhmm(minute_of_day: int) -> str:
    """分钟数格式化为 HH:MM（允许 1440 -> 24:00）。"""
    minute_of_day = int(minute_of_day)
    return f"{minute_of_day // MINUTES_PER_HOUR:02d}:{minute_of_day % MINUTES_PER_HOUR:02d}"


def format_abs(abs_minute: int) -> str:
    """绝对分钟格式化为 '第N日 HH:MM'。"""
    return f"第{day_of(abs_minute)}日 {format_hhmm(time_of_day(abs_minute))}"
