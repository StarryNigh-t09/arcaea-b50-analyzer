"""b50 → 练习/推分建议（基于维度定数 + 已购曲包）

用法：
  python scripts/recommend2.py --b50 data/b50.json --html data/report.html

模型：
  1. 每个维度用「该维度上打得好的成绩」估玩家能力：
     ability[d] = Σ ptt_i · dims_i[d]² / Σ dims_i[d]²
  2. 谱面需求用维度定数 dim_consts[d]（官方定数 ± 本等级带内相对强弱）。
  3. 谱面「适配偏差」off = Σ w_d · (ability[d] − dim_const_d)，
     w_d 由「该谱在这个维度上比同难度平均难多少」决定。
     再用玩家自己 b50 的 (ptt−定数) 做一次线性校准，得到 E_ptt = 定数 + s·off + b。
  4. 推分：b50 里离下一个分数节点最近、且收益进得了 Best30 的谱。
  5. 练习：已购曲包里没打过的谱，E_ptt 在舒适线附近，且命中弱项维度。
"""
import argparse
import json
import re
import os
import statistics
import sys

BASE = os.environ.get('ARCAEA_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, 'lib'))
from ptt import single_ptt, score_for_ptt  # noqa: E402
import packs as pack_lib  # noqa: E402

D = lambda *p: os.path.join(BASE, 'data', *p)
DIM_CN = {'stamina': '底力', 'reading': '读谱', 'coordination': '协调', 'burst': '爆发'}
DIMS = list(DIM_CN)
BREAKS = [9_500_000, 9_800_000, 9_900_000, 9_950_000, 10_000_000]
STATUS_CN = {'PM': 'PM', 'FR': 'FR', 'EX+': 'EX+', 'EX': 'EX', 'AA': 'AA', 'TC': 'TC', 'TL': 'TL'}
TAG_CN = {'stamina': '底力', 'reading': '读谱', 'coordination': '协调', 'burst': '爆发',
          'consistency': '稳定', 'tech': '技巧', 'trill': '交互', 'jack': '纵连', 'chord': '多押',
          'arc': '蛇', 'cross': '反手/骗手', 'jump': '位移', 'speedchange': '变速',
          'burst_run': '散点爆发', 'personal_diff': '个人差', 'underscore': '虚低',
          'overscore': '虚高', 'farm': '推分向', 'anti_farm': '难推分'}


def load():
    with open(D('chart_profiles.json'), encoding='utf-8') as fh:
        prof = json.load(fh)['charts']
    by_id = {(p['song_id'], p['difficulty']): p for p in prof}
    by_title = {}
    for p in prof:
        for n in [p['title']] + (p['aliases'] or []):
            by_title.setdefault(n.lower(), []).append(p)
    return prof, by_id, by_title


def resolve(e, by_id, by_title):
    if e.get('synthetic'):
        return {'song_id': None, 'title': e.get('title') or '未知谱', 'difficulty': e.get('difficulty'),
                'constant': e.get('constant'), 'level': None, 'notes': None, 'pack': None,
                'pack_name': None, 'dims': None, 'dim_consts': None, 'dim_label': None,
                'tags': [], 'aliases': [], 'synthetic': True}
    k = (e.get('song_id'), e.get('difficulty'))
    if k in by_id:
        return by_id[k]
    nm = (e.get('title') or e.get('song_id') or '').lower()
    c = by_title.get(nm) or []
    if e.get('difficulty'):
        c = [x for x in c if x['difficulty'] == e['difficulty']] or c
    return c[0] if c else None


def linfit(xs, ys):
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den < 1e-9:
        return 1.0, my
    s = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den
    return s, my - s * mx


def analyse(b50, owned_extra=None, ptt_override=None, excluded_packs=None):
    prof, by_id, by_title = load()
    pack_names = pack_lib.display_names(prof)
    for p in prof:
        if p.get('pack'):
            p['pack_display'] = pack_names.get(p['pack']) or p.get('pack_name') or p['pack']
    entries = []
    for e in (b50.get('best') or []) + (b50.get('recent') or []):
        p = resolve(e, by_id, by_title)
        if not p or not e.get('score'):
            continue
        ptt = single_ptt(p['constant'], int(e['score']), e.get('status') or 'TC')
        entries.append({'p': p, 'score': int(e['score']), 'status': e.get('status') or 'TC', 'ptt': ptt,
                        'in_best': e in (b50.get('best') or [])})
    if not entries:
        raise SystemExit('b50 里一条都没解析出来')
    best = sorted([e for e in entries if e['in_best']], key=lambda x: -x['ptt'])[:50]
    for e in entries:                      # 真正进了 B50 的才算
        e['in_b50'] = e in best
    pts = [e['ptt'] for e in best]
    top, rest = pts[:10], pts[10:]
    denom = 2 * len(top) + len(rest)
    b50_val = (2 * sum(top) + sum(rest)) / denom if denom else 0.0
    poster_ptt = (b50.get('player') or {}).get('ptt')
    # 海报的 PTT 是游戏内真值，优先用；海报没有这个字段就按算出来的 B50 兜底
    overall = ptt_override or (poster_ptt or b50_val)
    synthetic = [e for e in best if e['p'].get('synthetic')]

    # 1) 四维能力：看「打这些维度吃重的谱时，比定数多拿了多少」，再扣掉个人平均
    resid = [e['ptt'] - e['p']['constant'] for e in best]
    r_mean = sum(resid) / len(resid)
    ability = {}
    for d in DIMS:
        num = den = 0.0
        for e in best:
            dm = e['p'].get('dims')
            if not dm:
                continue
            w = dm[d] ** 4
            num += (e['ptt'] - e['p']['constant']) * w
            den += w
        ability[d] = overall + 2.0 * ((num / den if den else r_mean) - r_mean)
    weak = sorted(DIMS, key=lambda d: ability[d] - overall)

    # 2) 多维拟合：用四维差距预测「单曲 ptt - 定数」
    import numpy as _np
    X, Y = [], []
    for e in best:
        dc = e['p'].get('dim_consts')
        if not dc:
            continue
        X.append([1.0] + [ability[d] - dc[d] for d in DIMS])
        Y.append(e['ptt'] - e['p']['constant'])
    coef = None
    if len(X) >= 6:
        A = _np.array(X, float)
        yv = _np.array(Y, float)
        lam = 0.05
        reg = lam * _np.eye(A.shape[1])
        reg[0, 0] = 0.0
        coef = _np.linalg.solve(A.T @ A + reg, A.T @ yv)

    def est(p):
        dc = p.get('dim_consts')
        if not dc:
            return None
        if coef is not None:
            x = [1.0] + [ability[d] - dc[d] for d in DIMS]
            return p['constant'] + float(_np.dot(coef, x))
        w = {d: max(0.0, dc[d] - p['constant'] + 0.2) for d in DIMS}
        tot = sum(w.values()) or 1.0
        off = sum(w[d] / tot * (ability[d] - dc[d]) for d in DIMS)
        return p['constant'] + off

    # 3) 已购曲包 = b50 里出现过的包
    owned = {}
    for e in entries:
        owned.setdefault(e['p'].get('pack') or '?', []).append(e['p']['title'])
    # single（单曲）不是曲包，'?' 是合成/未识别谱；都不计入已确认曲包。
    owned.pop('single', None)
    owned.pop('?', None)
    # 手动补充已购曲包（用户在页面上填的包名，或 data/owned_packs.json）
    id2name = pack_names
    manual = []
    for raw in (owned_extra or []):
        for pid in pack_lib.resolve([raw], profiles=prof):
            if pid not in owned:
                owned.setdefault(pid, [])
                manual.append(pid)
    # 被玩家排除的曲包（借号/活动误入等）：从 owned 里剔除，后续推荐/练习都看不到
    if excluded_packs:
        excl = set()
        raw_excl = [excluded_packs] if isinstance(excluded_packs, str) else (excluded_packs or [])
        for raw in raw_excl:
            if not str(raw or '').strip():
                continue
            found = pack_lib.resolve([raw], profiles=prof)
            if found:
                excl.update(found)
            else:
                excl.add(str(raw).strip())
        owned = {k: v for k, v in owned.items() if k not in excl}
    played = {(e['p']['song_id'], e['p']['difficulty']) for e in entries}

    comfort = int(overall * 10) / 10.0
    overall_c = comfort

    # 4) 推分：先把你的 PTT 逆运算成「打 9,800,000 时对应的定数」，再上下 0.5 找歌。
    #    9,800,000 的单曲 ptt = 定数 + 1.2，所以 c* = PTT − 1.2。
    #    给出的谱要么是没打过（模型估能 9.8M），要么是 b50 里已经打过但分数还低的。
    def total(ptts):
        s_ = sorted(ptts, reverse=True)
        top, rest = s_[:10], s_[10:]
        return (2 * sum(top) + sum(rest)) / (2 * len(top) + len(rest))

    def after_replace(ptts, i, v):
        return total(ptts[:i] + [v] + ptts[i + 1:])

    def after_add(ptts, v):
        """新成绩进 B50：只有比末位高才进得去，挤掉最后一名。"""
        s_ = sorted(ptts, reverse=True)
        if len(s_) >= 50 and v <= s_[49]:
            return total(s_)
        s_ = (s_[:49] + [v]) if len(s_) >= 50 else (s_ + [v])
        return total(s_)

    # 目标分档：9.70 起每 5 万分一档，到 10.00（PM）为止。
    NODES = [9_700_000 + 50_000 * i for i in range(5)]   # 只到 9.90M：9.95M 以上难推、收益低
    base = [e['ptt'] for e in best]
    base_total = total(base)
    mean_ability = sum(ability.values()) / len(ability)
    c_star = overall - 1.2
    lo, hi = round(c_star - 0.5, 1), round(c_star + 0.5, 1)

    # 预测区间：拿 b50 上「预测 − 实际」的残差分位数，比拍一个固定值靠谱
    res = []
    for e in best:
        if not e['p'].get('dims'):
            continue
        ep = est(e['p'])
        if ep is not None:
            res.append(ep - e['ptt'])
    if len(res) >= 8:
        res.sort()
        q10 = res[max(0, int(round(0.1 * (len(res) - 1))))]
        q90 = res[min(len(res) - 1, int(round(0.9 * (len(res) - 1))))]
    else:
        q10, q90 = -0.25, 0.25

    def emphasis(p):
        """谱面把难度押在哪些维度上，再乘你各维度的相对强弱：>0 说明它吃的正好是你的强项"""
        return {d: (p['dim_consts'][d] - p['constant']) * (ability[d] - mean_ability) for d in DIMS}

    by_key = {(e['p']['song_id'], e['p']['difficulty']): e for e in best}

    def make_row(p, node, em, md):
        """给定目标分，算这一版能拿多少总分。拿不到正收益就返回 None。"""
        c = p['constant']
        tp = single_ptt(c, node, 'TC')
        key = (p['song_id'], p['difficulty'])
        row = {'p': p, 'node': node, 'target_ptt': tp, 'fit': round(em[md], 3), 'match': md,
               'gaps': {d: round(p['dim_consts'][d] - ability[d], 2) for d in DIMS}}
        if key in by_key:
            e = by_key[key]
            if e['score'] >= node or e['ptt'] >= tp:
                return None
            i = best.index(e)
            row.update(kind='lift', now=e['score'], now_ptt=e['ptt'], est=tp,
                       dtot=after_replace(base, i, tp) - base_total, conf='已打过')
        elif key in played:
            return None
        else:
            ep = est(p)
            if ep is None:
                return None
            lo_e, hi_e = ep + q10, ep + q90
            row.update(kind='new', now=None, now_ptt=None, est=ep, est_lo=lo_e, est_hi=hi_e,
                       conf=('较稳' if lo_e >= tp else ('挑战' if hi_e < tp else '不确定')),
                       dtot=after_add(base, tp) - base_total)
        return row

    def coverage(p):
        """面板覆盖：你有几维的实力压得住这张谱（ability >= 维度定数）。"""
        return sum(1 for d in DIMS if ability[d] >= p['dim_consts'][d])

    def margin(p):
        """富余度：平均比这张谱的要求高多少。覆盖数量在低定数谱上全是 4，
        真正能分档的是富余度。"""
        return sum(ability[d] - p['dim_consts'][d] for d in DIMS) / len(DIMS)

    def typical_score(c):
        """你自己在同定数谱上的常见分数（±0.2 内取中位），用来定「往上够一档」的起点。"""
        s = sorted(e['score'] for e in best if abs(e['p']['constant'] - c) <= 0.2)
        if len(s) >= 3:
            return s[len(s) // 2]
        if len(s) == 1:
            return s[0]
        return None

    def target_for(p):
        """目标分 = 你在同定数谱上的常见分，往上挪一档（0.05M），落到 9.70~10.00 的网格上。
        这样会按定数分出 9.75 / 9.80 / 9.85 / 9.90 几档，不再是清一色 9.90。
        富余 < 0（谱面比你强）或已经在 9.95M 以上，就不推。
        """
        cov = coverage(p)
        key = (p['song_id'], p['difficulty'])
        if margin(p) < 0:
            return None, cov
        cur = by_key[key]['score'] if key in by_key else None
        if cur is not None and cur >= 9_950_000:
            return None, cov
        base = typical_score(p['constant'])
        if base is None:
            base = cur if cur is not None else 9_700_000
        want = base + 50_000
        node = next((n for n in NODES if n >= want), None)
        if node is None:
            return None, cov
        if cur is not None and node <= cur:
            node = next((n for n in NODES if n > cur), None)
            if node is None:
                return None, cov
        return node, cov

    def pick(p, em, md):
        node, cov = target_for(p)
        if node is None:
            return None
        row = make_row(p, node, em, md)
        if row:
            row['cov'] = cov
        if row and row['dtot'] > 0:
            return row
        return None

    pushes = []
    for p in prof:
        if not p.get('dims'):
            continue
        if (p.get('pack') or '?') not in owned or p.get('pack') == 'single':
            continue
        c = p['constant']
        if c < lo or c > hi:
            continue
        em = emphasis(p)
        md = max(em, key=lambda d: em[d])
        row = pick(p, em, md)
        if row:
            pushes.append(row)
    LAB = {'已打过': 0, '较稳': 0, '不确定': 1, '挑战': 2}
    # BYD 谱配置不常规、还要解锁：排序打 0.55 折扣，并且最多留 3 条
    for r in pushes:
        r['byd'] = r['p']['difficulty'] == 'BYD'
        r['rank'] = r['dtot'] * (0.55 if r['byd'] else 1.0)
    pushes.sort(key=lambda x: (LAB.get(x.get('conf'), 3), -x['rank']))
    kept, nbyd = [], 0
    for r in pushes:
        if r['byd']:
            if nbyd >= 3:
                continue
            nbyd += 1
        kept.append(r)
    pushes = kept

    avg_const = sum(e['p']['constant'] for e in best) / len(best)

    # 5a) 练习：弱项吃重、定数明显低于你的水准
    tgt, sec = weak[0], weak[1]
    prac = []
    for p in prof:
        if (p['song_id'], p['difficulty']) in played or not p.get('dims'):
            continue
        if (p.get('pack') or '?') not in owned or p.get('pack') == 'single':
            continue
        c = p['constant']
        if c > comfort - 0.05 or c < comfort - 1.8:
            continue
        e = est(p)
        if e is None or e > overall:
            continue
        dc = p['dim_consts']
        # 主练维度按「这张谱自己把难度压在哪儿」定，不是你全场最弱的那一维。
        # 这样蛇谱就标协调/读谱，不会一律标成爆发。
        focus = max(DIMS, key=lambda d: dc[d] - c)
        emph = dc[focus] - c
        if emph < 0.04:
            continue
        if focus not in weak[:2]:                    # 只练你最弱的两维，别的先不管
            continue
        others = [dc[d] - c for d in DIMS if d != focus]
        if sum(others) / len(others) > 0.12:
            continue
        sec2 = max((dc[d] - c) for d in DIMS if d != focus)
        value = 2.2 * emph + 0.8 * sec2 + 0.5 * (comfort - c)
        if p['difficulty'] == 'BYD':      # BYD 配置不常规、还要解锁，往后排
            value *= 0.6
        prac.append({'p': p, 'est': e, 'hit': emph, 'value': value,
                     'focus': focus, 'margin': -sum(others) / len(others)})
    prac.sort(key=lambda x: -x['value'])
    practices = prac[:10]
    if len(practices) < 4:
        have = {(x['p']['song_id'], x['p']['difficulty']) for x in practices}
        cons = []
        for e in best:
            p = e['p']
            if p.get('synthetic') or not p.get('dims'):
                continue
            if (p['song_id'], p['difficulty']) in have:
                continue
            if e['ptt'] - p['constant'] > 1.45:
                continue
            fcs = max(DIMS, key=lambda d: p['dim_consts'][d] - p['constant'])
            emph = p['dim_consts'][fcs] - p['constant']
            if emph < 0.05:
                continue
            cons.append({'p': p, 'est': e['ptt'], 'hit': emph, 'value': emph, 'focus': fcs,
                         'margin': 0.0, 'replay': True})
        cons.sort(key=lambda x: -x['value'])
        practices += cons[:6]

    # 5b) 按配置推荐：叠键 / 散打 / 三连 / 交互
    CONF = [('c_jack', '叠键'), ('c_scatter', '散打'), ('c_triplet', '三连音'), ('c_trill', '交互')]
    by_config = []
    for key, label in CONF:
        cand = []
        for p in prof:
            if (p['song_id'], p['difficulty']) in played or not p.get('config'):
                continue
            if (p.get('pack') or '?') not in owned or p.get('pack') == 'single':
                continue
            c = p['constant']
            if c > comfort + 0.3 or c < comfort - 1.2:
                continue
            v = p['config'].get(key, 0)
            if v < 0.75:
                continue
            cand.append({'p': p, 'score': v, 'est': est(p),
                         'sortv': v * (0.6 if p['difficulty'] == 'BYD' else 1.0)})
        cand.sort(key=lambda x: (-x['sortv'], -(x['est'] or 0)))
        by_config.append({'key': key, 'label': label, 'items': cand[:3]})

    # 6) 曲包建议：每个已购包里能练的谱数量与平均价值
    pack_stat = {}
    for c in prac + pushes:
        pk = c['p'].get('pack') or '?'
        st = pack_stat.setdefault(pk, {'n': 0, 'best': None, 'sum': 0.0})
        st['n'] += 1
        val = c.get('value', c.get('dtot', 0) * 100)
        st['sum'] += val
        if st['best'] is None or val > st['best'].get('value', st['best'].get('dtot', 0) * 100):
            st['best'] = c
    packs = [{'pack': k, 'pack_name': (v['best']['p'].get('pack_display') if v['best'] else id2name.get(k, k)),
              'n': v['n'], 'avg': v['sum'] / v['n'], 'best': v['best']}
             for k, v in pack_stat.items()]
    packs.sort(key=lambda x: -x['n'] * 0.5 - x['avg'])

    return {'overall': overall, 'b50': b50_val, 'ability': ability, 'weak': weak,
            'entries': entries, 'pushes': pushes, 'practices': practices,
            'challenges': [], 'by_config': by_config,
            'comfort': comfort, 'avg_const': avg_const, 'packs': packs, 'c_star': c_star,
            'owned': {k: v for k, v in owned.items()}, 'manual_packs': manual,
            'owned_pack_names': sorted({id2name.get(k, k) for k in owned
                                        if k and k not in ('?', 'single')})}


def fmt(n):
    return f"{n:,}"


CHART_COLORS = {'ptt': '#e8c56a', 'stamina': '#7fd8ff', 'burst': '#ff9a76',
                'reading': '#b6a4ff', 'coordination': '#8fe3a8'}


def chart_svg(history):
    """把历史记录画成一张折线图：PTT + 四维，共五条线。"""
    rows = [r for r in (history or []) if r.get('ptt') is not None]
    if not rows:
        return '<div class="sub" style="padding:14px 4px">还没有历史记录，这次分析会作为第一笔。</div>'
    series = [('ptt', 'PTT', lambda r: r.get('ptt'))]
    for d in DIMS:
        series.append((d, DIM_CN[d], (lambda dd: (lambda r: (r.get('dims') or {}).get(dd)))(d)))
    vals = [v for _, _, get in series for v in (get(r) for r in rows) if v is not None]
    if not vals:
        return ''
    lo, hi = min(vals), max(vals)
    pad = max(0.12, (hi - lo) * 0.18)
    lo, hi = lo - pad, hi + pad
    W, H = 1000, 300
    L, R, T, B = 46, 14, 16, 30
    n = len(rows)
    step = (W - L - R) / max(1, n - 1) if n > 1 else 0

    def X(i):
        return L + (step * i if n > 1 else (W - L - R) / 2)

    def Y(v):
        return T + (hi - v) / (hi - lo) * (H - T - B)

    grid = ''
    for k in range(4):
        v = lo + (hi - lo) * k / 3
        y = Y(v)
        grid += ('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="#262a38"/>'
                 '<text x="%d" y="%.1f" fill="#8b90a3" font-size="11" text-anchor="end">%.1f</text>'
                 % (L, y, W - R, y, L - 8, y + 4, v))
    labels = ''
    allow = max(1, n // 6)
    for i, r in enumerate(rows):
        if i % allow and i != n - 1:
            continue
        labels += ('<text x="%.1f" y="%d" fill="#8b90a3" font-size="11" text-anchor="middle">%s</text>'
                   % (X(i), H - 8, str(r.get('ts', ''))[5:10]))
    lines, dots, legend = [], [], []
    for key, name, get in series:
        pts = [(X(i), Y(get(r))) for i, r in enumerate(rows) if get(r) is not None]
        if not pts:
            continue
        col = CHART_COLORS[key]
        w = 3 if key == 'ptt' else 1.8
        if len(pts) > 1:
            lines.append('<polyline fill="none" stroke="%s" stroke-width="%.1f" '
                         'stroke-linejoin="round" points="%s"/>'
                         % (col, w, ' '.join('%.1f,%.1f' % (x, y) for x, y in pts)))
        for x, y in pts:
            dots.append('<circle cx="%.1f" cy="%.1f" r="%.1f" fill="%s"/>'
                        % (x, y, 2.6 if key == 'ptt' else 2, col))
        legend.append('<span style="display:inline-flex;align-items:center;gap:6px;margin-right:16px">'
                      '<i style="width:14px;height:3px;background:%s;display:inline-block"></i>%s</span>'
                      % (col, name))
    return ('<div style="margin:2px 0 10px;font-size:12px;color:#cfd3e6">%s</div>'
            '<svg viewBox="0 0 %d %d" style="width:100%%;height:auto">%s%s%s%s</svg>'
            '<div class="sub" style="font-size:12px">共 %d 次记录 · 最后更新 %s</div>'
            % (''.join(legend), W, H, grid, labels, ''.join(lines), ''.join(dots),
               n, str(rows[-1].get('ts', ''))[:16].replace('T', ' ')))


def html(rep, b50, src_img, history=None):
    A = rep['ability']
    ov = rep['overall']
    history = history or []

    def bar(v, lo, hi):
        w = max(2, min(100, (v - lo) / (hi - lo) * 100))
        return f'<div class="bar"><i style="width:{w:.0f}%"></i></div>'

    dims_html = ''
    for d in sorted(DIMS, key=lambda x: -A[x]):
        rel = A[d] - ov
        cls = 'weak' if rel < -0.05 else ('strong' if rel > 0.05 else '')
        dims_html += f'''<div class="dimrow {cls}">
          <div class="dn">{DIM_CN[d]}</div>
          <div class="dv">{A[d]:.2f}</div>
          <div class="dd">{rel:+.2f}</div></div>'''

    push_rows = ''
    groups = {}
    for x in rep['pushes']:
        groups.setdefault(x['node'], []).append(x)
    shown = 0
    for node in sorted(groups):
        if shown >= 20:
            break
        rows = groups[node][:4]
        push_rows += (f'<tr><td colspan="9" class="tier">目标 {fmt(node)} · '
                      f'{len(groups[node])} 首里挑 {len(rows)} 首</td></tr>')
        for x in rows:
            p = x['p']
            if x.get('now'):
                now = fmt(x['now'])
            else:
                now = '<span class="tag new">未打</span>'
            if x.get('kind') == 'new':
                estc = f"{x['est']:.2f} <span class=\"dim\">({x['est_lo']:.2f}~{x['est_hi']:.2f})</span>"
                conf = x.get('conf', '')
                cls = {'较稳': 'ok', '不确定': 'mid', '挑战': 'bad'}.get(conf, 'mid')
                conf = f'<span class="{cls}">{conf}</span>'
            else:
                estc = f"{x['est']:.2f}"
                conf = '<span class="dim">已打过</span>'
            push_rows += f'''<tr><td>{p['title']}</td><td>{p['difficulty']} {p['constant']}</td>
        <td>{now}</td><td>{fmt(x['node'])}</td><td>{estc}</td><td>{conf}</td><td class="up">+{x['dtot']:.4f}</td>
        <td>{DIM_CN.get(x['match'], x['match'])}</td><td>{p.get('pack_display') or p.get('pack_name') or ''}</td></tr>'''
            shown += 1

    prac_rows = ''
    for c in rep['practices'][:10]:
        x = c['p']
        dc = x['dim_consts']
        tags = ' '.join(TAG_CN.get(t['tag'], t['tag']) for t in (x['tags'] or [])[:4])
        fd = c['focus']
        kind = '<span class="tag">巩固</span>' if c.get('replay') else '<span class="tag new">新谱</span>'
        prac_rows += f'''<tr><td>{kind} {x['title']}</td><td>{x['difficulty']} {x['constant']}</td>
        <td>主练 <b>{DIM_CN[fd]}</b> {dc[fd]}（你 {A[fd]:.2f}）</td>
        <td>{tags or '—'}</td><td>{x.get('pack_display') or x.get('pack_name') or ''}</td></tr>'''

    cfg_html = ''
    for g in rep.get('by_config', []):
        rows = ''
        for it in g['items']:
            p = it['p']
            rows += f'''<tr><td>{p['title']}</td><td>{p['difficulty']} {p['constant']}</td>
            <td class="up">{it['score']:.2f}</td><td>{p.get('pack_display') or p.get('pack_name') or ''}</td></tr>'''
        cfg_html += (f'<div class="card" style="margin-bottom:12px"><div class="sub" '
                     f'style="margin-bottom:6px">{g["label"]}</div><table><tr><th>曲目</th>'
                     f'<th>难度</th><th>该配置强度</th><th>曲包</th></tr>'
                     f'{rows or "<tr><td colspan=4>没有合适的</td></tr>"}</table></div>')

    pack_rows = ''
    for p in rep['packs'][:6]:
        b = p['best']
        pack_rows += f'''<tr><td>{p['pack_name'] or p['pack']}</td><td>{p['n']}</td>
        <td>{b['p']['title'] if b else ''} {b['p']['difficulty'] if b else ''} {b['p']['constant'] if b else ''}</td></tr>'''

    unresolved = b50.get('unresolved') or []
    warn = ''
    if unresolved:
        parts = []
        for u in unresolved:
            nm = (u.get('title') or '').strip() or f"未知谱 #{u.get('idx'):02d}"
            lv = f"{u.get('difficulty') or ''} {u.get('constant') or ''}".strip()
            parts.append(f"{nm}{(' · ' + lv) if lv else ''}")
        warn = ('<div class="warn">海报里有 %d 张本地曲库（v7.3.1）里没有，用 OCR 到的字样命名并跳过：'
                '%s —— 没有维度数据，只计入 PTT，不参与推荐/练习。</div>'
                % (len(unresolved), '、'.join(parts)))

    owned_names = rep.get('owned_pack_names') or sorted({
        (e['p'].get('pack_display') or e['p'].get('pack_name') or e['p'].get('pack')) for e in rep['entries']
        if (e['p'].get('pack_display') or e['p'].get('pack_name') or e['p'].get('pack'))})
    return f'''<!doctype html><html lang="zh"><meta charset="utf-8">
<title>Arcaea b50 分析</title>
<style>
:root{{--bg:#0e0f14;--card:#171923;--line:#262a38;--fg:#e6e8f0;--mut:#8b90a3;--accent:#7c5cff;--up:#4ade80;--weak:#f87171}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--fg);font:14px/1.6 -apple-system,"Segoe UI",system-ui,"Microsoft YaHei",sans-serif;padding:28px}}
.wrap{{max-width:1080px;margin:0 auto}}
h1{{font-size:22px;margin:0 0 4px}} h2{{font-size:16px;margin:26px 0 10px;color:#cfd3e6}}
.sub{{color:var(--mut);font-size:13px}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-top:18px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px}}
.big{{font-size:34px;font-weight:600;letter-spacing:.5px}}
.dimrow{{display:grid;grid-template-columns:64px 56px 60px 1fr;align-items:center;gap:8px;padding:5px 0;border-bottom:1px dashed var(--line)}}
.dimrow:last-child{{border:none}} .dn{{color:var(--mut)}} .dv{{font-weight:600}}
.dd{{font-size:12px;color:var(--mut)}} .dimrow.weak .dv{{color:var(--weak)}} .dimrow.strong .dv{{color:var(--up)}}
table{{width:100%;border-collapse:collapse}} th,td{{text-align:left;padding:8px 6px;border-bottom:1px solid var(--line);font-size:13px}}
th{{color:var(--mut);font-weight:500}}
.tag{{font-size:11px;padding:1px 5px;border-radius:5px;background:#2b2f42;color:#9fa6c0}}
.tag.new{{background:#233042;color:#7fb0ff}} td.up{{color:var(--up);font-weight:600}}
.tier{{background:#1b2340;color:#9fb4ff;font-size:12px;padding:4px 8px;border-radius:6px}}
.warn{{margin-top:14px;background:#2a1d1d;border:1px solid #5a2b2b;color:#ffb4b4;padding:10px 12px;border-radius:10px;font-size:13px}}
.foot{{color:var(--mut);font-size:12px;margin-top:22px}}
</style>
<div class="wrap">
<h1>Arcaea b50 分析</h1>
<div class="sub">来源：{os.path.basename(src_img or 'b50')} · 参与计算 {len(rep['entries'])} 条 ·
已确认曲包 {len(rep['owned'])} 个 · 舒适线 {rep['comfort']:.1f}<br>
已购：{(', '.join(owned_names))}</div>
{warn}
<div class="grid">
  <div class="card"><div class="sub">当前 PTT（Best50）</div><div class="big">{ov:.4f}</div>
    <div class="sub" style="margin-top:6px">游戏内 PTT {rep['overall']:.4f}{(' · 海报 ' + format(rep['poster_ptt'], '.4f')) if rep.get('poster_ptt') else ''} · 单曲 PTT 均值 {sum(e['ptt'] for e in rep['entries'])/max(1,len(rep['entries'])):.3f}</div></div>
  <div class="card"><div class="sub">四维能力（按该维度打得好的成绩估）</div>{dims_html}</div>
</div>
<h2>历史趋势</h2>
<div class="card">{chart_svg(history)}</div>

<h2>推分：定数略高、强项维度压得住，按目标分打</h2>
<div class="card"><div class="sub" style="margin-bottom:8px">按 PTT 逆运算：拿 <b>{rep.get('c_star', 0):.2f}</b> 上下各 0.5 找歌。目标分：拿你在同定数谱上的常见分，往上够一档 5 万分（9.70~10.00 的网格），所以会分成 9.75 / 9.80 / 9.85 / 9.90 几段；谱面比你强、或已经 9.95M 以上的不推。BYD 谱配置不常规、要解锁，只留最多 3 条。</div><table><tr><th>曲目</th><th>难度</th><th>现在</th><th>目标分</th><th>单曲 PTT</th><th>判断</th><th>总分+</th><th>匹配维度</th><th>曲包</th></tr>{push_rows or '<tr><td colspan=7>没有合适的推分对象</td></tr>'}</table></div>
<h2>按配置推荐：叠键 / 散打 / 三连 / 交互</h2>
{cfg_html or '<div class="card">没有合适的</div>'}
<h2>练习：不越级，专攻你的弱项</h2>
<div class="card"><table><tr><th>曲目</th><th>难度</th><th>最吃维度</th><th>社区标签</th><th>曲包</th></tr>{prac_rows or '<tr><td colspan=6>没有合适的练习对象</td></tr>'}</table></div>
<h2>曲包：能练的谱最多的几个</h2>
<div class="card"><table><tr><th>曲包</th><th>可选谱数</th><th>首选</th></tr>{pack_rows}</table></div>
<div class="foot">维度定数 = 官方定数 ± 该谱在同等级带内相对该维度的强弱（截断 ±0.8）。<br>
底力 = 物量密度；爆发 = 1 秒峰值密度 + 位移率；协调 = 多押密度 + 纵连占比；读谱 = 变速次数 + 变速后密度波动。四维定数都拿 421 张社区标签做过 AUC 验收（底力 0.61 / 读谱 0.54 / 协调 0.56 / 爆发 0.63）。</div>
</div></html>'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--b50', required=True)
    ap.add_argument('--html', default=None)
    ap.add_argument('--json', default=None)
    ap.add_argument('--img', default=None)
    ap.add_argument('--ptt', type=float, default=None,
                    help='你真实的 PTT（海报偏低时用这个）')
    args = ap.parse_args()
    b50 = json.load(open(args.b50, encoding='utf-8'))
    rep = analyse(b50, ptt_override=args.ptt)
    js = {k: (v if k not in ('entries', 'pushes', 'practices', 'packs', 'owned') else None) for k, v in rep.items()}
    js['pushes'] = [{'title': p['p']['title'], 'difficulty': p['p']['difficulty'],
                     'constant': p['p']['constant'], 'est_ptt': round(p['est'], 3),
                     'target': p['node'], 'gain_total': round(p['dtot'], 4),
                     'match_dim': DIM_CN.get(p['match'], p['match'])}
                    for p in rep['pushes']]
    js['practices'] = [{'title': c['p']['title'], 'difficulty': c['p']['difficulty'],
                        'constant': c['p']['constant'], 'est_ptt': round(c['est'], 3),
                        'dim_consts': c['p']['dim_consts'], 'pack': c['p'].get('pack'),
                        'pack_name': c['p'].get('pack_display') or c['p'].get('pack_name'),
                        'tags': [t['tag'] for t in (c['p']['tags'] or [])]}
                       for c in rep['practices']]
    js['packs'] = [{'pack': p['pack'], 'name': p['pack_name'], 'n': p['n']} for p in rep['packs']]
    out = args.json or D('advice.json')
    json.dump(js, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('weak:', ' '.join(f"{DIM_CN[d]}{rep['ability'][d]:.2f}" for d in rep['weak']))
    print('push', len(rep['pushes']), 'practice', len(rep['practices']), 'packs', len(rep['packs']))
    if args.html:
        open(args.html, 'w', encoding='utf-8').write(html(rep, b50, args.img))
        print('html', args.html)


if __name__ == '__main__':
    main()
