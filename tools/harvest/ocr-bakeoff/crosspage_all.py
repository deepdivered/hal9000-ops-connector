"""Test of crosspage.py logic on ALL 50 born-digital gold pages: same-page only versus joined across following pages (up to 12)."""
import sys,csv; sys.path.insert(0,"/t"); sys.path.insert(0,"/w")
import cells, pymupdf, validate_roll_table as V
g=list(csv.DictReader(open("/w/gold/gold_set.csv")))
def die_of(d):
    k="d"+d
    if k not in V.DOMAINS: V.DOMAINS[k]=list(range(1,int(d)+1))
    return k
def join(d,pg,die,maxp):
    rows=[]; nxt=1; pages=0
    for q in range(pg,min(len(d),pg+maxp)):
        cs=sorted(cells.chains(d[q]),key=lambda c:c["first"]); ch=[]
        for c in cs:
            if c["first"]==nxt: ch.append(c); nxt=c["rows"][-1]["hi"]+1
        if not ch: break
        pages+=1
        md=int(die[1:])
        for c in ch: rows+=[[f"{x['lo']}-{min(x['hi'],md)}" if min(x["hi"],md)!=x["lo"] else str(x["lo"]),x["text"][:60]] for x in c["rows"] if x["lo"]<=md]
        if nxt>int(die[1:]): break
    return V.validate(rows,die),pages
a=b=0; lost=[]; fail=[]
for n,r in enumerate(g,1):
    if r["group"]!="born-digital": continue
    cells._PC.clear(); die=die_of(r["die"]); d=pymupdf.open("/extras/"+r["pdf"]); pg=int(r["page"])-1
    v1,_=join(d,pg,die,1); v2,p=join(d,pg,die,12); a+=v1["ok"]; b+=v2["ok"]
    if v1["ok"] and not v2["ok"]: lost.append(n)
    if not v2["ok"]: fail.append((n,v2["covered"],v2["expected"],"; ".join(v2["problems"])[:45]))
print("same page only:",a,"/50   joined across pages:",b,"/50   passed before but fail now:",lost)
for f in fail: print("  fail t%02d %d/%d %s"%f)
