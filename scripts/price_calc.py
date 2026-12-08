#!/usr/bin/env python3
"""Deterministic price calculator for the RFQ agent (agent version 3).

The agent reads the drawing and writes the *facts* (material, dimensions, features,
tolerances, finish, quantities) to a JSON file. This script turns those facts into
times, costs and prices from the shop's own tables. The same facts always give the
same price, and every number carries the code of the table row it came from.

The tables are read from the pricing folder (rates.md, materials.md, times.md),
so a change in the price list changes the result without touching this code.

Usage:
    python price_calc.py --pricing /mnt/memory/shop-pricing --in rfq.json --out calc.json [--md calc.md]

Exit codes: 0 = every line priced; 2 = some line could not be priced (see "errors");
1 = bad input file.
Standard library only, so it runs in an offline container.
"""
import argparse
import hashlib
import json
import math
import os
import re
import sys
from decimal import Decimal, ROUND_HALF_UP

CALC_VERSION = "3.0"
VAT = 0.18                      # rules.md section 6
LEAD_BASE, LEAD_SUB = 15, 5     # rules.md section 3
BAND_LOW, BAND_HIGH = 0.85, 1.30  # times.md, "calibration"


# ---------------------------------------------------------------- table parsing
NUM = re.compile(r"\d+(?:[.,]\d+)*")


def _nums(text):
    out = []
    for m in NUM.findall(text):
        # "1,500" is a thousands separator; "2.70" is a decimal point
        out.append(float(m.replace(",", "")))
    return out


def _rows(md):
    """Yield (code, cells) for every table row whose first cell is a code."""
    for line in md.splitlines():
        line = line.strip()
        if not line.startswith("|") or set(line) <= set("|-: "):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if cells and re.fullmatch(r"[A-Z]+(-[A-Z]+)?\d+", cells[0]):
            yield cells[0], cells[1:]


def load_pricing(folder):
    texts = {}
    for name in ("rates.md", "materials.md", "times.md"):
        path = os.path.join(folder, name)
        if not os.path.exists(path):
            raise SystemExit(f"missing pricing file: {path}")
        with open(path, encoding="utf-8") as f:
            texts[name] = f.read()

    rates = {code: _nums(cells[-1]) for code, cells in _rows(texts["rates.md"])}
    need = {"R1": 1, "R2": 1, "R3": 1, "R4": 1, "R5": 1, "R6": 1, "R7": 3, "R8": 2, "R9": 1, "R10": 1}
    for code, n in need.items():
        if len(rates.get(code, [])) < n:
            raise SystemExit(f"rates.md: cannot read {code}")

    materials = {}
    for code, cells in _rows(texts["materials.md"]):
        price, density = _nums(cells[1])[0], _nums(cells[2])[0]
        materials[code] = {"name": cells[0], "price_per_kg": price, "density": density}
    m = re.search(r"הקוטר הסופי \+ (\d+(?:\.\d+)?)", texts["materials.md"])
    l = re.search(r"האורך הסופי \+ (\d+(?:\.\d+)?)", texts["materials.md"])
    b = re.search(r"קטרי מוט סטנדרטיים[^:]*:\s*([0-9 ,.]+)", texts["materials.md"])
    if not (m and l and b):
        raise SystemExit("materials.md: cannot read the stock-size rules")
    bars = sorted(_nums(b.group(1)))

    times, factors = {}, {}
    for code, cells in _rows(texts["times.md"]):
        if code.startswith("F-"):
            factors[code[2:]] = _nums(cells[-1])[0]
        else:
            times[code] = _nums(cells[-1])
    for code in ("T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8"):
        if code not in times:
            raise SystemExit(f"times.md: cannot read {code}")

    digest = hashlib.sha256("".join(texts[n] for n in sorted(texts)).encode("utf-8")).hexdigest()[:12]
    return {
        "rates": rates, "materials": materials, "bars": bars,
        "dia_allow": float(m.group(1)), "len_allow": float(l.group(1)),
        "times": times, "factors": factors, "hash": digest,
    }


