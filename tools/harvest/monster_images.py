#!/usr/bin/env python3
"""Monster picture cropper (local only; extraction only, nothing is generated).
For each creature in <bookfolder>/creatures.json, finds the picture(s) printed with it, crops them to JPEG files in
<bookfolder>/monster-images/ and adds an 'images' list to the entry (file, page, bbox, size, how it was matched).
Matching is by position only: a picture on the entry's page (nearest to the name when a page holds several creatures),
or a picture-only page on the facing page (even|odd spread). Scanned books (most pages one page-sized picture) are
skipped and reported; they need the layout cropper (not built yet).
Usage: python monster_images.py book.pdf bookfolder [--review OUTDIR]"""
import os, re, sys, json
import fitz

MIN_PT = 60       # a picture must be at least this big on both sides (points, 72 per inch)
MIN_FRAC = 0.02   # and cover this fraction of the page
BG_FRAC = 0.85    # more than this = page background, full-page art, or a scan
ART_FRAC = 0.35   # a page with no text whose pictures cover this much = picture-only page
DPI = 150


def slug(s):
    return re.sub(r'\W+', '-', s).strip('-').lower()[:40] or 'x'


def merge(rects):
    rects = [fitz.Rect(r) for r in rects]
    changed = True
    while changed:
        changed = False
        for i in range(len(rects)):
            for j in range(i + 1, len(rects)):
                a = fitz.Rect(rects[i]); a.x0 -= 3; a.y0 -= 3; a.x1 += 3; a.y1 += 3
                if a.intersects(rects[j]):
                    rects[i] |= rects[j]; del rects[j]; changed = True; break
            if changed: break
    return rects


def dist(pg, name, r):
    hits = pg.search_for(name[:30])
    if not hits: return 1e9
    n = hits[0]
    if n.y1 < r.y0: return r.y0 - n.y1
    if n.y0 > r.y1: return n.y0 - r.y1
    return 0


def key(i):
    return i['xref'] if i.get('xref') else ('x', i['width'], i['height'])   # xref 0 = no id: key by pixel size


