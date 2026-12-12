"""コマンドの入口（B）。設計書 10章。

  python -m stoppred predict  --date 2026-12-08 [--raw DIR] [--n 10] [--dry-run] [--strict | --allow-missing]
  python -m stoppred readiness --date 2026-12-08 [--raw DIR] [--json]（入力の集まり具合と信用度の目安）
  python -m stoppred judge    --date 2026-12-08 [--raw DIR] [--dry-run]
  python -m stoppred backtest --from 2026-12-01 --to 2026-12-31
  python -m stoppred calibrate [--from D1] [--to D2]
  python -m stoppred check-layout --raw DIR [--date YYYY-MM-DD]
  python -m stoppred collect  --date 2026-12-08 [--for predict|judge] [--extractor-out DIR] [--wait-min N]
  python -m stoppred calendar [--years 2026 2027] [--refresh] [--check] [--source auto|cao|rules]
  python -m stoppred setup    [--extractor-out DIR] [--no-schedule] [--test]（初回の準備を全部やる）
  python -m stoppred gui      [--date YYYY-MM-DD]（メイン画面。Windows は main.bat をダブルクリック）
  python -m stoppred scout    --date 2026-12-08 [--ai | --no-ai]（新しい銘柄を探す。AI の解説は設定で有効なときだけ）
  python -m stoppred ai       [--check] [--enable | --disable]（ローカルAI の接続確認・オン／オフ。既定はオフ）
  共通: --strategy stop_next_day（予想パターン）

終了コード: 0 正常 / 1 必須ファイル欠落・破損 / 2 日付照合失敗 / 3 休場日 / 4 候補不足（出力はされる）/
5 入力のレイアウト不一致
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from stoppred.contracts import EXIT_MISSING_INPUT, StopPredError


def _common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--strategy", default="stop_next_day", help="予想パターン（strategies/<名前>.toml）")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)
    p.add_argument("--out", default=None, help="出力先の親フォルダ（既定は out/）")


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m stoppred",
                                 description="翌営業日のストップ高・ストップ安予想（AI不使用）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("predict", help="予想を作る（前営業日夜〜当日6:30）")
    p.add_argument("--date", required=True, help="予想する日 YYYY-MM-DD")
    p.add_argument("--raw", default=None, help="入力フォルダ（既定は data/raw/<date>/）")
    p.add_argument("--n", type=int, default=None, help="各方向の銘柄数")
    p.add_argument("--dry-run", action="store_true", help="画面に出すだけでファイルを書かない")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--strict", action="store_true", help="警告も停止扱いにする")
    g.add_argument("--allow-missing", action="store_true",
                   help="必須データが足りなくても代用して予想する（信用度が下がる。中身は predict.json の data_quality）")
    _common(p)

    p = sub.add_parser("readiness", help="入力データの集まり具合と、今予想したときの信用度（目安）を出す")
    p.add_argument("--date", required=True, help="予想する日 YYYY-MM-DD")
    p.add_argument("--raw", default=None, help="入力フォルダ（既定は data/raw/<date>/）")
    p.add_argument("--json", action="store_true", help="JSON で出す")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("judge", help="答え合わせ（当日15:30以降）")
    p.add_argument("--date", required=True)
    p.add_argument("--raw", default=None)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--skip-missing", action="store_true",
                   help="予想が無ければ何もせず0で終わる（自動実行で hold_1week などに使う）")
    _common(p)

    p = sub.add_parser("backtest", help="期間を通して検証する")
    p.add_argument("--from", dest="start", required=True)
    p.add_argument("--to", dest="end", required=True)
    p.add_argument("--raw", default=None, help="日付フォルダの親（既定は data/raw/）")
    _common(p)

    p = sub.add_parser("calibrate", help="到達率表の更新案を出す（自動では書き換えない）")
    p.add_argument("--from", dest="start", default=None)
    p.add_argument("--to", dest="end", default=None)
    p.add_argument("--min-n", type=int, default=None, help="この件数未満の行は更新しない")
    p.add_argument("--records", default=None, help="履歴の代わりに過去の予想記録 CSV を使う")
    p.add_argument("--backtest-rows", default=None,
                   help="履歴の代わりに backtest の rows.csv を使う（--records と併用可）")
    _common(p)

    p = sub.add_parser("collect", help="抽出ロイド君の取得記録から data/raw/<日付>/ を作り _READY を置く")
    p.add_argument("--date", required=True, help="予想する日 YYYY-MM-DD")
    p.add_argument("--for", dest="purpose", choices=["predict", "judge"], default="predict",
                   help="predict=朝の予想用（既定）／judge=大引け後の答え合わせ用（当日の jpxquote・日報を足す）")
    p.add_argument("--extractor-out", default=None,
                   help="抽出ロイド君の output フォルダ（既定は config/collect.toml・環境変数 STOPPRED_EXTRACTOR_OUT）")
    p.add_argument("--raw", default=None, help="作るフォルダ（既定は data/raw/<date>/）")
    p.add_argument("--wait-min", type=float, default=0, help="必要な取得が終わるまで最大何分待つか")
    p.add_argument("--dry-run", action="store_true", help="何を集めるか出すだけでコピーしない")
    p.add_argument("--force", action="store_true", help="手で置いたフォルダ（collect.json が無い）でも作り直す")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("calendar", help="東証の休場日カレンダー（config/holidays.csv）を Python で作って入れる")
    p.add_argument("--years", type=int, nargs="*", default=None, help="対象の年（既定は今年と来年）")
    p.add_argument("--refresh", action="store_true", help="入っている年も作り直す（既定はまだ無い年だけ足す）")
    p.add_argument("--check", action="store_true", help="書き込まず、計算・内閣府の一覧と食い違いが無いか確かめる")
    p.add_argument("--source", choices=["auto", "cao", "rules"], default="auto",
                   help="auto=内閣府の祝日一覧→取れなければ祝日法で計算（既定）／cao=内閣府だけ／rules=計算だけ（ネット不要）")
    p.add_argument("--quiet", action="store_true", help="何も変えなかったときは何も出さない（毎日の自動実行用）")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("setup", help="初回の準備を全部やる（フォルダ・休場日・抽出ロイド君の場所・毎日の自動実行の登録・動作確認・メイン画面）")
    p.add_argument("--extractor-out", default=None,
                   help="抽出ロイド君のフォルダか、その output フォルダ（既定は自動で探す）")
    p.add_argument("--no-schedule", action="store_true", help="毎日の自動実行を登録しない")
    p.add_argument("--unschedule", action="store_true", help="登録した毎日の自動実行を消して終わる")
    p.add_argument("--test", action="store_true", help="最後に python -m pytest も流す（数分かかる）")
    p.add_argument("--dry-run", action="store_true", help="何をするか出すだけで何も変えない")
    p.add_argument("--no-open", action="store_true", help="終わったあとメイン画面を開かない")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("gui", help="メイン画面を開く（ボタンで予想・答え合わせなどを流し、状態と結果を目で見る）")
    p.add_argument("--date", default=None, help="開いたときの日付（既定は今日。休場日なら次の営業日）")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("doctor", help="運用チェック（抽出ロイド君の取得時刻・自動実行・予想と答え合わせの結果・erume への受け渡しを確かめる）")
    p.add_argument("--date", default=None, help="この日まで（既定は今日）")
    p.add_argument("--days", type=int, default=5, help="さかのぼる営業日数（既定 5）")
    p.add_argument("--json", action="store_true", help="機械向けに JSON で出す")
    p.add_argument("--no-schedule", action="store_true", help="自動実行の登録状況（schtasks / crontab）を調べない")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("scout", help="新しい銘柄を探す（今日の予想に入っていない銘柄から兆しのあるものを並べる。"
                                     "ローカルAI を有効にしていれば解説を付ける）")
    p.add_argument("--date", required=True, help="予想する日 YYYY-MM-DD")
    p.add_argument("--raw", default=None, help="入力フォルダ（既定は data/raw/<date>/）")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--ai", dest="use_ai", action="store_const", const=True, default=None,
                   help="設定に関わらず AI の解説を付ける")
    g.add_argument("--no-ai", dest="use_ai", action="store_const", const=False, help="AI の解説を付けない")
    p.add_argument("--dry-run", action="store_true", help="画面に出すだけでファイルを書かない")
    p.add_argument("--out", default=None, help="出力先の親フォルダ（既定は out/）")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("ai", help="ローカルAI（任意・既定はオフ）の設定を見る・接続を確かめる・オン／オフする")
    p.add_argument("--check", action="store_true", help="AI サーバーにつながるか、入っているモデルを確かめる")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--enable", action="store_true", help="ローカルAI を使う（config/ai.local.toml に保存）")
    g.add_argument("--disable", action="store_true", help="ローカルAI を使わない（config/ai.local.toml に保存）")
    p.add_argument("--provider", choices=["ollama", "openai"], default=None,
                   help="接続先の種類（ollama / openai = LM Studio など OpenAI 互換）")
    p.add_argument("--endpoint", default=None, help="接続先の URL（空なら種類ごとの既定）")
    p.add_argument("--model", default=None, help="使うモデル名（空なら最初のモデル）")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)

    p = sub.add_parser("check-layout", help="抽出roid君の新しい出力を本番の前に検査する")
    p.add_argument("--raw", required=True)
    p.add_argument("--date", default=None, help="予想する日（既定はフォルダ名）")
    _common(p)
    return ap


def _root(args) -> Path:
    from stoppred.api import ROOT
    return Path(args.root) if args.root else ROOT


def _print_payload(d: dict | None) -> None:
    if d is not None:
        print(json.dumps(d, ensure_ascii=False, indent=2))


def cmd_predict(args) -> int:
    from stoppred.api import run_predict
    res = run_predict(args.date, args.strategy, args.raw, root=_root(args), out_root=args.out,
                      n=args.n, strict=args.strict, write=not args.dry_run, allow_missing=args.allow_missing)
    if args.dry_run:
        _print_payload(res.payload)
    _report(res)
    return res.exit_code


def cmd_readiness(args) -> int:
    """終了コード: 0 そのまま予想できる / 4 代用すれば予想できる / 1 予想できない。"""
    from stoppred.core.calendar import Calendar, to_date
    from stoppred.core.readiness import assess
    root = _root(args)
    t = to_date(args.date)
    cal = Calendar.load(root / "config" / "holidays.csv")
    raw = Path(args.raw) if args.raw else root / "data" / "raw" / t.isoformat()
    r = assess(raw, t, root, cal=cal)

    def fill(text) -> str:                       # source_info.toml の <相場日> を実際の日付に
        text = str(text or "")
        return text.replace("<相場日>", r.trade_date.isoformat()) if r.trade_date else text
    if args.json:
        print(json.dumps({"target_date": t.isoformat(), "raw": str(raw), "level": r.level,
                          "level_text": r.level_text, "coverage": r.coverage, "confidence": r.confidence,
                          "can_predict": r.can_predict, "can_substitute": r.can_substitute, "note": r.note,
                          "inputs": [{"logical": x.logical, "label": x.label, "required": x.required,
                                      "status": x.status, "files": x.files, "note": x.note,
                                      "site": x.info.get("site", ""), "url": fill(x.info.get("url")),
                                      "file": fill(x.info.get("file"))} for x in r.rows]},
                         ensure_ascii=False, indent=2))
    else:
        print(f"{t} の入力（{raw}）: {r.summary()}" + (f"　※ {r.note}" if r.note else ""))
        for x in r.rows:
            print(f"  {x.mark} {x.label}（{'必須' if x.required else '推奨'}）: {x.status_text}"
                  + (f" — {x.note}" if x.note else ""))
            if x.status != "ok":
                print(f"      取得元: {x.info.get('site', '')}  {fill(x.info.get('url'))}")
                print(f"      ファイル名: {fill(x.info.get('file'))}")
    return 0 if r.can_predict else (4 if r.can_substitute else 1)


def cmd_judge(args) -> int:
    from stoppred.evaluate.judge import run_judge
    res = run_judge(args.date, args.strategy, args.raw, root=_root(args), out_root=args.out,
                    write=not args.dry_run, skip_missing=args.skip_missing)
    if args.dry_run:
        _print_payload(res.payload)
    _report(res)
    return res.exit_code


def _report(res) -> None:
    ctx = res.context
    if ctx.error:
        print(f"✗ 停止（終了コード {res.exit_code}）: {ctx.error.get('message')}", file=sys.stderr)
    for w in ctx.warnings:
        print(f"⚠ {w}", file=sys.stderr)
    for p in ctx.written:
        print(f"書き出し: {p}", file=sys.stderr)


def cmd_backtest(args) -> int:
    from stoppred.evaluate.backtest import run_backtest
    from stoppred.strategies.registry import load_strategy
    root = _root(args)
    st = load_strategy(args.strategy, root)
    res = run_backtest(args.start, args.end, st, root=root, raw_root=args.raw)
    out = Path(args.out or root / "out") / "backtest"
    for p in res.write(out, f"{args.strategy}_{args.start}_{args.end}"):
        print(f"書き出し: {p}", file=sys.stderr)
    print(res.by_conditions.to_string(index=False))
    print(res.by_r_band.to_string(index=False))
    return 0


def cmd_calibrate(args) -> int:
    from stoppred.evaluate.calibrate import run_calibrate
    root = _root(args)
    res = run_calibrate(args.strategy, root=root, start=args.start, end=args.end,
                        min_n=args.min_n, out_root=args.out, records=args.records,
                        backtest_rows=args.backtest_rows)
    for line in res.lines:
        print(line)
    for p in res.written:
        print(f"書き出し: {p}", file=sys.stderr)
    return 0


def cmd_check_layout(args) -> int:
    from stoppred.core.check_layout import check_layout
    date = args.date or Path(args.raw).resolve().name
    ok, lines = check_layout(args.raw, date, root=_root(args))
    for line in lines:
        print(line)
    return 0 if ok else 5


def cmd_collect(args) -> int:
    from stoppred.collect import run_collect
    res = run_collect(args.date, purpose=args.purpose, root=_root(args),
                      extractor_out=args.extractor_out, raw_dir=args.raw,
                      wait_min=args.wait_min, write=not args.dry_run, force=args.force)
    for line in res.lines():
        print(line)
    return res.exit_code


def cmd_calendar(args) -> int:
    from stoppred.core.jp_calendar import HolidaysWriteError, check_calendar, ensure_calendar
    path = _root(args) / "config" / "holidays.csv"
    if args.check:
        ok, lines = check_calendar(path, args.years, source=args.source)
        for line in lines:
            print(line)
        return 0 if ok else 1
    try:
        res = ensure_calendar(path, args.years, source=args.source, refresh=args.refresh)
    except HolidaysWriteError as e:
        print(f"✗ {e}", file=sys.stderr)
        return 1
    if not (args.quiet and not res.rewritten and not res.notes):
        for line in res.lines():
            print(line)
        if res.rewritten:
            print(f"書き出し: {path}（UTF-8 BOM付き）", file=sys.stderr)
    return 0


def cmd_setup(args) -> int:
    from stoppred.tools.setup_env import run_setup
    return run_setup(_root(args), extractor_out=args.extractor_out, schedule=not args.no_schedule,
                     unschedule=args.unschedule, run_tests=args.test, dry_run=args.dry_run,
                     open_gui=not args.no_open)


def cmd_doctor(args) -> int:
    import json

    from stoppred.tools.doctor import run_doctor
    rep = run_doctor(_root(args), end=args.date, days=args.days,
                     schedule_run=False if args.no_schedule else None)
    if args.json:
        print(json.dumps(rep.to_dict(), ensure_ascii=False, indent=1, default=str))
    else:
        print(rep.text())
    return rep.exit_code


def cmd_scout(args) -> int:
    """終了コード: 0 正常（候補が0件でも）/ 1 入力が読めない（他の終了コードは predict と同じ）。"""
    from stoppred.ai import load_ai_config
    from stoppred.scout import lower_priority, run_scout
    root = _root(args)
    if load_ai_config(root)["scout"].get("low_priority", True):
        lower_priority()
    res = run_scout(args.date, root=root, raw_dir=args.raw, out_root=args.out, use_ai=args.use_ai,
                    write=not args.dry_run)
    for line in res.lines():
        print(line)
    for p in res.written:
        print(f"書き出し: {p}", file=sys.stderr)
    return 0


def cmd_ai(args) -> int:
    from stoppred.ai import AIError, LocalAI, load_ai_config, save_ai_local
    from stoppred.ai.config import PROVIDERS, endpoint_of
    root = _root(args)
    change: dict = {}
    if args.enable or args.disable:
        change["enabled"] = bool(args.enable)
    for k in ("provider", "endpoint", "model"):
        if getattr(args, k) is not None:
            change[k] = getattr(args, k)
    if change:
        print(f"保存: {save_ai_local(root, change)}")
    a = load_ai_config(root)["ai"]
    print(f"ローカルAI: {'オン' if a['enabled'] else 'オフ（使わない）'}　接続先: {PROVIDERS[a['provider']]} "
          f"{endpoint_of(a)}　モデル: {a.get('model') or '（最初のモデル）'}")
    if not args.check:
        return 0
    try:
        for line in LocalAI(a).check():
            print(line)
    except AIError as e:
        print(f"✗ {e}", file=sys.stderr)
        return 1
    return 0


def cmd_gui(args) -> int:
    from stoppred.gui import main as gui_main
    return gui_main(_root(args), args.date)


COMMANDS = {"predict": cmd_predict, "readiness": cmd_readiness, "judge": cmd_judge, "backtest": cmd_backtest,
            "calibrate": cmd_calibrate, "check-layout": cmd_check_layout, "collect": cmd_collect,
            "calendar": cmd_calendar, "setup": cmd_setup, "gui": cmd_gui, "doctor": cmd_doctor,
            "scout": cmd_scout, "ai": cmd_ai}


def _utf8_stdio() -> None:
    """画面でなくファイルに出すとき（タスク スケジューラの >> out\\daily.log など）も UTF-8 で書く。
    Windows はそのままだと Shift_JIS（cp932）になり、✓・⚠ が書けずに落ちたり、ログが文字化けしたりする。"""
    for s in (sys.stdout, sys.stderr):
        enc = (getattr(s, "encoding", "") or "").lower().replace("-", "").replace("_", "")
        if enc != "utf8" and hasattr(s, "reconfigure"):
            try:
                s.reconfigure(encoding="utf-8")
            except Exception:  # noqa: BLE001
                pass


def main(argv: list[str] | None = None) -> int:
    _utf8_stdio()
    args = parser().parse_args(argv)
    try:
        return COMMANDS[args.cmd](args)
    except StopPredError as e:
        print(f"✗ 停止（終了コード {e.exit_code}）: {e}", file=sys.stderr)
        return e.exit_code
    except Exception as e:  # noqa: BLE001  想定外も「必須ファイル欠落・破損」と同じく止める
        print(f"✗ 想定外のエラー: {type(e).__name__}: {e}", file=sys.stderr)
        return EXIT_MISSING_INPUT


if __name__ == "__main__":
    sys.exit(main())
