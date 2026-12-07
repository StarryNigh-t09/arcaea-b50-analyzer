"""方舟包（Arknights 联动）补录。

RankHub 没有这只包的数据，海报算出来的 PTT 会偏低。这里让用户手填分数，
算成 B50 条目塞回去，再按真实 B50 重算。
"""
from __future__ import annotations

import html as htmlmod
import json
import os

PACK = "arknights"          # 方舟联动包（带 Radiant 的那只）
EXTRA_SONGS = {"renegadeark"}  # 同名曲在 base 里，单独带进来
DIFFS = ("PST", "PRS", "FTR", "BYD", "ETR")
CN = {"PST": "PST", "PRS": "PRS", "FTR": "FTR", "BYD": "BYD", "ETR": "ETR"}


def load_charts(base: str) -> list[dict]:
    path = os.path.join(base, "data", "charts.json")
    rows = json.load(open(path, encoding="utf-8"))["charts"]
    songs: dict[str, dict] = {}
    for c in rows:
        if c["pack"] != PACK and c["song_id"] not in EXTRA_SONGS:
            continue
        s = songs.setdefault(c["song_id"], {"song_id": c["song_id"], "title": c["title"], "charts": {}})
        s["charts"][c["difficulty"]] = {"constant": c["constant"], "notes": c["notes"]}

    def key(s):
        return -max(v["constant"] for v in s["charts"].values())

    return sorted(songs.values(), key=key)


def load_scores(path: str) -> dict:
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return {}


def save_scores(path: str, data: dict) -> None:
    json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def to_entries(scores: dict) -> list[dict]:
    """把填写的分数变成 analyse 认识的 b50 条目。"""
    out = []
    for sid, per in (scores or {}).items():
        for diff, rec in (per or {}).items():
            try:
                score = int(str(rec.get("score", "")).replace(",", "").strip())
            except ValueError:
                continue
            if not (0 < score <= 10_000_000):
                continue
            out.append({
                "song_id": sid,
                "difficulty": diff,
                "score": score,
                "status": "TC" if rec.get("clear") else "TL",
                "ark": True,
            })
    return out


def form_page(songs: list[dict], scores: dict, back: str = "/") -> str:
    head = """<!doctype html><html lang="zh"><head><meta charset="utf-8">
<title>方舟包补录</title><style>
:root{--bg:#101321;--card:#171b2b;--line:#252b40;--tx:#e7e9f3;--mut:#8f96ad;--acc:#8f7dff}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--tx);font:14px/1.6 "Segoe UI",system-ui,sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:26px 22px 60px}
h1{font-size:22px;margin:0 0 6px}
.sub{color:var(--mut);font-size:13px;margin-bottom:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px 18px;margin-bottom:16px}
table{width:100%;border-collapse:collapse}
th,td{padding:7px 8px;border-bottom:1px solid var(--line);text-align:left;font-size:13px}
th{color:var(--mut);font-weight:500;font-size:12px;white-space:nowrap}
td.d{color:var(--mut);font-size:12px;white-space:nowrap}
input[type=text]{width:88px;background:#0e1220;border:1px solid var(--line);color:var(--tx);
  border-radius:7px;padding:5px 7px;font-size:13px}
input[type=text]:focus{outline:none;border-color:var(--acc)}
label.ck{display:inline-flex;align-items:center;gap:4px;color:var(--mut);font-size:12px;margin-top:2px}
.btn{display:inline-block;background:var(--acc);color:#0d0f18;border:0;border-radius:10px;
  padding:10px 18px;font-size:14px;font-weight:600;cursor:pointer;margin-right:10px;text-decoration:none}
.btn.ghost{background:transparent;border:1px solid var(--line);color:var(--tx);font-weight:400}
.hint{color:var(--mut);font-size:12px;margin-top:10px}
</style></head><body><div class="wrap">
<h1>方舟包补录</h1>
<div class="sub">RankHub 没有这只包（Arknights 联动），它的成绩没法进海报，所以算出来的 PTT 偏低。
在这里填你打过的分数，按单曲 PTT 参与 B50 排序，比它低的会被顶掉。</div>
<form method="post" action="/ark">
<div class="card"><table>
<tr><th>曲目</th><th>难度</th><th>定数</th><th>分数</th><th>通关</th></tr>
"""
    rows = []
    for s in songs:
        for diff in DIFFS:
            c = s["charts"].get(diff)
            if not c:
                continue
            cur = ((scores.get(s["song_id"]) or {}).get(diff) or {})
            score = htmlmod.escape(str(cur.get("score") or ""))
            ck = " checked" if cur.get("clear") else ""
            name = f"s__{s['song_id']}__{diff}"
            rows.append(
                f"<tr><td>{s['title']}</td><td class='d'>{diff}</td>"
                f"<td class='d'>{c['constant']:.1f} · {c['notes']}</td>"
                f"<td><input type='text' name='{name}' value='{score}' placeholder='如 9900000'></td>"
                f"<td><label class='ck'><input type='checkbox' name='c__{s['song_id']}__{diff}'{ck}> 通关</label></td></tr>"
            )
    tail = f"""</table></div>
<div><button class="btn" type="submit">保存并重算</button>
<a class="btn ghost" href="{back}">返回结果</a></div>
<div class="hint">留空 = 没打过这张谱；勾「通关」会给单曲 PTT +0.2 加成，不勾按 Track Lost 算。分数支持 9,900,000 这种带逗号的写法。</div>
</form></div></body></html>"""
    return head + "\n".join(rows) + tail


