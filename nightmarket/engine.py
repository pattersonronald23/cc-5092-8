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
    # 当前营业场次的身份：营业日（开店铺所属的地方日）与绝对开店时刻。
    # 读档时据此补算缺失的 OPEN 事件，无需依赖已清空的账本。
    open_day: int = None
    open_at: int = None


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

    def is_applied(self, event: MarketEvent) -> bool:
        """该事件是否已经生效过（按营业轮次去重）。

        身份由（营业日，摊位）联合锁定：同一摊位的同一营业日只开一次、
        只闭一次补一次货。闭店日可能落在营业日次日（跨午夜），但身份仍
        以营业日为准，因此不会因跨日重复计数，也不会吞掉次日合法的补货。
        """
        state = self.states.get(event.stall_id)
        if state is None:
            return False
        if event.kind == OPEN:
            return state.open_day == event.day
        return state.last_restock_day >= event.day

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
    def _apply_event(self, event: MarketEvent, sales_hint: int = None, dedupe: bool = False):
        stall = self.model.stall(event.stall_id)
        state = self.states[event.stall_id]
        if dedupe and self.is_applied(event):
            return False
        if event.kind == OPEN:
            state.is_open = True
            state.open_day = event.day
            state.open_at = event.at
            self._log(LedgerEntry(event.at, stall.id, OPEN,
                                  f"{stall.name} 开店", state.inventory))
            return True
        # CLOSE：闭市与补货发生在同一时刻，随后立即结算这一晚
        sold = sales_hint if sales_hint is not None else self._sales_during(
            stall.id, self._session_cfg_start(state, event), event.at)
        state.inventory = max(0, state.inventory - sold)
        state.sold_total += sold
        state.is_open = False
        state.open_day = None
        state.open_at = None
        state.restock_count += 1
        state.inventory = min(stall.capacity, state.inventory + stall.restock_qty)
        state.last_restock_day = event.day
        state.settle_count += 1
        self._log(LedgerEntry(
            event.at, stall.id, CLOSE,
            f"{stall.name} 闭店：售出{sold}件，补货{stall.restock_qty}件，第{state.settle_count}次结算",
            state.inventory))
        return True

    def _session_cfg_start(self, state: StallState, event: MarketEvent) -> int:
        """该闭店事件对应场次的开店时刻：优先用当前场次记录，其次从配置推算。"""
        if state.open_at is not None and state.open_day == event.day:
            return state.open_at
        stall = self.model.stall(event.stall_id)
        return stall.session_on(event.day).open_abs

    # ---- 路径 A：逐时推进（事件重放） --------------------------------
    def advance_hour(self) -> int:
        return self.replay_to(self.now + MINUTES_PER_HOUR)

    def replay_to(self, target: int) -> list:
        """一小时一小时地走到 target，逐段应用事件，返回本段事件。"""
        if target < self.now:
            raise ValueError("逐时推进不能倒退时间")
        self._reconcile_open_sessions()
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
                sold = self._sales_during(
                    event.stall_id, self._session_cfg_start(self.states[event.stall_id], event), event.at)
                if self._apply_event(event, sales_hint=sold, dedupe=True):
                    applied.append(event)
            else:
                if self._apply_event(event, dedupe=True):
                    applied.append(event)
        return applied

    def _reconcile_open_sessions(self):
        """从存档快照补算缺失的开店事件。

        存档只记录 is_open，而不记录当前场次的营业日，账本重置后下一次
        闭店便无从得知营业起点。重建规则：若某摊位快照处于营业中，但
        没有营业日身份，则用模型在该时刻的营业场次补回 (营业日, 开店时刻)。
        适用范围：仅当该时刻确实存在覆盖 now 的未取消场次时才成立；
        无场次可考的孤儿开门状态保持原样，交由账本校验暴露。
        """
        open_now = self.model.open_sessions_at(self.now)
        for sid, state in self.states.items():
            if not state.is_open:
                state.open_day = None
                state.open_at = None
                continue
            if state.open_day is not None and state.open_at is not None:
                continue
            session = open_now.get(sid)
            if session is not None:
                state.open_day = session.day
                state.open_at = session.open_abs
                self._log(LedgerEntry(session.open_abs, sid, OPEN,
                                      f"{self.model.stall(sid).name} 开店（读档补算）",
                                      state.inventory))

    # ---- 路径 B：直接跳到目标状态 -------------------------------------
    def jump_to(self, target: int) -> list:
        """一次性重放 (now, target] 内的全部事件，直接落到目标状态。"""
        if target < self.now:
            raise ValueError("跳转不能倒退时间")
        self._reconcile_open_sessions()
        applied = []
        for event in self.model.events_between(self.now, target):
            if event.kind == CLOSE:
                sold = self._sales_during(
                    event.stall_id, self._session_cfg_start(self.states[event.stall_id], event), event.at)
                if self._apply_event(event, sales_hint=sold, dedupe=True):
                    applied.append(event)
            else:
                if self._apply_event(event, dedupe=True):
                    applied.append(event)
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
