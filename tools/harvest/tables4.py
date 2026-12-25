#!/usr/bin/env python3
"""Table reader v4: several readers ("profiles") per table, scored, best kept. Local only, no AI. Runs in harvest-ocr.
Starts from what tables2 found (tables2.json) and checks each table against the real PDF page:
  text    - tables2 rows as found in pages.txt
  layout  - PyMuPDF line positions, font size, bold and indent; only used to cut the LAST row where the text that follows
            the table changes style (font, bold, indent, big gap). Cut only if the kept part is an exact prefix. Never at
            a page or column end (cannot tell there).
  ruled   - PyMuPDF find_tables() on the page (tables with drawn lines or clean cell grids); kept if its first column is
            the same number run, gives cells per row
  toc     - not a reader: flags tables of contents / indexes (most rows end in page numbers) so they are not imported
Each candidate is scored (number run complete, matches die, no empty rows, even row lengths, no giant last row).
Output per book: tables4.json (tables2 fields + profile, score, flags, cells when ruled), catalog4.md; _tables4.tsv.
Usage: python tables4.py <harvest folder> <books root> <slug>=<pdf relative to books root> ..."""
import sys, os, re, json, statistics
import fitz
import csv
import cells

NUM = r'(\d{1,4})(?:\s*[-–]\s*(\d{1,4}|00))?'
PAGEREF = re.compile(r'(\.{2,}|\s)\d{1,3}(\s*[-–]\s*\d{1,3})?\s*$')


def norm(s):
    return re.sub(r'[^a-z0-9]+', '', s.lower())


_LC = {}


def page_lines(page):
    k = (id(page.parent), page.number)
    if k in _LC: return _LC[k]
    _LC[k] = _page_lines(page); return _LC[k]


def _page_lines(page):
    out = []
    for b in page.get_text('dict')['blocks']:
        if b.get('type') != 0: continue
        for l in b['lines']:
            sp = [s for s in l['spans'] if s['text'].strip()]
            if not sp: continue
            w = {}
            for s in sp: w[round(s['size'], 1)] = w.get(round(s['size'], 1), 0) + len(s['text'])
            # dominant size by characters; bold only when the whole line is bold (a bold lead-in name is not a heading)
            out.append(dict(text=''.join(s['text'] for s in l['spans']).strip(), bbox=l['bbox'],
                            size=max(w, key=w.get),
                            bold=all('bold' in s['font'].lower() or s['flags'] & 16 for s in sp)))
    return out


def layout_last_row(doc, t):
    """returns (new text, reason) or (None, reason)"""
    last = t['rows'][-1]; full = last['text']
    if len(full) < 60: return None, 'short'
    head = norm(full)[:14]
    pats = re.compile(r'^\s*%s\s*[.):]?\s*' % (re.escape(str(last['lo'])) + (r'\s*[-–]\s*' + re.escape(str(last['hi'] if last['hi'] != 100 else '00|100')) if last['hi'] != last['lo'] else '')))
    for pno in (t['page'], t['page'] + 1):
        if pno < 1 or pno > len(doc): continue
        lines = page_lines(doc[pno - 1])
        for i, ln in enumerate(lines):
            m = pats.match(ln['text'])
            if not m: continue
            rest = ln['text'][m.end():]; body = [ln] if rest else []
            j = i + 1
            if not rest:
                if j >= len(lines): continue
                body = [lines[j]]; rest = lines[j]['text']; j += 1
            if not norm(rest + ' ' + ' '.join(x['text'] for x in lines[j:j + 2])).startswith(head[:max(6, min(14, len(norm(rest))))]) and not head.startswith(norm(rest)[:14]):
                continue
            ref = dict(body[0]); x0 = ref['bbox'][0]; prev = ref; kept = [rest]; reason = 'end-of-text'
            while j < len(lines):
                ln2 = lines[j]; gap = ln2['bbox'][1] - prev['bbox'][3]
                if ln2['bbox'][1] < prev['bbox'][1] - 2 or abs(ln2['bbox'][0] - x0) > 0.5 * (ref['bbox'][2] - x0) + 40 and ln2['bbox'][0] > ref['bbox'][2]:
                    reason = 'column-end'; break
                if abs(ln2['size'] - ref['size']) > 0.6: reason = 'font-size'; break
                if ln2['bold'] != ref['bold']: reason = 'bold'; break
                if ln2['bbox'][0] < x0 - 4: reason = 'indent'; break
                if gap > max(3.0, 0.6 * ref['size']): reason = 'gap'; break
                kept.append(ln2['text']); prev = ln2; j += 1
            new = re.sub(r'\s+', ' ', ' '.join(kept)).strip()
            if reason in ('column-end', 'end-of-text'): return None, reason
            nf, nn = norm(full), norm(new)
            if not nn or not nf.startswith(nn): return None, 'not-prefix'
            if len(nf) - len(nn) < 30: return None, 'small-cut'
            return new, reason
    return None, 'anchor-not-found'