def section(rows, rep) -> str:
    """报告里的补录表格。rows 是 analyse 结果里属于方舟包的那些条目。"""
    if not rows:
        return ""
    out = []
    for e in sorted(rows, key=lambda x: -x["ptt"]):
        p = e.get("p") or {}
        out.append(
            f"<tr><td>{htmlmod.escape(str(p.get('title') or p.get('song_id') or ''))}</td>"
            f"<td class='d'>{e.get('difficulty') or p.get('difficulty')}</td>"
            f"<td class='d'>{p.get('constant', 0):.1f}</td>"
            f"<td>{e['score']:,}</td><td class='d'>{e['ptt']:.4f}</td>"
            f"<td class='d'>{'通关' if e.get('status') == 'TC' else '未通关'}</td>"
            f"<td class='d'>{'进了 B50' if e.get('in_b50') else '没进'}</td></tr>"
        )
    return (f"<h2>方舟包补录：{len(rows)} 条</h2><div class='card'>"
            "<div class='sub' style='margin-bottom:8px'>RankHub 没有这只包，这些分数由你手填；"
            "单曲 PTT = 定数 + 分数换算 + 通关 0.2，按大小参与 B50 排序。</div>"
            "<table><tr><th>曲目</th><th>难度</th><th>定数</th><th>分数</th>"
            "<th>单曲 PTT</th><th>状态</th><th>是否入榜</th></tr>" + "".join(out) + "</table>"
            "<div class='sub' style='margin-top:8px'>填错了点顶部「方舟补录」回去改。</div></div>")


def final_table(rep) -> str:
    """补录之后，把最终进 B50 的 50 条列出来（曲名 / 定数 / 单曲 PTT）。"""
    best = [e for e in (rep.get("entries") or []) if e.get("in_b50")]
    best.sort(key=lambda x: -x["ptt"])
    if not best:
        return ""
    rows = []
    for i, e in enumerate(best[:50], 1):
        p = e.get("p") or {}
        mark = " style='color:#8fe3a8'" if p.get("pack") == PACK or p.get("song_id") in EXTRA_SONGS else ""
        rows.append(
            f"<tr><td class='d'>{i}</td><td{mark}>{htmlmod.escape(str(p.get('title') or ''))}</td>"
            f"<td class='d'>{e.get('difficulty') or p.get('difficulty')}</td>"
            f"<td class='d'>{p.get('constant', 0):.1f}</td>"
            f"<td class='d'>{e['ptt']:.4f}</td><td class='d'>{e['score']:,}</td></tr>"
        )
    green = sum(1 for e in best[:50] if (e.get('p') or {}).get('pack') == PACK
                or (e.get('p') or {}).get('song_id') in EXTRA_SONGS)
    tail = (f"<div class='sub' style='margin-top:8px'>绿色是补录进来的 {green} 条；"
            "其余来自海报。单曲 PTT = 定数 + 分数换算 + 通关加成。</div>") if green else ""
    return ("<h2>补录后的 B50</h2><div class='card'><table>"
            "<tr><th>#</th><th>曲目</th><th>难度</th><th>定数</th><th>单曲 PTT</th><th>分数</th></tr>"
            + "".join(rows) + "</table>" + tail + "</div>")
