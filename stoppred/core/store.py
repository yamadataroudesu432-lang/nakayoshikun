"""読み込んだデータを SQLite（data/store/nakayoshi.sqlite）に圧縮してしまっておく。

SQLite は Python に入っている1ファイルのデータベース（サーバー不要・インストール不要）。入れるものは2つ:

  files            入力ファイルそのもの（zlib で圧縮。日付・名前・md5・大きさ）。data/raw を消しても戻せる
  t_<表の名前>     読み取った表（loaders が作った表と、予想に使った特徴量 features）。_date（予想する日）と
                   code（銘柄コード）に索引があるので、日付・銘柄ですぐ引ける

予想（predict）が入力を読み終えたときに書き足す（config/store.toml で切れる）。今あるデータの移し替えは
python -m stoppred store import。中身を見るのは python -m stoppred store stats。
data/raw の日付フォルダが無くなっていても、ここに入っていれば predict などが読む前にフォルダへ戻す。

重くしないため: 同じ md5 のファイルは二度入れない。表は日付ごとに入れ替える（増え続けない）。WAL で書く。
"""
from __future__ import annotations

import hashlib
import math
import sqlite3
import tomllib
import zlib
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable

DEFAULTS: dict[str, Any] = {"enabled": True, "path": "data/store/nakayoshi.sqlite", "raw_files": True,
                            "tables": True, "compress_level": 6}


def load_config(root: str | Path) -> dict[str, Any]:
    cfg = dict(DEFAULTS)
    for name in ("store.toml", "store.local.toml"):
        p = Path(root) / "config" / name
        if p.exists():
            with open(p, "rb") as f:
                cfg.update(tomllib.load(f).get("store", {}))
    return cfg


def db_path(root: str | Path, cfg: dict[str, Any] | None = None) -> Path:
    cfg = cfg or load_config(root)
    p = Path(cfg.get("path") or DEFAULTS["path"])
    return p if p.is_absolute() else Path(root) / p


def connect(root: str | Path, cfg: dict[str, Any] | None = None) -> sqlite3.Connection:
    p = db_path(root, cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p, timeout=30)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.executescript("""
        CREATE TABLE IF NOT EXISTS files (
            date TEXT NOT NULL, name TEXT NOT NULL, md5 TEXT NOT NULL, size INTEGER NOT NULL,
            mtime REAL, stored_size INTEGER NOT NULL, data BLOB NOT NULL, saved_at TEXT NOT NULL,
            PRIMARY KEY (date, name));
        CREATE INDEX IF NOT EXISTS files_md5 ON files(md5);
        CREATE TABLE IF NOT EXISTS loads (
            date TEXT NOT NULL, tbl TEXT NOT NULL, rows INTEGER NOT NULL, source TEXT, saved_at TEXT NOT NULL,
            PRIMARY KEY (date, tbl));
    """)
    return con


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _md5(b: bytes) -> str:
    return hashlib.md5(b).hexdigest()


# ---------------------------------------------------------------------------
# 入力ファイル
# ---------------------------------------------------------------------------
def save_files(root: str | Path, target: date, paths: Iterable[Path], *, cfg: dict[str, Any] | None = None) -> int:
    """入力ファイルを圧縮して入れる。同じ日・同じ名前・同じ md5 なら入れ直さない。入れた本数を返す。"""
    cfg = cfg or load_config(root)
    level = int(cfg.get("compress_level", 6))
    n = 0
    with closing(connect(root, cfg)) as con, con:
        have = {r[0]: r[1] for r in con.execute("SELECT name, md5 FROM files WHERE date=?", (target.isoformat(),))}
        for p in paths:
            try:
                b = p.read_bytes()
                mt = p.stat().st_mtime
            except OSError:
                continue
            m = _md5(b)
            if have.get(p.name) == m:
                continue
            z = zlib.compress(b, level)
            con.execute("INSERT OR REPLACE INTO files VALUES (?,?,?,?,?,?,?,?)",
                        (target.isoformat(), p.name, m, len(b), mt, len(z), z, _now()))
            n += 1
    return n


def stored_dates(root: str | Path) -> list[str]:
    p = db_path(root)
    if not p.exists():
        return []
    with closing(connect(root)) as con:
        return [r[0] for r in con.execute("SELECT DISTINCT date FROM files ORDER BY date")]


def restore_files(root: str | Path, target: date, dst: Path) -> list[Path]:
    """しまってある入力ファイルを dst に戻す（md5 を確かめる）。戻したファイルを返す。"""
    p = db_path(root)
    if not p.exists():
        return []
    out = []
    with closing(connect(root)) as con:
        rows = con.execute("SELECT name, md5, mtime, data FROM files WHERE date=?", (target.isoformat(),)).fetchall()
    if not rows:
        return []
    dst.mkdir(parents=True, exist_ok=True)
    import os
    for name, m, mt, z in rows:
        b = zlib.decompress(z)
        if _md5(b) != m:
            raise ValueError(f"{name}: しまってある中身が壊れている（md5 が合わない）")
        f = dst / name
        tmp = dst / (name + ".part")
        tmp.write_bytes(b)
        os.replace(tmp, f)
        if mt:
            os.utime(f, (mt, mt))
        out.append(f)
    return out


