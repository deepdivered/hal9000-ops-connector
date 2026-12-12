"""cards_sheet.py: contact sheets of the cards whose back type could not be read: each tile = back | front with a label.
usage: python cards_sheet.py <fixed dir> <pdf search root> <out dir>"""
import sys, os, json, glob
import fitz, numpy as np, cv2

FIX, ROOT, OUT = sys.argv[1:4]
os.makedirs(OUT, exist_ok=True)
pdfs = {}
for base in (ROOT, '/tmp/lm', '/tmp/se'):
    for r, ds, fs in os.walk(base):
        for f in fs:
            if f.lower().endswith('.pdf'): pdfs.setdefault(f, os.path.join(r, f))
W = 170
GROUPS = {}
for cf in sorted(glob.glob(FIX + '/clean/*_clean.json')):
    deck = os.path.basename(cf).replace('_clean.json', '')
    cl = json.load(open(cf)); bad = [c for c in cl['cards'] if not c['back_type']]
    if bad: GROUPS[deck] = (cl, bad)


def crop(doc, cache, pg, box, dpi_scale):
    if pg not in cache: cache[pg] = doc[pg - 1].get_pixmap(dpi=int(dpi_scale), colorspace=fitz.csRGB)
    p = cache[pg]; a = np.frombuffer(p.samples, np.uint8).reshape(p.height, p.width, 3)
    k = dpi_scale / 400.0; x0, y0, x1, y1 = [int(v * k) for v in box]
    c = a[max(0, y0):y1, max(0, x0):x1]
    if c.size == 0: return np.full((int(W * 1.15), W, 3), 200, np.uint8)
    return cv2.resize(c, (W, int(W * c.shape[0] / c.shape[1])))


small = []
for deck, (cl, bad) in GROUPS.items():
    hq = json.load(open(os.path.join(FIX, deck + '_hq-cards.json')))
    pdf = pdfs.get(hq['summary']['pdf'])
    if not pdf: print('no pdf', deck); continue
    doc = fitz.open(pdf); boxes = {(c['page'], c['slot']): c['box'] for c in hq['cards']}
    dpi = 400 * (W * 2) / 950.0; cache = {}; tiles = []
    for c in bad:
        fb = boxes.get((c['page'], c['slot'])); bb = boxes.get(tuple(c['back'])) if c.get('back') else None
        if not fb: continue
        f = crop(doc, cache, c['page'], fb, dpi)
        b = crop(doc, cache, c['back'][0], bb, dpi) if bb else np.full_like(f, 230)
        h = max(f.shape[0], b.shape[0]); t = np.full((h + 14, 2 * W + 6, 3), 255, np.uint8)
        t[14:14 + b.shape[0], :W] = b; t[14:14 + f.shape[0], W + 6:] = f
        cv2.putText(t, 'p%d.%d back|front' % (c['page'], c['slot']), (2, 11), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 0), 1)
        tiles.append(t)
    if len(tiles) <= 8 and len(GROUPS) > 1 and deck not in ('creative-expansion_lore-fragments',):
        small += [(deck, t) for t in tiles]; continue
    cols = 3; rows = (len(tiles) + cols - 1) // cols; th = max(t.shape[0] for t in tiles)
    sheet = np.full((rows * (th + 4) + 22, cols * (2 * W + 14), 3), 255, np.uint8)
    cv2.putText(sheet, '%s: %d untyped (back | front)' % (deck, len(tiles)), (4, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1)
    for i, t in enumerate(tiles):
        r, c = divmod(i, cols); y = 22 + r * (th + 4); x = c * (2 * W + 14)
        sheet[y:y + t.shape[0], x:x + t.shape[1]] = t
    cv2.imwrite(os.path.join(OUT, deck + '.jpg'), sheet, [cv2.IMWRITE_JPEG_QUALITY, 80]); print('wrote', deck, len(tiles), flush=True)
if small:
    cols = 3; th = max(t.shape[0] for _, t in small); rows = (len(small) + cols - 1) // cols
    sheet = np.full((rows * (th + 4) + 22, cols * (2 * W + 14), 3), 255, np.uint8)
    cv2.putText(sheet, 'other decks, few untyped: ' + ', '.join(sorted({d.split('_')[-1][:14] for d, _ in small})), (4, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 1)
    for i, (d, t) in enumerate(small):
        r, c = divmod(i, cols); y = 22 + r * (th + 4); x = c * (2 * W + 14); sheet[y:y + t.shape[0], x:x + t.shape[1]] = t
    cv2.imwrite(os.path.join(OUT, '_other_decks.jpg'), sheet, [cv2.IMWRITE_JPEG_QUALITY, 80]); print('wrote other', len(small))
print('DONE')
