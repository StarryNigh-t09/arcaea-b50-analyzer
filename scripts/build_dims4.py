"""维度定数 v4：用「社区标签 + 同定数残差」训出的逻辑回归打分来定维度。

和 v3 的差别：
  - v3 是手工配方（nps 当底力、peak1 当爆发…），实测区分度 AUC 只有 0.47/0.53/0.44/0.54；
  - v4 把 20 个特征先对官方定数回归取残差（只回答「同样定数下谁更吃这一维」），
    再用带标签谱做逻辑回归；读谱改用 20 特征逻辑回归（CV AUC 0.595；端到端 0.583，旧 0.538）。
  - 四维 z 仍然按「这张谱自己的均值」中心化，保证四维定数的平均 = 官方定数。

用法：python scripts/build_dims4.py [--dry]
"""
import json, os, sys
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, 'vendor'))
import numpy as np

DATA = os.path.join(BASE, 'data')
K = 0.42
DIMS = ['stamina', 'reading', 'coordination', 'burst']
NAMES = {'stamina': '底力', 'reading': '读谱', 'coordination': '协调', 'burst': '爆发'}
CKD = ['c_jack', 'c_multi', 'c_trill', 'c_triplet', 'c_scatter']

# 交叉验证选出来的特征 + 全量训练权重
MODEL = {
    'stamina':      {'jump': 0.56, 'denscv': 0.11, 'holdr': -0.12, 'arctapr': 0.17, 'arcr': -0.31},
    # 20 特征残差标准化逻辑回归（lam=1，不加截距；端到端读谱 AUC 0.583）。
    'reading':      {'nps': 0.1482, 'peak1': -0.0325, 'peak4': -0.1671, 'dens8': 0.1135,
                     'highsec': 0.0656, 'denscv': 0.4501, 'chordr': 0.2650, 'jack': -0.1119,
                     'jump': 0.0899, 'arcr': 0.2599, 'arctapr': -0.0406, 'holdr': -0.1539,
                     'timingr': 0.0960, 'bpmsd': 0.0776, 'cjack': -0.2435, 'cmulti': -0.0919,
                     'ctrill': 0.0027, 'cscatter': 0.1159, 'ctriplet': 0.1107, 'arcg': -0.4994},
    'coordination': {'nps': 0.46, 'denscv': 0.35, 'cjack': -0.14},
    'burst':        {'chordr': 0.41, 'jump': 0.39, 'arcr': -0.35},
}

FEAT = {
    'nps':      lambda f: f['notes_hat'] / max(1.0, f['dur_sec']),
    'peak1':    lambda f: f.get('peak1'),
    'peak4':    lambda f: f.get('peak4'),
    'dens8':    lambda f: f.get('dens_mean8'),
    'highsec':  lambda f: f.get('high_sec'),
    'jump':     lambda f: f.get('jump_rate'),
    'denscv':   lambda f: f.get('dens_cv'),
    'holdr':    lambda f: f.get('hold_ratio'),
    'arctapr':  lambda f: f.get('arctap_ratio'),
    'arcr':     lambda f: f.get('arc_ratio'),
    'jack':     lambda f: f.get('jack_frac'),
    'chordr':   lambda f: f.get('chord_events', 0) / max(1.0, f['dur_sec']),
    'timingr':  lambda f: f.get('timing_n', 0) / max(1.0, f['dur_sec']),
    'bpmsd':    lambda f: f.get('bpm_seg_nps_sd'),
    'cjack':    lambda f: f.get('c_jack'),
    'cmulti':   lambda f: f.get('c_multi'),
    'ctrill':   lambda f: f.get('c_trill'),
    'cscatter': lambda f: f.get('c_scatter'),
    'ctriplet': lambda f: f.get('c_triplet'),
    'arcg':     lambda f: f.get('arc_groups'),
}


