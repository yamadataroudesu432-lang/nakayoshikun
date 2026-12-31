"""予想タイプを全部流して、予想と答え合わせを SQLite に残す（python -m stoppred types run / judge / stats）。

重くしないために:
  - 別のプロセス・低い優先度で動かす（CLI が優先度を下げる。watch・メイン画面・毎朝の BAT は子のプロセスで呼ぶ）
  - 入力は予想（predict）が SQLite に入れた表（t_features など）を読むだけ。無いとき（データベースを切っている等）だけ1回読む
  - JPX株価 JSON（約4,500本）を読むのは1日1回まで（長期タイプを流すときか、日足が足りないときだけ）。日足は bars に貯める
  - 長期タイプ（L1〜L11）は1日1回。同じ日の2回目からは飛ばす（--force で流し直す）
  - データが足りないタイプは中身を計算せずに「データ不足」と記録する

残すもの（data/store/nakayoshi.sqlite）:
  ptype_runs     その日・タイプごとの結果（ok / no_data / error / off / skipped、件数、メモ）
  ptype_picks    タイプごとの予想（方向・順位・コード・点数・基準値段・決済日・理由・同じ日に重なったタイプ also）
  ptype_results  答え合わせ（決済日の終値・騰落率・予想の向きでの損益 gain・市場の中央値との差 excess・的中 hit）
  bars           日足（bars.py）
書き出し: out/<日付>/types/types.json・picks.csv、out/types/stats.csv・stats.json
"""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from stoppred import ptypes as P
from stoppred.core.io_utils import write_csv
from stoppred.features.supply import ratio_times
from stoppred.ptypes import bars as B

SCHEMA = """
CREATE TABLE IF NOT EXISTS ptype_runs (
    date TEXT NOT NULL, type_id TEXT NOT NULL, status TEXT NOT NULL, n INTEGER NOT NULL DEFAULT 0,
    note TEXT, ran_at TEXT NOT NULL, PRIMARY KEY (date, type_id));
CREATE TABLE IF NOT EXISTS ptype_picks (
    date TEXT NOT NULL, type_id TEXT NOT NULL, direction TEXT NOT NULL, rank INTEGER, code TEXT NOT NULL,
    name TEXT, score REAL, entry_date TEXT, entry_px REAL, target_px REAL, horizon INTEGER, settle_date TEXT,
    why TEXT, also TEXT, created_at TEXT, extra TEXT, PRIMARY KEY (date, type_id, direction, code));
CREATE INDEX IF NOT EXISTS ptype_picks_settle ON ptype_picks(settle_date);
CREATE TABLE IF NOT EXISTS ptype_results (
    date TEXT NOT NULL, type_id TEXT NOT NULL, direction TEXT NOT NULL, code TEXT NOT NULL,
    exit_date TEXT, exit_px REAL, open_px REAL, ret REAL, gain REAL, excess REAL, hit INTEGER,
    mfe REAL, mae REAL, peak_days INTEGER, gap REAL, gap_filled INTEGER, touch INTEGER, close_reach INTEGER,
    no_trade INTEGER, allocation INTEGER, mark TEXT, judged_at TEXT, PRIMARY KEY (date, type_id, direction, code));
"""
STATUS_TEXT = {"ok": "予想した", "no_data": "データ不足", "error": "エラー", "off": "オフ", "skipped": "今日はもう流した"}
DIR_TEXT = {"up": "上昇", "down": "下落", "flat": "横ばい"}
TABLE_KEYS = ("jpx_events", "disclosure", "short_sale", "margin", "limit_hits", "sector_index", "pts_night")
NO_RESULT_AFTER = 5          # 決済日から全体の日足が5日進んでも、その銘柄の値が無ければ「－」で閉じる


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def connect(root: Path) -> sqlite3.Connection:
    from stoppred.core.store import connect as store_connect
    con = store_connect(root)
    con.executescript(SCHEMA)
    B.ensure(con)
    return con


# ---------------------------------------------------------------------------
# 入力（予想が入れた表を読む）
# ---------------------------------------------------------------------------
def _cast_features(df: pd.DataFrame) -> pd.DataFrame:
    from stoppred.contracts import FEATURE_COLUMNS
    df = df.drop(columns=[c for c in ("_date",) if c in df.columns]).copy()
    for c in FEATURE_COLUMNS:
        if c.name not in df.columns:
            df[c.name] = pd.NA
        if c.dtype == "bool":
            df[c.name] = pd.to_numeric(df[c.name], errors="coerce").fillna(0).astype(bool)
        elif c.dtype in ("float", "int"):
            df[c.name] = pd.to_numeric(df[c.name], errors="coerce").astype(float)
        elif c.dtype == "datetime":
            df[c.name] = pd.to_datetime(df[c.name], errors="coerce")
        elif c.dtype == "code":
            df[c.name] = df[c.name].astype(str)
    return df


