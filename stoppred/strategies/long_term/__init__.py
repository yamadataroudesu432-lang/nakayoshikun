"""長期目線パターン（B）。設計書 13章。

予想する日 D の朝に「D の始値で買い、D から数えて horizon_days 営業日目（既定60＝約3か月）の終値で売る」と
上がりそうな銘柄を n 銘柄出す。AI・機械学習は使わず、strategies/long_term.toml の点数表の足し算だけで並べる。

翌日パターンの特徴量（contracts.FEATURE_COLUMNS）には長期の値が無いので、predict のときに prepare() が
  - raw フォルダの JPX株価_<コード>.json から1年分の日足と投資指標（history.py）
  - TDnet の開示を貯めた台帳 data/history/long_term/tdnet.csv（tdnet_log.py。この時に当日分を足す）
を読んで、特徴量の表に列を足す（api.run_predict が、prepare を持つパターンなら呼ぶ）。

    st = load_strategy("long_term")
    table = st.prepare(fs, raw_dir, history_dir=...)
    pred = st.score(st.select(table, st.cfg), st.cfg)

点数（それぞれ候補の中の順位で 0〜1 にしてから重みを掛ける）:
  割安（PBR・PER が低い）・勢い（12か月前〜1か月前の騰落率）・値動きの小ささ・ROE・配当利回り
  ＋ 株主還元の開示（増配・自己株式取得）・上方修正の回数
答え合わせは hold_1week と同じ形（騰落率 = 決済日の終値 ÷ D の始値 − 1）:
  ◎ ≥ big_return / ☆ ≥ reach_return / 〇 > 0 / × ≤ 0 / － 4本値なし
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from stoppred.strategies.base import PREDICTION_COLUMNS, Strategy, StrategyConfig
from stoppred.strategies.hold_1week import Hold1Week
from stoppred.strategies.long_term import history, tdnet_log

DETAIL_COLUMNS = ("ret_12_1", "ret_1m", "vol_60", "avg_value_60", "per", "pbr", "roe",
                  "dividend_yield", "market_cap", "n_upward", "n_dividend", "n_buyback", "score", "function")
TAGS = (("p_value", "割安"), ("p_momentum", "勢い"), ("p_low_vol", "低ボラ"), ("p_quality", "高ROE"),
        ("p_yield", "高配当"))
EXTRA_COLUMNS = tuple(c for c in history.METRIC_COLUMNS if c != "code") + (
    "n_upward", "n_dividend", "n_buyback", "last_event")


class ConfigError(ValueError):
    """long_term.toml の値が足りない・範囲外（E21 と同じ扱い）。"""


def _num(s: Any) -> pd.Series:
    return pd.to_numeric(s, errors="coerce").astype(float)


def check_params(p: dict[str, Any]) -> None:
    need = {"history": ("year", "month", "vol", "value"),
            "select": ("min_history_days", "min_avg_value_yen", "min_market_cap_yen", "max_ret_1m",
                       "min_ret_1m", "exclude_loss", "max_pbr"),
            "score": ("w_value", "w_momentum", "w_low_vol", "w_quality", "w_yield", "w_shareholder",
                      "w_upward", "upward_cap", "lookback_days", "tag_rank", "max_per_sector"),
            "events": ("upward", "dividend", "buyback"),
            "confidence": ("top_score_min", "mid_score_min"),
            "judge": ("lot", "reach_return", "big_return")}
    for sec, keys in need.items():
        for k in keys:
            if k not in p.get(sec, {}):
                raise ConfigError(f"long_term.toml: [{sec}] {k} がありません")
    h = p["history"]
    if not (0 < h["month"] < h["year"]):
        raise ConfigError("long_term.toml: [history] 0 < month < year にしてください")
    s = p["select"]
    if not (-1 < s["min_ret_1m"] < s["max_ret_1m"]):
        raise ConfigError("long_term.toml: [select] min_ret_1m < max_ret_1m にしてください")
    if int(p["score"]["upward_cap"]) < 1:
        raise ConfigError("long_term.toml: [score] upward_cap は1以上")
    for k in ("◎", "○", "△"):
        v = p.get("hit_rate", {}).get(k)
        if v is None or not (0 <= float(v) <= 1):
            raise ConfigError(f"long_term.toml: [hit_rate] {k} は 0〜1")
    j = p["judge"]
    if not (0 < j["reach_return"] <= j["big_return"]):
        raise ConfigError("long_term.toml: [judge] 0 < reach_return ≤ big_return にしてください")
    c = p["confidence"]
    if c["mid_score_min"] > c["top_score_min"]:
        raise ConfigError("long_term.toml: [confidence] mid_score_min ≤ top_score_min にしてください")


class LongTerm(Strategy):
    name = "long_term"

    def __init__(self, cfg: StrategyConfig):
        check_params(cfg.params)
        super().__init__(cfg)
        self.warnings: list[str] = []
        self.prepare_notes: list[str] = []

    # ---- prepare（predict の前に api が呼ぶ）----------------------------------
    def prepare(self, fs, raw_dir: str | Path, *, history_dir: str | Path,
                backfill_root: str | Path | None = None) -> pd.DataFrame:
        """特徴量の表に日足・投資指標・開示の件数の列を足して返す。TDnet の台帳はここで更新する。"""
        p = self.cfg.params
        self.prepare_notes = []
        td = pd.Timestamp(fs.trade_date)
        src = history.full_json_dir(raw_dir)          # 全銘柄の日足・投資指標は週に1回届く（ほかの日は直近の分を使う）
        met = history.load_metrics(src, trade_date=td, windows=p["history"]) if src is not None \
            else pd.DataFrame({c: pd.Series(dtype=object) for c in history.METRIC_COLUMNS})
        if src is not None and src != Path(raw_dir):
            self.prepare_notes.append(f"日足・投資指標は {src.name} の JPX株価 を使う（今日の分は TradingView の4本値だけ）")
        if met.empty:
            self.prepare_notes.append("JPX株価_<コード>.json が無いので日足・投資指標が使えない（候補 0）")
        else:
            short = int((met["hist_days"] < p["select"]["min_history_days"]).sum())
            self.prepare_notes.append(f"日足・投資指標 {len(met)} 銘柄（日足が{p['select']['min_history_days']}日未満 {short}）")
        log, added = tdnet_log.update_log(history_dir, raw_dir, p["events"], backfill_root=backfill_root)
        days = log["date"].nunique() if len(log) else 0
        self.prepare_notes.append(f"TDnet の台帳 {len(log)} 件・{days} 日分（今回 {added} 件追加）")
        if days < 245:
            self.prepare_notes.append("TDnet の台帳が1年分に満たないので、上方修正・株主還元の点数は少なめに出る")
        ev = tdnet_log.event_counts(log, td, p["score"]["lookback_days"])
        return self.attach(fs.table, met, ev)

    @staticmethod
    def attach(features: pd.DataFrame, metrics: pd.DataFrame, events: pd.DataFrame) -> pd.DataFrame:
        f = features.drop(columns=[c for c in EXTRA_COLUMNS if c in features.columns])
        f = f.merge(metrics, on="code", how="left")
        f = f.merge(events, on="code", how="left") if len(events) else f.assign(
            n_upward=0, n_dividend=0, n_buyback=0, last_event="")
        for k in ("n_upward", "n_dividend", "n_buyback"):
            f[k] = _num(f[k]).fillna(0)
        f["last_event"] = f["last_event"].fillna("")
        return f

    # ---- select -------------------------------------------------------------
    def select(self, features: pd.DataFrame, cfg: StrategyConfig) -> pd.DataFrame:
        s = cfg.params["select"]
        f = features.copy()
        if "hist_days" not in f:
            self.warnings = ["日足・投資指標が無い（prepare を通していない）ので候補 0"]
            return f.iloc[0:0].assign(direction=pd.Series(dtype=object))
        if "in_universe" in f:
            f = f.loc[f["in_universe"].astype(bool)]
        per, pbr = _num(f["per"]), _num(f["pbr"])
        mcap = _num(f["market_cap"])
        r1 = _num(f["ret_1m"])
        keep = (_num(f["hist_days"]).fillna(0) >= float(s["min_history_days"])) \
            & (_num(f["avg_value_60"]) >= float(s["min_avg_value_yen"])) \
            & (mcap.isna() | (mcap >= float(s["min_market_cap_yen"]))) \
            & (r1 <= float(s["max_ret_1m"])) & (r1 >= float(s["min_ret_1m"])) \
            & _num(f["ret_12_1"]).notna() \
            & (pbr.isna() | (pbr <= float(s["max_pbr"])))
        if s["exclude_loss"]:
            keep &= per > 0
        if s.get("exclude_material_bad", True) and "material_bad" in f:
            keep &= ~f["material_bad"].astype(bool)
        out = f.loc[keep.fillna(False)].copy()
        out["direction"] = "up"
        return out.reset_index(drop=True)

    # ---- score --------------------------------------------------------------
    def _points(self, c: pd.DataFrame, cfg: StrategyConfig) -> pd.DataFrame:
        w = cfg.params["score"]
        c = c.copy()

        def pct(x: pd.Series, ascending: bool = True) -> pd.Series:
            r = _num(x).rank(pct=True, method="average", ascending=ascending)
            return r.fillna(0.0)

        value = (pct(c["pbr"], False) + pct(c["per"], False)) / 2
        c["p_value"] = value * w["w_value"]
        c["p_momentum"] = pct(c["ret_12_1"]) * w["w_momentum"]
        c["p_low_vol"] = pct(c["vol_60"], False) * w["w_low_vol"]
        c["p_quality"] = pct(c["roe"]) * w["w_quality"]
        c["p_yield"] = pct(c["dividend_yield"]) * w["w_yield"]
        sh = ((_num(c["n_dividend"]) + _num(c["n_buyback"])) > 0).astype(float)
        c["p_shareholder"] = sh * w["w_shareholder"]
        up = (_num(c["n_upward"]) / float(w["upward_cap"])).clip(0, 1)
        c["p_upward"] = up * w["w_upward"]
        pcols = ["p_value", "p_momentum", "p_low_vol", "p_quality", "p_yield", "p_shareholder", "p_upward"]
        c["score"] = c[pcols].sum(axis=1).round(6)
        raw = {"p_value": value, "p_momentum": pct(c["ret_12_1"]), "p_low_vol": pct(c["vol_60"], False),
               "p_quality": pct(c["roe"]), "p_yield": pct(c["dividend_yield"])}
        tr = float(w["tag_rank"])
        tags = []
        for i in range(len(c)):
            t = [name for col, name in TAGS if w[f"w_{col[2:]}"] > 0 and raw[col].iloc[i] >= tr]
            if c["p_shareholder"].iloc[i] > 0:
                t.append("還元")
            if c["p_upward"].iloc[i] > 0:
                t.append("上方修正")
            tags.append("・".join(t))
        c["conditions"] = tags
        return c

    def score(self, candidates: pd.DataFrame, cfg: StrategyConfig) -> pd.DataFrame:
        notes = [w for w in self.warnings if "prepare" in w]
        self.warnings = notes + list(self.prepare_notes)
        cols = list(PREDICTION_COLUMNS) + list(DETAIL_COLUMNS)
        if cfg.n_for("up") <= 0:                # 設定で上昇 0 銘柄（[count]）: 何も出さない
            return pd.DataFrame(columns=cols)
        if candidates is None or candidates.empty:
            self.warnings.append(f"条件該当が 0（{cfg.n} 未満）")
            return pd.DataFrame(columns=cols)
        c = self._points(candidates, cfg)
        c = c.sort_values(["score", "ret_12_1", "avg_value_60", "code"],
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
        c["material"] = c["last_event"].fillna("").astype(str)
        c["sector"] = c["sector33"].fillna("").astype(str)
        c["reference"] = False
        c["reason"] = [self.reason(row) for _, row in c.iterrows()]
        fn = cfg.params.get("function_name", "long_term {conditions}")
        c["function"] = [fn.format(conditions=t).strip() for t in c["conditions"]]
        for k in DETAIL_COLUMNS[:-1]:
            c[k] = _num(c[k])
        return c[cols].reset_index(drop=True)

    # ---- label（hold_1week と同じ: D の始値で建て、最後の日の終値で決済）---------------
    label = Hold1Week.label

    # ---- reason -------------------------------------------------------------
    def reason(self, row: pd.Series) -> str:
        parts = ["【長期目線】"]
        r = row.get("ret_12_1")
        if pd.notna(r):
            parts[0] += f"12か月前〜1か月前 {float(r):+.1%}"
        if pd.notna(row.get("pbr")):
            parts.append(f"PBR {float(row['pbr']):.2f}倍")
        if pd.notna(row.get("per")):
            parts.append(f"PER {float(row['per']):.1f}倍")
        if pd.notna(row.get("roe")):
            parts.append(f"ROE {float(row['roe']):.1f}%")
        if pd.notna(row.get("dividend_yield")):
            parts.append(f"配当利回り {float(row['dividend_yield']):.2%}")
        if pd.notna(row.get("vol_60")):
            parts.append(f"値動き(年率) {float(row['vol_60']):.0%}")
        nu = int(row.get("n_upward", 0) or 0)
        if nu:
            parts.append(f"上方修正 {nu} 回")
        if (row.get("n_dividend", 0) or 0) + (row.get("n_buyback", 0) or 0) > 0:
            parts.append("増配・自社株買いの開示あり")
        parts.append(f"点数 {float(row['score']):.2f}")
        return "、".join(parts) + "。"

    @property
    def few_candidates(self) -> bool:
        return any("未満" in w and "条件該当" in w for w in self.warnings)


STRATEGY = LongTerm
