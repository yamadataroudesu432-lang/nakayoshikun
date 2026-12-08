"""新A 業種（設計書 3.3）: 33業種の前日比率で上位 top_n（S安は下位 top_n）に入る銘柄に 1。"""
import math


def score(row, direction, params=None):
    top_n = (params or {}).get("top_n", 3)
    rank = row.get("sector_rank_up") if direction == "up" else row.get("sector_rank_down")
    if rank is None or (isinstance(rank, float) and math.isnan(rank)):
        return 0.0
    return 1.0 if rank <= top_n else 0.0
