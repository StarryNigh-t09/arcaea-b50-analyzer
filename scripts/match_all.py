# -*- coding: utf-8 -*-
"""Global image match: every wjx thumbnail vs every Arcaea jacket."""
import json, os, urllib.request
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from PIL import Image

PROXY='https://axisnow.gh-proxy.org/'
RAW='https://raw.githubusercontent.com/smartrte/smartrte.github.io/main/Processed_Illustration/'
os.makedirs('data/jackets',exist_ok=True)

songs=json.load(open('data/songs.json',encoding='utf-8'))['songs']
charts=json.load(open('data/charts.json',encoding='utf-8'))['charts']
best={}  # song_id -> max constant
for ch in charts:
    best[ch['song_id']]=max(best.get(ch['song_id'],0),ch['constant'])
ids=[s['song_id'] for s in songs]
title={s['song_id']:s.get('title') or s['song_id'] for s in songs}

def dl(sid):
    p=f'data/jackets/{sid}.jpg'
    if os.path.exists(p) and os.path.getsize(p)>1000: return sid,p
    for base in (PROXY+RAW,RAW):
        try:
            b=urllib.request.urlopen(urllib.request.Request(base+sid+'.jpg',headers={'User-Agent':'Mozilla/5.0'}),timeout=25).read()
            if b[:2]==b'\xff\xd8':
                open(p,'wb').write(b); return sid,p
        except Exception: pass
    return sid,None
have=0
with ThreadPoolExecutor(12) as ex:
    for sid,p in ex.map(dl,ids):
        if p: have+=1
print('jackets',have,'/',len(ids))

def sig(path):
    im=Image.open(path).convert('L')
    w,h=im.size; s=min(w,h)
    im=im.crop(((w-s)//2,(h-s)//2,(w-s)//2+s,(h-s)//2+s)).resize((16,16),Image.LANCZOS)
    a=np.asarray(im,dtype=np.float32).ravel()
    return (a-a.mean())/(a.std()+1e-6)

M={}
for sid in ids:
    p=f'data/jackets/{sid}.jpg'
    if os.path.exists(p):
        try: M[sid]=sig(p)
        except Exception: pass
print('sigs',len(M),'dim',len(next(iter(M.values()))))
mat=np.stack([M[k] for k in M]); keys=list(M)
recs=json.load(open('data/evals/wjx_image_match.json',encoding='utf-8'))
out=[]
for r in recs:
    t=sig(f"data/thumbs/{r['i']:02d}.jpg")
    sc=mat@t
    idx=np.argsort(sc)[::-1][:3]
    top=[[round(float(sc[j]),1),keys[j],title[keys[j]],round(best.get(keys[j],0),1)] for j in idx]
    out.append({'i':r['i'],'name':r['name'],'wjx_constant':r['constant'],'comment':r['comment'],'top':top})
    print(r['i'],r['name'],r['constant'],'->',[(x[0],x[2],x[3]) for x in top])
json.dump(out,open('data/evals/wjx_image_match.json','w',encoding='utf-8'),ensure_ascii=False,indent=1)
