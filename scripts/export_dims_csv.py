"""把 chart_profiles.json 里的维度定数导成 Excel 能直接打开的 CSV。"""
import csv
import json
import os

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = lambda p: os.path.join(BASE, 'data', p)

DIMS = [('stamina', '底力'), ('reading', '读谱'), ('coordination', '协调'),
        ('burst', '爆发'), ('stability', '稳定')]
CONF = [('c_jack', '叠键'), ('c_scatter', '散打'), ('c_triplet', '三连音'), ('c_trill', '交互')]


def main():
    prof = json.load(open(D('chart_profiles.json'), encoding='utf-8'))['charts']
    rows = [c for c in prof if c.get('dim_consts')]
    rows.sort(key=lambda c: -c['constant'])
    out = D('dim_consts.csv')
    with open(out, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['曲名', '难度', '官方定数', '等级', '物量'] +
                   [f'{n}定数' for _, n in DIMS] + ['最突出维度', '曲包'] +
                   [f'{n}指数' for _, n in CONF] +
                   ['活跃秒数', '大段数', '活跃段密度', '蛇键占比', '多押密度'])
        for c in rows:
            dc = c['dim_consts']
            m = c.get('dim_meta') or {}
            cfg = c.get('config') or {}
            top = max(DIMS, key=lambda kv: dc[kv[0]] - c['constant'])[1]
            w.writerow([c['title'], c['difficulty'], c['constant'], c['level'], c['notes']] +
                       [dc[k] for k, _ in DIMS] + [top, c.get('pack_name') or c.get('pack')] +
                       [cfg.get(k, '') for k, _ in CONF] +
                       [m.get('active_sec'), m.get('seg_n'),
                        round(m.get('mean_nps_active') or 0, 2),
                        round(m.get('arc_share') or 0, 3),
                        round(m.get('chord_rate') or 0, 3)])
    print('rows', len(rows), out)


if __name__ == '__main__':
    main()
