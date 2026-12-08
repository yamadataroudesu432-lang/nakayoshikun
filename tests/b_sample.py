"""B の見本の特徴量表（設計書 15.4 段階1）。A の features が無くても B のテストが動くようにする。

contracts.FEATURE_COLUMNS どおりの列を持つ表を、銘柄ごとの上書きだけで作る。
数字は設計書の実例（12/04・12/07）を元にした見本で、実データではない。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from stoppred.contracts import FEATURE_COLUMNS, validate_features

_DEFAULTS = {
    "bool": False, "float": np.nan, "int": np.nan, "str": "", "datetime": pd.NaT, "code": "",
}


def row(code: str, **kw) -> dict:
    d = {c.name: _DEFAULTS[c.dtype] for c in FEATURE_COLUMNS}
    d.update({
        "code": code, "name": f"見本{code}", "market": "グロース（内国株式）",
        "sector33": "サービス業", "in_universe": True, "today_base_px": 1000.0,
        "close": 1000.0, "base_px": 1000.0, "stop_high": 1150.0, "stop_low": 850.0,
        "limit_source": "master", "pts_session": "night", "pts_price": 1000.0,
        "pts_value": 0.0, "pts_night_value": 0.0, "pts_traded": False,
        "r_up": 0.0, "r_down": 0.0,
    })
    d.update(kw)
    if "r_up" in kw and "r_down" not in kw:
        d["r_down"] = -kw["r_up"]
    if "r_down" in kw and "r_up" not in kw:
        d["r_up"] = -kw["r_down"]
    return d


def table(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    for c in FEATURE_COLUMNS:
        if c.dtype == "bool":
            df[c.name] = df[c.name].astype(bool)
        elif c.dtype in ("float", "int"):
            df[c.name] = df[c.name].astype(float)
        elif c.dtype == "datetime":
            df[c.name] = pd.to_datetime(df[c.name])
    validate_features(df)
    return df


def sample_features() -> pd.DataFrame:
    """12/07→12/08 を模した見本。S高側は条件該当4・S安側は2で、残りは参考で補う形。"""
    M = 10_000_000
    return table([
        # ①②③ 終値S高・夜間PTSでS高張り付き・代金大（例: 4498 基準1,790→S高2,190）
        row("4498", sector33="情報・通信業", base_px=2190, stop_high=2690, stop_low=1690,
            closed_stop_high=True, pts_price=2690, pts_value=3.2 * M, pts_night_value=3.2 * M,
            pts_traded=True, r_up=1.0),
        # ①③ 夜間PTS r=0.95・代金1,520万円（例: 1887 基準498→S高578）
        row("1887", sector33="建設業", base_px=498, stop_high=578, stop_low=418,
            pts_price=574, pts_value=15_200_000, pts_night_value=15_200_000, pts_traded=True,
            r_up=0.95),
        # ②③・配分（例: 3858 ストップ配分）
        row("3858", sector33="情報・通信業", base_px=519, stop_high=599, stop_low=439,
            closed_stop_high=True, allocation_high=True, pts_price=560, pts_value=1.5 * M,
            pts_night_value=1.5 * M, pts_traded=True, r_up=0.5125,
            material_good=True, material_text="好材料: 上方修正"),
        # ③ 好材料・r=0.30（英字コード）
        row("657A", sector33="情報・通信業", base_px=1000, stop_high=1300, stop_low=700,
            pts_price=1090, pts_value=2_000_000, pts_night_value=2_000_000, pts_traded=True,
            r_up=0.30, material_good=True, material_text="好材料: 業務提携"),
        # ③ だが4つ目の情報・通信業 → 業種上限で飛ばされる
        row("9999", sector33="情報・通信業", base_px=800, stop_high=950, stop_low=650,
            pts_price=840, pts_value=12 * M, pts_night_value=12 * M, pts_traded=True, r_up=0.2667),
        # 日中PTSで判定（夜間代金50万円）r=0.6・好材料 → ③、到達率は半分
        row("7007", sector33="小売業", base_px=720, stop_high=820, stop_low=620,
            pts_session="day", pts_price=780, pts_value=3_000_000, pts_night_value=500_000,
            pts_traded=True, r_up=0.6, material_good=True, material_text="好材料: 増配"),
        # 条件外（参考候補）
        row("1001", sector33="電気機器", r_up=0.20, pts_price=1030, pts_traded=True, pts_value=100_000),
        row("1002", sector33="電気機器", r_up=0.10, pts_price=1015, pts_traded=True, pts_value=100_000),
        row("1003", sector33="化学", r_up=0.05),
        # S安: ②④ 終値S安・空売り規制（例: 2354）
        row("2354", sector33="情報・通信業", base_px=700, stop_high=800, stop_low=600,
            closed_stop_low=True, short_sale_trigger=True, short_sale_source="jax_night",
            pts_price=690, pts_value=800_000, pts_night_value=800_000, pts_traded=True, r_down=0.1),
        # S安: ④のみ・r=1.0 でも△
        row("7003", sector33="機械", base_px=900, stop_high=1050, stop_low=750,
            short_sale_trigger=True, pts_price=750, pts_value=300_000, pts_night_value=300_000,
            pts_traded=True, r_down=1.0),
        # universe 外（ETF）→ 出てこない
        row("1306", in_universe=False, exclude_reason="ETF", r_up=1.5,
            pts_value=50 * M, pts_night_value=50 * M, pts_traded=True),
    ])
