#!/usr/bin/env python3
"""Table finder v2 (local only, no AI). Works on the pages.txt the harvester already saved, so no book is re-read.
harvest.py only finds tables with a printed 'Table 3-1: Name' heading. This finds the two other common layouts:
  list   - numbered entries under a plain title:  '1. text', '2) text', '01-05 text' (may run over several pages)
  paired - the numbers and the entries printed as two separate columns (a run of bare numbers next to N lines)
Status: ok (last number matches the printed die), ok-inferred (last number is a normal die size), list (any other
length; still rollable as d<rows>), partial (stops short of the printed die), paired (always needs a look: column order is a guess). Nothing is invented.
Usage: python tables2.py <harvest folder> [book-slug ...]   -> <book>/tables2.json, <book>/catalog2.md, _tables2.tsv"""
import sys, os, re, json

PAGE = re.compile(r'^=====PAGE (\d+)=====\s*$')
ITEM = re.compile(r'^\s*(\d{1,4})(?:\s*[-–]\s*(\d{1,4}|00))?\s*[.):]?[ \t]+(\S.*)$')
BARE = re.compile(r'^\s*(\d{1,3})(?:\s*[-–]\s*(\d{1,3}|00))?\s*[.):]?\s*$')
DIE = re.compile(r'\b(\d?)[dD](\d{1,4})\b')
NOISE = re.compile(r'^\s*(roll\b.*|order\s*#?\d+.*|.*\(order #\d+\)\s*|page \d+|[ivxlc]{1,6})\s*$', re.I)
DICE = {4, 6, 8, 10, 12, 20, 30, 36, 50, 66, 100, 1000}
NUMD = re.compile(r'^\s*\d+\s*[-–.)]')
# duplicate books Ed agreed to drop (screen copy when a print copy exists; the CC copy of the Dungeon Dozen); named explicitly they still run
SKIP_DUP = {'urban-dressing-screen', 'wilderness-dressing-screen', 'dungeon-dozen-cc'}
SPILLFIX = False  # last-row spillover trimming switched off 2026-12-04: no text-only rule found that removes spilled paragraphs without cutting real rows
TOC = re.compile(r'\.{4,}')
BAREP = re.compile(r'^\s*\d{1,3}\s*[.)]\s*$')
HEAD = re.compile(r'^\s*\d?[dD]\d{1,4}\b')
# a bullet glyph in front of a roll number (Motif engines and others print ' 1: text' with a Wingdings arrow): drop the bullet
# so the row reads as '1: text'. Only real bullets (private-use font glyphs, bullet dots), never dashes or '*' (minus signs, notes). 2026-12-21
BULLET = re.compile(r'^(\s*)[\ue000-\uf8ff\u2022\u2219\u25cf]\s*(?=\d)')


def rng(lo, hi):
    lo = int(lo)
    if hi is None: return lo, lo
    hi = 100 if hi == '00' else int(hi)
    return lo, hi


def title_for(lines, i, want=1):
    """nearest earlier line that looks like a heading; also a die size printed nearby"""
    titles, die, seen = [], None, 0
    j = i - 1
    while j >= 0 and seen < 5:
        t = lines[j][1].strip(); j -= 1
        if not t or PAGE.match(t): continue
        if NUMD.match(t) and seen: break
        seen += 1
        d = DIE.search(t)
        if d and die is None and seen <= 2 and d.group(1) in ('', '1') and 2 <= int(d.group(2)) <= 1000: die = int(d.group(2))
        if len(titles) < want and not NOISE.match(t) and not BARE.match(t) and not NUMD.match(t) and len(t) <= 90 and any(c.isalpha() for c in t):
            titles.append(t)
    return ' / '.join(titles[::-1]), die


