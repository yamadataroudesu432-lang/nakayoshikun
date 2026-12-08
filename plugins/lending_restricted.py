"""新D 貸株枯渇（設計書 3.3）: 日証金の貸借申込制限に載っている銘柄は S高側に 1。"""


def score(row, direction, params=None):
    return 1.0 if direction == "up" and bool(row.get("lending_restricted")) else 0.0
