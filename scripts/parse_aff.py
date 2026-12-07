"""从 .aff 提取客观谱面特征。

口径说明（踩过的坑）：
  1. 破解客户端把一个天键弧线切成多段 arc()，段数随曲线形状变化，不能当物量。
  2. 一条「宽蛇」会写成两条同 (起,止) 的 arc()，只能算 1 个键。
  3. 天键点写成 arc(...)[arctap(t),...]，每个 arctap 是独立的重按键。
所以「可击打键数」按 hat = 地面单点 + 长条 + 天键点 + 弧线(按 (起,止) 去重) 估算。
实测与官方物量误差：inkar-usi 458/463、Grievous Lady 1293/1199、Testify 2401/2221，
系统性高约 8%，因此总量以 chartmeta 的官方物量为准，本文件的计数只用来算分布形状。
"""
import json, math, os, re, collections

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AFF = os.path.join(BASE, 'data', 'aff')
OUT = os.path.join(BASE, 'data', 'chart_features.json')
DIFF = {'0': 'PST', '1': 'PRS', '2': 'FTR', '3': 'BYD', '4': 'ETR', '5': 'INS'}

RE_TAP = re.compile(r'^\((\d+),(\d+)\);')
RE_HOLD = re.compile(r'^hold\((\d+),(\d+),(\d+)\);')
RE_ARC = re.compile(r'^arc\((\d+),(\d+),([\d.-]+),([\d.-]+),([a-z]+),([\d.]+),([\d.]+),(\d+),([a-z]+),(\w+)\)(?:\[([^\]]*)\])?;\s*$')
RE_AT = re.compile(r'arctap\((\d+)\)')
RE_TIMING = re.compile(r'^timing\((-?[\d.]+),([\d.]+),([\d.]+)\);')


def parse(path):
    taps, holds, arcs, timings = [], [], [], []
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            line = line.strip()
            if not line or line[0] == '-' or line.startswith('AudioOffset'):
                continue
            if line.startswith('('):
                m = RE_TAP.match(line)
                if m:
                    taps.append((int(m.group(1)), int(m.group(2))))
                continue
            if line.startswith('hold('):
                m = RE_HOLD.match(line)
                if m:
                    holds.append((int(m.group(1)), int(m.group(2))))
                continue
            if line.startswith('arc('):
                m = RE_ARC.match(line)
                if m:
                    arcs.append(dict(t0=int(m.group(1)), t1=int(m.group(2)),
                                     x0=float(m.group(3)), x1=float(m.group(4)),
                                     at=[int(x) for x in RE_AT.findall(m.group(11) or '')]))
                continue
            if line.startswith('timing('):
                m = RE_TIMING.match(line)
                if m:
                    timings.append((float(m.group(1)), float(m.group(2))))
    return taps, holds, arcs, timings



def _weighted_events(taps, holds, arcs, official):
    """把弧线按「官方物量 - 地面键数」的剩余量摊到它的时长上，返回 [(t_ms, w)]。

    官方物量不是对象计数（anokumene PST 412 个物件 vs 55 条弧线），
    所以弧线按时长权重参与密度，才不会把 PST/长蛇谱的密度算少一半。
    """
    ground = [(t, 1.0) for t, _ in taps] + [(t, 1.0) for t, _ in holds]
    ground += [(t, 1.0) for a in arcs for t in a['at']]
    groups = {}
    for a in arcs:
        groups.setdefault((a['t0'], a['t1']), a)
    span = sum(max(0, g['t1'] - g['t0']) for g in groups.values()) / 1000.0
    rest = max(0.0, float(official) - len(ground)) if official else 0.0
    ev = list(ground)
    if span > 0 and rest > 0:
        w = rest / span  # 每秒弧线的权重
        step = 50  # ms
        for g in groups.values():
            t0, t1 = g['t0'], g['t1']
            k = int((t1 - t0) / step) + 1
            if k <= 0:
                continue
            ww = w * step / 1000.0
            for i in range(k):
                ev.append((t0 + i * step, ww))
    return sorted(ev)


def _wpeak(events, win_ms):
    import bisect
    ts = [e[0] for e in events]
    pref = [0.0]
    for _, w in events:
        pref.append(pref[-1] + w)
    best, best_t = 0.0, 0
    for i, t in enumerate(ts):
        j = bisect.bisect_left(ts, t - win_ms)
        s = pref[i + 1] - pref[j]
        if s > best:
            best, best_t = s, t
    return best, best_t

def peak(times, win_ms):
    if not times:
        return 0.0, 0.0
    ts = sorted(times)
    best, j, bi = 0, 0, 0
    for i, t in enumerate(ts):
        while ts[j] <= t - win_ms:
            j += 1
        if i - j + 1 > best:
            best, bi = i - j + 1, ts[j]
    return best * 1000.0 / win_ms, bi / 1000.0



def _bpm_at(timings, t):
    b = 0.0
    for st, bp in timings:
        if st <= t:
            b = bp
        else:
            break
    return b or 120.0


