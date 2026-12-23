"""已购曲包：按玩家 ID 存手动添加 / 排除列表，并从 b50 历史推测已购曲包。

存储：%LOCALAPPDATA%\\ArcaeaB50\\packs\\<玩家ID 清洗后>.json
  {"manual": [pack_id, ...], "excluded": [pack_id, ...]}

生效集合 = (历史推测 | manual | extra_raw 推测) - excluded，且始终排除 single（单曲包）。
"""
import json
import os
import re
import sys

try:
    import paths
except ImportError:                                  # 直接以脚本方式跑 lib/ 外的调用方
    import os.path as _op
    sys.path.insert(0, _op.dirname(_op.abspath(__file__)))
    import paths

SINGLE = 'single'


def safe_pid(pid):
    """和 scripts/history.py 的 safe() 保持同一套清洗规则（* 等非法字符换 x）。"""
    s = re.sub(r'[^\w\-]+', 'x', (pid or 'unknown').strip())
    return s or 'unknown'


def path(pid):
    return os.path.join(paths.user_dir(), 'packs', safe_pid(pid) + '.json')


def _str_list(v):
    out, seen = [], set()
    if isinstance(v, (list, tuple, set)):
        for x in v:
            s = str(x).strip() if x is not None else ''
            if s and s not in seen:
                seen.add(s)
                out.append(s)
    return out


def load(pid):
    """读该玩家的曲包配置；文件不存在或损坏时返回空列表。"""
    try:
        with open(path(pid), encoding='utf-8') as fh:
            data = json.load(fh)
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    return {'manual': _str_list(data.get('manual')), 'excluded': _str_list(data.get('excluded'))}


def save(pid, manual, excluded):
    """写该玩家的曲包配置（原子替换）。返回写入后的配置。"""
    data = {'manual': _str_list(manual), 'excluded': _str_list(excluded)}
    fp = path(pid)
    os.makedirs(os.path.dirname(fp), exist_ok=True)
    tmp = fp + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, fp)
    return data


def _charts(profiles=None):
    if profiles is None:
        p = os.path.join(paths.res_dir(), 'chart_profiles.json')
        with open(p, encoding='utf-8') as fh:
            data = json.load(fh)
        profiles = data.get('charts') if isinstance(data, dict) else data
    elif isinstance(profiles, dict):
        profiles = profiles.get('charts') or []
    return profiles or []


def all_packs(profiles=None):
    """所有非 single 曲包：[{'id','name','base_name','ambiguous','count'}]，按展示名排序。

    展示名是由 pack_name 归一化后的唯一名称：同名不同 id 的曲包会带上 pack_id 后缀，
    例如 ``Collaboration Chapter 2 (chunithm_append_1)``。
    """
    labels = display_names(profiles)
    base_ids = {}
    raw = {}
    for p in _charts(profiles):
        pk = p.get('pack')
        if not pk or pk == SINGLE:
            continue
        nm = (p.get('pack_name') or pk)
        key = _name_key(nm)
        base_ids.setdefault(key, set()).add(pk)
        raw.setdefault(pk, {'id': pk, 'base_name': nm, 'count': 0})
        raw[pk]['count'] += 1
    out = []
    for pk, rec in raw.items():
        rec['name'] = labels.get(pk, rec['base_name'])
        rec['ambiguous'] = len(base_ids.get(_name_key(rec['base_name']), ())) > 1
        out.append(rec)
    return sorted(out, key=lambda r: (str(r['name']).lower(), str(r['id'])))


def _name_key(name):
    """名称比较键：忽略首尾空白、大小写和连续空白差异。"""
    return ' '.join(str(name or '').strip().split()).casefold()


def display_names(profiles=None):
    """返回 {pack_id: 唯一展示名}。

    不改动 chart_profiles.json 里的 pack_name；只有同名不同 id 的曲包才追加
    ``(pack_id)`` 后缀，避免页面和推荐列表把不同曲包混成一项。
    """
    raw = {}
    for p in _charts(profiles):
        pk = p.get('pack')
        if not pk or pk == SINGLE:
            continue
        raw.setdefault(pk, (p.get('pack_name') or pk))
    groups = {}
    for pk, nm in raw.items():
        groups.setdefault(_name_key(nm), []).append(pk)
    out = {}
    for pk, nm in raw.items():
        base = str(nm).strip() or str(pk)
        out[pk] = f'{base} ({pk})' if len(groups.get(_name_key(nm), [])) > 1 else base
    # 极端情况下生成的展示名可能和另一个曲包的原始名撞车，继续补 id 直到唯一。
    used = set()
    for pk in sorted(out, key=lambda k: (out[k].casefold(), str(k))):
        lab = out[pk]
        if lab.casefold() in used:
            lab = f'{lab} ({pk})'
        while lab.casefold() in used:
            lab = f'{lab} [{pk}]'
        used.add(lab.casefold())
        out[pk] = lab
    return out


