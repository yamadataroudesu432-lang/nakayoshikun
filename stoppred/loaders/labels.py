"""答え合わせ用の4本値（jpx 日報_株式相場表）。

日報の CSV には日付列が無いので、ファイル名の日付（YYYYMMDD / YYYY-MM-DD）を相場日にする。
基準値段＝後場終値−前日比。高値・安値は前場・後場の大きい方／小さい方。
jpxquote の答え側（quote_today ローダーが振り分け）があればそちらが優先（features 側で選ぶ）。
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

from stoppred.contracts import LayoutError

COLS = ["code", "trade_date", "prev_close", "open", "high", "low", "close"]


def date_from_name(name: str):
    m = re.search(r"(20\d{2})[-_]?(\d{2})[-_]?(\d{2})", name)
    return pd.Timestamp(f"{m.group(1)}-{m.group(2)}-{m.group(3)}") if m else None


def load(ctx, logical: str) -> pd.DataFrame:
    fi = ctx.inventory.get(logical)[0]
    td = date_from_name(fi.name)
    if td is None:
        raise LayoutError(f"[{logical}] {fi.name}: ファイル名に相場日が無い（日報は日付列が無いので必須）",
                          logical=logical, file=fi.name)
    df = ctx.apply(logical, ctx.read_raw(fi, logical), fi).df.copy()
    hi = [c for c in ("am_high", "pm_high") if c in df]
    lo = [c for c in ("am_low", "pm_low") if c in df]
    df["high"] = df[hi].max(axis=1) if hi else np.nan
    df["low"] = df[lo].min(axis=1) if lo else np.nan
    df["open"] = df["am_open"] if "am_open" in df else np.nan
    df["prev_close"] = df["close"] - df["change"]
    df["trade_date"] = td
    return df.dropna(subset=["prev_close", "close"])[COLS].reset_index(drop=True)
