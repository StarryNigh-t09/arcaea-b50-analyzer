"""单曲潜力值与玩家潜力值计算（移动版口径，2026-12 的 v7.3 官方公式）。

来源：Arcaea 中文维基「潜力值」页 计算方法 § 单曲潜力值
  score ≥ 10,000,000            → 定数 + 2 + 通关奖励
  9,800,000 ≤ score < 10,000,000 → 定数 + 1 + (score-9,800,000)/200,000 + 通关奖励
  score < 9,800,000             → max(0, 定数 + (score-9,500,000)/300,000 + 通关奖励)
  通关奖励：PM / FR / TC（含 Easy Clear）= 0.2，TL = 0.0
玩家潜力值 = (Best30 之和 + Recent10 之和) / 40
"""

BONUS = {'PM': 0.2, 'FR': 0.2, 'TC': 0.2, 'TL': 0.0}


def single_ptt(constant: float, score: int, status: str = 'TC') -> float:
    b = BONUS.get(status, 0.2)
    if score >= 10_000_000:
        return constant + 2.0 + b
    if score >= 9_800_000:
        return constant + 1.0 + (score - 9_800_000) / 200_000 + b
    return max(0.0, constant + (score - 9_500_000) / 300_000 + b)


def score_for_ptt(constant: float, target: float, status: str = 'TC') -> int | None:
    """反解：要拿到 target 单曲潜力值，需要多少分。拿不到返回 None。"""
    b = BONUS.get(status, 0.2)
    if target >= constant + 2.0 + b:
        return 10_000_000
    if target >= constant + 1.0 + b:
        return int(9_800_000 + (target - constant - 1.0 - b) * 200_000)
    if target >= constant + b:
        return int(9_500_000 + (target - constant - b) * 300_000)
    return None


def player_ptt(entries):
    """entries: [{ptt, kind: 'best'|'recent'}]，不传 kind 时按 ptt 降序取前 30 当 best、其余当 recent。"""
    best = [e for e in entries if e.get('kind') == 'best']
    recent = [e for e in entries if e.get('kind') == 'recent']
    if not best and not recent:
        s = sorted((e['ptt'] for e in entries), reverse=True)
        best, recent = s[:30], s[30:40]
    else:
        best = sorted((e['ptt'] for e in best), reverse=True)[:30]
        recent = sorted((e['ptt'] for e in recent), reverse=True)[:10]
    total = sum(best) + sum(recent)
    return total / 40, best, recent


if __name__ == '__main__':
    for c, s, st in [(12.0, 10_000_000, 'TC'), (12.0, 9_950_000, 'TL'), (10.0, 9_800_000, 'TC'), (10.0, 9_500_000, 'TC'), (10.0, 9_200_000, 'TL')]:
        print(c, s, st, round(single_ptt(c, s, st), 3))
    print('反解 11.0 需要：', score_for_ptt(10.0, 11.0), score_for_ptt(10.5, 11.0))
