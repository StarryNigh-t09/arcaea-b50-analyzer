"""RankHub b50 海报 → b50.json

做法：整张图放大 2 倍跑一次 OCR（RapidOCR），把每个文字框按坐标落进 5 列 × 10 行的卡片格子，
再按格子解析。不依赖「#NN」锚点，因此不会串行。
每张卡自检：用定数 + 分数算出的单曲 ptt 与海报印的 PTT 对比，差 >0.005 打 ⚠。

用法：python scripts/parse_b50_poster.py data/evals/b50_poster.jpg -o data/b50.json
"""
import argparse
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, 'vendor'))
sys.path.insert(0, os.path.join(BASE, 'lib'))

from rapidocr_onnxruntime import RapidOCR  # noqa: E402
import cv2  # noqa: E402

from ptt import single_ptt  # noqa: E402

GX0, GY0, GCDX, GCDY = 50, 450, 347, 177
CW, CH = 330, 168
MANUAL_ALIAS = {'0、': 'ichirin', 'o、': 'ichirin'}
DIFFS = ('PST', 'PRS', 'FTR', 'BYD', 'ETR')


def norm(s):
    s = s.lower().replace('’', "'").replace('·', '.').replace('-', ' ')
    return re.sub(r'[^a-z0-9\u3040-\u30ff\u4e00-\u9fff]', '', s)


def digits(t):
    d = re.sub(r"[^\d]", '', t)
    return int(d) if d else None


