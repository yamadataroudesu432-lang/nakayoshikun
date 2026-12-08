"""新E 前日S高の翌日（設計書 3.3）: 終値S高で引けた銘柄は続伸寄り、ザラ場タッチだけの銘柄は反落寄り。

12/04→12/07 の1日分（6/7続伸・4/4反落）しか根拠が無いので、加点幅は 0 のまま様子を見る。
"""


def score(row, direction, params=None):
    p = params or {}
    if direction == "up" and bool(row.get("closed_stop_high")):
        return float(p.get("follow", 1.0))
    if direction == "down" and bool(row.get("touched_stop_high")):
        return float(p.get("fade", 1.0))
    return 0.0
