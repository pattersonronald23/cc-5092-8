"""命令行入口：图形界面、快进演示、补货次数核对与两个存档对比。

示例：
  python3 -m nightmarket gui
  python3 -m nightmarket replay --hours 48
  python3 -m nightmarket compare scenarios/no-storm-copy.json --hours 48
  python3 -m nightmarket selftest
"""

import argparse
import sys
import unittest

from .saveio import load
from .timeutils import format_abs


def _print_state(engine, objective=None):
    print(f"世界时钟：{format_abs(engine.now)}")
    for sid, st in engine.states.items():
        name = engine.model.stall(sid).name
        door = "营业中" if st.is_open else "闭店"
        print(f"  {sid:8s} {name:6s} [{door}] 库存{st.inventory:3d} "
              f"补货{st.restock_count}次 结算{st.settle_count}次 售出{st.sold_total}")
    if objective:
        progress = objective.progress(engine)
        print(f"目标「{progress['title']}」：{progress['total_restock']}/{progress['target_restock']}")


def cmd_gui(args):
    from .webapp import main as web_main
    web_main(["--save", args.save, "--port", str(args.port)] +
             (["--no-browser"] if args.no_browser else []))


def cmd_replay(args):
    _, _, engine, objective, _ = load(args.save)
    if args.mode == "jump":
        engine.jump_to(engine.now + args.hours * 60)
    else:
        engine.replay_to(engine.now + args.hours * 60)
    _print_state(engine, objective)


def cmd_compare(args):
    """正式存档与输入副本各跑同样时长，回看补货次数的变化。"""
    _, _, base, obj_base, _ = load("saves/night-market.json")
    _, _, alt, obj_alt, _ = load(args.save)
    base.jump_to(base.now + args.hours * 60)
    alt.jump_to(alt.now + args.hours * 60)
    print("== 正式存档（夜市街口） ==")
    _print_state(base, obj_base)
    print(f"== 输入副本（{args.save}） ==")
    _print_state(alt, obj_alt)
    print("== 补货次数差异 ==")
    for sid in base.states:
        diff = alt.states[sid].restock_count - base.states[sid].restock_count
        sign = "+" if diff > 0 else ""
        print(f"  {sid:8s} {base.states[sid].restock_count} -> "
              f"{alt.states[sid].restock_count}（{sign}{diff}）")


def cmd_selftest(_args):
    loader = unittest.TestLoader()
    suite = loader.discover("tests")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


def main(argv=None):
    parser = argparse.ArgumentParser(prog="nightmarket", description="夜市街口昼夜营业")
    sub = parser.add_subparsers(dest="command", required=True)

    gui = sub.add_parser("gui", help="启动图形入口")
    gui.add_argument("--save", default="saves/night-market.json")
    gui.add_argument("--port", type=int, default=8765)
    gui.add_argument("--no-browser", action="store_true")
    gui.set_defaults(func=cmd_gui)

    replay = sub.add_parser("replay", help="从存档快进并打印结果")
    replay.add_argument("--save", default="saves/night-market.json")
    replay.add_argument("--hours", type=int, default=24)
    replay.add_argument("--mode", choices=["replay", "jump"], default="replay",
                        help="replay=逐时事件重放，jump=直接跳到目标状态")
    replay.set_defaults(func=cmd_replay)

    compare = sub.add_parser("compare", help="对比正式存档与输入副本的补货次数")
    compare.add_argument("save", help="输入副本存档路径")
    compare.add_argument("--hours", type=int, default=48)
    compare.set_defaults(func=cmd_compare)

    selftest = sub.add_parser("selftest", help="运行全部测试")
    selftest.set_defaults(func=cmd_selftest)

    args = parser.parse_args(argv)
    return args.func(args) or 0


if __name__ == "__main__":
    sys.exit(main())
