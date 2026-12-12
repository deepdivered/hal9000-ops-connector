#!/usr/bin/env python3
"""Multi-reader experiment (bake-off folder only). Run in harvest-ocr-base:
  python /w/multi.py   (mounts: bakeoff folder as /w rw, harvester tools as /t ro, books as /extras ro)
1) cells baseline: the harvester's cells.py on the born-digital gold pages -> bake/cells/tNN.txt
2) row-level merge: best segment of each reader, missing roll results filled from the other readers, validator is the judge.
Never accepts a row the validator rejects."""
import csv, os, re, sys, time, collections
sys.path.insert(0, "/w"); sys.path.insert(0, "/t")
import validate_roll_table as V
import pymupdf
ROW = re.compile(r"^[^\w]{0,3}(\d{1,3}(?:\s*[-\u2013\u2014]\s*\d{1,3})?)\s*[|.:)\]]?\s+\|?\s*(\S.*)$")
def die_of(d):
    k = "d" + d
    if k not in V.DOMAINS: V.DOMAINS[k] = list(range(1, int(d) + 1))
    return k
def rows_from(text):
    out = []
    for ln in text.splitlines():
        ln = re.sub(r"\s*\|\s*", " | ", ln.strip()).strip().strip("|").strip(); m = ROW.match(ln)
        if m: out.append([m.group(1), m.group(2)[:60]])
    return out
def segments(text, die):
    segs, cur, last = [], [], -1
    for r in rows_from(text):
        v, _ = V.parse_label(r[0], die); s = v[0] if v else -1
        if cur and s <= last: segs.append(cur); cur = []
        cur.append(r); last = s
    if cur: segs.append(cur)
    return segs
key = lambda r: (r["ok"], r["covered"] - len(r["problems"]))
def stitch(segs, die):
    have, rows = set(), []
    for sg in sorted(segs, key=lambda x: -len(x)):
        for r in sg:
            v, pr = V.parse_label(r[0], die)
            if v and not pr and not (set(v) & have): rows.append(list(r)); have |= set(v)
    rows.sort(key=lambda r: (V.parse_label(r[0], die)[0] or [999])[0]); return rows
def best_seg(text, die):
    segs = segments(text, die); cands = list(segs)
    if len(segs) > 1: cands.append(stitch(segs, die))
    best = None
    for s in cands:
        r = V.validate(s, die)
        if best is None or key(r) > key(best[0]): best = (r, s)
    return best
gold = list(csv.DictReader(open("/w/gold/gold_set.csv")))
if "--nocells" not in sys.argv:
    import cells
    os.makedirs("/w/bake/cells", exist_ok=True); docs = {}
    for n, g in enumerate(gold, 1):
        if g["group"] != "born-digital": continue
        try:
            d = docs.setdefault(g["pdf"], pymupdf.open("/extras/" + g["pdf"]))
            blocks = []
            for ch in cells.chains(d[int(g["page"]) - 1]):
                blocks.append("\n".join(f"{r['lo']}-{r['hi']} {r['text']}" if r["hi"] != r["lo"] else f"{r['lo']} {r['text']}" for r in ch["rows"]))
            txt = "\n\n".join(blocks)
        except Exception as e: txt = "ERROR " + str(e)[:100]
        open(f"/w/bake/cells/t{n:02d}.txt", "w").write(txt)
tools = sorted(t for t in os.listdir("/w/bake") if os.path.isdir(f"/w/bake/{t}") and t != "merge")
os.makedirs("/w/bake/merge", exist_ok=True)
stat = collections.defaultdict(collections.Counter); out = []
for n, g in enumerate(gold, 1):
    die = die_of(g["die"]); grp = g["group"]; res = {}
    for t in tools:
        f = f"/w/bake/{t}/t{n:02d}.txt"
        if not os.path.exists(f): continue
        b = best_seg(open(f, errors="ignore").read(), die)
        if b: res[t] = b
    if not res: out.append((n, grp, "-", 0, 0, 0, False, "no reader output")); continue
    for t, (r, s) in res.items(): stat[(grp, t)]["ok"] += r["ok"]
    stat[(grp, "ANY single")]["ok"] += any(r["ok"] for r, s in res.values())
    t0, (rb, sb) = max(res.items(), key=lambda kv: key(kv[1][0]))
    have = set()
    for r in sb:
        v, p = V.parse_label(r[0], die); have |= set(v)
    merged = [list(r) for r in sb]
    for t, (r2, s2) in sorted(res.items(), key=lambda kv: -key(kv[1][0])[1]):
        if t == t0: continue
        for r in s2:
            v, p = V.parse_label(r[0], die)
            if v and not p and not (set(v) & have): merged.append(list(r)); have |= set(v)
    merged.sort(key=lambda r: (V.parse_label(r[0], die)[0] or [999])[0])
    rm = V.validate(merged, die)
    stat[(grp, "MERGE")]["ok"] += rm["ok"]
    open(f"/w/bake/merge/t{n:02d}.txt", "w").write("\n".join(f"{a} | {b}" for a, b in merged))
    out.append((n, grp, t0, rb["covered"], rm["covered"], rm["expected"], rm["ok"], "; ".join(rm["problems"])[:100]))
for grp in ("born-digital", "scanned"):
    tot = sum(1 for g in gold if g["group"] == grp); print(f"== {grp} ({tot} pages)")
    for (gg, t), c in sorted(stat.items(), key=lambda kv: -kv[1]["ok"]):
        if gg == grp: print(f"  {t:14s} {c['ok']}")
print("still failing after merge (base reader, covered base->merged/expected):")
for o in out:
    if not o[6]: print("  t%02d %s %s %s->%s/%s %s" % (o[0], o[1][:4], o[2], o[3], o[4], o[5], o[7][:60]))
