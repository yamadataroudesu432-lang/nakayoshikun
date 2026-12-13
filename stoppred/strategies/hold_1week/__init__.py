"""1週間保有パターン（B）。設計書 13章。

予想する日 D の朝に、前営業日までの特徴量から「D の始値で買い、D から数えて5営業日目
（horizon_days）の終値で売る」と上がりそうな銘柄を n 銘柄出す。AI・機械学習は使わず、
strategies/hold_1week.toml の点数表の足し算だけで並べる。

    st = load_strategy("hold_1week")
    pred = st.score(st.select(fs.table, st.cfg), st.cfg)
    lab  = st.label(pred, prices)   # prices は D〜D+4 の4本値（trade_date 列で日を見分ける）

答え合わせ（騰落率 = 決済日の終値 ÷ D の始値 − 1。始値が無ければ D の基準値段）:
  ◎ 騰落率 ≥ big_return / ☆ ≥ reach_return / 〇 > 0 / × ≤ 0 / － 4本値なし
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from stoppred.strategies.base import LABEL_COLUMNS, PREDICTION_COLUMNS, Strategy, StrategyConfig

NO_RESULT = "－"
DETAIL_COLUMNS = ("day_return", "value", "score", "function")
LABEL_DETAIL = ("entry_px", "exit_px", "entry_date", "exit_date")


def _num(s: pd.Series | Any, index=None) -> pd.Series:
    return pd.to_numeric(s, errors="coerce").astype(float)


class ConfigError(ValueError):
    """hold_1week.toml の値が足りない・範囲外（E21 と同じ扱い）。"""


def check_params(p: dict[str, Any]) -> None:
    """起動時の範囲チェック（E21 と同じ考え方）。"""
    need = {"select": ("min_value_yen", "min_day_return", "max_day_return", "min_r_up"),
            "score": ("w_day_return", "w_r_up", "w_value", "w_sector", "sector_top", "w_supply",
                      "supply_ratio_max", "w_material", "max_per_sector"),
            "confidence": ("top_score_min", "mid_score_min"),
            "judge": ("lot", "reach_return", "big_return")}
    for sec, keys in need.items():
        for k in keys:
            if k not in p.get(sec, {}):
                raise ConfigError(f"hold_1week.toml: [{sec}] {k} がありません")
    s = p["select"]
    if not (-1 < s["min_day_return"] < s["max_day_return"] <= 1):
        raise ConfigError("hold_1week.toml: [select] min_day_return < max_day_return ≤ 1 にしてください")
    for k in ("◎", "○", "△"):
        v = p.get("hit_rate", {}).get(k)
        if v is None or not (0 <= float(v) <= 1):
            raise ConfigError(f"hold_1week.toml: [hit_rate] {k} は 0〜1")
    j = p["judge"]
    if not (0 < j["reach_return"] <= j["big_return"]):
        raise ConfigError("hold_1week.toml: [judge] 0 < reach_return ≤ big_return にしてください")
    c = p["confidence"]
    if c["mid_score_min"] > c["top_score_min"]:
        raise ConfigError("hold_1week.toml: [confidence] mid_score_min ≤ top_score_min にしてください")


class Hold1Week(Strategy):
    name = "hold_1week"

    def __init__(self, cfg: StrategyConfig):
        check_params(cfg.params)
        super().__init__(cfg)
        self.warnings: list[str] = []

    # ---- select -------------------------------------------------------------
    def select(self, features: pd.DataFrame, cfg: StrategyConfig) -> pd.DataFrame:
        s = cfg.params["select"]
        f = features.copy()
        if "in_universe" in f:
            f = f.loc[f["in_universe"].astype(bool)]
        base = _num(f["today_base_px"])
        close = _num(f["close"])
        with np.errstate(invalid="ignore", divide="ignore"):
            f["day_return"] = close / base - 1
        f["value"] = _num(f["value"])
        keep = (f["value"] >= float(s["min_value_yen"])) \
            & (f["day_return"] > float(s["min_day_return"])) \
            & (f["day_return"] <= float(s["max_day_return"])) \
            & (_num(f["r_up"]).fillna(0) >= float(s["min_r_up"]))
        if s.get("exclude_closed_stop_high", True):
            keep &= ~f["closed_stop_high"].astype(bool)
        if s.get("exclude_material_bad", True):
            keep &= ~f["material_bad"].astype(bool)
        out = f.loc[keep.fillna(False)].copy()
        out["direction"] = "up"
        return out.reset_index(drop=True)

    # ---- score --------------------------------------------------------------
    def _points(self, c: pd.DataFrame, cfg: StrategyConfig) -> pd.DataFrame:
        w = cfg.params["score"]
        s = cfg.params["select"]
        c = c.copy()
        dr = (c["day_return"] / float(s["max_day_return"])).clip(0, 1)
        r = _num(c["r_up"]).fillna(0).clip(0, 1)
        vrank = c["value"].rank(pct=True, method="average").fillna(0)
        sec = (_num(c["sector_rank_up"]) <= float(w["sector_top"])).fillna(False).astype(float)
        sup = ((_num(c["short_long_ratio"]) <= float(w["supply_ratio_max"]))
               & (_num(c["short_change"]) > 0)).fillna(False).astype(float)
        mat = c["material_good"].astype(bool).astype(float)
        c["p_day_return"] = dr * w["w_day_return"]
        c["p_r_up"] = r * w["w_r_up"]
        c["p_value"] = vrank * w["w_value"]
        c["p_sector"] = sec * w["w_sector"]
        c["p_supply"] = sup * w["w_supply"]
        c["p_material"] = mat * w["w_material"]
        pcols = ["p_day_return", "p_r_up", "p_value", "p_sector", "p_supply", "p_material"]
        c["score"] = c[pcols].sum(axis=1).round(6)
        tags = []
        for _, row in c.iterrows():
            t = []
            if row["p_sector"] > 0:
                t.append("業種")
            if row["p_supply"] > 0:
                t.append("需給")
            if row["p_material"] > 0:
                t.append("材料")
            tags.append("・".join(t))
        c["conditions"] = tags
        return c

    def score(self, candidates: pd.DataFrame, cfg: StrategyConfig) -> pd.DataFrame:
        self.warnings = []
        cols = list(PREDICTION_COLUMNS) + list(DETAIL_COLUMNS)
        if cfg.n_for("up") <= 0:                # 設定で上昇 0 銘柄（[count]）: 何も出さない
            return pd.DataFrame(columns=cols)
        if candidates is None or candidates.empty:
            self.warnings.append(f"条件該当が 0（{cfg.n} 未満）")
            return pd.DataFrame(columns=cols)
        c = self._points(candidates, cfg)
        c = c.sort_values(["score", "day_return", "value", "code"],
                          ascending=[False, False, False, True], kind="mergesort")
        cap = int(cfg.params["score"]["max_per_sector"])
        if cap > 0:
            c = c.loc[c.groupby(c["sector33"].fillna("")).cumcount() < cap]
        n = cfg.n_for("up")                     # 設定の銘柄数（[count] の上昇）
        c = c.head(n).copy()
        if len(c) < n:
            self.warnings.append(f"条件該当が {len(c)}（{n} 未満）")
        cf = cfg.params["confidence"]
        hr = cfg.params["hit_rate"]
        c["confidence"] = np.where(c["score"] >= cf["top_score_min"], "◎",
                                   np.where(c["score"] >= cf["mid_score_min"], "○", "△"))
        c["hit_rate"] = c["confidence"].map(lambda k: float(hr[k]))
        c["rank"] = np.arange(1, len(c) + 1)
        c["base"] = _num(c["base_px"]).fillna(_num(c["close"]))
        c["stop"] = _num(c["stop_high"])
        c["pts"] = _num(c["pts_price"])
        c["pts_value"] = _num(c["pts_value"])
        c["r"] = _num(c["r_up"]).fillna(0).round(6)
        c["material"] = c["material_text"].fillna("").astype(str)
        c["sector"] = c["sector33"].fillna("").astype(str)
        c["reference"] = False
        c["reason"] = [self.reason(row) for _, row in c.iterrows()]
        fn = cfg.params.get("function_name", "hold_1week {conditions}")
        c["function"] = [fn.format(conditions=t).strip() for t in c["conditions"]]
        return c[cols].reset_index(drop=True)

    # ---- label --------------------------------------------------------------
    def label(self, prediction: pd.DataFrame, prices_after: pd.DataFrame) -> pd.DataFrame:
        j = self.cfg.params["judge"]
        lot = float(j["lot"])
        px = prices_after.copy()
        px["code"] = px["code"].astype(str)
        if "trade_date" in px and px["trade_date"].notna().any():
            px["trade_date"] = pd.to_datetime(px["trade_date"])
            px = px.sort_values(["code", "trade_date"], kind="mergesort")
        first = px.drop_duplicates("code", keep="first").set_index("code")
        last = px.drop_duplicates("code", keep="last").set_index("code")
        m = prediction[["direction", "code", "base"]].copy()
        m["code"] = m["code"].astype(str)
        entry = _num(m["code"].map(first["open"]))
        entry = entry.fillna(_num(m["code"].map(first["prev_close"])))
        entry = entry.fillna(_num(m["base"]))
        exit_ = _num(m["code"].map(last["close"]))
        have = entry.notna() & exit_.notna() & m["code"].isin(last.index)
        with np.errstate(invalid="ignore", divide="ignore"):
            ret = exit_ / entry - 1
        mark = np.where(ret >= j["big_return"], "◎",
                        np.where(ret >= j["reach_return"], "☆",
                                 np.where(ret > 0, "〇", "×")))
        mark = np.where(have, mark, NO_RESULT)
        has_date = "trade_date" in first.columns
        out = pd.DataFrame({
            "direction": m["direction"].to_numpy(), "code": m["code"].to_numpy(), "mark": mark,
            "return": np.where(have, ret, np.nan),
            "pnl_100": np.where(have, (exit_ - entry) * lot, np.nan),
            "reached": np.isin(mark, ["◎", "☆"]),
            "entry_px": entry.to_numpy(), "exit_px": exit_.to_numpy(),
            "entry_date": m["code"].map(first["trade_date"]).to_numpy() if has_date else None,
            "exit_date": m["code"].map(last["trade_date"]).to_numpy() if has_date else None,
        })
        return out[list(LABEL_COLUMNS) + list(LABEL_DETAIL)]

    # ---- reason -------------------------------------------------------------
    def reason(self, row: pd.Series) -> str:
        parts = [f"【1週間保有】当日 {row['day_return']:+.1%}",
                 f"代金 {float(row['value']) / 1e8:,.1f}億円"]
        r = row.get("r_up")
        if pd.notna(r):
            parts.append(f"r={float(r):+.3f}")
        if row.get("p_sector", 0) > 0:
            parts.append(f"業種上位（{row.get('sector33', '')}）")
        if row.get("p_supply", 0) > 0:
            parts.append("売り長で売残増")
        mt = row.get("material_text")
        if row.get("p_material", 0) > 0 and isinstance(mt, str) and mt:
            parts.append(mt)
        parts.append(f"点数 {float(row['score']):.2f}")
        return "、".join(parts) + "。"

    @property
    def few_candidates(self) -> bool:
        return any("未満" in w and "条件該当" in w for w in self.warnings)


STRATEGY = Hold1Week
