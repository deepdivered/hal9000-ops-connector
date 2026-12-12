import csv, os, collections
pdfs = {}
for r, _, fs in os.walk("/extras"):
    if "/harvest" in r: continue
    for f in fs: pdfs.setdefault(os.path.splitext(f)[0], os.path.join(r, f)[len("/extras/"):])
rows = [r for r in csv.DictReader(open("/w/gold/candidates.csv")) if r["page_engine"] != "text"]
b = collections.Counter(r["book"] for r in rows)
print(len(b), "scan/ocr books;", sum(1 for k in b if k in pdfs), "have a source file by exact name")
for k, v in b.most_common(12): print(v, k[:50], "->", pdfs.get(k, "NO MATCH")[-40:])
miss = [k for k in b if k not in pdfs][:6]
print("unmatched sample:", miss)
print([n for n in pdfs if n.lower().startswith(miss[0][:8].lower())][:3] if miss else "")
