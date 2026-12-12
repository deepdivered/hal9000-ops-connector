#!/usr/bin/env python3
"""Check that an extracted random-roll table is complete.
Usage: python validate_roll_table.py table.json DIE      (DIE = d4 | d6 | d8 | d10 | d12 | d20 | d66 | d100 | 2d6)
table.json: {"header": [...], "rows": [[roll, text, ...], ...]} or just a list of rows. First column = roll label.
Exit code 0 = pass, 1 = fail. Prints JSON {ok, die, rows, covered, expected, problems[]}.
"""
import json, re, sys

DOMAINS = {
    "d4": list(range(1, 5)),
    "d6": list(range(1, 7)),
    "d8": list(range(1, 9)),
    "d10": list(range(1, 11)),
    "d12": list(range(1, 13)),
    "d20": list(range(1, 21)),
    "d100": list(range(1, 101)),
    "d66": [t * 10 + u for t in range(1, 7) for u in range(1, 7)],
    "2d6": list(range(2, 13)),
}
DASHES = "–—−‐‑"
SUSPECT = re.compile(r"[OoIl|SBZ]")  # letters often misread for digits in a roll column


def _num(tok, die):
    tok = tok.strip()
    if not re.fullmatch(r"\d{1,3}", tok):
        return None
    n = int(tok)
    if die == "d100" and tok == "00":
        return 100
    if die == "d10" and tok in ("0", "00"):
        return 10
    return n


def parse_label(label, die):
    """Return (values, problems) for one roll label such as '4', '01-05', '11-13', '00'."""
    s = str(label).strip()
    for d in DASHES:
        s = s.replace(d, "-")
    s = re.sub(r"\s*-\s*", "-", s)
    dom = DOMAINS[die]
    probs = []
    if SUSPECT.search(s) and not re.fullmatch(r"[\d\-]+", s):
        probs.append(f"label {label!r} has letters that look like misread digits")
        return [], probs
    if "-" in s:
        a, _, b = s.partition("-")
        lo, hi = _num(a, die), _num(b, die)
        if lo is None or hi is None:
            return [], [f"label {label!r} is not a number range"]
        if lo > hi:
            return [], [f"label {label!r} has start after end"]
        vals = [v for v in dom if lo <= v <= hi]
        for e in (lo, hi):
            if e not in dom:
                probs.append(f"range end {e} in {label!r} is not a possible {die} result")
        return vals, probs
    n = _num(s, die)
    if n is None:
        return [], [f"label {label!r} is not a number"]
    if n not in dom:
        return [], [f"label {label!r} is not a possible {die} result"]
    return [n], probs


def merge_continuations(rows):
    """Merge wrapped lines into the previous row: first cell empty, or clearly text rather than a roll."""
    out, merged = [], 0
    for r in rows:
        r = list(r)
        first = str(r[0]).strip() if r else ""
        is_text = first != "" and len(first) > 3 and not re.fullmatch(r"[\d\sOoIl|SBZ" + DASHES + r"-]+", first)
        if out and (not r or first == "" or is_text):
            extra = ([first] if first else []) + [str(c).strip() for c in r[1:] if str(c).strip()]
            if extra:
                prev = out[-1]
                if len(prev) < 2:
                    prev.append("")
                prev[1] = (str(prev[1]) + " " + " ".join(extra)).strip()
            merged += 1
        else:
            out.append(r)
    return out, merged


def validate(table, die):
    die = die.lower()
    if die not in DOMAINS:
        raise ValueError(f"unknown die {die!r}; use one of {sorted(DOMAINS)}")
    header = None
    rows = table.get("rows") if isinstance(table, dict) else table
    if isinstance(table, dict):
        header = table.get("header")
    merged = 0
    if rows:
        rows, merged = merge_continuations(rows)
    problems = []
    dom = DOMAINS[die]
    if not rows:
        return {"ok": False, "die": die, "rows": 0, "covered": 0, "expected": len(dom), "problems": ["table has no rows"]}
    # equal column count
    widths = [len(r) for r in rows]
    want = len(header) if header else max(set(widths), key=widths.count)
    for i, w in enumerate(widths, 1):
        if w != want:
            problems.append(f"row {i} has {w} columns, expected {want}")
    seen = {}
    starts = []
    singles = True
    for i, r in enumerate(rows, 1):
        if not r:
            problems.append(f"row {i} is empty")
            continue
        vals, p = parse_label(r[0], die)
        problems += [f"row {i}: {x}" for x in p]
        if len(vals) != 1 or "-" in re.sub("|".join(DASHES), "-", str(r[0])):
            singles = False
        if vals:
            starts.append((i, vals[0]))
        for v in vals:
            seen.setdefault(v, []).append(i)
    # rising first column
    for (i1, a), (i2, b) in zip(starts, starts[1:]):
        if b <= a:
            problems.append(f"roll column not rising: row {i1} starts at {a}, row {i2} starts at {b}")
    overl = {v: rs for v, rs in seen.items() if len(rs) > 1}
    for v, rs in sorted(overl.items()):
        problems.append(f"roll {v} appears in rows {rs} (duplicate or overlap)")
    gaps = [v for v in dom if v not in seen]
    if gaps:
        problems.append(f"missing results: {gaps}")
    if singles and len(rows) != len(dom):
        problems.append(f"{die} with single results needs {len(dom)} rows, found {len(rows)}")
    return {"ok": not problems, "die": die, "rows": len(rows), "covered": len(seen), "expected": len(dom), "merged": merged, "problems": problems}


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(2)
    with open(sys.argv[1], encoding="utf-8") as fh:
        res = validate(json.load(fh), sys.argv[2])
    print(json.dumps(res, indent=2))
    sys.exit(0 if res["ok"] else 1)
