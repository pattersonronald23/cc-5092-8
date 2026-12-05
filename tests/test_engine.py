"""引擎行为测试：两条快进路径必须留下相同的库存与开门状态。"""

import json
import os
import tempfile
import unittest

from nightmarket.engine import Engine
from nightmarket.saveio import load, save

SAVE = "saves/night-market.json"
COPY = "scenarios/no-storm-copy.json"


def fresh(path=SAVE):
    _, model, engine, objective, _ = load(path)
    return model, engine, objective


def roundtrip(engine, objective, meta, raw):
    """把当前引擎写成临时存档再读回，模拟关闭游戏后从快照继续。"""
    fd, path = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    try:
        save(path, raw, engine, objective, meta)
        _, _, reloaded, _, _ = load(path)
    finally:
        os.unlink(path)
    return reloaded


def signature(engine: Engine) -> dict:
    """库存、开门状态与所有计数组成的可比较签名。"""
    return {
        "now": engine.now,
        "stalls": {
            sid: (st.inventory, st.is_open, st.restock_count,
                  st.settle_count, st.sold_total)
            for sid, st in engine.states.items()
        },
    }


class FastForwardEquivalence(unittest.TestCase):
    def test_across_exception_and_next_open(self):
        """快进跨过例外闭市和次日开市：重放与直跳结果一致。"""
        _, replay, _ = fresh()
        _, jump, _ = fresh()
        target = 3 * 1440 + 15 * 60  # 第3日 15:00，跨过第1晚暴雨与多次开市
        replay.replay_to(target)
        jump.jump_to(target)
        self.assertEqual(signature(replay), signature(jump))

    def test_many_random_intervals(self):
        """任意区间长度上，逐时推进与跳转都一致。"""
        for minutes in (1, 7, 59, 60, 61, 300, 720, 1440, 1441, 2880, 4321):
            _, replay, _ = fresh()
            _, jump, _ = fresh()
            replay.replay_to(replay.now + minutes)
            jump.jump_to(jump.now + minutes)
            self.assertEqual(signature(replay), signature(jump), f"区间 {minutes} 分钟不一致")

    def test_inventory_and_door_state_at_each_hour(self):
        """逐小时对比两条路径每个钟点的库存与开门状态。"""
        _, replay, _ = fresh()
        _, jump, _ = fresh()
        for _ in range(48):
            replay.advance_hour()
            jump.jump_to(jump.now + 60)
            self.assertEqual(signature(replay), signature(jump))

    def test_restock_and_settle_counts_always_equal(self):
        """补货与闭市同刻：每个摊位补货次数恒等于结算次数。"""
        _, engine, _ = fresh()
        engine.jump_to(4 * 1440)
        for sid, st in engine.states.items():
            self.assertEqual(st.restock_count, st.settle_count, f"{sid} 补货/结算次数不符")


class MidnightSpan(unittest.TestCase):
    def test_one_close_per_night(self):
        """营业跨越午夜：一晚只发生一次闭店。"""
        _, engine, _ = fresh()
        # 从第0日开店前快进到次日同刻（整整一天）
        engine.jump_to(2 * 1440 + 16 * 60)
        bbq = engine.states["bbq"]
        tea = engine.states["tea"]
        self.assertEqual(bbq.restock_count, 1, "烧烤跨午夜一晚应只闭店一次")
        self.assertEqual(tea.restock_count, 1, "茶饮 24:00 闭店一晚应只闭店一次")
        close_events = [e for e in engine.ledger if e.kind == "CLOSE" and e.stall_id == "bbq"]
        self.assertEqual(len(close_events), 1)


