"""生成一张「假的 RankHub 版」b50 海报，用来自测解析器 / 当 demo 素材。

- 曲目、定数、物量都来自本地 charts.json（真实元数据）
- 分数、PTT、排名是编的；玩家 ID 是假的
- 不画任何曲绘（版权），只画色块
用法：python scripts/make_demo_poster.py -o data/demo
"""
import argparse
import json
import re
import os
import random
import sys

from PIL import Image, ImageDraw, ImageFont

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, 'lib'))
from ptt import single_ptt, score_for_ptt  # noqa: E402

GX0, GY0, GCDX, GCDY = 50, 450, 347, 177
CW, CH = 330, 168
W, H = 1784, 2349
FONT_DIR = 'C:/Windows/Fonts/'
STAT = {'PM': (150, 200, 255), 'EX+': (220, 150, 255), 'EX': (190, 160, 255), 'AA': (150, 220, 170)}


def font(name, size):
    for f in (name, 'arialbd.ttf', 'arial.ttf'):
        p = os.path.join(FONT_DIR, f)
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def ftitle(size=15):
    for name in ('msyhbd.ttc', 'msyh.ttc', 'arialbd.ttf'):
        p = os.path.join(FONT_DIR, name)
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return font('arialbd.ttf', size)


def build_entries(n=50, target_ptt=11.20, seed=7):
    charts = json.load(open(os.path.join(BASE, 'data', 'charts.json'), encoding='utf-8'))['charts']
    pool = [c for c in charts if c.get('dims') is None and 9.0 <= c['constant'] <= 11.6]
    # 只用有 FTR/BYD 的谱，读起来更像真的
    random.seed(seed)
    seen = set()
    picks = []
    for c in sorted(charts, key=lambda x: -x['constant']):
        if c['difficulty'] not in ('FTR', 'BYD', 'ETR') or c['constant'] < 9.0:
            continue
        if c['song_id'] in seen:
            continue
        # 只挑纯拉丁曲名，避免字体缺字导致 demo 海报上出现方块
        if not re.fullmatch(r"[A-Za-z0-9 ,.'!?&()\-\[\]]{5,28}", c['title']) or sum(ch.isalpha() for ch in c['title']) < 4:
            continue
        seen.add(c['song_id'])
        picks.append(c)
    picks = picks[:120]
    random.shuffle(picks)
    picks = picks[:n]
    picks.sort(key=lambda c: -c['constant'])

    entries = []
    # 目标：算出 B50 公式值 ≈ target_ptt。先铺一条从高到低的 ptt 曲线，再整体平移到位。
    n = len(picks)
    top = target_ptt + 1.35
    step = 2.35 / (n - 1)
    raw = [top - i * step for i in range(n)]

    def b50_val(vals):
        s_ = sorted(vals, reverse=True)
        return (2 * sum(s_[:10]) + sum(s_[10:])) / 60.0

    shift = target_ptt - b50_val(raw)
    for i, c in enumerate(picks):
        want = raw[i] + shift
        want = max(c['constant'] + 0.25, min(c['constant'] + 1.98, want))
        score = score_for_ptt(c['constant'], want, 'TC')
        if score is None:
            continue
        score = int(min(10_000_000, max(8_600_000, round(score / 10) * 10)))
        pt = round(single_ptt(c['constant'], score, 'TC'), 4)
        status = 'PM' if score >= 10_000_000 else ('EX+' if score >= 9_900_000 else ('EX' if score >= 9_800_000 else 'AA'))
        entries.append({'p': c, 'score': score, 'ptt': pt, 'status': status})
    entries.sort(key=lambda e: -e['ptt'])
    return entries


