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
from parse_aff import AFF, DIFF, parse, peak, sky_notes  # noqa: E402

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
    tap_l = sorted(taps)                      # (t, lane)，算位移和纵连要用
    hold_l = sorted(holds)
    taps = [t for t, _ in tap_l]
    holds = [t for t, _ in hold_l]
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

    # 位移：高密度段里，相邻两个地面键（<=160ms）换位的平均跨度 / 秒
    lane_notes = tap_l + sky_notes(arcs)        # 地面键 + 天键（弧起点/arctap），都带 lane
    seq = [(t_, l_) for t_, l_ in lane_notes if in_segs(t_)]
    jump = 0
    for (a_t, a_l), (b_t, b_l) in zip(seq, seq[1:]):
        if b_t - a_t <= 160:
            jump += abs(b_l - a_l)
    jump_rate = jump / max(1.0, active_sec)
    # 纵连：同轨 150ms 内连打的键数占比
    by_lane = collections.defaultdict(list)
    for t_, l_ in lane_notes:
        by_lane[l_].append(t_)
    jack = 0
    for arr in by_lane.values():
        for a_, b_ in zip(arr, arr[1:]):
            if b_ - a_ <= 150:
                jack += 1
    jack_frac = jack / max(1, len(lane_notes))
    active_ratio = active_sec / max(0.001, (t1 - t0) / 1000.0)

    uni = 1.0
    if len(act_dens) > 2 and statistics.mean(act_dens) > 0:
        uni = max(0.0, 1.0 - statistics.pstdev(act_dens) / statistics.mean(act_dens))

    raw = {
        'stamina': mean_nps * (0.55 + 0.45 * active_ratio) * (active_sec / 60.0) ** 0.30 + 4.0 * hi_frac,
        # 读谱 = 眼睛要处理的东西：变速 + 蛇键混搭 + 少量蛇（视觉复杂度）
        'reading': min(4.0, len(timings) / 5.0) * 3.0 + mixed * 2.0,
        # 协调 = 两只手做不同的事：蛇（含蛇键）+ 混搭 + 多押
        'coordination': arc_share * 14.0 + mixed * 4.0 + chord_rate * 4.0,
        'burst': peak2 * (1.0 + 0.6 * jack_frac) + 10.0 * jump_rate,   # 峰值 + 纵连 + 位移
        'stability': (active_sec / 60.0) * (0.5 + uni),
    }
    return {'raw': {k: round(v, 3) for k, v in raw.items()},
            'active_sec': round(active_sec, 1), 'longest_sec': round(longest, 1),
            'seg_n': len(segs), 'active_ratio': round(active_sec / max(0.001, (t1 - t0) / 1000.0), 2),
            'mean_nps_active': round(mean_nps, 2), 'arc_share': round(arc_share, 3),
            'mixed_rate': round(mixed, 3), 'chord_rate': round(chord_rate, 2), 'peak2': round(peak2, 2),
            'jump_rate': round(jump_rate, 2), 'jack_frac': round(jack_frac, 3),
            'active_ratio': round(active_ratio, 2)}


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
    const_of = {}
    for c in charts:
        key = (c['song_id'], c['difficulty'])
        if key in feats:
            bands[str(c['level'])].append(key)
            const_of[key] = c['constant']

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

    # 归一化：对官方定数做一次全局线性回归（raw ≈ a*const + b），取残差再按 MAD 标准化。
    # 理由：raw 和定数相关 r≈0.9，按等级段内排名等于把「整体难度」和「维度倾向」混在一起，
    # 段内只差 0.3 定数时基本全是噪声（实测和社区标签吻合度只有随机水平）。
    stats = {}
    pool = {}
    for k in keys:
        pool[k] = {d: [feats[m]['raw'][d] for m in bands[k]] for d in DIMS}

    def fit(vals, xs):
        n = len(vals)
        mx = sum(xs) / n
        my = sum(vals) / n
        sxx = sum((x - mx) ** 2 for x in xs) or 1e-9
        sxy = sum((x - mx) * (y - my) for x, y in zip(xs, vals))
        a = sxy / sxx
        return a, my - a * mx

    allkeys = [m for k in keys for m in bands[k]]
    for d in DIMS:
        xs = [const_of[m] for m in allkeys]
        ys = [feats[m]['raw'][d] for m in allkeys]
        a, b = fit(ys, xs)
        res = [y - (a * x + b) for x, y in zip(xs, ys)]
        med = statistics.median(res)
        mad = statistics.median([abs(r - med) for r in res]) or 1e-6
        stats[d] = (a, b, 1.4826 * mad)
    print('regression', {d: (round(stats[d][0], 4), round(stats[d][1], 3), round(stats[d][2], 4)) for d in DIMS})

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
        if not vals or len(vals) <= 1:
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
        # 用「同等级全部谱面」里的排名做归一化：抗偏态、抗零膨胀，比 z 分数稳。
        # pct=0 → z=-2，pct=0.5 → z=0，pct=1 → z=+2，再截断 ±1.9。
        zs = {}
        for d in DIMS:
            a, b, sc = stats[d]
            r = f['raw'][d] - (a * c['constant'] + b)
            zs[d] = round(max(-1.9, min(1.9, r / sc)), 2)
        dc = {d: round(max(1.0, min(12.5, c['constant'] + K * zs[d])), 1) for d in DIMS}
        # 一个谱的难点可以复合：明显高于自身定数的维度都列出来（最多 3 个）
        names = (('stamina', '底力'), ('reading', '读谱'), ('coordination', '协调'),
                 ('burst', '爆发'), ('stability', '稳定'))
        up = sorted([(zs[d], cn) for d, cn in names if zs[d] >= 0.45], reverse=True)
        if not up:
            up = [max([(zs[d], cn) for d, cn in names])]
        label = '·'.join(cn for _, cn in up[:3])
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
                    'mixed_rate': f['mixed_rate'], 'chord_rate': f['chord_rate'], 'peak2': f['peak2'],
                    'jump_rate': f.get('jump_rate'), 'jack_frac': f.get('jack_frac'),
                    'active_ratio': f.get('active_ratio')})

    out.sort(key=lambda r: -r['constant'])
    json.dump({'meta': {'k': K, 'seg_min_sec': MIN_SEG / 1000, 'bands': len(keys),
                        'charts': len(out)},
               'charts': out},
              open(os.path.join(DATA, 'dims.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
    print('charts', len(out), 'bands', len(merged))


if __name__ == '__main__':
    main()