def close(cur, tables):
    if not cur: return
    end = cur['rows'][-1]['hi']
    ranged = any(r['hi'] > r['lo'] for r in cur['rows'])
    if len(cur['rows']) >= 4 or (ranged and len(cur['rows']) >= 2 and end in DICE):
        if cur['die'] and end == cur['die']: cur['status'] = 'ok'
        elif cur['die'] and end < cur['die']: cur['status'] = 'partial'
        elif end in DICE and cur['rows'][0]['lo'] == 1: cur['status'] = 'ok-inferred'; cur['die'] = end
        else: cur['status'] = 'list'
        for r in cur['rows']: r['text'] = re.sub(r'\s+', ' ', r['text']).strip()
        if sum(1 for r in cur['rows'] if not r['text']) > 0.2 * len(cur['rows']): cur['status'] = 'partial'
        if not cur['missing']: cur.pop('missing')
        cur.pop('bare')
        for k in ('expect', 'gap', 'blank', 'lastpg'): cur.pop(k)
        tables.append(cur)


def nxt_text(lines, i):
    """the next non-empty line is text, not another bare number (that would be a number column)"""
    for pg, t in lines[i + 1:i + 6]:
        t = t.strip()
        if t and not PAGE.match(t): return not BARE.match(t)
    return False


def bare_ahead(lines, i, want):
    """the next number of the sequence shows up alone on a line shortly after"""
    for pg, t in lines[i + 1:i + 12]:
        b = BARE.match(t.strip()) if t.strip() else None
        if b and rng(b.group(1), b.group(2))[0] == want: return True
    return False


def spill(cur, last, t, pg):
    """the table's final row must not swallow the text that follows the table: stop when the row is already far longer than
    the table's other rows (length cap only; page-break and sentence-end rules cut real text, tested 2026-12-04)"""
    if not SPILLFIX: return False
    end = last['hi']
    if not last['text'] or not (end == cur['die'] or (cur['die'] is None and end in DICE)): return False
    lens = [len(r['text']) for r in cur['rows'][:-1]]
    return len(last['text']) > (max(120, 2.5 * max(lens)) if lens else 300)


def find_lists(lines):
    tables, cur = [], None
    for i, (pg, raw) in enumerate(lines):
        t = raw.rstrip()
        if PAGE.match(t) or NOISE.match(t):
            continue
        if not t.strip():
            if cur: cur['blank'] = True
            continue
        m = ITEM.match(t)
        if m and not TOC.search(t):
            lo, hi = rng(m.group(1), m.group(2))
            skip = lo - cur['expect'] if cur else -1
            if cur and hi >= lo and (skip == 0 or (0 < skip <= 2 and len(cur['rows']) >= 5 and not cur['bare'])):
                cur['missing'] += list(range(cur['expect'], lo))
                cur['rows'].append(dict(lo=lo, hi=hi, text=m.group(3))); cur['expect'] = hi + 1; cur['lastpg'] = pg
                cur['gap'] = 0; cur['blank'] = False
                continue
            if lo in (1, 2) and hi >= lo and hi - lo < 50:
                close(cur, tables)
                title, die = title_for(lines, i)
                cur = dict(kind='list', title=title, page=pg, die=die, rows=[dict(lo=lo, hi=hi, text=m.group(3))],
                           expect=hi + 1, gap=0, blank=False, bare=False, missing=[], lastpg=pg)
                continue
        b = BARE.match(t)
        if b and not m:
            lo, hi = rng(b.group(1), b.group(2))
            if cur and lo == cur['expect'] and hi >= lo and (cur['bare'] or BAREP.match(t)):
                cur['rows'].append(dict(lo=lo, hi=hi, text='')); cur['expect'] = hi + 1; cur['lastpg'] = pg
                cur['gap'] = 0; cur['blank'] = False
                continue
            if lo == 1 and hi - lo < 50 and nxt_text(lines, i) and bare_ahead(lines, i, hi + 1):
                close(cur, tables)
                title, die = title_for(lines, i)
                cur = dict(kind='list', title=title, page=pg, die=die, rows=[dict(lo=lo, hi=hi, text='')],
                           expect=hi + 1, gap=0, blank=False, bare=True, missing=[], lastpg=pg)
                continue
        if cur and HEAD.match(t) and len(cur['rows']) >= 4:
            close(cur, tables); cur = None
            continue
        if cur:
            last = cur['rows'][-1]
            if (not last['text'] or (not cur['blank'] and cur['gap'] < 4)) and len(last['text']) < 600 and not BARE.match(t) and not spill(cur, last, t, pg):
                last['text'] += ' ' + t.strip(); cur['gap'] += 1
            else:
                cur['gap'] += 1; cur['blank'] = True
                if cur['gap'] > 12:
                    close(cur, tables); cur = None
    close(cur, tables)
    return tables


