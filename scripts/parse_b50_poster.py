"""RankHub b50 海报 → b50.json

版式无关：先找到每张卡左上角的「#NN」徽标，用这些锚点推出整套网格
（多少列、多少行、卡片多宽多高），再把所有文字框按「离哪个锚点最近」分到卡上。
所以换分辨率、换列数、裁过边都不影响解析。

每张卡自检：用定数 + 分数算出的单曲 ptt 与海报印的 PTT 对比，差 >0.005 打 ⚠。

用法：python scripts/parse_b50_poster.py data/evals/b50_poster.jpg -o data/b50.json
"""
import argparse
import json
import os
import re
import unicodedata
import statistics
import sys

BASE = os.environ.get('ARCAEA_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, 'vendor'))
sys.path.insert(0, os.path.join(BASE, 'lib'))

from rapidocr_onnxruntime import RapidOCR  # noqa: E402
import cv2  # noqa: E402

from ptt import single_ptt  # noqa: E402

MANUAL_ALIAS = {'0、': 'ichirin', 'o、': 'ichirin'}

# 特殊符号曲名 OCR 出来的"人话"（符号识别不出来，只能靠人工约定）
OCR_SONG = {
    'at': 'sacrosanct', 'a t': 'sacrosanct', 'tl': 'sacrosanct', '⊥⊬': 'sacrosanct',
    'o': 'ichirin', 'o、': 'ichirin', '0、': 'ichirin', '〇、': 'ichirin',
    'ii': 'ii', 'i': 'ii',
    'w4': 'omegafour', 'ω4': 'omegafour',
    'mu': 'mu', 'μ': 'mu',
    'tau': 'tau', 'τ': 'tau',
    'if': 'onefr', '1f': 'onefr', '1f√': 'onefr',
    'x': 'infinity', '[x]': 'infinity',
    '8em': 'eightem', '8-em': 'eightem',
    'un': 'un', 'mask': 'mask', '~_+': 'mask',
    'zle': 'azalea', 'azalea': 'azalea',
}
DIFFS = ('PST', 'PRS', 'FTR', 'BYD', 'ETR')
ANCHOR = re.compile(r'^#\s?(\d{1,2})(?![0-9])')


OCR_MAP = None  # 惰性加载，见 best_title

def _load_ocr_map():
    """OCR 校准表：把全部曲名按海报字体渲染后跑 OCR 得到的「字样 → 真名」。

    由 scripts/ocr_title_calib.py 生成。命中它就不必再靠模糊匹配猜。
    """
    p = os.path.join(BASE, 'data', 'ocr_title_map.json')
    try:
        with open(p, encoding='utf-8') as fh:
            return {fold(k): v for k, v in json.load(fh).items()}
    except Exception:
        return {}


def fold(s):
    """把「看起来像」的字符折成同一个键：NFKC → 常见形近替换 → 去变音 → 只留字母数字。

    海报里 `〇、`、`O、`、`o,` 在 OCR 眼里是同一个东西；`ö` 和 `o`、`Ø` 和 `O` 同理。
    只有折过之后，用字体渲染出来的样本键才能和海报上认出来的字样对上。
    """
    s = unicodedata.normalize('NFKC', s or '')
    for a, b in (('〇', 'o'), ('○', 'o'), ('◯', 'o'), ('Ø', 'O'), ('ø', 'o'),
                 ('ł', 'l'), ('Ł', 'L'), ('ß', 'ss'), ('Æ', 'AE'), ('æ', 'ae')):
        s = s.replace(a, b)
    s = unicodedata.normalize('NFKD', s)
    s = ''.join(c for c in s if not unicodedata.combining(c))
    s = s.casefold()
    return ''.join(c for c in s if c.isalnum())

def norm(s):
    s = s.lower().replace('’', "'").replace('·', '.').replace('-', ' ')
    return re.sub(r'[^a-z0-9\u3040-\u30ff\u4e00-\u9fff]', '', s)


def digits(t):
    d = re.sub(r"[^\d]", '', t)
    return int(d) if d else None


def ocr_boxes(img):
    """整图 OCR，返回 (框列表, 缩放倍数)。框坐标都换回原图尺度。"""
    h, w = img.shape[:2]
    s = 2.0
    if max(h, w) * s > 4200:
        s = 4200.0 / max(h, w)
    s = max(1.0, min(2.0, s))
    big = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_CUBIC)
    res, _ = RapidOCR()(big)
    out = []
    for box, txt, conf in res or []:
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        t = (txt or '').strip()
        if not t:
            continue
        out.append({'x': sum(xs) / 4.0 / s, 'y': sum(ys) / 4.0 / s,
                    'w': (max(xs) - min(xs)) / s, 'h': (max(ys) - min(ys)) / s,
                    't': t, 'c': float(conf)})
    return out, s


