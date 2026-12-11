"""長期目線パターン用: TDnet の開示一覧を毎日貯める（B）。

抽出ロイド君の tdnet_<公開日YYYYMMDD>.csv は、その日に出た開示が全部載っている。翌日パターンは
その日の分しか見ないが、長期の予想には「この1年で上方修正を何回出したか」「増配・自己株式取得を
出したか」が要る。そこで予想のたびに data/history/long_term/tdnet.csv へ1行1開示で足していく
（同じ日・コード・表題は1行）。XBRL・PDF の URL も残すので、決算数値（XBRL）を後で取りに行く
ときの台帳にもなる。

表題の分類（upward / dividend / buyback）は strategies/long_term.toml の [events] のキーワード。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pandas as pd

from stoppred.core.io_utils import write_csv

LOG_COLUMNS = ("date", "time", "code", "company", "title", "kind", "xbrl_url", "pdf_url")
_NAME = re.compile(r"^tdnet_(20\d{2})(\d{2})(\d{2})\.csv$")
_ALIASES = {
    "time": ("時刻", "開示時刻"),
    "code": ("証券コード", "コード"),
    "company": ("会社名",),
    "title": ("表題", "タイトル"),
    "xbrl_url": ("XBRL_URL",),
    "pdf_url": ("PDF_URL",),
}


def log_path(history_dir: str | Path) -> Path:
    return Path(history_dir) / "long_term" / "tdnet.csv"


def classify(title: str, events: dict[str, list[str]]) -> str:
    """表題 → upward / dividend / buyback / ""。exclude に当たる表題は分類しない。"""
    t = str(title or "")
    if any(k in t for k in events.get("exclude", [])):
        return ""
    for kind in ("upward", "dividend", "buyback"):
        if any(k in t for k in events.get(kind, [])):
            return kind
    return ""


def _read_csv(path: Path) -> pd.DataFrame | None:
    for enc in ("utf-8-sig", "cp932"):
        try:
            return pd.read_csv(path, dtype=str, encoding=enc).fillna("")
        except UnicodeDecodeError:
            continue
        except (OSError, ValueError, pd.errors.ParserError):
            return None
    return None


def read_tdnet_files(paths: list[Path], events: dict[str, list[str]]) -> pd.DataFrame:
    frames = []
    for p in paths:
        m = _NAME.match(p.name)
        if not m:
            continue
        raw = _read_csv(p)
        if raw is None or raw.empty:
            continue
        df = pd.DataFrame({"date": f"{m.group(1)}-{m.group(2)}-{m.group(3)}"}, index=raw.index)
        for col, names in _ALIASES.items():
            hit = next((n for n in names if n in raw.columns), None)
            df[col] = raw[hit].astype(str).str.strip() if hit else ""
        df["code"] = df["code"].str.extract(r"^([0-9A-Z]{4})", expand=False).fillna("")
        df = df.loc[df["code"] != ""]
        df["kind"] = df["title"].map(lambda t: classify(t, events))
        frames.append(df[list(LOG_COLUMNS)])
    if not frames:
        return pd.DataFrame(columns=list(LOG_COLUMNS))
    return pd.concat(frames, ignore_index=True)


def load_log(history_dir: str | Path) -> pd.DataFrame:
    p = log_path(history_dir)
    if not p.exists():
        return pd.DataFrame(columns=list(LOG_COLUMNS))
    df = pd.read_csv(p, dtype=str, encoding="utf-8-sig").fillna("")
    for c in LOG_COLUMNS:
        if c not in df:
            df[c] = ""
    return df[list(LOG_COLUMNS)]


def update_log(history_dir: str | Path, raw_dir: str | Path, events: dict[str, list[str]], *,
               backfill_root: str | Path | None = None) -> tuple[pd.DataFrame, int]:
    """raw_dir の tdnet_*.csv を台帳に足して、(台帳全体, 足した行数) を返す。
    台帳がまだ無ければ backfill_root（data/raw）の下の全日付フォルダの分もまとめて入れる。
    分類は毎回キーワードで付け直す（toml を変えたら過去分にも効く）。"""
    log = load_log(history_dir)
    paths = sorted(Path(raw_dir).glob("tdnet_*.csv")) if Path(raw_dir).is_dir() else []
    if log.empty and backfill_root and Path(backfill_root).is_dir():
        paths = sorted(set(paths) | set(Path(backfill_root).glob("*/tdnet_*.csv")))
    new = read_tdnet_files(paths, events)
    before = len(log)
    allrows = pd.concat([log, new], ignore_index=True) if len(log) else new
    allrows = allrows.drop_duplicates(["date", "code", "title"], keep="last")
    allrows["kind"] = allrows["title"].map(lambda t: classify(t, events))
    allrows = allrows.sort_values(["date", "time", "code", "title"], kind="mergesort").reset_index(drop=True)
    added = len(allrows) - before
    if len(allrows) and (added > 0 or not log_path(history_dir).exists()):
        write_csv(allrows, log_path(history_dir))
    return allrows, max(added, 0)


def event_counts(log: pd.DataFrame, trade_date: Any, lookback_days: int) -> pd.DataFrame:
    """相場日までの lookback_days 日（暦日）の、銘柄ごとの upward・dividend・buyback の件数。
    相場日より後の開示は数えない。"""
    cols = ["code", "n_upward", "n_dividend", "n_buyback", "last_event"]
    if log is None or log.empty:
        return pd.DataFrame(columns=cols)
    td = pd.Timestamp(trade_date)
    d = pd.to_datetime(log["date"], errors="coerce")
    sel = log.loc[(d <= td) & (d > td - pd.Timedelta(days=int(lookback_days))) & (log["kind"] != "")].copy()
    if sel.empty:
        return pd.DataFrame(columns=cols)
    piv = pd.crosstab(sel["code"], sel["kind"])
    out = pd.DataFrame({"code": piv.index.astype(str)})
    for k in ("upward", "dividend", "buyback"):
        out[f"n_{k}"] = piv[k].to_numpy() if k in piv else 0
    sel = sel.sort_values(["date", "time"], kind="mergesort")
    last = sel.drop_duplicates("code", keep="last").set_index("code")
    out["last_event"] = out["code"].map(last["title"]).fillna("")
    return out.reset_index(drop=True)
