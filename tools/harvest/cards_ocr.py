"""Card-sheet reader (local only). Print-and-play card PDFs are pictures with no text layer and the cue words sit on
all four edges of each card, so every page is rendered, rotated four ways and OCR'd. Output per page: the text lines
found at each rotation with confidence. Nothing is guessed; low-confidence lines are kept but marked.
Usage: python cards_ocr.py <pdf> <out.json> [dpi]"""
import sys, json, os
from multiprocessing import Pool
import fitz, numpy as np, cv2, pytesseract

DPI = 300
ROTS = ((0, None), (90, cv2.ROTATE_90_CLOCKWISE), (180, cv2.ROTATE_180), (270, cv2.ROTATE_90_COUNTERCLOCKWISE))

def lines_of(img):
    d = pytesseract.image_to_data(img, config="--psm 11", output_type=pytesseract.Output.DICT)
    groups = {}
    for i, w in enumerate(d["text"]):
        w = w.strip()
        if not w or float(d["conf"][i]) < 0: continue
        k = (d["block_num"][i], d["par_num"][i], d["line_num"][i])
        groups.setdefault(k, []).append((d["left"][i], w, float(d["conf"][i])))
    out = []
    for g in groups.values():
        g.sort()
        txt = " ".join(w for _, w, _ in g)
        conf = sum(c for _, _, c in g) / len(g)
        if sum(ch.isalpha() for ch in txt) >= 3: out.append((txt, round(conf)))
    return out

def page(args):
    pdf, pno, dpi = args
    p = fitz.open(pdf)[pno]
    pix = p.get_pixmap(dpi=dpi)
    im = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n)[:, :, :3]
    g = cv2.cvtColor(im, cv2.COLOR_RGB2GRAY)
    res = {"page": pno + 1, "rot": {}}
    for rot, code in ROTS:
        r = g if code is None else cv2.rotate(g, code)
        res["rot"][rot] = lines_of(r)
    return res

if __name__ == "__main__":
    pdf, out = sys.argv[1], sys.argv[2]
    dpi = int(sys.argv[3]) if len(sys.argv) > 3 else DPI
    n = len(fitz.open(pdf))
    with Pool(int(os.environ.get("WORKERS", "3"))) as pool:
        pages = pool.map(page, [(pdf, i, dpi) for i in range(n)])
    json.dump({"pdf": os.path.basename(pdf), "dpi": dpi, "pages": pages}, open(out, "w"))
    print("cards_ocr done:", n, "pages ->", out)