def cluster(vals, tol):
    vals = sorted(vals)
    if not vals:
        return []
    groups, cur = [], [vals[0]]
    for v in vals[1:]:
        if v - cur[-1] <= tol:
            cur.append(v)
        else:
            groups.append(cur)
            cur = [v]
    groups.append(cur)
    return [sum(g) / len(g) for g in groups]


def geometry(boxes, w, h):
    """从「#NN」锚点推网格。返回 (rects, first_row_y) 或 None。"""
    anchors = []
    for b in boxes:
        m = ANCHOR.match(b['t'].replace(' ', ''))
        if m:
            anchors.append((int(m.group(1)), b['x'], b['y']))
    if len(anchors) < 6:
        return None
    cols = cluster([a[1] for a in anchors], tol=max(10, w * 0.012))
    rows = cluster([a[2] for a in anchors], tol=max(8, h * 0.008))
    if len(cols) < 2 or len(rows) < 2:
        return None
    # 行/列聚类偶尔会多切一两行（同一排徽标基线差几个像素）：合并到最多的 10 行 / 5 列
    def _merge(vals, keep):
        vals = sorted(vals)
        while len(vals) > keep:
            gaps = [(vals[i + 1] - vals[i], i) for i in range(len(vals) - 1)]
            _, i = min(gaps)
            vals[i:i + 2] = [(vals[i] + vals[i + 1]) / 2.0]
        return vals

    cols = _merge(cols, min(5, len(cols)))
    rows = _merge(rows, min(10, len(rows)))

    dx = [cols[i + 1] - cols[i] for i in range(len(cols) - 1)]
    dy = [rows[i + 1] - rows[i] for i in range(len(rows) - 1)]
    card_w = statistics.median(dx)
    card_h = statistics.median(dy)

    known = {}
    for num, ax, ay in anchors:
        c = min(range(len(cols)), key=lambda i: abs(cols[i] - ax))
        r = min(range(len(rows)), key=lambda i: abs(rows[i] - ay))
        known[(r, c)] = num
    # 编号如果是「从左到右、从上到下 1..N」，就用它补上 OCR 漏掉的徽标
    rowmajor = sum(1 for (r, c), n in known.items() if n == r * len(cols) + c + 1)
    if rowmajor >= 0.8 * len(known):
        for r in range(len(rows)):
            for c in range(len(cols)):
                known.setdefault((r, c), r * len(cols) + c + 1)

    # 同一个编号被两个格子认领（徽标 OCR 重复）→ 后者换成最小未用编号
    seen_n = {}
    for (r, c), n in list(known.items()):
        if n in seen_n:
            free = [x for x in range(1, len(rows) * len(cols) + 1) if x not in known.values()]
            if free:
                known[(r, c)] = free[0]
        else:
            seen_n[n] = (r, c)

    # 兜底：同一格被两个徽标占用时会有空位，按顺序补上没用过的编号
    used = set(known.values())
    for r in range(len(rows)):
        for c in range(len(cols)):
            if (r, c) in known:
                continue
            free = [n for n in range(1, len(rows) * len(cols) + 1) if n not in used]
            if not free:
                break
            known[(r, c)] = free[0]
            used.add(free[0])

    pads_x, pads_y = 0.06 * card_w, 0.10 * card_h
    rects = []
    for (r, c), num in known.items():
        x = cols[c] - pads_x
        y = rows[r] - pads_y
        rects.append((num, x, y, x + card_w, y + card_h))
    return rects, min(rows)


