#!/usr/bin/env python3
"""Docling pass = step 3 of the table reader cascade (text -> cells -> Docling -> Claude review queue).
Looks at tables4.json of each book, takes roll tables (die set) that are NOT ok/ok-inferred and NOT toc, lets Docling read the
page and the next page, parses numbered rows and judges them with validate_roll_table. Writes <book>/docling4.json (all tries,
full rows, best draft even when it fails) and page pictures for the failures in <book>/review/. tables4.py applies the cache
(docling_apply.py) so reruns of tables4 keep the result. Needs docling (harvest-ocr-docling image or laptop ~/ocr-env), pymupdf.
Usage: docling_pass.py <harvest base> <books root> <slug>=<pdf relative to books root> ...   or   --books-file <file with slug=rel lines>
Env: TIMEBOX=<seconds> stop after that long (rerun resumes; done tables are skipped); REDO=1 ignore the cache."""
import sys, os, re, json, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import validate_roll_table as V
OKS = {"ok", "ok-inferred"}
ROW = re.compile(r"^[^\w]{0,3}(\d{1,3}(?:\s*[-–—]\s*\d{1,3})?)\s*[|.:)\]]?\s+\|?\s*(\S.*)$")
def dkey(d):
    k = "d" + str(d)
    if k not in V.DOMAINS: V.DOMAINS[k] = list(range(1, int(d) + 1))
    return k
def parse_rows(text):
    out = []
    for ln in text.splitlines():
        ln = re.sub(r"\s*\|\s*", " | ", ln.strip()).strip().strip("|").strip(); m = ROW.match(ln)
        if m: out.append([m.group(1), m.group(2)[:400]])
    return out
def segments(rows, die):
    segs, cur, last = [], [], -1
    for r in rows:
        v, _ = V.parse_label(r[0], die); s = v[0] if v else -1
        if cur and s <= last: segs.append(cur); cur = []
        cur.append(r); last = s
    if cur: segs.append(cur)
    return segs
def to_rows(seg, die):
    out = []
    for lab, rest in seg:
        v, _ = V.parse_label(lab, die)
        if not v: continue
        parts = [x.strip() for x in rest.split(" | ")]
        r = {"lo": v[0], "hi": v[-1], "text": " ".join(parts)}
        if len(parts) > 1: r["cells"] = parts
        out.append(r)
    return out
def main():
    a = sys.argv[1:]
    base, root = a[0], a[1]; pairs = []
    if a[2] == "--books-file":
        for ln in open(a[3]):
            s, _, rel = ln.rstrip("\n").partition("=")
            if s: pairs.append((s, rel))
    else:
        for x in a[2:]:
            s, _, rel = x.partition("="); pairs.append((s, rel))
    from docling.document_converter import DocumentConverter, PdfFormatOption
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    po = PdfPipelineOptions(); po.do_ocr = False; po.do_table_structure = True
    conv = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=po)})
    box = float(os.environ.get("TIMEBOX", "0")); t0 = time.time(); stop = False
    for slug, rel in pairs:
        tp = os.path.join(base, slug, "tables4.json"); pdf = os.path.join(root, rel)
        if not os.path.exists(tp) or not os.path.exists(pdf): continue
        tabs = json.load(open(tp)); cp = os.path.join(base, slug, "docling4.json")
        cache = [] if os.environ.get("REDO") or not os.path.exists(cp) else json.load(open(cp))
        done = {(c["page"], c["title"]) for c in cache}; doc = None; pages = {}; changed = False
        for t in tabs:
            if not t.get("die") or t.get("status") in OKS or t.get("status") == "toc": continue
            k = (t["page"], t["title"])
            if k in done: continue
            if box and time.time() - t0 > box: stop = True; break
            e = dict(page=t["page"], title=t["title"], die=str(t["die"]), status_before=t.get("status"), ok=False)
            try:
                txt = ""
                for pg in (t["page"], t["page"] + 1):
                    if pg not in pages:
                        try: pages[pg] = conv.convert(pdf, page_range=(pg, pg)).document.export_to_markdown()
                        except Exception:
                            if pg == t["page"]: raise
                            pages[pg] = ""
                    txt += pages[pg] + "\n"
                die = dkey(t["die"]); best = None
                for sg in segments(parse_rows(txt), die):
                    v = V.validate(sg, die); key = (v["ok"], v["covered"] - len(v["problems"]))
                    if best is None or key > best[0]: best = (key, sg, v)
                if best:
                    e.update(ok=bool(best[2]["ok"]), covered=best[2]["covered"], expected=best[2]["expected"], problems=best[2]["problems"][:4], rows=to_rows(best[1], die))
            except Exception as ex: e["error"] = str(ex)[:200]
            if not e["ok"]:
                try:
                    rd = os.path.join(base, slug, "review"); os.makedirs(rd, exist_ok=True); png = os.path.join(rd, "p%03d.png" % t["page"])
                    try:
                        import fitz; doc = doc or fitz.open(pdf); doc[t["page"] - 1].get_pixmap(dpi=110).save(png)
                    except ImportError:
                        import pypdfium2; doc = doc or pypdfium2.PdfDocument(pdf); doc[t["page"] - 1].render(scale=1.5).to_pil().save(png)
                    e["image"] = "review/p%03d.png" % t["page"]
                except Exception: pass
            cache.append(e); changed = True
            json.dump(cache, open(cp, "w"), indent=0)
        print(slug, "tried", len(cache), "ok", sum(1 for c in cache if c["ok"]), flush=True)
        if stop: print("timebox reached, rerun to continue"); break
main()
