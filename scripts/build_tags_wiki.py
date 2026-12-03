"""把中文维基「攻略」章节的评价文本转成谱面标签，并合并进 data/tags.json。"""
import json, re, os

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(BASE, 'data')

tax = json.load(open(os.path.join(DATA, 'tag_taxonomy.json'), encoding='utf-8'))
RULES = [(r['tag'], r['polarity'], r['strength'], r['kw']) for r in tax['rules']]
NAMES = {**{k: v['name'] for k, v in tax['abilities'].items()},
         **{k: v['name'] for k, v in tax['patterns'].items()},
         **{k: v['name'] for k, v in tax['meta'].items()}}
DMAP = {'Past': 'PST', 'Present': 'PRS', 'Future': 'FTR', 'Beyond': 'BYD', 'Eternal': 'ETR'}
HEAD = re.compile(r'^(Past|Present|Future|Beyond|Eternal)\s+(\d+\+?)\s*$', re.M)
SENT = re.compile(r'[^。！？!?\n]+[。！？!?]?')
STRONG = re.compile(r'极其|非常|大量|极多|极高|必须|一定|硬性|全部|全程|满屏|极强')


def sentences(text):
    out = []
    for s in SENT.findall(text.replace('\n', '。')):
        s = s.strip('。 ')
        if len(s) >= 6:
            out.append(s)
    return out


def tag_text(text, source):
    hits = []
    for s in sentences(text):
        for tag, pol, st, kws in RULES:
            if any(k in s for k in kws):
                hits.append({'tag': tag, 'polarity': pol,
                             'strength': 3 if STRONG.search(s) else st,
                             'text': s[:160], 'source': source})
    return hits


def split_blocks(text):
    marks = list(HEAD.finditer(text))
    out = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out.append((m.group(1), m.group(2), text[m.end():end].strip()))
    return out


def main():
    charts = json.load(open(os.path.join(DATA, 'charts.json'), encoding='utf-8'))['charts']
    wiki = json.load(open(os.path.join(DATA, 'wiki', 'wiki_eval.json'), encoding='utf-8'))
    old = json.load(open(os.path.join(DATA, 'tags.json'), encoding='utf-8'))

    store = {}
    for c in old['charts']:
        store[(c['song_id'], c['difficulty'])] = {
            'song_id': c['song_id'], 'title': c['title'], 'difficulty': c['difficulty'],
            'constant': c['constant'], 'level': c['level'], 'notes': c['notes'],
            'tags': {}, 'sources': set(c.get('sources', []))}
        for t in c['tags']:
            store[(c['song_id'], c['difficulty'])]['tags'][t['tag']] = {
                'tag': t['tag'], 'name': t['name'], 'polarity': t['polarity'],
                'strength': t['strength'],
                'evidence': [dict(e) for e in t['evidence']]}

    by_song = {}
    for c in charts:
        by_song.setdefault(c['song_id'], []).append(c)

    new_blocks = 0
    for sid, rec in wiki.items():
        text = rec.get('strategy') or ''
        if len(text) < 60:
            continue
        cands = by_song.get(sid, [])
        if not cands:
            continue
        for dname, lvl, body in split_blocks(text):
            diff = DMAP.get(dname)
            pool = [c for c in cands if c['difficulty'] == diff]
            if not pool:
                continue
            pick = min(pool, key=lambda c: (abs(float(lvl.rstrip('+')) - c['constant'])
                                            + (0 if c['level'] == lvl else 0.5)))
            key = (sid, pick['difficulty'])
            hits = tag_text(body, f"wiki:{sid}")
            if not hits:
                continue
            new_blocks += 1
            cur = store.get(key)
            if not cur:
                cur = store[key] = {'song_id': sid, 'title': pick['title'],
                                    'difficulty': pick['difficulty'],
                                    'constant': pick['constant'], 'level': pick['level'],
                                    'notes': pick['notes'], 'tags': {}, 'sources': set()}
            cur['sources'].add('wiki:arcaea.cn')
            for h in hits:
                t = cur['tags'].get(h['tag'])
                if not t:
                    t = cur['tags'][h['tag']] = {'tag': h['tag'], 'name': NAMES.get(h['tag'], h['tag']),
                                                 'polarity': h['polarity'], 'strength': 0,
                                                 'evidence': []}
                t['strength'] = max(t['strength'], h['strength'])
                if len(t['evidence']) < 3:
                    t['evidence'].append({'text': h['text'], 'source': h['source']})

    out = []
    for (sid, diff), c in sorted(store.items()):
        tags = sorted(c['tags'].values(), key=lambda x: (-x['strength'], x['polarity'], x['tag']))
        if not tags:
            continue
        prof = {}
        for t in tags:
            if t['polarity'] == 'difficulty':
                prof[t['tag']] = round(t['strength'] / 3, 2)
        out.append({'song_id': sid, 'title': c['title'], 'difficulty': diff,
                    'constant': c['constant'], 'level': c['level'], 'notes': c['notes'],
                    'tags': tags, 'ability_profile': prof,
                    'sources': sorted(c['sources'])})

    json.dump({'version': 'v7.3.1', 'count': len(out), 'charts': out},
              open(os.path.join(DATA, 'tags.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)

    import collections
    freq = collections.Counter(t['tag'] for c in out for t in c['tags'])
    pol = collections.Counter(t['polarity'] for c in out for t in c['tags'])
    lv = collections.Counter(c['level'] for c in out)
    print(f"wiki blocks tagged {new_blocks}; charts with tags {len(out)} / {len(charts)} "
          f"({len(out)/len(charts)*100:.1f}%)")
    print('by level', sorted(lv.items(), key=lambda x: x[0]))
    print('polarity', dict(pol))
    print('freq', freq.most_common(12))


if __name__ == '__main__':
    main()
