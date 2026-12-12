"""Layout pilot: classify each card face as full/center, X (diagonals) or half split, then read each region its own way.
Local only (Tesseract). Faces only (odd pages). Usage (inside harvest-ocr): python se_pilot_layout.py <pdf> <fixed_hq_json> <old_clean_json> <outdir>"""
import sys, os, json, math, html
os.environ.setdefault('OMP_NUM_THREADS', '1')
import fitz, cv2, numpy as np, pytesseract
from multiprocessing import Pool
PDF, HQ, OLD, OUT = sys.argv[1:5]
os.makedirs(OUT + '/img', exist_ok=True)

def layout_of(card):
    g = cv2.cvtColor(card, cv2.COLOR_BGR2GRAY); h0, w0 = g.shape
    s = 500 / w0; g = cv2.resize(g, None, fx=s, fy=s); h, w = g.shape
    g = cv2.GaussianBlur(g, (3, 3), 0)
    ed = cv2.Canny(g, 40, 120)
    ln = cv2.HoughLinesP(ed, 1, np.pi / 180, 60, minLineLength=int(0.30 * min(w, h)), maxLineGap=12)
    dg = math.degrees(math.atan2(h, w)); found = {'d1': 0, 'd2': 0, 'h': 0, 'v': 0}
    cx, cy = w / 2, h / 2
    for l in (ln if ln is not None else []):
        x1, y1, x2, y2 = (l[0] if np.ndim(l) > 1 else l); a = math.degrees(math.atan2(y2 - y1, x2 - x1)); L = math.hypot(x2 - x1, y2 - y1)
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        if abs(a - dg) < 10 and abs(abs(a) - dg) < 10 and L > 0.3 * math.hypot(w, h): found['d1'] += 1
        elif abs(a + dg) < 10 and L > 0.3 * math.hypot(w, h): found['d2'] += 1
        elif abs(a) < 4 and L > 0.55 * w and 0.35 * h < my < 0.65 * h: found['h'] += 1
        elif abs(abs(a) - 90) < 4 and L > 0.55 * h and 0.35 * w < mx < 0.65 * w: found['v'] += 1
    if found['d1'] > 12 or found['d2'] > 12: return 'center', found
    if found['d1'] and found['d2']: return 'x', found
    if found['h']: return 'half-h', found
    if found['v']: return 'half-v', found
    return 'center', found

def ocr(img):
    best = ('', 0)
    if img is None or img.size == 0 or min(img.shape[:2]) < 8: return best
    for inv in (False, True):
        im = cv2.bitwise_not(img) if inv else img
        g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY) if im.ndim == 3 else im
        for psm in (6, 7):
            try: d = pytesseract.image_to_data(g, config='--psm %d' % psm, output_type=pytesseract.Output.DICT)
            except Exception: continue
            ws = [(t, int(float(c))) for t, c in zip(d['text'], d['conf']) if t.strip() and float(c) > 25]
            if not ws: continue
            txt = ' '.join(t for t, c in ws).upper(); cf = sum(c for t, c in ws) / len(ws)
            sc = cf * (1 + 0.06 * min(len(txt), 40))
            if sc > best[1] * (1 + 0.06 * min(len(best[0]), 40)) or not best[0]: best = (txt, round(cf))
    return best

def read(img, rots):
    res = []
    for r in rots:
        im = img if r is None else cv2.rotate(img, r)
        res.append(ocr(im))
    return max(res, key=lambda x: x[1] * (1 + 0.06 * min(len(x[0]), 40)))

def masked(card, poly, fill):
    m = np.zeros(card.shape[:2], np.uint8); cv2.fillPoly(m, [np.array(poly, np.int32)], 255)
    out = np.full_like(card, fill); out[m > 0] = card[m > 0]
    xs = [p[0] for p in poly]; ys = [p[1] for p in poly]
    return out[min(ys):max(ys), min(xs):max(xs)]

R90, R270, R180 = cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE, cv2.ROTATE_180

