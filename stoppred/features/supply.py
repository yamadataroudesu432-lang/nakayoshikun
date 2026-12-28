"""需給の特徴量: 空売り価格規制（条件④）・取組比率（新C）・貸借申込制限（新D）。

空売り規制は「当日（前営業日）0:00 〜 予想する日 8:00」に新規に抵触したものだけを使う。
08:20:00 の繰越は前日からの持ち越しなので予想する日には効かない（設計書 4章・E20）。
ソースの優先は JAX ナイト → JAX デイ → JPX。
"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

PRIORITY = {"jax_night": 0, "jax_day": 1, "jpx": 2}


def ratio_times(margin: pd.DataFrame) -> pd.Series:
    """銘柄ごとの取組比率を**倍**（売残÷買残。1.0 で売残と買残が同じ）で返す。margin の表は JPX のままの％。"""
    r = pd.to_numeric(margin["short_long_ratio"], errors="coerce") / 100
    return r.groupby(margin["code"].astype(str)).max()


def build_supply(codes: pd.Series, short_sale: pd.DataFrame, margin: pd.DataFrame, *,
                 trade_date: date, target_date: date) -> pd.DataFrame:
    out = pd.DataFrame({"code": codes.values})
    out["short_sale_trigger"] = False
    out["short_sale_time"] = pd.Series(pd.NaT, index=out.index, dtype="datetime64[ns]")
    out["short_sale_source"] = None
    if short_sale is not None and len(short_sale):
        s = short_sale.copy()
        start = pd.Timestamp(trade_date)
        end = pd.Timestamp(target_date) + pd.Timedelta(hours=8)
        s = s.loc[~s["carried_over"] & s["trigger_time"].notna()
                  & (s["trigger_time"] >= start) & (s["trigger_time"] < end)]
        if len(s):
            s["prio"] = s["source"].map(PRIORITY).fillna(9)
            s = s.sort_values(["code", "prio", "trigger_time"]).drop_duplicates("code")
            s = s.set_index("code")
            out["short_sale_trigger"] = out["code"].isin(s.index)
            out["short_sale_time"] = pd.to_datetime(out["code"].map(s["trigger_time"]))
            out["short_sale_source"] = out["code"].map(s["source"])
    out["short_sale_trigger"] = out["short_sale_trigger"].astype(bool)

    out["short_long_ratio"] = np.nan
    out["short_change"] = np.nan
    out["lending_restricted"] = False
    if margin is not None and len(margin):
        g = margin.groupby("code").agg(short_change=("short_change", "max"),
                                       lending_restricted=("lending_restricted", "any"))
        out["short_long_ratio"] = out["code"].map(ratio_times(margin)).astype(float)
        out["short_change"] = out["code"].map(g["short_change"]).astype(float)
        out["lending_restricted"] = out["code"].map(g["lending_restricted"]).fillna(False).astype(bool)
    return out
