# -*- coding: utf-8 -*-
"""Attach song_id+difficulty to wjx records: jacket match (already done) then
pick the difficulty whose CURRENT constant is closest to the quoted constant."""
import json
charts=json.load(open('data/charts.json',encoding='utf-8'))['charts']
m=json.load(open('data/evals/wjx_image_match.json',encoding='utf-8'))
by_song={}
for ch in charts: by_song.setdefault(ch['song_id'],[]).append(ch)
out=[]
for r in m:
    score,sid,title,cur=r['top'][0]
    cands=by_song.get(sid,[])
    ch=min(cands,key=lambda c:abs(c['constant']-r['wjx_constant']))
    out.append({'idx':r['i'],'wjx_name':r['name'],'wjx_constant':r['wjx_constant'],
                'song_id':sid,'title':title,'difficulty':ch['difficulty'],
                'constant_now':ch['constant'],'level_now':ch['level'],
                'img_score':score,'comment':r['comment'],
                'source':'wjx:O0GHQPu'})
json.dump(out,open('data/evals/wjx_resolved.json','w',encoding='utf-8'),ensure_ascii=False,indent=1)
for r in out:
    print(r['idx'],r['wjx_name'],r['wjx_constant'],'->',r['title'],r['difficulty'],r['constant_now'],r['img_score'])
