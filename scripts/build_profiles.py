"""合并 charts.json + dims.json + tags.json → data/chart_profiles.json"""
import json, os

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = lambda *p: os.path.join(BASE, 'data', *p)
DIMS = ('stamina', 'burst', 'reading', 'coordination', 'stability')


def main():
    charts = json.load(open(D('charts.json'), encoding='utf-8'))['charts']
    dims = json.load(open(D('dims.json'), encoding='utf-8'))['charts']
    tags = json.load(open(D('tags.json'), encoding='utf-8'))
    packs = {p['id']: p['name_localized'].get('en') or p['id']
             for p in json.load(open(D('raw', 'packlist'), encoding='utf-8'))['packs']}

    dim_by = {(d['song_id'], d['difficulty']): d for d in dims}
    tag_by = {}
    for t in tags.get('charts', []):
        tag_by[(t['song_id'], t['difficulty'])] = t

    out = []
    for c in charts:
        key = (c['song_id'], c['difficulty'])
        d = dim_by.get(key)
        t = tag_by.get(key)
        out.append(dict(
            song_id=c['song_id'], title=c['title'], difficulty=c['difficulty'],
            level=c['level'], constant=c['constant'], notes=c['notes'],
            duration_sec=c.get('duration_sec'), artist=c.get('artist'),
            designer=c.get('designer'), pack=c.get('pack'),
            pack_name=packs.get(c.get('pack'), c.get('pack')),
            bpm=c.get('bpm'), version=c.get('version'), date=c.get('date'),
            aliases=c.get('aliases') or [],
            dims=d['dims'] if d else None,
            dim_consts=d['dim_consts'] if d else None,
            config=(d.get('config') if d else None),
            dim_meta={k: d[k] for k in ('active_sec', 'longest_sec', 'seg_n', 'active_ratio',
                                        'mean_nps_active', 'arc_share', 'mixed_rate',
                                        'chord_rate', 'peak2')} if d else None,
            dim_label=d['label'] if d else None,
            tags=[{'tag': x['tag'], 'polarity': x['polarity'], 'strength': x['strength'],
                   'evidence': (x.get('evidence') or [])[:2]} for x in t['tags']] if t else [],
        ))

    json.dump({'count': len(out), 'charts': out}, open(D('chart_profiles.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=0)
    print(f"profiles {len(out)}  with_dims {sum(1 for r in out if r['dims'])}  "
          f"with_tags {sum(1 for r in out if r['tags'])}")


if __name__ == '__main__':
    main()
