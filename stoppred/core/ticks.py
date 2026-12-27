"""東証の呼値の単位（値段の刻み）と「終値がストップ値段か」の判定（設計書 3.6、KI-36）。

東証は、基準値段＋制限値幅が呼値の刻みに乗らないとき、刻みに乗る値段まで切り上げてストップ高とする。
JAX の値幅表（max_px）も制限値幅表からの計算も切り上げ前の値段なので、終値と「＝」で比べると数え漏れる
（例: 2026-10-29 の 3778 は計算 3,467 円・終値 3,470 円）。

呼値の表は TOPIX500・ETF とそれ以外で違うが、どの銘柄がどちらかは入力から分からない。そこで
「切り上げ前の値段」から「それ以外の銘柄の刻みで切り上げた値段」までの間の終値をストップ高とみなす。
細かい刻みの銘柄はストップ高が切り上げ前の値段に近く、それより上では約定しないので、幅を持たせても誤らない。

ストップ安は今までどおり「＝」で比べる。切り上げた値段を安値の側に当てると、細かい刻みの銘柄が
その値段を通っただけで届いたことになる（実例: 6890 計算 6,451 円・安値 6,458 円）。
"""
from __future__ import annotations

import bisect
import math

# 「その他の銘柄」の表。(この値段以下, 刻み)。
# https://www.jpx.co.jp/equities/trading/domestic/07.html （2026-12-27 確認。2027-03-01 に決め方が変わる予定）
TICKS: tuple[tuple[float, float], ...] = (
    (3_000, 1), (5_000, 5), (30_000, 10), (50_000, 50), (300_000, 100), (500_000, 500),
    (3_000_000, 1_000), (5_000_000, 5_000), (30_000_000, 10_000), (50_000_000, 50_000),
    (math.inf, 100_000),
)
_BOUNDS = [b for b, _ in TICKS]


def tick_size(price: float) -> float:
    return TICKS[bisect.bisect_left(_BOUNDS, price)][1]


def round_up(price: float) -> float:
    """呼値の刻みに乗る値段まで切り上げる（乗っていればそのまま）。"""
    t = tick_size(price)
    return math.ceil(round(price / t, 9)) * t


def closed_at_stop(close: float | None, stop: float | None, up: bool, tol: float) -> bool:
    """終値がストップ値段か（◎ の判定）。値が無ければ False。"""
    if close is None or stop is None or math.isnan(close) or math.isnan(stop):
        return False
    if abs(close - stop) <= tol:
        return True
    return up and stop < close <= round_up(stop) + tol