_TC = {}


def ruled(doc, t):
    k = (id(doc), t['page'])
    if k not in _TC:
        try: _TC[k] = doc[t['page'] - 1].find_tables().tables
        except Exception: _TC[k] = []
    tabs = _TC[k]
    want = [(r['lo'], r['hi']) for r in t['rows']]
    for tb in tabs:
        rows = [[(c or '').replace('\n', ' ').strip() for c in r] for r in tb.extract()]
        got = []
        for r in rows:
            m = re.match(r'^%s$' % NUM, r[0]) if r and r[0] else None
            if m:
                lo = int(m.group(1)); hi = 100 if m.group(2) == '00' else int(m.group(2) or lo)
                got.append(dict(lo=lo, hi=hi, text=' | '.join(c for c in r[1:] if c), cells=r[1:]))
        if len(got) >= 4 and got[0]['lo'] == want[0][0] and abs(len(got) - len(want)) <= 2:
            return got
    return None


def scan(doc):
    """Quick pass over every page: what drawn lines, columns, page-number endings and number density it has.
    Result is the game plan: which profiles to try on that page, in order, plus flags for weak spots."""
    from collections import Counter
    plan = {}
    for i in range(len(doc)):
        pg = doc[i]
        try: dr = pg.get_drawings()
        except Exception: dr = []
        nl = sum(1 for d in dr for it in d['items'] if it[0] in ('l', 're'))
        pl = page_lines(pg); n = max(1, len(pl))
        toc = sum(1 for l in pl if PAGEREF.search(l['text'])) / n
        c = Counter(round(l['bbox'][0] / 20) for l in pl); cols = sum(1 for v in c.values() if v >= 0.2 * n)
        num = sum(1 for l in pl if len(re.findall(r'\d', l['text'])) > 0.3 * max(1, len(l['text']))) / n
        prof = (['ruled'] if nl >= 12 else []) + ['cells', 'text', 'layout']
        fl = (['toc-like'] if toc >= 0.5 else []) + (['multicolumn'] if cols >= 3 else []) + (['dense-numbers'] if num >= 0.5 else [])
        plan[i + 1] = dict(profiles=prof, flags=fl, lines=nl, cols=cols)
    return plan


def override(base, slug):
    """optional hand plan: <book>/plan_override.json  {"12": ["ruled","text"], "20-30": ["text"]}; env FORCE=text,layout forces all pages"""
    o = {}
    f = os.path.join(base, slug, 'plan_override.json')
    if os.path.exists(f):
        for k, v in json.load(open(f)).items():
            a, _, b = k.partition('-')
            for p in range(int(a), int(b or a) + 1): o[p] = v
    return o


def score(rows, die):
    s, exp = 0, rows[0]['lo']
    run = all(r['lo'] == (rows[k - 1]['hi'] + 1 if k else r['lo']) for k, r in enumerate(rows))
    if run and rows[0]['lo'] == 1: s += 40
    if die and rows[-1]['hi'] == die: s += 30
    s -= 10 * sum(1 for r in rows if not r['text'])
    lens = [len(r['text']) for r in rows if r['text']] or [1]
    med = statistics.median(lens)
    if len(rows) > 2 and len(rows[-1]['text']) > 3 * max(med, 40): s -= 25
    if max(lens) > 5 * max(med, 30): s -= 10
    return s


