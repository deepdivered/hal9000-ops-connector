import os
"""Cell reader (profile 'cells'). Finds each dice table on a page by its number column (a run of rolls 1,2,3.. or 1-2,3-4..
standing at one x position), cuts the table's area, finds the column gutters, and fills a grid of cells row by row.
Text comes from the PDF word positions (exact); the geometry is what a picture-based cell reader would find.
Works on pages with a text layer. Multi-column pages work because each number column is its own table.
cells_for(doc, t) -> rows [{lo, hi, text, cells}] for table t (from tables2) or None."""
import re
NUM = re.compile(r'^0?(\d{1,3})(?:[-–]0?(\d{1,3}|00))?[.):]?$')
_PC = {}
_dk = lambda d: getattr(d, 'name', None) or id(d)  # cache key by file name, not memory id (ids are reused after a document is closed)


def _roll(tok):
    m = NUM.match(tok)
    if not m: return None
    lo = int(m.group(1)); hi = m.group(2)
    hi = 100 if hi == '00' else (int(hi) if hi else lo)
    return (lo, hi) if hi >= lo and lo >= 1 else None


def vlines(ws):
    ws = sorted(ws, key=lambda w: ((w[1] + w[3]) / 2, w[0])); L = []
    for w in ws:
        cy = (w[1] + w[3]) / 2; h = w[3] - w[1]
        if L and abs(cy - L[-1]['cy']) <= 0.45 * max(h, L[-1]['h']):
            L[-1]['w'].append(w); n = len(L[-1]['w']); L[-1]['cy'] = (L[-1]['cy'] * (n - 1) + cy) / n
        else: L.append(dict(cy=cy, h=h, w=[w]))
    for l in L: l['w'].sort(key=lambda w: w[0])
    return L


def _gutters(lines, xl, xr):
    n = len(lines); size = int(xr - xl) + 2; cov = [0] * size
    for l in lines:
        seen = set()
        for w in l['w']:
            for b in range(max(0, int(w[0] - xl)), min(size, int(w[2] - xl) + 1)): seen.add(b)
        for b in seen: cov[b] += 1
    lim = max(0, 0.06 * n); cuts = []; i = 0
    while i < size:
        if cov[i] <= lim:
            j = i
            while j < size and cov[j] <= lim: j += 1
            if j - i >= 6 and i > 0 and j < size - 1: cuts.append(xl + (i + j) / 2)
            i = j
        else: i += 1
    return cuts


_DC = {}


def drawn(page, xl, y0, xr, y1):
    """Vector lines and shaded boxes inside the table area -> (vertical cut x positions, horizontal cut y positions).
    A thin vertical line or the edge of a tall shaded box is a column cut; a thin horizontal line or the edge of a wide
    shaded band is a row cut. (Pictures of tables would need the same idea on pixels: edge lines and brightness changes.)"""
    k = (_dk(page.parent), page.number)
    if k not in _DC:
        try: _DC[k] = page.get_drawings()
        except Exception: _DC[k] = []
    H = max(1.0, y1 - y0); Wd = max(1.0, xr - xl); vc, hc = [], []; pa = page.rect.width * page.rect.height
    for d in _DC[k]:
        r = d['rect']
        if r.x1 < xl - 2 or r.x0 > xr + 2 or r.y1 < y0 - 2 or r.y0 > y1 + 2 or r.width * r.height > 0.7 * pa: continue
        fill = d.get('fill'); shaded = fill is not None and min(fill) < 0.97
        if r.width <= 2.5 and r.height >= 0.5 * H: vc.append((r.x0 + r.x1) / 2)
        elif r.height <= 2.5 and r.width >= 0.5 * Wd: hc.append((r.y0 + r.y1) / 2)
        elif shaded:
            if r.height >= 0.5 * H and r.width < 0.9 * Wd: vc += [r.x0, r.x1]
            if r.width >= 0.7 * Wd and r.height < 0.6 * H: hc += [r.y0, r.y1]
    return sorted(set(round(x, 1) for x in vc if xl + 3 < x < xr - 3)), sorted(set(round(y, 1) for y in hc if y0 < y < y1))


