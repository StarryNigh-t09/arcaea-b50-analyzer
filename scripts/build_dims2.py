"""从 .aff 直接算「维度定数」：底力 / 读谱 / 协调 / 爆发 / 稳定。

按用户要求的口径：
  1. 先找「大段」：1 秒一格的密度曲线，只保留持续 >=6 秒、密度 >= 该谱 90 分位 55% 的段落；
     低密度休息段丢掉，不参与平均。整谱没有这种段落时退回全程。
  2. 每个维度只在大段里量，长曲的水段不稀释底力。
  3. 维度定数 = 官方定数 + 该谱在同等级带内、该维度的 z 分数 * 0.42，截断 ±0.8。
"""
import collections
import json
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_aff import AFF, DIFF, parse, peak  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(BASE, 'data')
STEP, WIN = 500, 1000
MIN_SEG, GAP_MERGE = 6000, 3000
K = 0.42
DIMS = ['stamina', 'reading', 'coordination', 'burst', 'stability']


def pct(vals, q):
    if not vals:
        return 0.0
    s = sorted(vals)
    i = min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))
    return s[i]


def chart_dims(taps, holds, arcs, timings):
    taps = [t for t, _ in taps]
    holds = [t for t, _ in holds]
    arctaps = [t for a in arcs for t in a['at']]
    groups = {}
    for a in arcs:
        groups.setdefault((a['t0'], a['t1']), a)
    arc_t0 = [g['t0'] for g in groups.values()]
    hit = sorted(taps + holds + arctaps + arc_t0)
    if len(hit) < 20:
        return None
    t0, t1 = hit[0], hit[-1]

    times, dens = [], []
    t, j = t0, 0
    while t <= t1:
        while j < len(hit) and hit[j] < t:
            j += 1
        k = j
        while k < len(hit) and hit[k] < t + WIN:
            k += 1
        times.append(t)
        dens.append(k - j)
        t += STEP

    thr = max(3.0, 0.55 * pct(dens, 0.90))
    segs = []
    for tt, d in zip(times, dens):
        if d < thr:
            continue
        if segs and tt - segs[-1][1] <= GAP_MERGE:
            segs[-1][1] = tt
        else:
            segs.append([tt, tt])
    segs = [s for s in segs if s[1] - s[0] >= MIN_SEG] or [[t0, t1]]

    def in_segs(x):
        return any(s[0] - 250 <= x <= s[1] + 250 for s in segs)

    act = [(tt, d) for tt, d in zip(times, dens) if in_segs(tt)]
    act_dens = [d for _, d in act]
    active_sec = (segs[-1][1] - segs[0][0]) / 1000.0
    longest = max(s[1] - s[0] for s in segs) / 1000.0
    mean_nps = sum(act_dens) / len(act_dens) if act_dens else 0.0
    hi_frac = sum(1 for d in act_dens if d >= 6) / max(1, len(act_dens))

    act_hit = [x for x in hit if in_segs(x)]
    peak2, _ = peak(act_hit, 2000)
    act_arc = [x for x in (arctaps + arc_t0) if in_segs(x)]
    arc_share = len(act_arc) / max(1, len(act_hit))

    per_t = collections.Counter([x for x in taps + holds + arctaps if in_segs(x)])
    for x in set(arc_t0):
        if in_segs(x):
            per_t[x] += 1
    chord_ev, used = 0, set()
    for x in sorted(per_t):
        if x in used:
            continue
        n = 0
        for dt in range(-6, 7):
            if x + dt in per_t:
                n += per_t[x + dt]
                used.add(x + dt)
        if n >= 2:
            chord_ev += 1
    chord_rate = chord_ev / max(1.0, active_sec)

    ground = collections.Counter([x for x in taps + holds if in_segs(x)])
    mixed_win = 0
    for tt, _ in act:
        g = sum(v for x, v in ground.items() if tt <= x < tt + WIN)
        a = sum(1 for x in act_arc if tt <= x < tt + WIN)
        if g >= 2 and a >= 1:
            mixed_win += 1
    mixed = mixed_win / max(1, len(act))

    uni = 1.0
    if len(act_dens) > 2 and statistics.mean(act_dens) > 0:
        uni = max(0.0, 1.0 - statistics.pstdev(act_dens) / statistics.mean(act_dens))

    raw = {
        'stamina': mean_nps * (active_sec / 60.0) ** 0.35 + 6.0 * hi_frac,
        'reading': arc_share * 10.0 + mixed * 6.0 + min(3.0, len(timings) / 6.0),
        'coordination': chord_rate * 6.0 + mixed * 4.0,
        'burst': peak2,
        'stability': (active_sec / 60.0) * (0.5 + uni),
    }
    return {'raw': {k: round(v, 3) for k, v in raw.items()},
            'active_sec': round(active_sec, 1), 'longest_sec': round(longest, 1),
            'seg_n': len(segs), 'active_ratio': round(active_sec / max(0.001, (t1 - t0) / 1000.0), 2),
            'mean_nps_active': round(mean_nps, 2), 'arc_share': round(arc_share, 3),
            'mixed_rate': round(mixed, 3), 'chord_rate': round(chord_rate, 2), 'peak2': round(peak2, 2)}


