"""路径约定。

- 资源目录（RES）：随程序一起分发、只读的 data/（谱面维度、校准表、demo 图…）
- 用户目录（USER）：历史、上传的原图、上次结果、日志。放到 %LOCALAPPDATA%\\ArcaeaB50，
  换 exe / 换目录都不会丢。可用环境变量 ARCAEA_DATA 覆盖。

旧版本把这些都塞在程序目录的 data/ 里，下面 migrate() 会在首次启动时把旧文件搬过来。
"""
import json
import os
import shutil
import sys


def base_dir():
    return os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, 'frozen', False) \
        else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def res_dir():
    """只读资源：<程序目录>/data（用 ARCAEA_HOME 兼容老脚本）。"""
    b = os.environ.get('ARCAEA_HOME') or base_dir()
    return os.path.join(b, 'data')


def user_dir():
    d = os.environ.get('ARCAEA_DATA')
    if not d:
        root = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
        d = os.path.join(root, 'ArcaeaB50')
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:                       # 只读环境：退回程序目录，至少能跑
        d = os.path.join(base_dir(), 'data')
        os.makedirs(d, exist_ok=True)
    return d


def _merge_history(s, d):
    """把旧文件里的记录按 PTT 合并进来（同 PTT 只留一条），不让历史因为换目录丢掉。"""
    try:
        old = json.load(open(s, encoding='utf-8')) or []
    except Exception:
        old = []
    try:
        cur = json.load(open(d, encoding='utf-8')) or []
    except Exception:
        cur = []
    have = {round(float(r.get('ptt') or 0), 3) for r in cur}
    for r in old:
        p = round(float(r.get('ptt') or 0), 3)
        if p and p not in have:
            cur.append(r)
            have.add(p)
    if not cur:
        return
    cur.sort(key=lambda r: str(r.get('ts') or ''))
    json.dump(cur, open(d, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


def migrate():
    """把旧版放在程序目录 data/ 里的个人数据搬到 USER。已存在就不覆盖。"""
    u, r = user_dir(), res_dir()
    for name in ('history', 'uploads'):
        src, dst = os.path.join(r, name), os.path.join(u, name)
        if not os.path.isdir(src):
            continue
        os.makedirs(dst, exist_ok=True)
        for fn in os.listdir(src):
            s, d = os.path.join(src, fn), os.path.join(dst, fn)
            if os.path.exists(d):
                if name == 'history' and fn.endswith('.json'):
                    try:
                        _merge_history(s, d)
                    except Exception:
                        pass
                continue
            try:
                shutil.copy2(s, d) if os.path.isfile(s) else shutil.copytree(s, d)
            except Exception:
                pass
    for name in ('last.json', 'last_report.html'):
        s, d = os.path.join(r, name), os.path.join(u, name)
        if os.path.exists(s) and not os.path.exists(d):
            try:
                shutil.copy2(s, d)
            except Exception:
                pass
