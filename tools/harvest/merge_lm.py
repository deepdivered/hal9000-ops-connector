import json,sys,os,collections
# usage: merge_lm.py <backs_dir> <clean.json> <out.json>
d,cl,out=sys.argv[1:4]
backs=json.load(open(d+'/backs.json'));lab=json.load(open(d+'/icon_labels.json')) if os.path.exists(d+'/icon_labels.json') else {'groups':[]}
clean=json.load(open(cl))['cards']
GM={0:'EVENT',1:'CREATURE',2:'OBJECT',3:'FIGURE',5:'MATERIAL',6:'FACTION',7:'MATERIAL',8:'LOCATION',9:'FIGURE',10:'LOCATION',13:'CURVE?',18:'CURVE?',19:'LOCATION',24:'SQUARE?',25:'SQUARE?',27:'LOCATION',29:'FACTION',30:'FACTION',34:'FACTION',35:'FACTION'}
f2g={};gtype={}
for g in lab['groups']:
    gtype[g['group']]=GM.get(g['group'])
    for f in g['files']:f2g[f]=g['group']
B={(b['page'],b['slot']):b for b in backs}
res=[];st=collections.Counter()
for c in clean:
    bp=tuple(c['back']) if c.get('back') else None;b=B.get(bp) if bp else None
    card={'front':[c['page'],c['slot']],'back':list(bp) if bp else None,'label':c['back_type'],
          'words':{k:v['text'] for k,v in c['edges'].items() if v.get('text')},'flags':list(c.get('flags',[]))}
    if not b:card['flags'].append('no-back')
    ctype=b['card_type'] if b else None
    if not ctype:
        ce=c.get('back_edges',{}).get('center')
        if ce and ce['conf']>=80:ctype=ce['text']
    card['type']=ctype
    cues=[]
    if b and b['cues']:
        m={}
        for q in b['cues']:
            k=(q['edge'],q['text'])
            tags=[t for t in (gtype.get(f2g.get(os.path.basename(i['img']))) for i in q['icons']) if t]
            tw=[w for w in ('MATERIAL','FIGURE','CREATURE','OBJECT','LOCATION','EVENT','FACTION','DEITY','EMBLEM') if w in q['text']]
            if tw and tags and tags[0] not in tw and not tags[0].endswith('?'):st['mismatch']+=1
            if tw:tags=tw
            if k in m:
                if q['label'] not in m[k]['labels']:m[k]['labels'].append(q['label'])
                continue
            m[k]={'edge':q['edge'],'labels':[q['label']],'text':q['text'],'tags':tags,'marks':[x['mark'] for x in q['marks']],'conf':q['conf']}
        cues=list(m.values());st['new']+=1
    else:
        for e,v in c.get('back_edges',{}).items():
            if e!='center':cues.append({'edge':e,'labels':[],'text':v['text'],'tags':[],'marks':[],'conf':v['conf'],'old':True})
        st['old']+=1;card['flags'].append('old-text-fallback')
    if any(q['conf']<85 for q in cues):card['flags'].append('low-conf')
    if any(t.endswith('?') for q in cues for t in q['tags']):card['flags'].append('unknown-icon')
    card['cues']=cues;res.append(card)
json.dump(res,open(out,'w'),indent=1)
print(st,collections.Counter(f for r in res for f in r['flags']),collections.Counter(r['type'] for r in res))

pass
