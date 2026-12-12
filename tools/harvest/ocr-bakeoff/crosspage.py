import sys,csv; sys.path.insert(0,"/t"); sys.path.insert(0,"/w")
import cells, pymupdf, validate_roll_table as V
g=list(csv.DictReader(open("/w/gold/gold_set.csv")))
def die_of(d):
    k="d"+d
    if k not in V.DOMAINS: V.DOMAINS[k]=list(range(1,int(d)+1))
    return k
ok=0
for n in (18,26,27,29,31,33,34,35,38,39,40):
    r=g[n-1]; die=die_of(r["die"]); d=pymupdf.open("/extras/"+r["pdf"]); pg=int(r["page"])-1
    rows=[]; nxt=1; pages=0
    for q in range(pg,min(len(d),pg+12)):
        ch=[c for c in cells.chains(d[q]) if c["first"]==nxt] if q==pg else [c for c in cells.chains(d[q]) if c["first"]==nxt]
        if q==pg:  # same page: take all chains in order of first roll
            cs=sorted(cells.chains(d[q]),key=lambda c:c["first"]); ch=[]
            for c in cs:
                if c["first"]==nxt: ch.append(c); nxt=c["rows"][-1]["hi"]+1
        else:
            cs=sorted(cells.chains(d[q]),key=lambda c:c["first"]); ch=[]
            for c in cs:
                if c["first"]==nxt: ch.append(c); nxt=c["rows"][-1]["hi"]+1
        if not ch: break
        pages+=1
        for c in ch: rows+=[[f"{x['lo']}-{x['hi']}" if x["hi"]!=x["lo"] else str(x["lo"]),x["text"][:60]] for x in c["rows"]]
        if nxt>int(r["die"]): break
    v=V.validate(rows,die); ok+=v["ok"]
    print("t%02d %s pages=%d %d/%d %s"%(n,"PASS" if v["ok"] else "fail",pages,v["covered"],v["expected"],"; ".join(v["problems"])[:70]))
print("PASS",ok)
