"""Monster-entry reader (local only, extraction only - nothing is generated or filled in).
Two layouts are read:
 A) labeled statblocks: a name line followed within a few lines by labels (AC, HD, Alignment, ...).
 B) Tiny D6 layout: a name line, then 'HP 8 (High)' / 'HPS: 25 (Epic)', then description, then a 'Traits' bullet list.
Every record keeps its book, game system (guessed from the file path or set in systems.json), page, fields exactly as
printed, description text, and raw entry text. Layout A entries with fewer than 3 fields are 'weak'."""
import re, os, json

LABELS = ["armor class", "armour class", "ac", "hit dice", "hd", "hit points", "hp", "health", "no. appearing",
    "no appearing", "number appearing", "no. encountered", "number encountered", "alignment", "move", "movement",
    "speed", "treasure type", "treasure", "size", "type", "attacks", "attack", "damage", "dmg", "level",
    "challenge rating", "challenge", "cr", "frequency", "climate/terrain", "climate", "terrain", "organization",
    "habitat", "environment", "intelligence", "int", "saves", "save", "saving throw", "morale", "xp", "threat",
    "instinct", "special qualities", "special attacks", "special abilities", "abilities", "traits", "tags", "lair",
    "% in lair", "diet", "senses", "languages", "skills", "defense", "defence", "offense", "offence", "reach",
    "initiative"]
LABEL_RE = re.compile(r"(?i)(?<![\w/])(" + "|".join(sorted(map(re.escape, LABELS), key=len, reverse=True)) +
                      r")(?![\w])\s*(?::|(?=\s*[\d–\-(+]))")
HP_RE = re.compile(r"^HPS?\s*[:.]?\s*(\d+)\s*(?:\(([A-Za-z ]+)\))?\s*$", re.I)
TRAITS_RE = re.compile(r"^traits\s*:?\s*$", re.I)

SYSTEM_GUESS = [("pathfinder", "Pathfinder"), ("battlezoo", "Pathfinder 2e"), ("monster manual", "D&D (edition per book)"),
    ("basic fantasy", "Basic Fantasy RPG"), ("bestiarium", "Tiny D6 / Advanced Tiny Dungeon"),
    ("micronomicon", "Tiny D6 / Advanced Tiny Dungeon"), ("tiny dungeon", "Tiny D6 / Tiny Dungeon"),
    ("tiny d6", "Tiny D6"), ("tiny", "Tiny D6"), ("hackmaster", "HackMaster 4e"), ("13th age", "13th Age"),
    ("wfrp", "Warhammer Fantasy Roleplay"), ("mutant year zero", "Mutant: Year Zero"),
    ("basic roleplaying", "Basic Roleplaying"), ("iron kingdoms", "Iron Kingdoms"), ("monsternomicon", "Iron Kingdoms"),
    ("warcraft", "Warcraft RPG (d20)"), ("legendary bestiary", "5e"), ("into the unknown", "Into the Unknown")]

def guess_system(path, overrides):
    n = path.lower().replace("\\", "/")
    for k, v in overrides.items():
        if k.lower() in n: return v, "configured"
    for k, v in SYSTEM_GUESS:
        if k in n: return v, "guessed from file path"
    return "unknown", "not identified"

def is_name(s):
    if not (2 <= len(s) <= 60) or s[-1] in ".,;:" or ":" in s: return False
    if len(s.split()) > 7 or not s[0].isupper(): return False
    if sum(c.isdigit() for c in s) > 2 or LABEL_RE.match(s): return False
    return sum(c.isalpha() for c in s) / len(s) > 0.7

def _lines(pages):
    return [(pn, ln.strip()) for pn, t in enumerate(pages, 1) for ln in t.splitlines() if ln.strip()]

def parse_labeled(lines, book, system, note):
    starts, i = [], 0
    while i < len(lines):
        if is_name(lines[i][1]):
            win = lines[i + 1:i + 9]
            labs = {m.group(1).lower() for _, l in win for m in LABEL_RE.finditer(l)}
            if len(labs) >= 3:
                starts.append(i)
                last = max(j for j, (_, l) in enumerate(win) if LABEL_RE.search(l))
                i += last + 2
                continue
        i += 1
    out = []
    for k, s in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else len(lines)
        block = lines[s:end]; body = block[1:]
        stat_idx = [j for j, (_, l) in enumerate(body[:14]) if LABEL_RE.search(l)]
        stat_end = (max(stat_idx) + 1) if stat_idx else 0
        stat_text = " | ".join(l for _, l in body[:stat_end])
        ms = list(LABEL_RE.finditer(stat_text))
        fields = {}
        for a, m in enumerate(ms):
            val = stat_text[m.end(): ms[a + 1].start() if a + 1 < len(ms) else len(stat_text)].strip(" |,;")
            key = m.group(1).lower()
            if key not in fields and val: fields[key] = val[:300]
        out.append(dict(name=block[0][1], book=book, system=system, system_source=note, page=block[0][0], layout="labeled",
                        fields=fields, description=" ".join(l for _, l in body[stat_end:])[:4000],
                        raw="\n".join(l for _, l in block)[:6000], weak=len(fields) < 3))
    return out