def ocr_card(img, rc, zoom=2.0):
    """把整张卡片放大再 OCR 一遍：给「几乎没读到字」的卡片兜底。"""
    x, y, w, h = rc
    x, y = max(0, int(x)), max(0, int(y))
    crop = img[y:y + int(h), x:x + int(w)]
    if crop.size == 0:
        return []
    big = cv2.resize(crop, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_CUBIC)
    res, _ = RapidOCR()(big)
    out = []
    for box, txt, conf in res or []:
        t = (txt or '').strip()
        if t:
            out.append({'x': x + sum(p[0] for p in box) / 4.0 / zoom,
                        'y': y + sum(p[1] for p in box) / 4.0 / zoom,
                        't': t, 'c': float(conf)})
    return out


def cells_from_anchors(boxes, rects):
    """把文字框分给卡片：以「#NN」徽标为左上角，文本在它右下方的卡内。

    不能按「文本中心落在哪个矩形」判断：卡片右边缘的文字会被算给右邻，
    竖排标题又会掉到上一行，之前的 #16/#22 串行就是这么来的。
    """
    if not rects:
        return {}
    cw = statistics.median([r[3] - r[1] for r in rects])
    ch = statistics.median([r[4] - r[2] for r in rects])
    anchors = [(r[0], r[1], r[2]) for r in rects]
    cells = {}
    for b in boxes:
        best = None
        for num, ax, ay in anchors:
            dx, dy = b['x'] - ax, b['y'] - ay
            if -0.45 * cw <= dx <= 0.98 * cw and -0.10 * ch <= dy <= 1.05 * ch:
                cost = dy + 0.15 * abs(dx)          # 取「左上方最近的徽标」
                if best is None or cost < best[0]:
                    best = (cost, num)
        if best:
            cells.setdefault(best[1], []).append(b)
            continue
        # 兜底：贴得最近的徽标
        num, _, _ = min(anchors, key=lambda a: abs(b['x'] - a[1]) + abs(b['y'] - a[2]))
        near = min(abs(b['x'] - a[1]) + abs(b['y'] - a[2]) for a in anchors)
        if near < 0.8 * cw:
            cells.setdefault(num, []).append(b)
    return cells


def cells_by_rect(boxes, rects):
    """旧口径：文本中心落在哪个矩形就归谁。用来补标题——竖排/花体标题
    在徽标口径里可能被上一行抢走，这里再兜一遍。"""
    cells = {}
    for b in boxes:
        for num, x0, y0, x1, y1 in rects:
            if x0 <= b['x'] < x1 and y0 <= b['y'] < y1:
                cells.setdefault(num, []).append(b)
                break
    return cells