def book(base, root, slug, rel):
    p = os.path.join(base, slug, 'tables2.json')
    if not os.path.exists(p): return None
    tabs = json.load(open(p)); pdf = os.path.join(root, rel)
    doc = fitz.open(pdf) if os.path.exists(pdf) else None
    plan = scan(doc) if doc else {}; ovr = override(base, slug); force = [x for x in os.environ.get('FORCE', '').split(',') if x]
    cnt = dict(text=0, ruled=0, trimmed=0, toc=0, check=0, nopdf=0 if doc else len(tabs))
    out = []; cells.USED.clear()
    for t in tabs:
        t = dict(t); flags = []; t['profile'] = 'text'
        die = t.get('die'); cands = {'text': t['rows']}
        pp = plan.get(t['page'], dict(profiles=['cells', 'text', 'layout'], flags=[])); profs = force or ovr.get(t['page']) or pp['profiles']
        for fl in pp['flags']:
            if fl in ('multicolumn', 'dense-numbers'): flags.append('scan:' + fl)
        if doc and 'ruled' in profs and t['kind'] == 'list':
            r = ruled(doc, t)
            if r: cands['ruled'] = r
        if doc and 'cells' in profs:
            try: r = cells.cells_for(doc, t)
            except Exception: r = None
            if os.environ.get('TABLES_ROUTER') == '1' and t['rows'] and (not r or r[-1]['hi'] < t['rows'][-1]['hi']):
                try: r2 = cells.cells_for_join(doc, t)
                except Exception: r2 = None
                if r2: r = r2; flags.append('router:joined')
            if not r and cells.LAST.get('dup') and t['kind'] == 'paired':  # the paired-column detector re-found a grid the list detector already read
                cnt['dupdrop'] = cnt.get('dupdrop', 0) + 1; continue
            if r:
                cands['cells'] = r; t['cells_sure'] = cells.LAST.get('score', 0); t['cells_ev'] = dict(cells.LAST.get('ev', {})); t['cells_weak'] = list(cells.LAST.get('weak', []))
        sc = {k: score(v, die) for k, v in cands.items()}
        if 'cells' in sc and len(cands['cells'][0].get('cells', [])) >= 2 and len(set(len(r.get('cells', [])) for r in cands['cells'])) == 1: sc['cells'] += 2 + t.get('cells_sure', 0) / 2
        if 'cells' in cands and t.get('cells_sure', 0) < 4: flags.append('check:cells-unsure')
        if 'cells' in cands and 0 < len(t.get('cells_weak', [])) <= 2: flags.append('check:rowstart:' + ','.join(str(x) for x in t['cells_weak'][:6]))
        best = max(sc, key=lambda k: (sc[k], k == 'text'))
        if best != 'text':
            t['rows'] = cands[best]; t['profile'] = best
        if 'cells' in cands and best != 'cells' and sum(1 for a, b in zip(cands['cells'], cands['text']) if norm(a['text']) != norm(b['text'])) + abs(len(cands['cells']) - len(cands['text'])) >= 2:
            flags.append('check:cells-vs-text')
        if 'ruled' in cands and abs(len(cands['ruled']) - len(cands['text'])) > 0:
            flags.append('check:ruled-vs-text-rows')
        if doc and t['profile'] == 'text' and 'layout' in profs:
            new, why = layout_last_row(doc, t)
            if new:
                t['rows'] = t['rows'][:-1] + [dict(t['rows'][-1], text=new)]
                t['profile'] = 'text+layout'; t['cut'] = why; cnt['trimmed'] += 1
                sc['text+layout'] = score(t['rows'], die)
        if sum(1 for r in t['rows'] if PAGEREF.search(r['text'])) >= 0.6 * len(t['rows']):
            t['status'] = 'toc'; cnt['toc'] += 1
        t['plan'] = profs; t['scores'] = sc; t['score'] = sc.get(t['profile'], sc['text'])
        rr = t['rows']  # an untitled ruled grid (rows 1-N x columns 1-M from the cell reader): record its shape and give it a findable title
        if t['profile'] == 'cells' and (not t.get('title') or t.get('status') == 'paired') and t.get('cells_sure', 0) >= 4 and 2 <= len(rr) <= 6 and [r['lo'] for r in rr] == list(range(1, len(rr) + 1)) and all(r['lo'] == r['hi'] for r in rr) \
                and len({len(r.get('cells', [])) for r in rr}) == 1 and 2 <= len(rr[0].get('cells', [])) <= 6:
            if t.get('status') == 'paired': t['status'] = 'ok-inferred'; t['title_draft'] = t.get('title', ''); flags.append('grid:from-paired-detector')  # its grid is unique on the page (duplicates were dropped above)
            t['grid'] = [len(rr), len(rr[0]['cells'])]; t['title'] = 'Grid %dx%d: %s ... %s' % (len(rr), len(rr[0]['cells']), rr[0]['cells'][0], rr[-1]['cells'][-1])
        if flags: t['flags'] = flags; cnt['check'] += 1
        cnt['ruled' if t['profile'] == 'ruled' else 'text'] += 1; cnt['cells'] = cnt.get('cells', 0) + (t['profile'] == 'cells')
        out.append(t)
    try:
        import tablefix; fx = tablefix.run(base, slug, out); cnt['titlefix'] = fx['titles']; cnt['extended'] = fx['extended']
    except Exception as e: print('tablefix failed', slug, e)
    try:
        import docling_apply; dn = docling_apply.apply(base, slug, out); cnt['docling'] = dn['applied']; cnt['review'] = dn['review']
    except Exception as e: print('docling_apply failed', slug, e)
    # stable table numbers: a table keeps its number across reruns (matched by page + first roll), new ones get the next free number
    old = {}
    try:
        for o in json.load(open(os.path.join(base, slug, 'tables4.json'))):
            if o.get('num'): old[(o['page'], o['rows'][0]['lo'] if o.get('rows') else 0)] = o['num']
    except Exception: pass
    used = set(old.values()); nxt = max(used or [0]) + 1
    for t in out:
        k = (t['page'], t['rows'][0]['lo'] if t.get('rows') else 0)
        if k in old and old[k] not in [x.get('num') for x in out if x is not t]: t['num'] = old[k]
        else:
            while nxt in used: nxt += 1
            t['num'] = nxt; used.add(nxt)
    json.dump(out, open(os.path.join(base, slug, 'tables4.json'), 'w'), indent=1)
    json.dump({str(k): v for k, v in plan.items()}, open(os.path.join(base, slug, 'plan4.json'), 'w'))
    cat = ['# Catalog v4: %s' % slug, '', '| title | page | die | rows | status | profile | score | flags |', '|---|---|---|---|---|---|---|---|']
    for t in out:
        cat.append('| %s | %d | %s | %d | %s | %s | %s | %s |' % (t['title'][:50].replace('|', '/'), t['page'], t.get('die') or '', len(t['rows']),
                   t['status'], t['profile'], t['score'], ','.join(t.get('flags', []))))
    open(os.path.join(base, slug, 'catalog4.md'), 'w').write('\n'.join(cat) + '\n')
    with open(os.path.join(base, slug, 'tables4.csv'), 'w', newline='') as fh:  # one CSV per book: page, title, status, profile, roll, then one column per cell
        w = csv.writer(fh); w.writerow(['page', 'title', 'status', 'profile', 'roll', 'cells...'])
        for t in out:
            for r in t['rows']:
                w.writerow([t['page'], t['title'], t['status'], t['profile'], r['lo'] if r['lo'] == r['hi'] else '%s-%s' % (r['lo'], r['hi'])] + (r.get('cells') or [r['text']]))
    # one CSV per table: <book>/tables/<Book Name> Table 001.csv, plus tables/_index.csv
    bname = re.sub(r"[^\w .-]+", ' ', os.path.splitext(os.path.basename(rel))[0] if rel and rel != '-' else slug).strip()
    bname = re.sub(r'\s+', ' ', bname) or slug
    td = os.path.join(base, slug, 'tables'); os.makedirs(td, exist_ok=True)
    for f in os.listdir(td):
        if f.endswith('.csv'): os.remove(os.path.join(td, f))
    with open(os.path.join(td, '_index.csv'), 'w', newline='') as ix:
        iw = csv.writer(ix); iw.writerow(['file', 'num', 'title', 'page', 'die', 'rows', 'status', 'profile', 'score', 'cells_sure', 'flags'])
        for t in sorted(out, key=lambda x: x['num']):
            name = '%s Table %03d.csv' % (bname, t['num']); t['file'] = 'tables/' + name
            with open(os.path.join(td, name), 'w', newline='') as fh:
                w = csv.writer(fh); w.writerow(['roll', 'cells...'])
                for r in t['rows']:
                    w.writerow([r['lo'] if r['lo'] == r['hi'] else '%s-%s' % (r['lo'], r['hi'])] + (r.get('cells') or [r['text']]))
            iw.writerow([name, t['num'], t['title'], t['page'], t.get('die') or '', len(t['rows']), t['status'], t['profile'], t['score'], t.get('cells_sure', ''), ','.join(t.get('flags', []))])
    json.dump(out, open(os.path.join(base, slug, 'tables4.json'), 'w'), indent=1)
    # keyed entries (hexcrawl gazetteers: '0612' + description): keyed.json and keyed/<Book Name> Keyed Entries.csv, 2026-12-21
    keyed_byp = {}
    try:
        import keyed
        ke = keyed.run(base, slug, bname)
        if ke:
            cnt['keyed'] = len(ke)
            for e in ke: keyed_byp.setdefault(e['page'], []).append(e)
    except Exception as e: print('keyed failed', slug, e)
    # pages-marked.txt: the book text with a pointer line at the end of each page that holds a table (pages.txt itself is left alone)
    try:
        pt = open(os.path.join(base, slug, 'pages.txt'), errors='replace').read()
        byp = {}
        for t in sorted(out, key=lambda x: x['num']): byp.setdefault(t['page'], []).append(t)
        parts = re.split(r'(?m)^(=====PAGE (\d+)=====)$', pt); res = [parts[0]]
        pend = None
        for i in range(1, len(parts), 3):
            if pend is not None: res.append(pend)
            res.append(parts[i] + parts[i + 2])
            pend = ''.join('[TABLE %d: %s, page %d, see %s]\n' % (t['num'], t['title'][:60], t['page'], t['file']) for t in byp.get(int(parts[i + 1]), []))
            ke = keyed_byp.get(int(parts[i + 1]))
            if ke: pend += '[KEYED ENTRIES %s, page %d, see %s]\n' % (', '.join(e['key'] for e in ke), int(parts[i + 1]), ke[0]['file'])
        if pend: res.append(pend)
        open(os.path.join(base, slug, 'pages-marked.txt'), 'w').write(''.join(res))
    except Exception as e: print('marked failed', slug, e)
    return cnt


