# -*- coding: utf-8 -*-
"""Parse the wjx survey HTML into (song, constant, comment) records."""
import json, re, sys
from bs4 import BeautifulSoup

SRC = "data/evals/wjx_raw.html"
OUT = "data/evals/wjx_parsed.json"

html = open(SRC, encoding="utf-8").read()
soup = BeautifulSoup(html, "lxml")

# group headers look like <div class='topichtml'>等级9（...）</div>
records = []
current_group = ""
for el in soup.find_all(["div", "span"]):
    cls = el.get("class") or []
    if "topichtml" in cls:
        current_group = el.get_text(" ", strip=True)
    if "label" in cls:
        kids = el.find_all("div", recursive=False)
        if len(kids) < 2:
            continue
        title = kids[0].get_text(" ", strip=True)
        desc = kids[1].get_text(" ", strip=True) if "div_item_desc" in (kids[1].get("class") or []) else ""
        m = re.search(r"（定数\s*([0-9.]+)）", title)
        name = re.sub(r"（定数[^）]*）", "", title).strip()
        records.append({
            "group": current_group,
            "name": name,
            "constant": float(m.group(1)) if m else None,
            "comment": desc,
        })

# dedupe (soup walks nested divs; keep first occurrence per name)
seen, out = set(), []
for r in records:
    key = (r["name"], r["constant"])
    if key in seen:
        continue
    seen.add(key)
    out.append(r)

json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("records:", len(out), "with comment:", sum(1 for r in out if r["comment"]))
from collections import Counter
print(Counter(r["group"].split("（")[0] for r in out))