def cells_legacy(boxes, w, h):
    """没有锚点时退回固定版式（按 1784×2349 的老模板等比缩放）。"""
    gx0, gy0 = 50 * w / 1784.0, 450 * h / 2349.0
    gdx, gdy = 347 * w / 1784.0, 177 * h / 2349.0
    cells = {}
    for b in boxes:
        col = int((b['x'] - gx0) // gdx)
        row = int((b['y'] - gy0) // gdy)
        if 0 <= col < 5 and 0 <= row < 10:
            cells.setdefault(row * 5 + col + 1, []).append(b)
    for k in cells:
        cells[k].sort(key=lambda b: (round(b['y'], 1), round(b['x'], 1)))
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


def resolve_symbol_title(profiles, diff, const, texts, idx=None):
    """符号型曲名（没有字母数字）的兜底解析。

    同难度同定数下唯一才直接命中；多于一首时只用 P 物量做安全消歧，
    仍不能唯一确定就返回 None 并打印明确警告，绝不静默挑第一首。
    返回 (profile_or_None, info_or_None)。
    """
    sym = [x for x in profiles
           if x['difficulty'] == diff and abs(x['constant'] - const) < 0.001
           and not re.search(r'[A-Za-z0-9]', x['title'] or '')]
    if not sym:
        return None, None
    if len(sym) == 1:
        return sym[0], None

    notes = None
    for t in texts:
        m = re.search(r'P\s*(\d{3,4})', t.replace(' ', ''))
        if m:
            notes = int(m.group(1))
            break
    matched = []
    if notes:
        matched = [x for x in sym if x.get('notes') and 0.95 <= notes / x['notes'] <= 1.01]
    if len(matched) == 1:
        info = {'reason': 'ambiguous_symbol_title', 'resolved_by': 'notes',
                'notes': notes, 'candidates': [x['title'] for x in sym]}
        print(f'[parse_b50_poster] #{idx if idx is not None else "?"} 符号曲名多候选，'
              f'按 P 物量 {notes} 唯一命中：{matched[0]["title"]}', file=sys.stderr, flush=True)
        return matched[0], info

    cands = matched or sym
    info = {'reason': 'ambiguous_symbol_title', 'resolved_by': None,
            'notes': notes, 'candidates': [x['title'] for x in cands]}
    print(f'[parse_b50_poster] #{idx if idx is not None else "?"} 符号曲名无法唯一匹配 '
          f'({diff} {const})：{len(cands)} 首候选 {info["candidates"]}；'
          f'P 物量={notes}；按未命中处理', file=sys.stderr, flush=True)
    return None, info


def best_title(profiles, lines, allowed=None):
    import difflib
    global OCR_MAP
    if OCR_MAP is None:
        OCR_MAP = _load_ocr_map()
    pool = allowed or profiles
    keyed = [(norm(p['title']), p) for p in pool]
    keyed += [(norm(a), p) for p in pool for a in (p.get('aliases') or [])]
    by_id = {}
    for p in pool:
        by_id.setdefault(p.get('song_id'), p)
    # 展开：行首徽标（#09 / #o9）常粘在标题上，拆出来再试
    exp = []
    for ln in lines:
        exp.append(ln)
        s2 = re.sub(r'^#?\s?[0-9oOlI]{1,3}\s*[·:,.、]?\s*', '', ln).strip()
        if s2 and s2 != ln:
            exp.append(s2)
        for tok in re.split(r'\s+', ln):
            if len(tok) >= 2 and tok not in exp:
                exp.append(tok)
    lines = exp
    for ln in lines:
        sid = OCR_SONG.get(ln.lower().strip()) or OCR_SONG.get(norm(ln))
        if sid and sid in by_id:
            return by_id[sid], 0.99
    # 先查 OCR 校准表：渲染同一字体的样本能对上的，基本就是它
    for ln in lines:
        cands = OCR_MAP.get(fold(ln)) or OCR_MAP.get(norm(ln))
        if not cands:
            continue
        if len(cands) == 1 and cands[0] in by_id:
            return by_id[cands[0]], 0.97
        if len(cands) > 1:
            pool2 = [by_id[c] for c in cands if c in by_id]
            if allowed:
                pool2 = [p for p in pool2 if p in allowed] or pool2
            if len(pool2) == 1:
                return pool2[0], 0.95
    best, ratio = None, 0.0
    for ln in lines:
        n = norm(MANUAL_ALIAS.get(ln.lower().strip(), ln))
        # 中文曲名两个字很常见（`已至`），不能按 3 个字一刀切
        if len(n) < 3 and not (len(n) >= 2 and re.search(r'[\u4e00-\u9fff]', n)):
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
    by_idx, by_key = {}, {}
    for c in d.get('cards', []):
        if c.get('index'):
            by_idx[int(c['index'])] = c
        m = c.get('match')
        if m:
            by_key[(m.get('difficulty'), round(float(m.get('constant', 0)), 2), int(m.get('notes') or 0))] = c
    return {'idx': by_idx, 'key': by_key}


def _potential(boxes, first_row_y):
    """表头里的 POTENTIAL 数字。先认标签再找最近的四位小数，认不到就取表头里最像的那个。"""
    head = [b for b in boxes if b['y'] < max(80, first_row_y * 0.92)]
    lab = [b for b in head if 'POTENTIAL' in b['t'].upper()]
    cand = []
    for b in head:
        m = re.fullmatch(r'(\d{1,2})[.,](\d{1,5})', b['t'].replace(' ', ''))
        if m:
            cand.append((b, float(f'{m.group(1)}.{m.group(2)}')))
    if lab:
        L = lab[0]
        near = [(abs(b['x'] - L['x']) / 600.0 + abs(b['y'] - L['y']) / 300.0, v, b)
                for b, v in cand if b['y'] >= L['y'] - 10]
        if near:
            near.sort()
            return near[0][1]
    four = [(v, b) for b, v in cand if 5.0 <= v <= 14.0 and len(b['t']) <= 8]
    if four:
        four.sort(key=lambda x: -x[1]['h'])
        return four[0][0]
    return None


def _player_id(boxes, first_row_y):
    """海报左上角的玩家 ID。RankHub 打码成 198******80，OCR 会把它拆成三段，
    所以先按行合并再匹配。"""
    import re as _re
    head = [b for b in boxes if b['y'] < first_row_y]
    pat = _re.compile(r'\d{3}\*{3,}\d{2,3}')
    # 同一行的框高度会差几个像素（`198` / `******` / `80` 是三段），用聚类而不是取整
    ys = sorted({round(b['y'], 1) for b in head})
    lines = []
    for grp in cluster(ys, 26):
        row = [b for b in head if abs(b['y'] - grp) <= 26 and re.fullmatch(r'[\d*]+', b['t'].strip())]
        line = ''.join(x['t'] for x in sorted(row, key=lambda z: z['x'])).replace(' ', '')
        if line:
            lines.append(line)
    for line in lines:
        m = pat.search(line)
        if m:
            return m.group(0)
    whole = ''.join(b['t'] for b in sorted(head, key=lambda z: (z['y'], z['x']))).replace(' ', '')
    m = pat.search(whole)
    return m.group(0) if m else ''


def title_from_region(img, rc, tries=None):
    """曲名 OCR 兜底：几种窗口/增强各试一遍，取第一段像曲名的文字。

    白字压在亮色曲绘上时，整图 OCR 会整段漏掉；放大 + CLAHE 往往能救回来。
    """
    x, y, w, h = rc
    if tries is None:
        tries = [(0.02, 0.02, 0.96, 0.11), (0.10, 0.04, 0.86, 0.11),
                 (0.28, 0.03, 0.68, 0.10)]
    for fx, fy, fw, fh in tries:
        x0, y0 = int(x + w * fx), int(y + h * fy)
        x1, y1 = int(x + w * (fx + fw)), int(y + h * (fy + fh))
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(img.shape[1], x1), min(img.shape[0], y1)
        if x1 - x0 < 20 or y1 - y0 < 10:
            continue
        crop = img[y0:y1, x0:x1]
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        gray = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8)).apply(gray)
        big = cv2.resize(gray, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC)
        res, _ = RapidOCR()(cv2.cvtColor(big, cv2.COLOR_GRAY2BGR))
        for _b, t, _c in (res or []):
            t = (t or '').strip()
            if not t:
                continue
            if re.search(r'(PST|PRS|FTR|BYD|ETR)\s*[-·.]?\s*\d+\.\d', t, re.I):
                continue
            if re.search(r'\d+\s*\+\s*\d+', t) or 'PTT' in t.upper():
                continue
            global OCR_MAP
            if OCR_MAP is None:
                OCR_MAP = _load_ocr_map()
            # 行首常粘着卡片编号（`#09o、`），按「去编号」的几种切法各试一次
            cands = [t]
            if re.match(r'^#?\s?\d{1,2}\D', t):
                cands.append(re.sub(r'^#?\s?\d{1,2}', '', t).strip())
            for c in cands:
                if not c or re.fullmatch(r'#?\d{1,2}', c):
                    continue
                if OCR_MAP.get(fold(c)):
                    return c
                if len(c) >= 3 and re.search(r'[A-Za-z\u3040-\u30ff\u4e00-\u9fff]', c):
                    return c
    # 最后一招：不做灰度/CLAHE，直接彩色放大再 OCR（符号型标题常靠这个救回）
    for fx, fy, fw, fh in ((0.02, 0.01, 0.80, 0.15), (0.02, 0.02, 0.96, 0.11)):
        x0, y0 = max(0, int(x + w * fx)), max(0, int(y + h * fy))
        x1, y1 = min(img.shape[1], int(x + w * (fx + fw))), min(img.shape[0], int(y + h * (fy + fh)))
        if x1 - x0 < 20 or y1 - y0 < 10:
            continue
        crop = cv2.resize(img[y0:y1, x0:x1], None, fx=3.5, fy=3.5, interpolation=cv2.INTER_CUBIC)
        res, _ = RapidOCR()(crop)
        for _b, t, _c in (res or []):
            t = (t or '').strip()
            if not t:
                continue
            for c in (t, re.sub(r'^#?\s?\d{1,2}', '', t).strip()):
                if not c or re.fullmatch(r'#?\d{1,2}', c):
                    continue
                if OCR_MAP.get(fold(c)):
                    return c
    return ''


