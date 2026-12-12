"""tablefix: two repairs run on every book's tables after the profiles pick their rows.
 1. titles: a table whose title is a text fragment ("of Renown", "Subject believes...") takes the title of the nearest
    unmatched contents-page entry (lines like 'Dungeon Plagues ........ 48'); printed page numbers differ from PDF pages,
    so the offset is learned from entries that already match a table.
 2. continuations: a table with fewer rows than its die (d12 with 7 rows) is extended from the book text: the next roll
    numbers are looked for on the same page after its title, then on the next page (title repeated or not).
Only applied when the result is complete (reaches the die). Originals are kept: title_raw, flags 'title:toc', 'extended:+N'."""
import os, re

NUM = re.compile(r'^\s*(\d{1,3})(?:\s*[.)]\s*|\s+|$)(.*?)\s*$')


def norm(s): return re.sub(r'\W', '', re.sub(r'^\s*d\d+\s+', '', s.strip(), flags=re.I).lower())


def load_pages(path):
    pages, cur = {}, 0
    for l in open(path, errors='replace').read().split('\n'):
        m = re.match(r'^=====PAGE (\d+)=====$', l)
        if m: cur = int(m.group(1)); pages[cur] = []; continue
        if cur: pages[cur].append(l)
    return pages


def toc_entries(pages):
    res = []
    for pg in sorted(pages)[:12]:
        for l in pages[pg]:
            m = re.match(r'^(.*?)\s*\.{4,}\s*(\d+)\s*$', l)
            if m and m.group(1).strip(): res.append((m.group(1).strip(), int(m.group(2))))
    return res


def fragment(title):
    c = re.sub(r'^\s*d\d+\s+', '', title.strip(), flags=re.I)
    return (not c) or c[0].islower() or c[0] in '“"‘\'…' or c.endswith(('...', '…')) or len(c.split()) < 2 and len(c) < 5


def fix_titles(tables, toc):
    if not toc: return 0
    tn = [(t, norm(t['title'])) for t in tables]
    match = {}
    for i, (ti, pg) in enumerate(toc):
        k = norm(ti)[:18]
        for t, n in tn:
            if n and n[:18] == k and k: match[i] = t['page'] - pg; break
    if not match: return 0
    used = {id(t) for i, (ti, pg) in enumerate(toc) for t, n in tn if i in match and n[:18] == norm(ti)[:18]}
    changed = 0
    for i, (ti, pg) in enumerate(toc):
        if i in match: continue
        near = sorted(match, key=lambda j: abs(j - i))[0]; off = match[near]
        cands = [t for t in tables if id(t) not in used and fragment(t['title']) and abs(t['page'] - (pg + off)) <= 1]
        if len(cands) >= 1:
            t = cands[0]; used.add(id(t)); t.setdefault('title_raw', t['title'])
            die = re.match(r'^\s*(d\d+)\s', t['title'], re.I)
            raw = re.sub(r'^\s*d\d+\s+', '', t['title'], flags=re.I)
            t['title'] = (die.group(1) + '   ' if die else '') + ti + (' / ' + raw if re.match(r'(?i)table\s', raw) else '')
            t.setdefault('flags', []).append('title:toc'); changed += 1
    return changed


def _collect(lines, start, n, die, stop_at_blank=True):
    """read rows n, n+1, ... from lines[start:]; returns (rows, next_n, ended_at_page_end)"""
    rows, cur, i, blank = [], None, start, 0
    while i < len(lines):
        l = lines[i]
        m = NUM.match(l)
        if n <= die and m and int(m.group(1)) == n:
            if cur is not None: rows.append(cur)
            cur = dict(lo=n, hi=n, text=m.group(2)); n += 1; blank = 0
        elif not l.strip():
            blank += 1
            if blank >= 2 and cur is not None: break
        else:
            blank = 0
            if cur is None: pass
            else: cur['text'] = (cur['text'] + ' ' + l.strip()).strip()
        i += 1
    if cur is not None: rows.append(cur)
    return rows, n, i >= len(lines) or (blank < 2 and i >= len(lines))


def extend(pages, t):
    die = t.get('die'); rows = t['rows']
    try: die = int(str(die).lstrip('d'))
    except Exception: return 0
    if not rows or die < 4 or rows[0]['lo'] != 1: return 0
    if rows[-1]['hi'] >= die and rows[-1].get('text', '').strip(): return 0
    if not rows[-1].get('text', '').strip():
        n = rows[-1]['lo']; rows = rows[:-1]
        if not rows: return 0
    else: n = rows[-1]['hi'] + 1
    P = t['page']; k = norm(t['title'])[:18]
    lines = pages.get(P, [])
    ti = next((i for i, l in enumerate(lines) if k and norm(l)[:18] == k), 0)
    added = []
    j = next((i for i in range(ti, len(lines)) if (NUM.match(lines[i]) and int(NUM.match(lines[i]).group(1)) == n)), None)
    if j is not None:
        r, n2, end = _collect(lines, j, n, die); added += r; n = n2
    if n <= die and (j is None or end) and P + 1 in pages:
        nl = pages[P + 1]; j2 = next((i for i in range(min(18, len(nl))) if NUM.match(nl[i]) and int(NUM.match(nl[i]).group(1)) == n), None)
        if j2 is not None:
            r, n2, end = _collect(nl, j2, n, die); added += r; n = n2
    if not added or n != die + 1: return 0
    has_cells = 'cells' in rows[0]
    for r in added:
        r['text'] = re.sub(r'\s+', ' ', r['text']).strip()
        if has_cells: r['cells'] = [r['text']]
    t['rows'] = rows + added
    t['status'] = 'ok'; t.setdefault('flags', []).append('extended:+%d' % len(added))
    return len(added)


def run(base, slug, tables):
    p = os.path.join(base, slug, 'pages.txt')
    if not os.path.exists(p): return dict(titles=0, extended=0)
    pages = load_pages(p)
    nt = fix_titles(tables, toc_entries(pages))
    ne = sum(1 for t in tables if t.get('status') in ('partial', 'ok', 'ok-inferred', 'list') and extend(pages, t))
    return dict(titles=nt, extended=ne)