def _store_table(con: sqlite3.Connection, name: str, t: date) -> pd.DataFrame | None:
    try:
        df = pd.read_sql_query(f'SELECT * FROM "t_{name}" WHERE "_date"=?', con, params=(t.isoformat(),))
    except (pd.errors.DatabaseError, sqlite3.Error):
        return None
    if df.empty:
        return None
    df = df.drop(columns=["_date"])
    if "code" in df:
        df["code"] = df["code"].astype(str)
    return df


def load_inputs(root: Path, t: date, con: sqlite3.Connection, raw_dir: Path | None, notes: list[str]
                ) -> tuple[pd.DataFrame, dict[str, pd.DataFrame], str]:
    """(特徴量, 表, 相場日)。SQLite に予想の表があればそれ、無ければ入力を1回だけ読む。"""
    f = _store_table(con, "features", t)
    if f is not None:
        tables = {k: v for k in TABLE_KEYS if (v := _store_table(con, k, t)) is not None}
        q = _store_table(con, "quote_today", t)
        td = None
        if q is not None and "trade_date" in q:
            td = pd.to_datetime(q["trade_date"], errors="coerce").dropna()
            td = td.max().date().isoformat() if len(td) else None
        if td is None:
            from stoppred.core.calendar import Calendar
            td = Calendar.load(root / "config" / "holidays.csv").prev_business_day(t).isoformat()
        m = tables.get("margin")
        if m is not None and "short_long_ratio" in m:
            # 前の版が貯めた特徴量の取組比率は％のまま。もとの表（いつも％）から倍に直して使う（KI-60）
            f["short_long_ratio"] = f["code"].map(ratio_times(m))
        notes.append("入力は予想がデータベースに入れた表を使った（ファイルは読み直していない）")
        return _cast_features(f), tables, td
    from stoppred.features import build
    tables_all: dict[str, pd.DataFrame] = {}
    fs = build(t, raw_dir, root=root, require_ready=False, allow_missing=True, save_history=False,
               tables_out=tables_all)
    notes.append("データベースに予想の表が無いので、入力を読んだ（1回だけ）")
    try:                                     # 日足の材料にもなるので、その日の4本値だけは bars に入れておく
        B.add_frame(con, tables_all.get("quote_today"), src="quote_today", replace=True)
        B.add_frame(con, tables_all.get("labels"), src="labels")
    except Exception:  # noqa: BLE001
        pass
    tables = {k: tables_all[k] for k in TABLE_KEYS if k in tables_all}
    return fs.table, tables, fs.trade_date


