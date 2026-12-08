"""Tests for price_calc.py. Run: python -m unittest scripts/test_price_calc.py  (from the repo root)."""
import copy
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import price_calc as pc  # noqa: E402

PRICING = os.path.join(REPO, "seed", "pricing")


def load(name):
    with open(os.path.join(REPO, "demo", name, "facts.reference.json"), encoding="utf-8") as f:
        return json.load(f)


def small_part(**over):
    part = {"part": "T-1", "rev": "A", "material": "M4", "shape": "turned", "final_dia": 20, "final_length": 20,
            "features": [{"type": "od_turn", "dia": 20, "length": 20, "side": 1}]}
    part.update(over)
    return part


class PriceCalcTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.P = pc.load_pricing(PRICING)

    def calc(self, rfq):
        return pc.calculate(rfq, self.P)

    def test_flange_stock_matches_ground_truth(self):
        part = self.calc(load("rfq-001"))["parts"][0]
        self.assertEqual(part["stock"]["bar_dia"], 85)
        self.assertEqual(part["stock"]["length"], 17)
        self.assertAlmostEqual(part["stock"]["weight_kg"], 0.2605, places=3)
        self.assertAlmostEqual(part["stock"]["material_cost_per_unit"], 10.94, places=2)

    def test_shaft_stock_matches_ground_truth(self):
        shaft = [p for p in self.calc(load("rfq-002"))["parts"] if p["part"] == "SH-25-150"][0]
        self.assertEqual((shaft["stock"]["bar_dia"], shaft["stock"]["length"]), (30, 155))
        self.assertAlmostEqual(shaft["stock"]["weight_kg"], 0.860, places=2)
        self.assertAlmostEqual(shaft["stock"]["material_cost_per_unit"], 9.46, places=2)

    def test_same_facts_same_price(self):
        a = json.dumps(self.calc(load("rfq-001")), sort_keys=True)
        for _ in range(5):
            self.assertEqual(a, json.dumps(self.calc(load("rfq-001")), sort_keys=True))

    def test_rfq001_reference_prices_locked(self):
        # If this fails, the tables or the code changed: update expected.json on purpose, never by accident.
        orders = self.calc(load("rfq-001"))["orders"]
        self.assertEqual([o["lines"][0]["unit_price"] for o in orders], [107.74, 88.99])
        self.assertEqual([o["lead_time_days"] for o in orders], [20, 20])

    def test_r6_only_on_the_op_with_the_tight_feature(self):
        ops = {o["id"]: o for o in self.calc(load("rfq-001"))["parts"][0]["ops"]}
        self.assertTrue(ops["OP10"]["r6"])
        self.assertFalse(ops["OP20"]["r6"])
        self.assertFalse(ops["OP30"]["r6"])
        self.assertAlmostEqual(ops["OP10"]["minutes"], ops["OP10"]["minutes_base"] * 1.25, places=2)

    def test_minimum_order_value(self):
        res = self.calc({"parts": [small_part()], "orders": [{"name": "5", "lines": [{"part": "T-1", "qty": 5}]}]})
        o = res["orders"][0]
        self.assertGreater(o["min_order_topup"], 0)
        self.assertEqual(o["net"], 1500)

    def test_no_standard_bar_is_an_error_not_a_guess(self):
        res = self.calc({"parts": [small_part(final_dia=98, features=[])],
                         "orders": [{"name": "x", "lines": [{"part": "T-1", "qty": 10}]}]})
        self.assertTrue(res["errors"])
        self.assertIn("largest standard bar", res["errors"][0])
        self.assertFalse(res["orders"][0]["all_priced"])

    def test_unknown_material_is_an_error(self):
        res = self.calc({"parts": [small_part(material="M9")], "orders": []})
        self.assertIn("not in materials.md", res["errors"][0])

    def test_non_round_part_is_an_error(self):
        res = self.calc({"parts": [small_part(shape="block")], "orders": []})
        self.assertIn("round bar only", res["errors"][0])

    def test_measured_time_beats_the_standard(self):
        rfq = load("rfq-001")
        rfq["parts"][0]["history_times"] = [{"op": "OP30", "minutes": 11, "source": "Q-2026-0412"}]
        op30 = [o for o in self.calc(rfq)["parts"][0]["ops"] if o["id"] == "OP30"][0]
        self.assertEqual(op30["minutes"], 11)
        self.assertTrue(op30["from_history"])

    def test_anodize_above_r7_area_is_an_error(self):
        res = self.calc({"parts": [small_part(material="M1", final_dia=90, final_length=100, finish={"anodize": True})],
                         "orders": []})
        self.assertIn("R7", res["errors"][0])

    def test_price_list_is_the_single_source(self):
        tmp = tempfile.mkdtemp()
        try:
            for n in ("rates.md", "materials.md", "times.md"):
                shutil.copy(os.path.join(PRICING, n), tmp)
            path = os.path.join(tmp, "rates.md")
            with open(path, encoding="utf-8") as f:
                txt = f.read()
            with open(path, "w", encoding="utf-8") as f:
                f.write(txt.replace("| 240 ₪ לשעה |", "| 300 ₪ לשעה |"))
            changed = pc.calculate(load("rfq-001"), pc.load_pricing(tmp))
            base = self.calc(load("rfq-001"))
            self.assertGreater(changed["orders"][0]["lines"][0]["unit_price"], base["orders"][0]["lines"][0]["unit_price"])
            self.assertNotEqual(changed["pricing_hash"], base["pricing_hash"])
        finally:
            shutil.rmtree(tmp)

    def test_band_contains_nominal(self):
        for o in self.calc(load("rfq-002"))["orders"]:
            for l in o["lines"]:
                self.assertLessEqual(l["unit_price_low"], l["unit_price"])
                self.assertLessEqual(l["unit_price"], l["unit_price_high"])

    def test_cli_exit_codes(self):
        tmp = tempfile.mkdtemp()
        try:
            good, bad = os.path.join(tmp, "g.json"), os.path.join(tmp, "b.json")
            with open(good, "w", encoding="utf-8") as f:
                json.dump(load("rfq-001"), f)
            broken = copy.deepcopy(load("rfq-001"))
            broken["parts"][0]["material"] = "M9"
            with open(bad, "w", encoding="utf-8") as f:
                json.dump(broken, f)
            out = os.path.join(tmp, "o.json")
            self.assertEqual(pc.main(["--pricing", PRICING, "--in", good, "--out", out]), 0)
            self.assertEqual(pc.main(["--pricing", PRICING, "--in", bad, "--out", out]), 2)
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
