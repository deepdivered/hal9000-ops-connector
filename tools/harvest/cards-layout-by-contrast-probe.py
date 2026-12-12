"""cards-layout-by-contrast-probe: measures how much the four triangles (top/bottom/left/right) of each card face differ in colour.
X-divided cards show a shade change between triangles; half-split cards differ top vs bottom; plain cards are uniform.
Colour only, no OCR. Usage: python cards-layout-by-contrast-probe.py <pdf> <fixed_hq_json> <old_clean_json> <out.json>"""
import sys, json, collections
import fitz, cv2, numpy as np
PDF, HQ, OLD, OUT = sys.argv[1:5]
hq = json.load(open(HQ))['cards']; old = {(c['page'], c['slot']): c for c in json.load(open(OLD))['cards']}
doc = fitz.open(PDF); res = []
def zones(card):
    s = 200 / card.shape[1]; c = cv2.resize(card, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    lab = cv2.cvtColor(c, cv2.COLOR_BGR2LAB).astype(np.float32); h, w = lab.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]; u = xx / w; v = yy / h
    inner = (u > .1) & (u < .9) & (v > .1) & (v < .9) & ((abs(u - .5) > .12) | (abs(v - .5) > .12))
    m = {'T': (v < u) & (v < 1 - u), 'B': (v > u) & (v > 1 - u), 'L': (u < v) & (u < 1 - v), 'R': (u > v) & (u > 1 - v)}
    return {k: np.median(lab[z & inner], axis=0) for k, z in m.items()}
def de(a, b): return float(np.linalg.norm(a - b))
cache = {}
for c in hq:
    if c['page'] % 2 == 0: continue
    if c['page'] not in cache:
        pix = doc[c['page'] - 1].get_pixmap(dpi=200)
        cache.clear(); cache[c['page']] = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n)[:, :, :3][:, :, ::-1].copy()
    pg = cache[c['page']]; k = 200 / 400; x0, y0, bw, bh = [int(v * k) for v in c['box']]
    card = pg[y0:y0 + bh, x0:x0 + bw]
    z = zones(card); o = old.get((c['page'], c['slot']))
    res.append({'page': c['page'], 'slot': c['slot'], 'type': o.get('back_type') if o else None,
                'TB': round(de(z['T'], z['B']), 1), 'LR': round(de(z['L'], z['R']), 1),
                'TL': round(de(z['T'], z['L']), 1), 'TR': round(de(z['T'], z['R']), 1), 'BL': round(de(z['B'], z['L']), 1), 'BR': round(de(z['B'], z['R']), 1),
                'old': {k2: v['text'][:28] for k2, v in (o['edges'].items() if o else [])}})
json.dump(res, open(OUT, 'w'), indent=1)
by = collections.defaultdict(list)
for r in res: by[r['type']].append(r)
for t, rs in sorted(by.items(), key=str):
    print(t, len(rs))
    for f in ('TB', 'LR', 'TL', 'TR'):
        v = [r[f] for r in rs]; print('   %s min %.1f med %.1f max %.1f' % (f, min(v), sorted(v)[len(v) // 2], max(v)))
print('DONE')
