"""答え合わせ（B）。設計書 2.1・3.6・11.2。

out/<日付>/<パターン>/predict.json を読み、data/raw/<日付>/ の当日4本値（A の load_labels）で
◎☆〇×・騰落率・100株損益を付ける。judge.json・judge.xlsx・run.log・status.json を書き、最後に _JUDGED。
結果は data/history/<パターン>/records.csv に追記する（calibrate の材料。同じ日・方向・コードは上書き）。
"""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pandas as pd

from stoppred import release_times as RT
from stoppred.api import ROOT, RunResult, busy_result, is_trial_out, now_iso, out_dir_for
from stoppred.contracts import EXIT_OK, MissingInputError, StopPredError
from stoppred.core.calendar import Calendar, to_date
from stoppred.core.gates import assert_forward
from stoppred.core.io_utils import write_csv
from stoppred.core.versions import CURRENT, UNIVERSE, for_judge
from stoppred.evaluate import metrics
from stoppred.strategies.base import drop_repeated_codes
from stoppred.strategies.registry import load_strategy
from stoppred.writers import WriteContext, load_outputs, write_all
from stoppred.writers.json import payload, read_prediction

HISTORY_COLUMNS = ("date", "trade_date", "direction", "rank", "code", "name", "conditions",
                   "confidence", "r", "hit_rate", "pts_session", "reference",
                   "mark", "return", "pnl_100", "reached", "custom_mark")


def history_path(strategy: str, root: Path = ROOT, history_dir: str | Path | None = None) -> Path:
    return Path(history_dir or root / "data" / "history") / strategy / "records.csv"


def append_history(path: Path, target: str, trade_date: str | None, pred: pd.DataFrame,
                   labels: pd.DataFrame) -> int:
    cols = ["direction", "code", "mark", "return", "pnl_100", "reached"] + \
        (["custom_mark"] if "custom_mark" in labels.columns else [])
    m = pred.merge(labels[cols], on=["direction", "code"], how="left")
    if "custom_mark" not in m:
        m["custom_mark"] = ""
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


def add_custom_marks(root: Path, pred: pd.DataFrame, labels: pd.DataFrame) -> pd.DataFrame:
    """オリジナルの的中記号（config/marks*.toml。core/marks.py）を custom_mark 列に足す。設定が無ければそのまま。"""
    from stoppred.core import marks as MK
    rules = MK.load_rules(root)
    if not any(r.enabled for r in rules) or labels.empty:
        return labels
    keep = [c for c in ("direction", "code", "stop", "rank", "confidence") if c in pred.columns]
    rows = labels.merge(pred[keep], on=["direction", "code"], how="left", suffixes=("", "_p"))
    labels = labels.copy()
    labels["custom_mark"] = MK.apply(rows.to_dict("records"), rules)
    return labels


def predicted_day(t: date, strategy: str, root: Path) -> date:
    """t に答え合わせする予想の日。何日も持つパターンは t が決済日で、予想した日はその horizon_days−1 営業日前。"""
    h = load_strategy(strategy, root).cfg.horizon_days
    return Calendar.load(root / "config" / "holidays.csv").add_business_days(t, -(h - 1)) if h > 1 else t


def run_judge(target_date: date | str, strategy: str = "stop_next_day",
              raw_dir: str | Path | None = None, *, root: str | Path = ROOT,
              out_root: str | Path | None = None, write: bool = True, **kw) -> RunResult:
    """答え合わせをする（引数と戻りは _run_judge）。書くときは、同じ予想日・同じパターンを1度に1つだけ流す。"""
    if not write:
        return _run_judge(target_date, strategy, raw_dir, root=root, out_root=out_root, write=False, **kw)
    from stoppred.core.runlock import hold
    root, t = Path(root), to_date(target_date)
    day = predicted_day(t, strategy, root)
    with hold(root, day.isoformat(), strategy, out_root) as got:
        if not got:
            return busy_result("judge", strategy, day, root, out_root)
        return _run_judge(t, strategy, raw_dir, root=root, out_root=out_root, **kw)


