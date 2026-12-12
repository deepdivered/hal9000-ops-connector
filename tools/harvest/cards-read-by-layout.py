"""cards-read-by-layout: reads card faces by layout (center word / X-divided / half split), two engines per region.
Per region: RapidOCR and Tesseract (letters-only whitelist, both polarities) must agree to be 'ok'; otherwise 'review'.
Reuses layout detection and masking from se_pilot_layout.py. Faces only (odd pages).
Usage: python cards-read-by-layout.py <pdf> <fixed_hq_json> <old_clean_json> <outdir>"""
import sys, os, json, html, difflib, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('OMP_NUM_THREADS', '1')
import se_pilot_layout as L
import fitz, cv2, numpy as np, pytesseract
from multiprocessing import Pool
PDF, HQ, OLD, OUT = sys.argv[1:5]
os.makedirs(OUT + '/img', exist_ok=True)
_r = None
def rapid(bgr):
    global _r
    if _r is None:
        from rapidocr_onnxruntime import RapidOCR
        _r = RapidOCR()
    res, _ = _r(bgr)
    if not res: return '', 0
    items = sorted(res, key=lambda x: (round(x[0][0][1] / 40), x[0][0][0]))
    t = ' '.join(x[1] for x in items).upper(); c = sum(float(x[2]) for x in items) / len(items) * 100
    return t, round(c)
WL = "-c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-"
def tess(bgr):
    best = ('', 0, -1)
    g0 = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    for g in (g0, cv2.bitwise_not(g0)):
        g = cv2.createCLAHE(2.0, (8, 8)).apply(g)
        for psm in (6, 7):
            try: d = pytesseract.image_to_data(g, config='--psm %d %s' % (psm, WL), output_type=pytesseract.Output.DICT)
            except Exception: continue
            ws = [(t, float(c)) for t, c in zip(d['text'], d['conf']) if len(t.strip()) > 1 and float(c) > 40]
            if not ws: continue
            txt = ' '.join(t for t, c in ws).upper(); cf = sum(c for t, c in ws) / len(ws); sc = cf * (1 + 0.05 * min(len(txt), 30))
            if sc > best[2]: best = (txt, round(cf), sc)
    return best[0], best[1]
def zones(card):
    s_ = 200 / card.shape[1]; c = cv2.resize(card, None, fx=s_, fy=s_, interpolation=cv2.INTER_AREA)
    lab = cv2.cvtColor(c, cv2.COLOR_BGR2LAB).astype(np.float32); h, w = lab.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]; u = xx / w; v = yy / h
    inner = (u > .1) & (u < .9) & (v > .1) & (v < .9) & ((abs(u - .5) > .12) | (abs(v - .5) > .12))
    m = {'T': (v < u) & (v < 1 - u), 'B': (v > u) & (v > 1 - u), 'L': (u < v) & (u < 1 - v), 'R': (u > v) & (u > 1 - v)}
    return {k: np.median(lab[z & inner], axis=0) for k, z in m.items()}
def layout_contrast(card):
    z = zones(card); d = lambda a, b: float(np.linalg.norm(z[a] - z[b]))
    tb, lr, tl, tr = d('T', 'B'), d('L', 'R'), d('T', 'L'), d('T', 'R')
    if tb < 8 and lr < 8 and min(tl, tr) > 20: return 'x'
    if tb > 40 and lr < 10: return 'half-h'
    if lr > 40 and tb < 10: return 'half-v'
    return 'center'