if __name__ == '__main__':
    base, root = sys.argv[1], sys.argv[2]
    lines = ['book\ttext\truled\ttrimmed\ttoc\tcheck\tnopdf']
    args = sys.argv[3:]
    if args == ['all']:
        # every book folder with tables2.json; PDF found by the harvester's own folder naming (books without a PDF keep text only)
        pdfs = {}
        for r, ds, fs in os.walk(root):
            ds[:] = [d for d in ds if os.path.join(r, d) != os.path.normpath(base)]
            for f in fs:
                if f.lower().endswith('.pdf'):
                    pdfs.setdefault(re.sub(r'\W+', '-', os.path.splitext(f)[0]).strip('-').lower()[:50], os.path.relpath(os.path.join(r, f), root))
        args = ['%s=%s' % (d, pdfs.get(d, '-')) for d in sorted(os.listdir(base)) if os.path.exists(os.path.join(base, d, 'tables2.json'))]
    if os.environ.get('ONLY'):
        keep = set(open(os.environ['ONLY']).read().split())
        args = [x for x in args if x.split('=', 1)[0] in keep]
    for a in args:
        slug, rel = a.split('=', 1)
        _LC.clear()  # page-line cache is per book; never let it grow across the whole run
        c = book(base, root, slug, rel)
        if c is None: print(slug, 'no tables2.json'); continue
        lines.append('\t'.join([slug] + [str(c[k]) for k in ('text', 'ruled', 'trimmed', 'toc', 'check', 'nopdf')]))
        print(lines[-1], flush=True)
    if not os.environ.get('ONLY'): open(os.path.join(base, '_tables4.tsv'), 'w').write('\n'.join(lines) + '\n')
    else: open(os.path.join(base, '_tables4_rerun.tsv'), 'w').write('\n'.join(lines) + '\n')
    if not os.environ.get('NOINDEX'):
        import tables3; tables3.index(base)  # every profile run refreshes the master index
