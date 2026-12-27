"""Japannext PTS（夜間・日中）の共通処理。"""
from __future__ import annotations

import re
from datetime import date

import numpy as np
import pandas as pd

from stoppred.contracts import DateGateError

COLS = ["code", "name", "open", "high", "low", "close", "vwap", "value", "prev_close",
        "section", "stock_type"]


def _date_in_name(name: str):
    m = re.search(r"(20\d{2})-(\d{2})-(\d{2})", name)
    return date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def load_pts(ctx, logical: str) -> pd.DataFrame:
    """E10: PTS の相場日を確かめる。ファイル名の日付（Japannext_YYYY-MM-DD_…）が相場日と違えば
    別の日のデータとして止める（終了コード2）。

    実ファイル（12/04 夜間）で確かめたところ、PTS の前日比は PTS 自身の前回終値との差で、
    東証終値（＝翌日マスターの base_px）とは 1.7% しか一致しない。なので一致率では止めず、
    「夜間終値と base_px のずれの中央値」を記録だけする（12/04 は 0.56%）。"""
    fi = ctx.inventory.get(logical)[0]
    # 日付違いの Japannext ファイルが何本もある日（例: 11/17夜・11/18夜）は、相場日のものを選ぶ
    same_day = [c for c in ctx.inventory.candidates.get(logical, [])
                if _date_in_name(c.name) == ctx.trade_date]
    if same_day and _date_in_name(fi.name) != ctx.trade_date:
        ctx.warnings.append(f"[{logical}] 相場日 {ctx.trade_date} の {same_day[-1].name} を使う"
                            f"（最新の {fi.name} ではなく）")
        fi = same_day[-1]
    d = _date_in_name(fi.name)
    if d is not None and d != ctx.trade_date:
        raise DateGateError(f"[{logical}] {fi.name}: ファイル名の日付 {d} が相場日 {ctx.trade_date} と違う（E10）",
                            logical=logical, file=fi.name)
    res = ctx.apply(logical, ctx.read_raw(fi, logical), fi)
    df = res.df.copy()
    if d is None:
        from stoppred.loaders.day_ref import undated_pts_day
        other = undated_pts_day(ctx, logical, fi, df)
        if other:
            raise DateGateError(f"[{logical}] {fi.name}（名前に日付なし）は {other[0]} のもので、相場日 {ctx.trade_date} と違う"
                                f"（{other[1]}。E10）", logical=logical, file=fi.name)
    if "prev_close" not in df and "change" in df:
        df["prev_close"] = df["close"] - df["change"]
    elif "prev_close" in df and "change" in df:
        df["prev_close"] = df["prev_close"].fillna(df["close"] - df["change"])
    master = ctx.extra.get("limit_master_df")
    if logical == "pts_night" and master is not None and df["close"].notna().any():
        m = df[["code", "close"]].merge(master[["code", "base_px"]], on="code")
        dev = (m["close"] / m["base_px"] - 1).abs().median() if len(m) else float("nan")
        lim = ctx.cfg["gates"].get("pts_night_close_dev_max", 0.015)   # 正しい日 0.56%（12/04）、別の日 2.3%（10/21 の名前なし）
        ok = not (dev > lim)
        ctx.gate("date_gate:pts_night", "ok" if ok else "warn",
                 f"{fi.name}: 夜間終値と翌日基準値段のずれ（中央値）{dev:.2%}（{len(m)}銘柄）")
        if not ok:
            ctx.warnings.append(f"[{logical}] 夜間終値が翌日基準値段から中央値 {dev:.2%} ずれている"
                                "（別の日の夜間PTSかもしれない）")
    for c in COLS:
        if c not in df:
            df[c] = None if c in ("name", "section", "stock_type") else np.nan
    return df.drop_duplicates("code", keep="last")[COLS].reset_index(drop=True)
