"""Match card icon crops to the AllIcons font glyphs in a guidebook PDF.
Usage: icon_match.py <guidebook.pdf> <crops_dir> <out.json>
Output: groups of crops (by shape), each with the nearest guidebook glyph char and distance, plus the glyph chars seen."""
import sys,glob,json,collections,fitz,cv2,numpy as np
gb,crops,out=sys.argv[1:4]
def norm(g):
    g=cv2.resize(g,(24,24)); _,b=cv2.threshold(g,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU); m=(b>0).astype(float)
    return m if m.mean()>.5 else 1-m          # make background=1, ink=0 consistently by majority colour
doc=fitz.open(gb); glyphs=collections.defaultdict(list)
for pn,p in enumerate(doc):
    for b in p.get_text('dict')['blocks']:
        for l in b.get('lines',[]):
            for s in l['spans']:
                if s['font']=='AllIcons' and s['text'].strip():
                    r=fitz.Rect(s['bbox']); r=r+(-2,-2,2,2)
                    pix=p.get_pixmap(dpi=400,clip=r); im=np.frombuffer(pix.samples,np.uint8).reshape(pix.h,pix.w,pix.n)[:,:,:3]
                    for ch in s['text'].strip(): glyphs[ch].append(norm(cv2.cvtColor(im,cv2.COLOR_RGB2GRAY)))
fs=sorted(glob.glob(crops+'/*.png')); F=[norm(cv2.imread(f,0)) for f in fs]
reps=[];grp=[]
for k,t in enumerate(F):
    best=min(((np.abs(t-F[r]).mean(),j) for j,r in enumerate(reps)),default=(9,-1))
    if best[0]<.2: grp.append(best[1])
    else: reps.append(k); grp.append(len(reps)-1)
res=[]
for j,r in enumerate(reps):
    sc=sorted((min(float(np.abs(F[r]-g).mean()) for g in gl),ch) for ch,gl in glyphs.items())
    res.append(dict(group=j,size=grp.count(j),rep=fs[r].split('/')[-1],best=[(ch,round(d,3)) for d,ch in sc[:3]],files=[fs[k].split('/')[-1] for k in range(len(fs)) if grp[k]==j]))
res.sort(key=lambda x:-x['size'])
json.dump(dict(glyph_chars=sorted(glyphs),groups=res),open(out,'w'),indent=1)
print('glyph chars:',sorted((c,len(v)) for c,v in glyphs.items()))
for x in res[:14]: print(x['group'],x['size'],x['best'])
