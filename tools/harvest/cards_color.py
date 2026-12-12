"""cards_color.py: type card backs by colour. Backs of one type share a colour; the label text is only readable on some.
For each deck: render each back card's frame at low dpi, take the median colour of the frame, learn the colour of each type
from backs whose label was read, then give untyped backs the type of the nearest colour (only if clearly nearest).
usage: python cards_color.py <fixed dir (hq-cards json + clean/)> <pdf search root>   -> rewrites clean/*_clean.json, writes clean/_color_report.md"""
import sys, os, json, glob, collections, statistics
import fitz

FIX, ROOT = sys.argv[1], sys.argv[2]
pdfs = {}
for r, ds, fs in os.walk(ROOT):
    for f in fs:
        if f.lower().endswith('.pdf'): pdfs.setdefault(f, os.path.join(r, f))
for extra in ('/tmp/lm', '/tmp/se'):
    for r, ds, fs in os.walk(extra):
        for f in fs:
            if f.lower().endswith('.pdf'): pdfs.setdefault(f, os.path.join(r, f))
LOW = 50


def frame_colour(pix, box, scale):
    x0, y0, x1, y1 = [int(v * scale) for v in box]
    w, h = x1 - x0, y1 - y0
    if w < 10 or h < 10: return None
    m = max(2, int(min(w, h) * 0.10)); n = pix.n; s = pix.samples; W = pix.width
    px = []
    for (a, b, c, d) in ((x0, y0, x1, y0 + m), (x0, y1 - m, x1, y1), (x0, y0, x0 + m, y1), (x1 - m, y0, x1, y1)):
        for yy in range(max(0, b - 0) if False else max(0, int(min(b, d))), min(pix.height, int(max(b, d))), 2):
            for xx in range(max(0, a), min(W, c), 2):
                o = (yy * W + xx) * n; px.append((s[o], s[o + 1], s[o + 2]))
    if not px: return None
    return tuple(statistics.median(p[i] for p in px) for i in range(3))


def dist(a, b): return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


rep = ['# Back colour typing', '', '| deck | backs | untyped before | typed by colour | still untyped | colour purity of known types |', '|---|---|---|---|---|---|']
for hf in sorted(glob.glob(FIX + '/*_hq-cards.json')):
    deck = os.path.basename(hf).replace('_hq-cards.json', '')
    cf = os.path.join(FIX, 'clean', deck + '_clean.json')
    if os.environ.get('ONLYDECK') and os.environ['ONLYDECK'] not in deck: continue
    if not os.path.exists(cf): continue
    hq = json.load(open(hf)); cl = json.load(open(cf))
    pdf = pdfs.get(hq['summary']['pdf'])
    if not pdf: rep.append('| %s | no pdf found | | | | |' % deck); print(rep[-1], flush=True); continue
    dpi = hq['summary'].get('dpi', 400); scale = LOW / float(dpi)
    doc = fitz.open(pdf); boxes = {(c['page'], c['slot']): c['box'] for c in hq['cards']}
    cache = {}; colB = {}; colF = {}
    for c in cl['cards']:
        for side, ps, dst in (('F', (c['page'], c['slot']), colF), ('B', tuple(c['back']) if c.get('back') else None, colB)):
            if not ps: continue
            pg, sl = ps
            if not pg or pg < 1: continue
            if pg not in cache: cache[pg] = doc[pg - 1].get_pixmap(dpi=LOW, colorspace=fitz.csRGB)
            bx = boxes.get((pg, sl))
            if bx: dst[(c['page'], c['slot'])] = frame_colour(cache[pg], bx, scale)
    def purity(col):
        seed = collections.defaultdict(list); allc = []
        for c in cl['cards']:
            k = (c['page'], c['slot'])
            if not c['back_type'] or not col.get(k) or 'type:deck' in c['flags'] or 'type:color' in c['flags']: continue
            allc.append((c['back_type'], col[k]))
            if not any(f.startswith('type:') for f in c['flags']): seed[c['back_type']].append(col[k])
        cn = {t: tuple(statistics.median(v[i] for v in vs) for i in range(3)) for t, vs in seed.items()}
        if len(cn) < 2 or len(allc) < 6: return 0, cn, seed
        ok = sum(1 for t, v in allc if min(cn, key=lambda x: dist(v, cn[x])) == t)
        return ok / len(allc), cn, seed
    pf, cnf, _bf = purity(colF); pb, cnb, _bb = purity(colB)
    print('DEBUG', deck, len(colF), len(colB), {t: len(v) for t, v in _bb.items()}, flush=True)
    side = 'F' if pf > pb else 'B'; col = colF if side == 'F' else colB
    byt = collections.defaultdict(list); pf_pb = (round(pf, 2), round(pb, 2))
    for c in cl['cards']:
        k = (c['page'], c['slot'])
        if c['back_type'] and col.get(k) and 'type:inferred' not in c['flags'] and 'type:deck' not in c['flags']: byt[c['back_type']].append(col[k])
    cen = cnf if side == 'F' else cnb
    pur = [sum(1 for v in vs if min(cen, key=lambda t: dist(v, cen[t])) == t) / len(vs) for t, vs in byt.items() if t in cen]
    before = sum(1 for c in cl['cards'] if not c['back_type']); fixed = 0
    if len(cen) >= 2 and max(pf, pb) >= 0.85:
        for c in cl['cards']:
            k = (c['page'], c['slot'])
            if c['back_type'] or not col.get(k): continue
            ds = sorted((dist(col[k], v), t) for t, v in cen.items())
            if ds[0][0] < 40 and ds[1][0] > 1.5 * ds[0][0]:
                c['back_type'] = ds[0][1]; c['flags'].append('type:color'); fixed += 1
        json.dump(cl, open(cf, 'w'), indent=1)
    rep.append('| %s | %d | %d | %d | %d | %s |' % (deck, len(cl['cards']), before, fixed, before - fixed, 'front %.2f / back %.2f uses %s' % (pf, pb, side)))
    print(rep[-1], flush=True)
open(FIX + '/clean/_color_report.md', 'w').write('\n'.join(rep) + '\n')
print('DONE')
