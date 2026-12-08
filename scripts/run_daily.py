"""毎日の自動実行（タスクスケジューラ・cron から呼ぶ入口）。設計書 10章・11章。

    python scripts/run_daily.py predict            # 朝 6:00。data/raw/<今日>/_READY を待って予想
    python scripts/run_daily.py judge              # 22:30。今日の4本値（答え側の jpxquote）が置かれた後に答え合わせ
    python scripts/run_daily.py predict --date 2026-12-08 --strategies stop_next_day,hold_1week

やること:
  - 休場日（config/holidays.csv）なら何もせず 0 で終わる。
  - predict は _READY が置かれるまで --wait-min 分（既定 90）待つ。来なければ終了コード1。
  - パターンごとに stoppred の api を呼ぶ。終了コード 0・4 は成功扱い（4 は候補不足の警告で _DONE あり）。
  - 実行の記録を logs/daily_YYYYMMDD.log に追記する（out/ の run.log とは別。いつ動いたかの控え）。
  - 戻り値はパターンの終了コードのうち一番大きいもの（0・4 は 0 に丸める）。タスクスケジューラの
    「前回の実行結果」で失敗が分かるようにするため。

AI は使わない。中で呼ぶのは stoppred.api.run_predict / stoppred.evaluate.judge.run_judge だけ。
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from stoppred.contracts import EXIT_FEW_CANDIDATES, EXIT_OK  # noqa: E402
from stoppred.core.calendar import Calendar, to_date  # noqa: E402

JST = timezone(timedelta(hours=9))
DEFAULT_STRATEGIES = {"predict": "stop_next_day,hold_1week", "judge": "stop_next_day,hold_1week"}


def today_jst(now: datetime | None = None) -> date:
    return (now or datetime.now(JST)).astimezone(JST).date()


class DailyLog:
    def __init__(self, logs_dir: Path, day: date):
        logs_dir.mkdir(parents=True, exist_ok=True)
        self.path = logs_dir / f"daily_{day:%Y%m%d}.log"

    def __call__(self, msg: str) -> None:
        line = f"{datetime.now(JST):%Y-%m-%d %H:%M:%S} {msg}"
        print(line, flush=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(line + "\n")


def wait_ready(raw_dir: Path, wait_min: float, poll_sec: float, log, sleep=time.sleep) -> bool:
    ready = raw_dir / "_READY"
    deadline = time.monotonic() + wait_min * 60
    first = True
    while True:
        if ready.exists():
            return True
        if time.monotonic() >= deadline:
            return False
        if first:
            log(f"_READY 待ち: {ready}（最大 {wait_min:g} 分）")
            first = False
        sleep(poll_sec)


def run(mode: str, day: date, strategies: list[str], *, root: Path = ROOT,
        raw_root: Path | None = None, out_root: Path | None = None, wait_min: float = 90,
        poll_sec: float = 60, log=None, sleep=time.sleep) -> int:
    raw_root = raw_root or root / "data" / "raw"
    log = log or DailyLog(root / "logs", day)
    cal = Calendar.load(root / "config" / "holidays.csv")
    if not cal.is_business_day(day):
        log(f"{mode} {day}: 休場日なので何もしない")
        return 0
    raw_dir = raw_root / day.isoformat()
    if mode == "predict" and not wait_ready(raw_dir, wait_min, poll_sec, log, sleep):
        log(f"predict {day}: _READY が来なかった（{raw_dir}）。抽出roid君の取得を確認してください")
        return 1

    worst = 0
    for name in strategies:
        try:
            if mode == "predict":
                from stoppred.api import run_predict
                res = run_predict(day, name, raw_dir, root=root, out_root=out_root)
            else:
                from stoppred.evaluate.judge import run_judge
                res = run_judge(day, name, raw_dir, root=root, out_root=out_root)
            code = res.exit_code
            err = (res.context.error or {}).get("message", "") if res.context.error else ""
        except Exception as e:  # 想定外の例外も記録して次のパターンへ
            code, err = 9, f"{type(e).__name__}: {e}"
        ok = code in (EXIT_OK, EXIT_FEW_CANDIDATES)
        log(f"{mode} {day} {name}: 終了コード {code}{'（候補不足の警告）' if code == EXIT_FEW_CANDIDATES else ''}"
            f"{'' if ok else ' ✗ ' + err}")
        worst = max(worst, 0 if ok else code)
    return worst


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="stoppred の毎日の自動実行")
    ap.add_argument("mode", choices=["predict", "judge"])
    ap.add_argument("--date", default=None, help="既定は今日（日本時間）")
    ap.add_argument("--strategies", default=None, help="カンマ区切り。既定 stop_next_day,hold_1week")
    ap.add_argument("--raw-root", default=None, help="既定 data/raw/")
    ap.add_argument("--out-root", default=None, help="既定 out/")
    ap.add_argument("--wait-min", type=float, default=90, help="_READY を待つ分数（predict のみ）")
    ap.add_argument("--poll-sec", type=float, default=60)
    a = ap.parse_args(argv)
    day = to_date(a.date) if a.date else today_jst()
    names = [s.strip() for s in (a.strategies or DEFAULT_STRATEGIES[a.mode]).split(",") if s.strip()]
    return run(a.mode, day, names,
               raw_root=Path(a.raw_root) if a.raw_root else None,
               out_root=Path(a.out_root) if a.out_root else None,
               wait_min=a.wait_min, poll_sec=a.poll_sec)


if __name__ == "__main__":
    sys.exit(main())
