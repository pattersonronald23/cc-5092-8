"""夜市街口存档的读写。

存档是一份人可读的 JSON：静态部分描述摊位地方时与营业例外，
动态部分记录当前世界时钟与各摊位库存/统计，打开存档即可继续游戏。
"""

import json

from .engine import Engine, StallState
from .model import ExceptionWindow, MarketModel, Stall
from .objective import Objective
from .timeutils import abs_of, parse_hhmm


def load(path: str) -> tuple:
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    model = MarketModel(
        stalls=[
            Stall(
                id=s["id"], name=s["name"],
                open_min=parse_hhmm(s["open"]),
                close_min=parse_hhmm(s["close"]),
                capacity=int(s["capacity"]),
                restock_qty=int(s["restock_qty"]),
            )
            for s in data["stalls"]
        ],
        exceptions=[
            ExceptionWindow(
                id=e["id"], reason=e["reason"],
                start_abs=abs_of(int(e["start_day"]), parse_hhmm(e["start_time"])),
                end_abs=abs_of(int(e["end_day"]), parse_hhmm(e["end_time"])),
                stall_ids=list(e.get("stall_ids", [])),
            )
            for e in data.get("exceptions", [])
        ],
    )
    engine = Engine(model=model, now=int(data["state"]["now"]))
    for sid, st in data["state"].get("stalls", {}).items():
        engine.states[sid] = StallState(
            inventory=int(st["inventory"]),
            is_open=bool(st["is_open"]),
            restock_count=int(st["restock_count"]),
            settle_count=int(st["settle_count"]),
            sold_total=int(st.get("sold_total", 0)),
            last_restock_day=int(st.get("last_restock_day", -2)),
            open_day=None if st.get("open_day") is None else int(st["open_day"]),
            open_at=None if st.get("open_at") is None else int(st["open_at"]),
        )
        engine.visits[sid] = int(st.get("visits", 0))
    objective = Objective(
        title=data["objective"]["title"],
        description=data["objective"]["description"],
        target_restock=int(data["objective"]["target_restock"]),
    )
    meta = dict(data.get("meta", {}))
    return data, model, engine, objective, meta


def save(path: str, raw: dict, engine: Engine, objective: Objective, meta: dict):
    raw = dict(raw)
    raw["state"] = {
        "now": engine.now,
        "stalls": {
            sid: {
                "inventory": st.inventory,
                "is_open": st.is_open,
                "restock_count": st.restock_count,
                "settle_count": st.settle_count,
                "sold_total": st.sold_total,
                "last_restock_day": st.last_restock_day,
                "open_day": st.open_day,
                "open_at": st.open_at,
                "visits": engine.visits[sid],
            }
            for sid, st in engine.states.items()
        },
    }
    raw["objective"] = {
        "title": objective.title,
        "description": objective.description,
        "target_restock": objective.target_restock,
    }
    raw["meta"] = meta
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(raw, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def new_save(path: str, payload: dict):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