def ocr_cells(img):
    big = cv2.resize(img, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    engine = RapidOCR()
    res, _ = engine(big)
    cells = {}
    for box, txt, conf in res or []:
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        cx, cy = sum(xs) / 4.0 / 2.0, sum(ys) / 4.0 / 2.0
        col = int((cx - GX0) // GCDX)
        row = int((cy - GY0) // GCDY)
        if not (0 <= col < 5 and 0 <= row < 10):
            continue
        cells.setdefault(row * 5 + col + 1, []).append((round(cy, 1), round(cx, 1), txt, float(conf)))
    for k in cells:
        cells[k].sort()
    return cells


def load_extra(profiles):
    """本地曲库没有的谱（比 datapack 新的），从 data/extra_songs.json 手动补录。"""
    fp = os.path.join(BASE, 'data', 'extra_songs.json')
    if not os.path.exists(fp):
        return profiles
    try:
        d = json.load(open(fp, encoding='utf-8'))
    except Exception:
        return profiles
    have = {(x['song_id'], x['difficulty']) for x in profiles}
    n = 0
    for e in d.get('songs', []):
        key = (e.get('song_id'), e.get('difficulty'))
        if not key[0] or key in have or e.get('constant') is None:
            continue
        profiles.append({'song_id': e['song_id'], 'title': e.get('title') or e['song_id'],
                         'difficulty': e['difficulty'], 'constant': float(e['constant']),
                         'notes': e.get('notes'), 'level': e.get('level'),
                         'aliases': e.get('aliases') or [], 'pack': e.get('pack'),
                         'pack_name': e.get('pack_name'), 'dims': None,
                         'dim_consts': None, 'tags': [], 'extra': True})
        have.add(key); n += 1
    return profiles


def load_profiles():
    p = json.load(open(os.path.join(BASE, 'data', 'chart_profiles.json'), encoding='utf-8'))['charts']
    return [x for x in p if x.get('constant')]


NOISE = re.compile(r'^(SCORE|FULL|RECALL|PTT|EX|AA|PM)$', re.I)


def clean_line(t):
    s = t.strip()
    if re.fullmatch(r"[\d'’\s.]+", s):
        return ''
    s = re.sub(r'\b(SCORE|FULL|RECALL)\b', ' ', s, flags=re.I)
    return s.strip(' -·.:')


def best_title(profiles, lines, allowed=None):
    import difflib
    pool = allowed or profiles
    keyed = [(norm(p['title']), p) for p in pool]
    keyed += [(norm(a), p) for p in pool for a in (p.get('aliases') or [])]
    best, ratio = None, 0.0
    for ln in lines:
        n = norm(MANUAL_ALIAS.get(ln.lower().strip(), ln))
        if len(n) < 3:
            continue
        for k, p in keyed:
            if not k:
                continue
            r = difflib.SequenceMatcher(None, n, k).ratio()
            if k.startswith(n) or k == n:
                r = max(r, 0.9)
            if r > ratio:
                best, ratio = p, r
    return (best, ratio) if ratio >= 0.72 else (None, ratio)


def _manual():
    fp = os.path.join(BASE, 'data', 'b50_manual.json')
    if not os.path.exists(fp):
        return {}
    try:
        d = json.load(open(fp, encoding='utf-8'))
    except Exception:
        return {}
    return {int(c['index']): c for c in d.get('cards', []) if c.get('index')}


def parse_image(path):
    """图片 → b50 dict（含 audit / unresolved）"""
    img = cv2.imread(path)
    if img is None:
        raise SystemExit(f'读不到图片：{path}')
    cells, potential = ocr_cells(img), _potential(img)
    profiles = load_extra(load_profiles())

    global _MANUAL
    _MANUAL = _manual()
    rows, audit, unresolved = [], [], []
    for idx in sorted(cells):
        texts = [t for _, _, t, c in cells[idx] if float(c) > 0.3]
        diff = const = score = ptt_poster = None
        title_lines, cands = [], []
        for t in texts:
            s = t.strip()
            m = re.search(r'(PST|PRS|FTR|BYD|ETR)\s*[-·.]?\s*(\d+\.\d)', s.replace(' ', ''), re.I)
            if m and const is None:
                diff, const = m.group(1).upper(), float(m.group(2))
                continue
            if 'PTT' in s.upper():
                v = digits(s.upper().split('PTT')[-1])
                if v:
                    ptt_poster = v / 10000 if v > 100 else v
                continue
            if s.replace(' ', '').upper() in ('EX+', 'EX', 'AA', 'FULLRECALL'):
                continue
            if '/' in s or re.search(r'[PFL]\s*\d', s):
                continue
            v = digits(s)
            if v and 6 <= len(str(v)) <= 8:
                cands.append(v)
                continue
            if re.match(r'^#?\d{1,2}$', s):
                continue
            if len(s) >= 2 and re.search(r'[A-Za-z\u3040-\u30ff\u4e00-\u9fff]', s) \
                    and s.strip().upper() not in ('SCORE', 'FULL RECALL', 'FULLRECALL', 'PTT'):
                title_lines.append(s)

        joined = ' '.join(texts).upper().replace(' ', '')
        status = 'PM' if ('FULLRECALL' in joined or 'PM' in joined) else \
                 ('FR' if 'FULL' in joined else 'TC')
        if 'FULLRECALL' in joined:
            status = 'PM'

        pool = profiles
        if diff:
            pool = [x for x in profiles if x['difficulty'] == diff] or profiles
        if const is not None:
            pool2 = [x for x in pool if abs(x['constant'] - const) < 0.001]
            pool = pool2 or pool
        p, ratio = (best_title(profiles, title_lines, pool) if title_lines else (None, 0))
        if p is None and const is not None:
            p, ratio = best_title(profiles, title_lines)
        if p is None and idx in _MANUAL:
            m = _MANUAL[idx]
            cand = [x for x in profiles if x['song_id'] == m['song_id'] and x['difficulty'] == m['difficulty']]
            if cand:
                p = cand[0]
        if not p:
            # 库里没有这张谱（多半比本地数据新）：用 OCR 到的字样命名，保留分数让它进统计
            nm = MANUAL_ALIAS.get(' '.join(title_lines).lower().strip(), ' '.join(title_lines).strip())
            if const and ptt_poster is not None:
                v = (9_800_000 + (ptt_poster - const - 1.2) * 200_000) if ptt_poster > const + 1.2 else \
                    ((9_950_000 + (ptt_poster - const - 1.0) * 300_000) if ptt_poster > const + 1.0 else
                     (9_500_000 + (ptt_poster - const - 0.2) * 300_000))
                rows.append({'song_id': None, 'title': nm or f'未知谱 #{idx:02d}',
                             'difficulty': diff, 'constant': const, 'score': int(round(v / 1000.0)) * 1000,
                             'status': 'TC', 'poster_idx': idx, 'poster_ptt': ptt_poster,
                             'pack': None, 'pack_name': None, 'synthetic': True})
            unresolved.append({'idx': idx, 'texts': texts, 'title': nm,
                               'difficulty': diff, 'constant': const, 'synthetic': bool(const)})
            continue

        if ptt_poster is not None and p['constant']:
            good = [c for c in cands if abs(single_ptt(p['constant'], c, 'TC') - ptt_poster) < 0.006]
            if good:
                score = max(good)
            else:
                if ptt_poster > p['constant'] + 1.2:
                    v = 9_800_000 + (ptt_poster - p['constant'] - 1.2) * 200_000
                elif ptt_poster > p['constant'] + 1.0:
                    v = 9_950_000 + (ptt_poster - p['constant'] - 1.0) * 300_000
                else:
                    v = 9_500_000 + (ptt_poster - p['constant'] - 0.2) * 300_000
                score = int(round(v / 1000.0)) * 1000
                if score < 9_400_000:
                    unresolved.append({'idx': idx, 'texts': texts, 'title': ' '.join(title_lines),
                                       'difficulty': diff, 'constant': const})
                    continue
        elif score is None and cands:
            score = max(cands)

        calc = round(single_ptt(p['constant'], score, status), 4) if score else None
        audit.append({'idx': idx, 'title': p['title'], 'difficulty': p['difficulty'],
                      'const': p['constant'], 'score': score, 'poster_ptt': ptt_poster,
                      'calc_ptt': calc, 'raw': ' '.join(title_lines)})
        rows.append({'song_id': p['song_id'], 'difficulty': p['difficulty'],
                     'score': score, 'status': status, 'poster_idx': idx,
                     'poster_ptt': ptt_poster, 'title': p['title'], 'constant': p['constant'],
                     'pack': p.get('pack'), 'pack_name': p.get('pack_name')})

    ok = [r for r in rows if r['score']]
    ok.sort(key=lambda r: -single_ptt(r['constant'], r['score'], r['status']))
    return {'player': {'name': 'from-poster', 'ptt': potential},
            'best': ok[:50], 'recent': [],
            'unresolved': unresolved, 'audit': audit}


def _potential(img):
    potential = None
    head = img[0:int(GY0) - 20, 0:900]
    if not head.size:
        return None
    hr, _ = RapidOCR()(cv2.resize(head, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC))
    hs = [(float(c), t.strip()) for _, t, c in (hr or []) if float(c) > 0.3]
    for i, (c, t) in enumerate(hs):
        if 'POTENTIAL' in t.upper():
            for c2, t2 in hs[i + 1:i + 4]:
                m = re.fullmatch(r'(\d{1,2})[.,](\d{1,5})', t2.replace(' ', ''))
                if m:
                    return float(f'{m.group(1)}.{m.group(2)}')
    for c, t in hs:
        if re.fullmatch(r'10[.,]\d{4}', t.replace(' ', '')):
            return float(t.replace(',', '.'))
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('image')
    ap.add_argument('-o', '--out', default=os.path.join(BASE, 'data', 'b50.json'))
    args = ap.parse_args()
    data = parse_image(args.image)
    json.dump(data, open(args.out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    audit, bad = data['audit'], []
    for a in audit:
        if a['calc_ptt'] is None or (a['poster_ptt'] and abs(a['poster_ptt'] - a['calc_ptt']) > 0.005):
            bad.append(a)
    print(f"卡 {len(audit) + len(data['unresolved'])}  解析 {len(audit)}  "
          f"未解析 {len(data['unresolved'])}  自检通过 {len(audit)-len(bad)}/{len(audit)}")
    for a in bad:
        print(f"  ⚠ #{a['idx']:02d} {a['title']} {a['difficulty']} {a['const']} "
              f"poster={a['poster_ptt']} calc={a['calc_ptt']}")
    for u in data['unresolved']:
        print(f"  ? #{u['idx']:02d} {u['texts'][:6]}")


if __name__ == '__main__':
    main()
