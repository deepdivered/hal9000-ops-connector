#!/usr/bin/env python3
"""Card region fixer. cards2 finds cards by colour, so light cards on white (and edge-to-edge sheets) come out as
1 region or too few. For every page with !=6 regions this re-reads the page on the deck's standard 2x3 layout
(median box of each slot from the pages that were found cleanly). Everything else is copied unchanged.
Usage: python cards_fix.py <v2 dir> <out dir> <pdf search root>     env WORKERS (default 6)"""
import sys, json, os, glob, statistics as st
from collections import Counter, defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cards2, fitz, numpy as np
from multiprocessing import Pool
SRC, OUT, ROOT = sys.argv[1:4]; DPI = 400
os.makedirs(OUT, exist_ok=True)

def redo(a):
    pdf, pno, layout, labels = a
    pix = fitz.open(pdf)[pno].get_pixmap(dpi=DPI)
    im = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n)[:, :, :3].copy()
    out = []
    for i, (x, y, w, h) in enumerate(layout):
        cues = cards2.read_card(im[y:y + h, x:x + w])
        out.append(dict(page=pno + 1, slot=i + 1, grid='layout', box=[x, y, w, h],
                        cues=[q for q in cues if q['text'] not in labels],
                        labels=[q['text'] for q in cues if q['text'] in labels]))
    return out

if __name__ == '__main__':
    pdfs = {os.path.basename(p): p for p in glob.glob(ROOT + '/**/*.pdf', recursive=True)}
    for f in sorted(glob.glob(SRC + '/*_hq-cards.json')):
        d = json.load(open(f)); name = os.path.basename(f)
        by = defaultdict(list)
        for c in d['cards']: by[c['page']].append(c)
        full = [p for p, cs in by.items() if len(cs) == 6 and all(c['grid'] == 'grid2x3' for c in cs)]
        bad = [p for p in range(1, d['summary']['pages'] + 1) if len(by.get(p, [])) != 6]
        pdf = pdfs.get(d['summary']['pdf'])
        if not bad or not full or not pdf:
            json.dump(d, open(OUT + '/' + name, 'w'), indent=1)
            print(name, 'unchanged', 'bad=%d' % len(bad), 'pdf' if pdf else 'NO PDF', flush=True); continue
        layout = [[int(st.median(c['box'][k] for p in full for c in by[p] if c['slot'] == s)) for k in range(4)] for s in range(1, 7)]
        labels = set(d['summary'].get('labels', []))
        with Pool(int(os.environ.get('WORKERS', '6'))) as pool:
            new = pool.map(redo, [(pdf, p - 1, layout, labels) for p in bad], chunksize=1)
        cards = [c for c in d['cards'] if c['page'] not in set(bad)] + [c for pg in new for c in pg]
        cards.sort(key=lambda c: (c['page'], c['slot']))
        s = d['summary']; front = [c for c in cards if c['cues']]
        s['regions'] = len(cards); s['grid'] = dict(Counter(c['grid'] for c in cards)); s['cards_with_cues'] = len(front)
        s['fixed_pages'] = bad
        json.dump(dict(summary=s, cards=cards), open(OUT + '/' + name, 'w'), indent=1)
        print(name, 'redid', len(bad), 'pages', bad, flush=True)
    print('DONE')
