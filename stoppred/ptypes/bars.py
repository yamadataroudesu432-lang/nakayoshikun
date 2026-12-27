"""日足（1銘柄1日1行）を SQLite の bars に貯める。予想タイプの日足の計算と答え合わせに使う。

入れ方（重くしないため、ファイルを読み直さない順に）:
  1. 予想が入れた表 t_quote_today（相場日の4本値・売買高・売買代金）と t_labels（答え側の4本値）を SQL で写す。
     その日の表が入れ替わったとき（loads.saved_at が変わったとき）だけ写し直す。
  2. 答え合わせ（judge）が読んだ当日の4本値（メモリにある表）をそのまま足す（add_frame）。
  3. JPX株価_<コード>.json の約1年分の日足（A_HISTDAYL）。1日1回まで（長期タイプを流すときか、
     日足が足りないときだけ）。JSON の売買代金は 終値×売買高 の目安（src = json）。
     東証の表（quote・labels）のある日はそちらを優先する。
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

SCHEMA = """
CREATE TABLE IF NOT EXISTS bars (
    code TEXT NOT NULL, date TEXT NOT NULL, open REAL, high REAL, low REAL, close REAL,
    volume REAL, value REAL, src TEXT, PRIMARY KEY (code, date)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS bars_date ON bars(date);
CREATE TABLE IF NOT EXISTS ptype_meta (key TEXT PRIMARY KEY, value TEXT);
"""


# 肥しから補った行（stoppred/handoff.py。src が tamete で始まる）だけは、あとから来た本物の値で置き換える
_OVER_FILLED = (" ON CONFLICT(code, date) DO UPDATE SET open=excluded.open, high=excluded.high, low=excluded.low, "
                "close=excluded.close, volume=excluded.volume, value=excluded.value, src=excluded.src "
                "WHERE bars.src LIKE 'tamete%'")


def ensure(con: sqlite3.Connection) -> None:
    con.executescript(SCHEMA)


def meta_get(con: sqlite3.Connection, key: str) -> str | None:
    r = con.execute("SELECT value FROM ptype_meta WHERE key=?", (key,)).fetchone()
    return r[0] if r else None


def meta_set(con: sqlite3.Connection, key: str, value: str) -> None:
    con.execute("INSERT OR REPLACE INTO ptype_meta VALUES (?,?)", (key, value))


def _cols(con: sqlite3.Connection, tbl: str) -> set[str]:
    return {r[1] for r in con.execute(f'PRAGMA table_info("{tbl}")')}


def sync_from_store(con: sqlite3.Connection) -> int:
    """t_quote_today・t_labels のうち、まだ写していない日（入れ替わった日）を bars に写す。写した日数。"""
    ensure(con)
    n = 0
    have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "loads" not in have:
        return 0
    for tbl, mode, tail in (("labels", "", _OVER_FILLED), ("quote_today", "OR REPLACE", "")):
        t = f"t_{tbl}"
        if t not in have:
            continue
        cols = _cols(con, t)
        if not {"code", "trade_date", "close"} <= cols:
            continue
        vol = '"volume"' if "volume" in cols else "NULL"
        val = '"value"' if "value" in cols else "NULL"
        for d, saved in con.execute("SELECT date, saved_at FROM loads WHERE tbl=?", (tbl,)).fetchall():
            key = f"synced:{tbl}:{d}"
            if meta_get(con, key) == saved:
                continue
            con.execute(
                f'INSERT {mode} INTO bars SELECT code, substr(trade_date, 1, 10), "open", "high", "low", "close", '
                f'{vol}, {val}, ? FROM "{t}" WHERE "_date"=? AND trade_date IS NOT NULL AND "close" IS NOT NULL{tail}',
                (tbl, d))
            meta_set(con, key, saved)
            n += 1
    return n


def add_frame(con: sqlite3.Connection, df: pd.DataFrame, *, src: str = "labels", replace: bool = False) -> int:
    """code・trade_date（か date）・4本値の表を足す。"""
    ensure(con)
    if df is None or df.empty:
        return 0
    dcol = "trade_date" if "trade_date" in df.columns else "date"
    rows = []
    for r in df.itertuples(index=False):
        d = getattr(r, dcol)
        c = getattr(r, "close", None)
        if d is None or pd.isna(d) or c is None or pd.isna(c):
            continue
        rows.append((str(r.code), pd.Timestamp(d).date().isoformat(),
                     *(_f(getattr(r, k, None)) for k in ("open", "high", "low", "close", "volume", "value")), src))
    con.executemany(f"INSERT {'OR REPLACE' if replace else ''} INTO bars VALUES (?,?,?,?,?,?,?,?,?)"
                    f"{'' if replace else _OVER_FILLED}", rows)
    return len(rows)


def _f(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(f) else f


def add_history(con: sqlite3.Connection, code: str, hist: pd.DataFrame) -> int:
    """JSON の日足（history.parse_histdayl の表）を足す。東証の表がある日は上書きしない。"""
    if hist is None or hist.empty:
        return 0
    h = hist[["date", "open", "high", "low", "close", "volume"]]
    val = (h["close"] * h["volume"]).where(lambda v: v > 0)
    obj = pd.DataFrame({"code": code, "date": h["date"].dt.strftime("%Y-%m-%d"), "open": h["open"], "high": h["high"],
                        "low": h["low"], "close": h["close"], "volume": h["volume"], "value": val, "src": "json"})
    obj = obj.astype(object).where(obj.notna(), None)
    con.executemany(f"INSERT INTO bars VALUES (?,?,?,?,?,?,?,?,?){_OVER_FILLED}", obj.itertuples(index=False, name=None))
    return len(obj)


def closes_on(con: sqlite3.Connection, day: str) -> pd.Series:
    """その日の終値（code → 終値）。"""
    return pd.read_sql_query("SELECT code, close FROM bars WHERE date=? AND close > 0", con,
                             params=(day,)).set_index("code")["close"]


def first_full_date(con: sqlite3.Connection, since: str, until: str) -> str | None:
    r = con.execute("SELECT date FROM bars WHERE date >= ? AND date <= ? GROUP BY date HAVING COUNT(*) >= 300 "
                    "ORDER BY date LIMIT 1", (since, until)).fetchone()
    return r[0] if r else None


def day_count(con: sqlite3.Connection, *, min_codes: int = 300, own: bool = False) -> int:
    """全体の日足がそろった日（min_codes 銘柄以上ある日）の数。抜粋の jpxquote だけの日は数えない。
    own=True なら、肥しから補った行（src が tamete で始まる）を除いて数える。"""
    ensure(con)
    where = "WHERE COALESCE(src, '') NOT LIKE 'tamete%'" if own else ""
    r = con.execute(f"SELECT COUNT(*) FROM (SELECT date FROM bars {where} GROUP BY date HAVING COUNT(*) >= ?)",
                    (min_codes,)).fetchone()
    return int(r[0] or 0)


def load(con: sqlite3.Connection, *, until: str, days: int, codes: Iterable[str] | None = None) -> pd.DataFrame:
    """until（相場日）までの直近 days 営業日分（全体の日がそろった日で数える）。"""
    ensure(con)
    dates = [r[0] for r in con.execute(
        "SELECT date FROM bars WHERE date <= ? GROUP BY date HAVING COUNT(*) >= 300 ORDER BY date DESC LIMIT ?",
        (until, days))]
    if not dates:
        return pd.DataFrame(columns=["code", "date", "open", "high", "low", "close", "volume", "value"])
    q = "SELECT code, date, open, high, low, close, volume, value FROM bars WHERE date >= ? AND date <= ?"
    df = pd.read_sql_query(q, con, params=(min(dates), until))
    if codes is not None:
        df = df[df["code"].isin(set(codes))]
    return df


def import_json(con: sqlite3.Connection, raw_dir: Path, trade_date: Any, *, windows: dict[str, int] | None = None,
                ) -> tuple[pd.DataFrame, int]:
    """raw フォルダの JPX株価_<コード>.json を1本ずつ読み、日足を bars に、長期の指標を表で返す。
    戻り値は (指標の表（history.METRIC_COLUMNS）, 足した日足の行数)。
    メモリを抱えないよう、同じ銘柄の版はファイル名だけで新しい方を選び、1本読んだら書いて捨てる。"""
    from stoppred.loaders.jpx_json import _CODE
    from stoppred.strategies.long_term import history as H
    ensure(con)
    td = pd.Timestamp(trade_date) if trade_date is not None else None
    latest: dict[str, tuple[float, str, Path]] = {}
    for p in Path(raw_dir).glob("JPX株価_*.json"):
        m = _CODE.match(p.name)
        if not m or "__judge" in p.name:
            continue
        try:
            k = (p.stat().st_mtime, p.name, p)
        except OSError:
            continue
        if m.group(1) not in latest or k[:2] > latest[m.group(1)][:2]:
            latest[m.group(1)] = k
    # 日足がもう1年分あるなら、JSON からは直近の分だけ足す（書き込みを軽く）
    since = None
    if day_count(con, own=True) >= 245:
        r = con.execute("SELECT MAX(date) FROM bars").fetchone()
        since = pd.Timestamp(r[0]) - pd.Timedelta(days=14) if r and r[0] else None
    rows, added = [], 0
    for _code, (_mt, _n, p) in sorted(latest.items()):
        got = H._read(p)
        if not got:
            continue
        code, rec = got
        h = H.parse_histdayl(rec.get("A_HISTDAYL"))
        if td is not None and not h.empty:
            h = h.loc[h["date"] <= td]
        added += add_history(con, code, h if since is None else h.loc[h["date"] >= since])
        rows.append(H.metrics_from_record(code, rec, trade_date=td, windows=windows, hist=h))
        del rec, h
    met = pd.DataFrame(rows, columns=list(H.METRIC_COLUMNS))
    met["code"] = met["code"].astype(str)
    return met, added