def run(pdf, folder, ents=None):
    doc = fitz.open(pdf); n = len(doc)
    cj = os.path.join(folder, 'creatures.json')
    if ents is None: ents = json.load(open(cj))
    raw, seen = [], {}
    for pg in doc:
        xr = pg.get_image_info(xrefs=True); raw.append(xr)
        for i in xr:
            seen.setdefault(key(i), set()).add(pg.number)
    common = {x for x, s in seen.items() if len(s) > max(4, n // 10)}   # logos, backgrounds repeated on many pages
    pages, full = [], 0
    for pg, xr in zip(doc, raw):
        pr = pg.rect; pa = pr.width * pr.height
        text = len(pg.get_text().strip()); pics, art, rects = [], False, []
        for i in xr:
            if key(i) in common: continue
            b = fitz.Rect(i['bbox']); r = b & pr
            if r.is_empty or r.width <= 5 or r.height <= 5: continue
            if text >= 40 and r.width * r.height < 0.7 * b.width * b.height: continue   # mostly off the page: border or spread decoration
            rects.append(r)
        for r in merge(rects):
            f = r.width * r.height / pa
            if f > BG_FRAC:
                full += 1
                if text < 40: pics.append(r); art = True
                continue
            if r.width >= MIN_PT and r.height >= MIN_PT and f >= MIN_FRAC: pics.append(r)
        if not art and text < 40 and pics and sum(r.width * r.height for r in pics) / pa >= ART_FRAC: art = True
        pages.append(dict(pics=pics, art=art))
    if full > n * 0.5:
        return 'images: skipped, scanned book (%d of %d pages are one page-sized picture)' % (full, n)
    by_page = {}
    for i, e in enumerate(ents):
        e['images'] = []; by_page.setdefault(e['page'], []).append(i)
    jobs, got = [], set()
    for pn, idxs in by_page.items():
        if pn > n or pages[pn - 1]['art']: continue
        for r in pages[pn - 1]['pics']:
            if len(idxs) == 1: i, how = idxs[0], 'same-page'
            else: i, how = min(idxs, key=lambda k: dist(doc[pn - 1], ents[k]['name'], r)), 'nearest-name-on-page'
            jobs.append((i, pn, r, how)); got.add(i)
    left = []
    for pn in range(1, n + 1):
        if not pages[pn - 1]['art']: continue
        partner = pn - 1 if pn % 2 else pn + 1            # even|odd facing pages
        side = by_page.get(partner)
        if side:
            i = side[-1] if pn % 2 else side[0]
            for r in pages[pn - 1]['pics']: jobs.append((i, pn, r, 'art-page-spread'))
            got.add(i)
        else: left.append(pn)
    unassigned = 0
    for pn in left:
        side = by_page.get(pn + 1 if pn % 2 else pn - 1)   # the other neighbour
        i = (side[0] if pn % 2 else side[-1]) if side else None
        if i is not None and i not in got:
            for r in pages[pn - 1]['pics']: jobs.append((i, pn, r, 'art-page-neighbour'))
            got.add(i)
        else: unassigned += 1
    os.makedirs(os.path.join(folder, 'monster-images'), exist_ok=True)
    how_n, dropped = {}, 0
    art_for = {i for i, pn, r, how in jobs if how.startswith('art-page')}
    for i, pn, r, how in jobs:
        pg = doc[pn - 1]
        ov = len(pg.get_text(clip=r).strip()) > 40
        if ov and how in ('same-page', 'nearest-name-on-page') and i in art_for:   # edge sliver of a picture that spans the spread; the art page has the real one
            dropped += 1; continue
        fn = 'monster-images/%s-%03d-p%d-%d.jpg' % (slug(ents[i]['name']), i, pn, len(ents[i]['images']) + 1)
        pix = pg.get_pixmap(clip=r, dpi=DPI, alpha=False)
        pix.save(os.path.join(folder, fn), jpg_quality=88)
        ents[i]['images'].append(dict(file=fn, page=pn, bbox=[round(x, 1) for x in r], width=pix.width,
                                      height=pix.height, match=how, text_overlap=ov))
        how_n[how] = how_n.get(how, 0) + 1
    json.dump(ents, open(cj, 'w'), indent=1)
    if dropped: how_n['sliver-dropped'] = dropped
    return 'images: %d crops for %d of %d entries (%s); %d picture-only pages unassigned' % (
        sum(len(e['images']) for e in ents), sum(1 for e in ents if e['images']), len(ents), ', '.join('%s %d' % kv for kv in sorted(how_n.items())) or 'none', unassigned)


def review(folder, outdir, limit=40):
    import shutil
    ents = json.load(open(os.path.join(folder, 'creatures.json')))
    pics = [(e, im) for e in ents for im in e.get('images', [])]
    step = max(1, len(pics) // limit); os.makedirs(outdir, exist_ok=True); cells = []
    for e, im in pics[::step][:limit]:
        b = os.path.basename(im['file']); shutil.copy(os.path.join(folder, im['file']), os.path.join(outdir, b))
        cells.append('<div class=c><img src="%s"><br><b>%s</b><br>p.%d - %s%s</div>' % (
            b, e['name'], im['page'], im['match'], ' - text over picture' if im['text_overlap'] else ''))
    open(os.path.join(outdir, 'index.html'), 'w').write(
        '<html><body style="font-family:sans-serif;background:#222;color:#eee"><style>.c{display:inline-block;'
        'width:280px;margin:6px;vertical-align:top}img{max-width:280px;max-height:280px}</style>%s</body></html>' % ''.join(cells))
    return 'review page: %d pictures' % len(cells)


if __name__ == '__main__':
    a = [x for x in sys.argv[1:] if not x.startswith('--')]
    if '--review' in sys.argv: print(review(a[0], sys.argv[sys.argv.index('--review') + 1]))
    else: print(run(a[0], a[1]))
