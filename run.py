"""一条命令跑完：b50 图 → 分析报告

  python run.py path/to/b50.png
  python run.py path/to/b50.png -o data/my_report.html
"""
import argparse
import json
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(BASE, 'vendor'))
sys.path.insert(0, os.path.join(BASE, 'scripts'))
sys.path.insert(0, os.path.join(BASE, 'lib'))

import history
import recommend2  # noqa: E402


def load_b50(path):
    """图片走 OCR 解析；已经解析好的 b50 JSON 直接读。"""
    if path.lower().endswith('.json'):
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    try:
        from parse_b50_poster import parse_image
    except ImportError as e:
        raise SystemExit('缺少 OCR 依赖：%s\n  装一下：pip install rapidocr-onnxruntime opencv-python-headless numpy pillow\n'
                         '  或者先用已经解析好的 b50 JSON：python run.py data/demo/b50_demo.json' % e)
    return parse_image(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('image')
    ap.add_argument('-o', '--out', default=os.path.join(os.environ.get('ARCAEA_DATA') or os.path.join(BASE, 'data'), 'report.html'))
    ap.add_argument('--b50-out', default=os.path.join(os.environ.get('ARCAEA_DATA') or os.path.join(BASE, 'data'), 'b50.json'))
    ap.add_argument('--ts', default=None, help='历史记录用的时间戳（补录旧图时用）')
    ap.add_argument('--ptt', type=float, default=None,
                    help='你的真实 PTT（RankHub 缺新曲，海报会偏低）')
    args = ap.parse_args()

    b50 = load_b50(args.image)
    b50.setdefault('audit', [])
    b50.setdefault('unresolved', [])
    json.dump(b50, open(args.b50_out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    rep = recommend2.analyse(b50, ptt_override=args.ptt)
    pid = (b50.get('player') or {}).get('id') or 'unknown'
    history.add(pid, history.make(pid, rep, os.path.basename(args.image), args.ts))
    hist = history.recompute(pid)
    page = recommend2.html(rep, b50, os.path.basename(args.image), history=hist)
    open(args.out, 'w', encoding='utf-8').write(page)

    print(f"识别 {len(b50['audit'])} 张，未识别 {len(b50['unresolved'])} 张")
    try:
        from parse_b50_poster import parse_const_table  # noqa: F401
    except Exception:
        pass
    print(f"PTT {b50['player']['ptt']} · 解析出的 Best50 均值 "
          f"{sum(recommend2.single_ptt(e['p']['constant'], e['score'], e['status']) for e in rep['entries'])/len(rep['entries']):.3f}")
    print('弱项：' + ' '.join(f"{recommend2.DIM_CN[d]} {rep['ability'][d]:.2f}" for d in rep['weak'][:3]))
    print(f'推分 {len(rep["pushes"])} 条，练习 {len(rep["practices"])} 条，曲包 {len(rep["packs"])} 个')
    print(f'历史记录 {len(hist)} 次（玩家 {pid}）')
    print('报告：', args.out)


if __name__ == '__main__':
    main()
