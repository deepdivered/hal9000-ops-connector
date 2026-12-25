#!/usr/bin/env python3
"""Keyed-entry reader (local only, no AI). Pulls numbered gazetteer entries out of pages.txt: hexcrawl books print each hex
as its own key line ('0612') followed by a short description. These are not roll tables, but a lookup list (by key) and an
idea bank (roll on the whole list). Added 2026-12-21.
A book counts as keyed only when it clearly is one: at least MIN_KEYS bare key lines that look like hex coordinates
(XXYY, both parts 1-60), mostly unique, with real text after them. Bestiaries with 4-digit XP or page numbers fail the test.
Output per book: keyed.json and keyed/<Book Name> Keyed Entries.csv (key, name, page, text, links). Nothing is invented:
name is the entry's own lead-in (CAPITALS, 'Name:' or 'Name (Type)'), else empty; links are other keys the text mentions.
Usage: python keyed.py <harvest folder> <slug> [slug ...]   (tables4.py also calls run() for every book it reads)"""
import sys, os, re, json, csv

PAGE = re.compile(r'^=====PAGE (\d+)=====\s*$')
KEY = re.compile(r'^\s*(\d{2})(\d{2})\s*$')
NOISE = re.compile(r'^\s*(return to (the )?map|back to (the )?map|page \d+|\d{1,3})\s*$', re.I)
MIN_KEYS = 30


def hexlike(a, b):
    return 0 <= int(a) <= 60 and 0 <= int(b) <= 60


def name_of(text):
    m = re.match(r"^((?:[A-Z][A-Z'’\-]+\s+)*[A-Z][A-Z'’\-]{2,})\b", text)  # DASTREICH VALE ...
    if m and len(m.group(1)) >= 4: return m.group(1).title()
    m = re.match(r'^([^.:;]{3,50}):\s', text)  # The Pool of Heal and Harm: ...
    if m: return m.group(1).strip()
    m = re.match(r'^([^.:;()]{3,50}\([^()]{2,30}\))', text)  # Palace of 1000 Terraces (Island Castle) ...
    if m: return m.group(1).strip()
    return ''


def read(path):
    ents, cur, pg = [], None, 0
    for raw in open(path, errors='replace'):
        line = raw.rstrip('\n').replace('\u00a0', ' ')
        m = PAGE.match(line.strip())
        if m: pg = int(m.group(1)); continue
        k = KEY.match(line)
        if k and hexlike(k.group(1), k.group(2)):
            if cur: ents.append(cur)
            cur = dict(key=k.group(1) + k.group(2), page=pg, text=[]); continue
        if cur is None or NOISE.match(line) or not line.strip(): continue
        cur['text'].append(line.strip())
    if cur: ents.append(cur)
    for e in ents: e['text'] = re.sub(r'\s+', ' ', ' '.join(e['text'])).strip()
    return ents


def run(base, slug, bname=None, write=True):
    p = os.path.join(base, slug, 'pages.txt')
    if not os.path.exists(p): return None
    ents = [e for e in read(p) if len(e['text']) >= 20]
    # map pages read by OCR: text that is mostly other 4-digit hex numbers is a map, not an entry
    ents = [e for e in ents if len(re.findall(r'\b\d{4}\b', e['text'])) < max(4, 0.2 * len(e['text'].split()))]
    if len(ents) < MIN_KEYS: return None
    if sum(1 for e in ents if e['key'][:2] == e['key'][2:]) > 0.5 * len(ents): return None  # '2020' = page 20 printed twice, not a hex
    keys = [e['key'] for e in ents]
    if len(set(keys)) < 0.7 * len(keys): return None  # an index or a repeated map legend, not a gazetteer
    best = {}
    for e in ents:  # a key printed twice (map index plus entry): keep the longer text
        if e['key'] not in best or len(e['text']) > len(best[e['key']]['text']): best[e['key']] = e
    ents = sorted(best.values(), key=lambda e: (e['page'], e['key']))
    ks = set(best)
    for e in ents:
        e['name'] = name_of(e['text'])
        e['links'] = sorted({x for x in re.findall(r'\b(\d{4})\b', e['text']) if x in ks and x != e['key']})
    if not write: return ents
    bname = bname or slug
    json.dump(ents, open(os.path.join(base, slug, 'keyed.json'), 'w'), indent=1)
    kd = os.path.join(base, slug, 'keyed'); os.makedirs(kd, exist_ok=True)
    fn = '%s Keyed Entries.csv' % bname
    with open(os.path.join(kd, fn), 'w', newline='') as fh:
        w = csv.writer(fh); w.writerow(['key', 'name', 'page', 'text', 'links'])
        for e in ents: w.writerow([e['key'], e['name'], e['page'], e['text'], ' '.join(e['links'])])
    for e in ents: e['file'] = 'keyed/' + fn
    return ents


if __name__ == '__main__':
    base = sys.argv[1]
    for s in sys.argv[2:]:
        r = run(base, s, write=os.environ.get('DRY') != '1')
        print(s, 'not keyed' if r is None else '%d entries, %d named, %d with links' % (len(r), sum(1 for e in r if e['name']), sum(1 for e in r if e['links'])))
