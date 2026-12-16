"""予想タイプの一覧（config/predict_types.toml）と、そのオン／オフ・データの有無の判定。

ここは画面（メイン画面の「予想タイプの一覧…」）からも読むので、pandas を読まない（tomllib・sqlite3・fnmatch だけ）。
予想を流すのは runner.py（python -m stoppred types run）、銘柄の選び方は rules.py。

  load_catalog(root)        → 一覧（短期 1〜16・長期 L1〜L11・ジャンル G1〜G11）
  enabled_map(root)         → {タイプの id: オンか}（config/predict_types.local.toml。既定は全部オン）
  save_enabled(root, m)     → オン／オフを残す
  check_needs(root, item)   → 要るデータがあるか（[(ラベル, あるか, 任意か, 説明)]）
  used_substitute(rows)     → そのうち代用（中身を調べて見つけたファイル・代用で読んだ表）で満たしたもの
"""
from __future__ import annotations

import fnmatch
import os
import sqlite3
import tomllib
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CATALOG = "predict_types.toml"
LOCAL = "predict_types.local.toml"
GROUP_TEXT = {"short": "短期", "long": "長期", "genre": "データが増えればできる分析"}


@dataclass
class Item:
    id: str
    group: str                      # short / long / genre
    title: str
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def horizon(self) -> int:
        return int(self.raw.get("horizon") or 1)

    @property
    def needs(self) -> list[dict[str, Any]]:
        return list(self.raw.get("needs") or [])

    def get(self, key: str, default: str = "") -> str:
        v = self.raw.get(key, default)
        return default if v is None else str(v)


def _toml(path: Path) -> dict[str, Any]:
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def load_catalog(root: str | Path) -> dict[str, Any]:
    """{"run": {...}, "types": [Item], "genres": [Item]}。ファイルが無ければ空の一覧。"""
    raw = _toml(Path(root) / "config" / CATALOG)
    types = [Item(str(t["id"]), str(t.get("group", "short")), str(t.get("title", "")), t)
             for t in raw.get("types", []) if "id" in t]
    genres = [Item(str(g["id"]), "genre", str(g.get("title", "")), g) for g in raw.get("genres", []) if "id" in g]
    run = {"n": 10, "n_long": 20, "flat_band": 0.02, "min_value_yen": 50_000_000, **(raw.get("run") or {})}
    return {"run": run, "types": types, "genres": genres}


def enabled_map(root: str | Path, catalog: dict[str, Any] | None = None) -> dict[str, bool]:
    cat = catalog or load_catalog(root)
    local = (_toml(Path(root) / "config" / LOCAL).get("enabled") or {})
    return {t.id: bool(local.get(t.id, t.raw.get("enabled", True))) for t in cat["types"]}


