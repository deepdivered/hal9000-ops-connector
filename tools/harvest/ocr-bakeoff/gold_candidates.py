import json, os, glob, csv, collections
H = "/extras/harvest"
rows = []
for d in sorted(os.listdir(H)):
    p = os.path.join(H, d)
    tj = next((f for f in ("tables2.json", "tables4.json", "tables.json") if os.path.exists(os.path.join(p, f))), None)
    if not tj:
        continue
    try:
        tabs = json.load(open(os.path.join(p, tj)))
        pages = {x["page"]: x for x in json.load(open(os.path.join(p, "pages.json")))}
    except Exception:
        continue
    pdf = next((f for f in (d + ".pdf",) if os.path.exists(os.path.join("/extras", f))), "")
    for t in tabs:
        if not isinstance(t, dict) or t.get("kind") == "list" and not t.get("die"):
            continue
        pg = pages.get(t.get("page"), {})
        rows.append([d, t.get("title", ""), t.get("page"), t.get("die") or "", len(t.get("rows", [])), pg.get("engine", ""), pg.get("conf", ""), tj, pdf])
with open("/w/gold/candidates.csv", "w", newline="") as fh:
    w = csv.writer(fh); w.writerow(["book", "title", "page", "die", "rows", "page_engine", "page_conf", "tables_file", "pdf_at_extras_root"]); w.writerows(rows)
c = collections.Counter((r[3], "text" if r[5] == "text" else "scan/ocr") for r in rows)
print(len(rows), "candidate tables in", len({r[0] for r in rows}), "books")
for k, v in sorted(c.items(), key=lambda x: -x[1])[:15]: print(k, v)
print("pdf found for", sum(1 for r in rows if r[8]), "rows")
