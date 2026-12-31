"""「抽出ロイド君で抽出」のあと、取ったデータをどの日のフォルダに集めるか・結果をどう知らせるか（2026-12-22）。

抽出にかかるのは10分以上なので、画面で選んでいる日を1日まちがえただけで取ったデータが使われないことが無いように、
集める日は「いま取るデータが使える日」を時計で決める。ファイルは探さない（軽い）。

  営業日の [judge].from（15:30）以降   … その日の答え合わせと、翌営業日の予想
  翌営業日の [predict].until（8:30）まで … その営業日の予想
  営業日の 8:30〜15:30                 … どの日の予想にも使わない（答えが混ざるため）

集めた結果は3つに分ける:
  - 翌朝の一括（batch_stop_pre）で取るもの … まだ出ていないだけ。失敗にしない
  - 今回の一括で取りにいったのに1本も無いもの … ⚠（終了コード 4）
  - それ以外（予想の朝を過ぎても足りないなど） … これまでどおり ✗（終了コード 1）
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from stoppred.contracts import EXIT_FEW_CANDIDATES, EXIT_MISSING_INPUT, EXIT_OK
from stoppred.core.calendar import Calendar

EXIT_PARTIAL = EXIT_FEW_CANDIDATES        # 4 = 画面では ⚠（取れた分は集めた。一部が取れていない）


@dataclass
class DayPlan:
    targets: list[tuple[date, str]]                      # (集める日, "predict" | "judge")
    notes: list[str] = field(default_factory=list)       # 抽出の前に出す


def usable_day(now: datetime, cal: Calendar, cfg: dict[str, Any]) -> date | None:
    """now に取ったデータを予想に使える日。営業日の場中（8:30〜15:30）は None。"""
    from stoppred.collect import _at
    today = now.date()
    if not cal.is_business_day(today):
        return cal.next_business_day(today)
    p = cfg.get("predict") or {}
    if now <= _at(today, p.get("until", "08:30")):
        return today
    if now >= _at(today, p.get("from", "15:30")):
        return cal.next_business_day(today)
    return None


def plan_days(selected: date, mode: str, now: datetime, cal: Calendar, cfg: dict[str, Any]) -> DayPlan:
    """選んでいる日 selected と、いま流すモードから、集める日を決める。"""
    from stoppred.collect import _at
    day = usable_day(now, cal, cfg)
    if day is None:
        return DayPlan([(selected, "predict")],
                       ["⚠ 場中（8:30〜15:30）に取ったデータは、答えが混ざるのでどの日の予想にも使わない"
                        "（予想用は 15:30 より後か、翌朝 8:30 までに取る）"])
    if selected == day:
        return DayPlan([(selected, "predict")])
    targets: list[tuple[date, str]] = []
    judge_mode = str((cfg.get("auto_extract") or {}).get("judge_mode", "batch_stop"))
    today = now.date()
    if (selected == today and mode == judge_mode and cal.is_business_day(today)
            and now >= _at(today, (cfg.get("judge") or {}).get("from", "15:30"))):
        targets.append((selected, "judge"))
    targets.append((day, "predict"))
    to = f"{day.isoformat()} の予想" + ("と、選んでいる日の答え合わせ" if len(targets) == 2 else "")
    return DayPlan(targets, [f"・選んでいる日は {selected.isoformat()} ですが、いま取るデータは{to}に使うものなので、そちらに集めます"])


def _spec(cfg: dict[str, Any], logical: str) -> tuple[str, str]:
    from stoppred.gapfill import _split, settings
    return _split(settings(cfg)["parts"].get(logical, ""))


def _tried(mode: str, cfg: dict[str, Any]) -> set[str]:
    """このモードの一括が流す取得（[gapfill.parts] に「モード:取得」として出てくるもの）。"""
    from stoppred.gapfill import _split, settings
    st = settings(cfg)
    specs = [_split(s) for s in [*st["parts"].values(), *st["judge_parts"].values()]]
    return {child for parent, child in specs if parent == mode and child}


def quote_count(names: list[str]) -> int | None:
    """集めた JPX株価_<コード>.json の銘柄数。jpxquote の表しか無い・何も無いときは None（数えない）。
    TradingView の表（tvquote_日本株_*.csv）がある日の JSON は、そこに無い数十銘柄だけなので数えない。"""
    from stoppred.loaders.jpx_json import _CODE
    if any(n.startswith("tvquote_") for n in names):
        return None
    codes = {m.group(1) for n in names if (m := _CODE.match(n))}
    return len(codes) or None


def judge_result(res, day: date, mode: str, now: datetime, cfg: dict[str, Any], root: Path) -> tuple[int, list[str]]:
    """予想用に集めた結果 res を、終了コードと表示の行に直す。"""
    ae = cfg.get("auto_extract") or {}
    pre = str(ae.get("predict_mode", "batch_stop_pre"))
    lines: list[str] = []
    code = res.exit_code
    waiting = now.date() < day and mode != pre           # 翌朝の一括はまだ先
    explained = [w for w in res.warnings if w.startswith("足りない: ")] if waiting else []
    failed: list[str] = []
    if waiting and code == EXIT_MISSING_INPUT and res.copied and set(res.lacking_modes) <= {pre}:
        tried = _tried(mode, cfg)
        failed = [k for k in res.missing if _spec(cfg, k)[1] in tried]
        later = [k for k in res.missing if k not in failed]
        code = EXIT_OK
        explained += [w for w in res.warnings if "の取得記録が無い" in w]
        lines.append(f"・{day.isoformat()} の朝に取るもの（まだ出ていないので、いま無くて正常）: "
                     + "・".join([f"{pre} の取得", *later]))
        if not ae.get("enabled", False):
            lines.append(f"・仲良し君の自動抽出は切です。{day.isoformat()} の 5:30〜8:30 に、抽出ロイド君の自動取得で {pre} を取るか、"
                         "このボタンをもう一度押してください")
        if failed:
            code = EXIT_PARTIAL
            kids = list(dict.fromkeys(_spec(cfg, k)[1] for k in failed))
            lines.append(f"⚠ 今回取りにいったのに取れていない: {'・'.join(failed)}（抽出ロイド君の {'・'.join(kids)}）。"
                         "上のログに HTTP Error 403 があれば、相手のサイトがアクセスを断っている。すぐに何度も取り直さず、朝の取得を待つ")
    n = quote_count([c["name"] for c in res.copied])
    low = _quote_min_rows(root)
    if n is not None and n < low:
        lines.append(f"⚠ JPX株価は {n} 銘柄しか無い（予想に使うには {low:,} 銘柄より多く要る）。"
                     "抽出ロイド君のログの「JPX株価情報: 対象 ○ 銘柄」が数十なら、抽出ロイド君の側で対象の銘柄が欠けている")
        code = code or EXIT_PARTIAL
    return code, [f"⚠ {w}" for w in res.warnings if w not in explained] + lines


def _quote_min_rows(root: Path) -> int:
    from stoppred.core.layout import load_layout
    try:
        return int(load_layout("quote_today", Path(root) / "config" / "layouts").min_rows)
    except Exception:  # noqa: BLE001  数えられないだけなので止めない
        return 0


__all__ = ["DayPlan", "EXIT_PARTIAL", "judge_result", "plan_days", "quote_count", "usable_day"]
