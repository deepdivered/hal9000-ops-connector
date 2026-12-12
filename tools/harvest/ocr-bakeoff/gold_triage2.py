import json, re, difflib
from rapidocr_onnxruntime import RapidOCR
ocr = RapidOCR(); m = json.load(open("/w/gold/cards.json"))
norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
left = []
for c in m:
    if c["confirmed"]: continue
    res, _ = ocr(f"/w/gold/cards/{c['id']}_r0.png")
    lines = [r[1] for r in sorted(res or [], key=lambda r: r[0][0][1]) if sum(ch.isalpha() for ch in r[1]) >= 3]
    tess = norm(c["draft_tesseract"]); hit = None
    for L in lines[:4]:
        n = norm(L)
        if len(n) >= 3 and (n in tess or difflib.SequenceMatcher(None, n, tess[:len(n) + 6]).ratio() > 0.8 or any(difflib.SequenceMatcher(None, n, norm(seg)).ratio() > 0.8 for seg in c["draft_tesseract"].split(" | "))):
            hit = L; break
    c["rapidocr_lines"] = lines[:4]
    if hit: c["confirmed"] = hit; c["confirmed_by"] = "auto (tesseract and rapidocr agree)"
    else: left.append(c)
json.dump(m, open("/w/gold/cards.json", "w"), indent=1)
open("/t/unsure.txt", "w").write("\n".join(f"{c['id']}  {c['deck']}\n   tesseract: {c['draft_tesseract'][:70]}\n   rapidocr:  {' | '.join(c['rapidocr_lines'])[:70]}" for c in left) + "\n")
open("/t/auto_accepted.txt", "w").write("\n".join(f"{c['id']}  {c['confirmed']}   ({c['confirmed_by']})" for c in m if c["confirmed"]) + "\n")
print(sum(1 for c in m if c["confirmed"]), "accepted;", len(left), "left:", " ".join(c["id"] for c in left))