def lane_of(x):
    return max(0, min(3, int(float(x) * 4)))


def sky_notes(arcs):
    """天键也带 lane：每条弧线（按 (t0,t1) 去重）起点算 1 键，每个 arctap 按时间在该弧上插值取轨道。"""
    out, seen = [], set()
    for a in arcs:
        key = (a['t0'], a['t1'])
        if key in seen:
            continue
        seen.add(key)
        out.append((a['t0'], lane_of(a['x0'])))
        span = max(1, a['t1'] - a['t0'])
        for t in a['at']:
            k = min(1.0, max(0.0, (t - a['t0']) / span))
            out.append((t, lane_of(a['x0'] + (a['x1'] - a['x0']) * k)))
    return out


def finger(lane_notes, timings, per_t):
    """配置指纹（0~1 的相对强度，不是绝对谱面强度）。全部用「当时 BPM」把秒换成拍。

    叠键 jack    = 同一轨道连续短间隔（≤0.34 拍）的键，成串 ≥4 个才算
    多押 multi   = 同一时刻 ≥2 键的键占比（单独记录，不当叠键用）
    交互 trill   = 十六分（≈0.25 拍）连续段里双轨交替
    三连 triplet = 十二分（≈0.333 拍）连续段
    散打 scatter = 非多押单点的平均跨轨位移
    """
    notes = sorted(lane_notes)
    n = len(notes)
    zero = {'c_jack': 0.0, 'c_multi': 0.0, 'c_trill': 0.0, 'c_triplet': 0.0, 'c_scatter': 0.0}
    if n < 8:
        return zero

    multi = sum(k for k in per_t.values() if k >= 2) / max(1, sum(per_t.values()))

    by_lane = collections.defaultdict(list)
    for t, l in notes:
        by_lane[l].append(t)
    jack_keys = 0
    for lane, ts in by_lane.items():
        run = 1
        for i in range(1, len(ts)):
            bpm = _bpm_at(timings, ts[i - 1])
            gap = (ts[i] - ts[i - 1]) / 1000.0 * bpm / 60.0
            if gap <= 0.34:
                run += 1
            else:
                if run >= 4:
                    jack_keys += run
                run = 1
        if run >= 4:
            jack_keys += run

    gaps = []
    for i in range(n - 1):
        t1, l1 = notes[i]
        t2, l2 = notes[i + 1]
        if t2 == t1:
            continue
        bpm = _bpm_at(timings, t1)
        g = (t2 - t1) / 1000.0 * bpm / 60.0
        gaps.append((g, l2 - l1, t1))

    def kind(g):
        if 0.17 <= g <= 0.31:
            return 's16'
        if 0.30 < g <= 0.40:
            return 'tri'
        if 0.42 <= g <= 0.60:
            return 'e8'
        return None

    trill_notes = 0
    trip_notes = 0
    i = 0
    while i < len(gaps) - 1:
        k = kind(gaps[i][0])
        if not k:
            i += 1
            continue
        j = i + 1
        while j < len(gaps) and kind(gaps[j][0]) == k:
            j += 1
        run = gaps[i:j]
        ln = len(run) + 1
        if k == 's16' and ln >= 6:
            signs = [1 if d > 0 else (-1 if d < 0 else 0) for _, d, _ in run]
            alt = 0
            for a, b in zip(signs, signs[1:]):
                if a and b and a == -b:
                    alt += 1
            if alt >= 0.6 * (len(signs) - 1):
                trill_notes += ln
        if k == 'tri' and ln >= 4:
            trip_notes += ln
        i = j

    jumps = [abs(d) for _, d, _ in gaps if d]
    mean_jump = sum(jumps) / len(jumps) if jumps else 0.0
    singles = sum(1 for t, k in per_t.items() if k == 1)

    return {
        'c_jack': round(jack_keys / n, 3),
        'c_multi': round(multi, 3),
        'c_trill': round(trill_notes / n, 3),
        'c_triplet': round(trip_notes / n, 3),
        'c_scatter': round(min(1.0, mean_jump / 2.6) * (singles / max(1, len(per_t))), 3),
    }