# ---------------------------------------------------------------------------
# 読み取った表
# ---------------------------------------------------------------------------
def _safe(name: str) -> str:
    s = "".join(c if c.isalnum() or c == "_" else "_" for c in name)
    return "t_" + s


def _value(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, float):
        return None if math.isnan(v) else v
    if isinstance(v, (int, str, bytes)):
        return v
    try:
        import pandas as pd
        if v is pd.NaT:
            return None
        if isinstance(v, (list, tuple, set, dict)):
            raise TypeError
        if pd.isna(v):
            return None
    except (ImportError, TypeError, ValueError):
        pass
    if hasattr(v, "isoformat"):                                 # Timestamp・date・datetime
        return v.isoformat()
    if hasattr(v, "item"):                                      # numpy の数
        try:
            return _value(v.item())
        except (ValueError, TypeError):
            pass
    if isinstance(v, (list, tuple, set, dict)):
        import json
        return json.dumps(sorted(v) if isinstance(v, set) else v, ensure_ascii=False, default=str)
    return str(v)


def save_table(con: sqlite3.Connection, name: str, target: date, df, *, source: str = "") -> int:
    """表を t_<name> に入れる（その日の分は入れ替え）。列が増えたら足す。"""
    tbl = _safe(name)
    cols = [str(c) for c in df.columns]
    con.execute(f'CREATE TABLE IF NOT EXISTS "{tbl}" ("_date" TEXT NOT NULL)')
    have = {r[1] for r in con.execute(f'PRAGMA table_info("{tbl}")')}
    for c in cols:
        if c not in have:
            con.execute(f'ALTER TABLE "{tbl}" ADD COLUMN "{c.replace(chr(34), "")}"')
    con.execute(f'CREATE INDEX IF NOT EXISTS "{tbl}_date" ON "{tbl}"("_date")')
    if "code" in cols:
        con.execute(f'CREATE INDEX IF NOT EXISTS "{tbl}_date_code" ON "{tbl}"("_date", "code")')
    con.execute(f'DELETE FROM "{tbl}" WHERE "_date"=?', (target.isoformat(),))
    names = ", ".join(['"_date"'] + [f'"{c.replace(chr(34), "")}"' for c in cols])
    marks = ", ".join(["?"] * (len(cols) + 1))
    d = target.isoformat()
    rows = ((d, *(_value(v) for v in rec)) for rec in df.itertuples(index=False, name=None))
    con.executemany(f'INSERT INTO "{tbl}" ({names}) VALUES ({marks})', rows)
    con.execute("INSERT OR REPLACE INTO loads VALUES (?,?,?,?,?)", (d, name, int(len(df)), source, _now()))
    return int(len(df))


def save_tables(root: str | Path, target: date, tables: dict[str, Any], *,
                cfg: dict[str, Any] | None = None, source: str = "") -> dict[str, int]:
    cfg = cfg or load_config(root)
    out: dict[str, int] = {}
    with closing(connect(root, cfg)) as con, con:
        for name, df in tables.items():
            if df is None or not hasattr(df, "columns"):
                continue
            out[name] = save_table(con, name, target, df, source=source)
    return out


def load_table(root: str | Path, name: str, target: date | None = None, *, code: str | None = None):
    """t_<name> を DataFrame で読む（target の日だけ・code の銘柄だけにも絞れる）。"""
    import pandas as pd
    tbl = _safe(name)
    q, args = f'SELECT * FROM "{tbl}"', []
    conds = []
    if target is not None:
        conds.append('"_date"=?')
        args.append(target.isoformat())
    if code is not None:
        conds.append('"code"=?')
        args.append(code)
    if conds:
        q += " WHERE " + " AND ".join(conds)
    with closing(connect(root)) as con:
        return pd.read_sql_query(q, con, params=args)


# ---------------------------------------------------------------------------
# 予想のあとに呼ぶ・移し替え・中身
# ---------------------------------------------------------------------------
def after_load(root: str | Path, target: date, raw_dir: Path | None, tables: dict[str, Any],
               features=None, *, used_files: Iterable[Path] = ()) -> list[str]:
    """predict が入力を読み終えたあとに呼ぶ。失敗しても予想は止めない（警告の文を返す）。"""
    import os
    try:
        cfg = load_config(root)
    except (OSError, ValueError) as e:                      # 設定の書きまちがいで予想を止めない
        return [f"データベースに入れなかった（config/store.local.toml か store.toml が読めない）: {e}"]
    if not cfg.get("enabled", True) or os.environ.get("NAKAYOSHI_STORE", "1").strip() in ("0", "off", "false", "no"):
        return []
    try:
        if cfg.get("raw_files", True):
            save_files(root, target, list(used_files), cfg=cfg)
        if cfg.get("tables", True):
            t = dict(tables)
            if features is not None:
                t["features"] = features
            save_tables(root, target, t, cfg=cfg, source=str(raw_dir or ""))
    except Exception as e:  # noqa: BLE001
        return [f"データベース（{db_path(root, cfg)}）に入れられなかった: {type(e).__name__}: {e}"]
    return []