def ocr_region(img, x, y, w, h, zoom=2.0):
    """裁一小块放大再 OCR。用于整图 OCR 漏掉曲名的情况（白字压在亮色曲绘上最常漏）。"""
    H, W = img.shape[:2]
    x0, y0 = max(0, int(x)), max(0, int(y))
    x1, y1 = min(W, int(x + w)), min(H, int(y + h))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return []
    crop = img[y0:y1, x0:x1]
    crop = cv2.resize(crop, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_CUBIC)
    res, _ = RapidOCR()(crop)
    return [t.strip() for _b, t, _c in (res or []) if (t or '').strip()]


def parse_image(path):
    """图片 → b50 dict（含 audit / unresolved）"""
    img = cv2.imread(path)
    if img is None:
        raise SystemExit(f'读不到图片：{path}')
    h, w = img.shape[:2]
    boxes, _ = ocr_boxes(img)
    geo = geometry(boxes, w, h)
    if geo:
        rects, first_row = geo
        cells = cells_from_anchors(boxes, rects)
        for num, arr in cells_by_rect(boxes, rects).items():
            have = {(round(b['x']), round(b['y']), b['t']) for b in cells.get(num, [])}
            for b in arr:
                if (round(b['x']), round(b['y']), b['t']) not in have:
                    cells.setdefault(num, []).append(b)
    else:
        cells = cells_legacy(boxes, w, h)
        first_row = 450 * h / 2349.0
    if geo:
        rmap = {r[0]: r for r in rects}
        for num in sorted(cells):
            if len([b for b in cells[num] if b['c'] > 0.3]) >= 4:
                continue
            r0 = rmap.get(num)
            if not r0:
                continue
            rc = (r0[1], r0[2], r0[3] - r0[1], r0[4] - r0[2])
            have = {(b['t'], round(b['y'])) for b in cells[num]}
            for b in ocr_card(img, rc):
                if (b['t'], round(b['y'])) not in have:
                    cells[num].append(b)
    potential = _potential(boxes, first_row)
    profiles = load_extra(load_profiles())

    global _MANUAL
    _MANUAL = _manual()
    rows, audit, unresolved = [], [], []
    for idx in sorted(cells):
        texts = [b['t'] for b in cells[idx] if b['c'] > 0.3]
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
            if re.search(r'\d+\s*\+\s*\d+', s) or re.search(r'[PFL]\s*\d', s):
                continue
            v = digits(s)
            if v and 6 <= len(str(v)) <= 8:
                cands.append(v)
                continue
            if re.fullmatch(r'#\s?\d{1,2}', s):
                continue
            if len(s) >= 2 and re.search(r'[A-Za-z\u3040-\u30ff\u4e00-\u9fff]', s) \
                    and s.strip().upper() not in ('SCORE', 'FULL RECALL', 'FULLRECALL', 'PTT'):
                title_lines.append(s)

        if not title_lines and geo:
            # geometry 给的是 (编号, x1, y1, x2, y2)，且顺序不一定等于编号
            rmap = {r[0]: r for r in rects}
            r0 = rmap.get(idx)
            rc = (r0[1], r0[2], r0[3] - r0[1], r0[4] - r0[2]) if r0 else None
            if rc:
                extra = ocr_region(img, rc[0] + rc[2] * 0.02, rc[1] + rc[3] * 0.01,
                                   rc[2] * 0.80, rc[3] * 0.15)
                for t in extra:
                    if re.match(r'^#?\d{1,2}$', t):
                        continue
                    if re.search(r'(PST|PRS|FTR|BYD|ETR)\s*[-·.]?\s*\d+\.\d', t, re.I):
                        continue
                    if re.search(r'\d+\s*\+\s*\d+', t) or 'PTT' in t.upper():
                        continue
                    if len(t) >= 2:
                        title_lines.append(t)
                        texts.append(t)
                if not title_lines:
                    t2 = title_from_region(img, rc)
                    if t2:
                        title_lines.append(t2)
                        texts.append(t2)

        joined = ' '.join(texts).upper().replace(' ', '')
        status = 'PM' if ('FULLRECALL' in joined or 'PM' in joined) else \
                 ('FR' if 'FULL' in joined else 'TC')

        # 行首粘上卡片编号（`#09o、`）时先剥掉，否则会把带编号的整串当曲名
        title_lines = [re.sub(r'^#\s?\d{1,2}\s*', '', t) for t in title_lines]
        title_lines = [t for t in title_lines if t]

        pool = profiles
        if diff:
            pool = [x for x in profiles if x['difficulty'] == diff] or profiles
        if const is not None:
            pool2 = [x for x in pool if abs(x['constant'] - const) < 0.001]
            pool = pool2 or pool
        p, ratio = (best_title(profiles, title_lines, pool) if title_lines else (None, 0))
        if p is None and const is not None:
            p, ratio = best_title(profiles, title_lines)
        if p is None:
            m = _MANUAL['idx'].get(idx)
            if m is None and const is not None and diff:
                notes = None
                for t in texts:
                    mm = re.search(r'P\s*(\d{3,4})', t.replace(' ', ''))
                    if mm:
                        notes = int(mm.group(1))
                        break
                if notes:
                    for key, cand in _MANUAL['key'].items():
                        if key[0] == diff and abs(key[1] - const) < 0.001 and abs(key[2] - notes) <= 6:
                            m = cand
                            break
            if m:
                cand = [x for x in profiles if x['song_id'] == m['song_id'] and x['difficulty'] == m['difficulty']]
                if cand:
                    p = cand[0]
        sym_info = None
        if not p and not title_lines and diff and const is not None:
            # 符号型曲名（`⊥⊬`、`〇、`）OCR 完全认不出来，一行文字都没有。
            # 同难度同定数下唯一才命中；多候选必须能安全消歧，否则记未命中。
            p, sym_info = resolve_symbol_title(profiles, diff, const, texts, idx=idx)
        if not p:
            nm = MANUAL_ALIAS.get(' '.join(title_lines).lower().strip(), ' '.join(title_lines).strip())
            if const and ptt_poster is not None:
                v = (9_800_000 + (ptt_poster - const - 1.2) * 200_000) if ptt_poster > const + 1.2 else \
                    ((9_950_000 + (ptt_poster - const - 1.0) * 300_000) if ptt_poster > const + 1.0 else
                     (9_500_000 + (ptt_poster - const - 0.2) * 300_000))
                rows.append({'song_id': None, 'title': nm or f'未知谱 #{idx:02d}',
                             'difficulty': diff, 'constant': const, 'score': int(round(v / 1000.0)) * 1000,
                             'status': 'TC', 'poster_idx': idx, 'poster_ptt': ptt_poster,
                             'pack': None, 'pack_name': None, 'synthetic': True})
            u = {'idx': idx, 'texts': texts, 'title': nm,
                 'difficulty': diff, 'constant': const, 'synthetic': bool(const)}
            if sym_info:
                u.update({'reason': sym_info['reason'], 'candidates': sym_info['candidates']})
            unresolved.append(u)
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
    pid = _player_id(boxes, first_row)
    return {'player': {'name': 'from-poster', 'id': pid, 'ptt': potential},
            'best': ok[:50], 'recent': [],
            'unresolved': unresolved, 'audit': audit}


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
    print(f"海报 PTT {data['player']['ptt']}")
    for a in bad:
        print(f"  ⚠ #{a['idx']:02d} {a['title']} {a['difficulty']} {a['const']} "
              f"poster={a['poster_ptt']} calc={a['calc_ptt']}")
    for u in data['unresolved']:
        print(f"  ? #{u['idx']:02d} {u['texts'][:6]}")


if __name__ == '__main__':
    main()
