"""いらないデータの削除。

  python -m stoppred cleanup            消すものの一覧と大きさを出すだけ（何も消さない）
  python -m stoppred cleanup --yes      一覧のものを消す

消すもの（config/control.toml の [cleanup]。0 の種類は消さない）:
  - data/raw/<日付>/   raw_keep_days 日より前（答え合わせ・バックテストに使うので既定 60 日残す）
  - out/<日付>/        out_keep_days 日より前（予想・答え合わせの記録。既定 0＝消さない）
  - out/errors/<日付>/ errors_keep_days 日より前（修復プロンプト）
  - データベース data/store/nakayoshi.sqlite の古い日 store_keep_days 日より前（入力の圧縮コピーと読み取った表。
    既定 0＝消さない。消したあと VACUUM で小さくし直す）
  - 書きかけ・一時ファイル（.tmp・.crdownload・.part・~$*.xlsx）。今まさに書いている物を消さないよう、10 分より前のものだけ
  - out/*.log が log_max_mb より大きければ、後ろの半分だけ残す

data/history（較正・答え合わせの履歴）・config・抽出ロイド君のフォルダには触らない。
日付は今日（日本時間）から数える。日付として読めないフォルダには触らない。
"""
from __future__ import annotations

import shutil
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

JST = timezone(timedelta(hours=9))
TEMP_SUFFIXES = (".tmp", ".crdownload", ".part")
TEMP_MIN_AGE_SEC = 600


@dataclass
class Item:
    path: Path
    kind: str            # raw / out / errors / temp / log / store
    size: int
    why: str
    before: date | None = None   # store のとき: この日より前を消す


@dataclass
class Plan:
    items: list[Item] = field(default_factory=list)

    @property
    def size(self) -> int:
        return sum(i.size for i in self.items)

    def lines(self, root: Path, limit: int = 60) -> list[str]:
        if not self.items:
            return ["消すものはありません。"]
        out = [f"消すもの {len(self.items)} 件・{_human(self.size)}:"]
        for i in self.items[:limit]:
            try:
                rel = i.path.relative_to(root)
            except ValueError:
                rel = i.path
            out.append(f"  - {rel}（{_human(i.size)}・{i.why}）")
        if len(self.items) > limit:
            out.append(f"  …ほか {len(self.items) - limit} 件")
        return out


def _human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}GB"


def _size(p: Path) -> int:
    if p.is_file():
        try:
            return p.stat().st_size
        except OSError:
            return 0
    total = 0
    for f in p.rglob("*"):
        try:
            if f.is_file():
                total += f.stat().st_size
        except OSError:
            continue
    return total


def _old_dated(parent: Path, keep_days: int, today: date, depth: int = 3) -> list[tuple[Path, date]]:
    if keep_days <= 0 or not parent.is_dir():
        return []
    from stoppred.core.datefmt import scan_date_dirs
    first = today - timedelta(days=keep_days)
    out = []
    for d, paths in scan_date_dirs(parent, ref=today, max_depth=depth).items():
        if d < first:
            out += [(p, d) for p in paths if p.is_dir()]
    return sorted(out, key=lambda x: (x[1], str(x[0])))


def plan_cleanup(root: str | Path, cfg: dict[str, Any] | None = None, *, today: date | None = None) -> Plan:
    root = Path(root)
    if cfg is None:
        from stoppred.control import load_control
        cfg = load_control(root)["cleanup"]
    today = today or datetime.now(JST).date()
    plan = Plan()
    seen: set[Path] = set()

    def add(p: Path, kind: str, why: str) -> None:
        if p in seen:
            return
        seen.add(p)
        plan.items.append(Item(p, kind, _size(p), why))

    for p, d in _old_dated(root / "data" / "raw", int(cfg.get("raw_keep_days", 0) or 0), today):
        add(p, "raw", f"{d} の入力（{cfg['raw_keep_days']} 日より前）")
    for p, d in _old_dated(root / "out", int(cfg.get("out_keep_days", 0) or 0), today, 1):
        add(p, "out", f"{d} の予想・答え合わせ（{cfg['out_keep_days']} 日より前）")
    for p, d in _old_dated(root / "out" / "errors", int(cfg.get("errors_keep_days", 0) or 0), today, 1):
        add(p, "errors", f"{d} の修復プロンプト（{cfg['errors_keep_days']} 日より前）")
    sk = int(cfg.get("store_keep_days", 0) or 0)
    if sk > 0:
        try:
            from stoppred.core.store import db_path, old_dates
            before = today - timedelta(days=sk)
            days, size = old_dates(root, before)
            if days:
                plan.items.append(Item(db_path(root), "store", size,
                                       f"データベースの {days[0]}〜{days[-1]} の {len(days)} 日分（{sk} 日より前）",
                                       before))
        except Exception:  # noqa: BLE001  データベースが読めないときは触らない
            pass
    if cfg.get("temp_files", True):
        now = time.time()
        for base in (root / "data" / "raw", root / "out"):
            if not base.is_dir():
                continue
            for f in base.rglob("*"):
                name = f.name.lower()
                if not (name.endswith(TEMP_SUFFIXES) or (name.startswith("~$") and ".xls" in name)):
                    continue
                try:
                    if not f.is_file() or now - f.stat().st_mtime < TEMP_MIN_AGE_SEC:
                        continue
                except OSError:
                    continue
                if any(parent in seen for parent in f.parents):
                    continue
                add(f, "temp", "書きかけ・一時ファイル")
    max_mb = float(cfg.get("log_max_mb", 0) or 0)
    if max_mb > 0 and (root / "out").is_dir():
        for f in sorted((root / "out").glob("*.log")):
            try:
                n = f.stat().st_size
            except OSError:
                continue
            if n > max_mb * 1024 * 1024:
                plan.items.append(Item(f, "log", n // 2, f"ログが {max_mb:g}MB を超えた（前の半分を消す）"))
    return plan


def _trim_log(p: Path) -> None:
    data = p.read_bytes()
    keep = data[len(data) // 2:]
    nl = keep.find(b"\n")
    keep = keep[nl + 1:] if nl >= 0 else keep
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_bytes(b"(... cleanup: older half removed ...)\n" + keep)
    tmp.replace(p)


def run_cleanup(root: str | Path, plan: Plan) -> tuple[int, list[str]]:
    """plan のものを消す。(消せなかった数, 画面に出す行)。"""
    root = Path(root)
    lines: list[str] = []
    failed = 0
    for i in plan.items:
        try:
            if i.kind == "log":
                _trim_log(i.path)
            elif i.kind == "store":
                from stoppred.core.store import prune
                n, freed = prune(root, i.before)
                lines.append(f"✓ データベースから {n} 日分を消し、{_human(freed)} 小さくした: {i.path}")
                continue
            elif i.path.is_dir():
                shutil.rmtree(i.path)
            elif i.path.exists():
                i.path.unlink()
            lines.append(f"✓ 消した: {i.path}")
        except (OSError, sqlite3.Error) as e:
            failed += 1
            lines.append(f"✗ 消せなかった: {i.path}（{e}。開いているアプリを閉じてからもう一度）")
    lines.append(f"{len(plan.items) - failed} 件・約 {_human(plan.size)} を空けました。" if plan.items else "消すものはありません。")
    return failed, lines


__all__ = ["Item", "Plan", "plan_cleanup", "run_cleanup"]