# ---------------------------------------------------------------- helpers
def r2(x):
    return float(Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def r0(x):
    return float(Decimal(str(x)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def cyl_cm3(d, length):
    return math.pi / 4 * d * d * length / 1000.0


class PartError(Exception):
    pass


# ---------------------------------------------------------------- one part
def price_part(spec, P):
    pid = spec.get("part")
    if not pid:
        raise PartError("part number missing")
    mat = P["materials"].get(spec.get("material"))
    if not mat:
        raise PartError(f"{pid}: material code {spec.get('material')!r} is not in materials.md. Owner question, no price.")
    if spec.get("shape", "turned") != "turned":
        raise PartError(f"{pid}: shape {spec.get('shape')!r} has no stock rule in materials.md (round bar only). Owner question, no price.")
    D, L = float(spec["final_dia"]), float(spec["final_length"])

    # raw stock (materials.md)
    need = D + P["dia_allow"]
    bars = [b for b in P["bars"] if b >= need]
    if not bars:
        raise PartError(f"{pid}: needs a bar of at least {need:g} mm, the largest standard bar is {max(P['bars']):g} mm. Owner question, no price.")
    sd, sl = bars[0], L + P["len_allow"]
    stock_cm3 = cyl_cm3(sd, sl)
    stock_kg = stock_cm3 * mat["density"] / 1000.0
    mat_unit = stock_kg * mat["price_per_kg"]

    T, R = P["times"], P["rates"]
    fac = P["factors"].get(spec["material"], None)
    if fac is None:
        raise PartError(f"{pid}: no material factor F-{spec['material']} in times.md. Owner question, no price.")

    # operations: two turning sides, one milling op per direction group
    face_cm3 = cyl_cm3(sd, (sl - L) / 2.0)
    ops = {}
    for side in (1, 2):
        ops[f"OP{side}0"] = {"id": f"OP{side}0", "machine": "turning", "rate": "R1", "setup": "R3",
                             "items": [("T1", T["T1"][0], "טעינה ופריקה")],
                             "cut": [("T2", T["T2"][0] + T["T2"][1] * face_cm3, f"פייסינג צד {side}")],
                             "tight": []}
    groups = []
    for i, f in enumerate(spec.get("features", [])):
        kind = f.get("type")
        if kind in ("od_turn", "bore", "thread"):
            op = ops[f"OP{int(f.get('side', 1))}0"]
        elif kind in ("mill_holes", "keyway"):
            g = f.get("group", "main")
            if g not in groups:
                groups.append(g)
            oid = f"OP{(2 + groups.index(g) + 1)}0"
            if oid not in ops:
                ops[oid] = {"id": oid, "machine": "milling", "rate": "R2", "setup": "R4",
                            "items": [("T1", T["T1"][0], "טעינה ופריקה"), ("T6", T["T6"][0], "מיקום בכרסום")],
                            "cut": [], "tight": []}
            op = ops[oid]
        else:
            raise PartError(f"{pid}: feature #{i + 1} has unknown type {kind!r}. Owner question, no price.")

        if kind == "od_turn":
            d, ln = float(f["dia"]), float(f["length"])
            if d > sd:
                raise PartError(f"{pid}: feature Ø{d:g} is larger than the stock bar Ø{sd:g}")
            v = cyl_cm3(sd, ln) - cyl_cm3(d, ln)
            op["cut"].append(("T3", T["T3"][0] + T["T3"][1] * v, f"חריטה Ø{d:g} x {ln:g}"))
        elif kind == "bore":
            d, ln = float(f["dia"]), float(f["depth"])
            v = cyl_cm3(d, ln)
            op["cut"].append(("T4", T["T4"][0] + T["T4"][1] * v, f"קדח Ø{d:g} x {ln:g}"))
        elif kind == "thread":
            ln = float(f["length"])
            op["cut"].append(("T5", T["T5"][0] + T["T5"][1] * ln, f"הברגה {f.get('label', '')} x {ln:g}".strip()))
        elif kind == "mill_holes":
            n, dep = int(f.get("count", 1)), float(f["depth"])
            op["cut"].append(("T7", n * (T["T7"][0] + T["T7"][1] * dep), f"{n} חורים Ø{float(f['dia']):g} x {dep:g}"))
        elif kind == "keyway":
            ln = float(f["length"])
            op["cut"].append(("T8", T["T8"][0] + T["T8"][1] * ln, f"חריץ שגם {f.get('width', '')}x{ln:g}"))
        if f.get("tight"):
            op["tight"].append(f.get("tight_reason") or kind)

    history = {h["op"]: h for h in spec.get("history_times", [])}
    out_ops = []
    for oid in sorted(ops):
        op = ops[oid]
        base = sum(t for _, t, _ in op["items"]) + fac * sum(t for _, t, _ in op["cut"])
        r6 = bool(op["tight"])
        minutes = base * (1 + R["R6"][0] / 100.0) if r6 else base
        source = "תקן (times.md)"
        if oid in history:
            minutes = float(history[oid]["minutes"])
            source = f"נמדד בפועל: {history[oid].get('source', 'quote-history')}"
        out_ops.append({
            "id": oid, "machine": op["machine"], "rate_code": op["rate"], "setup_code": op["setup"],
            "rate_per_hour": R[op["rate"]][0], "setup_cost": R[op["setup"]][0],
            "steps": [{"code": c, "minutes": round(t if c in ("T1", "T6") else t * fac, 3), "what": w}
                      for c, t, w in op["items"] + op["cut"]],
            "material_factor": fac, "r6": r6, "r6_reason": op["tight"],
            "minutes_base": round(base, 3), "minutes": round(minutes, 3),
            "from_history": oid in history, "source": source,
        })

    finish = spec.get("finish", {}) or {}
    area_dm2 = (2 * math.pi / 4 * D * D + math.pi * D * L) / 10000.0
    if finish.get("anodize") and area_dm2 > R["R7"][1]:
        raise PartError(f"{pid}: part area ~{area_dm2:.2f} dm² is above the {R['R7'][1]:g} dm² that R7 covers. Owner question, no price.")
    heat = spec.get("heat_treat", {}) or {}
    if heat.get("harden") and spec["material"] != "M2":
        raise PartError(f"{pid}: R8 covers hardening of C45 only. Owner question, no price.")
    part_kg = cyl_cm3(D, L) * mat["density"] / 1000.0

    return {
        "part": pid, "rev": spec.get("rev"), "material": spec["material"], "material_name": mat["name"],
        "stock": {"bar_dia": sd, "length": sl, "min_dia_needed": need, "weight_kg": round(stock_kg, 4),
                  "material_cost_per_unit": round(mat_unit, 4), "codes": [spec["material"]]},
        "ops": out_ops,
        "anodize": bool(finish.get("anodize")), "area_dm2": round(area_dm2, 3),
        "harden": bool(heat.get("harden")), "part_weight_kg": round(part_kg, 4),
    }


def line_cost(part, qty, P, scale=1.0):
    R = P["rates"]
    material = qty * part["stock"]["material_cost_per_unit"]
    machining = r5 = setup = 0.0
    for op in part["ops"]:
        mins = op["minutes"] if op["from_history"] else op["minutes"] * scale
        c = qty * mins * op["rate_per_hour"] / 60.0
        machining += c
        r5 += c * R["R5"][0] / 100.0
        setup += op["setup_cost"]
    anod = max(qty * R["R7"][0], R["R7"][2]) if part["anodize"] else 0.0
    hard = max(qty * part["part_weight_kg"] * R["R8"][0], R["R8"][1]) if part["harden"] else 0.0
    cost = material + machining + r5 + setup + anod + hard
    price = cost * (1 + R["R9"][0] / 100.0)
    unit = r2(price / qty)
    return {
        "material": round(material, 2), "machining": round(machining, 2), "r5": round(r5, 2),
        "setup": round(setup, 2), "anodize": round(anod, 2), "harden": round(hard, 2),
        "cost": round(cost, 2), "margin": round(price - cost, 2),
        "unit_price": unit, "line_total": r0(unit * qty),
    }


# ---------------------------------------------------------------- whole RFQ
def calculate(rfq, P):
    parts, errors = {}, []
    for spec in rfq.get("parts", []):
        try:
            parts[spec["part"]] = price_part(spec, P)
        except PartError as e:
            errors.append(str(e))
        except (KeyError, ValueError, TypeError) as e:
            errors.append(f"{spec.get('part', '?')}: bad or missing field {e}")

    orders = []
    for order in rfq.get("orders", []):
        lines, ok = [], True
        for ln in order["lines"]:
            p = parts.get(ln["part"])
            if not p:
                ok = False
                lines.append({"part": ln["part"], "qty": ln["qty"], "priced": False})
                continue
            q = int(ln["qty"])
            nominal = line_cost(p, q, P)
            low = line_cost(p, q, P, BAND_LOW)["unit_price"]
            high = line_cost(p, q, P, BAND_HIGH)["unit_price"]
            lines.append({"part": ln["part"], "rev": p["rev"], "qty": q, "priced": True,
                          **nominal, "unit_price_low": low, "unit_price_high": high})
        subtotal = sum(l["line_total"] for l in lines if l["priced"])
        minimum = P["rates"]["R10"][0]
        topup = r0(minimum - subtotal) if ok and subtotal < minimum else 0.0
        net = subtotal + topup
        sub = any(parts[l["part"]]["anodize"] or parts[l["part"]]["harden"] for l in lines if l["priced"])
        orders.append({
            "name": order.get("name", ""), "lines": lines, "all_priced": ok,
            # an order with an unpriced line gets no total: a partial sum would look like a price
            "subtotal": subtotal if ok else None, "min_order_topup": topup if ok else None,
            "net": net if ok else None, "vat": r0(net * VAT) if ok else None,
            "total": r0(net * (1 + VAT)) if ok else None,
            "lead_time_days": LEAD_BASE + (LEAD_SUB if sub else 0),
            "lead_time_rule": "rules.md 3: 15 ימי עבודה" + (" + 5 לקבלן משנה" if sub else ""),
        })

    return {
        "calc_version": CALC_VERSION, "pricing_hash": P["hash"], "rfq": rfq.get("rfq"),
        "parts": list(parts.values()), "orders": orders, "errors": errors,
        "notes": [
            "זמני המחזור הם זמני תקן מ-times.md (סינתטיים, לא מכוילים). טווח המחיר: 0.85 עד 1.30 מזמן התקן.",
            "R6 חל רק על פעולה עם IT7 או הדוק יותר, או Ra 1.6 או חלק יותר. טולרנס גאומטרי לבד לא מפעיל אותו.",
            "שטח לאנודייז ומשקל להקשיה מחושבים לפי מעטפת החלק (קוטר ואורך סופיים), הערכת יתר מכוונת.",
        ],
    }


def to_markdown(res):
    out = [f"# חישוב מחיר ({res['rfq']}), מחשבון {res['calc_version']}, מחירון {res['pricing_hash']}", ""]
    for p in res["parts"]:
        s = p["stock"]
        out += [f"## {p['part']} rev {p['rev']}, {p['material_name']} ({p['material']})", "",
                f"חומר גלם: מוט Ø{s['bar_dia']:g} x {s['length']:g} מ\"מ, {s['weight_kg']:.3f} ק\"ג, {s['material_cost_per_unit']:.2f} ₪ ליחידה ({p['material']})", "",
                "| פעולה | מכונה | תעריף | דקות | R6 | מקור |", "|---|---|---|---|---|---|"]
        for op in p["ops"]:
            out.append(f"| {op['id']} | {op['machine']} | {op['rate_code']} {op['rate_per_hour']:g} ₪/ש' | {op['minutes']:.2f} | "
                       f"{'כן: ' + ', '.join(op['r6_reason']) if op['r6'] else 'לא'} | {op['source']} |")
        out.append("")
    for o in res["orders"]:
        out += [f"## הזמנה: {o['name']}", "", "| חלק | כמות | חומר | עיבוד | R5 | setup | אנודייז | הקשיה | עלות | מחיר ליח' | טווח | סה\"כ |",
                "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for l in o["lines"]:
            if not l["priced"]:
                out.append(f"| {l['part']} | {l['qty']} | לא תומחר, ראו שגיאות |||||||||| ")
                continue
            out.append(f"| {l['part']} | {l['qty']} | {l['material']:,.2f} | {l['machining']:,.2f} | {l['r5']:,.2f} | {l['setup']:,.0f} | "
                       f"{l['anodize']:,.0f} | {l['harden']:,.0f} | {l['cost']:,.2f} | {l['unit_price']:,.2f} | "
                       f"{l['unit_price_low']:,.2f}-{l['unit_price_high']:,.2f} | {l['line_total']:,.0f} |")
        if o["all_priced"]:
            out += ["", f"לפני מע\"מ: {o['net']:,.0f} ₪ (השלמה למינימום R10: {o['min_order_topup']:,.0f}). מע\"מ 18%: {o['vat']:,.0f}. "
                    f"סה\"כ: {o['total']:,.0f} ₪. זמן אספקה: {o['lead_time_days']} ימי עבודה.", ""]
        else:
            out += ["", "להזמנה הזאת אין סה\"כ: יש בה שורה שלא תומחרה.", ""]
    if res["errors"]:
        out += ["## לא תומחר (שאלה לבעלים)", ""] + [f"- {e}" for e in res["errors"]] + [""]
    out += ["## הנחות", ""] + [f"- {n}" for n in res["notes"]]
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pricing", required=True, help="folder with rates.md, materials.md, times.md")
    ap.add_argument("--in", dest="inp", required=True, help="RFQ facts JSON written by the agent")
    ap.add_argument("--out", required=True, help="calc.json to write")
    ap.add_argument("--md", help="optional markdown summary to write")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        with open(a.inp, encoding="utf-8") as f:
            rfq = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        print(f"cannot read {a.inp}: {e}", file=sys.stderr)
        return 1
    P = load_pricing(a.pricing)
    res = calculate(rfq, P)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    if a.md:
        with open(a.md, "w", encoding="utf-8") as f:
            f.write(to_markdown(res))
    for o in res["orders"]:
        prices = ", ".join(f"{l['part']} x{l['qty']}: {l['unit_price']:.2f}" for l in o["lines"] if l["priced"])
        tail = f"net {o['net']:.0f} | total {o['total']:.0f}" if o["all_priced"] else "NOT PRICED"
        print(f"{o['name']}: {prices} | {tail}")
    for e in res["errors"]:
        print("ERROR:", e)
    return 2 if res["errors"] or not all(o["all_priced"] for o in res["orders"]) else 0


if __name__ == "__main__":
    sys.exit(main())
