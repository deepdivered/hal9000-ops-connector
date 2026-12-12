import csv, os, random, collections, re
def norm(s): return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
random.seed(7)
pdfs = {}
for r, _, fs in os.walk("/extras"):
    if "/harvest" in r: continue
    for f in fs:
        if f.lower().endswith(".pdf"): pdfs.setdefault(norm(os.path.splitext(f)[0]), os.path.join(r, f)[len("/extras/"):])
rows = [r for r in csv.DictReader(open("/w/gold/candidates.csv"))]
for r in rows: r["pdf"] = pdfs.get(norm(r["book"]), "")
rows = [r for r in rows if r["pdf"] and r["page"] and r["die"] in ("6","20","100","12","66","10","8","4","30","50")]
def pick(pool, n):
    by = collections.defaultdict(list)
    for r in pool: by[r["book"]].append(r)
    books = list(by); random.shuffle(books); out = []
    i = 0
    while len(out) < n and books:
        b = books[i % len(books)]
        if by[b]: out.append(by[b].pop(random.randrange(len(by[b]))))
        else: books.remove(b); continue
        i += 1
    return out
txt = [r for r in rows if r["page_engine"] == "text" and r["die"] in ("6","20","100","12","66") and abs(int(r["rows"]) - {"6":6,"20":20,"100":100,"12":12,"66":36}[r["die"]]) <= 2]
scan = [r for r in rows if r["page_engine"] != "text"]
tp = pick([r for r in txt if r["die"] == "6"], 10) + pick([r for r in txt if r["die"] == "20"], 15) + pick([r for r in txt if r["die"] == "100"], 15) + pick([r for r in txt if r["die"] in ("12","66")], 10)
sp = pick(scan, 25)
with open("/w/gold/gold_set.csv", "w", newline="") as fh:
    w = csv.writer(fh); w.writerow(["group","book","title","page","die","draft_rows","pdf"])
    for g, lst in (("born-digital", tp), ("scanned", sp)):
        for r in lst: w.writerow([g, r["book"], r["title"], r["page"], r["die"], r["rows"], r["pdf"]])
print("born-digital", len(tp), "books", len({r["book"] for r in tp}), "| scanned", len(sp), "books", len({r["book"] for r in sp}), "| pdfs mapped", len(pdfs))
print(collections.Counter(r["die"] for r in tp), collections.Counter(r["die"] for r in sp))
