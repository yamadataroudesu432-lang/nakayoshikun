"""適時開示（TDnet の一覧）。抽出ロイド君の原本 tdnet_<公開日YYYYMMDD>.csv。

JPX詳細（jpxdetail）は1社ずつ取るので全銘柄だと5時間を超える。TDnet の一覧は1日分が
数ページで取れ、その日に出た開示が全部載っている。抽出ロイド君の一括「ストップ予想」は
大引け後に当日分、翌朝に前営業日〜今日の各日を取る（同じ日の分は collect が新しい方を残す）。

開示日時は、ファイル名の公開日と「時刻」列（HH:MM）を合わせて作る。分類コードは無い
（ETF の除外は jpxdetail の分類コードで行っている。TDnet の一覧には ETF の開示も載るが、
ETF は universe（features）に入らないので材料の判定には効かない）。
"""
from __future__ import annotations

import re

import pandas as pd

from stoppred.contracts import LayoutError
from stoppred.loaders.disclosure import COLS

_DATE = re.compile(r"(20\d{2})(\d{2})(\d{2})")


def date_of(name: str):
    m = _DATE.search(name)
    return pd.Timestamp(f"{m.group(1)}-{m.group(2)}-{m.group(3)}") if m else None


def load(ctx, logical: str) -> pd.DataFrame:
    frames, days = [], []
    for fi in ctx.inventory.get(logical):
        d = date_of(fi.name)
        if d is None:
            ctx.warnings.append(f"[{logical}] {fi.name}: ファイル名に公開日が無いので使わない")
            continue
        try:
            res = ctx.apply(logical, ctx.read_raw(fi, logical), fi, check_rows=False, check_known=False)
        except LayoutError as e:
            ctx.warnings.append(f"[{logical}] {fi.name} は読めないので使わない: {e}")
            continue
        df = res.df.copy()
        t = df["disclosed_time"].fillna("").astype(str).str.extract(r"(\d{1,2}):(\d{2})")
        delta = pd.to_timedelta(t[0].astype(float), unit="h") + pd.to_timedelta(t[1].astype(float), unit="m")
        df["disclosed_at"] = d + delta
        df["category"] = None
        frames.append(df)
        days.append(d.date())
    if not frames:
        raise LayoutError(f"[{logical}] 読める TDnet の一覧が無い", logical=logical)
    ctx.extra["tdnet_days"] = sorted(set(days))
    ctx.gate("disclosure_tdnet", "ok", "TDnet 公開日 " + "・".join(f"{x:%m/%d}" for x in sorted(set(days))))
    df = pd.concat(frames, ignore_index=True)
    return df.drop_duplicates(COLS)[COLS].reset_index(drop=True)
