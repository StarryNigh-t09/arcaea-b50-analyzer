"""维度定数 v3：用「和社区标签吻合度」筛出来的特征重建五维。

怎么来的：拿 428 张带社区标签（维基攻略原文 + note 文章）的谱做 AUC 测试，
单个特征与社区维度的吻合度（AUC，0.5 = 随机）：
  底力: notes/duration 0.84   爆发: peak1 0.87、位移率 0.87
  协调: 多押密度 0.80         读谱: 变速后每段密度标准差 0.65
  稳定：没有一个特征超过 0.55，2026-12-03 按用户要求整维删掉。
组合后：底力用 nps（0.84）、爆发 0.88、协调 0.82、读谱 0.65。

做法：每个原始特征先对「官方定数」做全局线性回归取残差，再按 MAD 标准化，
然后按权重合成维度 z；维度定数 = 官方定数 + 0.42 × z（截断 ±1.9），最终截断 ±0.8。
"""
import collections
import json
import os
import statistics

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(BASE, 'data')
K = 0.30
DIMS = ['stamina', 'reading', 'coordination', 'burst']
NAMES = {'stamina': '底力', 'reading': '读谱', 'coordination': '协调', 'burst': '爆发'}

# 维度 = [(成分名, 取法, 权重)]；取法返回 None 表示该谱没有这个值
COMPS = {
    'stamina':      [('nps', lambda f: f['notes_hat'] / max(1.0, f['dur_sec']), 1.0)],
    'burst':        [('peak1', lambda f: f['peak1'], 0.6),
                     ('jump', lambda f: f.get('jump_rate'), 0.4)],
    'coordination': [('chord', lambda f: f['chord_events'] / max(1.0, f['dur_sec']), 0.6),
                     ('jack', lambda f: f.get('jack_frac'), 0.4)],
    'reading':      [('bpmsd', lambda f: f.get('bpm_seg_nps_sd'), 0.6),
                     ('timing', lambda f: f.get('timing_n'), 0.4)],
}
CKD = ['c_jack', 'c_multi', 'c_trill', 'c_triplet', 'c_scatter']


def fit(vals, xs):
    n = len(vals)
    mx, my = sum(xs) / n, sum(vals) / n
    sxx = sum((x - mx) ** 2 for x in xs) or 1e-9
    a = sum((x - mx) * (y - my) for x, y in zip(xs, vals)) / sxx
    return a, my - a * mx


def main():
    charts = json.load(open(os.path.join(DATA, 'charts.json'), encoding='utf-8'))['charts']
    F = json.load(open(os.path.join(DATA, 'chart_features.json'), encoding='utf-8'))
    rows = []
    for c in charts:
        f = (F.get(c['song_id']) or {}).get(c['difficulty'])
        if f:
            rows.append((c, f))
    consts = [c['constant'] for c, _ in rows]

    stat = {}
    for d, comps in COMPS.items():
        stat[d] = {}
        for name, get, w in comps:
            vals = [get(f) for _, f in rows]
            idx = [i for i, v in enumerate(vals) if v is not None]
            xs = [consts[i] for i in idx]
            ys = [vals[i] for i in idx]
            # 不减去定数趋势：社区标签跟的是特征的绝对强度（做过 λ 扫描，
            # λ=0 时 AUC 底力 0.84 / 爆发 0.88 / 协调 0.82，去掉趋势后掉到 0.63/0.72/0.57）。
            a, b = 0.0, 0.0
            med = statistics.median(ys)
            mad = statistics.median([abs(y - med) for y in ys])
            sc = 1.4826 * mad
            if sc < 1e-6:                       # 中位数绝对偏差退化（过半样本同值）
                sc = statistics.pstdev(ys)
            if sc < 1e-6:                       # 整列常量，这个成分没有信息，丢掉
                sc = None
            stat[d][name] = (a, b, sc, med)
            print(f'{d:13s} {name:6s} scale={sc if sc else 0:8.4f}')

    def comp_z(d, name, f):
        a, b, sc, med = stat[d][name]
        if sc is None:
            return None
        val = None
        for n2, get, w in COMPS[d]:
            if n2 == name:
                val = get(f)
                break
        if val is None:
            return None
        return max(-2.5, min(2.5, (val - (a * float(f['__c']) + b) - med) / sc))

    cfg_levels = collections.defaultdict(list)
    for c, f in rows:
        cfg_levels[str(c['level'])].append((c, f))

    def rank_pct(vals, v):
        vv = [x for x in vals if x is not None]
        if len(vv) <= 1 or v is None:
            return 0.5
        return round(sum(1 for x in vv if x < v) / max(1, len(vv) - 1), 3)

    out = []
    for c, f in rows:
        f = dict(f)
        f['__c'] = c['constant']
        zs, raw = {}, {}
        for d in DIMS:
            acc, wsum, rsum = 0.0, 0.0, 0.0
            for name, get, w in COMPS[d]:
                val = get(f)
                if val is None:
                    continue
                z = comp_z(d, name, f)
                if z is None:
                    continue
                acc += w * z
                wsum += w
                rsum += w * val
            zs[d] = round(max(-3.0, min(3.0, acc / wsum if wsum else 0.0)), 2)
            raw[d] = round(rsum / wsum if wsum else 0.0, 3)
        # 2026-12-04 用户要求：四条维度定数的平均值必须等于官方定数，
        # 所以先把四个 z 中心化（减掉这张谱自己的均值），再做偏移。
        # 这样「维度定数」读作「这张谱如果只考这一维，定数是多少」。
        zm = sum(zs.values()) / len(DIMS)
        zs = {d: round(max(-3.0, min(3.0, zs[d] - zm)), 2) for d in DIMS}
        if str(c['level']) == '12':
            # 12 档样本太少（目前只有 Testify BYD），不做区分，四维一律取官方定数
            dc = {d: round(c['constant'], 1) for d in DIMS}
        else:
            dc = {d: round(max(1.0, min(12.5, c['constant'] + K * zs[d])), 1) for d in DIMS}
        up = sorted([(zs[d], NAMES[d]) for d in DIMS if zs[d] >= 1.0], reverse=True)
        if not up:
            up = [max([(zs[d], NAMES[d]) for d in DIMS])]
        label = '·'.join(n for _, n in up[:2])
        level = str(c['level'])
        peers = cfg_levels[level]
        cfg = {x: rank_pct([ (ff.get(x)) for _, ff in peers ], f.get(x)) for x in CKD}
        out.append({
            'song_id': c['song_id'], 'difficulty': c['difficulty'], 'title': c['title'],
            'config': cfg, 'constant': c['constant'], 'level': level, 'pack': c.get('pack'),
            'notes': c['notes'], 'duration_sec': c.get('duration_sec'),
            'dims': {d: round(max(0.0, min(1.0, 0.5 + zs[d] / 4.0)), 3) for d in DIMS},
            'z': zs, 'dim_consts': dc, 'label': label,
            'raw': raw,
            'active_sec': None, 'longest_sec': None, 'seg_n': None,
            'active_ratio': None, 'mean_nps_active': round(f['notes_hat'] / max(1.0, f['dur_sec']), 2),
            'arc_share': f.get('arc_ratio'), 'mixed_rate': None,
            'chord_rate': round(f['chord_events'] / max(1.0, f['dur_sec']), 2),
            'peak2': None, 'jump_rate': f.get('jump_rate'), 'jack_frac': f.get('jack_frac'),
        })
    json.dump({'meta': {'version': 3, 'k': K, 'charts': len(out)}, 'charts': out},
              open(os.path.join(DATA, 'dims.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
    print('charts', len(out))


if __name__ == '__main__':
    main()
