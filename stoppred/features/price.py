"""価格の特徴量: 当日のストップ到達・翌日の値幅・PTS と r（設計書 3.1・3.2・v3.3・v3.4、E14）。"""
from __future__ import annotations

import numpy as np
import pandas as pd

from stoppred.core.price_limit import apply_stops


def build_price(quote: pd.DataFrame, master: pd.DataFrame, pts_night: pd.DataFrame,
                pts_day: pd.DataFrame, limit_hits: pd.DataFrame, cfg: dict,
                trade_date, *, night_value_min_yen: float) -> pd.DataFrame:
    """night_value_min_yen は strategies/<名前>.toml の [pts]（パターンごとの値）。"""
    pc = cfg["price"]
    tol = float(pc["stop_match_tolerance"])
    f = quote[["code", "name", "market", "sector33", "prev_close", "open", "high", "low",
               "close", "value"]].copy()
    f = f.rename(columns={"prev_close": "today_base_px"})

    # 当日のストップ値段（当日のマスターは手元に無いので表で計算）
    f = apply_stops(f, "today_base_px", prefix="today_")
    f = f.drop(columns=["today_limit_source"])
    f["closed_stop_high"] = (np.abs(f["close"] - f["today_stop_high"]) <= tol)
    f["closed_stop_low"] = (np.abs(f["close"] - f["today_stop_low"]) <= tol) & (f["close"] < f["today_base_px"])
    f["touched_stop_high"] = (f["high"] >= f["today_stop_high"] - tol) & ~f["closed_stop_high"]
    f["touched_stop_low"] = (f["low"] <= f["today_stop_low"] + tol) & ~f["closed_stop_low"] \
        & (f["low"] < f["today_base_px"])

    # ストップ配分（v3.3）と連続日数
    f["allocation_high"] = False
    f["allocation_low"] = False
    f["limit_consecutive_days"] = np.nan
    if limit_hits is not None and len(limit_hits):
        td = pd.Timestamp(trade_date).normalize()
        h = limit_hits.loc[limit_hits["date"].isna() | (limit_hits["date"].dt.normalize() == td)]
        h = h.drop_duplicates("code", keep="last").set_index("code")
        alloc = f["code"].map(h["allocation"]).fillna(False).astype(bool)
        dirn = f["code"].map(h["direction"]).fillna("")
        up = (dirn == "up") | ((dirn == "") & (f["close"] >= f["today_base_px"]))
        f["allocation_high"] = alloc & up
        f["allocation_low"] = alloc & ~up
        f["limit_consecutive_days"] = f["code"].map(h["consecutive_days"]).astype(float)
        # 配分は終値ストップとして扱う（設計書 3.6: ◎ はストップ配分も含む）
        f["closed_stop_high"] |= f["allocation_high"]
        f["closed_stop_low"] |= f["allocation_low"]
        f["touched_stop_high"] &= ~f["closed_stop_high"]
        f["touched_stop_low"] &= ~f["closed_stop_low"]

    # 翌営業日の値幅: マスター優先。無い銘柄は当日終値を基準に表で計算
    m = master.drop_duplicates("code").set_index("code")
    f["base_px"] = f["code"].map(m["base_px"]).astype(float)
    f["margin_class"] = f["code"].map(m["margin_class"])
    no_master = f["base_px"].isna()
    f.loc[no_master, "base_px"] = f.loc[no_master, "close"]
    f = apply_stops(f, "base_px", master=master)

    # PTS（v3.4: 夜間代金が閾値未満なら日中で判定）
    field = pc["pts_price_field"]
    min_night = float(night_value_min_yen)

    def pick(pts: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
        if pts is None or pts.empty:
            return (pd.Series(np.nan, index=f.index), pd.Series(np.nan, index=f.index))
        p = pts.drop_duplicates("code").set_index("code")
        price = p[field].where(p[field].notna(), p["close"])
        return f["code"].map(price).astype(float), f["code"].map(p["value"]).astype(float)

    n_price, n_value = pick(pts_night)
    d_price, d_value = pick(pts_day)
    f["pts_night_value"] = n_value
    use_night = n_price.notna() & (n_value.fillna(0) >= min_night)
    use_day = ~use_night & d_price.notna() & (d_value.fillna(0) > 0)
    f["pts_session"] = np.where(use_night, "night", np.where(use_day, "day", "none"))
    f["pts_price"] = np.where(use_night, n_price, np.where(use_day, d_price, np.nan))
    f["pts_value"] = np.where(use_night, n_value, np.where(use_day, d_value, np.nan))

    no_trade_tol = float(pc["no_trade_tolerance"])
    traded = f["pts_price"].notna() & (np.abs(f["pts_price"] - f["close"]) > no_trade_tol)
    f["pts_traded"] = traded

    up_w = (f["stop_high"] - f["base_px"]).abs()
    dn_w = (f["base_px"] - f["stop_low"]).abs()
    r_up = (f["pts_price"] - f["base_px"]) / up_w.replace(0, np.nan)
    r_dn = (f["base_px"] - f["pts_price"]) / dn_w.replace(0, np.nan)
    f["r_up"] = r_up.where(traded, 0.0).fillna(0.0).astype(float)
    f["r_down"] = r_dn.where(traded, 0.0).fillna(0.0).astype(float)
    for c in ("closed_stop_high", "closed_stop_low", "touched_stop_high", "touched_stop_low",
              "allocation_high", "allocation_low", "pts_traded"):
        f[c] = f[c].fillna(False).astype(bool)
    return f
