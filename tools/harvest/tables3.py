#!/usr/bin/env python3
"""Table finder v3 (local only, no AI): reads tables from the PDF LAYOUT, then indexes them.
Why: flattened page text loses the columns, so side-by-side tables get mashed together and the last row of a table
swallows the next heading. Here each page is rebuilt column by column from the positions, sizes and boldness of the
words (and from drawn grids where the PDF has them), and only then handed to the same strict number-sequence parser
as v2 (tables2.py). Scanned pages have no layout, so they fall back to the OCR text the harvester saved.
Usage:
  python tables3.py run <harvest folder> <books root> <list of pdf paths> [max books]   -> <book>/tables3.json, catalog3.md, _tables3.tsv
  python tables3.py index <harvest folder>                                              -> _index.sqlite, _index.md
The index holds every table (tables3 if present, else tables2), marks duplicates across books, and is searchable."""
import sys, os, re, json, warnings, hashlib
warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tables2 as T

NUMTOK = re.compile(r'^\d{1,4}(?:[-–](?:\d{1,4}|00))?[.):]?$')
NUMSTART = re.compile(r'^\d{1,4}(?:[-–](?:\d{1,4}|00))?[.):]?(\s|$)')
GLUE = re.compile(r'^(\d{1,4}[.)])(?=[A-Za-z])')
CAPS = re.compile(r'\s+((?:[A-Z][A-Z&\'\-]{2,}[:,]?\s+){1,}[A-Z][A-Z&\'\-]{2,}\b.*)$')
GAP = 14.0


def slug_of(pdf):
    stem = os.path.splitext(os.path.basename(pdf))[0]
    return re.sub(r'\W+', '-', stem).strip('-').lower()[:50]


def clean(t):
    return re.sub(r'\s+', ' ', t.replace(' ', ' ').replace('‐', '-')).strip()


def segments(page, skip):
    """Text pieces with position and style. A wide horizontal gap starts a new piece (a new column)."""
    segs = []
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            if abs(l["dir"][0] - 1) > 0.01:
                continue
            cur = None
            for s in sorted((s for s in l["spans"] if s["text"].strip()), key=lambda s: s["bbox"][0]):
                x0, y0, x1, y1 = s["bbox"]
                if any(r[0] <= (x0 + x1) / 2 <= r[2] and r[1] <= (y0 + y1) / 2 <= r[3] for r in skip):
                    continue
                if cur and x0 - cur["x1"] <= GAP:
                    cur["t"] += ("" if x0 - cur["x1"] < 1.0 else " ") + s["text"]
                    cur["x1"] = x1; cur["size"] = s["size"]; cur["bold"] = bool(s["flags"] & 16)
                else:
                    cur = dict(x0=x0, y0=y0, x1=x1, y1=y1, t=s["text"], size=s["size"], bold=bool(s["flags"] & 16))
                    segs.append(cur)
    for s in segs:
        s["t"] = clean(s["t"])
    segs = [s for s in segs if s["t"]]
    segs.sort(key=lambda s: (round(s["y0"] / 3), s["x0"]))
    out, i = [], 0
    while i < len(segs):            # a number alone + the entry to its right on the same line = one piece
        s = segs[i]
        if NUMTOK.match(s["t"]) and i + 1 < len(segs):
            n = segs[i + 1]
            if abs(n["y0"] - s["y0"]) < 0.6 * (s["y1"] - s["y0"]) and 0 <= n["x0"] - s["x1"] < 140 and not NUMSTART.match(n["t"]):
                out.append(dict(n, x0=s["x0"], t=s["t"] + " " + n["t"], num=True)); i += 2
                continue
        out.append(dict(s, num=bool(NUMSTART.match(s["t"])))); i += 1
    return out


def column_lines(segs):
    """Order the pieces column by column. Blank lines mark a style change or a big vertical jump."""
    xs = sorted(s["x0"] for s in segs if s["num"])
    anchors, grp = [], []
    for x in xs:
        if grp and x - grp[-1] > 8:
            if len(grp) >= 4: anchors.append(grp[0])
            grp = []
        grp.append(x)
    if len(grp) >= 4: anchors.append(grp[0])
    if not anchors:
        return [(s["y0"], s["t"]) for s in sorted(segs, key=lambda s: (round(s["y0"] / 3), s["x0"]))]
    top = min(s["y0"] for s in segs if s["num"])
    cols = {}
    for s in segs:
        c = -1
        for k, a in enumerate(anchors):
            if a <= s["x0"] + 6: c = k
        if c == -1: c = -1 if s["y0"] < top else len(anchors)
        cols.setdefault(c, []).append(s)
    out = []
    for c in sorted(cols):
        prev = None
        for s in sorted(cols[c], key=lambda s: (round(s["y0"] / 3), s["x0"])):
            if prev is not None:
                h = max(1.0, prev["y1"] - prev["y0"])
                style = (round(s["size"] * 2), s["bold"]) != (round(prev["size"] * 2), prev["bold"])
                if (s["y0"] - prev["y1"] > 1.8 * h or style) and not NUMTOK.match(prev["t"]) and abs(s["y0"] - prev["y0"]) > 2:
                    out.append((s["y0"], ''))
            out.append((s["y0"], s["t"])); prev = s
        out.append((0, ''))
    return out


