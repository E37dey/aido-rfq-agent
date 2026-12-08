
import json, re, subprocess, sys
O="/mnt/session/outputs/"; QN="Q-2026-0414"
sys.path.insert(0,"/mnt/session/outputs")
try:
    import jsonschema
    def _v(r,s): jsonschema.validate(r,s); return []
except ImportError:
    from minischema import validate as _mv
    def _v(r,s): return _mv(r,s)
schema=json.load(open("/mnt/session/uploads/tools/result.schema.json")); res=json.load(open(O+f"result-{QN}.json"))
e=_v(res,schema); print("(a) schema:", e or "OK")
# numbers from calc files
vals=set()
def walk(x):
    if isinstance(x,dict): [walk(v) for v in x.values()]
    elif isinstance(x,list): [walk(v) for v in x]
    elif isinstance(x,(int,float)) and not isinstance(x,bool): vals.add(round(float(x),2))
for f in ("calc.json","calc-26pcs.json"): walk(json.load(open(O+f)))
c=json.load(open(O+"calc.json")); L=c["orders"][0]["lines"][0]
derived={417.38, 27.8, 78.0}  # gross margin = net - cost (1500-1082.62), % of net, machine minutes 20*(OP10+OP20)
def money_tokens(text):
    out=[]
    for m in re.finditer(r"(?<![\w.Ø])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d{2}|\d{3,})(?![\w.])",text):
        out.append(float(m.group(1).replace(",","")))
    return out
import html as H
from openpyxl import load_workbook
texts={}
for f in (f"owner-brief-{QN}.html",f"quote-{QN}.html",f"reply-{QN}.md"):
    t=open(O+f).read(); t=re.sub(r"<style>.*?</style>","",t,flags=re.S); t=re.sub(r"<[^>]+>"," ",t); texts[f]=H.unescape(t)
wb=load_workbook(O+f"quote-{QN}.xlsx",data_only=True)
xl=[]
for ws in wb:
    for row in ws.iter_rows():
        for cell in row:
            if isinstance(cell.value,(int,float)): xl.append(round(float(cell.value),4))
            elif isinstance(cell.value,str): xl+=money_tokens(cell.value)
ignore={2026.0,2027.0,2768.0,414.0}  # years, ISO 2768, quote number 0414
bad={}
for f,t in texts.items():
    b=[x for x in money_tokens(t) if round(x,2) not in vals and x not in derived and x not in ignore]
    if b: bad[f]=b
bx=[x for x in xl if round(x,2) not in vals and round(x,2) not in derived and x not in ignore and x>=100 and x!=round(x) or (x>=100 and round(x,2) not in vals and x not in ignore and x not in derived)]
if bx: bad["xlsx"]=sorted(set(bx))
print("(b) numbers not in calc:", bad or "none")
for k in ("unit_price","line_total"):
    for f,t in texts.items():
        if f.startswith("reply"): continue
        print("   ",k,L[k],f, (f"{L[k]:,.2f}" in t) or (f"{L[k]:,.0f}" in t))
q=texts[f"quote-{QN}.html"]+texts[f"reply-{QN}.md"]
codes=re.findall(r"\b(R(?:10|[1-9])|M[1-4]|T[1-8])\b",q)
print("(c) internal codes in customer quote/reply:", codes or "none")
print("brief words:", len(texts[f"owner-brief-{QN}.html"].split()))
