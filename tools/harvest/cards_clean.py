#!/usr/bin/env python3
"""Card cleanup pass over cards2 (v2) output. Read-only on inputs; writes v2/clean/*.json + _clean_report.md.
Pairs fronts (odd pages) with backs (even pages, mirrored), collapses duplicate cue readings per edge,
fixes U/V OCR swaps using a lexicon, reports counts and missing slots."""
import json, glob, os, re, sys, collections, difflib, itertools
SRC = sys.argv[1]; OUT = os.path.join(SRC, 'clean'); os.makedirs(OUT, exist_ok=True)
HARV = os.environ.get('HARV') or os.path.dirname(os.path.dirname(SRC))
TYPES = re.compile(r'(AGENT|ENGINE|ANCHOR|CONFLICT|ASPECT|LANDMARK|ATTRIBUTE|NAMESAKE|ORIGIN|ADVENT|REGION|CATALYST|FALLOUT|PROPERTIES|LOCATION|FACTION|BACKSTORY|FLOURISH|EVENT|OBJECT|MODIFIER|AGENDA|DOMAIN|TRAIT|BACKGROUND|SYMBOL)')
decks = {os.path.basename(f)[:-14]: json.load(open(f)) for f in sorted(glob.glob(SRC + '/*_hq-cards.json'))}
W = lambda s: re.findall(r"[A-Z][A-Z'\-]*", s.upper())
lex = collections.Counter()
for f in glob.glob(HARV + '/*/tables2.json')[:80]:
    try: lex.update(W(open(f, errors='ignore').read()))
    except Exception: pass
def fixuv(w):
    idx = [i for i, ch in enumerate(w) if ch in 'UV']
    if not idx or len(idx) > 4: return w
    best, bs = w, lex[w]
    for combo in itertools.product('UV', repeat=len(idx)):
        v = list(w)
        for i, ch in zip(idx, combo): v[i] = ch
        v = ''.join(v)
        if lex[v] > bs * 5 and lex[v] >= 3: best, bs = v, lex[v]
    return best
def fixtext(t): return ' '.join(fixuv(w) for w in t.split())
def key(t): return ''.join(sorted(re.sub(r'[^A-Z]', '', t.upper())))
def collapse(cues):
    good = [q for q in cues if q['conf'] >= 85] or cues
    best = max(good, key=lambda q: (len(q['text'].split()), q['status'] == 'ok', q['conf']))
    alts = []
    for q in cues:
        if q is best: continue
        a, b = key(q['text']), key(best['text'])
        dup = a == b or (a and a in b) or difflib.SequenceMatcher(None, a, b).ratio() > .8
        if not dup and q['conf'] >= 85 and len(q['text']) > 2: alts.append(q['text'])
    return best, alts