def grid_lines(tab):
    """A drawn grid: pair each number column with the text columns to its right; other cells are read line by line."""
    data = tab.extract()
    if not data or tab.col_count < 2 or len(data) < 3:
        return None
    ncol = max(len(r) for r in data)
    cell = lambda i, j: (data[i][j] if j < len(data[i]) and data[i][j] else '')
    numcol = []
    for j in range(ncol):
        vals = [clean(cell(i, j)) for i in range(len(data))]
        ne = [v for v in vals if v]
        numcol.append(len(ne) >= 3 and sum(1 for v in ne if NUMTOK.match(v)) >= 0.6 * len(ne))
    out, j = [], 0
    while j < ncol:
        if numcol[j]:
            k = j + 1
            while k < ncol and not numcol[k]: k += 1
            for i in range(len(data)):
                n = clean(cell(i, j)); txt = clean(" ".join(cell(i, c) for c in range(j + 1, k)))
                if n or txt: out.append(clean(n + " " + txt))
            out.append(''); j = k
        else:
            for i in range(len(data)):
                for ln in cell(i, j).split('\n'):
                    if clean(ln): out.append(clean(ln))
                out.append('')
            j += 1
    return out


def page_lines(page):
    grids, skip = [], []
    try:
        for tab in page.find_tables(strategy="lines").tables:
            gl = grid_lines(tab)
            if gl: grids.append((tab.bbox[1], gl)); skip.append(tab.bbox)
    except Exception:
        pass
    items = column_lines(segments(page, skip))
    if not grids:
        return [t for _, t in items]
    gtop = min(y for y, _ in grids)
    out = [t for y, t in items if t and y < gtop] + ['']
    for _, gl in sorted(grids, key=lambda g: g[0]): out += gl + ['']
    return out + [t for y, t in items if not (t and y < gtop)]


def ocr_pages(folder):
    pages, pg = {}, 0
    p = os.path.join(folder, 'pages.txt')
    if os.path.exists(p):
        for raw in open(p, errors='replace'):
            m = T.PAGE.match(raw.strip())
            if m: pg = int(m.group(1)); continue
            pages.setdefault(pg, []).append(raw.rstrip('\n'))
    return pages


