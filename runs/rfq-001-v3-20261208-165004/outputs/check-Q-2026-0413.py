
import json,re,html
from openpyxl import load_workbook
O="/mnt/session/outputs/"; QN="Q-2026-0413"
schema=json.load(open("/mnt/session/uploads/tools/result.schema.json"))
res=json.load(open(O+f"result-{QN}.json",encoding="utf-8"))
errs=[]
TY={"object":dict,"array":list,"string":str,"integer":int,"number":(int,float),"null":type(None)}
def val(x,s,p="$"):
    t=s.get("type")
    if t:
        ts=t if isinstance(t,list) else [t]
        if not any(isinstance(x,TY[k]) and not (k in("integer","number") and isinstance(x,bool)) for k in ts): errs.append(f"{p}: type {type(x).__name__} not {t}"); return
    if "enum" in s and x not in s["enum"]: errs.append(f"{p}: enum")
    if "pattern" in s and isinstance(x,str) and not re.search(s["pattern"],x): errs.append(f"{p}: pattern")
    if isinstance(x,dict):
        for k in s.get("required",[]):
            if k not in x: errs.append(f"{p}: missing {k}")
        for k,ss in s.get("properties",{}).items():
            if k in x: val(x[k],ss,p+"."+k)
    if isinstance(x,list) and "items" in s:
        for i,it in enumerate(x): val(it,s["items"],f"{p}[{i}]")
val(res,schema)
print("(a) schema:", "OK" if not errs else errs)
C=json.load(open(O+"calc.json",encoding="utf-8")); N=json.load(open(O+"calc-no-anodize.json",encoding="utf-8"))
# result copied from calc
ok = [ (l["unit_price"],l["line_total"]) for l in res["lines"] ] == [(o["lines"][0]["unit_price"],o["lines"][0]["line_total"]) for o in C["orders"]] and all(r["net"]==o["net"] and r["total"]==o["total"] and r["vat"]==o["vat"] and r["lead_time_days"]==o["lead_time_days"] for r,o in zip(res["orders"],C["orders"])) and res["pricing_hash"]==C["pricing_hash"]
print("(a2) result matches calc:",ok)
nums=set()
def walk(x):
    if isinstance(x,bool): return
    if isinstance(x,(int,float)): nums.add(round(float(x),2))
    elif isinstance(x,dict): [walk(v) for v in x.values()]
    elif isinstance(x,list): [walk(v) for v in x]
walk(C); walk(N)
def check(name,text):
    bad=[]
    for m in re.findall(r"(?<![\w.])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d{2})(?![\d])",text):
        v=round(float(m.replace(",","")),2)
        if v not in nums: bad.append(m)
    print(f"(b) {name}: money-like numbers not in calc:", sorted(set(bad)) or "none")
for f in (f"owner-brief-{QN}.html",f"quote-{QN}.html",f"reply-{QN}.md"):
    t=open(O+f,encoding="utf-8").read(); t=re.sub(r"<style.*?</style>","",t,flags=re.S); t=html.unescape(re.sub("<[^>]+>"," ",t))
    check(f,t)
wb=load_workbook(O+f"quote-{QN}.xlsx",data_only=True); bad=[]
for ws in wb:
    for row in ws.iter_rows():
        for c in row:
            if isinstance(c.value,float) and round(c.value,2) not in nums: bad.append(f"{ws.title}!{c.coordinate}={c.value}")
            if isinstance(c.value,str): pass
print("(b) xlsx numeric cells not in calc:", bad or "none")
for ws in wb:
    t=" ".join(str(c.value) for r in ws.iter_rows() for c in r if isinstance(c.value,str))
    if ws.title!="חישוב": check("xlsx "+ws.title,t)
q=open(O+f"quote-{QN}.html",encoding="utf-8").read()
hits=re.findall(r".{0,12}\b(?:R(?:10|[1-9])|M[1-4]|T[1-8])\b.{0,6}",q)
print("(c) codes in customer quote:", hits or "none")
b=open(O+f"owner-brief-{QN}.html",encoding="utf-8").read(); pre=b.split("5. איך חושב")[0]
print("(c2) codes in brief before section 5:", re.findall(r".{0,12}\b(?:R(?:10|[1-9])|M[1-4]|T[1-8])\b.{0,6}",pre) or "none")