# ---------------------------------------------------------------------------
# タイプに渡す ctx
# ---------------------------------------------------------------------------
class Context:
    def __init__(self, root: Path, t: date, trade_date: str, f: pd.DataFrame, tables: dict[str, pd.DataFrame],
                 run: dict[str, Any], con: sqlite3.Connection, raw: Path, out_day: Path, cal):
        self.root, self.t, self.run, self.con, self.raw, self.out_day, self.cal = root, t, run, con, raw, out_day, cal
        self.trade_date = pd.Timestamp(trade_date)
        f = f.copy()
        base = pd.to_numeric(f["today_base_px"], errors="coerce")
        f["day_ret"] = pd.to_numeric(f["close"], errors="coerce") / base.where(base > 0) - 1
        self.f = f
        self.uni = f[f["in_universe"].astype(bool)]
        self.tables = tables
        self._bars: pd.DataFrame | None = None
        self._bars_days = 0
        self._metrics: pd.DataFrame | None = None
        self.metrics_raw: pd.DataFrame | None = None
        self._notes: list[str] = []

    def note(self, msg: str) -> None:
        self._notes.append(msg)

    def take_notes(self) -> list[str]:
        out, self._notes = self._notes, []
        return out

    def bars(self, days: int) -> pd.DataFrame:
        if self._bars is None or days > self._bars_days:
            self._bars = B.load(self.con, until=self.trade_date.date().isoformat(), days=days)
            self._bars_days = days
        dates = sorted(self._bars["date"].unique())[-days:] if len(self._bars) else []
        return self._bars[self._bars["date"].isin(dates)] if dates else self._bars

    def business_days(self, a: date, b: date) -> int | None:
        try:
            return self.cal.count_business_days(a, b)
        except ValueError:
            return None

    def has_tdnet_log(self) -> bool:
        return (self.root / "data" / "history" / "long_term" / "tdnet.csv").exists()

    def metrics(self) -> pd.DataFrame | None:
        if self._metrics is not None:
            return self._metrics
        m = self.metrics_raw
        if m is None:
            try:
                # 全銘柄の日足・投資指標は週に1回届く（ほかの日は TradingView の4本値だけ）ので、無い日は直近の分を使う
                from stoppred.strategies.long_term.history import LOOKBACK_DAYS
                m = pd.read_sql_query(
                    'SELECT * FROM "t_ptype_metrics" WHERE "_date"=(SELECT MAX("_date") FROM "t_ptype_metrics" '
                    'WHERE "_date"<=? AND "_date">=?)', self.con,
                    params=(self.t.isoformat(), (self.t - timedelta(days=LOOKBACK_DAYS)).isoformat()))
                if len(m) and m["_date"].iloc[0] != self.t.isoformat():
                    self.note(f"PER・PBR・日足の指標は {m['_date'].iloc[0]} の分")
                m = m.drop(columns=["_date"])
            except (pd.errors.DatabaseError, sqlite3.Error):
                m = None
        if m is None or m.empty:
            self._metrics = pd.DataFrame()
            return self._metrics
        m = m.copy()
        m["code"] = m["code"].astype(str)
        keep = self.f[["code", "name", "market", "sector33", "in_universe", "value"]]
        m = m.merge(keep, on="code", how="inner")
        m = m[m["in_universe"].astype(bool)]
        ev = self._tdnet_counts()
        if ev is not None and len(ev):
            m = m.merge(ev, on="code", how="left")
        for k in ("n_upward", "n_dividend", "n_buyback"):
            m[k] = pd.to_numeric(m.get(k), errors="coerce").fillna(0) if k in m else 0.0
        self._metrics = m
        return m

    def _tdnet_counts(self) -> pd.DataFrame | None:
        if not self.has_tdnet_log():
            return None
        try:
            from stoppred.strategies.long_term import tdnet_log
            from stoppred.strategies.registry import load_config
            p = load_config("long_term", self.root).params
            log, _added = tdnet_log.update_log(self.root / "data" / "history", self.raw, p["events"])
            return tdnet_log.event_counts(log, self.trade_date, int(p["score"]["lookback_days"]))
        except Exception as e:  # noqa: BLE001
            self.note(f"TDnet の台帳が読めなかった: {type(e).__name__}: {e}")
            return None

    def margin_history(self, days: int) -> pd.DataFrame | None:
        """日ごとの取組比率（倍）。貯めてある t_margin は JPX のままの％。"""
        try:
            h = pd.read_sql_query(
                'SELECT "_date", code, short_long_ratio FROM "t_margin" WHERE "_date" IN '
                '(SELECT DISTINCT "_date" FROM "t_margin" WHERE "_date" <= ? ORDER BY "_date" DESC LIMIT ?)',
                self.con, params=(self.t.isoformat(), days))
            h["short_long_ratio"] = pd.to_numeric(h["short_long_ratio"], errors="coerce") / 100
            return h
        except (pd.errors.DatabaseError, sqlite3.Error):
            return None


# ---------------------------------------------------------------------------
# 流す
# ---------------------------------------------------------------------------
def _settle_date(cal, t: date, horizon: int) -> str:
    """t から数えて horizon 営業日目（t が1日目）。休場日カレンダーに無い年は土日だけ除いて数える。"""
    if horizon <= 1:
        return t.isoformat()
    try:
        return cal.add_business_days(t, horizon - 1).isoformat()
    except ValueError:
        d, left = t, horizon - 1
        while left:
            d += timedelta(days=1)
            if d.weekday() < 5:
                left -= 1
        return d.isoformat()


def _has_metrics(con: sqlite3.Connection, t: date) -> bool:
    try:
        return bool(con.execute('SELECT 1 FROM "t_ptype_metrics" WHERE "_date"=? LIMIT 1', (t.isoformat(),)).fetchone())
    except sqlite3.Error:
        return False


def _already_ran(con: sqlite3.Connection, t: date, tid: str) -> bool:
    r = con.execute("SELECT status FROM ptype_runs WHERE date=? AND type_id=?", (t.isoformat(), tid)).fetchone()
    return bool(r and r[0] in ("ok", "no_data"))


def _record_run(con, t: date, tid: str, status: str, n: int, note: str) -> None:
    con.execute("INSERT OR REPLACE INTO ptype_runs VALUES (?,?,?,?,?,?)", (t.isoformat(), tid, status, n, note, _now()))


