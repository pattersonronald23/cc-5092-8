"""昼夜营业引擎：逐时推进与跨夜跳转两条快进路径。

两条路径共用 model.MarketModel.events_between 生成的同一份事件序列，
区别只是应用方式：
  * replay：把区间切成每小时一段，逐段重放事件并累计销售；
  * jump：直接跳到目标时刻，一次性重放全部事件。
若实现正确，任意区间上两条路径留下的库存、开门状态、补货次数、
结算次数必须完全一致。测试 tests/ 负责核对这个不变量。
"""

from dataclasses import dataclass, field

from .model import CLOSE, OPEN, MarketEvent, MarketModel
from .timeutils import MINUTES_PER_HOUR, day_of, format_abs


@dataclass
class StallState:
    inventory: int = 0
    is_open: bool = False
    restock_count: int = 0       # 补货次数：一晚闭店至多 +1
    settle_count: int = 0        # 结算次数：与闭店同刻，一晚至多 +1
    sold_total: int = 0
    last_restock_day: int = -2


@dataclass
class LedgerEntry:
    at: int
    stall_id: str
    kind: str
    detail: str
    inventory_after: int


@dataclass
class Engine:
    model: MarketModel
    now: int = 0
    states: dict = field(default_factory=dict)
    ledger: list = field(default_factory=list)
    visits: dict = field(default_factory=dict)

    def __post_init__(self):
        if not self.states:
            self.states = {s.id: StallState() for s in self.model.stalls}
        if not self.visits:
            self.visits = {s.id: 0 for s in self.model.stalls}

    # ---- 销售模型 -----------------------------------------------------
    def _sales_during(self, stall_id: str, open_at: int, close_at: int) -> int:
        """营业区间内卖出的数量：每小时 1 件，受库存上限约束。

        replay 与 jump 调用的是同一个函数，因此两条路径的库存必然一致。
        """
        state = self.states[stall_id]
        hours = max(0, (close_at - open_at) // MINUTES_PER_HOUR)
        return min(hours, state.inventory)

    def _log(self, entry: LedgerEntry):
        self.ledger.append(entry)

    # ---- 单事件应用 ---------------------------------------------------
    def _apply_event(self, event: MarketEvent, sales_hint: int = None):
        stall = self.model.stall(event.stall_id)
        state = self.states[event.stall_id]
        if event.kind == OPEN:
            state.is_open = True
            self._log(LedgerEntry(event.at, stall.id, OPEN,
                                  f"{stall.name} 开店", state.inventory))
            return
        # CLOSE：闭市与补货发生在同一时刻，随后立即结算这一晚
        sold = sales_hint if sales_hint is not None else self._sales_during(
            stall.id, event.at - self._open_started_at(stall.id), event.at)
        state.inventory = max(0, state.inventory - sold)
        state.sold_total += sold
        state.is_open = False
        state.restock_count += 1
        state.inventory = min(stall.capacity, state.inventory + stall.restock_qty)
        state.last_restock_day = event.day
        state.settle_count += 1
        self._log(LedgerEntry(
            event.at, stall.id, CLOSE,
            f"{stall.name} 闭店：售出{sold}件，补货{stall.restock_qty}件，第{state.settle_count}次结算",
            state.inventory))

    def _open_started_at(self, stall_id: str) -> int:
        for entry in reversed(self.ledger):
            if entry.stall_id == stall_id and entry.kind == OPEN:
                return entry.at
        raise RuntimeError(f"摊位 {stall_id} 没有开店记录却收到闭店事件")

    # ---- 路径 A：逐时推进（事件重放） --------------------------------
    def advance_hour(self) -> int:
        return self.replay_to(self.now + MINUTES_PER_HOUR)

    def replay_to(self, target: int) -> list:
        """一小时一小时地走到 target，逐段应用事件，返回本段事件。"""
        if target < self.now:
            raise ValueError("逐时推进不能倒退时间")
        applied = []
        while self.now < target:
            seg_end = min(self.now + MINUTES_PER_HOUR, target)
            applied.extend(self._replay_segment(self.now, seg_end))
            self.now = seg_end
        return applied

    def _replay_segment(self, t0: int, t1: int) -> list:
        applied = []
        for event in self.model.events_between(t0, t1):
            if event.kind == CLOSE:
                sold = self._sales_during(event.stall_id, self._open_started_at(event.stall_id), event.at)
                self._apply_event(event, sales_hint=sold)
            else:
                self._apply_event(event)
            applied.append(event)
        return applied

    # ---- 路径 B：直接跳到目标状态 -------------------------------------
    def jump_to(self, target: int) -> list:
        """一次性重放 (now, target] 内的全部事件，直接落到目标状态。"""
        if target < self.now:
            raise ValueError("跳转不能倒退时间")
        applied = self.model.events_between(self.now, target)
        for event in applied:
            if event.kind == CLOSE:
                sold = self._sales_during(event.stall_id, self._open_started_at(event.stall_id), event.at)
                self._apply_event(event, sales_hint=sold)
            else:
                self._apply_event(event)
        self.now = target
        return applied

    # ---- 世界时钟场景：访问摊位 ---------------------------------------
    def visit(self, stall_id: str) -> dict:
        self.visits[stall_id] += 1
        state = self.states[stall_id]
        return {
            "stall_id": stall_id,
            "visit_count": self.visits[stall_id],
            "is_open": state.is_open,
            "inventory": state.inventory,
            "restock_count": state.restock_count,
            "settle_count": state.settle_count,
        }

    # ---- 快照 ---------------------------------------------------------
    def snapshot(self) -> dict:
        return {
            "now": self.now,
            "now_label": format_abs(self.now),
            "day": day_of(self.now),
            "stalls": {
                sid: {
                    "name": self.model.stall(sid).name,
                    "inventory": st.inventory,
                    "is_open": st.is_open,
                    "restock_count": st.restock_count,
                    "settle_count": st.settle_count,
                    "sold_total": st.sold_total,
                    "visits": self.visits[sid],
                }
                for sid, st in self.states.items()
            },
            "ledger_tail": [
                {"at": e.at, "at_label": format_abs(e.at), "stall_id": e.stall_id,
                 "kind": e.kind, "detail": e.detail, "inventory_after": e.inventory_after}
                for e in self.ledger[-30:]
            ],
        }
