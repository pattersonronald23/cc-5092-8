"""用独立参照程序 tools/check_restocks.py 对账引擎的补货次数。"""

import re
import subprocess
import unittest

from nightmarket.saveio import load

SAVE = "saves/night-market.json"
COPY = "scenarios/no-storm-copy.json"
REFERENCE = ["python3", "tools/check_restocks.py"]
_LINE = re.compile(r"^\s*(bbq|tea|noodle)\s+\S+\s+补货\s+(\d+)\s+次")


def run_reference(path, t0, t1):
    out = subprocess.check_output(REFERENCE + [path, "--from", str(t0), "--to", str(t1)],
                                  text=True)
    counts = {}
    for line in out.splitlines():
        match = _LINE.match(line)
        if match:
            counts[match.group(1)] = int(match.group(2))
    return counts, out


class ReferenceAgreement(unittest.TestCase):
    def _check(self, path, t0, t1):
        _, _, engine, _, _ = load(path)
        engine.jump_to(t1)
        ref, raw = run_reference(path, t0, t1)
        for sid, expected in ref.items():
            self.assertEqual(
                engine.states[sid].restock_count, expected,
                f"{path} 摊位 {sid} 引擎与参照程序不一致:\n{raw}")

    def test_default_save_two_days(self):
        self._check(SAVE, 960, 2 * 1440 + 16 * 60)

    def test_default_save_four_days(self):
        self._check(SAVE, 960, 4 * 1440 + 16 * 60)

    def test_scenario_copy(self):
        self._check(COPY, 960, 3 * 1440)

    def test_reference_is_independent(self):
        """参照程序不得导入 nightmarket 包，保证是独立实现。"""
        with open("tools/check_restocks.py", encoding="utf-8") as fh:
            source = fh.read()
        self.assertNotIn("from nightmarket", source)
        self.assertNotIn("import nightmarket", source)

    def test_reference_matches_hand_counted_expectation(self):
        """手算：第0日16:00 到第3日00:00，暴雨取消第1晚。"""
        counts, _ = run_reference(SAVE, 960, 3 * 1440)
        # 茶饮 24:00 闭店：第0晚 t=1440、第2晚 t=4320 都在区间内（第1晚取消）=> 2
        # 烧烤 02:00 闭店：第2晚闭店 t=4440 在目标之后，只有第0晚 => 1
        # 面摊第1日白天计入，第2日轮休 => 1
        self.assertEqual(counts, {"bbq": 1, "tea": 2, "noodle": 1})


if __name__ == "__main__":
    unittest.main(verbosity=2)
