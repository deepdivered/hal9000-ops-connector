"""Applies the Docling cache (<book>/docling4.json, made by docling_pass.py) inside tables4.book(). Never reads a PDF.
A cached read replaces a failing roll table only if it passes the validator AND these text guards (the validator alone only checks roll numbers):
 - not a table of contents (page-number endings), not mostly empty rows, not all the same text
 - where the old draft has the same roll row, the words must agree (mean word overlap >= 0.5 over >= 2 shared rows)
Applied: profile=docling, status=ok-inferred, flag check:docling (a person or Claude can still spot-check). Failed tries get flag review:claude."""
import os, re, json
OKS = {"ok", "ok-inferred"}
PAGEREF = re.compile(r"(\.{2,}|\s)\d{1,3}(\s*[-–]\s*\d{1,3})?\s*$")
W = lambda s: set(re.findall(r"[a-z0-9']{2,}", (s or "").lower()))
def guard(old_rows, rows):
    if not rows: return "no rows"
    if sum(1 for r in rows if PAGEREF.search(r["text"])) >= 0.6 * len(rows): return "looks like a contents list"
    if sum(1 for r in rows if not r["text"].strip()) > 0.2 * len(rows): return "too many empty rows"
    if len(rows) > 3 and len({r["text"] for r in rows}) == 1: return "all rows the same"
    if any(re.match(r"\s*\d{1,3}\s*[-\u2013]\s*\d{1,3}\b", r["text"]) for r in rows): return "row text starts with a roll range (label mis-read)"
    old = {r["lo"]: r["text"] for r in old_rows or []}; sims = []
    for r in rows:
        o = old.get(r["lo"])
        if o and len(o) >= 15:
            a, b = W(o), W(r["text"])
            if a and b: sims.append(len(a & b) / max(1, min(len(a), len(b))))
    if len(sims) >= 2 and sum(sims) / len(sims) < 0.5: return "words disagree with the first draft (%.2f)" % (sum(sims) / len(sims))
    return None
def apply(base, slug, out):
    cp = os.path.join(base, slug, "docling4.json")
    if not os.path.exists(cp): return dict(applied=0, review=0, rejected=0)
    cache = {(c["page"], c["title"]): c for c in json.load(open(cp))}; n = dict(applied=0, review=0, rejected=0)
    for t in out:
        c = cache.get((t["page"], t["title"]))
        if not c or t.get("status") in OKS or t.get("status") == "toc": continue
        why = None if c.get("ok") else "validator"
        if not why: why = guard(t.get("rows"), c.get("rows"))
        fl = t.setdefault("flags", [])
        if why:
            fl.append("review:claude"); t["docling_why"] = why; n["review"] += 1; n["rejected"] += (why != "validator")
            if c.get("image"): t["review_image"] = c["image"]
            continue
        t["rows_before_docling"] = t.get("rows"); t["status_before_docling"] = t.get("status")
        t["rows"] = c["rows"]; t["profile"] = "docling"; t["status"] = "ok-inferred"; fl.append("check:docling"); n["applied"] += 1
    return n
