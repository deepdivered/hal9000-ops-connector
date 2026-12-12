import json, cv2, numpy as np
G = {"c02":"Potion of Healing","c04":"Scroll of Prophecy","c08":"Merchant Thief","c09":"Pirate Captain","c13":"Saber-Tooth Tiger","c14":"Orc",
"c19":"Goblin Brute","c20":"Undead Raptor","c23":"Var'Zuul Grub","c24":"Radioactive Goo","c27":"Spectre","c28":"Galeb Duhr",
"c32":"Bone Spines","c35":"Prehensile Tail","c37":"Sacked","c38":"Respite","c43":"Your Driver","c44":"Gachageist","c46":"Bag of Books","c47":"Elven Bread"}
m = {c["id"]: c for c in json.load(open("/w/gold/cards.json"))}
out = [dict(m[k], confirmed=v, confirmed_by="claude guess, awaiting Ed") for k, v in G.items()]
json.dump(out, open("/w/gold/cards20.json", "w"), indent=1)
tiles = []
for c in out:
    img = cv2.imread(f"/w/gold/cards/{c['id']}_r0.png"); th = cv2.resize(img, (260, int(260 * img.shape[0] / img.shape[1])))
    th = cv2.copyMakeBorder(th, 0, max(0, 380 - th.shape[0]), 0, 0, cv2.BORDER_CONSTANT, value=(255, 255, 255))[:380]
    th = cv2.copyMakeBorder(th, 46, 0, 0, 0, cv2.BORDER_CONSTANT, value=(30, 30, 30))
    cv2.putText(th, c["id"] + " " + c["confirmed"], (6, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.62, (80, 255, 255), 2)
    tiles.append(cv2.copyMakeBorder(th, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=(255, 255, 255)))
cv2.imwrite("/t/check20.png", np.vstack([np.hstack(tiles[i:i+4]) for i in range(0, 20, 4)]))
print("ok", len(out))
