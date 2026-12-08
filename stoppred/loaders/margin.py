"""信用残（取組比率・売残前日比、新C）と日証金の貸借申込制限（新D）。"""
from __future__ import annotations

import numpy as np
import pandas as pd

from stoppred.core.io_utils import nfkc

COLS = ["code", "short_long_ratio", "short_change", "lending_restricted"]


def load(ctx, logical: str) -> pd.DataFrame:
    fi = ctx.inventory.get(logical)[0]
    df = ctx.apply(logical, ctx.read_raw(fi, logical), fi).df.copy()
    if logical == "margin_balance":
        if "short_long_ratio" not in df or df["short_long_ratio"].isna().all():
            if "short_balance" in df and "long_balance" in df:
                lb = df["long_balance"].replace(0, np.nan)
                df["short_long_ratio"] = df["short_balance"] / lb
            else:
                df["short_long_ratio"] = np.nan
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