def _pack_index(profiles=None):
    """建匹配索引：曲目 (song_id,difficulty) / song_id / 标题别名 → 曲包 id。"""
    charts = _charts(profiles)
    labels = display_names(charts)
    by_key, by_song, by_title, names, ids_by_name, ids_by_exact = {}, {}, {}, {}, {}, {}
    for p in charts:
        pk = p.get('pack')
        if not pk or pk == SINGLE:
            continue
        base = (p.get('pack_name') or pk)
        nm = labels.get(pk, base)
        names.setdefault(pk, nm)
        # 精确 id / 唯一展示名 → 单个曲包；基础名 → 全部同名曲包（避免只处理一半）。
        ids_by_exact.setdefault(_name_key(pk), pk)
        ids_by_exact.setdefault(_name_key(nm), pk)
        ids_by_name.setdefault(_name_key(base), set()).add(pk)
        ids_by_name.setdefault(_name_key(pk), set()).add(pk)
        sid = str(p.get('song_id') or '').strip().lower()
        diff = str(p.get('difficulty') or '').strip().upper()
        if sid:
            by_key.setdefault((sid, diff), set()).add(pk)
            by_song.setdefault(sid, set()).add(pk)
        for n in [p.get('title')] + (p.get('aliases') or []):
            if n:
                by_title.setdefault(str(n).strip().lower(), set()).add(pk)
    return {'by_key': by_key, 'by_song': by_song, 'by_title': by_title,
            'names': names, 'ids_by_name': ids_by_name, 'ids_by_exact': ids_by_exact}


def _entry_packs(entry, idx):
    out = set()
    sid = str(entry.get('song_id') or '').strip().lower()
    diff = str(entry.get('difficulty') or '').strip().upper()
    if sid:
        hit = idx['by_key'].get((sid, diff)) or idx['by_song'].get(sid)
        if hit:
            out |= hit
    if not out:
        nm = str(entry.get('title') or '').strip().lower()
        if nm:
            out |= idx['by_title'].get(nm, set())
    out.discard(SINGLE)
    return out


def _iter_entries(rows):
    """把历史记录行（含 raw 列表）或裸曲目条目统一展开成曲目条目。"""
    for r in (rows or []):
        if not isinstance(r, dict):
            continue
        raw = r.get('raw')
        if isinstance(raw, list):
            for e in raw:
                if isinstance(e, dict):
                    yield e
        elif r.get('song_id') or r.get('title') or r.get('song'):
            yield r


def _load_history(pid):
    try:
        import history
    except ImportError:
        sdir = os.path.join(paths.base_dir(), 'scripts')
        if sdir not in sys.path:
            sys.path.insert(0, sdir)
        import history
    return history.load(pid)


def infer_from_history(pid, history_rows=None, profiles=None):
    """从该玩家全部历史记录（以及传入的当前 entries）推测已购曲包 id 集合（排除 single）。"""
    if history_rows is None:
        try:
            history_rows = _load_history(pid)
        except Exception:
            history_rows = []
    idx = _pack_index(profiles)
    found = set()
    for e in _iter_entries(history_rows):
        found |= _entry_packs(e, idx)
    found.discard(SINGLE)
    return found


def effective(pid, extra_raw=None, history_rows=None, profiles=None):
    """最终生效的已购曲包 id 列表 = (历史推测 | manual | extra_raw 推测) - excluded，排除 single。"""
    cfg = load(pid)
    idx = _pack_index(profiles)
    if history_rows is None:
        try:
            history_rows = _load_history(pid)
        except Exception:
            history_rows = []
    found = set()
    for e in _iter_entries(history_rows):
        found |= _entry_packs(e, idx)
    for e in _iter_entries(extra_raw):
        found |= _entry_packs(e, idx)
    excluded = set(cfg['excluded'])
    active = (found | set(cfg['manual'])) - excluded
    active.discard(SINGLE)
    active.discard('')
    return sorted(active, key=lambda pk: (str(idx['names'].get(pk) or pk).lower(), pk))


def resolve(tokens, profiles=None):
    """把用户填的曲包名 / 曲包 id（字符串或列表，逗号换行分隔）解析成 pack id 列表。

    解析优先级：曲包 id / 唯一展示名（只命中一个） > 原始基础名（命中所有同名 id）。
    """
    idx = _pack_index(profiles)
    ids_by_name = idx['ids_by_name']
    ids_by_exact = idx['ids_by_exact']
    if isinstance(tokens, str):
        tokens = re.split(r'[,，、;；\n]+', tokens)
    out, seen = [], set()
    for t in (tokens or []):
        k = _name_key(t)
        if not k:
            continue
        exact = ids_by_exact.get(k)
        hits = [exact] if exact else sorted(ids_by_name.get(k, ()))
        for pk in hits:
            if pk == SINGLE or pk in seen:
                continue
            seen.add(pk)
            out.append(pk)
    return out
