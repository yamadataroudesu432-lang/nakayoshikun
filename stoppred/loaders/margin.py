"""信用残（取組比率・売残前日比、新C）と日証金の貸借申込制限（新D）。

取組比率は JPX の表のまま **％**（合計売残高 ÷ 合計買残高 × 100）で返す。データベースの t_margin に貯まる値も％で、
倍に直すのは使う側（features/supply.py の ratio_times）だけ。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from stoppred.core.io_utils import nfkc

COLS = ["code", "short_long_ratio", "short_change", "lending_restricted"]


def _in_times(ratio: pd.Series, own: pd.Series) -> bool:
    """表の値が％でなく倍で書かれているか（「取組倍率」という列名の表など）。売残と買残から計算した倍と、どちらに近いかで決める。"""
    ok = ratio.notna() & (own > 0)
    r, t = ratio[ok], own[ok]
    return bool(ok.any()) and bool(((r - t).abs() < (r - t * 100).abs()).mean() > 0.5)


def load(ctx, logical: str) -> pd.DataFrame:
    fi = ctx.inventory.get(logical)[0]
    df = ctx.apply(logical, ctx.read_raw(fi, logical), fi).df.copy()
    if logical == "margin_balance":
        own = (df["short_balance"] / df["long_balance"].replace(0, np.nan)
               if "short_balance" in df and "long_balance" in df else pd.Series(np.nan, index=df.index))
        if "short_long_ratio" not in df or df["short_long_ratio"].isna().all():
            df["short_long_ratio"] = own * 100
        elif _in_times(df["short_long_ratio"], own):
            df["short_long_ratio"] = df["short_long_ratio"] * 100
        if "short_change" not in df:
            df["short_change"] = np.nan
        df["lending_restricted"] = False
    else:   # lending_restriction
        kws = ctx.cfg["supply"]["lending_keywords"]
        if "text" in df:
            df["lending_restricted"] = df["text"].map(lambda v: any(k in nfkc(v) for k in kws))
        else:
            df["lending_restricted"] = True
        df["short_long_ratio"] = np.nan
        df["short_change"] = np.nan
    df["lending_restricted"] = df["lending_restricted"].astype(bool)
    return df[COLS].reset_index(drop=True)
