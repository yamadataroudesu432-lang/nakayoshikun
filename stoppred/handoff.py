"""貯めて溜めて肥しの受け渡しファイル（tamete_handoff.sqlite、形式 1.x）から、足りない過去の日足だけを補う（N-05）。

決まり
  - 既定はオフ（config/control.toml [link] handoff）。オンでも、無い・壊れた・知らない形式のファイルは使わず、今までどおり動く。
  - 読み取り専用で開き、必要な行をメモリに読んだらすぐ閉じる（Windows では、開いている間は肥しが新しいファイルに置き換えられない）。
  - 予想する日 D には、D より前の日足だけを使う。今日の分は、D が先の日でも使わない（当日のデータの代わりにしない）。
  - 補うのは、仲良し君の日足（bars）がそろっていない日で、肥しの側で「そろっている」（coverage が complete）日だけ。
  - 補った行の src は「tamete:<元の出どころ>」。あとから本物（東証の表・答え合わせ・JPX株価 JSON）が入れば、そちらに置き換わる。
使うのは予想タイプ（stoppred/ptypes）の日足だけ。翌日ストップ高安など予想パターンの計算には入らない。
形式の正本は rxo-1-2-3/tamete の docs/HANDOFF_FORMAT.md。
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

NAME = "tamete_handoff.sqlite"
FOLDER = "貯めて溜めて肥しout"          # T_N_E の中
APPLICATION_ID, MAJOR = 1413565768, 1
SRC = "tamete"
FULL_DAY = 300                          # bars にこの銘柄数があれば、その日はそろっているとみなす（ptypes/bars.py と同じ）
MAX_DAYS = 260                          # さかのぼる営業日数（予想タイプがいちばん長く使うのは約1年）


class HandoffError(Exception):
    """使えない理由（画面とログに出す文）。"""


@dataclass
class Info:
    path: Path
    version: str
    exported_at: str
    last_date: str


def find(root: str | Path, ctl: dict[str, Any] | None = None) -> Path | None:
    """ファイルの場所。[link] handoff_file が空なら T_N_E/貯めて溜めて肥しout/。無ければ None。"""
    from stoppred import tne
    from stoppred.control import load_control
    ctl = ctl or load_control(root)
    v = str((ctl.get("link") or {}).get("handoff_file") or "").strip().strip('"')
    if v:
        p = Path(v).expanduser()
        p = p if p.is_absolute() else Path(root) / p
    else:
        base = tne.active(root, tne.config(ctl=ctl))
        if base is None:
            return None
        p = base / FOLDER / NAME
    return p if p.is_file() else None


def _open(p: Path) -> tuple[sqlite3.Connection, Info]:
    con = sqlite3.connect(f"{p.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
    try:
        if con.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
            raise HandoffError("肥しの受け渡しファイルではない")
        m = dict(con.execute("SELECT key, value FROM meta"))
        ver = str(m.get("format_version") or "")
        if m.get("format") != "tamete-handoff" or ver.split(".")[0] != str(MAJOR):
            raise HandoffError(f"知らない形式（{m.get('format')} {ver or '不明'}）")
        return con, Info(p, ver, str(m.get("exported_at") or ""), str(m.get("data_last_date") or ""))
    except BaseException:
        con.close()
        raise


def read_info(p: Path) -> Info:
    try:
        con, info = _open(p)
        con.close()
        return info
    except (sqlite3.Error, OSError, ValueError) as e:
        raise HandoffError(f"読めない（{type(e).__name__}: {e}）") from e


def read_prices(p: Path, *, before: date, skip: set[str], max_days: int = MAX_DAYS) -> tuple[Info, list[tuple]]:
    """before より前で、そろっている日の日足。skip の日は読まない。(情報, bars に入れる形の行)。"""
    try:
        con, info = _open(p)
        with closing(con):
            days = [r[0] for r in con.execute(
                "SELECT date FROM coverage WHERE dataset='daily_prices' AND status='complete' AND date < ? "
                "ORDER BY date DESC LIMIT ?", (before.isoformat(), max_days))]
            rows: list[tuple] = []
            for d in (x for x in days if x not in skip):
                rows += con.execute(
                    "SELECT p.code, p.trade_date, p.open, p.high, p.low, p.close, p.volume, p.close * p.volume, "
                    "? || ':' || COALESCE(s.name, '') FROM daily_prices p LEFT JOIN sources s USING (source_id) "
                    "WHERE p.trade_date = ? AND p.close > 0", (SRC, d)).fetchall()
            return info, rows
    except (sqlite3.Error, OSError, ValueError) as e:
        raise HandoffError(f"読めない（{type(e).__name__}: {e}）") from e


def fill_bars(con: sqlite3.Connection, p: Path, target: date, *, today: date | None = None) -> str:
    """bars のそろっていない過去日を補う。知らせる文を返す（何もしなければ空）。使えなければ HandoffError。"""
    from stoppred.core.datefmt import JST
    from stoppred.ptypes import bars as B
    B.ensure(con)
    before = min(target, today or datetime.now(JST).date())
    full = {r[0] for r in con.execute("SELECT date FROM bars GROUP BY date HAVING COUNT(*) >= ?", (FULL_DAY,))}
    info, rows = read_prices(p, before=before, skip=full)
    was = con.total_changes
    con.executemany("INSERT OR IGNORE INTO bars VALUES (?,?,?,?,?,?,?,?,?)", rows)     # 今ある値は変えない
    n = con.total_changes - was
    if not n:
        return ""
    return (f"足りない過去の日足を肥しから補った: {len({r[1] for r in rows})} 日分・{n:,} 行"
            f"（肥しの日足は {info.last_date or '？'} まで、書き出し {info.exported_at or '？'}）")


def fill_for_types(root: str | Path, con: sqlite3.Connection, target: date) -> list[str]:
    """予想タイプの前に呼ぶ。オフなら何もしない。使えない理由は知らせるだけで、止めない。"""
    from stoppred.control import load_control
    from stoppred.tne import _flag
    ctl = load_control(root)
    if not _flag((ctl.get("link") or {}).get("handoff", False)):
        return []
    p = find(root, ctl)
    if p is None:
        return ["肥しの受け渡しファイルが無いので、今ある日足だけを使う"]
    try:
        note = fill_bars(con, p, target)
    except (HandoffError, sqlite3.Error) as e:
        return [f"肥しの受け渡しファイルを使わない: {e}"]
    return [note] if note else []
