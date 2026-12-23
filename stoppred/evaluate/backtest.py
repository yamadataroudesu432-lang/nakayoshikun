"""バックテスト（設計書 8章 工程6）: 日付別フォルダを順に流し、前日情報 → 翌日結果で到達率を集計。

  from stoppred.evaluate.backtest import run_backtest
  res = run_backtest("2026-12-01", "2026-12-31", strategy)
  res.rows        # 1行 = 1予想（日付・方向・コード・条件・r・確度・記号・到達）
  res.by_conditions / res.by_r_band / res.skipped

予想・正解の定義はパターン（strategies/base.py の select/score/label）から受け取る。
正解の相場日が特徴量の相場日より後でなければ SameDayLeakError（E20）。

バックテストだけの2つの補い（日次の predict では使わない。設計書14章「推測して読まない」）:
  1. 組み合わせ表 config/backtest_compose.toml: 「この日のこの論理名は別の日のフォルダから取る」を明示で書く。
     書いた分だけ組み合わせ、出所は rows の sources_from 列・backtest_<tag>_provenance.csv・status.json・run.log に出す。
  2. 値幅表代用: JAX マスターが無い日に限り、日報の終値を基準値段にして東証の値幅表でマスターを作る。
     その日の行は price_table_substitute=True。集計（by_*）は印なしの行だけで出し、印付きは by_substitute に別に数える。
"""
from __future__ import annotations

import json
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import pandas as pd

from stoppred.contracts import StopPredError
from stoppred.core.calendar import Calendar, to_date
from stoppred.core.datefmt import raw_dir_for
from stoppred.core.gates import assert_forward
from stoppred.core.io_utils import write_csv
from stoppred.features import ROOT, build, load_labels
from stoppred.loaders import load_toml
from stoppred.strategies.base import Strategy


@dataclass
class BacktestResult:
    rows: pd.DataFrame
    by_conditions: pd.DataFrame
    by_r_band: pd.DataFrame
    by_direction: pd.DataFrame
    skipped: list[dict] = field(default_factory=list)
    by_substitute: pd.DataFrame = field(default_factory=pd.DataFrame)
    provenance: list[dict] = field(default_factory=list)

    def write(self, out_dir: str | Path, tag: str) -> list[Path]:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        paths = []
        for name, df in (("rows", self.rows), ("by_conditions", self.by_conditions),
                         ("by_r_band", self.by_r_band), ("by_direction", self.by_direction),
                         ("by_substitute", self.by_substitute),
                         ("skipped", pd.DataFrame(self.skipped)),
                         ("provenance", pd.DataFrame(self.provenance))):
            p = out / f"backtest_{tag}_{name}.csv"
            write_csv(df, p)
            paths.append(p)
        st = out / f"backtest_{tag}_status.json"
        st.write_text(json.dumps({"provenance": self.provenance, "skipped": self.skipped,
                                  "rows": int(len(self.rows)),
                                  "substitute_rows": int(self.rows.get("price_table_substitute",
                                                                       pd.Series(dtype=bool)).sum())},
                                 ensure_ascii=False, indent=2), encoding="utf-8")
        log = out / f"backtest_{tag}_run.log"
        log.write_text("\n".join(_log_lines(self.provenance, self.skipped)) + "\n", encoding="utf-8")
        return paths + [st, log]


def _log_lines(provenance: list[dict], skipped: list[dict]) -> list[str]:
    lines = []
    for pv in provenance:
        parts = [f"{k}←{v}" for k, v in pv.get("sources_from", {}).items()]
        mark = "  [値幅表代用]" if pv.get("price_table_substitute") else ""
        lines.append(f"{pv['date']}: 組み合わせ {', '.join(parts) or 'なし'}{mark}")
    for sk in skipped:
        lines.append(f"{sk['date']}: 飛ばした（{sk['reason']}）")
    return lines