class SaveReloadAtOpen(unittest.TestCase):
    """读档恰逢开门：快照只存 is_open，必须从模型补算缺失的开门事件。"""

    def _reload_at(self, target):
        raw, _, engine, objective, meta = load(SAVE)
        engine.replay_to(target)
        return roundtrip(engine, objective, meta, raw)

    def test_reload_at_tea_open_does_not_duplicate_restock(self):
        """第0日 17:00 茶饮开门时读档，继续到第4日应和整段不读档完全一致。

        这是原先补货次数首次出错的时刻：账本为空，闭店找不到营业起点。
        """
        reloaded = self._reload_at(17 * 60)
        reloaded.jump_to(4 * 1440)
        _, _, reference, _, _ = load(SAVE)
        reference.jump_to(4 * 1440)
        self.assertEqual(signature(reloaded), signature(reference))

    def test_reload_before_open_matches_reload_at_open(self):
        """开门前一刻读档与开门时读档，第二天货架库存完全相同。"""
        def run_at(target):
            engine = self._reload_at(target)
            steps = (2 * 1440 + 12 * 60 - engine.now) // 60
            for _ in range(steps):
                engine.advance_hour()
            return {sid: (st.inventory, st.restock_count)
                    for sid, st in engine.states.items()}

        before = run_at(17 * 60 - 1)
        at = run_at(17 * 60)
        self.assertEqual(before, at, "开门前/开门时读档的第二天货架不一致")
        # 相邻正常情形：第0晚各摊位都补过一次货，库存回到容量
        self.assertEqual(before["tea"], (30, 1))
        self.assertEqual(before["bbq"], (40, 1))

    def test_reload_is_idempotent(self):
        """连续多次读档不应吞掉或重复计入补货。"""
        raw, _, engine, objective, meta = load(SAVE)
        engine.replay_to(17 * 60)
        for _ in range(3):
            engine = roundtrip(engine, objective, meta, raw)
        engine.jump_to(4 * 1440)
        _, _, reference, _, _ = load(SAVE)
        reference.jump_to(4 * 1440)
        self.assertEqual(signature(engine), signature(reference))

    def test_midnight_stall_still_closes_once_after_reload(self):
        """跨午夜摊位在读档后快进，仍是一晚一次闭店/补货/结算。"""
        reloaded = self._reload_at(18 * 60)
        reloaded.jump_to(2 * 1440 + 16 * 60)
        self.assertEqual(reloaded.states["bbq"].restock_count, 1)
        self.assertEqual(reloaded.states["bbq"].settle_count, 1)
        self.assertEqual(reloaded.states["tea"].restock_count, 1)
        self.assertEqual(reloaded.states["tea"].settle_count, 1)

    def test_next_day_legit_restock_not_swallowed(self):
        """读档在开门时刻后，第二天合法的补货必须照常发生。"""
        reloaded = self._reload_at(18 * 60)
        reloaded.jump_to(2 * 1440 + 15 * 60)  # 第2日 15:00，第1晚暴雨之前
        # 第0晚各摊补一次，第1晚被暴雨取消，第2晚尚未闭店
        self.assertEqual(reloaded.states["bbq"].restock_count, 1)
        self.assertEqual(reloaded.states["tea"].restock_count, 1)
        self.assertEqual(reloaded.states["noodle"].restock_count, 1)

    def test_plain_fast_forward_is_still_correct(self):
        """相邻正常情形：不读档从第0日16:00 直接快进，结果不受补算影响。"""
        _, engine, _ = fresh()
        engine.jump_to(2 * 1440 + 12 * 60)
        self.assertEqual(engine.states["bbq"].restock_count, 1)
        self.assertEqual(engine.states["tea"].restock_count, 1)
        self.assertEqual(engine.states["bbq"].inventory, 40)
        self.assertEqual(engine.states["tea"].inventory, 30)


    def test_full_day_open_close_sequence(self):
        """一天从开店前快进到次日同刻，逐次记录每个摊位的开闭顺序。"""
        _, engine, _ = fresh()
        engine.jump_to(2 * 1440 + 16 * 60)
        seq = [(e.at, e.kind, e.stall_id) for e in engine.ledger]
        expected = [
            (17 * 60, "OPEN", "tea"),
            (18 * 60, "OPEN", "bbq"),
            (24 * 60, "CLOSE", "tea"),
            (24 * 60 + 2 * 60, "CLOSE", "bbq"),
            (24 * 60 + 11 * 60, "OPEN", "noodle"),
            (24 * 60 + 14 * 60, "CLOSE", "noodle"),
        ]
        self.assertEqual(seq, expected)
        # 事件时刻非递减，且同刻 OPEN 排在 CLOSE 之前
        for (a, ka, _), (b, kb, _) in zip(seq, seq[1:]):
            self.assertLessEqual(a, b)
            if a == b:
                self.assertEqual((ka, kb), ("OPEN", "CLOSE"))


