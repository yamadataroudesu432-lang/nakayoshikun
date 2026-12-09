"""適時開示（TDnet の一覧 tdnet_<YYYYMMDD>.csv）。jpxdetail の「JPX詳細_適時開示」と同じ形にして縦に積む。

TDnet の一覧は「時刻」だけで日付を持たないことが多いので、日付はファイル名の YYYYMMDD
（日付の列があればそちら）から補う。jpxdetail と違い分類コードは無い（category は空）。
読めた日付は ctx.extra["tdnet_dates"] に残す（材料のカバー率の判定に使う）。
"""
from __future__ import annotations

import re
from datetime import datetime

import pandas as pd

from stoppred.contracts import LayoutError
from stoppred.core.io_utils import to_datetime

COLS = ["code", "disclosed_at", "category", "title"]
_DATE_IN_NAME = re.compile(r"(20\d{2})-?(\d{2})-?(\d{2})")


def date_of_name(name: str) -> datetime | None:
    m = _DATE_IN_NAME.search(name)
    if not m:
        return None
    try:
        return datetime(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None


def _when(row, default_date) -> pd.Timestamp:
    d = default_date
    if "disclosed_date" in row and row["disclosed_date"] not in (None, ""):
        dd = to_datetime(row["disclosed_date"])
        if not pd.isna(dd):
            d = dd
    return to_datetime(row["disclosed_at"], default_date=d)


def load(ctx, logical: str) -> pd.DataFrame:
    frames = []
    dates: set = set(ctx.extra.get("tdnet_dates", set()))
    for fi in ctx.inventory.get(logical):
        try:
            df = ctx.apply(logical, ctx.read_raw(fi, logical), fi).df
        except LayoutError as e:              # 1本だけ読めないときは飛ばす
            ctx.warnings.append(f"[{logical}] {fi.name} は読めないので使わない: {e}")
            continue
        d0 = date_of_name(fi.name)
        when = df.apply(_when, axis=1, args=(d0,)) if len(df) else pd.Series(dtype="datetime64[ns]")
        df = df.assign(disclosed_at=pd.to_datetime(when, errors="coerce"))
        bad = int(df["disclosed_at"].isna().sum())
        if bad:
            ctx.warnings.append(f"[{logical}] {fi.name}: 日時が分からない {bad} 行を使わない")
            df = df.loc[df["disclosed_at"].notna()]
        if d0 is not None:
            dates.add(d0.date())
        dates.update(df["disclosed_at"].dt.date.unique())
        frames.append(df)
    if not frames:
        raise LayoutError(f"[{logical}] 読める TDnet 一覧が無い", logical=logical)
    df = pd.concat(frames, ignore_index=True)
    df["category"] = None
    ctx.extra["tdnet_dates"] = dates
    ctx.gate("tdnet", "ok", f"TDnet {len(df)} 件（{', '.join(sorted(str(d) for d in dates))}）")
    return df.drop_duplicates(COLS)[COLS].reset_index(drop=True)
