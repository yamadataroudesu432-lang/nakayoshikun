"""答え合わせ用の4本値（jpx 日報_株式相場表）。

日報の CSV には日付列が無いので、ファイル名の日付（YYYYMMDD / YYYY-MM-DD）を相場日にする。
基準値段＝後場終値−前日比。高値・安値は前場・後場の大きい方／小さい方。
jpxquote の答え側（quote_today ローダーが振り分け）があればそちらが優先（features 側で選ぶ）。
"""
from __future__ import annotations


import numpy as np
import pandas as pd

from stoppred.contracts import DateGateError, LayoutError

COLS = ["code", "trade_date", "prev_close", "open", "high", "low", "close"]


def date_from_name(name: str):
    from stoppred.core.datefmt import find_date
    d = find_date(name)
    return pd.Timestamp(d) if d else None


def to_ohlc(df: pd.DataFrame) -> pd.DataFrame:
    """日報の前場・後場を1日の4本値にする。後場が無い銘柄は前場終値を終値にする。"""
    df = df.copy()
    nan = pd.Series(np.nan, index=df.index)
    col = lambda c: df[c] if c in df else nan          # noqa: E731
    hi = [c for c in ("am_high", "pm_high") if c in df]
    lo = [c for c in ("am_low", "pm_low") if c in df]
    df["high"] = df[hi].max(axis=1) if hi else np.nan
    df["low"] = df[lo].min(axis=1) if lo else np.nan
    df["open"] = col("am_open").fillna(col("pm_open"))
    df["close"] = df["close"].fillna(col("am_close"))
    df["prev_close"] = df["close"] - df["change"]
    return df


def role_of(ctx, df: pd.DataFrame) -> str:
    """翌日マスターの base_px と比べて input（当日終値＝基準）／result（前日終値＝基準）／unknown。"""
    master = ctx.extra.get("limit_master_df")
    if master is None:
        return "unknown"
    from stoppred.core.gates import classify_quote
    g = ctx.cfg["gates"]
    role, cr, pr = classify_quote(df, master, min_rate=g["date_match_min"],
                                  tol=g["price_match_tolerance"])
    ctx.gate("date_gate:labels_daily", "ok" if role != "unknown" else "warn",
             f"日報: 当日終値=基準 {cr:.1%} / 前日終値=基準 {pr:.1%} → {role}")
    return role


def load(ctx, logical: str) -> pd.DataFrame:
    """答え側の日報だけを labels にする。

    どの日の相場かは中身（翌日マスターとの一致）で決める。input と判定したら予想側の
    データなので答えには使わない（quote_today の代用で使う）。マスターが無く判定できない
    ときだけファイル名の日付に頼る。
    """
    fi = ctx.inventory.get(logical)[0]
    df = to_ohlc(ctx.apply(logical, ctx.read_raw(fi, logical), fi).df)
    ref = ctx.extra.get("day_ref")
    if ref is not None:
        from stoppred.loaders.day_ref import quote_day, text
        day = quote_day(ctx, df, ref)
        if day not in (ctx.trade_date, ctx.target_date) and date_from_name(fi.name) is None:
            raise DateGateError(f"[{logical}] {fi.name} は {text(day)}で、予想日 {ctx.target_date} の相場ではない（{ref.name} と比べた）",
                                logical=logical, file=fi.name)
    role = role_of(ctx, df)
    if role == "result":
        td = pd.Timestamp(ctx.target_date)
    elif role == "input":
        ctx.warnings.append(f"[{logical}] {fi.name} は予想に使う日（{ctx.trade_date}）の相場なので"
                            "答え合わせには使わない")
        return pd.DataFrame(columns=COLS)
    else:
        td = date_from_name(fi.name)
        if td is None:
            raise LayoutError(f"[{logical}] {fi.name}: 相場日が分からない（マスターと合わず、"
                              "ファイル名にも日付が無い）", logical=logical, file=fi.name)
    df["trade_date"] = td
    return df.dropna(subset=["prev_close", "close"])[COLS].reset_index(drop=True)