def do_page(args):
    pno, cards = args
    doc = fitz.open(PDF); pg = doc[pno - 1]
    pix = pg.get_pixmap(dpi=400); page = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.width if hasattr(pix, 'width') else pix.w, pix.n)[:, :, :3][:, :, ::-1].copy()
    out = []
    for c in cards:
        x0, y0, bw, bh = c['box']; card = page[max(y0,0):y0+bh, max(x0,0):x0+bw].copy(); h, w = card.shape[:2]
        if card.size == 0 or min(h, w) < 50:
            out.append({'page': pno, 'slot': c['slot'], 'layout': 'bad-box', 'lines': {}, 'img': 'none.png', 'new': {}}); continue
        lay, found = layout_of(card); fill = [int(v) for v in np.median(card.reshape(-1, 3), axis=0)]
        reg = {}
        if lay == 'center':
            reg['center'] = read(card[int(.3 * h):int(.7 * h), int(.08 * w):int(.92 * w)], [None])
        elif lay == 'half-h':
            reg['top'] = read(card[:int(.47 * h)], [None, R180]); reg['bottom'] = read(card[int(.53 * h):], [R180, None])
        elif lay == 'half-v':
            reg['left'] = read(card[:, :int(.47 * w)], [R90, R270]); reg['right'] = read(card[:, int(.53 * w):], [R270, R90])
        else:
            cx, cy = w // 2, h // 2
            reg['top'] = read(masked(card, [(0, 0), (w, 0), (cx, cy)], fill), [None, R180])
            reg['bottom'] = read(masked(card, [(0, h), (w, h), (cx, cy)], fill), [R180, None])
            reg['left'] = read(masked(card, [(0, 0), (0, h), (cx, cy)], fill), [R90, R270])
            reg['right'] = read(masked(card, [(w, 0), (w, h), (cx, cy)], fill), [R270, R90])
        n = 'p%d_s%d.png' % (pno, c['slot'])
        sm = cv2.resize(card, (300, int(300 * h / w))); cv2.imwrite(OUT + '/img/' + n, sm)
        out.append({'page': pno, 'slot': c['slot'], 'layout': lay, 'lines': found, 'img': n, 'new': {k: {'text': v[0], 'conf': v[1]} for k, v in reg.items()}})
    return out

if __name__ == '__main__':
    hq = json.load(open(HQ))['cards']; old = {(c['page'], c['slot']): c for c in json.load(open(OLD))['cards']}
    by = {}
    for c in hq:
        if c['page'] % 2 == 1: by.setdefault(c['page'], []).append(c)
    with Pool(8) as p: res = [x for r in p.map(do_page, sorted(by.items())) for x in r]
    res.sort(key=lambda r: (r['page'], r['slot']))
    for r in res:
        o = old.get((r['page'], r['slot'])); r['old'] = {k: v['text'] for k, v in (o['edges'].items() if o else [])}; r['back_type'] = o.get('back_type') if o else None
    json.dump(res, open(OUT + '/pilot.json', 'w'), indent=1, ensure_ascii=False)
    from collections import Counter
    cnt = Counter(r['layout'] for r in res); print('layouts', dict(cnt), flush=True)
    rows = ''
    for r in res:
        nw = '<br>'.join('<b>%s</b>: %s <i>(%d)</i>' % (k, html.escape(v['text']), v['conf']) for k, v in r['new'].items())
        od = '<br>'.join('<b>%s</b>: %s' % (k, html.escape(v)) for k, v in r['old'].items())
        rows += '<tr><td><img src="img/%s"></td><td>p%d s%d<br>%s<br>%s</td><td>%s</td><td>%s</td></tr>' % (r['img'], r['page'], r['slot'], r['layout'], r['back_type'] or '', nw, od)
    open(OUT + '/index.html', 'w').write('<!doctype html><meta charset=utf-8><title>Layout pilot</title><style>body{font:14px sans-serif;margin:12px}td,th{border:1px solid #999;padding:4px;vertical-align:top}table{border-collapse:collapse}img{width:260px}</style><h2>Genre Fantasy layout pilot: %s</h2><table><tr><th>card</th><th>info</th><th>NEW read</th><th>OLD read</th></tr>%s</table>' % (dict(cnt), rows))
    print('DONE', flush=True)
