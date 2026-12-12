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
            out.append(dict(text=''.join(s['text'] for s in l['spans']).strip(), bbox=l['bbox'],
                            size=round(max(s['size'] for s in sp), 1),
                            bold=any('bold' in s['font'].lower() or s['flags'] & 16 for s in sp)))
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
            ref = body[0]; x0 = ref['bbox'][0]; prev = ref; kept = [rest]; reason = 'end-of-text'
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
    cnt = dict(text=0, ruled=0, trimmed=0, toc=0, check=0, nopdf=0 if doc else len(tabs))
    out = []
    for t in tabs:
        t = dict(t); flags = []; t['profile'] = 'text'
        die = t.get('die'); cands = {'text': t['rows']}
        if doc and t['kind'] == 'list':
            r = ruled(doc, t)
            if r: cands['ruled'] = r
        sc = {k: score(v, die) for k, v in cands.items()}
        best = max(sc, key=lambda k: (sc[k], k == 'text'))
        if best != 'text':
            t['rows'] = cands[best]; t['profile'] = best
        if 'ruled' in cands and abs(len(cands['ruled']) - len(cands['text'])) > 0:
            flags.append('check:ruled-vs-text-rows')
        if doc and t['profile'] == 'text':
            new, why = layout_last_row(doc, t)
            if new:
                t['rows'] = t['rows'][:-1] + [dict(t['rows'][-1], text=new)]
                t['profile'] = 'text+layout'; t['cut'] = why; cnt['trimmed'] += 1
                sc['text+layout'] = score(t['rows'], die)
        if sum(1 for r in t['rows'] if PAGEREF.search(r['text'])) >= 0.6 * len(t['rows']):
            t['status'] = 'toc'; cnt['toc'] += 1
        t['scores'] = sc; t['score'] = sc.get(t['profile'], sc['text'])
        if flags: t['flags'] = flags; cnt['check'] += 1
        cnt['ruled' if t['profile'] == 'ruled' else 'text'] += 1
        out.append(t)
    json.dump(out, open(os.path.join(base, slug, 'tables4.json'), 'w'), indent=1)
    cat = ['# Catalog v4: %s' % slug, '', '| title | page | die | rows | status | profile | score | flags |', '|---|---|---|---|---|---|---|---|']
    for t in out:
        cat.append('| %s | %d | %s | %d | %s | %s | %s | %s |' % (t['title'][:50].replace('|', '/'), t['page'], t.get('die') or '', len(t['rows']),
                   t['status'], t['profile'], t['score'], ','.join(t.get('flags', []))))
    open(os.path.join(base, slug, 'catalog4.md'), 'w').write('\n'.join(cat) + '\n')
    return cnt


if __name__ == '__main__':
    base, root = sys.argv[1], sys.argv[2]
    lines = ['book\ttext\truled\ttrimmed\ttoc\tcheck\tnopdf']
    for a in sys.argv[3:]:
        slug, rel = a.split('=', 1)
        c = book(base, root, slug, rel)
        if c is None: print(slug, 'no tables2.json'); continue
        lines.append('\t'.join([slug] + [str(c[k]) for k in ('text', 'ruled', 'trimmed', 'toc', 'check', 'nopdf')]))
        print(lines[-1])
    open(os.path.join(base, '_tables4.tsv'), 'w').write('\n'.join(lines) + '\n')