rep = ['# Card cleanup report\n', '| deck | pages | fronts | expected | backs | paired | no-type | missing slots | low cues | short |', '|---|---|---|---|---|---|---|---|---|---|']
for name, d in decks.items():
    cards = d['cards']; pages = d['summary']['pages']
    boxes = [c['box'] for c in cards]
    Wp = min(b[0] for b in boxes) + max(b[2] for b in boxes); cw = max(b[2] - b[0] for b in boxes)
    cxs = [(b[0] + b[2]) / 2 for b in boxes]; mid = (min(cxs) + max(cxs)) / 2
    fronts = [c for c in cards if c['page'] % 2 == 1]; backs = collections.defaultdict(list)
    for c in cards:
        if c['page'] % 2 == 0: backs[c['page']].append(c)
    modal = collections.Counter(len(set(q['edge'] for q in c['cues'])) for c in fronts).most_common(1)[0][0]; short = 0
    expected = pages // 2 * 6; out = []; paired = notype = revn = 0
    have = collections.defaultdict(set)
    for c in fronts: have[c['page']].add(c['slot'])
    missing = [f"p{p}:{sorted(set(range(1, 7)) - have.get(p, set()))}" for p in range(1, pages, 2) if len(have.get(p, ())) < 6]
    for c in sorted(fronts, key=lambda c: (c['page'], c['slot'])):
        bx = c['box']; cx = (bx[0] + bx[2]) / 2; cy = (bx[1] + bx[3]) / 2
        bk = None; bd = 1e9
        for b in backs.get(c['page'] + 1, []):
            bxx = b['box']; bcx = (bxx[0] + bxx[2]) / 2; bcy = (bxx[1] + bxx[3]) / 2
            if (bcx < mid) == (cx < mid): continue
            if abs(bcy - cy) < bd: bd, bk = abs(bcy - cy), b
        if bk is not None and bd > .5 * cw: bk = None
        btype = None
        if bk:
            paired += 1
            m = collections.Counter(mm.group(1) for q in bk['cues'] for mm in [TYPES.search(q['text'].upper().replace('EUENT', 'EVENT'))] if mm)
            btype = m.most_common(1)[0][0] if m else None
        if not btype: notype += 1
        by = collections.defaultdict(list)
        for q in c['cues']: by[q['edge']].append(q)
        edges = {}; flags = []
        for e, qs in by.items():
            best, alts = collapse(qs)
            t = fixtext(best['text'])
            edges[e] = {'text': t, 'raw': best['text'] if t != best['text'] else None, 'conf': best['conf'], 'status': best['status']}
            if alts: edges[e]['alts'] = [fixtext(a) for a in alts]
            if best['status'] == 'review' or best['conf'] < 85: flags.append(e + ':low'); revn += 1
        bedges = {}
        if bk:
            bby = collections.defaultdict(list)
            for q in bk['cues']: bby[q['edge']].append(q)
            for e, qs in bby.items():
                best, alts = collapse(qs); t = fixtext(best['text']); tu = t.upper()
                if TYPES.search(tu.replace('EUENT', 'EVENT')) and len(t.split()) <= 3 and e != 'center': continue   # the type label
                if 'DECK' in tu and 'WORLD' in tu or 'STORY ENGINE' in tu or 'LORE MASTER' in tu: continue          # deck name / logo
                if len(re.sub(r'[^A-Za-z]', '', t)) < 3: continue
                bedges[e] = {'text': t, 'conf': best['conf'], 'status': best['status']}
        out.append({'page': c['page'], 'slot': c['slot'], 'back_type': btype, 'back': (bk['page'], bk['slot']) if bk else None, 'edges': edges, 'back_edges': bedges, 'flags': flags})
    known = collections.defaultdict(collections.Counter)
    for o in out:
        if o['back_type']: known[o['slot']][o['back_type']] += 1
    for o in out:
        if not o['back_type']:
            k = known.get(o['slot'])
            if k and sum(k.values()) >= 5:
                ty, n = k.most_common(1)[0]
                if n / sum(k.values()) >= 0.8: o['back_type'] = ty; o['flags'].append('type:inferred'); notype -= 1
    for o in out:
        if not o['back_type']: o['back_type'] = 'SAME-BACK'; o['flags'].append('type:same-back'); notype -= 1
    if out and not any(o['back_type'] for o in out):  # a deck whose backs carry no readable type at all: one type, named from the deck
        dt = re.sub(r'[^A-Z]+', ' ', name.split('_')[-1].upper()).strip()
        for o in out: o['back_type'] = dt; o['flags'].append('type:deck'); notype -= 1
    tm = collections.defaultdict(collections.Counter)
    for o in out: tm[o['back_type']][len([e for e in o['edges'] if e != 'center'])] += 1
    for o in out:
        k = tm[o['back_type']].most_common(1)[0][0]
        if len([e for e in o['edges'] if e != 'center']) < k and 'edges<%d' % k not in o['flags']: o['flags'].append('edges<%d' % k); short += 1
    json.dump({'deck': name, 'pdf': d['summary']['pdf'], 'fronts': len(out), 'expected': expected, 'cards': out}, open(f'{OUT}/{name}_clean.json', 'w'), indent=1)
    rep.append(f"| {name} | {pages} | {len(out)} | {expected} | {sum(len(v) for v in backs.values())} | {paired} | {notype} | {' '.join(missing) or '-'} | {revn} | {short} |")
open(OUT + '/_clean_report.md', 'w').write('\n'.join(rep) + '\n')
print('\n'.join(rep))
