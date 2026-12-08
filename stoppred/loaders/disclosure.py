"""適時開示（JPX詳細_適時開示）。分類 2101〜2106（ETF）は捨てる。"""
from __future__ import annotations

import pandas as pd

from stoppred.core.io_utils import to_datetime

COLS = ["code", "disclosed_at", "category", "title"]


def load(ctx, logical: str) -> pd.DataFrame:
    frames = []
    for fi in ctx.inventory.get(logical):
        res = ctx.apply(logical, ctx.read_raw(fi, logical), fi)
        frames.append(res.df)
    df = pd.concat(frames, ignore_index=True)
    if "disclosed_time" in df:
        # 日付と時刻が別の列なら合わせる
        def merge(row):
            d = row["disclosed_at"]
            t = str(row["disclosed_time"] or "").strip()
            if pd.isna(d) or not t or (d.hour or d.minute):
                return d
            return to_datetime(t, default_date=d)
        df["disclosed_at"] = pd.to_datetime(df.apply(merge, axis=1), errors="coerce")
    if "category" not in df:
        df["category"] = None
    etf = set(str(x) for x in ctx.cfg["material"]["etf_categories"])
    df["category"] = df["category"].map(lambda v: None if v is None else str(v).split(".")[0].strip())
    df = df.loc[~df["category"].isin(etf)]
    return df.drop_duplicates(COLS)[COLS].reset_index(drop=True)
