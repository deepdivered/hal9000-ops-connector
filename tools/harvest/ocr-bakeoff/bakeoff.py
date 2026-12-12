import csv, json, os, re, sys, time, subprocess, tempfile, glob
import pymupdf, cv2, numpy as np, pytesseract
sys.path.insert(0, "/w"); import validate_roll_table as V
TOOL = sys.argv[1]; ONLY = sys.argv[2] if len(sys.argv) > 2 else ""; LIM = int(os.environ.get("LIMIT", "999"))
OUT = f"/w/bake/{TOOL}"; os.makedirs(OUT, exist_ok=True); TMP = tempfile.mkdtemp()
ROW = re.compile(r"^[^\w]{0,3}(\d{1,3}(?:\s*[-–—]\s*\d{1,3})?)\s*[|.:)\]]?\s+\|?\s*(\S.*)$")
norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
def die_of(d):
    k = "d" + d
    if k not in V.DOMAINS: V.DOMAINS[k] = list(range(1, int(d) + 1))
    return k
def rows_from(text):
    out = []
    for ln in text.splitlines():
        ln = ln.strip().strip("|").strip(); m = ROW.match(ln)
        if m: out.append([m.group(1), m.group(2)[:60]])
    return out
def score(text, die):
    segs, cur, last = [], [], -1
    for r in rows_from(text):
        v, _ = V.parse_label(r[0], die); s = v[0] if v else -1
        if cur and s <= last: segs.append(cur); cur = []
        cur.append(r); last = s
    if cur: segs.append(cur)
    best = None
    for s in segs:
        r = V.validate(s, die)
        if best is None or (r["ok"], r["covered"] - len(r["problems"])) > (best["ok"], best["covered"] - len(best["problems"])): best = r
    return best or {"ok": False, "covered": 0, "expected": len(V.DOMAINS[die]), "problems": ["no rows found"]}
def raster(pdf, dpi=300):
    p = pymupdf.open(pdf)[0].get_pixmap(dpi=dpi)
    return cv2.cvtColor(np.frombuffer(p.samples, np.uint8).reshape(p.h, p.w, p.n)[:, :, :3], cv2.COLOR_RGB2GRAY)
as_img = lambda p: raster(p) if p.endswith(".pdf") else cv2.imread(p, cv2.IMREAD_GRAYSCALE)
tcfg = lambda p: "--psm 3" if p.endswith(".png") else "--psm 6"
def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    if r.returncode: raise RuntimeError((r.stderr or r.stdout)[-300:])
def md_of(d):
    f = glob.glob(d + "/**/*.md", recursive=True); return open(f[0]).read() if f else ""
def t_pdfplumber(p, scan):
    import pdfplumber
    with pdfplumber.open(p) as d:
        pg = d.pages[0]; tabs = pg.extract_tables({"vertical_strategy": "text", "horizontal_strategy": "text"})
        return "\n".join(" | ".join(c or "" for c in r) for t in tabs for r in t) + "\n" + (pg.extract_text() or "")
def t_pymupdf(p, scan):
    pg = pymupdf.open(p)[0]; tt = pg.find_tables(strategy="text")
    return "\n".join(" | ".join(c or "" for c in r) for t in tt.tables for r in t.extract()) + "\n" + pg.get_text(sort=True)
def t_camelot(p, scan):
    import camelot
    return "\n".join(" | ".join(map(str, r)) for t in camelot.read_pdf(p, flavor="stream") for r in t.df.values.tolist())
def t_ocrmypdf(p, scan):
    s = os.path.join(TMP, "s.txt")
    run(["ocrmypdf", "--rotate-pages", "--deskew", "--force-ocr", "--output-type", "pdf", "--sidecar", s] + (["--image-dpi", "200"] if p.endswith(".png") else []) + [p, os.path.join(TMP, "o.pdf")])
    return open(s).read()
def t_tesseract(p, scan): return pytesseract.image_to_string(as_img(p), config=tcfg(p))
def t_tess4(p, scan):
    g = as_img(p); best = (-1, "")
    for rot in (None, cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180, cv2.ROTATE_90_COUNTERCLOCKWISE):
        im = g if rot is None else cv2.rotate(g, rot)
        d = pytesseract.image_to_data(im, config=tcfg(p), output_type=pytesseract.Output.DICT)
        sc = sum(float(c) for c, w in zip(d["conf"], d["text"]) if len(w.strip()) > 2 and float(c) > 0)
        if sc > best[0]: best = (sc, pytesseract.image_to_string(im, config=tcfg(p)))
    return best[1]
