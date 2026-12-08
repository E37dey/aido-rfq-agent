#!/usr/bin/env python3
"""Builds the synthetic demo drawings for rfq-003..rfq-005 as HTML, then PNG and PDF with headless Chrome.

Usage (repo root):  python scripts/tools/make_drawings.py
The drawings are simple on purpose (one side view, a title block, notes), in the same style as
FL-80-A and SH-25-150. Every one carries "DEMO DRAWING - SYNTHETIC DATA".
"""
import os
import shutil
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCALE = 3.0  # px per mm in the view

PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
@page {{ size: A4 landscape; margin: 0 }}
html,body {{ margin:0; width:1280px; height:905px; font-family: Arial, sans-serif; background:#fff }}
svg {{ display:block }}
</style></head><body>
<svg width="1280" height="905" viewBox="0 0 1280 905" xmlns="http://www.w3.org/2000/svg" font-family="Arial">
<rect x="31" y="30" width="1224" height="848" fill="none" stroke="#000" stroke-width="2"/>
<text x="122" y="176" font-size="13" font-weight="bold">SIDE VIEW</text>
{body}
<text x="92" y="628" font-size="11">NOTES:</text>
{notes}
<rect x="765" y="664" width="490" height="214" fill="#fff" stroke="#000" stroke-width="1.5"/>
{block}
<text x="46" y="865" font-size="9.5" fill="#c00000">DEMO DRAWING - SYNTHETIC DATA - NOT FOR MANUFACTURE</text>
</svg></body></html>"""


def title_block(rows):
    out = []
    for i, (k, v) in enumerate(rows):
        y = 697 + i * 29
        out.append(f'<text x="775" y="{y}" font-size="9" fill="#555">{k}</text>')
        out.append(f'<text x="912" y="{y}" font-size="11.5" font-weight="bold">{v}</text>')
        if i:
            out.append(f'<line x1="765" y1="{y - 19}" x2="1255" y2="{y - 19}" stroke="#bbb"/>')
    return "\n".join(out)


def dim_h(x1, x2, y, label):
    mid = (x1 + x2) / 2
    w = len(label) * 7 + 16
    return (f'<line x1="{x1}" y1="{y}" x2="{mid - w / 2}" y2="{y}" stroke="#000" stroke-width="0.8"/>'
            f'<line x1="{mid + w / 2}" y1="{y}" x2="{x2}" y2="{y}" stroke="#000" stroke-width="0.8"/>'
            f'<path d="M{x1 + 7},{y - 3.5} L{x1},{y} L{x1 + 7},{y + 3.5}" fill="none" stroke="#000" stroke-width="0.8"/>'
            f'<path d="M{x2 - 7},{y - 3.5} L{x2},{y} L{x2 - 7},{y + 3.5}" fill="none" stroke="#000" stroke-width="0.8"/>'
            f'<text x="{mid}" y="{y + 4}" font-size="11" text-anchor="middle">{label}</text>')


def cylinder(x, cy, length, dia, bore=None):
    h, w = dia * SCALE, length * SCALE
    s = f'<rect x="{x}" y="{cy - h / 2}" width="{w}" height="{h}" fill="none" stroke="#000" stroke-width="1.6"/>'
    if bore:
        bh = bore * SCALE
        s += (f'<line x1="{x}" y1="{cy - bh / 2}" x2="{x + w}" y2="{cy - bh / 2}" stroke="#000" stroke-width="1" stroke-dasharray="6 4"/>'
              f'<line x1="{x}" y1="{cy + bh / 2}" x2="{x + w}" y2="{cy + bh / 2}" stroke="#000" stroke-width="1" stroke-dasharray="6 4"/>')
    return s


def centerline(x1, x2, cy):
    return f'<line x1="{x1}" y1="{cy}" x2="{x2}" y2="{cy}" stroke="#555" stroke-width="0.7" stroke-dasharray="14 3 2 3"/>'


def notes(lines):
    return "\n".join(f'<text x="92" y="{640 + i * 12}" font-size="11">{i + 1}. {t}</text>' for i, t in enumerate(lines))


def drawing_bu30():
    x, cy = 160, 360
    body = (centerline(130, 300, cy) + cylinder(x, cy, 25, 30, bore=16)
            + '<text x="160" y="300" font-size="11.5" font-weight="bold">Ø30</text>'
            + '<text x="250" y="352" font-size="11.5" font-weight="bold">Ø16 H7 (+0.018/0) THRU</text>'
            + dim_h(x, x + 25 * SCALE, 440, "25"))
    return body, notes(["CHAMFER 0.5x45° ALL EDGES", "BREAK SHARP EDGES"]), title_block([
        ("PART NO.", "BU-30  rev A"), ("TITLE", "GUIDE BUSHING"), ("MATERIAL", "POM-C (ACETAL)"),
        ("FINISH", "-"), ("HEAT TREAT.", "-"), ("GENERAL TOL.", "ISO 2768-m"), ("CUSTOMER", "MICHSHUR YAM (DEMO)")])


def drawing_pn12():
    x, cy = 122, 360
    hole_x = x + (60 - 10) * SCALE
    body = (centerline(92, 330, cy) + cylinder(x, cy, 60, 12)
            + f'<circle cx="{hole_x}" cy="{cy}" r="{4 * SCALE / 2}" fill="none" stroke="#000" stroke-width="1.2"/>'
            + '<text x="122" y="330" font-size="11.5" font-weight="bold">Ø12 g6 (-0.006/-0.017)</text>'
            + f'<text x="{hole_x - 30}" y="395" font-size="11">Ø4 THRU (CROSS HOLE)</text>'
            + dim_h(x, x + 60 * SCALE, 440, "60") + dim_h(hole_x, x + 60 * SCALE, 470, "10"))
    return body, notes(["CHAMFER 0.5x45° BOTH ENDS", "Ra 0.8 ON Ø12 g6", "MATERIAL CERTIFICATE (EN 10204 3.1) REQUIRED"]), title_block([
        ("PART NO.", "PN-12-60  rev C"), ("TITLE", "HINGE PIN"), ("MATERIAL", "STAINLESS STEEL 304 (1.4301)"),
        ("FINISH", "PASSIVATE NOT REQUIRED"), ("HEAT TREAT.", "-"), ("GENERAL TOL.", "ISO 2768-f"), ("CUSTOMER", "ELEKTRO-MED (DEMO)")])


def drawing_rl98():
    x, cy = 122, 360
    body = (centerline(92, 520, cy) + cylinder(x, cy, 120, 98, bore=30)
            + '<text x="122" y="198" font-size="11.5" font-weight="bold">Ø98 h7 (0/-0.035)</text>'
            + '<text x="300" y="352" font-size="11.5" font-weight="bold">Ø30 H7 THRU</text>'
            + dim_h(x, x + 120 * SCALE, 540, "120"))
    return body, notes(["CHAMFER 1x45° ALL OUTER EDGES", "Ra 1.6 ON Ø98 AND Ø30", "RUNOUT Ø98 TO Ø30: 0.03"]), title_block([
        ("PART NO.", "RL-98  rev A"), ("TITLE", "CONVEYOR ROLLER"), ("MATERIAL", "STEEL C45 (1.0503)"),
        ("FINISH", "BLACK OXIDE NOT REQUIRED"), ("HEAT TREAT.", "-"), ("GENERAL TOL.", "ISO 2768-m"), ("CUSTOMER", "MESOOIM GALIL (DEMO)")])


DRAWINGS = [("rfq-003", "BU-30_revA", drawing_bu30), ("rfq-004", "PN-12-60_revC", drawing_pn12), ("rfq-005", "RL-98_revA", drawing_rl98)]


def chrome():
    for p in (os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
              os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
              os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
              shutil.which("chrome") or "", shutil.which("google-chrome") or ""):
        if p and os.path.exists(p):
            return p
    sys.exit("Chrome not found")


def main():
    exe = chrome()
    for rfq, name, fn in DRAWINGS:
        body, nts, block = fn()
        folder = os.path.join(REPO, "demo", rfq)
        os.makedirs(folder, exist_ok=True)
        src = os.path.join(REPO, "demo", "_drawings", name + ".html")
        os.makedirs(os.path.dirname(src), exist_ok=True)
        with open(src, "w", encoding="utf-8") as f:
            f.write(PAGE.format(body=body, notes=nts, block=block))
        url = "file:///" + src.replace("\\", "/")
        png, pdf = os.path.join(folder, name + ".png"), os.path.join(folder, name + ".pdf")
        subprocess.run([exe, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--window-size=1280,905",
                        f"--screenshot={png}", url], capture_output=True, timeout=120)
        subprocess.run([exe, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={pdf}", url],
                       capture_output=True, timeout=120)
        print(name, "png" if os.path.exists(png) else "NO PNG", "pdf" if os.path.exists(pdf) else "NO PDF")


if __name__ == "__main__":
    main()