def _run_judge(target_date: date | str, strategy: str = "stop_next_day",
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
    # 予想・答え合わせとも out/<予想した日>/<パターン>/ に置く。翌日パターンは t のまま。
    pred_t = predicted_day(t, strategy, root)
    out_dir = out_dir_for(pred_t, strategy, root, out_root)
    ctx = WriteContext(kind="judge", strategy=st.cfg, target_date=pred_t.isoformat(), out_dir=out_dir,
                       outputs=outputs, generated_at=now_iso(outputs["json"]["timezone"], now), root=root,
                       trial=is_trial_out(root, out_root))
    try:
        Calendar.load(root / "config" / "holidays.csv").require_business_day(t)
        pj = out_dir / outputs["files"]["predict_json"]
        if not pj.exists() and skip_missing:
            ctx.warnings.append(f"予想が無いので答え合わせを飛ばした: {pj}")
            return RunResult(EXIT_OK, None, ctx)
        if not pj.exists():
            raise MissingInputError(f"予想がありません: {pj}", file=str(pj))
        used, ctx.prediction_info = for_judge(out_dir, pred_t, outputs["files"]["predict_json"])
        if ctx.prediction_info["version"] != CURRENT:
            ctx.warnings.append(f"寄り付きより後に出し直した予想は使わず、前の版（{ctx.prediction_info['version']}）で答え合わせした")
        meta, pred = read_prediction(used)
        pred = drop_repeated_codes(pred, ctx.warnings, renumber=False)       # 直す前に出した予想に重複があるとき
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
    labels = add_custom_marks(root, pred, labels)
    if strategy == RT.STRATEGY:
        # ☆ が解除された時刻を備考（material）に足す。1分足を取りに行くのは本番の書き出しのときだけ
        from stoppred.core.datefmt import default_raw
        pred = RT.add_release_times(pred, labels, t, Path(raw_dir) if raw_dir else default_raw(root, t), root=root,
                                    warnings=ctx.warnings, can_fetch=write and not ctx.trial, now=now)
    ctx.prediction, ctx.labels = pred, labels
    missing = int((labels["mark"] == "－").sum())
    if missing:
        ctx.warnings.append(f"結果の4本値が無い銘柄が {missing}（－ と表示、集計に入れない）")
    ctx.metrics = metrics.compute(
        pred, labels, timing=ctx.prediction_info["timing"], horizon_days=st.cfg.horizon_days,
        universe=metrics.load_universe(used.parent / UNIVERSE), prices=lab,
        tol=float((st.cfg.params.get("judge") or {}).get("stop_tolerance", 0.001)))
    ctx.exit_code = EXIT_OK
    if write:
        write_all(ctx)
        if history_dir or not ctx.trial:            # 出力先を変えた試しの答え合わせは本番の台帳に入れない
            append_history(history_path(strategy, root, history_dir), pred_t.isoformat(), ctx.trade_date,
                           pred, labels)
        if not ctx.trial:
            # 予想タイプ（stoppred/ptypes）の答え合わせにも使う: 読んだ4本値を日足に足すだけ（ファイルは読み直さない）
            from stoppred.ptypes.runner import record_labels
            record_labels(root, lab)
    return RunResult(ctx.exit_code, payload(ctx), ctx)


def reapply_custom_marks(root: Path = ROOT, strategy: str = "stop_next_day",
                         history_dir: str | Path | None = None) -> int:
    """今のオリジナルの的中記号を、これまでの答え合わせ（out/*/<パターン>/judge.json と records.csv）に当て直す。
    決まった記号（mark）は変えない。書き換えた銘柄の数を返す。"""
    import json

    from stoppred.core import marks as MK
    root = Path(root)
    rules = MK.load_rules(root)
    found: dict[tuple[str, str, str], str] = {}
    for p in sorted((root / "out").glob(f"*/{strategy}/judge.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        day = p.parent.parent.name
        for key, direction in (("stop_high", "up"), ("stop_low", "down")):
            picks = d.get(key, []) or []
            marks = MK.apply([{"direction": direction, **r} for r in picks], rules)
            for r, m in zip(picks, marks):
                r["custom_mark"] = m
                found[(day, direction, str(r.get("code", "")))] = m
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(p)
    hp = history_path(strategy, root, history_dir)
    if hp.exists() and found:
        h = pd.read_csv(hp, dtype={"code": str, "date": str, "trade_date": str}, encoding="utf-8-sig")
        keys = list(zip(h["date"].astype(str), h["direction"].astype(str), h["code"].astype(str)))
        old = h["custom_mark"] if "custom_mark" in h else pd.Series([""] * len(h))
        h["custom_mark"] = [found.get(k, o if isinstance(o, str) else "") for k, o in zip(keys, old)]
        write_csv(h, hp)
    return len(found)
