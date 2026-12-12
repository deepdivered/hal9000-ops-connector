#!/usr/bin/env python3
"""Book harvester (local only, no AI). PDF -> pages.txt/pages.json (OCR where needed), tables.json, catalog.md,
and with --monsters: creatures.json + monsters_report.md.
Usage: python harvest.py [--monsters] book.pdf [more.pdf ...]   (env HARVEST_OUT = output folder)
A table is 'ok' only if its rows run 1..die with no gaps (d100 '00' = 100)."""
import sys, re, json, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

TITLE = re.compile(r'^\s*Table\s+([A-Za-z0-9]+(?:[-.][A-Za-z0-9]+)*)\s*[:.–-]\s*(\S.{2,})$', re.I)
TITLE2 = re.compile(r'^\s*\((\w+)\)\s+(\w+)\s*[-–]\s*(\S.+)$')
ROW = re.compile(r'^\s*(\d{1,3})(?:\s*[-–]\s*(\d{1,3}|00))?(?:\s+(\S.*))?$')
DIE = re.compile(r'\b[dD](\d{1,3})\b')
NOISE = re.compile(r'Order #\d+|^\s*\d+\s*\||\|\s*\d+\s*$|^=====PAGE')

def pages_for(pdf, out):
    try:
        from pages import get_pages
        return get_pages(pdf, out)
    except ImportError:
        from pypdf import PdfReader
        pages = [p.extract_text() or '' for p in PdfReader(pdf).pages]
        with open(os.path.join(out, 'pages.txt'), 'w') as f:
            for i, t in enumerate(pages, 1): f.write('\n=====PAGE %d=====\n%s\n' % (i, t))
        return pages

def harvest(pdf, base, monsters=False):
    stem = os.path.splitext(os.path.basename(pdf))[0]
    slug = re.sub(r'\W+', '-', stem).strip('-').lower()[:50]
    out = os.path.join(base, slug); os.makedirs(out, exist_ok=True)
    print(slug)
    pages = pages_for(pdf, out)
    tables, by_id, cur = [], {}, None
    for pn, text in enumerate(pages, 1):
        for line in text.splitlines():
            m = TITLE.match(line); m2 = None if m else TITLE2.match(line)
            if (m or m2) and '...' not in line:
                tid, title = (m.group(1), m.group(2).strip()) if m else (m2.group(1) + ' ' + m2.group(2), m2.group(3).strip())
                if title.lower().endswith('continued') and tid in by_id:
                    cur = by_id[tid]; cur['since'] = 0
                else:
                    cur = dict(id=tid, title=title, page=pn, die=None, rows=[], expect=1, closed=False, since=0)
                    tables.append(cur); by_id[tid] = cur
                continue
            if cur is None or cur['closed'] or not line.strip():
                continue
            cur['since'] += 1
            if cur['die'] is None and not cur['rows'] and cur['since'] <= 4:
                d = DIE.search(line)
                if d and 2 <= int(d.group(1)) <= 100: cur['die'] = int(d.group(1))
            mr = ROW.match(line)
            if mr:
                s = int(mr.group(1)); e = mr.group(2)
                e = (100 if e == '00' else int(e)) if e else s
                if s == cur['expect'] and e >= s and (cur['die'] is None or e <= cur['die']):
                    cur['rows'].append(dict(lo=s, hi=e, text=(mr.group(3) or '').strip()))
                    cur['expect'] = e + 1
                    if cur['die'] and e >= cur['die']: cur['closed'] = True
                    continue
            if cur['rows'] and not NOISE.search(line) and len(cur['rows'][-1]['text']) < 500:
                cur['rows'][-1]['text'] += ' ' + line.strip()
            elif not cur['rows'] and cur['since'] > 30:
                cur['closed'] = True
    stats = dict(ok=0, partial=0, unknown=0, norows=0)
    cat = ['# Catalog: %s' % slug, '', '| id | title | page | die | rows | status |', '|---|---|---|---|---|---|']
    for t in tables:
        n = len(t['rows']); end = t['rows'][-1]['hi'] if n else 0
        t['status'] = 'no-rows' if not n else ('ok' if t['die'] and end == t['die'] else ('partial' if t['die'] else 'unknown-die'))
        stats[{'ok': 'ok', 'partial': 'partial', 'unknown-die': 'unknown', 'no-rows': 'norows'}[t['status']]] += 1
        for k in ('closed', 'expect', 'since'): t.pop(k)
        cat.append('| %s | %s | %d | %s | %d | %s |' % (t['id'], t['title'][:60], t['page'], t['die'] or '', n, t['status']))
    json.dump(tables, open(os.path.join(out, 'tables.json'), 'w'), indent=1)
    open(os.path.join(out, 'catalog.md'), 'w').write('\n'.join(cat) + '\n')
    print('  %d pages, %d tables -> ok %d, partial %d, unknown-die %d, no-rows %d' % (
        len(pages), len(tables), stats['ok'], stats['partial'], stats['unknown'], stats['norows']))
    if monsters:
        import monsters as M
        ov = {}
        sp = os.path.join(base, 'systems.json')
        if os.path.exists(sp): ov = json.load(open(sp))
        system, note = M.guess_system(pdf, ov)
        ents = M.parse(pages, stem, system, note)
        sp2 = os.path.join(base, 'settings.json')
        sov = json.load(open(sp2)) if os.path.exists(sp2) else {}
        setting, snote = M.guess_setting(pdf, sov)
        for e in ents: e['setting'] = setting; e['setting_source'] = snote
        json.dump(ents, open(os.path.join(out, 'creatures.json'), 'w'), indent=1)
        try:
            import monster_images as MI
            print('  ' + MI.run(pdf, out, ents))
        except Exception as ex:
            print('  images: failed (%s)' % ex)
        rep = M.report(ents, stem, system)
        open(os.path.join(out, 'monsters_report.md'), 'w').write(rep)
        print('  monsters: %d entries (weak %d), system: %s (%s)' % (len(ents), sum(e['weak'] for e in ents), system, note))

if __name__ == '__main__':
    base = os.environ.get('HARVEST_OUT', os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'extras', 'harvest'))
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    for p in args: harvest(p, os.path.normpath(base), '--monsters' in sys.argv)
