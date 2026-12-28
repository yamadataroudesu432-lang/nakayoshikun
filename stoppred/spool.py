"""統合自動運転の一時保存。肥しに入れる前に、原本と成果物そのものの写しを取っておく。

  out/autopilot/spool/<対象日>/<時間帯>/<工程>/r<版>/…   写し（元のツールのフォルダと同じ並び。ハードリンクではなく実体）
  out/autopilot/spool/<対象日>/<時間帯>.json             1ファイル1件の記録（どこから・SHA-256・肥しが返した SHA-256・様子）

肥しが止まっている間に元のファイルが消えたり上書きされたりしても、写しから全部の版を後で入れられる。
整理（写しの削除）をするのは、肥しが返した SHA-256 と写しの SHA-256 が同じと確かめたものだけ。確かめられないものは残す。
顧客の情報は対象にしない（写すのは取得データ・予想・配信登録の記録だけ）。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from stoppred.autopilot import Flight

SCHEMA = "nakayoshi-spool/1"
WAIT, TAKEN, MATCHED, TIDIED = "保存待ち", "取り込み済み", "一致を確認", "整理済み"
RESULT = "koyashi-import-result/1"
ERUME_FILES = ("registered.json", "register_attempts.json", "manifest.json", "plan.json")
SKIP = (".part", ".tmp", ".lock")


def base(f: Flight) -> Path:
    d = str(f.cfg["spool"].get("dir") or "")
    if not d:
        return f.root / "out" / "autopilot" / "spool"
    p = Path(d).expanduser()
    return p if p.is_absolute() else f.root / p


def ledger_path(f: Flight) -> Path:
    return base(f) / f.day.isoformat() / f"{f.slot}.json"


def load(f: Flight) -> list[dict[str, Any]]:
    from stoppred.autopilot import _json
    p = ledger_path(f)
    d = _json(p)
    if d is None and p.exists():
        raise ValueError(f"一時保存の記録が読めない: {p}")
    return (d or {}).get("items", [])


def _save(f: Flight, items: list[dict[str, Any]]) -> None:
    from stoppred.autopilot import _write_json
    _write_json(ledger_path(f), {"schema": SCHEMA, "items": items})


def free_gb(p: Path) -> float:
    while not p.exists():
        p = p.parent
    return shutil.disk_usage(p).free / 1e9


def digest(p: Path) -> str:
    with open(p, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _copy(src: Path, dst: Path) -> str:
    """実体を写し、読み直した SHA-256 が元と同じになるまで（3回まで）写し直す。"""
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part")
    for _ in range(3):
        with open(src, "rb") as a, open(part, "wb") as b:
            shutil.copyfileobj(a, b, 1 << 20)
            b.flush()
            os.fsync(b.fileno())
        sha = digest(part)
        if sha == digest(src):
            shutil.copystat(src, part)
            os.replace(part, dst)
            return sha
    part.unlink(missing_ok=True)
    raise OSError(f"写しが元と同じにならない: {src.name}")


def wanted(f: Flight, step: str) -> list[tuple[Path, str]]:
    """その工程で残す (ファイル, 写しの中での場所)。場所は、肥しの import-source が読む並びに合わせる。"""
    from stoppred.autopilot import _json
    from stoppred.core.datefmt import default_raw
    out: dict[str, Path] = {}
    if step == "store_raw":
        rec = _json(default_raw(f.root, f.day) / ("collect.json" if f.slot == "morning" else "collect_judge.json")) or {}
        names = {str(m.get("file")) for m in rec.get("manifests", [])} | {r["_file"] for r in f.usable_runs()[-1:]}
        for name in sorted(names):
            m = f.ex_out / "manifest" / name
            for x in (_json(m) or {}).get("files", []):
                rel = str(x.get("path", "")).replace("\\", "/")
                if rel and not Path(rel).is_absolute() and ":" not in rel and ".." not in Path(rel).parts:
                    out[f"output/{rel}"] = f.ex_out / rel
            out[f"output/manifest/{name}"] = m       # 取得記録は最後（記録があるのにファイルが無い、を作らない）
    elif step == "store_predict":
        day = f.root / "out" / f.day.isoformat()
        for p in sorted(day.rglob("*")):
            out[f"out/{f.day.isoformat()}/{p.relative_to(day).as_posix()}"] = p
    elif f.erume:
        for name in ERUME_FILES:
            out[f"output/{name}"] = f.erume_file(name)
    return [(p, rel) for rel, p in out.items() if p.is_file() and p.suffix not in SKIP]


def snapshot(f: Flight, step: str) -> int:
    """前に写したものから変わったファイルだけを、新しい版として写す。写した数を返す。"""
    items = load(f)
    last = {x["path"]: x for x in items if x["step"] == step}
    rev = max((x["revision"] for x in items if x["step"] == step), default=0) + 1
    folder = f"{f.day.isoformat()}/{f.slot}/{step}/r{rev:02d}"
    n = 0
    for src, rel in wanted(f, step):
        if rel in last and last[rel]["sha256"] == f.sha(src):
            continue
        dst = base(f) / folder / rel
        sha = _copy(src, dst)
        items.append({"step": step, "revision": rev, "path": rel, "copy": f"{folder}/{rel}", "sha256": sha, "size": dst.stat().st_size,
                      "evidence_id": (f.st.get("evidence", {}).get({"store_raw": "extract", "store_predict": "predict"}.get(step, "deliver")) or {}).get("id"),
                      "saved_at": f.clock().isoformat(timespec="seconds"), "koyashi_sha256": None, "koyashi_at": None, "state": WAIT})
        n += 1
    if n:
        _save(f, items)
    return n


def old_versions(f: Flight, step: str) -> list[Path]:
    """元のファイルがもう無い・変わっているため、写しから入れるしかない版のフォルダ（古い順）。"""
    now = {rel: src for src, rel in wanted(f, step)}
    revs = {x["revision"] for x in load(f) if x["step"] == step and x["state"] in (WAIT, TAKEN) and
            (base(f) / x["copy"]).is_file() and (x["path"] not in now or f.sha(now[x["path"]]) != x["sha256"])}
    return [base(f) / f.day.isoformat() / f.slot / step / f"r{r:02d}" for r in sorted(revs)]


def missed(f: Flight, step: str) -> list[str]:
    """肥しに入ったのに、一致を確かめられていないファイル。"""
    return [x["path"] for x in load(f) if x["step"] == step and x["state"] == TAKEN]


def result_of(out: str) -> dict[str, Any] | None:
    """import-source --result-json の1行。前後にほかの表示が混ざっていてもよい。"""
    for line in reversed(out.splitlines()):
        if line.lstrip().startswith("{"):
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if isinstance(d, dict) and d.get("schema") == RESULT:
                return d
    return None


def confirm(f: Flight, step: str, results: list[dict[str, Any]], *, tidy: bool) -> tuple[int, int]:
    """肥しの返事と写しを比べて様子を書き換える。(一致を確かめた数, まだの数)。tidy なら一致したものの写しを消す。"""
    items, at = load(f), f.clock().isoformat(timespec="seconds")
    same = {o["sha256"] for r in results if not r.get("dry_run") for o in r.get("originals") or [] if o.get("match") and o.get("sha256")}
    mine = [x for x in items if x["step"] == step]
    for x in mine:
        if x["state"] in (WAIT, TAKEN):
            hit = x["sha256"] in same
            x.update(state=MATCHED if hit else TAKEN, koyashi_at=at, koyashi_sha256=x["sha256"] if hit else None)
    _save(f, items)                                  # 消す前に、確かめたことを残す
    if tidy:
        for x in mine:
            p = base(f) / x["copy"]
            if x["state"] == MATCHED and (not p.exists() or digest(p) == x["koyashi_sha256"]):
                p.unlink(missing_ok=True)
                x["state"] = TIDIED
        for d in sorted((base(f) / f.day.isoformat() / f.slot / step).glob("**/"), key=lambda p: -len(p.parts)):
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
        _save(f, items)
    done = sum(x["state"] in (MATCHED, TIDIED) for x in mine)
    return done, len(mine) - done
