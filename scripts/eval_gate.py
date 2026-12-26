#!/usr/bin/env python3
"""CI gate: re-checks the saved runs and blocks on any failure that is not already known.

eval_run.py exits 3 if anything fails, and two old runs do fail, for reasons that are part
of the project's history. So the gate compares against scripts/eval_baseline.json:
  - a new failure blocks
  - a known failure that now passes blocks until it is removed from the baseline
  - a run that was deleted, or added without being listed, blocks
Reads files only: no API, no cost, and it does not write eval.json.

What it cannot see: a change to the agent's instructions. The saved runs were made with the
old instructions, so a prompt change needs a new paid run (practice.md, step 5).

Usage (repo root):  python scripts/eval_gate.py
"""
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import eval_run as ev  # noqa: E402
import price_calc as pc  # noqa: E402

BASELINE = os.path.join(HERE, "eval_baseline.json")


def failures(result):
    return {c["id"]: c["detail"] for c in result["checks"] if c["result"] == "fail" and c["kind"] == "check"}


def compare(results, baseline):
    """List of reasons to block. Empty means the gate is green."""
    known_runs, problems, seen = baseline["runs"], [], set()
    for r in results:
        name = r["run"]
        seen.add(name)
        if name not in known_runs:
            problems.append(f"{name}: run is not listed in the baseline")
        known, now = known_runs.get(name, {}), failures(r)
        problems += [f"{name}: new failure {c}: {d}" for c, d in now.items() if c not in known]
        problems += [f"{name}: {c} no longer fails, remove it from the baseline" for c in known if c not in now]
    problems += [f"{name}: listed in the baseline but was not evaluated" for name in known_runs if name not in seen]
    return problems


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if ev.openpyxl is None:
        print("openpyxl is missing, v1 and v2 prices cannot be read: pip install -r requirements-dev.txt")
        return 2
    with open(BASELINE, encoding="utf-8") as f:
        baseline = json.load(f)
    P = pc.load_pricing(os.path.join(REPO, "seed", "pricing"))
    dirs = sorted(d for d in glob.glob(os.path.join(REPO, "runs", "*")) if os.path.isdir(d))
    results = ev.evaluate(dirs, P, write=False)
    problems = compare(results, baseline)
    passed, total = sum(r["passed"] for r in results), sum(r["total"] for r in results)
    known = sum(len(k) for k in baseline["runs"].values())
    print(f"\nevals: {passed}/{total} checks on {len(results)} saved runs, {known} known failures")
    for p in problems:
        print("BLOCK " + p)
    print("gate: RED" if problems else "gate: green")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
