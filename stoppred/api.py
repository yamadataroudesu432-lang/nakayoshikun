"""他のプログラムから呼ぶ入口（B）。設計書 9章・11.3。

    from stoppred import api
    d = api.predict("2026-12-08")                       # predict.json と同じ形の dict（ファイルは書かない）
    d = api.predict("2026-12-08", write=True)          # out/2026-12-08/stop_next_day/ にも書く
    j = api.judge("2026-12-08")                        # judge.json と同じ形の dict

止まったときは contracts.StopPredError（exit_code つき）を投げる。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from stoppred.core.datefmt import default_raw
from typing import Any

from stoppred.contracts import EXIT_BUSY, EXIT_FEW_CANDIDATES, EXIT_OK, StopPredError
from stoppred.core.calendar import to_date
from stoppred.strategies.base import drop_repeated_codes
from stoppred.strategies.registry import load_strategy
from stoppred.writers import WriteContext, load_outputs, write_all
from stoppred.writers.json import payload

ROOT = Path(__file__).resolve().parents[1]


def now_iso(tz: str = "+09:00", now: datetime | None = None) -> str:
    sign = 1 if tz[0] == "+" else -1
    hh, mm = tz[1:].split(":")
    zone = timezone(sign * timedelta(hours=int(hh), minutes=int(mm)))
    t = now.astimezone(zone) if now else datetime.now(zone)
    return t.replace(microsecond=0).isoformat()


def out_dir_for(target: date, strategy: str, root: Path = ROOT, out_root: str | Path | None = None) -> Path:
    return Path(out_root or root / "out") / target.isoformat() / strategy


def is_trial_out(root: str | Path, out_root: str | Path | None) -> bool:
    """出力先（--out）をいつもの out/ と違う場所にしたか。試しの予想とみなし、データベースと T_N_E には書かない
    （本番の記録や、erume が配信に読む <予想日>.png を上書きしないため）。"""
    return bool(out_root) and Path(out_root).resolve() != (Path(root) / "out").resolve()


@dataclass
class RunResult:
    exit_code: int
    payload: dict[str, Any] | None
    context: WriteContext


def busy_result(kind: str, strategy: str, day: date, root: Path, out_root: str | Path | None) -> RunResult:
    """同じ予想日・同じパターンがほかで動いているとき（core/runlock.py）。先に動いている方の出力には触らない。"""
    outputs = load_outputs(root)
    ctx = WriteContext(kind=kind, strategy=load_strategy(strategy, root).cfg, target_date=day.isoformat(),
                       out_dir=out_dir_for(day, strategy, root, out_root), outputs=outputs,
                       generated_at=now_iso(outputs["json"]["timezone"]), root=root, exit_code=EXIT_BUSY,
                       error={"message": f"{day} {strategy} の予想か答え合わせが、ほかで動いています。"
                                         "終わるのを待ってください（何も書いていません）"})
    return RunResult(EXIT_BUSY, None, ctx)


def run_predict(target_date: date | str, strategy: str = "stop_next_day",
                raw_dir: str | Path | None = None, *, root: str | Path = ROOT,
                out_root: str | Path | None = None, write: bool = True, **kw: Any) -> RunResult:
    """予想を作る（引数と戻りは _run_predict）。書くときは、同じ予想日・同じパターンを1度に1つだけ流す。"""
    if not write:
        return _run_predict(target_date, strategy, raw_dir, root=root, out_root=out_root, write=False, **kw)
    from stoppred.core.runlock import hold
    t = to_date(target_date)
    with hold(root, t.isoformat(), strategy, out_root) as got:
        if not got:
            return busy_result("predict", strategy, t, Path(root), out_root)
        return _run_predict(t, strategy, raw_dir, root=root, out_root=out_root, **kw)


def _run_predict(target_date: date | str, strategy: str = "stop_next_day",
                raw_dir: str | Path | None = None, *, root: str | Path = ROOT,
                out_root: str | Path | None = None, n: int | None = None, strict: bool = False,
                write: bool = True, now: datetime | None = None,
                history_dir: str | Path | None = None, require_ready: bool = True,
                allow_missing: bool = False, notify: bool | None = None, force: bool = False) -> RunResult:
    """予想を作る。止まっても例外は投げず、status.json を書いて終了コードを返す（CLI 用）。
    allow_missing=True なら必須データが欠けても代用して予想する（predict.json の data_quality に信用度と中身）。
    notify: None なら config/outputs.toml の [notify] どおり。False なら送らない、True なら enabled を無視して送る
    （送り先 [[notify.targets]] は設定のまま。自動読み込み watch のステップ2・3の切り替えに使う）。
    force=True は「強制的に予想を出す」: 足りない入力は代用し（allow_missing）、集め終わっていなくても読み、
    予想信頼度の基準（min_confidence）でも止めない。status.json に forced = true を残す。"""
    from stoppred.features import build

    root = Path(root)
    t = to_date(target_date)
    if n is not None and n < 1:             # マイナスだと0銘柄の予想に _DONE が付いて配信まで進んでしまう
        raise StopPredError(f"銘柄数（--n）は 1 以上にする: {n}")
    outputs = load_outputs(root)
    if force:
        allow_missing, require_ready, strict = True, False, False
    if notify is not None:
        outputs = {**outputs, "notify": {**(outputs.get("notify") or {}), "enabled": bool(notify)}}
    st = load_strategy(strategy, root, overrides={"n": n} if n else None)
    from stoppred.control import pick_counts
    st.cfg.n_by_dir = pick_counts(root=root)     # 予想する銘柄数（設定 → 銘柄数。config/control*.toml の [count]）
    ctx = WriteContext(kind="predict", strategy=st.cfg, target_date=t.isoformat(),
                       out_dir=out_dir_for(t, strategy, root, out_root), outputs=outputs,
                       generated_at=now_iso(outputs["json"]["timezone"], now), root=root, force=force,
                       trial=is_trial_out(root, out_root))
    try:
        loaded: dict[str, Any] = {}
        fs = build(t, raw_dir, strategy=strategy, root=root, strict=strict,
                   history_dir=history_dir, require_ready=require_ready, allow_missing=allow_missing,
                   tables_out=loaded)
    except StopPredError as e:
        ctx.exit_code, ctx.error = e.exit_code, e.to_status()
        if write:
            _repair_prompts(ctx, raw_dir, t, root, out_root, error=ctx.error)
            write_all(ctx)
        return RunResult(e.exit_code, None, ctx)

    table = fs.table
    prepare = getattr(st, "prepare", None)
    if callable(prepare):
        # 長期目線など、特徴量の表に自分で列を足すパターン（日足・TDnet の台帳など）
        raw = Path(raw_dir) if raw_dir else default_raw(root, t)
        table = prepare(fs, raw, history_dir=Path(history_dir or root / "data" / "history"),
                        backfill_root=raw.parent)
    pred = st.score(st.select(table, st.cfg), st.cfg)
    repeated: list[str] = []
    pred = _with_news(drop_repeated_codes(pred, repeated), fs)
    ctx.prediction = pred
    ctx.trade_date = fs.trade_date
    ctx.meta = fs.meta
    ctx.features = fs.table
    ctx.warnings = list(dict.fromkeys(list(fs.warnings) + list(getattr(st, "warnings", [])) + repeated))
    ctx.exit_code = EXIT_FEW_CANDIDATES if getattr(st, "few_candidates", False) else EXIT_OK
    from stoppred.writers.status import held_by_confidence
    held = held_by_confidence(ctx)
    if held:
        ctx.warnings.append(held)
    if force:
        ctx.warnings.append("強制的に予想を出した（足りない入力は代用・集め終わりと信頼度の基準は見ない）")
    if write:
        _repair_prompts(ctx, raw_dir, t, root, out_root, gates=(fs.meta or {}).get("gates"))
        if not ctx.trial:
            ctx.warnings += _to_store(root, t, raw_dir, loaded, fs.table)
            if callable(prepare):
                _metrics_to_store(root, t, table)
        try:
            from stoppred.core.versions import archive
            archive(ctx.out_dir, outputs["files"]["predict_json"])     # 出し直す前の一式を versions/ に残す
        except OSError as e:
            ctx.warnings.append(f"前の予想を versions/ に残せなかった: {type(e).__name__}: {e}")
        write_all(ctx)
        _record_substitutes(root, t, fs, out_root)
    return RunResult(ctx.exit_code, payload(ctx), ctx)


def _with_news(pred, fs):
    """予想の material（キーワードだけ）を、ニュースの表題まで入れた文にする（features/news.py）。
    項目は増やさない。理由文 reason と判定は変わらない。長期目線のように自分の材料を書いた行はそのまま。"""
    news = (fs.meta or {}).get("news") or {}
    if pred is None or pred.empty or not news:
        return pred
    short = fs.table.set_index("code")["material_text"].fillna("").astype(str)
    pred = pred.copy()
    pred["material"] = [news.get(c, m) if str(m or "") in ("", short.get(c, "")) else m
                        for c, m in zip(pred["code"], pred["material"])]
    return pred


def _record_substitutes(root: Path, t: date, fs, out_root) -> None:
    """何を何で代用したかを out/<予想日>/substitutes.json と out/substitute/代用の記録.csv に残す（core/autosub.py）。
    代用が無い日も substitutes.json は空の一覧で上書きする（前の回の代用が残って見えないように）。"""
    from stoppred.core import autosub
    from stoppred.core.readiness import load_info
    info = load_info(root)
    entries = []
    for x in (fs.meta or {}).get("substitutes", []) or []:
        lg = x.get("logical", "")
        entries.append({"kind": "自動で見つけたファイル" if x.get("auto") else "決まった代わり",
                        "logical": lg, "label": info.get(lg, {}).get("label", lg), "how": x.get("how", ""),
                        "file": x.get("source_file", ""), "rows": x.get("rows"), "keep": x.get("keep"),
                        "reason": x.get("reason", "")})
    base = Path(out_root or root / "out")
    autosub.write_day(base / t.isoformat(), t.isoformat(), fs.trade_date, entries)
    autosub.append_record(base, t.isoformat(), fs.trade_date, entries)


def _to_store(root: Path, t: date, raw_dir, tables: dict[str, Any], features) -> list[str]:
    """読み込んだ入力ファイルと表を SQLite（data/store/nakayoshi.sqlite）に入れる（core/store.py）。"""
    from stoppred.core.ready import input_files
    from stoppred.core.store import after_load
    raw = Path(raw_dir) if raw_dir else default_raw(root, t)
    files = [f for f in input_files(raw) if f.suffix.lower() != ".zip"]
    try:
        files = [f for f in files if f.stat().st_size > 0]
    except OSError:
        pass
    return after_load(root, t, raw, tables, features, used_files=files)


def _metrics_to_store(root: Path, t: date, table) -> None:
    """長期目線の prepare が JSON から作った指標（PER・PBR・12か月の騰落率など）を t_ptype_metrics に入れる。
    予想タイプ（stoppred/ptypes）の長期タイプが、同じ日に JSON（約4,500本）を読み直さずに使う。失敗しても予想は止めない。"""
    import os
    try:
        from stoppred.core.store import connect, load_config, save_table
        from stoppred.strategies.long_term.history import METRIC_COLUMNS
        cfg = load_config(root)
        if not cfg.get("enabled", True) or os.environ.get("NAKAYOSHI_STORE", "1").strip() in ("0", "off", "false", "no"):
            return
        cols = [c for c in METRIC_COLUMNS if c in table.columns]
        if len(cols) < 3 or "hist_days" not in cols or not (table["hist_days"].fillna(0) > 0).any():
            return
        from contextlib import closing
        with closing(connect(root, cfg)) as con, con:
            save_table(con, "ptype_metrics", t, table.loc[table["hist_days"].fillna(0) > 0, cols], source="long_term")
    except Exception:  # noqa: BLE001
        pass


def _repair_prompts(ctx: WriteContext, raw_dir, t: date, root: Path, out_root, *,
                    error: dict[str, Any] | None = None, gates: list[dict[str, Any]] | None = None) -> None:
    """止まった・捨てた入力ファイルだけを調べ、悪ければ out/errors/<日付>/ に修復プロンプトを書く
    （core/diagnose.py）。うまく読めた日はファイルを読み直さない。"""
    from stoppred.core.diagnose import diagnose_after_run
    paths = diagnose_after_run(raw_dir, t, root=root, error=error, gates=gates, out_root=out_root)
    if paths:
        ctx.warnings.append(f"読み込めなかった入力ファイルの修復プロンプト（別の AI に貼ると直せる）: {paths[-1].parent}")


def predict(target_date: date | str, strategy: str = "stop_next_day",
            raw_dir: str | Path | None = None, *, write: bool = False, **kw: Any) -> dict[str, Any]:
    """predict.json と同じ形の dict を返す。止まったら StopPredError。"""
    res = run_predict(target_date, strategy, raw_dir, write=write, **kw)
    if res.payload is None:
        err = res.context.error or {}
        e = StopPredError(err.get("message", "予想を作れませんでした"))
        e.exit_code = res.exit_code
        raise e
    return res.payload


def judge(target_date: date | str, strategy: str = "stop_next_day",
          raw_dir: str | Path | None = None, *, write: bool = False, **kw: Any) -> dict[str, Any]:
    """judge.json と同じ形の dict を返す。止まったら StopPredError。"""
    from stoppred.evaluate.judge import run_judge
    res = run_judge(target_date, strategy, raw_dir, write=write, **kw)
    if res.payload is None:
        err = res.context.error or {}
        e = StopPredError(err.get("message", "答え合わせができませんでした"))
        e.exit_code = res.exit_code
        raise e
    return res.payload