def main():
    charts = json.load(open(os.path.join(DATA, 'charts.json'), encoding='utf-8'))['charts']
    feats = {}
    for sid in sorted(os.listdir(AFF)):
        d = os.path.join(AFF, sid)
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.endswith('.aff'):
                continue
            diff = DIFF.get(fn[:-4])
            if not diff:
                continue
            try:
                f = chart_dims(*parse(os.path.join(d, fn)))
            except Exception as e:
                print('ERR', sid, fn, e, file=sys.stderr)
                continue
            if f:
                feats[(sid, diff)] = f

    bands = collections.defaultdict(list)
    for c in charts:
        key = (c['song_id'], c['difficulty'])
        if key in feats:
            bands[str(c['level'])].append(key)

    def lvkey(v):
        v = str(v)
        return (int(v.rstrip('+') or 0), v.endswith('+'))

    keys = sorted(bands, key=lvkey)

    def robust(vals):
        v = sorted(vals)
        m = len(v)
        med = v[m // 2] if m % 2 else (v[m // 2 - 1] + v[m // 2]) / 2.0
        dev = sorted(abs(x - med) for x in v)
        mad = dev[m // 2] if m % 2 else (dev[m // 2 - 1] + dev[m // 2]) / 2.0
        return med, max(1e-6, 1.4826 * mad)

    # 每个等级用它自己的全部谱面做稳健归一化（中位数 + 1.4826×MAD）；
    # 该等级样本 <8 或 MAD 退化时，借用相邻等级的标准（不合并样本）。
    stats = {}
    pool = {}
    for k in keys:
        pool[k] = {d: [feats[m]['raw'][d] for m in bands[k]] for d in DIMS}
    for idx, k in enumerate(keys):
        src = k
        if len(bands[k]) < 8:
            cands = [keys[j] for j in (idx - 1, idx + 1) if 0 <= j < len(keys)]
            src = max(cands, key=lambda x: len(bands[x])) if cands else k
        for d in DIMS:
            med, sc = robust(pool[src][d])
            if len(bands[k]) < 8 and sc <= 1e-5:
                med, sc = robust(pool[k][d])
            stats[(k, d)] = (med, sc)

    where = {m: k for k in keys for m in bands[k]}
    merged = {k: bands[k] for k in keys}

    cfp = os.path.join(DATA, 'chart_features.json')
    cf = json.load(open(cfp, encoding='utf-8')) if os.path.exists(cfp) else {}
    CKD = ['c_jack', 'c_multi', 'c_trill', 'c_triplet', 'c_scatter']
    cbands = collections.defaultdict(list)
    for c in charts:
        k = (c['song_id'], c['difficulty'])
        fv = (cf.get(c['song_id']) or {}).get(c['difficulty'])
        if fv and k in where and all(x in fv for x in CKD):
            cbands[where[k]].append((k, fv))

    def rank_pct(vals, v):
        if not vals:
            return 0.5
        lo = sum(1 for x in vals if x < v)
        return round(lo / max(1, len(vals) - 1), 3)

    cstat = {}
    for grp, items in cbands.items():
        for x in CKD:
            cstat[(grp, x)] = [fv[x] for _, fv in items]

    out = []
    for c in charts:
        key = (c['song_id'], c['difficulty'])
        f = feats.get(key)
        if not f:
            continue
        grp = where[key]
        zs = {d: round((f['raw'][d] - stats[(grp, d)][0]) / stats[(grp, d)][1], 2) for d in DIMS}
        dc = {d: round(max(1.0, min(12.5, c['constant'] + K * max(-1.9, min(1.9, zs[d])))), 1) for d in DIMS}
        label = max((('stamina', '底力'), ('reading', '读谱'), ('coordination', '协调'),
                     ('burst', '爆发'), ('stability', '稳定')), key=lambda kv: zs[kv[0]])[1]
        fv = (cf.get(c['song_id']) or {}).get(c['difficulty']) or {}
        cfg = {x: rank_pct(cstat.get((grp, x), []), fv[x]) for x in CKD if x in fv}
        out.append({'song_id': c['song_id'], 'difficulty': c['difficulty'], 'title': c['title'],
                    'config': cfg,
                    'constant': c['constant'], 'level': c['level'], 'pack': c.get('pack'),
                    'notes': c['notes'], 'duration_sec': c['duration_sec'],
                    'dims': {d: round(max(0.0, min(1.0, 0.5 + zs[d] / 4.0)), 3) for d in DIMS},
                    'z': zs, 'dim_consts': dc, 'label': label, 'raw': f['raw'],
                    'active_sec': f['active_sec'], 'longest_sec': f['longest_sec'],
                    'seg_n': f['seg_n'], 'active_ratio': f['active_ratio'],
                    'mean_nps_active': f['mean_nps_active'], 'arc_share': f['arc_share'],
                    'mixed_rate': f['mixed_rate'], 'chord_rate': f['chord_rate'], 'peak2': f['peak2']})

    out.sort(key=lambda r: -r['constant'])
    json.dump({'meta': {'k': K, 'seg_min_sec': MIN_SEG / 1000, 'bands': len(keys),
                        'charts': len(out)},
               'charts': out},
              open(os.path.join(DATA, 'dims.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
    print('charts', len(out), 'bands', len(merged))


if __name__ == '__main__':
    main()