def load_compose(root: Path) -> dict[str, dict[str, str]]:
    """config/backtest_compose.toml の [days."YYYY-MM-DD"] 論理名 = "取りに行くフォルダ名"。"""
    p = root / "config" / "backtest_compose.toml"
    if not p.exists():
        return {}
    import tomllib
    cfg = tomllib.loads(p.read_text(encoding="utf-8"))
    return {str(d): {k: str(v) for k, v in m.items()} for d, m in cfg.get("days", {}).items()}


def _synth_master(daily_path: Path, out_path: Path) -> int:
    """日報（予想に使う日の相場）の終値を基準値段にし、東証の値幅表で max/min を出したマスターを書く。"""
    from stoppred.core.io_utils import read_csv_raw, to_number
    from stoppred.core.layout import norm_header
    from stoppred.core.price_limit import stop_prices
    raw, _ = read_csv_raw(daily_path, ["cp932", "utf-8-sig"])
    head = [norm_header(h) for h in raw.iloc[0]]
    ic, iclose, iam = head.index("証券コード"), head.index("後場終値"), head.index("前場終値")
    rows = []
    for _, r in raw.iloc[1:].iterrows():
        code = str(r.iloc[ic]).strip()
        px = to_number(r.iloc[iclose])
        if px != px:
            px = to_number(r.iloc[iam])
        if len(code) != 4 or px != px or px <= 0:
            continue
        hi, lo = stop_prices(px)
        rows.append({"symbol": code, "base_px": px, "max_px": hi, "min_px": lo})
    write_csv(pd.DataFrame(rows), out_path)
    return len(rows)


def compose_dir(d: date, d_dir: Path, raw_root: Path, compose: dict, root: Path,
                tmp_root: Path) -> tuple[Path, dict]:
    """組み合わせ表と値幅表代用を当てたフォルダ（tmp）を作る。何も当てないときは d_dir をそのまま返す。"""
    from stoppred.core.discover import discover
    srcs = root / "config" / "sources.toml"
    plan = compose.get(d.isoformat(), {})
    if set(plan) <= {"labels"}:
        plan_inputs = {}
    else:
        plan_inputs = plan
    inv = discover(d_dir, srcs, require_ready=False)
    need_sub = not inv.get("limit_master") and bool(inv.get("labels_daily")) and "limit_master" not in plan
    pv = {"date": d.isoformat(), "sources_from": {}, "price_table_substitute": False}
    if not plan_inputs and not need_sub:
        return d_dir, pv
    out = tmp_root / d.isoformat()
    out.mkdir(parents=True, exist_ok=True)
    drop = {f.path for k in plan if k != "labels" for f in (inv.candidates.get(k) or inv.get(k))}
    for f in d_dir.iterdir():
        if f.is_file() and f not in drop:
            shutil.copy2(f, out / f.name)
    for logical, other in plan.items():
        if logical == "labels":            # 答えの出所（labels_for が使う）。入力には入れない
            continue
        o_inv = discover(raw_root / other, srcs, require_ready=False)
        files = o_inv.get(logical)
        if not files:
            raise FileNotFoundError(f"組み合わせ表: {other} に {logical} が無い")
        cands = o_inv.candidates.get(logical) or files
        if logical in ("pts_night", "pts_day"):
            # 日付入りの Japannext ファイルは、相場日（対象日の前営業日）のものだけを持ってくる
            import re as _re
            from stoppred.core.calendar import Calendar as _Cal
            td = _Cal.load(root / "config" / "holidays.csv").prev_business_day(d).isoformat()
            same = [f for f in cands if td in f.name]
            if same:
                cands = same
        for f in cands:
            shutil.copy2(f.path, out / f.name)
        pv["sources_from"][logical] = f"{other}/{cands[-1].name}"
    if need_sub:
        n = _synth_master(inv.get("labels_daily")[0].path, out / "jax_JAX_全銘柄_デイ__値幅表代用.csv")
        pv["price_table_substitute"] = True
        pv["sources_from"]["limit_master"] = f"値幅表代用（日報の終値から {n} 銘柄）"
    return out, pv