def _save_picks(con, t: date, item: P.Item, picks: pd.DataFrame) -> None:
    con.execute("DELETE FROM ptype_picks WHERE date=? AND type_id=?", (t.isoformat(), item.id))
    con.execute("DELETE FROM ptype_results WHERE date=? AND type_id=?", (t.isoformat(), item.id))
    rows = [(t.isoformat(), item.id, r.direction, int(r.rank), str(r.code), _s(r.name), _fl(r.score),
             r.entry_date, _fl(r.entry_px), _fl(r.target_px), item.horizon, r.settle_date, _s(r.why), "", _now(),
             json.dumps(r.extra, ensure_ascii=False) if isinstance(r.extra, dict) and r.extra else "")
            for r in picks.itertuples(index=False)]
    con.executemany("INSERT OR REPLACE INTO ptype_picks VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)


def _s(v: Any) -> str:
    return "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v)


def _fl(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(f) else f


def _finish(ctx: Context, item: P.Item, out: pd.DataFrame, n: int) -> pd.DataFrame:
    if out is None or out.empty:
        return pd.DataFrame(columns=["direction", "rank", "code", "name", "score", "entry_date", "entry_px",
                                     "target_px", "settle_date", "why", "extra"])
    out = out.dropna(subset=["code"]).copy()
    out["code"] = out["code"].astype(str)
    if "extra" not in out:
        out["extra"] = None
    out = out.sort_values("score", ascending=False, kind="stable").drop_duplicates(["direction", "code"])
    out = out.groupby("direction", sort=False, group_keys=False).head(n)
    out["rank"] = out.groupby("direction").cumcount() + 1
    info = ctx.f[["code", "name", "close"]].rename(columns={"close": "entry_px"})
    out = out.merge(info, on="code", how="left")
    out["entry_date"] = ctx.trade_date.date().isoformat()
    out["settle_date"] = _settle_date(ctx.cal, ctx.t, item.horizon)
    order = {"up": 0, "down": 1, "flat": 2}
    out = out.sort_values(["direction", "rank"], key=lambda s: s.map(order) if s.name == "direction" else s)
    return out[["direction", "rank", "code", "name", "score", "entry_date", "entry_px", "target_px",
                "settle_date", "why", "extra"]]


def _update_also(con, t: date) -> None:
    """同じ日に、同じ銘柄を選んだ別のタイプを also に書く（短期の材料と長期の群れが重なったときが分かる）。"""
    rows = con.execute("SELECT type_id, direction, code FROM ptype_picks WHERE date=?", (t.isoformat(),)).fetchall()
    by_code: dict[str, list[str]] = {}
    for tid, _d, code in rows:
        by_code.setdefault(code, [])
        if tid not in by_code[code]:
            by_code[code].append(tid)
    upd = [("・".join(x for x in by_code[code] if x != tid), t.isoformat(), tid, d, code) for tid, d, code in rows]
    con.executemany("UPDATE ptype_picks SET also=? WHERE date=? AND type_id=? AND direction=? AND code=?", upd)


class RunResult:
    def __init__(self, target: str):
        self.target_date = target
        self.trade_date = ""
        self.rows: list[dict[str, Any]] = []
        self.notes: list[str] = []
        self.settled = 0
        self.written: list[Path] = []
        self.used: dict[str, pd.DataFrame] = {}     # タイプ → 選んだ銘柄の、予想に使った値（T_N_E に書く）
        self.raw_dir: Path | None = None

    def lines(self) -> list[str]:
        out = [f"予想タイプ（{self.target_date}・相場日 {self.trade_date}）"]
        for r in self.rows:
            extra = f"（{r['note']}）" if r.get("note") else ""
            out.append(f"  {r['id']:>3} {r['title']}: {STATUS_TEXT.get(r['status'], r['status'])} {r['n']}件{extra}")
        if self.settled:
            out.append(f"答え合わせ: {self.settled} 件")
        out += [f"・{n}" for n in self.notes]
        return out


def run_types(target_date: date | str, *, root: str | Path, raw_dir: str | Path | None = None,
              only: list[str] | None = None, force: bool = False, write: bool = True,
              out_root: str | Path | None = None) -> RunResult:
    from stoppred.core.calendar import Calendar, to_date
    from stoppred.core.datefmt import default_raw
    root = Path(root)
    t = to_date(target_date)
    cal = Calendar.load(root / "config" / "holidays.csv")
    res = RunResult(t.isoformat())
    cat = P.load_catalog(root)
    on = P.enabled_map(root, cat)
    raw = Path(raw_dir) if raw_dir else default_raw(root, t)
    out_day = Path(out_root or root / "out") / t.isoformat()
    items = [x for x in cat["types"] if (only is None or x.id in only)]
    with closing(connect(root)) as con, con:
        synced = B.sync_from_store(con)
        if synced:
            res.notes.append(f"日足に {synced} 日分の表を写した")
        f, tables, trade_date = load_inputs(root, t, con, raw, res.notes)
        res.trade_date = str(trade_date)
        ctx = Context(root, t, str(trade_date), f, tables, cat["run"], con, raw, out_day, cal)
        counts = {"features": len(f), **{k: len(v) for k, v in tables.items()}}
        sub = _substitute_view(root, raw, out_day)
        probe = P.DataProbe(root, target=t.isoformat(), tables=counts, con=con,
                            content=sub["content"], substituted=sub["tables"])

        want = [x for x in items if on.get(x.id, True)]
        long_due = [x for x in want if x.group == "long" and (force or not _already_ran(con, t, x.id))]
        need_bars = [x for x in want if x.id in ("13", "14", "15", "L11")]
        json_key = f"json_done:{t.isoformat()}"
        have_metrics = _has_metrics(con, t)
        if have_metrics and long_due:
            res.notes.append("長期の指標（PER・PBR・日足の指標）はこの日の分がもうデータベースにあるので、JSON は読み直していない")
        bars_short = B.day_count(con, own=True) < 26
        if ((long_due and not have_metrics) or (need_bars and bars_short)) and (force or not B.meta_get(con, json_key)):
            from stoppred.strategies.long_term.history import is_partial
            if raw.is_dir() and any(raw.glob("JPX株価_*.json")) and not is_partial(raw):
                from stoppred.core.store import save_table
                met, added = B.import_json(con, raw, ctx.trade_date)
                save_table(con, "ptype_metrics", t, met, source=str(raw))
                ctx.metrics_raw = met
                B.meta_set(con, json_key, _now())
                res.notes.append(f"JPX株価 JSON を1回読んだ: 指標 {len(met)} 銘柄・日足 {added:,} 行（新しい分だけ入る）")
            else:
                res.notes.append("JPX株価 JSON が入力フォルダに無いので、日足・長期の指標は貯めたものだけを使う")

        from stoppred.handoff import fill_for_types
        res.notes += fill_for_types(root, con, t)              # 既定はオフ（control.toml [link] handoff）
        from stoppred.ptypes.rules import RULES, NoData
        for item in items:
            row = {"id": item.id, "title": item.title, "group": item.group, "status": "", "n": 0, "note": "",
                   "missing": [], "picks": []}
            res.rows.append(row)
            if not on.get(item.id, True):
                row["status"] = "off"
                continue
            if item.group == "long" and not force and _already_ran(con, t, item.id):
                row["status"] = "skipped"
                row["n"] = con.execute("SELECT COUNT(*) FROM ptype_picks WHERE date=? AND type_id=?",
                                       (t.isoformat(), item.id)).fetchone()[0]
                continue
            state, missing = P.readiness(probe, item)
            row["missing"] = missing
            fn = RULES.get(item.id)
            if state == "missing" or fn is None:
                row["status"] = "no_data"
                row["note"] = "足りない: " + "・".join(missing) if missing else "まだ作っていない"
                _record_run(con, t, item.id, "no_data", 0, row["note"])
                continue
            try:
                out = fn(ctx)
            except NoData as e:
                row["status"], row["note"] = "no_data", str(e)
                _record_run(con, t, item.id, "no_data", 0, str(e))
                continue
            except Exception as e:  # noqa: BLE001  1つのタイプが落ちても残りは流す
                row["status"], row["note"] = "error", f"{type(e).__name__}: {e}"[:300]
                _record_run(con, t, item.id, "error", 0, row["note"])
                continue
            n = int(cat["run"]["n_long"] if item.group == "long" else cat["run"]["n"])
            picks = _finish(ctx, item, out, n)
            notes = ctx.take_notes()
            if state == "partial":
                notes.append("任意のデータが足りない: " + "・".join(missing))
            via = P.used_substitute(P.check_needs(probe, item)) if sub["on"] else []
            if via:
                notes.append("代用したデータで出せた: " + "・".join(via))
                row["substitute"] = via
            row.update(status="ok", n=len(picks), note="・".join(notes))
            _save_picks(con, t, item, picks)
            _record_run(con, t, item.id, "ok", len(picks), row["note"])
            res.used[item.id] = _used_rows(ctx, item, picks)
        _update_also(con, t)
        if sub["on"]:
            _record_type_substitutes(res, cat, probe, out_day, out_root or root / "out", write)
        for row in res.rows:
            row["picks"] = _picks_of(con, t, row["id"])
        res.settled = settle(con, hit_rules(cat), flat_band=float(cat["run"]["flat_band"]))
    res.raw_dir = raw
    if write:
        res.written = write_outputs(root, res, out_day, out_root)
        from stoppred.api import is_trial_out
        if not is_trial_out(root, out_root):        # 出力先を変えた試しの分は T_N_E に置かない
            res.written += _write_tne(root, res)
    return res


# ---------------------------------------------------------------------------
# 代用したデータで、新しく出せた予想タイプ・新しく作れそうなタイプ（2026-12-14。core/autosub.py）
# ---------------------------------------------------------------------------
def _substitute_view(root: Path, raw: Path, out_day: Path) -> dict[str, Any]:
    """{"on": 設定, "content": 名前が入力に当たらないファイルの見出し, "tables": その日に代用で読んだ表}。
    見出しは入力フォルダの .autosub.json にあれば読まない。無いファイルだけ先頭の数行を見る。"""
    from stoppred.core import autosub
    cfg = autosub.settings(root)
    view: dict[str, Any] = {"on": cfg["auto_types"], "content": {}, "tables": set()}
    if not cfg["auto_types"]:
        return view
    from stoppred.loaders import TABLE_OF
    for x in autosub.read_day(out_day).get("inputs") or []:
        key = TABLE_OF.get(str(x.get("logical", "")))
        if key:
            view["tables"].add(key)
    if raw is None or not Path(raw).is_dir():
        return view
    try:
        from stoppred.core.discover import _match, load_sources
        sources, scfg = load_sources(root / "config" / "sources.toml")
        pats = [p for s in sources.values() for p in s.patterns] + list((scfg.get("ignore") or {}).get("patterns", []))
        files = [p for p in Path(raw).iterdir()
                 if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in autosub.SUFFIXES
                 and not any(_match(p.name, x) for x in pats)
                 and not any(s.is_given(p.name) for s in sources.values())]
        view["content"] = autosub.scan(raw, files, max_mb=cfg["max_mb"])
    except Exception:  # noqa: BLE001  調べられなくても、今までどおりファイル名だけで判定する
        view["content"] = autosub.cached(raw)
    return view


def _record_type_substitutes(res: RunResult, cat: dict[str, Any], probe: P.DataProbe, out_day: Path,
                             out_root: Path, write: bool) -> None:
    """代用で出せたタイプと、データがそろって新しく作れそうなタイプ（一覧の「データが増えればできる分析」G1〜）を
    res.notes と out/<日付>/substitutes.json（types）、out/substitute/代用の記録.csv に残す（同じ日の同じ中身は1回だけ）。"""
    from stoppred.core import autosub
    entries = []
    for r in res.rows:
        if r.get("status") == "ok" and r.get("substitute"):
            entries.append({"kind": "予想タイプ（代用で出せた）", "logical": r["id"], "label": r["title"],
                            "how": "・".join(r["substitute"]), "file": "", "rows": r.get("n"), "keep": None,
                            "reason": "要るデータを代用で満たした"})
    for g in cat.get("genres", []):
        state, _missing = P.readiness(probe, g)
        if state == "missing":
            continue
        rows = P.check_needs(probe, g)
        via = P.used_substitute(rows)
        have = "・".join(f"{x[0]}（{x[3]}）" for x in rows if x[1] and not str(x[3]).startswith(P.SUB_MARK))
        entries.append({"kind": "新しい予想タイプの候補", "logical": g.id, "label": g.title,
                        "how": "・".join(filter(None, ["代用: " + "・".join(via) if via else "", have])),
                        "file": "", "rows": None, "keep": None,
                        "reason": "要るデータがそろった（銘柄の選び方はまだ無いので、予想はまだ出さない）"})
    for e in entries:
        if e["kind"].startswith("新しい"):
            res.notes.append(f"新しい予想タイプの候補 {e['logical']} {e['label']}: 要るデータがそろった（{e['how']}）")
        else:
            res.notes.append(f"{e['logical']} {e['label']} は代用したデータで出せた（{e['how']}）")
    if not write:
        return
    before = autosub.read_day(out_day).get("types") or []
    seen = {(x.get("logical"), x.get("how")) for x in before}
    autosub.write_day(out_day, res.target_date, res.trade_date, entries, key="types")
    autosub.append_record(out_root, res.target_date, res.trade_date,
                          [e for e in entries if (e["logical"], e["how"]) not in seen])


def _used_rows(ctx: Context, item: P.Item, picks: pd.DataFrame) -> pd.DataFrame:
    """選んだ銘柄の、予想に使った値（短期は特徴量の行、長期は長期の指標の行。どちらも無ければ空）。"""
    if picks is None or picks.empty:
        return pd.DataFrame()
    codes = set(picks["code"].astype(str))
    src = ctx._metrics if item.group == "long" and ctx._metrics is not None and len(ctx._metrics) else ctx.f
    try:
        return src[src["code"].astype(str).isin(codes)].reset_index(drop=True)
    except (KeyError, AttributeError):
        return pd.DataFrame()


def _write_tne(root: Path, res: RunResult) -> list[Path]:
    """T_N_E/仲良し君out/予想銘柄タイプ<番号>_<名前>/<予想日>/ へ（stoppred/tne.py。T_N_E が無い・設定でオフなら何もしない）。"""
    try:
        from stoppred.tne import save_types
        files = save_types(root, res, res.raw_dir)
    except Exception as e:  # noqa: BLE001  T_N_E に書けなくても予想タイプの結果は変えない
        res.notes.append(f"T_N_E に予想タイプのデータを置けなかった: {type(e).__name__}: {e}")
        return []
    dirs = {f.parent for f in files if f.name == "メモ.txt"}
    if dirs:
        res.notes.append(f"T_N_E の 仲良し君out に {len(dirs)} タイプ分を書いた（{next(iter(dirs)).parent.parent}）")
    return files


def _picks_of(con, t: date, tid: str) -> list[dict[str, Any]]:
    cur = con.execute("SELECT direction, rank, code, name, score, entry_px, target_px, settle_date, why, also "
                      "FROM ptype_picks WHERE date=? AND type_id=? ORDER BY direction DESC, rank", (t.isoformat(), tid))
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


# ---------------------------------------------------------------------------
# 答え合わせ
# ---------------------------------------------------------------------------
def hit_rules(cat: dict[str, Any]) -> dict[str, str]:
    return {x.id: str(x.raw.get("hit", "ret_pos")) for x in cat["types"]}


def _limit_alloc(con: sqlite3.Connection, code: str, day: str) -> int | None:
    """その日にストップ配分だったか（予想が入れた t_limit_hits から。表が無ければ None）。"""
    try:
        r = con.execute('SELECT MAX(allocation) FROM "t_limit_hits" WHERE code=? AND substr("date", 1, 10)=?',
                        (code, day)).fetchone()
    except sqlite3.Error:
        return None
    return None if r is None or r[0] is None else int(bool(r[0]))


def settle(con: sqlite3.Connection, rules: dict[str, str], *, flat_band: float = 0.02) -> int:
    """決済日が来た予想に答えを付ける（日足 bars から。ファイルは読まない）。付けた件数。

    答えのほかに、管理用の集計のための値も残す:
      mfe / mae   … 持っている間の一番有利な動き・一番不利な動き（予想の向きで。高値・安値から）
      peak_days   … 一番有利な値（天井・底）を付けたのが何日目か
      gap / gap_filled … 予想した日の寄付きの窓（予想の向き）と、その日のうちに窓を埋めたか
      touch / close_reach / no_trade / allocation … ストップ値段に触れたか・引けで届いたか・寄らず（張り付き）・配分
    """
    full = [r[0] for r in con.execute("SELECT date FROM bars GROUP BY date HAVING COUNT(*) >= 300 ORDER BY date")]
    if not full:
        return 0
    last = full[-1]
    pend = con.execute(
        "SELECT p.date, p.type_id, p.direction, p.code, p.entry_date, p.entry_px, p.target_px, p.settle_date "
        "FROM ptype_picks p LEFT JOIN ptype_results r ON r.date=p.date AND r.type_id=p.type_id "
        "AND r.direction=p.direction AND r.code=p.code WHERE r.code IS NULL AND p.settle_date <= ?", (last,)).fetchall()
    if not pend:
        return 0
    market: dict[tuple[str, str], float | None] = {}
    rows = []
    for d, tid, direction, code, entry_date, entry_px, target, sdate in pend:
        path = con.execute("SELECT date, open, high, low, close FROM bars WHERE code=? AND date>? AND date<=? "
                           "ORDER BY date", (code, entry_date or d, sdate)).fetchall()
        bar = path[-1] if path and path[-1][0] == sdate else None
        if bar is None or bar[4] is None or not entry_px:
            after = sum(1 for x in full if x > sdate)
            if after >= NO_RESULT_AFTER:
                rows.append((d, tid, direction, code, sdate, *([None] * 15), "－", _now()))
            continue
        close = bar[4]
        first = next((b for b in path if b[0] >= d), None)
        open_px = first[1] if first and first[0] == d else None
        ret = close / entry_px - 1
        sign = -1.0 if direction == "down" else 1.0
        flat = direction == "flat"
        gain = None if flat else sign * ret
        key = (entry_date, sdate)
        if key not in market:
            mm = [b / a - 1 for a, b in con.execute(
                "SELECT a.close, b.close FROM bars a JOIN bars b ON a.code=b.code WHERE a.date=? AND b.date=? "
                "AND a.close > 0 AND b.close > 0", key)]
            market[key] = float(pd.Series(mm).median()) if len(mm) >= 100 else None
        mret = market[key]
        excess = None if mret is None or flat else sign * (ret - mret)
        # 持っている間の動き（予想の向き）
        fav, adv, peak = [], [], None
        for i, (_dd, _o, h, lo, c) in enumerate(path, 1):
            hi_r = (h if h is not None else c) / entry_px - 1
            lo_r = (lo if lo is not None else c) / entry_px - 1
            f, a = (hi_r, lo_r) if direction != "down" else (-lo_r, -hi_r)
            if not fav or f > max(fav):
                peak = i
            fav.append(f)
            adv.append(a)
        mfe = max(fav) if fav and not flat else None
        mae = min(adv) if adv and not flat else None
        gap = gap_filled = None
        if open_px and not flat:
            gap = sign * (open_px / entry_px - 1)
            day = first
            if gap > 0 and day:
                gap_filled = int((day[3] is not None and day[3] <= entry_px) if direction == "up"
                                 else (day[2] is not None and day[2] >= entry_px))
            elif gap is not None:
                gap_filled = 0
        how = rules.get(tid, "ret_pos")
        touch = close_reach = no_trade = alloc = None
        if target and not flat:
            h, lo = bar[2], bar[3]
            if direction == "up":
                touch = int(h is not None and h >= target - 1e-6)
                close_reach = int(close >= target - 1e-6)
            else:
                touch = int(lo is not None and lo <= target + 1e-6)
                close_reach = int(close <= target + 1e-6)
            no_trade = int(bool(close_reach) and h is not None and lo is not None and abs(h - lo) < 1e-6)
            if how == "stop":
                alloc = _limit_alloc(con, code, sdate)
        if how == "stop" and target:
            hit = bool(close_reach)
        elif how == "gap":
            hit = gap is not None and gap > 0
        elif how == "flat" or flat:
            hit = abs(ret) <= flat_band
        else:
            hit = (gain or 0) > 0
        rows.append((d, tid, direction, code, sdate, close, open_px, ret, gain, excess, int(bool(hit)),
                     mfe, mae, peak, gap, gap_filled, touch, close_reach, no_trade, alloc,
                     "○" if hit else "×", _now()))
    con.executemany("INSERT OR REPLACE INTO ptype_results (date, type_id, direction, code, exit_date, exit_px, "
                    "open_px, ret, gain, excess, hit, mfe, mae, peak_days, gap, gap_filled, touch, close_reach, "
                    "no_trade, allocation, mark, judged_at) VALUES (" + ",".join(["?"] * 22) + ")", rows)
    return len(rows)


def judge_types(root: str | Path, *, labels: pd.DataFrame | None = None, write: bool = True) -> RunResult:
    """答え合わせだけ（日足を写して、決済日が来た予想に答えを付ける）。labels は judge が読んだ当日の4本値。"""
    root = Path(root)
    cat = P.load_catalog(root)
    res = RunResult("")
    with closing(connect(root)) as con, con:
        if labels is not None and len(labels):
            B.add_frame(con, labels, src="labels")
        B.sync_from_store(con)
        res.settled = settle(con, hit_rules(cat), flat_band=float(cat["run"]["flat_band"]))
    if write:
        res.written = write_stats(root)
    return res


def record_labels(root: str | Path, labels: pd.DataFrame) -> None:
    """judge から呼ぶ: 読んだ当日の4本値を日足に足し、決済日が来た予想に答えを付ける（失敗しても judge は止めない）。"""
    if os.environ.get("NAKAYOSHI_STORE", "1").strip() in ("0", "off", "false", "no"):
        return
    try:
        root = Path(root)
        from stoppred.core.store import db_path
        if not db_path(root).exists():
            return
        judge_types(root, labels=labels, write=True)
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------------------
# 集計と書き出し
# ---------------------------------------------------------------------------
def stats(root: str | Path) -> pd.DataFrame:
    """タイプ別・方向別の集計（全項目。report.summary）。"""
    from stoppred.ptypes.report import summary
    return summary(root)


def write_stats(root: Path, out_root: str | Path | None = None) -> list[Path]:
    """out/types/stats.csv（管理用の集計の全項目。Excel で開ける）と stats.json。"""
    from stoppred.ptypes.report import SUMMARY_HEADERS, to_japanese
    df = stats(root)
    d = Path(out_root or root / "out") / "types"
    d.mkdir(parents=True, exist_ok=True)
    c = write_csv(to_japanese(df, SUMMARY_HEADERS), d / "stats.csv")
    j = d / "stats.json"
    j.write_text(json.dumps({"generated_at": _now(), "rows": json.loads(df.to_json(orient="records", force_ascii=False))},
                            ensure_ascii=False, indent=1), encoding="utf-8")
    return [c, j]


def write_outputs(root: Path, res: RunResult, out_day: Path, out_root) -> list[Path]:
    d = out_day / "types"
    d.mkdir(parents=True, exist_ok=True)
    j = d / "types.json"
    j.write_text(json.dumps({"target_date": res.target_date, "trade_date": res.trade_date, "generated_at": _now(),
                             "notes": res.notes, "types": res.rows}, ensure_ascii=False, indent=1, default=str),
                 encoding="utf-8")
    recs = []
    for r in res.rows:
        for p in r["picks"]:
            recs.append({"タイプ": r["id"], "予想タイプ": r["title"], "方向": DIR_TEXT.get(p["direction"], p["direction"]),
                         "順位": p["rank"], "コード": p["code"], "銘柄名": p["name"], "点数": p["score"],
                         "基準値段": p["entry_px"], "目標値段": p["target_px"], "決済日": p["settle_date"],
                         "理由": p["why"], "同じ日に選んだ別のタイプ": p["also"]})
    c = d / "picks.csv"
    write_csv(pd.DataFrame(recs, columns=["タイプ", "予想タイプ", "方向", "順位", "コード", "銘柄名", "点数", "基準値段",
                                          "目標値段", "決済日", "理由", "同じ日に選んだ別のタイプ"]), c)
    return [j, c, *write_stats(root, out_root)]
