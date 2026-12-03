# -*- coding: utf-8 -*-
"""Build per-chart difficulty/ease tags from community evaluations."""
import json, re, unicodedata, difflib
from collections import Counter, defaultdict

charts=json.load(open('data/charts.json',encoding='utf-8'))['charts']
songs=json.load(open('data/songs.json',encoding='utf-8'))['songs']
tax=json.load(open('data/tag_taxonomy.json',encoding='utf-8'))
names={}
for k,v in tax['abilities'].items(): names[k]=v['name']
for k,v in tax['patterns'].items(): names[k]=v['name']
for k,v in tax['meta'].items(): names[k]=v['name']

def norm(s):
    s=unicodedata.normalize('NFKC',s or '').lower()
    return re.sub(r'[\s\-–—_:.,!?！？、。・\'"“”‘’()（）\[\]【】/]+','',s)

song_by_norm={}
for s in songs:
    song_by_norm.setdefault(norm(s['title']),[]).append(s['song_id'])
    for a in (s.get('aliases') or []):
        song_by_norm.setdefault(norm(a),[]).append(s['song_id'])

charts_by_song=defaultdict(list)
for ch in charts: charts_by_song[ch['song_id']].append(ch)

MANUAL={'狂恋ROMANCE':'kyorenromance','Ⅱ́̕':'ii'}

def resolve(title):
    if title in MANUAL: return MANUAL[title]
    n=norm(title)
    if n in song_by_norm: return song_by_norm[n][0]
    best=None
    keys=list(song_by_norm)
    for m in difflib.get_close_matches(n,keys,n=3,cutoff=0.72):
        if best is None or difflib.SequenceMatcher(None,n,m).ratio()>best[1]:
            best=(song_by_norm[m],difflib.SequenceMatcher(None,n,m).ratio())
    return best[0] if best else None

def sentences(text):
    parts=re.split(r'(?<=[。！？!?；;\n])',text)
    return [p.strip() for p in parts if p.strip()]

RULES=[(r['tag'],r['polarity'],r['strength'],r['kw']) for r in tax['rules']]

def tag_text(text, source):
    hits=[]
    for sent in sentences(text):
        for tag,pol,st, kws in RULES:
            for kw in kws:
                if kw.lower() in sent.lower():
                    hits.append({'tag':tag,'polarity':pol,'strength':st,'text':sent,'source':source})
                    break
    return hits

def merge(store, key, hits):
    if key not in store: store[key]=[]
    store[key].extend(hits)

store={}
chart_index={(c['song_id'],c['difficulty']):c for c in charts}

# --- source 1: wjx survey (zh) ---
wjx=json.load(open('data/evals/wjx_resolved.json',encoding='utf-8'))
unresolved=[]
for r in wjx:
    key=(r['song_id'],r['difficulty'])
    if key not in chart_index: unresolved.append(r['wjx_name']); continue
    merge(store,key,tag_text(r['comment'],'wjx:O0GHQPu '+r['wjx_name']))

# --- source 2: note.com article (ja, hand-curated) ---
cur=json.load(open('data/evals/curated_note.json',encoding='utf-8'))
for e in cur:
    sid=resolve(e['title_jp'])
    if not sid:
        unresolved.append(e['title_jp']); continue
    cands=charts_by_song[sid]
    want=[c for c in cands if c['difficulty']==e['difficulty']]
    ch=want[0] if want else max(cands,key=lambda c:c['constant'])
    for tag,pol,st,ev in e['tags']:
        merge(store,(sid,ch['difficulty']),[{'tag':tag,'polarity':pol,'strength':st,
                                             'text':ev,'source':'note:grand_pothos5058'}])

# --- assemble ---
out=[]
for (sid,diff),hits in store.items():
    ch=chart_index[(sid,diff)]
    bytag={}
    for h in hits:
        k=(h['tag'],h['polarity'])
        d=bytag.setdefault(k,{'tag':h['tag'],'name':names.get(h['tag'],h['tag']),
                              'polarity':h['polarity'],'strength':0,'evidence':[]})
        d['strength']=max(d['strength'],h['strength'])
        if h['text'] not in [x['text'] for x in d['evidence']] and len(d['evidence'])<4:
            d['evidence'].append({'text':h['text'],'source':h['source']})
    tags=sorted(bytag.values(),key=lambda x:(-x['strength'],x['polarity'],x['tag']))
    prof=defaultdict(float)
    for t in tags:
        if t['polarity']=='difficulty' and t['tag'] in tax['abilities']:
            prof[t['tag']]=max(prof[t['tag']],t['strength']/3)
    out.append({'song_id':sid,'title':ch['title'],'difficulty':diff,'constant':ch['constant'],
                'level':ch['level'],'notes':ch['notes'],
                'tags':tags,
                'ability_profile':{k:round(v,2) for k,v in sorted(prof.items())},
                'sources':sorted({e['source'].split(' ')[0] for t in tags for e in t['evidence']})})
out.sort(key=lambda x:x['constant'],reverse=True)
json.dump({'version':'1.0','taxonomy':'data/tag_taxonomy.json','count':len(out),'charts':out},
          open('data/tags.json','w',encoding='utf-8'),ensure_ascii=False,indent=1)

print('tagged charts', len(out), 'unresolved', unresolved)
print('tag freq', Counter(t['tag'] for c in out for t in c['tags']).most_common())
print('polarity', Counter(t['polarity'] for c in out for t in c['tags']))
print('by level', Counter(c['level'] for c in out).most_common())
