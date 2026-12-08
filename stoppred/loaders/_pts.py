"""Japannext PTS（夜間・日中）の共通処理。"""
from __future__ import annotations

import numpy as np
import pandas as pd

COLS = ["code", "name", "open", "high", "low", "close", "vwap", "value", "prev_close",
        "section", "stock_type"]


def load_pts(ctx, logical: str) -> pd.DataFrame:
    fi = ctx.inventory.get(logical)[0]
    res = ctx.apply(logical, ctx.read_raw(fi, logical), fi)
    df = res.df.copy()
    if "prev_close" not in df and "change" in df:
        df["prev_close"] = df["close"] - df["change"]
    elif "prev_close" in df and "change" in df:
        df["prev_close"] = df["prev_close"].fillna(df["close"] - df["change"])
    for c in COLS:
        if c not in df:
            df[c] = None if c in ("name", "section", "stock_type") else np.nan
    return df.drop_duplicates("code", keep="last")[COLS].reset_index(drop=True)
