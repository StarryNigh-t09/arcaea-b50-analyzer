"""历史记录：按 RankHub 海报上的玩家 ID（打码的 `198******80` 也算）存每次分析结果。

一次记录只存「那一次分析出来的东西」，不存谱面：
  {ts, ptt, b50, dims:{stamina,burst,reading,coordination}, src}

同一个 ID、同一天、同一个 PTT 的重复上传会被去重（防止手滑刷出一堆点）。
"""
import json
import os
import re

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HDIR = os.path.join(BASE, 'data', 'history')


def safe(pid):
    # Windows 文件名不能带 *，打码 ID 里的星号直接换成 x
    s = re.sub(r'[^\w\-]+', 'x', (pid or 'unknown').strip())
    return s or 'unknown'


def path(pid):
    return os.path.join(HDIR, safe(pid) + '.json')


def load(pid):
    p = path(pid)
    if not os.path.exists(p):
        return []
    try:
        rows = json.load(open(p, encoding='utf-8'))
    except Exception:
        return []
    return rows if isinstance(rows, list) else []


def save(pid, rows):
    os.makedirs(HDIR, exist_ok=True)
    rows = sorted(rows, key=lambda r: r.get('ts', ''))
    json.dump(rows, open(path(pid), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return rows


def add(pid, rec):
    """追加一条；同一天同 PTT 视为同一张图，覆盖旧的那条。"""
    rows = load(pid)
    key = (round(float(rec.get('ptt') or 0), 3), str(rec.get('ts', ''))[:10])
    rows = [r for r in rows
            if (round(float(r.get('ptt') or 0), 3), str(r.get('ts', ''))[:10]) != key]
    rows.append(rec)
    return save(pid, rows)


def make(pid, rep, src='', ts=None):
    """从 analyse() 的结果造一条记录。"""
    import time
    return {
        'ts': ts or time.strftime('%Y-%m-%dT%H:%M:%S'),
        'ptt': round(float(rep['overall']), 3),
        'b50': round(float(rep.get('b50') or 0), 3),
        'dims': {k: round(float(v), 3) for k, v in rep['ability'].items()},
        'src': src,
    }
