"""到達率見積り・補助スコア・業種上限・参考の補充（B）。設計書 3.5。

数字はすべて strategies/stop_next_day.toml の [hit_rate] [ranking] [scorers] から受け取る。
"""
from __future__ import annotations

import importlib.util
import logging
from pathlib import Path
from typing import Any, Callable

import pandas as pd

log = logging.getLogger(__name__)

PLUGINS_DIR = Path(__file__).resolve().parents[3] / "plugins"


def band_rate(r: float, h: dict[str, Any]) -> float:
    for b in h["r_bands"]:
        if r >= b["min"]:
            return float(b["rate"])
    return float(h.get("below", {}).get("rate", 0.0))


def combo_rate(combo: str, h: dict[str, Any]) -> float | None:
    """組み合わせ別到達率。表に無い・件数不足なら None（r帯だけを使う）。"""
    e = h["combo"].get(combo)
    if e is None:
        return None
    if "n" in e and e["n"] < h["combo_min_n"]:
        return None
    return float(e["rate"])


def hit_rate(combo: str, r: float, pts_session: str, h: dict[str, Any]) -> float:
    """到達率見積り = (組み合わせ別 + r帯別) ÷ 2。日中PTSだけの行は day_pts_factor 倍。"""
    br = band_rate(r, h)
    cr = combo_rate(combo, h)
    rate = br if cr is None else (cr + br) / 2
    if pts_session == "day":
        rate *= h["day_pts_factor"]
    return rate


# ---------------------------------------------------------------------------
# 補助スコア（plugins/<名前>.py の score(row, direction) -> float）
# ---------------------------------------------------------------------------
def load_scorer(name: str, plugins_dir: Path = PLUGINS_DIR) -> Callable[..., float]:
    path = plugins_dir / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"stoppred_plugin_{name}", path)
    if spec is None or spec.loader is None or not path.exists():
        raise FileNotFoundError(f"plugins/{name}.py がありません")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.score


def scorer_points(c: pd.DataFrame, scorers: dict[str, float], warnings: list[str],
                  plugins_dir: Path = PLUGINS_DIR) -> pd.Series:
    """有効な（加点幅が0でない）プラグインの加点を合計。例外は加点0でログに残し、予想は止めない。"""
    total = pd.Series(0.0, index=c.index)
    for name, weight in scorers.items():
        if not weight:
            continue
        try:
            fn = load_scorer(name, plugins_dir)
        except Exception as e:  # noqa: BLE001
            warnings.append(f"補助スコア {name} を読めないので加点0: {e}")
            continue
        pts = []
        failed = 0
        for _, row in c.iterrows():
            try:
                pts.append(float(fn(row, row["direction"])) * weight)
            except Exception:  # noqa: BLE001
                pts.append(0.0)
                failed += 1
        if failed:
            warnings.append(f"補助スコア {name}: {failed} 銘柄で例外（加点0）")
        total = total + pd.Series(pts, index=c.index)
    return total


def _take(g: pd.DataFrame, n: int, cap: int, taken_sectors: dict[str, int]) -> list[int]:
    picked = []
    for idx, row in g.iterrows():
        if len(picked) >= n:
            break
        sec = row["sector"]
        if sec and taken_sectors.get(sec, 0) >= cap:
            continue
        taken_sectors[sec] = taken_sectors.get(sec, 0) + 1
        picked.append(idx)
    return picked


def rank(candidates: pd.DataFrame, cfg, warnings: list[str] | None = None,
         plugins_dir: Path = PLUGINS_DIR) -> pd.DataFrame:
    """候補に到達率見積りを付け、各方向 n 銘柄を選んで rank を振る。

    並び: 到達率見積り＋補助スコア の降順 → r の降順 → PTS売買代金の降順 → コード昇順（決定的にするため）。
    参考（条件外）は条件該当の後ろにだけ置く。
    """
    warnings = warnings if warnings is not None else []
    p = cfg.params
    h, rk = p["hit_rate"], p["ranking"]
    if candidates.empty:
        return candidates.assign(rank=pd.Series(dtype=int), hit_rate=pd.Series(dtype=float))
    c = candidates.copy()
    c["hit_rate"] = [
        float(h["reference_rate"]) if ref else hit_rate(cb, r, s, h)
        for cb, r, s, ref in zip(c["combo"], c["r"], c["pts_session"], c["reference"])
    ]
    c["bonus"] = scorer_points(c.loc[~c["reference"]], p.get("scorers", {}), warnings, plugins_dir) \
        .reindex(c.index).fillna(0.0)
    c["score"] = (c["hit_rate"] + c["bonus"]).clip(0.0, 1.0)
    c["_pv"] = c["pts_value"].fillna(-1.0)
    c = c.sort_values(["reference", "score", "r", "_pv", "code"],
                      ascending=[True, False, False, False, True], kind="mergesort")

    # 反対の方向で条件に当たった銘柄は、参考として出さない（S安予想の銘柄をS高の参考に置かない）
    cond_codes = {d: set(c.loc[(c["direction"] == d) & ~c["reference"], "code"]) for d in cfg.directions}
    out = []
    for d in cfg.directions:
        g = c.loc[c["direction"] == d]
        others = set().union(*(v for k, v in cond_codes.items() if k != d))
        g = g.loc[~(g["reference"] & g["code"].isin(others))]
        sectors: dict[str, int] = {}
        picked = _take(g.loc[~g["reference"]], cfg.n, rk["sector_cap"], sectors)
        if len(picked) < cfg.n and rk.get("fill_reference", True):
            picked += _take(g.loc[g["reference"]], cfg.n - len(picked), rk["sector_cap"], sectors)
        sel = g.loc[picked].copy()
        sel["rank"] = range(1, len(sel) + 1)
        out.append(sel)
        n_cond = int((~sel["reference"]).sum())
        if n_cond < cfg.n:
            label = "S高" if d == "up" else "S安"
            warnings.append(f"{label}の条件該当が {n_cond} 銘柄（{cfg.n} 未満）。"
                            f"参考で {len(sel) - n_cond} 銘柄補った")
    res = pd.concat(out) if out else c.iloc[0:0]
    suffix = rk.get("reference_name_suffix", "（参考）")
    res.loc[res["reference"], "name"] = res.loc[res["reference"], "name"] + suffix
    return res.drop(columns=["_pv"]).reset_index(drop=True)
