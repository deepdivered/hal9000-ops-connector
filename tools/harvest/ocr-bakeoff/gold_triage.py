import json, re, cv2, numpy as np
m = json.load(open("/w/gold/cards.json")); unsure = []
def clean(seg):
    seg = seg.strip(); w = seg.split()
    return 2 <= len(seg) <= 40 and w and all(re.fullmatch(r"[A-Za-z][A-Za-z'\-]*|#?\d+|\(\w+\)|\(\d+\)", x) for x in w) and sum(c.isalpha() for c in seg) >= 4
for c in m:
    first = c["draft_tesseract"].split(" | ")[0]
    if clean(first) and not re.match(r"(HPS|Harm|TINY WASTELANDS)\b", first):
        c["confirmed"] = first; c["confirmed_by"] = "auto (clean draft)"
    else:
        c["confirmed"] = None; c["confirmed_by"] = None; unsure.append(c)
json.dump(m, open("/w/gold/cards.json", "w"), indent=1)
tiles = []
for c in unsure:
    img = cv2.imread(f"/w/gold/cards/{c['id']}_r0.png"); th = cv2.resize(img, (300, int(300 * img.shape[0] / img.shape[1])))
    th = cv2.copyMakeBorder(th, 0, max(0, 420 - th.shape[0]), 0, 0, cv2.BORDER_CONSTANT, value=(255, 255, 255))[:420]
    cv2.putText(th, c["id"], (6, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 255), 2); tiles.append(th)
while len(tiles) % 3: tiles.append(np.full_like(tiles[0], 255))
cv2.imwrite("/t/unsure_sheet.png", np.vstack([np.hstack(tiles[i:i+3]) for i in range(0, len(tiles), 3)]))
open("/t/unsure.txt", "w").write("\n".join(f"{c['id']}  {c['deck']}:  {c['draft_tesseract'][:90]}" for c in unsure) + "\n")
open("/t/auto_accepted.txt", "w").write("\n".join(f"{c['id']}  {c['confirmed']}" for c in m if c["confirmed"]) + "\n")
print(len(m) - len(unsure), "auto-accepted,", len(unsure), "unsure:", " ".join(c["id"] for c in unsure))
