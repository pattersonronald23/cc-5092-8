#!/usr/bin/env python3
"""摊位补货次数参照程序（独立实现，不导入 nightmarket 引擎）。

用途：用一份尽量朴素、独立于游戏引擎的日级循环，重新计算存档中每个
摊位在给定时间区间内“应当补货多少次”，供测试与人工核对。

规则（与游戏设计一致，独立编码一遍）：
  1. 每个地方日为每个摊位生成一个营业场次，跨午夜场次的闭店落在次日；
  2. 场次与任意适用的例外闭市窗口重叠，则整场取消，不补不结算；
  3. 场次闭店时刻落在统计区间内才计一次补货（闭店与补货同刻）；
  4. 一个跨午夜场次只在真正闭店时计数一次，不会一晚闭两次店。

用法：
  python3 tools/check_restocks.py saves/night-market.json --from 960 --to 2880
  python3 tools/check_restocks.py saves/night-market.json            # 走到存档 state.now
"""

import argparse
import json
import sys

DAY = 1440


def parse_hhmm(text):
    hour, minute = (int(x) for x in text.split(":"))
    return hour * 60 + minute


def session_window(stall, day):
    start = day * DAY + parse_hhmm(stall["open"])
    close = parse_hhmm(stall["close"])
    end = (day if close > parse_hhmm(stall["open"]) else day + 1) * DAY + close
    return start, end


def exception_windows(data):
    windows = []
    for exc in data.get("exceptions", []):
        start = exc["start_day"] * DAY + parse_hhmm(exc["start_time"])
        end = exc["end_day"] * DAY + parse_hhmm(exc["end_time"])
        windows.append((start, end, set(exc.get("stall_ids", []))))
    return windows


def canceled(stall_id, start, end, windows):
    for ex_start, ex_end, targets in windows:
        if (not targets or stall_id in targets) and start < ex_end and end > ex_start:
            return True
    return False


def count_restocks(data, t0, t1):
    windows = exception_windows(data)
    result = {}
    sequence = []
    for stall in data["stalls"]:
        total = 0
        for day in range(t0 // DAY - 1, t1 // DAY + 2):
            start, end = session_window(stall, day)
            if end <= t0 or end > t1:
                continue
            # 闭店时刻等于 t1 仍属统计区间（闭店与补货同刻，落在目标时刻要计入）
            if canceled(stall["id"], start, end, windows):
                continue
            total += 1
            sequence.append((end, stall["id"]))
        result[stall["id"]] = {"name": stall["name"], "restock_count": total}
    sequence.sort()
    return result, sequence


def main(argv=None):
    parser = argparse.ArgumentParser(description="独立校验存档的摊位补货次数")
    parser.add_argument("save", help="夜市街口存档 JSON 路径")
    parser.add_argument("--from", dest="t0", type=int, default=None,
                        help="起始绝对分钟，默认取存档 state.now 之前的开店前一刻（第0日16:00）")
    parser.add_argument("--to", dest="t1", type=int, default=None,
                        help="结束绝对分钟，默认取存档 state.now")
    args = parser.parse_args(argv)

    with open(args.save, "r", encoding="utf-8") as fh:
        data = json.load(fh)

    t0 = args.t0 if args.t0 is not None else 16 * 60
    t1 = args.t1 if args.t1 is not None else int(data["state"]["now"])
    counts, sequence = count_restocks(data, t0, t1)

    print(f"存档: {data['meta'].get('name', args.save)}")
    print(f"区间: 绝对分钟 [{t0}, {t1}]（{t1 - t0} 分钟）")
    for sid, info in counts.items():
        print(f"  {sid:8s} {info['name']:6s} 补货 {info['restock_count']} 次")
    print(f"  合计补货 {sum(v['restock_count'] for v in counts.values())} 次")
    if sequence:
        print("闭店/补货顺序:")
        for at, sid in sequence:
            print(f"    t={at:5d} ({at // DAY}日 {at % DAY // 60:02d}:{at % 60:02d}) {sid}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