class ExceptionClosure(unittest.TestCase):
    def test_storm_night_cancels_whole_session(self):
        """第1晚暴雨：烧烤与茶饮当晚不开店、不补货、不结算。"""
        _, engine, _ = fresh()
        engine.jump_to(3 * 1440)
        # 区间内闭店时刻：烧烤第0晚（第2晚 02:00 在目标之后）=> 1；
        # 茶饮第0晚与第2晚 24:00 均落在目标前（第1晚取消）=> 2
        self.assertEqual(engine.states["bbq"].restock_count, 1)
        self.assertEqual(engine.states["tea"].restock_count, 2)
        # 面摊不受夜市暴雨影响，第1 日白天计入（第2日轮休）=> 1
        self.assertEqual(engine.states["noodle"].restock_count, 1)

    def test_targeted_exception_only_affects_named_stall(self):
        """面摊第2日轮休只影响面摊，其他摊位照常。"""
        _, engine, _ = fresh()
        engine.jump_to(3 * 1440)
        # 面摊：第1 日正常，第2日轮休 => 1 次；烧烤茶饮不受轮休影响
        self.assertEqual(engine.states["noodle"].restock_count, 1)
        self.assertEqual(engine.states["bbq"].restock_count, 1)
        self.assertEqual(engine.states["tea"].restock_count, 2)

    def test_no_open_ledger_for_canceled_session(self):
        """被取消的场次不应留下任何开闭账本记录。"""
        _, engine, _ = fresh()
        engine.jump_to(2 * 1440 + 12 * 60)  # 第2日中午，暴雨夜已过
        storm_night_entries = [
            e for e in engine.ledger
            if 1 * 1440 + 16 * 60 < e.at < 2 * 1440 + 4 * 60
        ]
        self.assertEqual(storm_night_entries, [])


class ObjectiveAndCopy(unittest.TestCase):
    def test_objective_progress_follows_restocks(self):
        _, engine, objective = fresh()
        p0 = objective.progress(engine)
        self.assertEqual(p0["total_restock"], 0)
        self.assertFalse(p0["done"])
        engine.jump_to(4 * 1440 + 16 * 60)
        p1 = objective.progress(engine)
        self.assertGreater(p1["total_restock"], 0)
        self.assertEqual(p1["total_restock"],
                         sum(st.restock_count for st in engine.states.values()))
        for line in p1["interpretation"]:
            self.assertEqual(line["name"], engine.model.stall(line["stall_id"]).name)
            self.assertTrue(line["verdict"])

    def test_scenario_copy_changes_restock_counts(self):
        """输入副本试出另一种情况：无暴雨但烧烤轮休，补货次数发生变化。"""
        _, base, _ = fresh()
        _, alt, _ = fresh(COPY)
        target = 3 * 1440
        base.jump_to(target)
        alt.jump_to(target)
        # 正式档：茶饮 24:00 闭店，第0晚与第2晚各计一次（第1晚暴雨取消）=> 2；
        # 烧烤 02:00 闭店，第2晚闭店在目标时刻之后 => 1。
        # 副本无暴雨：茶饮三晚全开 => 3；烧烤第1晚轮休，第0晚计入 => 1。
        self.assertEqual(base.states["bbq"].restock_count, 1)
        self.assertEqual(alt.states["bbq"].restock_count, 1)
        self.assertEqual(base.states["tea"].restock_count, 2)
        self.assertEqual(alt.states["tea"].restock_count, 3)
        self.assertNotEqual(signature(base), signature(alt))

    def test_scenario_copy_after_reload_at_open(self):
        """练习场景在开门时读档后，补货次数与不读档一致。"""
        raw, _, engine, objective, meta = load(COPY)
        engine.replay_to(17 * 60)
        reloaded = roundtrip(engine, objective, meta, raw)
        reloaded.jump_to(3 * 1440)
        _, _, reference, _, _ = load(COPY)
        reference.jump_to(3 * 1440)
        self.assertEqual(signature(reloaded), signature(reference))
        # 副本无暴雨，茶饮三晚全开，读档不应吞掉任何一晚的补货
        self.assertEqual(reloaded.states["tea"].restock_count, 3)

    def test_save_round_trip(self):
        import json
        import tempfile
        from nightmarket.saveio import load as load_save, save as write_save

        raw, model, engine, objective, meta = load(SAVE)
        engine.jump_to(2 * 1440 + 10 * 60)
        before = signature(engine)
        with tempfile.NamedTemporaryFile("w+", suffix=".json", delete=False) as tmp:
            path = tmp.name
        write_save(path, raw, engine, objective, meta)
        _, _, reloaded, _, _ = load_save(path)
        self.assertEqual(signature(reloaded), before)
        with open(path, encoding="utf-8") as fh:
            json.load(fh)  # 存档仍是合法 JSON


if __name__ == "__main__":
    unittest.main(verbosity=2)