_R = None
def t_rapidocr(p, scan):
    global _R
    if _R is None:
        from rapidocr_onnxruntime import RapidOCR; _R = RapidOCR()
    res, _ = _R(cv2.cvtColor(as_img(p), cv2.COLOR_GRAY2BGR)); lines, cur, cy = [], [], 0
    for b in sorted(res or [], key=lambda b: (b[0][0][1] + b[0][2][1]) / 2):
        y = (b[0][0][1] + b[0][2][1]) / 2; h = abs(b[0][2][1] - b[0][0][1]) or 10
        if cur and abs(y - cy) > h * 0.6: lines.append(cur); cur = []
        if not cur: cy = y
        cur.append(b)
    if cur: lines.append(cur)
    return "\n".join(" ".join(b[1] for b in sorted(l, key=lambda b: b[0][0][0])) for l in lines)
def t_marker(p, scan):
    o = os.path.join(TMP, "m"); subprocess.run(["rm", "-rf", o]); run(["marker_single", p, "--mode", "fast", "--output_dir", o]); return md_of(o)
def t_docling(p, scan):
    o = os.path.join(TMP, "d"); subprocess.run(["rm", "-rf", o])
    ocr = ["--ocr", "--force-ocr", "--ocr-engine", os.environ.get("DOC_ENGINE", "tesseract")] + ([] if os.environ.get("DOC_ENGINE") == "rapidocr" else ["--ocr-lang", "eng"]) if scan else ["--no-ocr"]
    run(["docling", p, "--table-mode", "accurate", "--to", "md", "--output", o] + ocr); return md_of(o)
def unhtml(t):
    t = re.sub(r"</t[dh]>\s*", " | ", t); t = re.sub(r"</tr>", "\n", t); return re.sub(r"<[^>]+>", "", t)
_PP = None
def t_ppstructure(p, scan):
    global _PP
    if _PP is None:
        os.environ["FLAGS_enable_pir_api"] = "0"; os.environ["FLAGS_use_mkldnn"] = os.environ.get("PP_MKLDNN", "0")
        from paddleocr import PPStructureV3
        _PP = PPStructureV3(cpu_threads=6, **(dict(text_detection_model_name="PP-OCRv5_mobile_det", text_recognition_model_name="PP-OCRv5_mobile_rec", use_textline_orientation=False) if os.environ.get("PP_FAST") == "1" else {}), device="cpu", enable_mkldnn=os.environ.get("PP_MKLDNN", "0") == "1", use_doc_orientation_classify=True, use_doc_unwarping=False, use_seal_recognition=False, use_formula_recognition=False, use_chart_recognition=False)
    return unhtml("\n".join(r.markdown["markdown_texts"] for r in _PP.predict(p)))
def t_mineru(p, scan):
    o = os.path.join(TMP, "mu"); subprocess.run(["rm", "-rf", o]); run(["mineru", "-p", p, "-o", o, "-b", "pipeline"]); return unhtml(md_of(o))
def t_doclingrapid(p, scan):
    os.environ["DOC_ENGINE"] = "rapidocr"; return t_docling(p, scan)
F = globals()["t_" + TOOL]
fh = open("/w/bake/results.csv", "a", newline=""); W = csv.writer(fh)
def log(*a): W.writerow([TOOL, *a]); fh.flush()
def attempt(p, scan):
    t0 = time.perf_counter()
    try: txt, err = F(p, scan), ""
    except Exception as e: txt, err = "", "ERROR " + str(e).replace("\n", " ")[:150]
    return txt, err, time.perf_counter() - t0
if ONLY in ("", "tables"):
    for n, r in enumerate(list(csv.DictReader(open("/w/gold/gold_set.csv")))[:LIM], 1):
        if os.environ.get("GROUP") and r["group"] != os.environ["GROUP"]: continue
        die = die_of(r["die"]); pg = int(r["page"]); one = os.path.join(TMP, f"t{n}.pdf")
        d = pymupdf.open("/extras/" + r["pdf"]); d.select([pg - 1]); d.save(one); d.close()
        txt, err, secs = attempt(one, r["group"] == "scanned")
        s = score(txt, die); ok = s["ok"] and not err
        info = err or f"{s['covered']}/{s['expected']}" + ("" if ok else " " + "; ".join(s["problems"])[:120])
        open(f"{OUT}/t{n:02d}.txt", "w").write(txt); os.remove(one)
        log(r["group"], f"t{n:02d} {r['book'][:40]} p{pg}", die, "", round(secs, 2), int(ok), info)
        print(f"BAKE {TOOL} table {n} {'PASS' if ok else 'fail'} {secs:.1f}s", flush=True)
if ONLY in ("", "cards"):
    for c in json.load(open("/w/gold/cards20.json"))[:LIM]:
        for rot in (0, 90, 180, 270):
            txt, err, secs = attempt(f"/w/gold/cards/{c['id']}_r{rot}.png", True)
            ok = not err and norm(c["confirmed"]) in norm(txt)
            open(f"{OUT}/{c['id']}_r{rot}.txt", "w").write(txt)
            log("card", c["id"], c["confirmed"], rot, round(secs, 2), int(ok), err or ("" if ok else "name not found"))
        print(f"BAKE {TOOL} card {c['id']} done", flush=True)
print("BAKE TOOL DONE", TOOL, flush=True)
