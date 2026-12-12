"""Label inline icon groups using each card's own centre badge (card type known from the reader).
Usage: icon_center.py <pdf> <hq.json> <outdir with backs.json + crops/>
Writes <outdir>/icon_labels.json: per inline-icon group -> best card type + distances, and saves centre badges to <outdir>/center/."""
import sys,os,json,glob,collections,fitz,cv2,numpy as np
pdf,hqf,out=sys.argv[1:4]
backs=json.load(open(out+'/backs.json')); hq=json.load(open(hqf)); doc=fitz.open(pdf)
os.makedirs(out+'/center',exist_ok=True)
def norm(g):
    g=cv2.resize(g,(24,24)); _,b=cv2.threshold(g,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU); m=(b>0).astype(float)
    return m if m.mean()>.5 else 1-m
boxes={(c['page'],c['slot']):c['box'] for c in hq['cards']}; cen=collections.defaultdict(list); pagecache={}
for b in backs:
    if not b['card_type']: continue
    pg=b['page']
    if pg not in pagecache:
        pix=doc[pg-1].get_pixmap(dpi=400); pagecache={pg:np.frombuffer(pix.samples,np.uint8).reshape(pix.h,pix.w,pix.n)[:,:,:3].copy()}
    x,y,w,h=boxes[(pg,b['slot'])]; card=pagecache[pg][y:y+h,x:x+w]; H,W=card.shape[:2]
    reg=cv2.cvtColor(card[int(H*.25):int(H*.75),int(W*.3):int(W*.7)],cv2.COLOR_RGB2GRAY); win=cv2.medianBlur(reg,5)
    cs=cv2.HoughCircles(win,cv2.HOUGH_GRADIENT,dp=1,minDist=50,param1=100,param2=25,minRadius=int(.06*W),maxRadius=int(.16*W))
    if cs is None: continue
    cx,cy,r=max(cs[0],key=lambda c:c[2]); a,bb,cc,d=int(cx-r),int(cy-r),int(cx+r),int(cy+r)
    if a<0 or bb<0 or cc>win.shape[1] or d>win.shape[0]: continue
    patch=cv2.resize(win[bb:d,a:cc],(40,40)); cen[b['card_type']].append(norm(patch))
    if len(cen[b['card_type']])<=2: cv2.imwrite(f"{out}/center/{b['card_type']}_p{pg}s{b['slot']}.png",patch)
fs=sorted(glob.glob(out+'/crops/*.png')); F=[norm(cv2.imread(f,0)) for f in fs]; reps=[];grp=[]
for k,t in enumerate(F):
    best=min(((np.abs(t-F[r]).mean(),j) for j,r in enumerate(reps)),default=(9,-1))
    if best[0]<.2: grp.append(best[1])
    else: reps.append(k); grp.append(len(reps)-1)
res=[]
for j,r in enumerate(reps):
    sc=sorted((min(float(np.abs(F[r]-g).mean()) for g in gl[:12]),t) for t,gl in cen.items())
    res.append(dict(group=j,size=grp.count(j),rep=fs[r].split('/')[-1],best=[(t,round(d,3)) for d,t in sc[:3]],files=[fs[k].split('/')[-1] for k in range(len(fs)) if grp[k]==j]))
res.sort(key=lambda x:-x['size']); json.dump(dict(types={t:len(v) for t,v in cen.items()},groups=res),open(out+'/icon_labels.json','w'),indent=1)
print('centre badges per type:',{t:len(v) for t,v in cen.items()})
for x in res[:14]: print(x['group'],x['size'],x['best'])
