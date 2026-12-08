"""新C 取組比率（設計書 3.3）: 取組比率（売残÷買残）が高く売残が増えている銘柄は S高側に 1（踏み上げ）。

設計書の「上位」は全銘柄の中での順位だが、1銘柄ずつ見る形なので ratio_min 以上を「上位」とみなす。
"""
import math


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


def score(row, direction, params=None):
    if direction != "up":
        return 0.0
    p = params or {}
    ratio = _num(row.get("short_long_ratio"))
    change = _num(row.get("short_change"))
    if ratio is None or change is None:
        return 0.0
    return 1.0 if ratio >= p.get("ratio_min", 1.0) and change > p.get("short_change_min", 0.0) else 0.0
