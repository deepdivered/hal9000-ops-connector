import os, re, pymupdf
for r, _, fs in os.walk("/extras"):
    if "/harvest" in r: continue
    for f in fs:
        if f.lower().endswith(".pdf") and re.search(r"card|deck", f, re.I):
            p = os.path.join(r, f)
            try:
                d = pymupdf.open(p); w, h = d[0].rect.width, d[0].rect.height
                if w < 420 and len(d) >= 8: print(len(d), round(w), round(h), p[len("/extras/"):][-95:])
            except Exception: pass
