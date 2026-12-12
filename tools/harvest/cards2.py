"""Card reader v2 (local only, no AI). Print-and-play card sheets are pictures; cue words sit on the card edges.
v1 read whole pages. v2: finds each card on the sheet, reads every card on its own in four rotations with two OCR
engines (RapidOCR + Tesseract normal and inverted, for white-on-colour text), and keeps a cue as 'ok' only when both
engines agree. Output is grouped by card, with the edge each cue sits on. Text printed on most cards (deck name,
card type) is listed as 'labels', not cues. Nothing is guessed: unsure reads are kept and marked 'review'.
Usage: python cards2.py <pdf> <out.json> [dpi]     env WORKERS (default 6)"""
import sys, json, os, re, math
from difflib import SequenceMatcher
from collections import Counter
os.environ.setdefault("OMP_NUM_THREADS", "1")
from multiprocessing import Pool
import fitz, numpy as np, cv2, pytesseract

cv2.setNumThreads(1)
ROTS = ((0, None), (90, cv2.ROTATE_90_CLOCKWISE), (180, cv2.ROTATE_180), (270, cv2.ROTATE_90_COUNTERCLOCKWISE))
_rapid = None
_g = os.environ.get("GRID", "")  # e.g. GRID=2x3 (columns x rows) to force the card layout
GRID = tuple(int(v) for v in _g.lower().split("x")) if _g else None


def rapid():
    global _rapid
    if _rapid is None:
        from rapidocr_onnxruntime import RapidOCR
        _rapid = RapidOCR()
    return _rapid


