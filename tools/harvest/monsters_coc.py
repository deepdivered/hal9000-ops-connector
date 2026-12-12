"""Call of Cthulhu 7e / Basic Roleplaying creature entries (local only, extraction only; nothing is generated or filled in).
A) Malleus layout: name line, then a 'char. / roll / average' table (STR..POW), then 'Average Hit Points: ..', Move, Attacks per
   Round, Fighting, Dodge, Skills, Armor, Spells, Sanity Loss.
B) Basic Roleplaying bestiary layout: name, description, 'Characteristics', attribute table, Armor, Weapons, Skills, Habitat
   (an entry ends at its Habitat line)."""
import re

STATS = ('STR', 'CON', 'SIZ', 'DEX', 'INT', 'POW', 'APP', 'EDU')
STAT_RE = re.compile(r'^(%s)\b' % '|'.join(STATS))
LAB = re.compile(r'^(Average Hit Points|Average Damage Bonus(?: \(DB\))?|Average Build|Average Magic Points|Move|Attacks per Round|'
                 r'Armou?r|Spells|Sanity Loss|Skills|Habitat|Fighting|Dodge|Brawl)(?!\w)\s*:?\s*(.*)$', re.I)


def _lines(pages):
    return [(pn, ln.strip()) for pn, t in enumerate(pages, 1) for ln in t.splitlines() if ln.strip()]


def parse_malleus(lines, book, system, note):
    anchors = [i for i, (_, l) in enumerate(lines) if re.match(r'^char\.?$', l, re.I)
               and any(re.match(r'^roll$', x[1], re.I) for x in lines[i + 1:i + 3]) and i > 0]
    out = []
    for k, a in enumerate(anchors):
        end = (anchors[k + 1] - 1) if k + 1 < len(anchors) else len(lines)
        block = lines[a:end]
        fields, cur = {}, None
        j = 0
        while j < len(block):
            l = block[j][1]
            if STAT_RE.match(l) and j + 2 < len(block):
                fields[l.split()[0]] = ' | '.join(x[1] for x in block[j + 1:j + 3]); j += 3; cur = None; continue
            m = LAB.match(l)
            if m:
                cur = m.group(1).lower(); fields[cur] = m.group(2).strip()
                if cur == 'sanity loss': cur = None
            elif cur and len(fields[cur]) < 300 and not fields[cur].endswith('.') and not l.isupper():
                fields[cur] = (fields[cur] + ' ' + l).strip()
            else:
                cur = None
            j += 1
        name = lines[a - 1][1]
        out.append(dict(name=name, book=book, system=system, system_source=note, page=lines[a][0], layout='coc-malleus',
                        fields=fields, description='', raw='\n'.join(l for _, l in block)[:6000],
                        weak='average hit points' not in fields))
    return out


def parse_brp(lines, book, system, note):
    ends = [i for i, (_, l) in enumerate(lines) if re.match(r'^Habitat\s*:', l, re.I)]
    out, start = [], 0
    for e in ends:
        chunk = lines[start:e + 1]; start = e + 1
        ci = next((j for j, (_, l) in enumerate(chunk) if l.lower().rstrip(' :') == 'characteristics'), None)
        if ci is None or ci < 1: continue
        txt = ' | '.join(l for _, l in chunk[ci:])
        def seg(a, b):
            m = re.search(a + r'\s*:?\s*(.*?)(?=\s\|\s(?:' + b + r')\s*:|$)', txt)
            return m.group(1).strip(' |') if m else ''
        fields = {k: v for k, v in dict(attributes=seg('Attributes', 'Armou?r'), armor=seg('Armou?r', 'Weapons'),
                  weapons=seg('Weapons', 'Skills|Habitat'), skills=seg('Skills', 'Habitat'), habitat=seg('Habitat', 'zzz')).items() if v}
        out.append(dict(name=chunk[0][1], book=book, system=system, system_source=note, page=chunk[0][0], layout='brp',
                        fields=fields, description=' '.join(l for _, l in chunk[1:ci])[:4000],
                        raw='\n'.join(l for _, l in chunk)[:6000], weak='attributes' not in fields))
    return out


def parse(pages, book, system, note=''):
    lines = _lines(pages)
    return parse_malleus(lines, book, system, note) + parse_brp(lines, book, system, note)
