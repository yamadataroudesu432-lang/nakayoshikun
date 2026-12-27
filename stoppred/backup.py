"""記録と設定の自動の控え（N-06）。1日1回、10世代。

  python -m stoppred backup            今すぐ控えを取る
  python -m stoppred backup --daily    今日の控えがまだ無いときだけ取る（毎日の答え合わせの BAT の最後に流れる）
  python -m stoppred backup --list     控えの一覧
  python -m stoppred backup --verify   いちばん新しい控えを一時フォルダへ戻し、件数と SHA-256 が合うかを確かめる
  python -m stoppred backup --restore-to <空のフォルダ> [--name <控えの名前>]   別のフォルダへ戻す（今のデータには触らない）

控えるもの: config/*.local.toml・data/history/・data/store/ の SQLite。入力の原本（data/raw）と out/ は入らない。
場所: backups/<YYYYMMDD-HHMMSS>/（config/control.toml [backup] folder で変えられる）。中身の一覧と件数は manifest.json。

守ること
  - SQLite は、動いている間も安全に写せる方法（backup API）で写し、写しを検査してから数える。
  - 書いている間は <名前>.part。全部そろって検査に通ってから名前を付ける。途中で失敗したら前の控えはそのまま残る。
  - いちばん件数の多い控えは、世代を超えても消さない（空になったデータの控えで、良い控えを押し出さない）。
    前の控えより大きく減っているとき（件数が半分未満）は知らせる。
  - 消すのは、この決まりの名前で manifest.json のある、世代を超えた古い控えだけ。
  - 空きが足りないときは取らずに知らせる。
控えには配信先の URL などの設定が入る。人に渡さない・公開の場所に置かない（Git には入らない）。
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
import tempfile
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

SCHEMA = "nakayoshi-backup/1"
MANIFEST = "manifest.json"
_NAME = re.compile(r"\d{8}-\d{6}")
_SQLITE = b"SQLite format 3\x00"
_WAL = ("-wal", "-shm", "-journal")
SPARE = 2 * 1024 ** 3                   # 控えのあとに残しておく空き


class BackupError(Exception):
    """控えを取れない・戻せない理由（画面とログに出す文）。"""


@dataclass
class Result:
    path: Path | None = None
    lines: list[str] = field(default_factory=list)


def config(root: str | Path) -> dict[str, Any]:
    from stoppred.control import load_control
    from stoppred.tne import _flag
    c = load_control(root).get("backup") or {}
    try:
        keep = max(1, int(c.get("keep", 10)))
    except (TypeError, ValueError):
        keep = 10
    return {"enabled": _flag(c.get("enabled", True)), "keep": keep, "folder": str(c.get("folder") or "").strip().strip('"')}


def folder(root: str | Path, cfg: dict[str, Any] | None = None) -> Path:
    v = (cfg or config(root))["folder"]
    p = Path(v).expanduser() if v else Path("backups")
    return p if p.is_absolute() else Path(root) / p


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _is_sqlite(p: Path) -> bool:
    with open(p, "rb") as f:
        return f.read(16) == _SQLITE


def sources(root: Path) -> list[tuple[Path, str]]:
    """(元のファイル, 控えの中の名前)。"""
    from stoppred.core.store import db_path
    out = [(p, f"config/{p.name}") for p in sorted((root / "config").glob("*.local.toml"))]
    for sub in ("data/history", "data/store"):
        base = root / sub
        for p in sorted(base.rglob("*")) if base.is_dir() else []:
            if p.is_file() and not p.name.endswith((*_WAL, ".tmp", ".part")) and p.name != ".gitkeep":
                out.append((p, p.relative_to(root).as_posix()))
    db = db_path(root)
    if db.is_file() and all(p.resolve() != db.resolve() for p, _ in out):
        out.append((db, f"data/store/{db.name}"))            # 設定で別の場所にしているとき
    return out


def _tables(con: sqlite3.Connection) -> dict[str, int]:
    names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    return {n: con.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0] for n in names}


def _check_db(p: Path) -> dict[str, int]:
    with closing(sqlite3.connect(p)) as con:
        r = con.execute("PRAGMA quick_check").fetchone()[0]
        if r != "ok":
            raise BackupError(f"{p.name}: SQLite の検査に通らない（{r}）")
        return _tables(con)


def _copy_db(src: Path, dst: Path) -> None:
    with closing(sqlite3.connect(src, timeout=30)) as a, closing(sqlite3.connect(dst)) as b:
        a.backup(b)
        b.execute("PRAGMA journal_mode=DELETE")               # 控えは1つのファイルだけにする


def _entry(p: Path, name: str) -> dict[str, Any]:
    e: dict[str, Any] = {"name": name, "size": p.stat().st_size, "sha256": _sha(p)}
    if _is_sqlite(p):
        e["tables"] = _check_db(p)
    elif p.suffix.lower() == ".csv":
        with open(p, "rb") as f:
            e["lines"] = sum(1 for _ in f)
    return e


def _count(e: dict[str, Any]) -> int:
    return sum(e["tables"].values()) if "tables" in e else int(e.get("lines") or 0)


def read_manifest(p: Path) -> dict[str, Any] | None:
    try:
        m = json.loads((p / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return m if isinstance(m, dict) and m.get("schema") == SCHEMA and isinstance(m.get("files"), list) else None


def generations(base: Path) -> list[Path]:
    """そろっている控え（古い順）。"""
    if not base.is_dir():
        return []
    return [p for p in sorted(base.iterdir()) if p.is_dir() and _NAME.fullmatch(p.name) and read_manifest(p)]


def _shrunk(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    """前の控えより大きく減ったもの（無くなった・件数が半分未満）。設定ファイルは見ない。"""
    now = {e["name"]: e for e in new["files"]}
    out = []
    for e in old["files"]:
        if e["name"].startswith("config/"):
            continue
        a, b = _count(e), _count(now.get(e["name"], {}))
        if e["name"] not in now or (a >= 10 and b * 2 < a):
            out.append(f"{e['name']}（{a:,} → {b:,} 件）")
    return out


def run_backup(root: str | Path, *, daily: bool = False, now: datetime | None = None) -> Result:
    from stoppred.core.datefmt import JST
    root = Path(root)
    cfg = config(root)
    now = now or datetime.now(JST)
    res = Result()
    if daily and not cfg["enabled"]:
        res.lines.append("・自動の控えは切ってある（control.toml [backup] enabled）")
        return res
    base = folder(root, cfg)
    olds = generations(base)
    if daily and olds and olds[-1].name[:8] == f"{now:%Y%m%d}":
        res.lines.append(f"・今日の控えはもうある: {olds[-1].name}")
        return res
    src = sources(root)
    if not src:
        res.lines.append("・控えるもの（設定・記録・データベース）がまだ無い")
        return res
    from stoppred.watch import SingleInstance
    base.mkdir(parents=True, exist_ok=True)
    one = SingleInstance(root / "logs" / "run" / "backup.lock")
    if not one.acquire():
        raise BackupError("ほかで控えを取っている")
    part = base / f"{now:%Y%m%d-%H%M%S}.part"
    try:
        for p in base.glob("*.part"):                        # 前に途中で落ちた書きかけ
            if p.is_dir() and _NAME.fullmatch(p.stem):
                shutil.rmtree(p, ignore_errors=True)
        need = sum(p.stat().st_size for p, _ in src)
        free = shutil.disk_usage(base).free
        if free < need + SPARE:
            raise BackupError(f"空きが足りない（要る大きさ {need / 1e9:.1f} GB＋残す分 {SPARE / 1e9:.1f} GB、空き {free / 1e9:.1f} GB）")
        files = []
        for p, name in src:
            dst = part / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            if _is_sqlite(p):
                _copy_db(p, dst)
            else:
                shutil.copy2(p, dst)
            files.append(_entry(dst, name))
        m = {"schema": SCHEMA, "created_at": now.isoformat(timespec="seconds"), "files": files}
        (part / MANIFEST).write_text(json.dumps(m, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        done = base / part.stem
        part.replace(done)
    except (OSError, sqlite3.Error) as e:
        raise BackupError(f"控えを取れなかった（{type(e).__name__}: {e}）") from e
    finally:
        shutil.rmtree(part, ignore_errors=True)
        if one.fh is not None:
            one.fh.close()
    res.path = done
    res.lines.append(f"✓ 控えを取った: {done}（{len(files)} 本・{sum(e['size'] for e in files) / 1e6:,.1f} MB）")
    less = _shrunk(read_manifest(olds[-1]) or {"files": []}, m) if olds else []
    if less:
        res.lines.append(f"⚠ 前の控えより大きく減っているので、確かめる（いちばん件数の多い控えは残す）: {'・'.join(less)}")
    gens = generations(base)
    best = max(gens, key=lambda p: (sum(_count(e) for e in (read_manifest(p) or {"files": []})["files"]), p.name))
    for p in gens[:-cfg["keep"]]:
        if p == best:
            continue
        try:
            shutil.rmtree(p)
            res.lines.append(f"・古い控えを消した: {p.name}")
        except OSError as e:
            res.lines.append(f"⚠ 古い控えを消せない: {p.name}（{type(e).__name__}）")
    return res


def restore_to(src: Path, dest: Path) -> list[str]:
    """控えを dest（無いか空のフォルダ）へ戻し、大きさ・SHA-256・件数が控えたときと同じかを確かめる。"""
    m = read_manifest(src)
    if m is None:
        raise BackupError(f"控えの一覧（{MANIFEST}）が読めない: {src}")
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise BackupError(f"戻す先は空のフォルダにする: {dest}")
    total = 0
    for e in m["files"]:
        name = Path(e["name"])
        if name.is_absolute() or ".." in name.parts:
            raise BackupError(f"控えの中の名前がおかしい: {e['name']}")
        a, b = src / name, dest / name
        try:
            b.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(a, b)
            got = _entry(b, e["name"])
        except (OSError, sqlite3.Error) as x:
            raise BackupError(f"{e['name']} を戻せない（{type(x).__name__}: {x}）") from x
        if got != e:
            raise BackupError(f"{e['name']}: 控えたときと中身か件数が違う")
        total += _count(e)
    return [f"✓ {src.name}: {len(m['files'])} 本を戻し、大きさ・SHA-256・件数（合わせて {total:,} 件）が一致"]


def verify(src: Path) -> list[str]:
    with tempfile.TemporaryDirectory(prefix="nakayoshi_restore_") as t:
        return restore_to(src, Path(t))
