import os, re, pymupdf
out = []
for r, _, fs in os.walk("/extras"):
    if "/harvest" in r: continue
    for f in fs:
        if f.lower().endswith(".pdf") and re.search(r"card|deck", f, re.I):
            p = os.path.join(r, f)
            try:
                d = pymupdf.open(p); pg = d[0]
                txt = sum(len(x.get_text()) for x in list(d)[:3]); imgs = len(pg.get_images())
                out.append((len(d), round(pg.rect.width), round(pg.rect.height), txt, imgs, p[len("/extras/"):]))
            except Exception as e:
                pass
out.sort(key=lambda x: x[3])
print(len(out), "card/deck PDFs")
for o in out[:25]: print(o)
