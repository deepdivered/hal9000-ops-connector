"""Back-card reader v2 (Lore Master style decks). Cue = faint type label above the text + text lines read in the cue's own upright frame
+ round icon badges left/right of a line (found by circle detection; crops saved to <out>/crops for grouping/matching) + link marks '/' or '+'.
Usage: cards_back.py <pdf> <hq.json> <outdir> [pages comma list, default all even pages]   env WORKERS (default 6)
(needs cards2.py in the same folder)"""
import sys,os,json,re,cv2,numpy as np,fitz
from multiprocessing import Pool
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__))); import cards2 as c2
pdf,hqf,out=sys.argv[1:4]
doc0=fitz.open(pdf); N=len(doc0)
pages=[int(p) for p in sys.argv[4].split(',')] if len(sys.argv)>4 else list(range(2,N+1,2))
LABELS={'TRAIT','MODIFIER','BACKGROUND','CATALYST','PROPERTIES','AGENDA'}
TYPES={'FACTION','EVENT','LOCATION','OBJECT','FIGURE','CREATURE','MATERIAL','DEITY','EMBLEM','DOMAIN','SYMBOL'}
TAIL=re.compile(r'[\sO0Il|/+\\]{1,8}$')
os.makedirs(out+'/crops',exist_ok=True); hq=json.load(open(hqf))
lab=lambda t: re.sub(r'[^A-Z]','',t.upper())

def circles(g,x0,x1,y0,y1,lh):
    x0,y0=int(max(x0,0)),int(max(y0,0)); x1,y1=int(min(x1,g.shape[1])),int(min(y1,g.shape[0]))
    if x1-x0<12 or y1-y0<12: return []
    win=cv2.medianBlur(g[y0:y1,x0:x1],5)
    cs=cv2.HoughCircles(win,cv2.HOUGH_GRADIENT,dp=1,minDist=max(8,lh*.6),param1=100,param2=16,minRadius=max(6,int(.3*lh)),maxRadius=int(.7*lh))
    outc=[]
    for c in (cs[0] if cs is not None else []):
        cx,cy,r=c; a,b,cc,d=int(cx-r-2),int(cy-r-2),int(cx+r+2),int(cy+r+2)
        if a<0 or b<0 or cc>win.shape[1] or d>win.shape[0]: continue
        patch=win[b:d,a:cc]
        if (patch<110).mean()<.25: continue   # a real badge is mostly dark
        outc.append((x0+cx,cv2.resize(patch,(40,40))))
    return sorted(outc,key=lambda t:t[0])

def do_page(pg):
    doc=fitz.open(pdf); pix=doc[pg-1].get_pixmap(dpi=400)
    im=np.frombuffer(pix.samples,np.uint8).reshape(pix.h,pix.w,pix.n)[:,:,:3].copy(); res=[]
    for bc in [c for c in hq['cards'] if c['page']==pg]:
        x,y,w,h=bc['box']; card=im[y:y+h,x:x+w]; H,W=card.shape[:2]; cues=[]; ctype=None; seen=[]
        for rot,code in c2.ROTS:
            r=card if code is None else cv2.rotate(card,code); g=cv2.cvtColor(r,cv2.COLOR_RGB2GRAY)
            L=[l for l in c2.rap(cv2.cvtColor(r,cv2.COLOR_RGB2BGR)) if l['c']>=60]
            for l in L:
                if lab(l['t']) in TYPES:
                    ox,oy=c2.unrot((l['x0']+l['x1'])/2,(l['y0']+l['y1'])/2,rot,r.shape[1],r.shape[0])
                    if abs(ox/W-.5)<.2 and abs(oy/H-.5)<.25: ctype=ctype or lab(l['t'])
            for lb in [l for l in L if lab(l['t']) in LABELS and (l['x1']-l['x0'])>(l['y1']-l['y0']) and l['c']>=55]:
                ox,oy=c2.unrot((lb['x0']+lb['x1'])/2,(lb['y0']+lb['y1'])/2,rot,r.shape[1],r.shape[0])
                if abs(ox/W-.5)<.15 and abs(oy/H-.5)<.15: continue
                if any(abs(ox-sx)<60 and abs(oy-sy)<60 for sx,sy in seen): continue
                seen.append((ox,oy)); cx=(lb['x0']+lb['x1'])/2
                cand=[l for l in L if l is not lb and lab(l['t']) not in LABELS and abs((l['x0']+l['x1'])/2-cx)<.25*r.shape[1]]
                flip=False
                for direction in (1,-1):
                    top=lb['y1'] if direction==1 else lb['y0']; lines=[]
                    pool=[l for l in cand if (l['y0']>=lb['y1']-5 if direction==1 else l['y1']<=lb['y0']+5)]
                    for l in sorted(pool,key=lambda l:l['y0'] if direction==1 else -l['y1']):
                        gap=(l['y0']-top) if direction==1 else (top-l['y1'])
                        if gap>1.7*(l['y1']-l['y0']): break
                        lines.append(l); top=l['y1'] if direction==1 else l['y0']
                        if len(lines)==5: break
                    if lines: flip=direction==-1; break
                txt=[];ic=[];marks=[]
                for i,l in enumerate(lines):
                    t=l['t'].strip(); lh=l['y1']-l['y0']
                    for side,(a,b) in (('left',(l['x0']-2.3*lh,l['x0']+.2*lh)),('right',(l['x1']-.2*lh,l['x1']+2.3*lh))):
                        for k,(cxp,crop) in enumerate(circles(g,a,b,l['y0']-.4*lh,l['y1']+.4*lh,lh)):
                            if flip: crop=cv2.rotate(crop,cv2.ROTATE_180)
                            ic.append(dict(line=i,side=({'left':'right','right':'left'}[side] if flip else side),order=k,crop=crop))
                    m=TAIL.search(t)
                    if m and re.search(r'[/+]',m.group(0)): marks.append(dict(line=i,mark='+' if '+' in m.group(0) else '/'))
                    txt.append(TAIL.sub('',t) if m and re.search(r'[/+O0I]',m.group(0)) and len(t)>len(m.group(0))+2 else t)
                cues.append(dict(label=lab(lb['t']),text=' '.join(txt),icons=ic,marks=marks,edge=('bottom' if oy/H>.6 else 'top' if oy/H<.4 else 'right' if ox/W>.5 else 'left'),conf=round(min([lb['c']]+[l['c'] for l in lines]))))
        res.append(dict(page=pg,slot=bc['slot'],card_type=ctype,cues=cues))
    return res

if __name__=='__main__':
    with Pool(int(os.environ.get('WORKERS','6'))) as p: pr=p.map(do_page,pages,chunksize=1)
    res=[c for pg in pr for c in pg]; n=0
    for r in res:
        for c in r['cues']:
            for i in c['icons']:
                f=f"crops/p{r['page']}s{r['slot']}_{c['edge']}_{i['line']}{i['side'][0]}{i['order']}.png"; cv2.imwrite(out+'/'+f,i.pop('crop')); i['img']=f; n+=1
    json.dump(res,open(out+'/backs.json','w'),indent=1)
    print('cards',len(res),'cues',sum(len(r['cues']) for r in res),'icon crops',n)