def import_all(root: str | Path, *, start: date | None = None, end: date | None = None,
               log=print) -> int:
    """今ある data/raw の日付フォルダを全部入れる（入力ファイルと、読めた日は表も）。入れた日数を返す。"""
    from stoppred.core.calendar import Calendar
    from stoppred.core.datefmt import pick_dir, raw_root_of, scan_date_dirs
    from stoppred.core.ready import input_files
    root = Path(root)
    cfg = load_config(root)
    cal = Calendar.load(root / "config" / "holidays.csv")
    n = 0
    for d, ps in sorted(scan_date_dirs(raw_root_of(root)).items()):
        if (start and d < start) or (end and d > end):
            continue
        raw = pick_dir(ps, d)
        files = [f for f in input_files(raw) if f.suffix.lower() != ".zip" and f.stat().st_size > 0]
        k = save_files(root, d, files, cfg=cfg)
        note = ""
        try:
            if cal.is_business_day(d):
                from stoppred.features import build
                tables: dict[str, Any] = {}
                fs = build(d, raw, root=root, require_ready=False, save_history=False, tables_out=tables)
                save_tables(root, d, {**tables, "features": fs.table}, cfg=cfg, source=str(raw))
                note = f"・表 {len(tables) + 1} 個"
            else:
                note = "・休場日なので表は無し"
        except Exception as e:  # noqa: BLE001
            note = f"・⚠ 表は読めなかった（{type(e).__name__}: {str(e)[:120]}）"
        log(f"{d} {raw.name}: ファイル {len(files)} 本（新しく {k} 本）{note}")
        n += 1
    return n


# ---------------------------------------------------------------------------
# 古い日の整理（いらないデータの削除 → [cleanup] store_keep_days。既定 0 = 消さない）
# ---------------------------------------------------------------------------
def old_dates(root: str | Path, before: date) -> tuple[list[str], int]:
    """before より前の日付と、その日のファイルの圧縮後の大きさの合計（表の分は含まない目安）。
    データベースが無ければ ([], 0)。読むだけ（何も変えない）。"""
    p = db_path(root)
    if not p.exists():
        return [], 0
    b = before.isoformat()
    with closing(sqlite3.connect(p, timeout=30)) as con:
        try:
            days = {r[0] for r in con.execute("SELECT DISTINCT date FROM files WHERE date<?", (b,))}
            days |= {r[0] for r in con.execute("SELECT DISTINCT date FROM loads WHERE date<?", (b,))}
            size = con.execute("SELECT COALESCE(SUM(stored_size),0) FROM files WHERE date<?", (b,)).fetchone()[0]
        except sqlite3.OperationalError:          # 表がまだ無い
            return [], 0
    return sorted(days), int(size or 0)


def prune(root: str | Path, before: date, *, vacuum: bool = True) -> tuple[int, int]:
    """before より前の日の入力ファイルと表の行を消す。(消した日数, 小さくなったバイト数)。
    消したあと VACUUM でファイルを小さくし直す（いらないデータの削除を押したときだけ動くので常駐の重さは無い）。"""
    p = db_path(root)
    if not p.exists():
        return 0, 0
    days, _ = old_dates(root, before)
    if not days:
        return 0, 0
    size0 = p.stat().st_size
    b = before.isoformat()
    with closing(connect(root)) as con:
        with con:
            con.execute("DELETE FROM files WHERE date<?", (b,))
            names = [r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 't\\_%' ESCAPE '\\'")]
            for t in names:
                con.execute(f'DELETE FROM "{t}" WHERE "_date"<?', (b,))
            con.execute("DELETE FROM loads WHERE date<?", (b,))
        if vacuum:
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            con.execute("VACUUM")
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return len(days), max(0, size0 - p.stat().st_size)


def stats(root: str | Path) -> list[str]:
    p = db_path(root)
    if not p.exists():
        return [f"まだありません: {p}"]
    with closing(connect(root)) as con:
        n, raw, z, days = con.execute(
            "SELECT COUNT(*), COALESCE(SUM(size),0), COALESCE(SUM(stored_size),0), COUNT(DISTINCT date) FROM files"
        ).fetchone()
        tbls = con.execute("SELECT tbl, COUNT(DISTINCT date), SUM(rows) FROM loads GROUP BY tbl ORDER BY tbl").fetchall()
    lines = [f"データベース: {p}（{p.stat().st_size / 1e6:,.1f} MB）",
             f"入力ファイル: {n:,} 本・{days} 日分（元 {raw / 1e6:,.1f} MB → 圧縮 {z / 1e6:,.1f} MB）"]
    for t, d, r in tbls:
        lines.append(f"  表 {t}: {d} 日分・{int(r or 0):,} 行")
    return lines
