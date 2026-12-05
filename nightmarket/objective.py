"""局内目标：通过昼夜营业的操作推进进度，按摊位补货次数解释局面。

目标不直接数游戏币，而是数“补货次数”——每一晚成功闭店补货一次，
因此进度等价于夜市完整运转过的晚数（被例外闭市取消的晚数不计）。
"""

from dataclasses import dataclass


@dataclass
class Objective:
    title: str
    description: str
    target_restock: int

    def progress(self, engine) -> dict:
        per_stall = {sid: st.restock_count for sid, st in engine.states.items()}
        total = sum(per_stall.values())
        ratio = min(1.0, total / self.target_restock) if self.target_restock else 1.0
        return {
            "title": self.title,
            "description": self.description,
            "target_restock": self.target_restock,
            "total_restock": total,
            "ratio": round(ratio, 4),
            "done": total >= self.target_restock,
            "per_stall": per_stall,
            "interpretation": self._interpret(engine, per_stall),
        }

    def _interpret(self, engine, per_stall: dict) -> list:
        """把每个摊位的补货次数翻译成局面说明。"""
        lines = []
        for sid, count in per_stall.items():
            name = engine.model.stall(sid).name
            state = engine.states[sid]
            if count == 0:
                verdict = "尚未完成过一晚营业，没有补货记录"
            elif state.settle_count != count:
                verdict = f"异常：补货{count}次但结算{state.settle_count}次，二者应相等"
            else:
                verdict = f"已完整收摊{count}晚，每次闭店同刻补货并结算，累计售出{state.sold_total}件"
            lines.append({"stall_id": sid, "name": name,
                          "restock_count": count, "verdict": verdict})
        return lines
