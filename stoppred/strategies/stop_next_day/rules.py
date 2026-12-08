"""条件①〜④・確度・細則 v3.2〜v3.5（B）。設計書 3.3・3.4。

数字はすべて strategies/stop_next_day.toml の [conditions] [confidence] から受け取る。
v3.2（TOB 除外）・v3.5（100円未満除外）は A の universe で済んでいるので、ここでは in_universe で絞るだけ。
v3.4 の「夜間代金100万円未満なら日中PTS」は A の features が pts_session と r に反映済み。
"""
from __future__ import annotations

from typing import Any

import pandas as pd

C1, C2, C3, C4 = "①", "②", "③", "④"
DIRECTIONS = ("up", "down")


class RuleConfigError(ValueError):
    """E21: 閾値の値がおかしい。"""


def _need(d: dict[str, Any], key: str, section: str) -> Any:
    if key not in d:
        raise RuleConfigError(f"stop_next_day.toml [{section}] に {key} がありません")
    return d[key]


def _in_range(v: Any, lo: float, hi: float, name: str) -> None:
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not (lo <= v <= hi):
        raise RuleConfigError(f"{name}={v!r} は範囲 {lo}〜{hi} の外です")


def check_params(params: dict[str, Any]) -> None:
    """起動時の範囲チェック（設計書 E21）。外れたら RuleConfigError。"""
    pts = params.get("pts", {})
    if "night_value_min_yen" in pts:
        _in_range(pts["night_value_min_yen"], 0, 1e12, "pts.night_value_min_yen")
    c = _need(params, "conditions", "")
    for k in ("c1_r_min", "c2_r_min", "c3_r_min", "c4_r_min"):
        _in_range(_need(c, k, "conditions"), -2.0, 2.0, f"conditions.{k}")
    for k in ("c1_night_value_min_yen", "c3_night_value_min_yen"):
        _in_range(_need(c, k, "conditions"), 0, 1e12, f"conditions.{k}")
    if c.get("c3_material", "any") not in ("any", "direction"):
        raise RuleConfigError("conditions.c3_material は any か direction")
    if not set(c.get("c4_directions", [])) <= set(DIRECTIONS):
        raise RuleConfigError("conditions.c4_directions は up / down だけ")
    cf = _need(params, "confidence", "")
    _in_range(_need(cf, "top_r_min", "confidence"), 0.0, 2.0, "confidence.top_r_min")
    _in_range(_need(cf, "mid_r_min", "confidence"), 0.0, 2.0, "confidence.mid_r_min")
    if cf["mid_r_min"] > cf["top_r_min"]:
        raise RuleConfigError("confidence.mid_r_min が top_r_min より大きい")
    h = _need(params, "hit_rate", "")
    _in_range(_need(h, "combo_min_n", "hit_rate"), 0, 100000, "hit_rate.combo_min_n")
    _in_range(_need(h, "day_pts_factor", "hit_rate"), 0.0, 1.0, "hit_rate.day_pts_factor")
    _in_range(_need(h, "reference_rate", "hit_rate"), 0.0, 1.0, "hit_rate.reference_rate")
    for key, v in _need(h, "combo", "hit_rate").items():
        if not key or set(key) - {C1, C2, C3, C4}:
            raise RuleConfigError(f"hit_rate.combo のキー {key!r} は ①〜④ の組み合わせだけ")
        _in_range(v.get("rate"), 0.0, 1.0, f"hit_rate.combo.{key}.rate")
        if "n" in v:
            _in_range(v["n"], 0, 10**7, f"hit_rate.combo.{key}.n")
    bands = _need(h, "r_bands", "hit_rate")
    if not bands:
        raise RuleConfigError("hit_rate.r_bands が空です")
    mins = [b["min"] for b in bands]
    if mins != sorted(mins, reverse=True):
        raise RuleConfigError("hit_rate.r_bands は min の大きい順に並べる")
    for b in bands:
        _in_range(b["min"], -2.0, 2.0, "hit_rate.r_bands.min")
        _in_range(b["rate"], 0.0, 1.0, "hit_rate.r_bands.rate")
    rk = _need(params, "ranking", "")
    _in_range(_need(rk, "sector_cap", "ranking"), 1, 1000, "ranking.sector_cap")
    for name, w in params.get("scorers", {}).items():
        _in_range(w, -1.0, 1.0, f"scorers.{name}")