LAST = {}


def pixel_ev(page, bbox, cuts, hrules):
    """Look at the picture of the table area: does brightness step or a dark thin line sit at each column cut?
    Works on scanned pages too. Returns (lines_found, steps_found) counted over the cuts."""
    try:
        import fitz
        x0, y0, x1, y1 = bbox
        pm = page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=fitz.Rect(x0, y0, x1, y1), colorspace=fitz.csGRAY)
        W, H = pm.width, pm.height; b = pm.samples
        if W < 20 or H < 10: return 0, 0
        def col(x):
            xi = int((x - x0) * 2)
            if xi < 2 or xi >= W - 2: return None
            return sum(b[r * W + xi] for r in range(H)) / H
        ln = st = 0
        for c in cuts:
            m, l, r = col(c), col(c - 4), col(c + 4)
            if m is None or l is None or r is None: continue
            if m < min(l, r) - 25: ln += 1
            elif abs(l - r) > 12: st += 1
        return ln, st
    except Exception:
        return 0, 0


def pix_cuts(page, bbox, numr):
    """Pixel version of the comic reader's gutter cut: render the table area, take the background colour from its edge,
    and find vertical bands that are (nearly) empty of ink from top to bottom, allowing a few short crossings.
    Also finds thin dark vertical lines. Returns [(x_centre_in_points, width_in_points)] right of the number column."""
    try:
        import fitz
        x0, y0, x1, y1 = bbox
        pm = page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=fitz.Rect(x0, y0, x1, y1), colorspace=fitz.csGRAY)
        W, H = pm.width, pm.height; b = pm.samples
        if W < 40 or H < 20: return []
        edge = [b[r * W + c] for r in range(H) for c in (0, 1, W - 2, W - 1)] + [b[c] for c in range(W) for r in (0, 1, H - 2, H - 1) if False]
        bg = max(set(v // 8 for v in edge), key=[v // 8 for v in edge].count) * 8 + 4
        ink = [0] * W
        for r in range(H):
            o = r * W
            for c in range(W):
                if abs(b[o + c] - bg) > 40: ink[c] += 1
        frac = [v / H for v in ink]
        out = []; c = 0; lo = int((numr - x0) * 2) + 2
        while c < W:
            if c > lo and frac[c] <= 0.04:
                e = c
                while e < W and frac[e] <= 0.04: e += 1
                if e - c >= 6 and c > lo + 4 and e < W - 4: out.append((x0 + (c + e) / 4.0, (e - c) / 2.0))
                c = e
            elif c > lo and frac[c] >= 0.75 and (c + 1 >= W or frac[c + 1] < 0.75) and c < W - 3:
                out.append((x0 + c / 2.0, 0.5)); c += 1
            else: c += 1
        return out
    except Exception:
        return []


def pix_rowgaps(page, bbox, tops, rolls):
    """Horizontal bands in the picture: the empty gap above a row start should be bigger than the gaps between wrapped
    lines inside rows (or there is a rule). Returns (share of row starts that pass, [roll numbers that do not]) or None
    when the rows are single lines (no inner gaps to compare with)."""
    try:
        import fitz
        x0, y0, x1, y1 = bbox
        pm = page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=fitz.Rect(x0, y0, x1, y1), colorspace=fitz.csGRAY)
        W, H = pm.width, pm.height; b = pm.samples
        if W < 40 or H < 20 or len(tops) < 4: return None
        edge = [b[r * W + c] for r in range(H) for c in (0, 1, W - 2, W - 1)]
        bg = max(set(v // 8 for v in edge), key=[v // 8 for v in edge].count) * 8 + 4
        fr = []
        for r in range(H):
            o = r * W; fr.append(sum(1 for c in range(W) if abs(b[o + c] - bg) > 40) / W)
        empty = [f <= 0.02 for f in fr]; rule = [f >= 0.7 for f in fr]
        runs = []; r = 0
        while r < H:
            if empty[r]:
                e = r
                while e < H and empty[e]: e += 1
                runs.append((r, e)); r = e
            else: r += 1
        ty = [int((t - y0) * 2) for t in tops]
        def above(t):
            best = 0
            for a, e in runs:
                if abs(e - t) <= 8: best = max(best, (e - a) / 2.0)
            if any(rule[max(0, t - 8):t + 2]): best = max(best, 99)
            return best
        gaps = [above(t) for t in ty[1:]]
        inner = [(e - a) / 2.0 for a, e in runs if all(abs(e - t) > 8 and abs(a - t) > 8 for t in ty) and a > 2 and e < H - 2]
        if len(inner) < 2: return None
        inner.sort(); med = inner[len(inner) // 2]
        ok = [g >= 1.15 * med for g in gaps]
        return sum(ok) / len(ok), [rolls[i + 1] for i, v in enumerate(ok) if not v]
    except Exception:
        return None


def sentence_ev(rows):
    """Text in one cell reads as a unit: it starts with a capital (or digit) and ends with a stop mark.
    Returns (share of cells that do, share of rows whose last cell does not end cleanly)."""
    cs = [c for r in rows for c in r['cells'][-1:] if c.strip()]
    if len(cs) < 3: return 0.0, 0.0
    ok = lambda c: (c.strip()[0].isupper() or c.strip()[0].isdigit() or c.strip()[0] in '"\'(') and c.strip()[-1] in '.!?:;)"\'*'
    share = sum(1 for c in cs if ok(c)) / len(cs)
    return share, 1.0 - share


def score(page, bbox, tcuts, vc, cuts, hc, nrows, rows=None, pc=None, rg=None):
    """Sureness of the column cuts: each kind of evidence adds, more kinds together is higher (0-10)."""
    ev = {}
    near = lambda c, L: any(abs(c - v) <= 6 for v in L)
    n = max(1, len(cuts))
    ev['gutter'] = sum(1 for c in cuts if near(c, tcuts)) / n
    ev['drawn'] = sum(1 for c in cuts if near(c, vc)) / n
    ln, st = pixel_ev(page, bbox, cuts, hc)
    ev['pixline'] = ln / n; ev['contrast'] = st / n
    ev['rowrules'] = min(1.0, len(hc) / max(1, nrows))
    ev['sentence'] = sentence_ev(rows)[0] if rows else 0.0
    ev['rowgap'] = rg[0] if rg else 0.0
    ev['pixgutter'] = sum(1 for c in cuts if near(c, [p for p, _w in (pc or [])])) / n
    kinds = sum(1 for k in ('gutter', 'drawn', 'pixline', 'contrast', 'rowrules', 'sentence', 'pixgutter', 'rowgap') if ev[k] >= (0.6 if k == 'sentence' else 0.5))
    sc = round(2 * kinds + 2 * ev['gutter'] * (ev['drawn'] or ev['pixline'] or ev['contrast']), 1)
    return min(10, sc), {k: round(v, 2) for k, v in ev.items()}


def chains(page):
    if page.number in _PC.get(_dk(page.parent), {}): return _PC[_dk(page.parent)][page.number]
    ws = [w for w in page.get_text('words') if w[4].strip()]
    anc = [(w, _roll(w[4])) for w in ws]; anc = [(w, r) for w, r in anc if r]
    cl = []
    for w, r in sorted(anc, key=lambda a: a[0][0]):
        for c in cl:
            if abs(c['x'] - w[0]) <= 4: c['a'].append((w, r)); break
        else: cl.append(dict(x=w[0], a=[(w, r)]))
    out = []
    for c in cl:
        run = []
        for w, r in sorted(c['a'], key=lambda a: a[0][1]):
            if run and r[0] == run[-1][1][1] + 1 and w[1] > run[-1][0][1]: run.append((w, r))
            else:
                if len(run) >= 4: out.append(run)
                run = [(w, r)]
        if len(run) >= 4: out.append(run)
    res = []
    for run in out:
        xl = min(w[0] for w, _ in run) - 2; y0 = run[0][0][1]; y1 = run[-1][0][3]
        right = [min(w[0] for w, _ in o) - 2 for o in out if o is not run and min(w[0] for w, _ in o) > xl + 20 and o[0][0][1] < y1 and o[-1][0][3] > y0]
        xr = min(right) if right else page.rect.x1 - 8
        h = run[-1][0][3] - run[-1][0][1]
        sub = [w for w in ws if xl <= (w[0] + w[2]) / 2 <= xr and w[1] >= run[-1][0][1] - 1]
        prev = run[-1][0][3]; ybot = prev
        for l in vlines(sub):
            if l['cy'] < run[-1][0][1]: continue
            if l['w'][0][1] - prev > max(2.0, 0.55 * h) or abs((l['w'][0][3] - l['w'][0][1]) - h) > 0.3 * h: break
            prev = max(w[3] for w in l['w']); ybot = prev
        vc, hc = drawn(page, xl, y0 - 2, xr, ybot + 2)
        below = [x for x in hc if x > run[-1][0][3] + 0.5]
        if below: ybot = min(ybot, min(below))
        tw = [w for w in ws if xl <= (w[0] + w[2]) / 2 <= xr and y0 - 1 <= w[1] and w[1] < ybot - 0.2]
        lines = vlines(tw); cuts = _gutters(lines, xl, xr); tcuts = list(cuts)
        numr = max(w[2] for w, _ in run) + 1
        if not cuts or cuts[0] > numr + 40: cuts = [numr + 1] + [c for c in cuts if c > numr + 2]
        cuts = [c for c in cuts if c > numr] if cuts and cuts[0] < numr else cuts
        if len(cuts) > 6: cuts = cuts[:1]
        if vc: cuts = sorted([c for c in cuts if all(abs(c - v) > 6 for v in vc)] + [v for v in vc if v > numr - 4])[:6]
        pc = pix_cuts(page, [xl, y0, xr, ybot], numr) if os.environ.get('PIXCUTS', '1') == '1' else []
        if pc and cuts:
            snap = lambda c: min([p for p, _w in pc], key=lambda p: abs(p - c)) if min(abs(p - c) for p, _w in pc) <= 12 else c
            cuts = [cuts[0]] + [snap(c) for c in cuts[1:]]
            if len(cuts) == 1:
                cuts += [p for p, w in pc if w >= 10 and p > cuts[0] + 20][:5]
            cuts = sorted(set(round(c, 1) for c in cuts))
        bounds = [xl] + cuts + [xr + 1]
        tops = [max([x for x in hc if (run[i - 1][0][3] if i else y0 - 3) - 1 <= x <= w[1] + 1.5] or [w[1] - 1]) for i, (w, _r) in enumerate(run)]
        rows = []
        for i, (w, r) in enumerate(run):
            top = tops[i]; bot = tops[i + 1] if i + 1 < len(run) else ybot
            rw = [x for x in tw if top <= x[1] < bot - 0.2 or (i + 1 == len(run) and x[1] >= top and x[1] < ybot)]
            cells = []
            for b in range(len(bounds) - 1):
                cw = [x for x in rw if bounds[b] <= (x[0] + x[2]) / 2 < bounds[b + 1] and not (b == 0 and x is w)]
                cells.append(' '.join(' '.join(q[4] for q in l['w']) for l in vlines(cw)).strip())
            rows.append(dict(lo=r[0], hi=r[1], cells=cells[1:] if len(cells) > 1 else cells, text=' | '.join(c for c in cells[1:] if c)))
        rg = pix_rowgaps(page, [xl, y0, xr, ybot], tops + [ybot], [r[0] for _w, r in run])
        sc, ev = score(page, [xl, y0, xr, ybot], tcuts, vc, cuts, hc, len(run), rows, pc, rg)
        res.append(dict(first=run[0][1][0], rows=rows, bbox=[xl, y0, xr, ybot], score=sc, ev=ev, weak=(rg[1] if rg else [])))
    _PC.setdefault(_dk(page.parent), {})[page.number] = res
    return res


USED = set()  # (page, grid signature) already handed to a table in this book run
def _key(ch): return tuple(str(r.get('text', ''))[:20] for r in ch['rows'][:3])
def cells_for(doc, t):
    """Grid for table t. Several grids on one page each get their own (unused ones first, then best word agreement with the draft).
    If every matching grid is already taken by another table on the page, LAST['dup'] is set and None returned: t is a duplicate detection."""
    if t['page'] < 1 or t['page'] > len(doc): return None
    want = t['rows']; best = None
    for ch in chains(doc[t['page'] - 1]):
        if ch['first'] != want[0]['lo']: continue
        d = abs(len(ch['rows']) - len(want))
        if d > 3: continue
        k = (t['page'], _key(ch)); rank = (d, k in USED, -_agree(want, ch['rows']))
        if best is None or rank < best[0]: best = (rank, ch, k)
    LAST.clear()
    if best and best[2] in USED:
        LAST['dup'] = True; return None
    if best:
        USED.add(best[2]); LAST.update(score=best[1].get('score', 0), ev=best[1].get('ev', {}), weak=best[1].get('weak', []))
    return best[1]['rows'] if best else None


def _nz(x): return re.sub(r'[^a-z0-9]', '', str(x).lower())[:14]
def _agree(a, b):
    """share of row pairs whose texts start alike (draft text reader vs cell reader)"""
    pr = [(_nz(x['text']), _nz(y['text'])) for x, y in zip(a, b)]
    pr = [(x, y) for x, y in pr if x and y]
    return sum(1 for x, y in pr if x[:8] in y or y[:8] in x) / max(1, len(pr))


def cells_for_join(doc, t):
    """Router (TABLES_ROUTER=1): like cells_for, but a table that continues over the next pages is joined from the chains that pick up
    where the last one ended (up to 12 pages). Rows past the table's last roll are dropped. On a page with several tables the start
    chain is the one whose rows agree best with the draft; the joined result is kept only if at least 60% of its rows agree with the draft."""
    if t['page'] < 1 or t['page'] > len(doc) or not t['rows']: return None
    want = t['rows']; end = want[-1]['hi']; rows = []; scs = []; ev = None; weak = []
    first = [c for c in chains(doc[t['page'] - 1]) if c['first'] == want[0]['lo']]
    if not first: return None
    start = max(first, key=lambda c: _agree(want, c['rows']))
    for q in range(t['page'] - 1, min(len(doc), t['page'] + 11)):
        cand = [start] if q == t['page'] - 1 else []
        nxt = rows[-1]['hi'] + 1 if rows else want[0]['lo']
        if q != t['page'] - 1:
            cand = [c for c in chains(doc[q]) if c['first'] == nxt]
            if len(cand) > 1: cand = [max(cand, key=lambda c: _agree(want[len(rows):], c['rows']))]
        else:
            # same page: further columns of this table
            for c in sorted(chains(doc[q]), key=lambda c: c['first']):
                if c is not start and c['first'] == start['rows'][-1]['hi'] + 1 and c['first'] > start['first']: cand.append(c); break
        if not cand: break
        for ch in cand:
            for r in ch['rows']:
                if r['lo'] > end: break
                rows.append(dict(r, hi=min(r['hi'], end)))
            scs.append(ch.get('score', 0))
            if ev is None: ev = ch.get('ev', {}); weak = ch.get('weak', [])
        if rows[-1]['hi'] >= end: break
    LAST.clear()
    if not rows or abs(len(rows) - len(want)) > 3 or _agree(want, rows) < 0.6: return None
    LAST.update(score=min(scs), ev=ev or {}, weak=weak)
    return rows
