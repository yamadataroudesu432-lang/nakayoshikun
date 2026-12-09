"""抽出roid君1号の出力を data/raw/<予想する日>/ に集め、最後に _READY を置く（受け渡しの自動化）。

  python -m stoppred collect --src <抽出roid君1号の output フォルダ> --date 2026-12-10
  python -m stoppred collect --src <同> --date 2026-12-10 --judge     # 答え合わせ用の jpxquote を足す

抽出roid君1号は原本を output/raw/<保存した瞬間の日付>/ に、まとめの表を
output/抽出roid君1号_<モード>_<日時>.xlsx に置く。取得が0時をまたぐとフォルダが2つに分かれ、
大引け後（前営業日）と朝（予想する日）の2回に分けて取るとさらに分かれる。ここでは

  予想用（既定）: 前営業日 --after（15:00）から 予想する日 --until（08:30）までに保存されたもの
      - output/raw/<前営業日〜予想する日の各日>/ の原本（カレンダー日。休日のフォルダも見る）
      - output/抽出roid君1号_jpxquote_*.xlsx（ファイル名の日時、無ければ更新時刻で選ぶ）
  答え合わせ用（--judge）: 予想する日 --after から翌日 --until までの jpxquote だけ

を集める。同じ名前のファイルが2つの取得にあるときは新しい方を使う（朝の取り直しが勝つ）。
集めたあと必須ファイルがそろっていれば _READY を置く。そろっていなければ置かずに終了コード1
（daily_predict が _READY を待つ間、何度でも呼び直してよい）。
コピーは更新時刻を保つ（同じ論理名に複数当たったとき、stoppred は新しい方を使うため）。
"""
from __future__ import annotations

import fnmatch
import re
import shutil
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path

from stoppred.core.calendar import Calendar, to_date
from stoppred.core.discover import discover, load_sources

QUOTE_PATTERNS = ["抽出roid君1号_jpxquote_*.xlsx"]
_STAMP = re.compile(r"_(20\d{6})_(\d{6})")


@dataclass
class CollectResult:
    dest: Path
    copied: list[Path] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)       # 古い方・時間外などで使わなかったもの
    missing: list[str] = field(default_factory=list)       # 必須なのに無い論理名
    ready: bool = False
    lines: list[str] = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        return 0 if (self.ready or not self.missing) else 1


def _hm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def stamp_of(p: Path) -> datetime:
    """保存した時刻。ファイル名の _YYYYMMDD_HHMMSS を優先し、無ければ更新時刻（PC のローカル時刻）。"""
    m = _STAMP.search(p.name)
    if m:
        try:
            return datetime.strptime(m[1] + m[2], "%Y%m%d%H%M%S")
        except ValueError:
            pass
    return datetime.fromtimestamp(p.stat().st_mtime)


def _day_dirs(raw_root: Path, start: date, end: date) -> list[Path]:
    """output/raw/ の日付フォルダ（YYYY-MM-DD と YYYYMMDD のどちらの名前でも）。"""
    out = []
    d = start
    while d <= end:
        for name in (d.isoformat(), d.strftime("%Y%m%d")):
            p = raw_root / name
            if p.is_dir():
                out.append(p)
        d += timedelta(days=1)
    return out


def _gather(src: Path, start: datetime, end: datetime, *, judge: bool) -> tuple[dict[str, Path], list[str]]:
    picked: dict[str, Path] = {}
    skipped: list[str] = []

    def offer(p: Path) -> None:
        if not p.is_file() or p.name.startswith(".") or p.name.startswith("~$"):
            return
        st = stamp_of(p)
        if not (start <= st <= end):
            skipped.append(f"時間外 {p.name}（{st:%m/%d %H:%M}）")
            return
        key = _nfc(p.name)
        old = picked.get(key)
        if old is None:
            picked[key] = p
        elif stamp_of(old) < st:
            skipped.append(f"古い方 {old.parent.name}/{old.name}")
            picked[key] = p
        else:
            skipped.append(f"古い方 {p.parent.name}/{p.name}")

    if not judge:
        for d in _day_dirs(src / "raw", start.date(), end.date()):
            for p in sorted(d.iterdir()):
                offer(p)
    for p in sorted(src.iterdir()) if src.is_dir() else []:
        if any(fnmatch.fnmatchcase(_nfc(p.name), _nfc(pat)) for pat in QUOTE_PATTERNS):
            offer(p)
    return picked, skipped


def collect(src: str | Path, target_date: date | str, *, dest_root: str | Path,
            sources_path: str | Path, calendar: Calendar, after: str = "15:00",
            until: str = "08:30", judge: bool = False, dry_run: bool = False,
            now: datetime | None = None) -> CollectResult:
    src = Path(src)
    t = to_date(target_date)
    calendar.require_business_day(t)                    # 休場日なら終了コード3
    if judge:
        start = datetime.combine(t, _hm(after))
        end = datetime.combine(t + timedelta(days=1), _hm(until))
    else:
        start = datetime.combine(calendar.prev_business_day(t), _hm(after))
        end = datetime.combine(t, _hm(until))
    if now is not None:
        end = min(end, now)
    dest = Path(dest_root) / t.isoformat()
    res = CollectResult(dest=dest)
    res.lines.append(f"{'答え合わせ用' if judge else '予想用'}: {src} から "
                     f"{start:%Y-%m-%d %H:%M}〜{end:%Y-%m-%d %H:%M} に保存されたファイル → {dest}")
    if not src.is_dir():
        res.missing.append("（抽出roid君1号の output フォルダが無い）")
        res.lines.append(f"✗ フォルダがありません: {src}")
        return res

    picked, res.skipped = _gather(src, start, end, judge=judge)
    _, cfg = load_sources(sources_path)
    marker = cfg.get("ready_marker", "_READY")
    if judge and not picked:
        res.missing.append("quote_today")
        res.lines.append("✗ 答え合わせ用の jpxquote が見つからない（抽出roid君1号の jpxquote が終わっていない？）")
        return res

    if not dry_run:
        dest.mkdir(parents=True, exist_ok=True)
        if not judge and (dest / marker).exists():
            (dest / marker).unlink()                 # 集め直す間は _READY を外す
    for name, p in sorted(picked.items()):
        to = dest / name
        if not dry_run:
            shutil.copy2(p, to)
        res.copied.append(to)
        res.lines.append(f"✓ {p.parent.name}/{p.name}  ({stamp_of(p):%m/%d %H:%M})")
    out_of_window = [s for s in res.skipped if s.startswith("時間外")]
    for s in res.skipped:
        if not s.startswith("時間外"):
            res.lines.append(f"・使わない: {s}")
    if out_of_window:
        res.lines.append(f"・時間外のため使わない: {len(out_of_window)} 本")
    if judge:
        res.ready = True                              # 予想用の _READY はそのまま
        return res

    if dry_run:
        return res
    inv = discover(dest, sources_path, require_ready=False)
    res.missing = inv.missing_required()
    if res.missing:
        res.lines.append(f"✗ 必須ファイルが足りないので {marker} を置かない: {', '.join(res.missing)}")
        return res
    (dest / marker).write_bytes(b"")
    res.ready = True
    res.lines.append(f"✓ {marker} を置いた（{len(res.copied)} 本）")
    return res
