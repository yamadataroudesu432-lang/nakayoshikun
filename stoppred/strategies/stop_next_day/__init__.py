"""翌日ストップ高・ストップ安パターン（B）。設計書 3章・13章。

    from stoppred.strategies.registry import load_strategy
    st = load_strategy("stop_next_day")
    pred = st.score(st.select(fs.table, st.cfg), st.cfg)   # PREDICTION_COLUMNS ＋内訳
    st.warnings                                           # 候補不足・補助スコアの例外など
"""
from __future__ import annotations

import pandas as pd

from stoppred.strategies.base import PREDICTION_COLUMNS, Strategy, StrategyConfig
from stoppred.strategies.stop_next_day import label as _label
from stoppred.strategies.stop_next_day import rank as _rank
from stoppred.strategies.stop_next_day import reason as _reason
from stoppred.strategies.stop_next_day import rules as _rules

# score() の戻り値に PREDICTION_COLUMNS の後ろに付けて残す内訳（xlsx・log・judge 用）
DETAIL_COLUMNS = ("combo", "c1", "c2", "c3", "c4", "allocation", "pts_session",
                  "pts_night_value", "score", "bonus", "function")


class StopNextDay(Strategy):
    name = "stop_next_day"

    def __init__(self, cfg: StrategyConfig):
        _rules.check_params(cfg.params)          # E21: 起動時の範囲チェック
        super().__init__(cfg)
        self.warnings: list[str] = []

    def select(self, features: pd.DataFrame, cfg: StrategyConfig) -> pd.DataFrame:
        return _rules.select(features, cfg)

    def score(self, candidates: pd.DataFrame, cfg: StrategyConfig) -> pd.DataFrame:
        self.warnings = []
        res = _rank.rank(candidates, cfg, self.warnings)
        if res.empty:
            return pd.DataFrame(columns=list(PREDICTION_COLUMNS) + list(DETAIL_COLUMNS))
        res["reason"] = [self.reason(row) for _, row in res.iterrows()]
        fn = cfg.params.get("function_name", "pick_up {conditions}")
        res["function"] = [fn.format(conditions=c) if c else fn.format(conditions="参考").strip()
                           for c in res["conditions"]]
        res["r"] = res["r"].astype(float).round(6)
        res["hit_rate"] = res["hit_rate"].astype(float).round(6)
        return res[list(PREDICTION_COLUMNS) + list(DETAIL_COLUMNS)].reset_index(drop=True)

    def label(self, prediction: pd.DataFrame, prices_after: pd.DataFrame) -> pd.DataFrame:
        return _label.label(prediction, prices_after, self.cfg.params["judge"])

    def reason(self, row: pd.Series) -> str:
        return _reason.reason(row, self.cfg.params["reason"])

    @property
    def few_candidates(self) -> bool:
        """条件該当が n 未満だった方向があるか（終了コード4）。直前の score() の結果。"""
        return any("未満" in w and "条件該当" in w for w in self.warnings)


STRATEGY = StopNextDay
