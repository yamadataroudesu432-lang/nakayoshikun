"""◎☆〇× の定義（B）。設計書 3.6。

  ◎ 終値がストップ値段（配分も含む。S高は呼値の切り上げを見る。core/ticks.py）
  ☆ ザラ場で一度ストップ値段に触れたが終値は届かず（S高は高値、S安は安値）
  〇 ストップには届かないが方向は当たり（騰落率が予想方向）
  × 方向が外れ（騰落率0も×）
  － 結果の4本値が無い（売買停止など）。到達にも方向的中にも数えない

騰落率 = 当日終値 ÷ 前日終値 − 1。100株損益は前日終値で建て当日終値で決済
（S安予想は売りから入った扱いで、下がれば利益）。
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from stoppred.core.ticks import closed_at_stop
from stoppred.strategies.base import LABEL_COLUMNS

NO_RESULT = "－"
# LABEL_COLUMNS の後ろに足して返す列（judge.xlsx・judge.json の表示用。足すのは契約上自由）
# judge.json にも載せ、erume（scripts/from_predictor.py）が「一時S高」などの結果や損益表に使う。
DETAIL = ("prev_close", "open", "high", "low", "close")


def label(prediction: pd.DataFrame, prices_after: pd.DataFrame, judge_cfg: dict[str, Any]
          ) -> pd.DataFrame:
    tol = float(judge_cfg["stop_tolerance"])
    lot = float(judge_cfg["lot"])
    after = prices_after[["code", "prev_close", "open", "high", "low", "close"]] \
        .drop_duplicates("code", keep="first")
    m = prediction[["direction", "code", "stop"]].merge(after, on="code", how="left")
    up = (m["direction"] == "up").to_numpy()
    stop = m["stop"].astype(float).to_numpy()
    close = m["close"].astype(float).to_numpy()
    prev = m["prev_close"].astype(float).to_numpy()
    high = m["high"].astype(float).to_numpy()
    low = m["low"].astype(float).to_numpy()
    opn = m["open"].astype(float).to_numpy()
    have = ~(np.isnan(close) | np.isnan(prev))

    with np.errstate(invalid="ignore", divide="ignore"):
        ret = close / prev - 1
    close_hit = np.array([closed_at_stop(c, s, u, tol) for c, s, u in zip(close, stop, up)], dtype=bool)
    touch = np.where(up, high >= stop - tol, low <= stop + tol)
    right = np.where(up, ret > 0, ret < 0)
    mark = np.where(close_hit, "◎", np.where(touch, "☆", np.where(right, "〇", "×")))
    mark = np.where(have, mark, NO_RESULT)
    sign = np.where(up, 1.0, -1.0)
    pnl = (close - prev) * lot * sign
    out = pd.DataFrame({
        "direction": m["direction"], "code": m["code"], "mark": mark,
        "return": np.where(have, ret, np.nan), "pnl_100": np.where(have, pnl, np.nan),
        "reached": np.isin(mark, ["◎", "☆"]),
        "prev_close": prev, "open": opn, "high": high, "low": low, "close": close,
    })
    return out[list(LABEL_COLUMNS) + [c for c in DETAIL if c not in LABEL_COLUMNS]]