def parse_tiny(lines, book, system, note):
    starts = [i for i in range(1, len(lines)) if HP_RE.match(lines[i][1]) and is_name(lines[i - 1][1])]
    out = []
    for k, i in enumerate(starts):
        end = (starts[k + 1] - 1) if k + 1 < len(starts) else len(lines)
        block = lines[i - 1:end]
        m = HP_RE.match(lines[i][1])
        fields = {"hp": m.group(1)}
        if m.group(2): fields["threat"] = m.group(2).strip()
        body = block[2:]
        t = next((j for j, (_, l) in enumerate(body) if TRAITS_RE.match(l)), None)
        desc = body[:t] if t is not None else body
        traits = []
        if t is not None:
            for _, l in body[t + 1:]:
                if l.startswith("•"): traits.append(l.lstrip("• \t"))
                elif traits: traits[-1] += " " + l
        if traits: fields["traits"] = " || ".join(traits)[:2000]
        out.append(dict(name=block[0][1], book=book, system=system, system_source=note, page=block[0][0], layout="tiny",
                        fields=fields, description=" ".join(l for _, l in desc)[:4000],
                        raw="\n".join(l for _, l in block)[:6000], weak=not traits))
    return out

def parse(pages, book, system, note=""):
    lines = _lines(pages)
    ents = parse_labeled(lines, book, system, note) + parse_tiny(lines, book, system, note)
    seen, out = {}, []
    for e in ents:   # same name + same stats twice (e.g. card front and back) -> keep the longer one
        key = (e["name"].lower(), e["fields"].get("hp") or e["fields"].get("hit dice") or e["fields"].get("hd"))
        if key in seen:
            if len(e["raw"]) > len(out[seen[key]]["raw"]): out[seen[key]] = e
            continue
        seen[key] = len(out); out.append(e)
    return out

def report(entries, book, system):
    freq = {}
    for e in entries:
        for k in e["fields"]: freq[k] = freq.get(k, 0) + 1
    weak = sum(1 for e in entries if e["weak"])
    top = ", ".join("%s %d" % kv for kv in sorted(freq.items(), key=lambda x: -x[1])[:15])
    sample = ", ".join(e["name"] for e in entries[:8])
    return "# Monsters: %s\nSystem: %s\nEntries: %d (weak: %d)\nTop fields: %s\nFirst entries: %s\n" % (
        book, system, len(entries), weak, top, sample)


SETTING_GUESS = [("midgard", "Midgard"), ("dark sun", "Dark Sun"), ("hyborian", "Hyborian Age (Conan)"), ("conan", "Hyborian Age (Conan)"),
    ("cthulhu", "Cthulhu Mythos"), ("lovecraft", "Cthulhu Mythos"), ("cthuloid", "Cthulhu Mythos"), ("mythos", "Cthulhu Mythos"),
    ("middle-earth", "Middle-earth"), ("iron kingdoms", "Iron Kingdoms"), ("monsternomicon", "Iron Kingdoms"),
    ("warcraft", "Warcraft"), ("eclipse phase", "Eclipse Phase"), ("deadlands", "Deadlands"), ("colonial gothic", "Colonial Gothic"),
    ("lingusia", "Lingusia"), ("forgotten realms", "Forgotten Realms"), ("greyhawk", "Greyhawk"), ("dragonlance", "Dragonlance"),
    ("ravenloft", "Ravenloft"), ("wild west", "Wild West"), ("alien", "Alien"), ("scifi", "Sci-fi"), ("sci-fi", "Sci-fi")]

def guess_setting(path, overrides):
    """Setting only when the file or folder name says it (or settings.json sets it). Otherwise 'not stated'."""
    n = path.lower().replace("\\", "/")
    for k, v in overrides.items():
        if k.lower() in n: return v, "configured"
    for k, v in SETTING_GUESS:
        if k in n: return v, "from file path"
    return "not stated", "not identified"
