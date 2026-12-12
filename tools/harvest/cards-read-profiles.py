"""cards-read-profiles: Region + Landmark faces read with several profiles, then compared and combined.
Region (plain white word, centered): P1 white-mask center crop, P2 grey center crop (CLAHE, both polarities), P3 white_word() blobs.
Landmark (two white words, one upright, one upside down): P1 white-mask blobs (each blob tried upright and rotated 180),
P2 top half and bottom half grey crops (each tried upright and rotated 180), P3 white_word() whole.
Combine: a word is 'ok' when two different profiles agree (letters-only similarity >= .85); else 'review' with all candidates listed.
Faces only. Usage: python cards-read-profiles.py <pdf> <fixed_hq_json> <old_clean_json> <outdir>"""
import sys, os, json, html, difflib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import importlib
B = importlib.import_module('cards-read-by-layout')
import fitz, cv2, numpy as np
L = B.L
PDF, HQ, OLD, OUT = sys.argv[1:5]
def mask_white(roi, vmin=205, smax=60):
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    return ((hsv[:, :, 2] > vmin) & (hsv[:, :, 1] < smax)).astype(np.uint8) * 255
def dark_on_white(m, pad=14):
    ys, xs = np.where(m > 0)
    if len(xs) < 40: return None
    x0, x1, y0, y1 = max(xs.min() - pad, 0), xs.max() + pad, max(ys.min() - pad, 0), ys.max() + pad
    out = 255 - cv2.dilate(m[y0:y1, x0:x1], np.ones((2, 2), np.uint8))
    return cv2.cvtColor(out, cv2.COLOR_GRAY2BGR)
def blobs(card, n_max=2):
    """white word blobs, sorted top to bottom (word-shaped components after joining letters)"""
    h, w = card.shape[:2]; y0, y1, x0, x1 = int(.06 * h), int(.94 * h), int(.04 * w), int(.96 * w)
    roi = card[y0:y1, x0:x1]; m = cv2.morphologyEx(mask_white(roi), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    j = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (max(15, w // 40), max(5, h // 120))))
    n, lab, st, _ = cv2.connectedComponentsWithStats(j, 8); c = []
    for i in range(1, n):
        x, y, bw, bh, a = st[i]
        if a > 0.002 * m.size and bw > 1.2 * bh and bh > h * .02: c.append((a, y, i))
    c = sorted(sorted(c, reverse=True)[:n_max], key=lambda t: t[1])
    out = []
    for a, y, i in c:
        out.append(dark_on_white(cv2.bitwise_and(m, (lab == i).astype(np.uint8) * 255)))
    return [o for o in out if o is not None]
def grey_crop(img): return img
def cand(profile, img, rots):
    if img is None or img.size == 0: return {'profile': profile, 'text': '', 'status': 'empty'}
    r = B.region(img, rots); r['profile'] = profile; return r
def combine(cands):
    """pick the text two profiles agree on; else mark review"""
    c = [x for x in cands if B.key(x['text'])]
    best = None
    for i in range(len(c)):
        for j in range(i + 1, len(c)):
            if c[i]['profile'] == c[j]['profile']: continue
            s = difflib.SequenceMatcher(None, B.key(c[i]['text']), B.key(c[j]['text'])).ratio()
            if s >= .85 and (best is None or s > best[0]): best = (s, c[i] if c[i].get('status') == 'ok' else c[j])
    if best: return {'text': best[1]['text'], 'status': 'ok', 'agree': round(best[0], 2)}
    return {'text': (c[0]['text'] if c else ''), 'status': 'review' if c else 'empty'}
def do_page(args):
    pno, cards = args
    doc = fitz.open(PDF); pg = doc[pno - 1]; pix = pg.get_pixmap(dpi=400)
    page = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n)[:, :, :3][:, :, ::-1].copy(); out = []
    for c in cards:
        x0, y0, bw, bh = c['box']; card = page[max(y0, 0):y0 + bh, max(x0, 0):x0 + bw].copy(); h, w = card.shape[:2]; res = {'page': pno, 'slot': c['slot'], 'kind': c['kind']}
        if c['kind'] == 'Region':
            crop = card[int(.3 * h):int(.7 * h), int(.1 * w):int(.9 * w)]
            p1 = dark_on_white(mask_white(crop)); p2 = crop; p3 = B.white_word(card)
            cs = [cand('P1 white-mask', p1, [None]), cand('P2 grey crop', p2, [None]), cand('P3 blobs', p3, [None])]
            res['words'] = [dict(combine(cs), cands=cs)]
        else:
            cs1 = [cand('P1 blob%d' % (k + 1), b, [None, L.R180]) for k, b in enumerate(blobs(card))]
            top, bot = card[:int(.5 * h)], card[int(.5 * h):]
            cs2 = [cand('P2 top half', top, [None, L.R180]), cand('P2 bottom half', bot, [L.R180, None])]
            cs3 = [cand('P3 whole', B.white_word(card), [None, L.R180])]
            words = []
            # word A = upper blob / top half, word B = lower blob / bottom half; compare matching positions
            a = [x for x in (cs1[:1] + cs2[:1]) if x]; b = [x for x in (cs1[1:2] + cs2[1:2]) if x]
            words.append(dict(combine(a + cs3), cands=a + cs3)); words.append(dict(combine(b), cands=b))
            res['words'] = words
        n = 'p%d_s%d.png' % (pno, c['slot']); cv2.imwrite(OUT + '/img/' + n, cv2.resize(card, (300, int(300 * h / w)))); res['img'] = n
        out.append(res)
    return out
if __name__ == '__main__':
    hq = [c for c in json.load(open(HQ))['cards'] if c['page'] % 2 == 1]; hq.sort(key=lambda c: (c['page'], c['slot']))
    sel = []
    for i, c in enumerate(hq[:20]): c = dict(c); c['kind'] = 'Region' if i < 8 else 'Landmark'; sel.append(c)
    by = {}
    for c in sel: by.setdefault(c['page'], []).append(c)
    os.makedirs(OUT + '/img', exist_ok=True)
    from multiprocessing import Pool
    with Pool(6) as p: res = [x for r in p.map(do_page, sorted(by.items())) for x in r]
    res.sort(key=lambda r: (r['page'], r['slot'])); rows = ''; ok = 0
    for r in res:
        allok = all(w['status'] == 'ok' for w in r['words']); ok += allok
        txt = ' | '.join('%s [%s]' % (w['text'], w['status']) for w in r['words'])
        det = '<br>'.join('<small>%s: %s (rapid %s / tess %s)</small>' % (c['profile'], html.escape(c['text']), html.escape(c.get('rapid', '')), html.escape(c.get('tess', ''))) for w in r['words'] for c in w['cands'])
        rows += '<tr><td><img src="img/%s"></td><td>%s p%d s%d</td><td><b>%s</b><br>%s</td></tr>' % (r['img'], r['kind'], r['page'], r['slot'], html.escape(txt), det)
    json.dump(res, open(OUT + '/result.json', 'w'), indent=1, ensure_ascii=False)
    open(OUT + '/index.html', 'w').write('<!doctype html><meta charset=utf-8><title>Profiles</title><style>body{font:14px sans-serif;margin:12px}td,th{border:1px solid #999;padding:4px;vertical-align:top}table{border-collapse:collapse}img{width:220px}small{color:#555}</style><h2>Region + Landmark, multi-profile: %d of %d cards fully agreed</h2><table>%s</table>' % (ok, len(res), rows))
    print('fully agreed: %d of %d' % (ok, len(res)), flush=True); print('DONE', flush=True)
