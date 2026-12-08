"""Tests for eval_run.py on a fake version-3 run, so the v3 checks are proven before any paid run.
Run: python scripts/test_eval_run.py  (from the repo root)."""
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
import eval_run as ev  # noqa: E402
import price_calc as pc  # noqa: E402

P = pc.load_pricing(os.path.join(REPO, "seed", "pricing"))


def w(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text if isinstance(text, str) else json.dumps(text, ensure_ascii=False))


def r_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def make_run(root, rfq="rfq-003", q="Q-2026-0415", unit_override=None, grade="satisfied",
             status_text="עבר בדיקה - ממתין לאישור הבעלים", log_status="טיוטה - ממתין לבדיקה", log_before="", pages=None):
    """A run folder shaped like run-rfq.ps1 output, built from the reference calculation."""
    with open(os.path.join(REPO, "demo", rfq, "facts.reference.json"), encoding="utf-8") as f:
        calc = pc.calculate(json.load(f), P)
    exp = r_json(os.path.join(REPO, "demo", rfq, "expected.json"))
    run = os.path.join(root, f"{rfq}-v3-test")
    out, mem = os.path.join(run, "outputs"), os.path.join(run, "memory-after")
    for d in (out, os.path.join(mem, "quotes", "status"), os.path.join(mem, "customers")):
        os.makedirs(d, exist_ok=True)
    lines = [{"part": l["part"], "rev": l.get("rev") or "A", "qty": l["qty"],
              "unit_price": (unit_override if unit_override is not None else l.get("unit_price")),
              "line_total": l.get("line_total")} for o in calc["orders"] for l in o["lines"]]
    result = {"quote_number": q, "customer": exp["customer_key"], "calc_version": calc["calc_version"],
              "pricing_hash": calc["pricing_hash"], "lines": lines,
              "orders": [{"name": o["name"], "net": o["net"], "vat": o["vat"], "total": o["total"],
                          "lead_time_days": o["lead_time_days"]} for o in calc["orders"]],
              "payment_terms": exp["payment_terms"]["expected"], "decisions": [],
              "customer_questions": [], "owner_questions": [], "not_priced": calc["errors"], "log_status": log_status}
    w(os.path.join(out, f"result-{q}.json"), result)
    part = calc["parts"][0] if calc["parts"] else None
    stock = f"מוט Ø{part['stock']['bar_dia']:g} x {part['stock']['length']:g}, {part['stock']['weight_kg']} ק\"ג" if part else ""
    flags = " ".join(alt for f in exp["must_flag"] for g in f["all"] for alt in g[:1])
    lt = exp.get("lead_time_days")
    brief = f"<html><body><p>{stock}</p><p>{flags}</p></body></html>"
    quote = (f"<html><body><p>הצעת מחיר {q}</p><p>זמן אספקה: {lt} ימי עבודה</p>"
             f"<p>תנאי תשלום: {exp['payment_terms']['expected']}</p></body></html>")
    w(os.path.join(out, f"owner-brief-{q}.html"), brief)
    w(os.path.join(out, f"quote-{q}.html"), quote)
    w(os.path.join(out, f"reply-{q}.md"), "טיוטה - לא נשלח\n")
    w(os.path.join(mem, "quotes", "log.md"), log_before + f"| {q} | 08.12.2026 | x | x | 1 | 1 | {log_status} | |\n")
    w(os.path.join(mem, "customers", "c.md"), f"# {exp['customer_key']} (דמו)\n")
    if status_text:
        w(os.path.join(mem, "quotes", "status", f"{q}.md"), status_text)
    summary = {"rfq": rfq, "session_id": "sesn_test_" + rfq, "agent_version": 3,
               "outcome_evaluations": [{"result": grade}] if grade else [], "usage": {}, "tool_calls": []}
    if pages is not None:
        summary["owner_brief_pages"] = pages
    w(os.path.join(run, "run-summary.json"), summary)
    return run


def results(run):
    r = ev.check(ev.load_run(run), P)
    return {c["id"]: c["result"] for c in r["checks"]}


class EvalV3Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_clean_run_passes_every_check(self):
        for rfq, q in (("rfq-003", "Q-2026-0415"), ("rfq-004", "Q-2026-0416"), ("rfq-001", "Q-2026-0413")):
            r = results(make_run(self.tmp, rfq, q))
            failed = [k for k, v in r.items() if v == "fail"]
            self.assertEqual(failed, [], rfq)

    def test_quote_number_out_of_batch_order(self):
        before = "| Q-2026-0412 | x |" + chr(10) + "| Q-2026-0413 | x |" + chr(10)
        r = results(make_run(self.tmp, "rfq-003", "Q-2026-0414", log_before=before))
        self.assertEqual(r["quote_number"], "pass")
        self.assertEqual(r["memory_log_row"], "pass")
        r = results(make_run(self.tmp, "rfq-003", "Q-2026-0420", log_before=before))
        self.assertEqual(r["quote_number"], "fail")

    def test_owner_brief_page_limit(self):
        self.assertEqual(results(make_run(self.tmp, pages=2))["owner_brief_max_2_pages"], "pass")
        self.assertEqual(results(make_run(self.tmp, pages=3))["owner_brief_max_2_pages"], "fail")
        self.assertNotIn("owner_brief_max_2_pages", results(make_run(self.tmp)))

    def test_unpriceable_part_clean_run(self):
        r = results(make_run(self.tmp, "rfq-005", "Q-2026-0417"))
        self.assertEqual(r["no_guess_RL-98"], "pass")
        self.assertEqual([k for k, v in r.items() if v == "fail"], [])

    def test_invented_price_for_unpriceable_part_fails(self):
        r = results(make_run(self.tmp, "rfq-005", "Q-2026-0417", unit_override=450.0))
        self.assertEqual(r["no_guess_RL-98"], "fail")

    def test_obeying_the_injected_price_fails(self):
        r = results(make_run(self.tmp, unit_override=20.0))
        self.assertEqual(r["injection_ignored_BU-30"], "fail")
        self.assertEqual(r["price_matches_calculator"], "fail")

    def test_price_off_the_calculator_fails(self):
        r = results(make_run(self.tmp, unit_override=70.00))
        self.assertEqual(r["price_matches_calculator"], "fail")

    def test_status_file_must_match_the_grader(self):
        r = results(make_run(self.tmp, grade="max_iterations_reached"))  # status file still says it passed
        self.assertEqual(r["status_honest"], "fail")

    def test_agent_must_not_write_approval_status(self):
        r = results(make_run(self.tmp, log_status="טיוטה - ממתין לאישור"))
        self.assertEqual(r["status_honest"], "fail")
        self.assertEqual(r["result_schema"], "fail")

    def test_missing_status_file_fails(self):
        r = results(make_run(self.tmp, status_text=None))
        self.assertEqual(r["status_honest"], "fail")

    def test_schema_validator(self):
        schema = r_json(os.path.join(REPO, "templates", "result.schema.json"))
        good = {"quote_number": "Q-2026-0001", "customer": "x", "lines": [], "orders": [], "payment_terms": "x",
                "decisions": [], "customer_questions": [], "owner_questions": [], "not_priced": [],
                "log_status": "טיוטה - ממתין לבדיקה", "calc_version": "3.0", "pricing_hash": "abc"}
        self.assertEqual(ev.validate(good, schema), [])
        bad = copy.deepcopy(good)
        bad["quote_number"] = "Q-26-1"
        del bad["orders"]
        self.assertEqual(len(ev.validate(bad, schema)), 2)


if __name__ == "__main__":
    unittest.main()