def save_enabled(root: str | Path, enabled: dict[str, bool]) -> Path:
    """config/predict_types.local.toml の [enabled] に書く（git に入らない）。"""
    p = Path(root) / "config" / LOCAL
    lines = ["# 予想タイプのオン／オフ（メイン画面の「予想タイプの一覧…」で変えたもの）。消すと全部オンに戻る。",
             "[enabled]"]
    for k, v in enabled.items():
        lines.append(f'"{k}" = {"true" if v else "false"}')
    tmp = p.with_suffix(".toml.tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, p)
    return p


# ---------------------------------------------------------------------------
# データの有無（軽く: フォルダの一覧と SQLite の件数だけ。ファイルの中身は読まない）
# ---------------------------------------------------------------------------
class DataProbe:
    """入力フォルダのファイル名・SQLite の表の件数を1回だけ集めて、needs を判定する。"""

    def __init__(self, root: str | Path, *, target: str | None = None, recent_dirs: int = 3,
                 tables: dict[str, int] | None = None, con: sqlite3.Connection | None = None,
                 content: dict[str, dict[str, list[list[str]]]] | None = None,
                 substituted: set[str] | None = None):
        self.root = Path(root)
        # 代用（core/autosub.py）: content は名前が入力に当たらないファイルの見出し・シート名（.autosub.json）、
        # substituted はその日に代用で読んだ表の名前（t_<表>）。どちらも無ければ今までどおりファイル名だけで判定する
        self.content = content or {}
        self.substituted = set(substituted or ())
        self._shared = con                           # runner の接続（書きかけの分も見える）。閉じない
        self.target = target
        self._names: list[str] | None = None
        self._days: dict[str, int] = {}
        self._tables = tables                       # runner が渡す、その日に読んだ表の行数
        self.recent_dirs = recent_dirs

    # -- ファイル名 ---------------------------------------------------------------
    def names(self) -> list[str]:
        if self._names is not None:
            return self._names
        names: set[str] = set()
        try:
            from stoppred.core.datefmt import raw_root_of, scan_date_dirs
            dirs = scan_date_dirs(raw_root_of(self.root))
            for d in sorted(dirs)[-self.recent_dirs:]:
                for p in dirs[d]:
                    try:
                        names.update(x.name for x in Path(p).iterdir())
                    except OSError:
                        pass
        except Exception:  # noqa: BLE001
            pass
        con = self._con()
        if con is not None:
            with closing(con):
                try:
                    rows = con.execute("SELECT DISTINCT name FROM files WHERE date >= "
                                       "(SELECT date(MAX(date), '-14 days') FROM files)").fetchall()
                    names.update(r[0] for r in rows)
                except sqlite3.Error:
                    pass
        self._names = sorted(names)
        return self._names

    def _con(self):
        if self._shared is not None:
            return _NoClose(self._shared)
        try:
            from stoppred.core.store import db_path
            p = db_path(self.root)
        except Exception:  # noqa: BLE001
            return None
        if not p.exists():
            return None
        try:
            return sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True, timeout=10)
        except sqlite3.Error:
            return None

    # -- 貯めた日数 ---------------------------------------------------------------
    def days(self, source: str) -> int:
        if source in self._days:
            return self._days[source]
        n = 0
        if source == "tdnet":
            p = self.root / "data" / "history" / "long_term" / "tdnet.csv"
            try:
                seen: set[str] = set()
                with open(p, encoding="utf-8-sig") as f:
                    next(f, None)
                    for line in f:
                        seen.add(line.split(",", 1)[0])
                n = len(seen)
            except OSError:
                n = 0
        else:
            q = {"bars": "SELECT COUNT(DISTINCT date) FROM bars",
                 "metrics": 'SELECT COUNT(DISTINCT "_date") FROM "t_ptype_metrics"',
                 "margin": 'SELECT COUNT(DISTINCT "_date") FROM "t_margin"'}.get(source)
            con = self._con() if q else None
            if con is not None:
                with closing(con):
                    try:
                        n = int(con.execute(q).fetchone()[0] or 0)
                    except sqlite3.Error:
                        n = 0
        self._days[source] = n
        return n

    def table_rows(self, table: str) -> int:
        if self._tables is not None:
            return int(self._tables.get(table, 0))
        con = self._con()
        if con is None:
            return 0
        with closing(con):
            try:
                if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                                   (f"t_{table}",)).fetchone():
                    return -1                        # 表をしまっていない（store の tables = false 等）→ 予想のときに判定
                if self.target:
                    r = con.execute(f'SELECT COUNT(*) FROM "t_{table}" WHERE "_date"=?', (self.target,)).fetchone()
                else:
                    r = con.execute(f'SELECT COUNT(*) FROM "t_{table}" WHERE "_date"='
                                    f'(SELECT MAX("_date") FROM "t_{table}")').fetchone()
                return int(r[0] or 0)
            except sqlite3.Error:
                return 0

    # -- 判定 --------------------------------------------------------------------
    def check(self, need: dict[str, Any]) -> tuple[bool, str]:
        kind = need.get("kind", "file")
        if kind == "file":
            pats = [str(x).lower() for x in need.get("patterns") or []]
            # not: 名前は似ているが中身が別の表（取得一覧 2026-12-16 版。Japannext の「歩み値」は売買停止の記録など）
            nots = [str(x).lower() for x in need.get("not") or []]
            nots = [p if "*" in p else f"*{p}*" for p in nots]
            for name in self.names():
                low = name.lower()
                if nots and any(fnmatch.fnmatch(low, p) for p in nots):
                    continue
                for pat in pats:
                    if fnmatch.fnmatch(low, pat if "*" in pat else f"*{pat}*"):
                        return True, name
            if self.content:
                from stoppred.core.autosub import content_hit
                for name, sheets in sorted(self.content.items()):
                    if nots and any(fnmatch.fnmatch(name.lower(), p) for p in nots):
                        continue
                    hit = content_hit(sheets, list(need.get("patterns") or []))
                    if hit and nots and any(fnmatch.fnmatch(hit.lower(), p) for p in nots):
                        hit = None
                    if hit:
                        return True, f"{SUB_MARK}{name} の中身（見出し・シート名「{hit}」）"
            return False, "入力フォルダ・データベースに見当たらない"
        if kind == "days":
            have, want = self.days(str(need.get("source"))), int(need.get("min", 1))
            return have >= want, f"{have}日分 / 要る {want}日分"
        if kind == "table":
            n = self.table_rows(str(need.get("table")))
            if n < 0:
                return True, "予想のときに判定（データベースに表をしまっていない）"
            if n > 0 and str(need.get("table")) in self.substituted:
                return True, f"{SUB_MARK}代用したデータで読んだ表・{n}行"
            return n > 0, f"{n}行" if n else "まだ読んだことがない（予想を流すと入る）"
        return False, f"知らない判定 {kind}"


SUB_MARK = "代用: "     # 判定の説明の先頭にこれが付いたものは、代用したデータで満たした（runner が記録に残す）


def used_substitute(rows: list[tuple[str, bool, bool, str]]) -> list[str]:
    """check_needs の結果のうち、代用で満たした項目（ラベル: 説明）。"""
    return [f"{r[0]}（{r[3][len(SUB_MARK):]}）" for r in rows if r[1] and str(r[3]).startswith(SUB_MARK)]


class _NoClose:
    """closing() に渡しても閉じない接続の包み。"""

    def __init__(self, con: sqlite3.Connection):
        self._c = con

    def execute(self, *a, **k):
        return self._c.execute(*a, **k)

    def close(self) -> None:
        pass


def check_needs(probe: DataProbe, item: Item) -> list[tuple[str, bool, bool, str]]:
    """[(ラベル, あるか, 任意か, 説明)]。"""
    out = []
    for n in item.needs:
        ok, note = probe.check(n)
        out.append((str(n.get("label", "")), ok, bool(n.get("optional")), note))
    return out


def readiness(probe: DataProbe, item: Item) -> tuple[str, list[str]]:
    """("ok" / "partial" / "missing", 足りないものの名前)。必須が欠けたら missing、任意だけ欠けたら partial。"""
    rows = check_needs(probe, item)
    miss_req = [r[0] for r in rows if not r[1] and not r[2]]
    miss_opt = [r[0] for r in rows if not r[1] and r[2]]
    if miss_req:
        return "missing", miss_req + miss_opt
    return ("partial" if miss_opt else "ok"), miss_opt