def main(dry=False):
    charts = json.load(open(os.path.join(DATA, 'charts.json'), encoding='utf-8'))['charts']
    F = json.load(open(os.path.join(DATA, 'chart_features.json'), encoding='utf-8'))
    old = {(d['song_id'], d['difficulty']): d
           for d in json.load(open(os.path.join(DATA, 'dims.json'), encoding='utf-8'))['charts']}

    rows = []
    for c in charts:
        f = (F.get(c['song_id']) or {}).get(c['difficulty'])
        if not f:
            continue
        vals = {}
        ok = True
        for k, g in FEAT.items():
            v = g(f)
            if v is None:
                ok = False
                break
            vals[k] = float(v)
        if ok:
            rows.append((c, f, vals))
    print('charts with features', len(rows))

    # 每个特征对定数回归取残差 + 标准化（用全部谱拟合，保证尺度稳定）
    consts = np.array([c['constant'] for c, _, _ in rows])
    stats = {}
    for k in FEAT:
        x = np.array([v[k] for _, _, v in rows])
        a = np.polyfit(consts, x, 1)
        r = x - np.polyval(a, consts)
        sd = r.std() or 1.0
        stats[k] = (a, r / sd)

    def score(d, idx):
        z = 0.0
        for k, w in MODEL[d].items():
            z += w * stats[k][1][idx]
        return z

    levels = {}
    for i, (c, _, _) in enumerate(rows):
        levels.setdefault(str(c['level']), []).append(i)

    def pct(idx_list, v, fn):
        vals = sorted(fn(j) for j in idx_list)
        if len(vals) <= 1:
            return 0.5
        lo = sum(1 for x in vals if x < v)
        return round(lo / max(1, len(vals) - 1), 3)

    out = []
    for i, (c, f, _) in enumerate(rows):
        zs = {d: round(max(-3.0, min(3.0, score(d, i))), 2) for d in DIMS}
        zm = sum(zs.values()) / len(DIMS)
        zs = {d: round(zs[d] - zm, 2) for d in DIMS}
        if str(c['level']) == '12':
            dc = {d: round(float(c['constant']), 1) for d in DIMS}
        else:
            dc = {d: round(float(max(1.0, min(12.5, c['constant'] + K * zs[d]))), 1) for d in DIMS}
        diff = sorted([(zs[d], d) for d in DIMS if zs[d] >= 0.5], reverse=True)
        if not diff:
            diff = [max((zs[d], d) for d in DIMS)]
        label = '·'.join(NAMES[d] for _, d in diff[:2])
        peers = levels[str(c['level'])]
        cfg = {}
        for x in CKD:
            vals = [rows[j][1].get(x) for j in peers if rows[j][1].get(x) is not None]
            v = f.get(x)
            cfg[x] = round(sum(1 for q in vals if q < v) / max(1, len(vals) - 1), 3) if v is not None else 0.5
        out.append({
            'song_id': c['song_id'], 'difficulty': c['difficulty'], 'title': c['title'],
            'config': cfg, 'constant': c['constant'], 'level': str(c['level']), 'pack': c.get('pack'),
            'notes': c['notes'], 'duration_sec': c.get('duration_sec'),
            'dims': {d: round(max(0.0, min(1.0, 0.5 + zs[d] / 4.0)), 3) for d in DIMS},
            'z': zs, 'dim_consts': dc, 'label': label,
            'raw': {d: round(score(d, i), 3) for d in DIMS},
            'active_sec': None, 'longest_sec': None, 'seg_n': None, 'active_ratio': None,
            'mean_nps_active': round(f['notes_hat'] / max(1.0, f['dur_sec']), 2),
            'arc_share': f.get('arc_ratio'), 'mixed_rate': None,
            'chord_rate': round(f.get('chord_events', 0) / max(1.0, f['dur_sec']), 2),
            'peak2': None, 'jump_rate': f.get('jump_rate'), 'jack_frac': f.get('jack_frac'),
        })

    # 没特征的谱沿用旧值
    covered = {(o['song_id'], o['difficulty']) for o in out}
    for k, d in old.items():
        if k not in covered:
            out.append(d)

    target = os.path.join(DATA, 'dims_v4.json' if dry else 'dims.json')
    json.dump({'meta': {'version': 4, 'k': K, 'charts': len(out)},
               'charts': out}, open(target, 'w', encoding='utf-8'),
              ensure_ascii=False, indent=0)
    print('wrote', target, len(out))


if __name__ == '__main__':
    main('--dry' in sys.argv)
