
import re
def _type_ok(v,t):
    ts=t if isinstance(t,list) else [t]
    m={"object":dict,"array":list,"string":str,"null":type(None),"boolean":bool}
    for x in ts:
        if x=="integer" and isinstance(v,int) and not isinstance(v,bool): return True
        if x=="number" and isinstance(v,(int,float)) and not isinstance(v,bool): return True
        if x in m and isinstance(v,m[x]): return True
    return False
def validate(v,s,path="$"):
    errs=[]
    if "type" in s and not _type_ok(v,s["type"]): return [f"{path}: type {type(v).__name__} != {s['type']}"]
    if "enum" in s and v not in s["enum"]: errs.append(f"{path}: not in enum")
    if "pattern" in s and isinstance(v,str) and not re.search(s["pattern"],v): errs.append(f"{path}: pattern")
    if isinstance(v,dict):
        for k in s.get("required",[]):
            if k not in v: errs.append(f"{path}: missing {k}")
        for k,sub in s.get("properties",{}).items():
            if k in v: errs+=validate(v[k],sub,f"{path}.{k}")
    if isinstance(v,list) and "items" in s:
        for i,x in enumerate(v): errs+=validate(x,s["items"],f"{path}[{i}]")
    return errs
