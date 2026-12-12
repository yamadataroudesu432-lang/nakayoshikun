"""答え合わせ（B）。設計書 2.1・3.6・11.2。

out/<日付>/<パターン>/predict.json を読み、data/raw/<日付>/ の当日4本値（A の load_labels）で
◎☆〇×・騰落率・100株損益を付ける。judge.json・judge.xlsx・run.log・status.json を書き、最後に _JUDGED。
結果は data/history/<パターン>/records.csv に追記する（calibrate の材料。同じ日・方向・コードは上書き）。
"""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pandas as pd

from stoppred.api import ROOT, RunResult, now_iso, out_dir_for
from stoppred.contracts import EXIT_OK, MissingInputError, StopPredError
from stoppred.core.calendar import Calendar, to_date
from stoppred.core.gates import assert_forward
from stoppred.core.io_utils import write_csv
from stoppred.strategies.registry import load_strategy
from stoppred.writers import WriteContext, load_outputs, write_all
from stoppred.writers.json import payload, read_prediction

HISTORY_COLUMNS = ("date", "trade_date", "direction", "rank", "code", "name", "conditions",
                   "confidence", "r", "hit_rate", "pts_session", "reference",
                   "mark", "return", "pnl_100", "reached")


def history_path(strategy: str, root: Path = ROOT, history_dir: str | Path | None = None) -> Path:
    return Path(history_dir or root / "data" / "history") / strategy / "records.csv"


def append_history(path: Path, target: str, trade_date: str | None, pred: pd.DataFrame,
                   labels: pd.DataFrame) -> int:
    m = pred.merge(labels[["direction", "code", "mark", "return", "pnl_100", "reached"]],
                   on=["direction", "code"], how="left")
    m.insert(0, "date", target)
    m.insert(1, "trade_date", trade_date or "")
    if "pts_session" not in m:
        m["pts_session"] = ""
    rows = m[list(HISTORY_COLUMNS)]
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        old = pd.read_csv(path, dtype={"code": str, "date": str, "trade_date": str}, encoding="utf-8-sig")
        rows = pd.concat([old, rows], ignore_index=True)
    rows = rows.drop_duplicates(["date", "direction", "code"], keep="last") \
        .sort_values(["date", "direction", "rank"], ascending=[True, False, True])
    write_csv(rows, path)
    return len(m)


def run_judge(target_date: date | str, strategy: str = "stop_next_day",
              raw_dir: str | Path | None = None, *, root: str | Path = ROOT,
              out_root: str | Path | None = None, write: bool = True,
              now: datetime | None = None, history_dir: str | Path | None = None,
              skip_missing: bool = False) -> RunResult:
    """skip_missing=True なら、予想（predict.json）が無いときは何も書かずに終了コード0で返す
    （毎日の自動実行で、まだ予想が無い日の hold_1week などを飛ばすため）。"""
    from stoppred.features import load_labels

    root = Path(root)
    t = to_date(target_date)
    outputs = load_outputs(root)
    st = load_strategy(strategy, root)
    cal = Calendar.load(root / "config" / "holidays.csv")
    # 何日も持つパターンは t が決済日。予想した日（建てた日）は horizon_days−1 営業日前で、
    # 予想・答え合わせとも out/<予想した日>/<パターン>/ に置く。翌日パターンは t のまま。
    pred_t = cal.add_business_days(t, -(st.cfg.horizon_days - 1)) if st.cfg.horizon_days > 1 else t
    out_dir = out_dir_for(pred_t, strategy, root, out_root)
    ctx = WriteContext(kind="judge", strategy=st.cfg, target_date=pred_t.isoformat(), out_dir=out_dir,
                       outputs=outputs, generated_at=now_iso(outputs["json"]["timezone"], now), root=root)
    try:
        Calendar.load(root / "config" / "holidays.csv").require_business_day(t)
        pj = out_dir / outputs["files"]["predict_json"]
        if not pj.exists() and skip_missing:
            ctx.warnings.append(f"予想が無いので答え合わせを飛ばした: {pj}")
            return RunResult(EXIT_OK, None, ctx)
        if not pj.exists():
            raise MissingInputError(f"予想がありません: {pj}", file=str(pj))
        meta, pred = read_prediction(pj)
        ctx.trade_date = meta.get("trade_date")
        lab = load_labels(t, raw_dir, root=root)
        if lab.empty:
            raise MissingInputError(f"{t} の4本値（答え側の jpxquote か日報）がありません")
        if pred_t != t:
            entry = load_labels(pred_t, None, root=root)
            if entry.empty:
                ctx.warnings.append(f"{pred_t} の4本値が無いので、建値は予想の基準値段で代用")
            lab = pd.concat([entry, lab], ignore_index=True)
        if ctx.trade_date:
            assert_forward(ctx.trade_date, lab["trade_date"].max())          # E20
    except StopPredError as e:
        ctx.exit_code, ctx.error = e.exit_code, e.to_status()
        if write:
            from stoppred.api import _repair_prompts
            _repair_prompts(ctx, raw_dir, t, root, out_root, error=ctx.error)
            write_all(ctx)
        return RunResult(e.exit_code, None, ctx)

    labels = st.label(pred, lab)
    ctx.prediction, ctx.labels = pred, labels
    missing = int((labels["mark"] == "－").sum())
    if missing:
        ctx.warnings.append(f"結果の4本値が無い銘柄が {missing}（－ と表示、集計に入れない）")
    ctx.exit_code = EXIT_OK
    if write:
        write_all(ctx)
        append_history(history_path(strategy, root, history_dir), pred_t.isoformat(), ctx.trade_date,
                       pred, labels)
    return RunResult(ctx.exit_code, payload(ctx), ctx)