def find_paired(lines):
    tables, i, n = [], 0, len(lines)
    body = [(pg, t.strip()) for pg, t in lines]
    while i < n:
        m = BARE.match(body[i][1]) if body[i][1] else None
        if not m or rng(m.group(1), m.group(2))[0] != 1:
            i += 1; continue
        run, expect, j = [], 1, i
        while j < n:
            t = body[j][1]
            if not t or PAGE.match(t): j += 1; continue
            b = BARE.match(t)
            if not b: break
            lo, hi = rng(b.group(1), b.group(2))
            if lo != expect or hi < lo: break
            run.append((lo, hi)); expect = hi + 1; j += 1
        if len(run) < 4:
            i += 1; continue
        k = len(run)

        def take(idx, step):
            got = []
            while 0 <= idx < n and len(got) < k:
                t = body[idx][1]
                if t and not PAGE.match(t) and not NOISE.match(t):
                    if BARE.match(t): break
                    got.append((idx, t))
                idx += step
            return got
        before = take(i - 1, -1)[::-1]; after = take(j, 1)
        ents = before if len(before) == k else (after if len(after) == k else None)
        if ents:
            title, die = title_for(lines, ents[0][0], 2) if ents is before else title_for(lines, i, 2)
            end = run[-1][1]
            tables.append(dict(kind='paired', title=title, page=lines[i][0], die=die or (end if end in DICE else None),
                               rows=[dict(lo=a, hi=b, text=e[1]) for (a, b), e in zip(run, ents)],
                               status='paired', side='before' if ents is before else 'after'))
        i = j
    return tables


def book(folder):
    p = os.path.join(folder, 'pages.txt')
    if not os.path.exists(p): return None
    lines, pg = [], 0
    for raw in open(p, errors='replace'):
        m = PAGE.match(raw.strip())
        if m: pg = int(m.group(1))
        lines.append((pg, BULLET.sub(r'\1', raw.rstrip('\n').replace('\u00a0', ' ').replace('\u2010', '-'))))
    tabs = find_lists(lines) + find_paired(lines)
    tabs.sort(key=lambda t: t['page'])
    json.dump(tabs, open(os.path.join(folder, 'tables2.json'), 'w'), indent=1)
    cat = ['# Catalog v2: %s' % os.path.basename(folder), '', '| title | page | kind | die | rows | status |', '|---|---|---|---|---|---|']
    for t in tabs:
        cat.append('| %s | %d | %s | %s | %d | %s |' % (t['title'][:60].replace('|', '/'), t['page'], t['kind'], t['die'] or '', len(t['rows']), t['status']))
    open(os.path.join(folder, 'catalog2.md'), 'w').write('\n'.join(cat) + '\n')
    c = {}
    for t in tabs: c[t['status']] = c.get(t['status'], 0) + 1
    return c, sum(len(t['rows']) for t in tabs)


if __name__ == '__main__':
    base = sys.argv[1]
    slugs = sys.argv[2:] or sorted(d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d)) and d not in SKIP_DUP)
    tot, out, nb = {}, ['book\tok\tok-inferred\tlist\tpaired\tpartial\trows'], 0
    for s in slugs:
        r = book(os.path.join(base, s))
        if r is None: continue
        c, rows = r; nb += 1
        for k, v in c.items(): tot[k] = tot.get(k, 0) + v
        out.append('%s\t%d\t%d\t%d\t%d\t%d\t%d' % (s, c.get('ok', 0), c.get('ok-inferred', 0), c.get('list', 0), c.get('paired', 0), c.get('partial', 0), rows))
    open(os.path.join(base, '_tables2.tsv'), 'w').write('\n'.join(out) + '\n')
    print('tables2: %d books, tables by status %s, books with none: %d' % (nb, tot, sum(1 for l in out[1:] if l.split('\t')[1:6] == ['0'] * 5)))