def _labels_from_daily(day: date, folder: Path, root: Path) -> pd.DataFrame:
    """組み合わせ表の labels: 指定フォルダの jpx 日報を day の4本値として読む（日付は表を作るときに中身で確かめ済み）。"""
    from stoppred.core.discover import discover
    from stoppred.core.io_utils import read_csv_raw
    from stoppred.core.layout import apply_layout, load_layout
    from stoppred.loaders.labels import COLS, to_ohlc
    inv = discover(folder, root / "config" / "sources.toml", require_ready=False)
    files = inv.get("labels_daily")
    if not files:
        return pd.DataFrame()
    raw, _ = read_csv_raw(files[0].path, inv.sources["labels_daily"].encodings)
    spec = load_layout(inv.sources["labels_daily"].layout, root / "config" / "layouts")
    df = to_ohlc(apply_layout(raw, spec, logical="labels_daily", file=files[0].name).df)
    df["trade_date"] = pd.Timestamp(day)
    return df.dropna(subset=["prev_close", "close"])[COLS].reset_index(drop=True)


def labels_for(day: date, raw_root: Path, cal: Calendar, root: Path,
               compose: dict | None = None) -> pd.DataFrame:
    """day の4本値。組み合わせ表の labels → raw/<day>/ の答え側 jpxquote・日報 → raw/<翌営業日>/ の予想側。"""
    lab = pd.DataFrame()
    src = (compose or {}).get(day.isoformat(), {}).get("labels")
    if src and (raw_root / src).is_dir():
        lab = _labels_from_daily(day, raw_root / src, root)
        if len(lab):
            return lab
    d_dir = raw_dir_for(raw_root, day)
    if d_dir.is_dir():
        try:
            lab = load_labels(day, d_dir, root=root)
        except StopPredError:
            lab = pd.DataFrame()
    if len(lab):
        return lab
    nxt = cal.next_business_day(day)
    n_dir = raw_dir_for(raw_root, nxt)
    if not n_dir.is_dir():
        return lab
    from stoppred.core.discover import discover
    from stoppred.loaders import load_all
    inv = discover(n_dir, root / "config" / "sources.toml", require_ready=False)
    try:
        tables, _ = load_all(inv, nxt, calendar=cal, config_dir=root / "config",
                             layout_dir=root / "config" / "layouts", only=["limit_master", "quote_today"])
    except StopPredError:            # 翌営業日のフォルダが欠けている（マスターなし等）→ 正解なし
        return lab
    q = tables["quote_today"]
    q = q.loc[q["trade_date"].dt.normalize() == pd.Timestamp(day)]
    return q[["code", "trade_date", "prev_close", "open", "high", "low", "close"]].dropna(
        subset=["prev_close", "close"]).reset_index(drop=True)


def _band(r: float, bands: list[float]) -> str:
    edges = sorted(bands, reverse=True)
    for i, lo in enumerate(edges):
        if r >= lo:
            return f"{lo:.2f}以上" if i == 0 else f"{lo:.2f}〜{edges[i - 1]:.2f}"
    return f"{edges[-1]:.2f}未満"


def _summary(rows: pd.DataFrame, key: str) -> pd.DataFrame:
    if rows.empty:
        return pd.DataFrame(columns=[key, "n", "reach_rate", "direction_rate"])
    r = rows.assign(_dir=rows["mark"].isin(["◎", "☆", "〇"]))
    g = r.groupby(key, dropna=False)
    out = pd.DataFrame({
        "n": g.size(),
        "reach_rate": g["reached"].mean(),
        "direction_rate": g["_dir"].mean(),
    }).reset_index()
    return out.sort_values("n", ascending=False).reset_index(drop=True)


