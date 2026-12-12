import os, random, json, re, pymupdf, cv2, numpy as np, pytesseract
random.seed(11)
D = ["05 Tiny D6 core, bestiaries and magic/Tiny dungeon/Deck - Treasure.pdf","05 Tiny D6 core, bestiaries and magic/Tiny dungeon/NPC Cards.pdf","05 Tiny D6 core, bestiaries and magic/Tiny dungeon/Deck - Bestiary.pdf",
"04 GM resources and random tables/Bestiary/Monster deck/Architects of the Deep  Monster Deck.pdf","04 GM resources and random tables/Bestiary/Monster deck/Dark Matter  Monster Cards.pdf",
"04 GM resources and random tables/Bestiary/Monster deck/Monster Cards  Set 2.pdf","06 Tiny D6 other settings and games/Tiny wasteland/Mutation Deck.pdf","06 Tiny D6 other settings and games/Tiny wasteland/Enclave Deck.pdf",
"10 How to run a campaign/Monster of the Week/deck of monsters.pdf","10 How to run a campaign/Dungeon World/Item Cards.pdf"]
meta, tiles = [], []
for di, rel in enumerate(D):
    d = pymupdf.open("/extras/" + rel); order = list(range(1, len(d) - 1)); random.shuffle(order); got = 0; seen = set()
    for pg in order:
        if got == 5: break
        pix = d[pg].get_pixmap(dpi=200); img = cv2.cvtColor(np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w, pix.n)[:, :, :3], cv2.COLOR_RGB2BGR)
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        t = " | ".join(x.strip() for x in pytesseract.image_to_string(g, config="--psm 6").splitlines() if x.strip())[:110]
        words = re.findall(r"[A-Za-z]{4,}", t)
        if len(words) < 2 or t[:40] in seen: continue
        seen.add(t[:40]); got += 1
        cid = f"c{len(meta)+1:02d}"
        for k, rot in enumerate([None, cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180, cv2.ROTATE_90_COUNTERCLOCKWISE]):
            cv2.imwrite(f"/w/gold/cards/{cid}_r{k*90}.png", img if rot is None else cv2.rotate(img, rot))
        meta.append({"id": cid, "deck": os.path.basename(rel), "pdf": rel, "page": pg + 1, "draft_tesseract": t, "confirmed": None})
        th = cv2.resize(img, (240, int(240 * img.shape[0] / img.shape[1])))
        th = cv2.copyMakeBorder(th, 0, max(0, 330 - th.shape[0]), 0, 0, cv2.BORDER_CONSTANT, value=(255, 255, 255))[:330]
        cv2.putText(th, cid, (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
        tiles.append(th)
json.dump(meta, open("/w/gold/cards.json", "w"), indent=1)
for s in range(2):
    part = tiles[s*25:(s+1)*25]; rows = [np.hstack(part[i:i+5]) for i in range(0, 25, 5)]
    cv2.imwrite(f"/tmp_out/cards_sheet_{s+1}.png", np.vstack(rows))
print(len(meta), "cards"); 
for m in meta: print(m["id"], m["deck"][:28], "p" + str(m["page"]), "::", m["draft_tesseract"][:70])