def features(taps, holds, arcs, timings, official=None):
    tap_t = [t for t, _ in taps]
    hold_t = [t for t, _ in holds]
    arctaps = [t for a in arcs for t in a['at']]
    groups = {}
    for a in arcs:
        groups.setdefault((a['t0'], a['t1']), a)
    arc_t0 = [g['t0'] for g in groups.values()]
    hit = tap_t + hold_t + arctaps + arc_t0         # 每个可击打键的时间
    if not hit:
        return None
    t0, t1 = min(hit), max(hit)
    dur = max(0.001, (t1 - t0) / 1000.0)

    if official:
        wev = _weighted_events(taps, holds, arcs, official)
        bins = collections.Counter()
        for t, w in wev:
            bins[int((t - t0) // 8000)] += w
        vals = [bins[i] / 8.0 for i in range(max(bins) + 1)]
        peak4, peak4_at = _wpeak(wev, 4000)
        peak1, _ = _wpeak(wev, 1000)
        hat = int(official)
    else:
        bins = collections.Counter(int((t - t0) // 8000) for t in hit)
        vals = [bins[i] / 8.0 for i in range(len(bins))]
        peak4, peak4_at = peak(hit, 4000)
        peak1, _ = peak(hit, 1000)
        hat = len(hit)
    mean = sum(vals) / len(vals)
    sd = (sum((v - mean) ** 2 for v in vals) / len(vals)) ** 0.5

    # 同刻多押：宽蛇只算 1 键（groups 已去重），同一时刻起手的多条弧线合起来也只算 1 个键，
    # 否则长蛇谱会被误判成多押谱。地面/天键点/长条照常各算 1。
    per_t = collections.Counter(tap_t + hold_t + arctaps)
    for t in set(arc_t0):
        per_t[t] += 1
    chord = collections.Counter()
    used = set()
    for t in sorted(per_t):
        if t in used:
            continue
        n = 0
        for dt in range(-6, 7):
            if t + dt in per_t:
                n += per_t[t + dt]
                used.add(t + dt)
        if n >= 2:
            chord[n] += 1

    lane_notes = [(t, l) for t, l in taps] + sky_notes(arcs)
    jump = 0
    pairs = 0
    sq = sorted(lane_notes)
    for a1, b1 in zip(sq, sq[1:]):
        if b1[0] - a1[0] <= 160:
            jump += abs(b1[1] - a1[1])
            pairs += 1
    jump_rate = round(jump / max(1.0, dur), 2)
    by_lane = collections.defaultdict(list)
    for t, l in sq:
        by_lane[l].append(t)
    jack = 0
    for ts in by_lane.values():
        run = 1
        for i in range(1, len(ts)):
            if ts[i] - ts[i - 1] <= 150:
                run += 1
            else:
                if run >= 3:
                    jack += run
                run = 1
        if run >= 3:
            jack += run
    jack_frac = round(jack / max(1, len(sq)), 3)

    bpms = sorted({round(b, 2) for _, b in timings}) or [0.0]
    ts_sorted = sorted(timings)
    seg_nps = []
    for i, (st, bpm) in enumerate(ts_sorted):
        en = ts_sorted[i + 1][0] if i + 1 < len(ts_sorted) else t1 + 1
        if en - st > 500:
            n = sum(1 for t in hit if st <= t < en)
            seg_nps.append(n / ((en - st) / 1000.0))

    return {
        'dur_sec': round(dur, 1),
        'taps': len(taps), 'holds': len(holds), 'arc_groups': len(groups), 'arctaps': len(arctaps),
        'notes_hat': hat,
        'nps_hat': round(hat / dur, 2),
        'peak4': round(peak4, 2), 'peak4_at': round(peak4_at, 1), 'peak1': round(peak1, 2),
        'dens_mean8': round(mean, 2), 'dens_sd8': round(sd, 2),
        'dens_cv': round(sd / mean, 3) if mean else 0.0,
        'high_sec': round(sum(8 for v in vals if v > 0.75 * max(vals)), 1) if vals and max(vals) else 0.0,
        'arc_ratio': round(len(groups) / hat, 3),
        'arctap_ratio': round(len(arctaps) / hat, 3),
        'hold_ratio': round(len(holds) / hat, 3),
        'chord2': chord[2], 'chord3': chord[3], 'chord4': sum(v for k, v in chord.items() if k >= 4),
        'chord_events': sum(chord.values()),
        'bpm_n': len(bpms), 'bpm_min': bpms[0], 'bpm_max': bpms[-1],
        'timing_n': len(timings),
        **finger(lane_notes, timings, per_t),
        'lane_n': len(lane_notes),
        'jump_rate': jump_rate, 'jack_frac': jack_frac, 'pairs_160': pairs,
        'bpm_seg_nps_sd': round((sum((x - sum(seg_nps) / len(seg_nps)) ** 2 for x in seg_nps) / len(seg_nps)) ** 0.5, 2) if len(seg_nps) > 1 else 0.0,
    }


def _official_notes():
    """(song_id, difficulty) -> 官方物量，用来给弧线定时长权重。"""
    path = os.path.join(BASE, "data", "charts.json")
    try:
        rows = json.load(open(path, encoding='utf-8'))['charts']
    except Exception:
        return {}
    return {(r['song_id'], r['difficulty']): r.get('notes') for r in rows}


def main():
    out = {}
    off = _official_notes()
    for sid in sorted(os.listdir(AFF)):
        d = os.path.join(AFF, sid)
        if not os.path.isdir(d):
            continue
        per = {}
        for fn in sorted(os.listdir(d)):
            if not fn.endswith('.aff'):
                continue
            diff = DIFF.get(fn[:-4])
            if not diff:
                continue
            f = features(*parse(os.path.join(d, fn)), official=off.get((sid, diff)))
            if f:
                per[diff] = f
        if per:
            out[sid] = per
    json.dump(out, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
    print('songs', len(out), 'charts', sum(len(v) for v in out.values()))


if __name__ == '__main__':
    main()