def find_cards(im):
    H, W = im.shape[:2]
    m = (im.min(axis=2) < 235).astype(np.uint8) * 255
    k = max(9, int(W * 0.006)) | 1
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    boxes = []
    for c in cs:
        x, y, w, h = cv2.boundingRect(c)
        if w > 0.12 * W and h > 0.12 * H and w * h > 0.02 * W * H:
            boxes.append((x, y, w, h))
    if not boxes or max(b[2] * b[3] for b in boxes) > 0.45 * W * H:
        # cards printed edge to edge: take the sheet block and cut it into equal cards
        if not cs:
            return [(0, 0, W, H)], "page"
        x, y, w, h = cv2.boundingRect(max(cs, key=cv2.contourArea))
        if w * h < 0.2 * W * H:
            return [(0, 0, W, H)], "page"
        if GRID:
            c, r = GRID
        else:
            ok = [(c, r) for c in range(1, 5) for r in range(1, 5) if (w / c) * (h / r) <= 0.2 * W * H]
            c, r = min(ok, key=lambda g: (round(abs(math.log((w / g[0]) / (h / g[1]))), 2), g[0] * g[1]))
        cw, ch = w / c, h / r
        return ([(int(x + i * cw), int(y + j * ch), int(cw), int(ch)) for j in range(r) for i in range(c)],
                "grid%dx%d" % (c, r))
    mh = sorted(b[3] for b in boxes)[len(boxes) // 2]
    boxes.sort(key=lambda b: b[1])
    rows, cur = [], [boxes[0]]
    for b in boxes[1:]:
        if b[1] - cur[0][1] < 0.5 * mh:
            cur.append(b)
        else:
            rows.append(cur); cur = [b]
    rows.append(cur)
    return [b for r in rows for b in sorted(r)], "cards"


def tess(img):
    d = pytesseract.image_to_data(img, config="--psm 11", output_type=pytesseract.Output.DICT)
    g = {}
    for i, w in enumerate(d["text"]):
        w = w.strip(); c = float(d["conf"][i])
        if not w or c < 0:
            continue
        k = (d["block_num"][i], d["par_num"][i], d["line_num"][i])
        g.setdefault(k, []).append((d["left"][i], d["top"][i], d["left"][i] + d["width"][i],
                                    d["top"][i] + d["height"][i], w, c))
    out = []
    for ws in g.values():
        ws.sort()
        out.append(dict(t=" ".join(w[4] for w in ws), c=sum(w[5] for w in ws) / len(ws),
                        x0=min(w[0] for w in ws), y0=min(w[1] for w in ws),
                        x1=max(w[2] for w in ws), y1=max(w[3] for w in ws)))
    return out


def rap(bgr):
    res, _ = rapid()(bgr)
    out = []
    for box, t, s in res or []:
        xs = [p[0] for p in box]; ys = [p[1] for p in box]
        out.append(dict(t=t, c=float(s) * 100, x0=min(xs), y0=min(ys), x1=max(xs), y1=max(ys)))
    return out


def blocks(lines):
    """Join stacked lines of one cue into one block."""
    out = []
    for l in sorted(lines, key=lambda l: (l["y0"], l["x0"])):
        h = max(1, l["y1"] - l["y0"])
        for b in out:
            if (l["y0"] - b["y1"] < 0.8 * h and l["y0"] > b["y0"] + 0.5 * b["h"]
                    and min(l["x1"], b["x1"]) - max(l["x0"], b["x0"]) > 0 and abs(h - b["h"]) < 0.5 * h):
                b["t"] += " " + l["t"]; b["c"] = min(b["c"], l["c"])
                b["x0"] = min(b["x0"], l["x0"]); b["x1"] = max(b["x1"], l["x1"]); b["y1"] = max(b["y1"], l["y1"])
                break
        else:
            out.append(dict(l, h=h))
    return out


def norm(t):
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9' -]", "", t.upper())).strip(" -'")


def unrot(x, y, rot, W, H):
    if rot == 0: return x, y
    if rot == 90: return y, H - 1 - x
    if rot == 180: return W - 1 - x, H - 1 - y
    return W - 1 - y, x


def edge(cx, cy):
    d = {"left": cx, "right": 1 - cx, "top": cy, "bottom": 1 - cy}
    e = min(d, key=d.get)
    return e if d[e] < 0.25 else "center"


def read_card(rgb):
    H, W = rgb.shape[:2]
    imgs = {rot: (rgb if code is None else cv2.rotate(rgb, code)) for rot, code in ROTS}
    cand = []
    for rot, r in imgs.items():
        cand += [("rapid", rot, b) for b in blocks(rap(cv2.cvtColor(r, cv2.COLOR_RGB2BGR)))]
    if not any(b["c"] >= 60 for _, _, b in cand):
        return []
    for rot, r in imgs.items():
        g = cv2.cvtColor(r, cv2.COLOR_RGB2GRAY)
        for img in (g, 255 - g):
            cand += [("tess", rot, b) for b in blocks(tess(img))]
    found = []
    for eng, rot, b in cand:
        n = norm(b["t"])
        if sum(ch.isalpha() for ch in n) < 3 or b["c"] < 40:
            continue
        cx, cy = unrot((b["x0"] + b["x1"]) / 2, (b["y0"] + b["y1"]) / 2, rot, W, H)
        found.append(dict(n=n, c=b["c"], eng=eng, rot=rot, cx=cx / W, cy=cy / H))
    found.sort(key=lambda f: -f["c"])
    cl = []
    for f in found:
        for c in cl:
            if (abs(f["cx"] - c["cx"]) < 0.15 and abs(f["cy"] - c["cy"]) < 0.15
                    and SequenceMatcher(None, f["n"], c["n"]).ratio() >= 0.85):
                c["m"].append(f); break
        else:
            cl.append(dict(n=f["n"], cx=f["cx"], cy=f["cy"], m=[f]))
    cues = []
    for c in cl:
        engs = {f["eng"] for f in c["m"]}; best = max(f["c"] for f in c["m"])
        status = "ok" if len(engs) == 2 else ("single" if best >= 85 else ("review" if best >= 65 else None))
        if not status:
            continue
        votes = Counter(f["n"] for f in c["m"])
        top = max(votes.values())
        text = max((f for f in c["m"] if votes[f["n"]] == top), key=lambda f: f["c"])["n"]
        tm = [f for f in c["m"] if f["eng"] == "tess"] or c["m"]
        cues.append(dict(text=text, conf=round(best), engines=sorted(engs), status=status,
                         edge=edge(c["cx"], c["cy"]), rot=max(tm, key=lambda f: f["c"])["rot"],
                         x=round(c["cx"], 2), y=round(c["cy"], 2)))
    cues.sort(key=lambda q: (q["edge"], q["y"], q["x"]))
    return cues


def page(args):
    pdf, pno, dpi = args
    try:
        pix = fitz.open(pdf)[pno].get_pixmap(dpi=dpi)
        im = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n)[:, :, :3].copy()
        boxes, mode = find_cards(im)
        return [dict(page=pno + 1, slot=i + 1, grid=mode, box=[int(v) for v in b],
                     cues=read_card(im[b[1]:b[1] + b[3], b[0]:b[0] + b[2]])) for i, b in enumerate(boxes)]
    except Exception as e:
        return [dict(page=pno + 1, slot=0, grid="error", box=[], cues=[], error=repr(e))]


if __name__ == "__main__":
    pdf, out = sys.argv[1], sys.argv[2]
    dpi = int(sys.argv[3]) if len(sys.argv) > 3 else 400
    n = len(fitz.open(pdf))
    with Pool(int(os.environ.get("WORKERS", "6"))) as pool:
        cards = [c for p in pool.map(page, [(pdf, i, dpi) for i in range(n)], chunksize=1) for c in p]
    live = [c for c in cards if c["cues"]]
    freq = Counter(t for c in live for t in {q["text"] for q in c["cues"]})
    lim = max(4, 0.15 * len(live))
    labels = sorted(t for t, k in freq.items() if k >= lim)
    for c in cards:
        c["labels"] = [q["text"] for q in c["cues"] if q["text"] in labels]
        c["cues"] = [q for q in c["cues"] if q["text"] not in labels]
    front = [c for c in cards if c["cues"]]
    st = Counter(q["status"] for c in front for q in c["cues"])
    summ = dict(pdf=os.path.basename(pdf), dpi=dpi, pages=n, regions=len(cards),
                grid=dict(Counter(c["grid"] for c in cards)), cards_with_cues=len(front),
                cues=dict(st), cues_per_card=dict(sorted(Counter(len(c["cues"]) for c in front).items())),
                labels=labels)
    json.dump(dict(summary=summ, cards=cards), open(out, "w"), indent=1)
    print("cards2:", json.dumps(summ))
