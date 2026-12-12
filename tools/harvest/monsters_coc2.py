"""Corrected readers (extraction only, nothing filled in).
parse_brp2: Basic Roleplaying bestiary. Entry = name line, description lines (each ends with a space), 'Characteristics:', 'Attributes:',
  'Char. / Roll / Average', then values one per line: MOV n, STR roll avg, HP n, CON roll avg, MP n, ... DB x; 'Armor:', 'Weapons:' with
  Attack/Skill/Damage triples, 'Skills:', 'Habitat:'.
parse_deck: Keeper Deck cards, one card per page: 'char. / roll / average' table, 'Avg. ...' lines, Move, then the NAME in capitals, then
  Combat / Attacks per round / Fighting / Dodge / Skills / Armor / Spells / Sanity Loss."""
import re

TWO = ('STR', 'CON', 'SIZ', 'DEX', 'INT', 'POW', 'APP', 'EDU', 'CHA')
ONE = ('MOV', 'HP', 'MP', 'DB')


def _raw(pages):
    return [(pn, ln) for pn, t in enumerate(pages, 1) for ln in t.splitlines() if ln.strip()]


def parse_brp2(pages, book, system, note):
    L = _raw(pages)
    cs = [i for i, (_, l) in enumerate(L) if l.strip().lower() in ('characteristics:', 'characteristics')]
    names = []
    for c in cs:
        j = c - 1
        while j > 0 and L[j][1].endswith(' '): j -= 1          # description lines end with a space
        while j > 0 and (len(L[j][1].strip()) > 45 or re.search(r'[.:,;]$', L[j][1].strip()) or not L[j][1].strip()[:1].isupper() or re.match(r'^\d+\s*:', L[j][1].strip())): j -= 1
        names.append(j)
    out = []
    for k, c in enumerate(cs):
        end = names[k + 1] if k + 1 < len(cs) else len(L)
        blk = [l.strip() for _, l in L[c + 1:end]]
        f, j = {}, 0
        while j < len(blk):
            t = blk[j]
            if t in TWO and j + 2 < len(blk): f[t] = blk[j + 1] + ' | ' + blk[j + 2]; j += 3; continue
            if t in ONE and j + 1 < len(blk): f[t] = blk[j + 1]; j += 2; continue
            if re.match(r'^armou?r\s*:', t, re.I): f['armor'] = t.split(':', 1)[1].strip(); j += 1; continue
            if t.lower().startswith('weapons'):
                j += 1
                while j < len(blk) and blk[j] in ('Attack', 'Skill', 'Damage'): j += 1
                ws = []
                while j + 2 < len(blk) and re.match(r'^[\d\-]+%', blk[j + 1]) and not re.match(r'^(Skills?|Habitat|Note)', blk[j], re.I):
                    ws.append(' '.join(blk[j:j + 3])); j += 3
                f['weapons'] = '; '.join(ws); continue
            m = re.match(r'^(Skills|Habitat|Note)s?\s*:\s*(.*)$', t, re.I)
            if m:
                key = m.group(1).lower(); f[key] = m.group(2).strip(); j += 1
                while j < len(blk) and not re.match(r'^(Skills|Habitat|Note)s?\s*:', blk[j], re.I) and len(f[key]) < 1500:
                    f[key] += ' ' + blk[j]; j += 1
                continue
            j += 1
        nm = L[names[k]][1].strip()
        desc = ' '.join(l.strip() for _, l in L[names[k] + 1:c])
        out.append(dict(name=nm, book=book, system=system, system_source=note, page=L[names[k]][0], layout='brp-table',
                        fields=f, description=desc[:4000],
                        raw='\n'.join(l for _, l in L[names[k]:end])[:6000], weak=not ({'STR', 'HP'} <= set(f))))
    return out


LAB = re.compile(r'^(Attacks per round|Armou?r|Spells|Sanity Loss|Skills|Fighting|Dodge|Brawl|Bite[^:]{0,20}|Claw[^:]{0,20})(?!\w)\s*:?\s*(.*)$', re.I)
AVG = re.compile(r'(Avg\.? [A-Za-z ]+?(?: \(DB\))?|Move)\s*:\s*(.*?)(?=\s+Avg\.|\s+Move\s*:|$)', re.I)
STATL = re.compile(r'^(%s)\W*\s+(.*?)(?=\s+Avg\.|\s+Move\s*:|$)' % '|'.join(TWO))


def parse_deck(pages, book, system, note):
    out = []
    for pn, t in enumerate(pages, 1):
        lines = [x.strip() for x in t.splitlines() if x.strip()]
        a = next((i for i, l in enumerate(lines) if re.match(r'^char\.?\s*(roll|average)', l, re.I)), None)
        if a is None:
            s1 = next((i for i, l in enumerate(lines) if re.match(r'^STR\b', l)), None)
            if s1 is None: continue
            a = s1 - 1
        name = ''
        for l in reversed(lines[max(0, a - 3):a + 1]):
            c = re.sub(r"^[^A-Za-z]+|[^A-Za-z]+$", '', l)
            lt = [ch for ch in c if ch.isalpha()]
            if len(lt) >= 4 and sum(ch.isupper() for ch in lt) / len(lt) >= 0.6 and len(c) < 45 and not re.match(r'^char', c, re.I):
                name = c.title(); break
        if not name: continue
        f, cur = {}, None
        for l in lines[a + 1:]:
            l = re.sub(r'^[^\w]+\s*', '', l)
            m = STATL.match(l)
            if m and m.group(2).strip(): f[m.group(1)] = m.group(2).strip(); cur = None
            for k, v in AVG.findall(l): f[k.lower().replace('avg ', 'avg. ')] = v.strip(' .')
            if m or AVG.search(l): continue
            lm = LAB.match(l)
            if lm: cur = lm.group(1).lower(); f[cur] = lm.group(2).strip()
            elif cur and len(f[cur]) < 300 and not f[cur].endswith('.') and not l.isupper() and l.lower() != 'combat':
                f[cur] = (f[cur] + ' ' + l).strip()
            else: cur = None
        out.append(dict(name=name, book=book, system=system, system_source=note, page=pn, layout='coc-deck-card', fields=f,
                        description='', raw='\n'.join(lines)[:6000], weak='avg. hit points' not in f))
    return out
