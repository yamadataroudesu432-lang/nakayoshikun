"""コマンドの入口（B）。設計書 10章。

  python -m stoppred predict  --date 2026-12-08 [--raw DIR] [--n 10] [--dry-run] [--strict]
  python -m stoppred judge    --date 2026-12-08 [--raw DIR] [--dry-run]
  python -m stoppred backtest --from 2026-12-01 --to 2026-12-31
  python -m stoppred calibrate [--from D1] [--to D2]
  python -m stoppred check-layout --raw DIR [--date YYYY-MM-DD]
  python -m stoppred collect  --src <抽出roid君1号の output> --date 2026-12-08 [--judge] [--dry-run]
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
    p.add_argument("--strict", action="store_true", help="警告も停止扱いにする")
    _common(p)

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

    p = sub.add_parser("check-layout", help="抽出roid君の新しい出力を本番の前に検査する")
    p.add_argument("--raw", required=True)
    p.add_argument("--date", default=None, help="予想する日（既定はフォルダ名）")
    _common(p)
    p = sub.add_parser("collect", help="抽出roid君1号の出力を data/raw/<予想する日>/ に集めて _READY を置く")
    p.add_argument("--src", required=True, help="抽出roid君1号の output フォルダ（raw/ と jpxquote の xlsx がある所）")
    p.add_argument("--date", required=True, help="予想する日 YYYY-MM-DD")
    p.add_argument("--dest", default=None, help="置き場所の親（既定は data/raw/）")
    p.add_argument("--after", default="15:00", help="前営業日（--judge なら当日）のこの時刻以降に保存されたものを集める")
    p.add_argument("--until", default="08:30", help="予想する日（--judge なら翌日）のこの時刻までに保存されたもの")
    p.add_argument("--judge", action="store_true", help="答え合わせ用に当日大引け後の jpxquote だけを足す")
    p.add_argument("--dry-run", action="store_true", help="何を集めるかを出すだけでコピーしない")
    p.add_argument("--root", default=None, help=argparse.SUPPRESS)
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
                      n=args.n, strict=args.strict, write=not args.dry_run)
    if args.dry_run:
        _print_payload(res.payload)
    _report(res)
    return res.exit_code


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
    from datetime import datetime

    from stoppred.core.calendar import Calendar
    from stoppred.tools.collect import collect
    root = _root(args)
    res = collect(args.src, args.date, dest_root=args.dest or root / "data" / "raw",
                  sources_path=root / "config" / "sources.toml",
                  calendar=Calendar.load(root / "config" / "holidays.csv"),
                  after=args.after, until=args.until, judge=args.judge, dry_run=args.dry_run,
                  now=datetime.now())
    for line in res.lines:
        print(line)
    return res.exit_code


COMMANDS = {"predict": cmd_predict, "judge": cmd_judge, "backtest": cmd_backtest,
            "calibrate": cmd_calibrate, "check-layout": cmd_check_layout,
            "collect": cmd_collect}


def main(argv: list[str] | None = None) -> int:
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
