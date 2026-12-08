"""対象銘柄の絞り込み（設計書 2.4・v3.2・v3.5）。

東証プライム・スタンダード・グロースの内国普通株のみ。ETF・ETN・REIT・インフラファンド・
TPM・外国株・優先出資証券は除外。基準値段100円未満、上場後10営業日以内の IPO、
売買停止中、TOB 発表済み、上場廃止日を過ぎた銘柄も除外。
閾値・市場区分の文字は strategies/<名前>.toml の [universe]。
"""
from __future__ import annotations

from datetime import date

import pandas as pd

from stoppred.core.calendar import Calendar
from stoppred.core.io_utils import nfkc


def apply_universe(feat: pd.DataFrame, ucfg: dict, *, events: pd.DataFrame, calendar: Calendar,
                   target_date: date, pts_night: pd.DataFrame | None = None) -> pd.DataFrame:
    """feat に in_universe・exclude_reason を付ける。理由は最初に当たったもの1つ。"""
    out = feat.copy()
    reason = pd.Series("", index=out.index, dtype=object)

    def mark(mask: pd.Series, why: str) -> None:
        nonlocal reason
        reason = reason.where(~(mask & (reason == "")), why)

    inc = [nfkc(x) for x in ucfg.get("markets_include", [])]
    exc = [nfkc(x) for x in ucfg.get("markets_exclude", [])]
    mk = out["market"].map(nfkc)
    mark(~mk.map(lambda m: any(k in m for k in inc)) | mk.map(lambda m: any(k in m for k in exc)),
         "市場区分")

    st_inc = [nfkc(x) for x in ucfg.get("pts_stock_type_include", [])]
    if st_inc and pts_night is not None and len(pts_night):
        st = out["code"].map(pts_night.drop_duplicates("code").set_index("code")["stock_type"])
        bad = st.notna() & ~st.map(lambda v: any(k in nfkc(v) for k in st_inc))
        mark(bad, "銘柄種別")

    min_base = float(ucfg.get("min_base_px", 0))
    mark(out["base_px"].isna(), "基準値段なし")
    mark(out["base_px"] < min_base, f"基準値段{min_base:g}円未満")

    t = pd.Timestamp(target_date)
    if events is not None and len(events):
        ipo_days = int(ucfg.get("ipo_business_days", 0))
        lst = events.loc[events["event"] == "listing"].dropna(subset=["date"])
        if ipo_days and len(lst):
            recent = {c for c, d in zip(lst["code"], lst["date"])
                      if d <= t and calendar.count_business_days(d.date(), target_date) < ipo_days}
            mark(out["code"].isin(recent), f"上場{ipo_days}営業日以内")
        dl = events.loc[(events["event"] == "delisting") & (events["date"] <= t)]
        mark(out["code"].isin(set(dl["code"])), "上場廃止")

    if ucfg.get("exclude_halted", True):
        mark(out["halted"].astype(bool), "売買停止中")
    if ucfg.get("exclude_tob", True):
        mark(out["tob"].astype(bool), "TOB発表済み")

    out["exclude_reason"] = reason
    out["in_universe"] = reason == ""
    return out
