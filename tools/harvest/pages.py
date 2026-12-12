"""Page text with OCR fallback (local only).
Engines per page: PDF text layer (PyMuPDF) -> Tesseract -> RapidOCR (PaddleOCR models, slower, better on bad scans).
Rule: use the text layer if it looks like real text; else Tesseract; if Tesseract confidence is low, also run
RapidOCR and keep whichever scores higher. Pages with low final confidence are flagged for review."""
import os, re, json
os.environ.setdefault("OMP_NUM_THREADS", "1")
import fitz, numpy as np, cv2, pytesseract
from multiprocessing import Pool

cv2.setNumThreads(1)
DPI = int(os.environ.get("OCR_DPI", "300"))
FORCE = os.environ.get("HARVEST_FORCE_OCR") == "1"
_rapid = None

def rapid():
    global _rapid
    if _rapid is None:
        from rapidocr_onnxruntime import RapidOCR
        _rapid = RapidOCR()
    return _rapid

VOWEL = re.compile(r"[aeiouyAEIOUY]")
CONS = re.compile(r"[^aeiouyAEIOUY\W\d_]{5,}")

def good_text(t):
    w = t.split()
    if len(w) < 25:
        return False
    ok = sum(c.isalnum() or c.isspace() or c in ".,;:'\"()-/%+&!?$" for c in t) / max(len(t), 1)
    words = [x.strip(".,;:()'\"") for x in w]
    long_ = [x for x in words if len(x) >= 4 and x.isalpha()]
    if len(long_) < 10:
        return ok > 0.9
    bad = sum(1 for x in long_ if not VOWEL.search(x) or CONS.search(x)) / len(long_)
    return ok > 0.85 and bad < 0.12

def _bin(img):
    small = cv2.resize(img, None, fx=0.25, fy=0.25)
    return cv2.threshold(small, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]

def _sharp(img):
    return float(np.var(_bin(img).sum(axis=1)))

def _rot(img, a):
    h, w = img.shape
    M = cv2.getRotationMatrix2D((w / 2, h / 2), a, 1.0)
    return cv2.warpAffine(img, M, (w, h), flags=cv2.INTER_CUBIC, borderValue=255)

def deskew(img):
    pts = cv2.findNonZero(_bin(img))
    if pts is None or len(pts) < 500:
        return img
    a = cv2.minAreaRect(pts)[-1]
    if a > 45: a -= 90
    if a < -45: a += 90
    if abs(a) < 0.4 or abs(a) > 10:
        return img
    best, bs = img, _sharp(img)
    for cand in (a, -a):
        r = _rot(img, cand); s = _sharp(r)
        if s > bs: best, bs = r, s
    return best

def prep(g):
    g = cv2.fastNlMeansDenoising(g, None, 8, 7, 21)
    g = deskew(g)
    return cv2.createCLAHE(2.0, (8, 8)).apply(g)

def tess(g):
    d = pytesseract.image_to_data(g, lang="eng", config="--oem 1 --psm 3", output_type=pytesseract.Output.DICT)
    lines, confs = {}, []
    for i, t in enumerate(d["text"]):
        if not t.strip():
            continue
        c = float(d["conf"][i])
        if c >= 0: confs.append(c)
        lines.setdefault((d["block_num"][i], d["par_num"][i], d["line_num"][i]), []).append(t)
    text = "\n".join(" ".join(v) for v in lines.values())
    return text, (sum(confs) / len(confs) if confs else 0.0), len(confs)

def rapid_ocr(g):
    res, _ = rapid()(cv2.cvtColor(g, cv2.COLOR_GRAY2BGR))
    if not res:
        return "", 0.0, 0
    items = []
    for box, txt, sc in res:
        xs = [p[0] for p in box]; ys = [p[1] for p in box]
        items.append((min(xs), min(ys), max(xs), max(ys), txt, float(sc)))
    W = g.shape[1]
    cross = [i for i in items if i[0] < W * 0.47 and i[2] > W * 0.53]
    left = [i for i in items if (i[0] + i[2]) / 2 < W / 2]
    right = [i for i in items if (i[0] + i[2]) / 2 >= W / 2]
    cols = [left, right] if (len(cross) < 0.08 * len(items) and len(left) >= 6 and len(right) >= 6) else [items]
    out = []
    for col in cols:
        line, cy = [], None
        for it in sorted(col, key=lambda i: i[1]):
            c = (it[1] + it[3]) / 2; h = max(it[3] - it[1], 1)
            if line and abs(c - cy) < 0.5 * h:
                line.append(it)
            else:
                if line: out.append(" ".join(x[4] for x in sorted(line, key=lambda x: x[0])))
                line = [it]
            cy = c
        if line: out.append(" ".join(x[4] for x in sorted(line, key=lambda x: x[0])))
    return "\n".join(out), sum(i[5] for i in items) / len(items) * 100, len(items)

def process(a):
    path, pno = a
    page = fitz.open(path)[pno]
    t = page.get_text("text")
    if not FORCE and good_text(t):
        return dict(page=pno + 1, engine="text", conf=100.0, text=t, review=False)
    pix = page.get_pixmap(dpi=DPI, colorspace=fitz.csGRAY)
    g = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width].copy()
    g = prep(g)
    tt, tc, tn = tess(g)
    eng, txt, c = "tesseract", tt, tc
    if tc < 82 or tn < 15:
        rt, rc, rn = rapid_ocr(g)
        if rn and (rc > tc + 3 or tn < 15):
            eng, txt, c = "rapidocr", rt, rc
    words = len(txt.split())
    if words < 5 and len(t.split()) > 0 and not FORCE:
        eng, txt = "text-weak", t
    review = c < 65 and words >= 10
    return dict(page=pno + 1, engine=eng, conf=round(c, 1), tess=round(tc, 1), text=txt, review=review)

def get_pages(pdf, out):
    meta, txt = os.path.join(out, "pages.json"), os.path.join(out, "pages.txt")
    if os.path.exists(meta) and os.path.exists(txt) and os.path.getmtime(meta) > os.path.getmtime(pdf):
        parts = re.split(r"\n=====PAGE \d+=====\n", open(txt).read())[1:]
        print("  reusing cached pages for", os.path.basename(pdf))
        return [p.rstrip("\n") for p in parts]
    n = len(fitz.open(pdf))
    with Pool(int(os.environ.get("WORKERS", "4"))) as p:
        res = p.map(process, [(pdf, i) for i in range(n)], chunksize=2)
    with open(txt, "w") as f:
        for r in res:
            f.write("\n=====PAGE %d=====\n%s\n" % (r["page"], r["text"]))
    json.dump([{k: v for k, v in r.items() if k != "text"} for r in res], open(meta, "w"), indent=0)
    eng = {}
    for r in res: eng[r["engine"]] = eng.get(r["engine"], 0) + 1
    print("  pages by engine:", eng, "| flagged for review:", [r["page"] for r in res if r["review"]][:30])
    return [r["text"] for r in res]