def fmt_score(s):
    return f"{s:,}".replace(',', "'")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('-o', '--out', default=os.path.join(BASE, 'data', 'demo'))
    ap.add_argument('--ptt', type=float, default=11.20)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    entries = build_entries(target_ptt=args.ptt)
    bval = (2 * sum(e['ptt'] for e in entries[:10]) + sum(e['ptt'] for e in entries[10:])) / (2 * 10 + max(1, len(entries) - 10))
    img = Image.new('RGB', (W, H), '#14151b')
    d = ImageDraw.Draw(img)
    for y in range(H):
        k = y / H
        d.line([(0, y), (W, y)], fill=(int(21 + 6 * k), int(22 + 5 * k), int(29 + 8 * k)))

    f_logo = font('arialbd.ttf', 30)
    f_sub = font('arial.ttf', 15)
    f_big = font('arialbd.ttf', 86)
    f_lab = font('arial.ttf', 15)
    f_mid = font('arialbd.ttf', 26)
    d.text((50, 40), 'RANKHUB', font=f_logo, fill='white')
    d.text((50, 84), 'ARCAEA', font=f_lab, fill='#9aa0b5')

    d.text((50, 130), '198******80', font=f_mid, fill='#c9cede')
    d.text((50, 190), 'POTENTIAL', font=f_lab, fill='#9aa0b5')
    d.text((50, 210), f'{bval:.4f}', font=f_big, fill='white')
    for i, (lab, val) in enumerate((('B50 AVERAGE', '10.4500'), ('B10 AVERAGE', '10.9400'), ('EX+ RECORDS', '15'))):
        x = 640 + i * 330
        d.text((x, 190), lab, font=f_lab, fill='#9aa0b5')
        d.text((x, 212), val, font=f_big if i == 0 else f_mid, fill='white')

    d.text((50, 405), 'Best 50', font=font('arialbd.ttf', 26), fill='white')
    d.text((150, 414), '按单曲 Potential 排序', font=f_lab, fill='#8a90a5')

    for i, e in enumerate(entries):
        r, c = divmod(i, 5)
        x = GX0 + c * GCDX
        y = GY0 + r * GCDY
        d.rounded_rectangle([x + 6, y + 4, x + 6 + CW, y + 4 + CH], radius=12, fill='#22232c')
        # 曲绘位：色块（不放真曲绘）
        hue = (i * 37) % 360
        col = tuple(int(v * 255) for v in __import__('colorsys').hsv_to_rgb(hue / 360, 0.35, 0.55))
        d.rounded_rectangle([x + 12, y + 10, x + 12 + 96, y + 10 + 148], radius=8, fill=col)
        d.rounded_rectangle([x + 12, y + 10, x + 24, y + 30], radius=6, fill='#3a3b46')
        d.text((x + 16, y + 12), f'#{i + 1:02d}', font=font('arialbd.ttf', 12), fill='white')

        p = e['p']
        title = p['title']
        ft = ftitle(size=15)
        while len(title) > 1 and d.textlength(title, font=ft) > CW - 128:
            title = title[:-1]
        if title != p['title']:
            title = title[:-1] + '…'
        d.text((x + 118, y + 14), title, font=ft, fill='#e9ecf5')
        d.text((x + 118, y + 38), f"{p['difficulty']} {p['constant']:.1f} · P {p['notes']}+{p['notes'] // 3} / F 28 / L 10",
               font=font('arial.ttf', 11), fill='#8f95aa')
        d.text((x + 118, y + 62), fmt_score(e['score']), font=font('arialbd.ttf', 30), fill='white')
        d.text((x + 118, y + 128), f"PTT {e['ptt']:.4f}", font=font('arialbd.ttf', 13), fill='#9aa0b5')
        st = e['status']
        bw = 44 if st != 'AA' else 30
        d.rounded_rectangle([x + 118 + 200, y + 126, x + 118 + 200 + bw, y + 148], radius=6, fill='#2f3140')
        d.text((x + 124 + 200, y + 130), st, font=font('arial.ttf', 12), fill='#b9bfd4')

    d.text((50, H - 70), 'Arcaea Best 50 · DEMO（分数与玩家均为虚构）', font=f_lab, fill='#6d7387')

    png = os.path.join(args.out, 'demo_poster.png')
    img.save(png)
    b50 = {'player': {'name': 'DEMO', 'ptt': args.ptt},
           'best': [{'song_id': e['p']['song_id'], 'difficulty': e['p']['difficulty'],
                     'score': e['score'], 'status': e['status'],
                     'title': e['p']['title'], 'constant': e['p']['constant']} for e in entries],
           'recent': []}
    json.dump(b50, open(os.path.join(args.out, 'b50_demo.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    print('poster', png, 'entries', len(entries))
    print('B50 公式值 %.4f' % bval)


if __name__ == '__main__':
    main()
