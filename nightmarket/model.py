"""从地方时营业时段与营业例外生成开闭事件。

一个摊位每天有一条营业时段 [open, close)，close 可以是 24:00 或早于
open（表示营业跨越午夜）。例外闭市是若干绝对时间窗口，与某摊位当天
时段有重叠时，该摊位这一晚的整场营业被取消：既不开店，也不补货、不
结算。补货与闭市绑定在同一个 CLOSE 事件的同一时刻发生。
"""

from dataclasses import dataclass, field

from .timeutils import MINUTES_PER_DAY, abs_of, day_of, time_of_day

OPEN = "OPEN"
CLOSE = "CLOSE"
_KIND_RANK = {OPEN: 0, CLOSE: 1}


@dataclass
class Stall:
    id: str
    name: str
    open_min: int          # 地方时开店分钟
    close_min: int         # 地方时闭店分钟，可为 1440；小于 open_min 表示跨午夜
    capacity: int
    restock_qty: int

    @property
    def spans_midnight(self) -> bool:
        return self.close_min <= self.open_min and self.close_min != self.open_min

    def session_on(self, day: int) -> "Session":
        open_abs = abs_of(day, self.open_min)
        if self.close_min > self.open_min:
            close_abs = abs_of(day, self.close_min)
        else:  # 24:00 或次日时刻：营业跨越午夜
            close_abs = abs_of(day + 1, self.close_min)
        return Session(self.id, day, open_abs, close_abs)


@dataclass
class Session:
    stall_id: str
    day: int
    open_abs: int
    close_abs: int

    def overlaps(self, start_abs: int, end_abs: int) -> bool:
        return self.open_abs < end_abs and self.close_abs > start_abs


@dataclass
class ExceptionWindow:
    id: str
    reason: str
    start_abs: int
    end_abs: int
    stall_ids: list          # 空列表表示对所有摊位生效

    def applies_to(self, stall_id: str) -> bool:
        return not self.stall_ids or stall_id in self.stall_ids


@dataclass
class MarketEvent:
    at: int
    kind: str
    stall_id: str
    day: int
    reason: str = ""


@dataclass
class MarketModel:
    stalls: list = field(default_factory=list)
    exceptions: list = field(default_factory=list)

    def stall(self, stall_id: str) -> Stall:
        for stall in self.stalls:
            if stall.id == stall_id:
                return stall
        raise KeyError(f"未知摊位: {stall_id}")

    def _canceled(self, session: Session) -> str:
        """若该场次被例外闭市取消，返回例外原因，否则返回空串。"""
        for exc in self.exceptions:
            if exc.applies_to(session.stall_id) and session.overlaps(exc.start_abs, exc.end_abs):
                return exc.reason
        return ""

    def events_between(self, t0: int, t1: int) -> list:
        """生成半开区间 (t0, t1] 内按序应用的开闭事件。

        跨午夜摊位在第 d-1 日开启的场次可能在 t0 之后才闭店，因此
        候选场次从 t0 前一天开始枚举。事件按 (时刻, 开先于闭, 摊位号)
        全序排列，保证逐时推进与跨夜跳转看到完全相同的顺序。
        """
        events = []
        first_day = day_of(t0) - 1
        last_day = day_of(t1) + 1
        for stall in self.stalls:
            for day in range(first_day, last_day + 1):
                session = stall.session_on(day)
                if self._canceled(session):
                    continue
                if t0 < session.open_abs <= t1:
                    events.append(MarketEvent(session.open_abs, OPEN, stall.id, day))
                if t0 < session.close_abs <= t1:
                    events.append(MarketEvent(session.close_abs, CLOSE, stall.id, day))
        events.sort(key=lambda e: (e.at, _KIND_RANK[e.kind], e.stall_id))
        return events

    def open_sessions_at(self, abs_minute: int) -> dict:
        """返回某时刻处于营业中的摊位场次（例外取消的场次除外）。"""
        result = {}
        for stall in self.stalls:
            for day in (day_of(abs_minute) - 1, day_of(abs_minute)):
                session = stall.session_on(day)
                if session.open_abs <= abs_minute < session.close_abs and not self._canceled(session):
                    result[stall.id] = session
        return result

    def describe_clock(self, abs_minute: int) -> dict:
        """世界时钟场景用：日照进度与各摊位当前状态。"""
        tod = time_of_day(abs_minute)
        open_now = self.open_sessions_at(abs_minute)
        return {
            "abs_minute": abs_minute,
            "day": day_of(abs_minute),
            "minute_of_day": tod,
            "daylight": tod / MINUTES_PER_DAY,
            "open_stalls": sorted(open_now),
        }
