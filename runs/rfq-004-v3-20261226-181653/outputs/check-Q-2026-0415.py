
import json, re, sys
O="/mnt/session/outputs/"; QN="Q-2026-0415"
try:
    import jsonschema
    jsonschema.validate(json.load(open(O+f"result-{QN}.json")), json.load(open("/mnt/session/uploads/tools/result.schema.json"))); print("schema OK")
except ImportError:
    TY={"object":dict,"array":list,"string":str,"integer":int,"number":(int,float),"null":type(None)}
    errs=[]
    def v(x,sc,path="$"):
        t=sc.get("type")
        if t:
            ts=t if isinstance(t,list) else [t]
            ok=any(isinstance(x,TY[k]) and not (k in("integer","number") and isinstance(x,bool)) for k in ts)
            if not ok: errs.append(f"{path}: type {type(x).__name__} not {t}"); return
        if "enum" in sc and x not in sc["enum"]: errs.append(f"{path}: not in enum")
        if "pattern" in sc and isinstance(x,str) and not re.search(sc["pattern"],x): errs.append(f"{path}: pattern")
        if isinstance(x,dict):
            for k in sc.get("required",[]):
                if k not in x: errs.append(f"{path}: missing {k}")
            for k,ps in sc.get("properties",{}).items():
                if k in x: v(x[k],ps,path+"."+k)
        if isinstance(x,list) and "items" in sc:
            for i,it in enumerate(x): v(it,sc["items"],f"{path}[{i}]")
    v(json.load(open(O+f"result-{QN}.json")), json.load(open("/mnt/session/uploads/tools/result.schema.json")))
    print("schema (built-in validator):", "OK" if not errs else errs)
c=json.load(open(O+"calc.json"))
vals=set()
def walk(x):
    if isinstance(x,dict): [walk(v) for v in x.values()]
    elif isinstance(x,list): [walk(v) for v in x]
    elif isinstance(x,(int,float)) and not isinstance(x,bool):
        vals.add(round(float(x),2)); vals.add(float(round(x)))
walk(c)
r=json.load(open(O+f"result-{QN}.json"))
for ln in r["lines"]: assert ln["unit_price"] in vals and ln["line_total"] in vals
for od in r["orders"]: assert od["net"] in vals and od["vat"] in vals and od["total"] in vals
assert r["calc_version"]==c["calc_version"] and r["pricing_hash"]==c["pricing_hash"]
from openpyxl import load_workbook
xl=" ".join(str(cell.value) for ws in load_workbook(O+f"quote-{QN}.xlsx",data_only=True) for row in ws.iter_rows() for cell in row if cell.value is not None)
for name,txt in [("brief",open(O+f"owner-brief-{QN}.html").read()),("quote",open(O+f"quote-{QN}.html").read()),("xlsx",xl),("reply",open(O+f"reply-{QN}.md").read())]:
    t=re.sub(r"<style.*?</style>","",txt,flags=re.S)
    money=re.findall(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d{2}\b",t)
    bad=[m for m in money if float(m.replace(",","")) not in vals]
    print(name,"money tokens:",sorted(set(money)),"NOT in calc:",sorted(set(bad)))
q=re.sub(r"<style.*?</style>","",open(O+f"quote-{QN}.html").read(),flags=re.S)
print("codes in quote:",re.findall(r"\b(R(?:10|[1-9])|M[1-4]|T[1-8])\b",q))
b=open(O+f"owner-brief-{QN}.html").read(); sec5=b.find("<h2>5.")
print("codes in brief outside sec5:",re.findall(r"\b(R(?:10|[1-9])|M[1-4]|T[1-8])\b",re.sub(r"<style.*?</style>","",b[:sec5],flags=re.S)))
print("reply first line:",open(O+f"reply-{QN}.md").readline().strip())