def run_backtest(start: date | str, end: date | str, strategy: Strategy, *,
                 root: str | Path = ROOT, raw_root: str | Path | None = None,
                 history_dir: str | Path | None = None) -> BacktestResult:
    root = Path(root)
    raw_root = Path(raw_root) if raw_root else root / "data" / "raw"
    cal = Calendar.load(root / "config" / "holidays.csv")
    bands = list(load_toml("features.toml", root / "config")["backtest"]["r_bands"])
    cfg = strategy.cfg
    rows: list[pd.DataFrame] = []
    skipped: list[dict] = []
    provenance: list[dict] = []
    compose = load_compose(root)
    tmp_root = Path(tempfile.mkdtemp(prefix="stoppred_bt_"))

    for d in cal.business_days_between(to_date(start), to_date(end)):
        d_dir = raw_dir_for(raw_root, d)
        if not d_dir.is_dir() and set(compose.get(d.isoformat(), {})) - {"labels"}:
            d_dir = tmp_root / f"_empty_{d.isoformat()}"          # 全部を組み合わせ表から取る日
            d_dir.mkdir(parents=True, exist_ok=True)
        if not d_dir.is_dir():
            skipped.append({"date": d.isoformat(), "reason": "入力フォルダなし"})
            continue
        try:
            use_dir, pv = compose_dir(d, d_dir, raw_root, compose, root, tmp_root)
        except (FileNotFoundError, StopPredError) as e:     # 組み合わせ表の先の日のフォルダが無い・読めない日も飛ばす
            skipped.append({"date": d.isoformat(), "reason": str(e)})
            continue
        if pv["sources_from"]:
            provenance.append(pv)
        try:
            fs = build(d, use_dir, strategy=cfg.name, root=root, history_dir=history_dir,
                       require_ready=False)
        except StopPredError as e:
            skipped.append({"date": d.isoformat(), "reason": f"exit {e.exit_code}: {e}"})
            continue
        feats = fs.table.loc[fs.table["in_universe"]].reset_index(drop=True)
        pred = strategy.score(strategy.select(feats, cfg), cfg)
        if pred.empty:
            skipped.append({"date": d.isoformat(), "reason": "予想なし"})
            continue
        label_day = cal.add_business_days(d, cfg.horizon_days - 1)
        lab = labels_for(label_day, raw_root, cal, root, compose)
        if lab.empty:
            skipped.append({"date": d.isoformat(), "reason": f"{label_day} の正解データなし"})
            continue
        if cfg.horizon_days > 1:
            # 何日も持つパターン（hold_1week など）は建てた日 d の4本値も渡す（始値で建てるため）
            entry = labels_for(d, raw_root, cal, root, compose)
            lab = pd.concat([entry, lab], ignore_index=True)
        assert_forward(fs.trade_date, lab["trade_date"].max())       # E20
        res = strategy.label(pred, lab)
        m = pred.merge(res, on=["direction", "code"], how="left")
        m.insert(0, "date", d.isoformat())
        m["price_table_substitute"] = pv["price_table_substitute"]
        m["sources_from"] = "; ".join(f"{k}←{v}" for k, v in pv["sources_from"].items())
        rows.append(m)
    shutil.rmtree(tmp_root, ignore_errors=True)

    allrows = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(
        columns=["date", "direction", "code", "conditions", "r", "confidence", "mark", "reached"])
    if len(allrows):
        allrows["reached"] = allrows["reached"].fillna(False).astype(bool)
        allrows["r_band"] = allrows["r"].astype(float).map(lambda r: _band(r, bands))
    else:
        allrows["r_band"] = []
    if "price_table_substitute" not in allrows:
        allrows["price_table_substitute"] = pd.Series(dtype=bool)
    allrows["price_table_substitute"] = allrows["price_table_substitute"].fillna(False).astype(bool)
    main = allrows.loc[~allrows["price_table_substitute"]]
    return BacktestResult(
        rows=allrows,
        by_conditions=_summary(main, "conditions"),
        by_r_band=_summary(main, "r_band"),
        by_direction=_summary(main, "direction"),
        skipped=skipped,
        by_substitute=_summary(allrows, "price_table_substitute"),
        provenance=provenance,
    )