def white_word(card):
    """cards-read-white-text-on-image: the word is white text over a picture. Mask the white pixels, join letters into words,
    keep the word-shaped blobs near the middle, and return them as dark text on white (clean input for both OCR engines)."""
    h, w = card.shape[:2]; y0, y1, x0, x1 = int(.2 * h), int(.8 * h), int(.04 * w), int(.96 * w)
    roi = card[y0:y1, x0:x1]; hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    m = ((hsv[:, :, 2] > 215) & (hsv[:, :, 1] < 50)).astype(np.uint8) * 255
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    j = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (max(15, w // 40), max(5, h // 120))))
    n, lab, st, _ = cv2.connectedComponentsWithStats(j, 8); keep = np.zeros_like(m)
    for i in range(1, n):
        x, y, bw, bh, a = st[i]
        if a > 0.002 * m.size and bw > 1.2 * bh and bh > h * .02: keep[lab == i] = 255
    keep = cv2.bitwise_and(keep, m)
    ys, xs = np.where(keep > 0)
    if len(xs) < 50: return roi
    pad = 12; X0, X1, Y0, Y1 = max(xs.min() - pad, 0), xs.max() + pad, max(ys.min() - pad, 0), ys.max() + pad
    out = 255 - cv2.dilate(keep[Y0:Y1, X0:X1], np.ones((2, 2), np.uint8))
    return cv2.cvtColor(out, cv2.COLOR_GRAY2BGR)
def key(t): return re.sub(r'[^A-Z]', '', t.upper())
def region(img, rots):
    if img is None or img.size == 0 or min(img.shape[:2]) < 20: return {'text': '', 'status': 'empty', 'rapid': '', 'tess': ''}
    best = None
    for r in rots:
        im = img if r is None else cv2.rotate(img, r)
        rt, rc = rapid(im); tt, tc = tess(im)
        a, b = key(rt), key(tt)
        sim = difflib.SequenceMatcher(None, a, b).ratio() if a and b else 0
        score = (sim >= .85) * 1000 + sim * 100 + (rc + tc) / 2 + 2 * min(len(a), 25)
        if not a and not b: score = -1
        cand = {'text': (tt if sim >= .85 and tc >= 60 else rt) or tt, 'status': 'ok' if sim >= .85 else ('single' if (not a or not b) else 'review'), 'rapid': rt, 'tess': tt, 'rc': rc, 'tc': tc}
        if best is None or score > best[0]: best = (score, cand)
    return best[1]
def do_page(args):
    pno, cards = args
    doc = fitz.open(PDF); pg = doc[pno - 1]; pix = pg.get_pixmap(dpi=400)
    page = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n)[:, :, :3][:, :, ::-1].copy()
    out = []
    for c in cards:
        x0, y0, bw, bh = c['box']; card = page[max(y0, 0):y0 + bh, max(x0, 0):x0 + bw].copy(); h, w = card.shape[:2]
        lay = layout_contrast(card); fill = [int(v) for v in np.median(card.reshape(-1, 3), axis=0)]; reg = {}
        if lay == 'center':
            reg['center'] = region(white_word(card), [None])
        elif lay == 'half-h':
            reg['top'] = region(card[:int(.42 * h)], [None, L.R180]); reg['bottom'] = region(card[int(.58 * h):], [L.R180, None])
        elif lay == 'half-v':
            reg['left'] = region(card[:, :int(.47 * w)], [L.R90, L.R270]); reg['right'] = region(card[:, int(.53 * w):], [L.R270, L.R90])
        else:
            cx, cy = w // 2, h // 2; m = .06
            def tri(poly): return L.masked(card, poly, fill)
            reg['top'] = region(tri([(int(m * w), int(m * h)), (int((1 - m) * w), int(m * h)), (cx, int(.46 * h))]), [None, L.R180])
            reg['bottom'] = region(tri([(int(m * w), int((1 - m) * h)), (int((1 - m) * w), int((1 - m) * h)), (cx, int(.54 * h))]), [L.R180, None])
            reg['left'] = region(tri([(int(m * w), int(m * h)), (int(m * w), int((1 - m) * h)), (int(.46 * w), cy)]), [L.R90, L.R270])
            reg['right'] = region(tri([(int((1 - m) * w), int(m * h)), (int((1 - m) * w), int((1 - m) * h)), (int(.54 * w), cy)]), [L.R270, L.R90])
        n = 'p%d_s%d.png' % (pno, c['slot']); cv2.imwrite(OUT + '/img/' + n, cv2.resize(card, (300, int(300 * h / w))))
        out.append({'page': pno, 'slot': c['slot'], 'layout': lay, 'img': n, 'new': reg})
    return out
if __name__ == '__main__':
    hq = json.load(open(HQ))['cards']; old = {(c['page'], c['slot']): c for c in json.load(open(OLD))['cards']}
    by = {}
    for c in hq:
        if c['page'] % 2 == 1: by.setdefault(c['page'], []).append(c)
    with Pool(6) as p: res = [x for r in p.map(do_page, sorted(by.items())) for x in r]
    res.sort(key=lambda r: (r['page'], r['slot'])); agree = 0; rows = ''
    for r in res:
        o = old.get((r['page'], r['slot'])); od = {k: v['text'] for k, v in (o['edges'].items() if o else [])}; r['old'] = od; r['back_type'] = o.get('back_type') if o else None
        a = key(' '.join(od.values())); b = key(' '.join(v['text'] for v in r['new'].values()))
        sim = difflib.SequenceMatcher(None, a, b).ratio() if a or b else 1; r['sim_to_old'] = round(sim, 2); agree += sim >= .9
        nw = '<br>'.join('<b>%s</b> [%s]: %s<br><small>rapid: %s | tess: %s</small>' % (k, v['status'], html.escape(v['text']), html.escape(v['rapid']), html.escape(v['tess'])) for k, v in r['new'].items())
        ol = '<br>'.join('<b>%s</b>: %s' % (k, html.escape(v)) for k, v in od.items())
        rows += '<tr><td><img src="img/%s"></td><td>p%d s%d<br>%s<br>%s<br>match old %.2f</td><td>%s</td><td>%s</td></tr>' % (r['img'], r['page'], r['slot'], r['layout'], r['back_type'] or '', sim, nw, ol)
    json.dump(res, open(OUT + '/result.json', 'w'), indent=1, ensure_ascii=False)
    open(OUT + '/index.html', 'w').write('<!doctype html><meta charset=utf-8><title>Layout reader v2</title><style>body{font:14px sans-serif;margin:12px}td,th{border:1px solid #999;padding:4px;vertical-align:top}table{border-collapse:collapse}img{width:260px}small{color:#555}</style><h2>cards-read-by-layout (two engines): %d of %d cards match old read (>=0.9)</h2><table><tr><th>card</th><th>info</th><th>NEW read</th><th>OLD read</th></tr>%s</table>' % (agree, len(res), rows))
    print('match old >=0.9: %d of %d' % (agree, len(res)), flush=True); print('DONE', flush=True)
