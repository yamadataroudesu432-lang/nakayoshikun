"""★ 予想パターンの共通の型（設計書 13.2）。

各パターンは次の4つだけを持つ。共通部品（core・loaders・features・evaluate・writers）は
この4つ以外を呼ばない。

  select(features, cfg)        -> 候補の表（1行 = 1銘柄×1方向）
  score(candidates, cfg)       -> 点数と順位を付けた表（各方向 n 銘柄に絞る）
  label(prediction, prices_after) -> 正解の表（horizon_days 後の値で判定）
  reason(row)                  -> 定型の理由文

候補・予想の表が必ず持つ列は PREDICTION_COLUMNS。足すのは自由、消すのは合意が要る。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

# 予想の表の最小の列（predict.schema.json の stop_high / stop_low の行と対応）
PREDICTION_COLUMNS: tuple[str, ...] = (
    "direction",     # "up" / "down"
    "rank",          # 1始まり
    "code", "name",
    "base", "stop",  # 予想する日の基準値段・ストップ値段
    "pts", "pts_value", "r",
    "conditions",    # 例 "①③"、配分なら "②③・配分"
    "confidence",    # ◎ ○ △ 参考
    "hit_rate",      # 到達率見積り 0〜1
    "material", "sector",
    "reference",     # 参考（条件外の数合わせ）なら True
    "reason",
)

# 答え合わせの表の最小の列
LABEL_COLUMNS: tuple[str, ...] = (
    "direction", "code",
    "mark",          # ◎ ☆ 〇 ×
    "return",        # 騰落率（当日終値 / 前日終値 - 1）
    "pnl_100",       # 100株損益（円）
    "reached",       # ◎ または ☆ なら True
)


@dataclass
class StrategyConfig:
    """strategies/<name>.toml を読んだもの（registry.py が作る）。"""
    name: str
    title: str
    horizon_days: int
    directions: list[str]
    n: int
    universe: dict[str, Any] = field(default_factory=dict)
    features: list[str] = field(default_factory=list)
    label: str = ""
    rank: str = ""
    entry: str = ""
    exit: str = ""
    output_sheets: list[str] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)   # strategies/<name>.toml の判定の閾値（B）
    raw: dict[str, Any] = field(default_factory=dict)      # toml の全体
    # 方向ごとの銘柄数（config/control.toml の [count]。api.run_predict が入れる）。無い方向は n
    n_by_dir: dict[str, int] = field(default_factory=dict)

    def n_for(self, direction: str) -> int:
        """その方向で予想する銘柄数（n を上限に、[count] の数。0 なら出さない）。"""
        v = self.n_by_dir.get(direction)
        return self.n if v is None else max(0, min(int(v), self.n))


class Strategy(ABC):
    """予想パターンの基底クラス。"""

    name: str = ""

    def __init__(self, cfg: StrategyConfig):
        self.cfg = cfg

    @abstractmethod
    def select(self, features: pd.DataFrame, cfg: StrategyConfig) -> pd.DataFrame:
        """features（contracts.FEATURE_COLUMNS）から条件に合う候補を返す。"""

    @abstractmethod
    def score(self, candidates: pd.DataFrame, cfg: StrategyConfig) -> pd.DataFrame:
        """候補に点数を付けて並べ、PREDICTION_COLUMNS を持つ表を返す。"""

    @abstractmethod
    def label(self, prediction: pd.DataFrame, prices_after: pd.DataFrame) -> pd.DataFrame:
        """prices_after（contracts.LOADER_TABLES['labels']）で正解を付け、LABEL_COLUMNS を返す。"""

    @abstractmethod
    def reason(self, row: pd.Series) -> str:
        """定型の理由文（地合い・外部記事は書かない）。"""


def drop_repeated_codes(pred: pd.DataFrame, warnings: list[str], *, renumber: bool = True) -> pd.DataFrame:
    """同じ銘柄（コード）を1回だけにする（上昇・下落をまたいでも）。重複があると erume が画像を作らずに止まる。
    残すのは、条件該当 → 到達率見積りの高い方 → r の高い方 → 先にある方。重複が無ければ何も変えない。"""
    if pred is None or pred.empty or not pred["code"].astype(str).duplicated().any():
        return pred
    key = pd.DataFrame({"code": pred["code"].astype(str), "ref": pred["reference"].astype(bool),
                        "hit": -pd.to_numeric(pred["hit_rate"], errors="coerce").fillna(-1.0),
                        "r": -pd.to_numeric(pred["r"], errors="coerce").fillna(-9.0)}, index=pred.index)
    keep = key.sort_values(["ref", "hit", "r"], kind="stable").drop_duplicates("code").index
    codes = sorted(key.loc[key["code"].duplicated(), "code"].unique())
    out = pred.loc[pred.index.isin(keep)].copy()
    if renumber:
        out["rank"] = out.groupby("direction")["rank"].rank(method="first").astype(int)
    warnings.append(f"同じ銘柄が2回入っていたので1回にした: {'・'.join(codes)}")
    return out.reset_index(drop=True)