def _dir_view(f: pd.DataFrame, direction: str) -> pd.DataFrame:
    """1方向ぶんの見方にそろえる（S安は r_down・stop_low・closed_stop_low…）。"""
    up = direction == "up"
    return pd.DataFrame({
        "direction": direction,
        "code": f["code"].values,
        "r": (f["r_up"] if up else f["r_down"]).astype(float).values,
        "stop": (f["stop_high"] if up else f["stop_low"]).values,
        "closed_stop": (f["closed_stop_high"] if up else f["closed_stop_low"]).astype(bool).values,
        "allocation": (f["allocation_high"] if up else f["allocation_low"]).astype(bool).values,
        "material_dir": (f["material_good"] if up else f["material_bad"]).astype(bool).values,
    }, index=f.index)


def conditions_for(f: pd.DataFrame, direction: str, c: dict[str, Any]) -> pd.DataFrame:
    """各銘柄が①〜④のどれに当たるか（列 c1..c4）と組み合わせ文字列 combo を返す。"""
    v = _dir_view(f, direction)
    night = f["pts_night_value"].astype(float).fillna(0.0).values
    any_material = (f["material_good"].astype(bool) | f["material_bad"].astype(bool)).values
    material = v["material_dir"].values if c.get("c3_material", "any") == "direction" else any_material
    r = v["r"].values

    v["c1"] = (r >= c["c1_r_min"]) & (night >= c["c1_night_value_min_yen"])
    v["c2"] = v["closed_stop"].values & (r >= c["c2_r_min"])
    v["c3"] = (material | (night >= c["c3_night_value_min_yen"])) & (r >= c["c3_r_min"])
    if direction in c.get("c4_directions", ["down"]):
        v["c4"] = f["short_sale_trigger"].astype(bool).values & (r >= c["c4_r_min"])
    else:
        v["c4"] = False
    marks = [(col, m) for col, m in (("c1", C1), ("c2", C2), ("c3", C3), ("c4", C4))]
    v["combo"] = [
        "".join(m for col, m in marks if row[col])
        for row in v[["c1", "c2", "c3", "c4"]].to_dict("records")
    ]
    return v


def confidence_of(combo: str, r: float, allocation: bool, cf: dict[str, Any]) -> str:
    """設計書 3.4。④のみは必ず△。"""
    if combo == C4:
        return "△"
    if C1 in combo or r >= cf["top_r_min"] or allocation:
        return "◎"
    if C2 in combo or r >= cf["mid_r_min"]:
        return "○"
    return "△"


def select(features: pd.DataFrame, cfg) -> pd.DataFrame:
    """条件に当たる候補（reference=False）と、参考の補充用の残り（reference=True）を返す。

    1行 = 1銘柄×1方向。列は PREDICTION_COLUMNS の材料になるもの＋判定の内訳。
    """
    p = cfg.params
    c, cf = p["conditions"], p["confidence"]
    suffix = c.get("allocation_suffix", "・配分")
    f = features
    if "in_universe" in f.columns:
        f = f.loc[f["in_universe"].astype(bool)]
    f = f.reset_index(drop=True)
    out = []
    for d in cfg.directions:
        v = conditions_for(f, d, c)
        base = pd.DataFrame({
            "direction": d,
            "code": f["code"],
            "name": f["name"].fillna("").astype(str),
            "sector": f["sector33"].fillna("").astype(str),
            "base": f["base_px"].astype(float),
            "stop": v["stop"].astype(float),
            "pts": f["pts_price"].astype(float),
            "pts_value": f["pts_value"].astype(float),
            "pts_night_value": f["pts_night_value"].astype(float),
            "pts_session": f["pts_session"].astype(str),
            "pts_traded": f["pts_traded"].astype(bool),
            "r": v["r"],
            "combo": v["combo"],
            "allocation": v["allocation"],
            "material": f["material_text"].fillna("").astype(str),
        })
        for col in ("c1", "c2", "c3", "c4"):
            base[col] = v[col].astype(bool)
        # 補助スコア（plugins）が見られるよう、特徴量の列も残す
        extra = [col for col in f.columns if col not in base.columns]
        base = pd.concat([base, f[extra]], axis=1)
        base["reference"] = base["combo"] == ""
        base["conditions"] = base["combo"] + base["allocation"].map(lambda a: suffix if a else "")
        base.loc[base["reference"], "conditions"] = ""
        base["confidence"] = [
            confidence_of(cb, r, a, cf) if cb else p["ranking"].get("reference_confidence", "参考")
            for cb, r, a in zip(base["combo"], base["r"], base["allocation"])
        ]
        base = base.dropna(subset=["base", "stop"])
        out.append(base)
    if not out:
        return pd.DataFrame()
    return pd.concat(out, ignore_index=True)