def polish(t):
    """Last row: cut a heading in capitals that got glued on; flag (do not cut) a suspiciously long tail."""
    rows = t['rows']
    if len(rows) >= 4:
        body = [r['text'] for r in rows[:-1] if r['text']]
        last = rows[-1]
        if body and not any(b.isupper() for b in body[:6]):
            m = CAPS.search(last['text'])
            if m and m.start() > 0: last['text'] = last['text'][:m.start()].strip(); t['tail_cut'] = True
        med = sorted(len(b) for b in body)[len(body) // 2] if body else 0
        if med and len(last['text']) > max(3 * med, med + 60): t['tail_suspect'] = True
    return t


def book(args):
    pdf, base = args
    import fitz
    slug = slug_of(pdf); folder = os.path.join(base, slug)
    if not os.path.isdir(folder):
        return slug, None, 'not harvested yet'
    try:
        doc = fitz.open(pdf)
        ocr, lines, src = ocr_pages(folder), [], {}
        for pno in range(len(doc)):
            pg = pno + 1
            lines.append((pg, '=====PAGE %d=====' % pg))
            page = doc[pno]
            if len(page.get_text().strip()) >= 40:
                body = page_lines(page); src[pg] = 'layout'
            else:
                body = [clean(x) if x.strip() else '' for x in ocr.get(pg, [])]; src[pg] = 'ocr'
            lines += [(pg, GLUE.sub(r'\1 ', x)) for x in body]
        tabs = T.find_lists(lines) + T.find_paired(lines)
        seen, keep = set(), []
        for t in sorted(tabs, key=lambda t: (t['page'], t['kind'] != 'list')):
            key = (t['page'], t['rows'][0]['text'][:40], len(t['rows']))
            if key in seen: continue
            seen.add(key); t['src'] = src.get(t['page'], 'ocr'); keep.append(polish(t))
        json.dump(keep, open(os.path.join(folder, 'tables3.json'), 'w'), indent=1)
        cat = ['# Catalog v3: %s' % slug, '', '| title | page | kind | src | die | rows | status |', '|---|---|---|---|---|---|---|']
        for t in keep:
            cat.append('| %s | %d | %s | %s | %s | %d | %s |' % (t['title'][:60].replace('|', '/'), t['page'], t['kind'], t['src'], t['die'] or '', len(t['rows']), t['status']))
        open(os.path.join(folder, 'catalog3.md'), 'w').write('\n'.join(cat) + '\n')
        c = {}
        for t in keep: c[t['status']] = c.get(t['status'], 0) + 1
        c['layout_pages'] = sum(1 for v in src.values() if v == 'layout'); c['ocr_pages'] = len(src) - c['layout_pages']
        return slug, c, ''
    except Exception as e:
        return slug, None, repr(e)[:150]


ST = ('ok', 'ok-inferred', 'list', 'partial', 'paired')


def run(base, root, listfile, limit):
    from multiprocessing import Pool
    pdfs = [os.path.join(root, l.strip()) for l in open(listfile) if l.strip()]
    if limit: pdfs = pdfs[::max(1, len(pdfs) // limit)][:limit]
    old = {}
    for l in open(os.path.join(base, '_tables2.tsv')).read().splitlines()[1:]:
        p = l.split('\t'); old[p[0]] = p[1:6]
    out = ['book\t' + '\t'.join(ST) + '\tlayout_pages\tocr_pages\t| v2: ok\tok-inferred\tlist\tpaired\tpartial']
    tot, tot2, bad = dict.fromkeys(ST, 0), dict.fromkeys(ST, 0), []
    with Pool(int(os.environ.get('WORKERS', '6'))) as pool:
        for slug, c, err in pool.imap_unordered(book, [(p, base) for p in pdfs], chunksize=1):
            if c is None: bad.append('%s: %s' % (slug, err)); continue
            o = old.get(slug, ['0'] * 5)
            for k in ST: tot[k] += c.get(k, 0)
            for k, v in zip(('ok', 'ok-inferred', 'list', 'paired', 'partial'), o): tot2[k] += int(v)
            out.append('%s\t%s\t%d\t%d\t| %s' % (slug, '\t'.join(str(c.get(k, 0)) for k in ST), c['layout_pages'], c['ocr_pages'], '\t'.join(o)))
    open(os.path.join(base, '_tables3.tsv'), 'w').write('\n'.join(out) + '\n')
    print('tables3: %d books done, %d skipped' % (len(out) - 1, len(bad)))
    print('  v3 (layout):', tot)
    print('  v2 (text)  :', tot2)
    for b in bad[:15]: print('  skipped', b)


def index(base):
    import sqlite3
    db = os.path.join(base, '_index.sqlite')
    if os.path.exists(db): os.remove(db)
    con = sqlite3.connect(db)
    con.executescript("""create table tables(id integer primary key, book text, title text, page int, die int, nrows int,
        status text, kind text, src text, sig text, dup_of int, flags text);
        create table rows(table_id int, lo int, hi int, text text, cells text);
        create index rows_t on rows(table_id);
        create virtual table search using fts5(title, book, body, content='');""")
    first, n, dups, by = {}, 0, 0, {}
    for slug in sorted(os.listdir(base)):
        f = next((x for x in (os.path.join(base, slug, n) for n in ('tables4.json', 'tables3.json', 'tables2.json')) if os.path.exists(x)), None)
        if not f: continue
        if not os.path.exists(f): continue
        for t in json.load(open(f)):
            body = ' | '.join(r['text'] for r in t['rows'])
            sig = hashlib.md5(re.sub(r'\W+', '', body.lower()).encode()).hexdigest()
            n += 1; dup = first.get(sig)
            if dup: dups += 1
            else: first[sig] = n
            flags = ','.join([k for k in ('tail_cut', 'tail_suspect', 'missing') if t.get(k)] + list(t.get('flags', [])))
            con.execute('insert into tables values(?,?,?,?,?,?,?,?,?,?,?,?)', (n, slug, t['title'], t['page'], t['die'], len(t['rows']),
                        t['status'], t['kind'], t.get('profile') or t.get('src', 'text'), sig, dup, flags))
            con.executemany('insert into rows values(?,?,?,?,?)', [(n, r['lo'], r['hi'], r['text'], json.dumps(r['cells']) if r.get('cells') else None) for r in t['rows']])
            if not dup: con.execute('insert into search(rowid, title, book, body) values(?,?,?,?)', (n, t['title'], slug, body[:4000]))
            b = by.setdefault(slug, {}); b[t['status']] = b.get(t['status'], 0) + 1
    con.commit(); con.close()
    md = ['# Harvest table index', '', '%d tables in %d books, %d are duplicates of an earlier table.' % (n, len(by), dups), '',
          '| book | ' + ' | '.join(ST) + ' |', '|---|' + '---|' * len(ST)]
    for slug in sorted(by): md.append('| %s | %s |' % (slug, ' | '.join(str(by[slug].get(k, 0)) for k in ST)))
    open(os.path.join(base, '_index.md'), 'w').write('\n'.join(md) + '\n')
    print('index: %d tables, %d books, %d duplicates -> %s' % (n, len(by), dups, db))


if __name__ == '__main__':
    if sys.argv[1] == 'run':
        run(sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5]) if len(sys.argv) > 5 else 0)
    else:
        index(sys.argv[2])
