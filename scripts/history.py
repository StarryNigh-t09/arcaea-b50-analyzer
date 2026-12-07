"""历史记录：按 RankHub 海报上的玩家 ID（打码的 `198******80` 也算）存每次分析结果。

一次记录只存「那一次分析出来的东西」，不存谱面：
  {ts, ptt, b50, dims:{stamina,burst,reading,coordination}, src}

同一个 ID、同一天、同一个 PTT 的重复上传会被去重（防止手滑刷出一堆点）。
"""
import hashlib
import json
import os
import re
import sys

BASE = os.environ.get('ARCAEA_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
try:
    from paths import user_dir                     # 冻结后由 PyInstaller 打进包
except ImportError:
    sys.path.insert(0, os.path.join(BASE, 'lib'))
    from paths import user_dir
try:
    HDIR = os.path.join(user_dir(), 'history')
except Exception:                                   # 极端情况退回程序目录
    HDIR = os.path.join(BASE, 'data', 'history')


def version():
    """算法版本：维度构建脚本 + 推荐脚本 + dims.json 的指纹。
    算法一改，旧记录会在下次加载时自动重算。"""
    h = hashlib.md5()
    for rel in ('scripts/build_dims3.py', 'scripts/recommend2.py', 'data/dims.json'):
        try:
            h.update(open(os.path.join(BASE, rel), 'rb').read())
        except OSError:
            pass
    return h.hexdigest()[:8]


def safe(pid):
    # Windows 文件名不能带 *，打码 ID 里的星号直接换成 x
    s = re.sub(r'[^\w\-]+', 'x', (pid or 'unknown').strip())
    return s or 'unknown'


def path(pid):
    return os.path.join(HDIR, safe(pid) + '.json')


def compact(rows):
    """同一个 PTT 只留最早一条（老数据里可能存着重复点）。"""
    seen, out = set(), []
    for r in rows:
        k = round(float(r.get('ptt') or 0), 3)
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


def load(pid):
    p = path(pid)
    if not os.path.exists(p):
        return []
    try:
        rows = json.load(open(p, encoding='utf-8'))
    except Exception:
        return []
    return compact(rows) if isinstance(rows, list) else []


def save(pid, rows):
    os.makedirs(HDIR, exist_ok=True)
    rows = sorted(rows, key=lambda r: r.get('ts', ''))
    json.dump(rows, open(path(pid), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return rows


def add(pid, rec):
    """追加一条。同一个 PTT 就是重复：不再记第二条（不管哪天、分数差几个 key）。"""
    rows = load(pid)
    fp = rec.get('fp')
    if fp and any(r.get('fp') == fp for r in rows):
        return rows
    p = round(float(rec.get('ptt') or 0), 3)
    if any(round(float(r.get('ptt') or 0), 3) == p for r in rows):
        return rows
    rows.append(rec)
    return save(pid, rows)


def fingerprint(pid, raw, ptt):
    """同一张海报的指纹：玩家 ID + 50 条的（曲子, 难度, 分数, 定数）+ PTT。
    分数和曲目完全一样就是同一张图，不管文件名/时间怎么变。"""
    h = hashlib.sha1()
    h.update((pid or '').encode('utf-8'))
    for r in sorted(raw, key=lambda x: (str(x.get('song_id')), str(x.get('difficulty')))):
        h.update(f"{r.get('song_id')}|{r.get('difficulty')}|{r.get('score')}|{r.get('constant')}".encode('utf-8'))
    h.update(f"{round(float(ptt or 0), 3)}".encode('utf-8'))
    return h.hexdigest()[:16]


def make(pid, rep, src='', ts=None):
    """从 analyse() 的结果造一条记录。"""
    import time
    raw = []
    for e in (rep.get('entries') or []):
        if not e.get('in_best'):
            continue
        p = e.get('p') or {}
        if not p.get('song_id') or not e.get('score'):
            continue
        raw.append({'song_id': p.get('song_id'), 'difficulty': p.get('difficulty'),
                    'title': p.get('title'), 'constant': p.get('constant'),
                    'score': int(e['score']), 'status': e.get('status') or 'TC'})
    ptt = round(float(rep['overall']), 3)
    return {
        'ver': version(),
        'fp': fingerprint(pid, raw, ptt),
        'ts': ts or time.strftime('%Y-%m-%dT%H:%M:%S'),
        'ptt': ptt,
        'b50': round(float(rep.get('b50') or 0), 3),
        'dims': {k: round(float(v), 3) for k, v in rep['ability'].items()},
        'src': src,
        'raw': raw,
    }


def recompute(pid):
    """算法变了就把旧记录重算一遍（分数和 PTT 不动，只重算四维能力）。"""
    import recommend2
    rows = load(pid)
    cur = version()
    changed = False
    for r in rows:
        if r.get('ver') == cur or not r.get('raw'):
            continue
        b50 = {'player': {'ptt': r.get('ptt')}, 'best': r['raw']}
        try:
            rep = recommend2.analyse(b50, ptt_override=r.get('ptt'))
        except SystemExit:
            continue
        r['dims'] = {k: round(float(v), 3) for k, v in rep['ability'].items()}
        r['ver'] = cur
        changed = True
    if changed:
        save(pid, rows)
    return rows


def dedupe(pid):
    """给没有 fp 的旧记录补指纹，并把重复的删掉（保留最早那条）。"""
    rows = load(pid)
    seen, out = {}, []
    for r in sorted(rows, key=lambda x: str(x.get('ts', ''))):
        fp = r.get('fp')
        if not fp and r.get('raw'):
            fp = fingerprint(pid, r['raw'], r.get('ptt'))
        if fp and fp in seen:
            continue
        if fp:
            seen[fp] = True
            r['fp'] = fp
        out.append(r)
    if len(out) != len(rows) or any('fp' not in r for r in out):
        save(pid, out)
    return out
