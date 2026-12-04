"""把 smartrte 的 songlist / constants / chartmeta 合并成一张谱面表。

输入（data/raw/）:
  songlist        歌曲元数据（idx, id, 标题, 曲师, BPM, 曲包, 版本, 难度列表）
  constants.json  各难度定数，键是 songlist 里的 idx（字符串）
  chartmeta.json  时长、物量、maxLoseScores，键同上
  arcson.json     旧版曲库（2023-07），只用来补中文别名

输出（data/）:
  charts.json     每张谱一条记录，按 (定数降序, 曲名) 排序
  songs.json      每首歌一条记录，附难度汇总，方便前端做歌曲卡片

用法: python scripts/build_dataset.py
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data"

# ratingClass：0=PST 1=PRS 2=FTR 3=BYD 4=ETR 5=INS（v7.0 新增的 Inscribed）
CLASS_NAME = {0: "PST", 1: "PRS", 2: "FTR", 3: "BYD", 4: "ETR", 5: "INS"}

# songlist 里的 rating 是定数取整，展示等级另由 level_of() 按定数区间算


def load(name: str):
    with (RAW / name).open(encoding="utf-8") as f:
        return json.load(f)


def level_of(constant: float) -> str:
    """官方展示等级由定数决定：9.7+ 记 9+，10.7+ 记 10+，11/12 单列。"""
    if constant >= 12:
        return "12"
    if constant >= 11:
        return "11"
    if constant >= 10.7:
        return "10+"
    if constant >= 10:
        return "10"
    if constant >= 9.7:
        return "9+"
    if constant >= 9:
        return "9"
    return str(int(constant))


def main() -> None:
    songs = load("songlist")["songs"]
    constants = load("constants.json")["songConstants"]
    meta = load("chartmeta.json")["songChartInfo"]

    # 定数：constants.json 没有 INS，用中文维基定数详表的「BYD/INS」列兜底
    wiki5: dict[str, float] = {}
    wiki_path = ROOT / "data" / "wiki" / "wiki_const_table.json"
    if wiki_path.exists():
        for r in json.loads(wiki_path.read_text(encoding="utf-8"))[1:]:
            if len(r) >= 5 and r[0].strip() and r[4].strip():
                try:
                    wiki5[r[0].strip()] = float(r[4])
                except ValueError:
                    pass

    aliases: dict[str, list[str]] = {}
    old_path = RAW / "arcsong.json"
    if old_path.exists():
        for s in load("arcsong.json")["songs"]:
            if s.get("alias"):
                aliases[s["song_id"]] = s["alias"]

    charts: list[dict] = []
    song_rows: list[dict] = []

    for song in songs:
        if song.get("deleted") or "title_localized" not in song:
            continue
        idx = str(song["idx"])
        consts = constants.get(idx, {})
        info = meta.get(idx, {})
        note_map = info.get("notes", {})
        duration_sec = info.get("durationSec")

        diff_by_class = {d["ratingClass"]: d for d in song.get("difficulties", [])}
        chart_list: list[dict] = []

        for class_id, name in CLASS_NAME.items():
            enum = song["title_localized"].get("en", "").strip()
            const = consts.get(name)
            if const is None and name in ("INS", "BYD"):
                const = wiki5.get(enum)
            if const is None or name not in note_map:
                continue
            d = diff_by_class.get(class_id, {})
            title = (d.get("title_localized") or song["title_localized"]).get("en", "")
            notes = note_map.get(name)
            nps = round(notes / duration_sec, 3) if notes and duration_sec else None
            chart_list.append({
                "song_id": song["id"],
                "idx": song["idx"],
                "title": title,
                "difficulty": name,
                "rating_class": class_id,
                "level": level_of(const),
                "constant": const,
                "notes": notes,
                "duration_sec": duration_sec,
                "nps": nps,
                "designer": d.get("chartDesigner", ""),
                "artist": song["artist"],
                "pack": song["set"],
                "bpm": song.get("bpm_base"),
                "version": song["version"],
                "date": song.get("date"),
                "aliases": aliases.get(song["id"], []),
            })

        chart_list.sort(key=lambda c: c["rating_class"])
        charts.extend(chart_list)
        if chart_list:
            song_rows.append({
                "song_id": song["id"],
                "title": song["title_localized"].get("en", ""),
                "artist": song["artist"],
                "pack": song["set"],
                "bpm": song.get("bpm_base"),
                "duration_sec": duration_sec,
                "version": song["version"],
                "difficulties": [c["difficulty"] for c in chart_list],
                "constants": {c["difficulty"]: c["constant"] for c in chart_list},
                "notes": {c["difficulty"]: c["notes"] for c in chart_list},
                "aliases": aliases.get(song["id"], []),
            })

    charts.sort(key=lambda c: (-c["constant"], c["title"].lower(), c["rating_class"]))
    song_rows.sort(key=lambda s: s["title"].lower())

    OUT.mkdir(exist_ok=True)
    (OUT / "charts.json").write_text(
        json.dumps({"version": "7.3.1", "updated_at": "2026-11-19",
                    "generated_from": "smartrte/smartrte.github.io json/",
                    "count": len(charts), "charts": charts},
                   ensure_ascii=False, indent=1),
        encoding="utf-8")
    (OUT / "songs.json").write_text(
        json.dumps({"version": "7.3.1", "count": len(song_rows), "songs": song_rows},
                   ensure_ascii=False, indent=1),
        encoding="utf-8")

    print(f"charts={len(charts)} songs={len(song_rows)}")
    missing_const = [s["id"] for s in songs if not constants.get(str(s["idx"]))]
    print("no constant:", len(missing_const), missing_const[:5])
    no_notes = [c["song_id"] + "/" + c["difficulty"] for c in charts if c["notes"] is None]
    print("no notes:", len(no_notes), no_notes[:5])


if __name__ == "__main__":
    main()
