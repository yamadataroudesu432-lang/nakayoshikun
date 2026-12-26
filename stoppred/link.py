"""4ツールの共通の受け渡し情報（link/1.0）。統合自動運転の工程ごとに、結果の横へ1つ書く。

  out/autopilot/<日付>/<時間帯>/<工程>.link.json          今の版
  out/autopilot/<日付>/<時間帯>/<工程>.r<版>.link.json    中身が変わる前の版（消さない）

config/autopilot.toml の [link] enabled = true のときだけ書く（既定はしない）。各ツールのファイルは読むだけで、
分からない値は null のままにする。ここで見つけた食い違いは quality_status に残すだけで、運転の進め方は変えない。
項目と型は schemas/link.schema.json。顧客の情報を入れる項目は無い。
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from stoppred.control import JST
from stoppred.core.mask import mask_secrets

if TYPE_CHECKING:
    from stoppred.autopilot import Flight

SCHEMA = "link/1.0"
EX, ER, NK, KO = "SYS-001", "SYS-002", "SYS-003", "SYS-004"      # 抽出ロイド君・erume・仲良し君・肥し
ROUTE: dict[str, tuple[str, str | None]] = {
    "check": (NK, None), "extract": (EX, NK), "collect": (EX, NK), "store_raw": (EX, KO), "predict": (NK, ER),
    "store_predict": (NK, KO), "prepare": (NK, ER), "deliver": (ER, None), "store_delivery": (ER, KO)}
VERSION_KEY = {EX: "抽出ロイド君", ER: "erume", NK: "仲良し君", KO: "肥し"}
# 自動運転の状態 → 共通の状態。running・done と一時停止は status_of で細かく分ける
STATUS = {"pending": "PENDING", "running": "RUNNING", "waiting": "WAITING_DATA", "retry": "RETRYING", "spooled": "PARTIAL_SUCCESS",
          "done": "SUCCESS", "failed": "FAILED", "held": "BLOCKED", "confirm": "UNKNOWN", "off": "CANCELLED"}
TROUBLE = ("FAILED", "BLOCKED", "UNKNOWN", "RETRYING", "PARTIAL_SUCCESS")   # 理由と番号を書く状態
CHECKING = ("check", "collect", "prepare")          # 中身を確かめる工程
FINISHED = ("SUCCESS", "PARTIAL_SUCCESS", "FAILED", "BLOCKED", "CANCELLED")
DENIED = "E12"                                      # 取得元に断られた（やり直さない）


def status_of(f: Flight, name: str, halted: str = "") -> str:
    s = f.step(name)
    state = s["state"]
    if halted and state in ("pending", "waiting", "retry"):
        return "PAUSED"
    if state == "running":
        if name == "deliver" and s.get("mode") == "register":
            return "WAITING_APPROVAL"                # erume の画面での承認待ち（承認のあとの登録中も含む）
        return "VALIDATING" if name in CHECKING else "RUNNING"
    if state == "failed" and s.get("code") == DENIED:
        return "BLOCKED"
    if state == "done" and s.get("partial"):
        return "PARTIAL_SUCCESS"
    return STATUS[state]


def _iso(v: Any) -> str | None:
    """時差の無い時刻は日本時間（取得記録と同じ）とみなす。"""
    try:
        t = datetime.fromtimestamp(v, JST) if isinstance(v, (int, float)) else datetime.fromisoformat(str(v))
    except (OSError, ValueError):
        return None
    return (t if t.tzinfo else t.replace(tzinfo=JST)).isoformat(timespec="seconds")


def _rel(p: Path, *bases: Path | None) -> str:
    """ツールのフォルダからの場所。外にあるときは名前だけ（PC のユーザー名などを書かない）。"""
    for b in bases:
        if b and p.is_relative_to(b):
            return p.relative_to(b).as_posix()
    return p.name


def _file(p: Path, base: Path | None, kind: str, want: str = "", **counts: int | None) -> tuple[dict[str, Any], bool | None]:
    """(1ファイルの項目, 元の記録のハッシュと合うか)。比べるものが無ければ None。"""
    from stoppred.autopilot import _sha
    there = p.is_file()
    sha = _sha(p) if there else None
    row = {"file_name": p.name, "file_path": _rel(p, base), "file_size": p.stat().st_size if there else None,
           "file_hash": sha, "row_count": None, "symbol_count": None, "record_count": None, "data_type": kind, **counts}
    return row, (sha == want if want else None)


def _picks(body: dict[str, Any]) -> list[dict[str, Any]]:
    return [*body.get("stop_high", []), *body.get("stop_low", [])]


def _artifacts(f: Flight, name: str) -> tuple[list[tuple[dict[str, Any], bool | None]], str, str | None]:
    """(ファイル, 元の記録の場所, 取得が終わった時刻)"""
    from stoppred.autopilot import _json
    from stoppred.core.datefmt import default_raw
    if name == "extract":
        good = f.usable_runs()
        if not good:
            return [], "", None
        r = good[-1]
        out = []
        for x in r.get("files", []):
            p = f.ex_out / str(x.get("path", "")).replace("\\", "/")
            rows = x.get("rows")
            out.append(_file(p, f.extractor, str(x.get("kind") or "raw"), str(x.get("sha256") or ""),
                             row_count=rows if isinstance(rows, int) else None))
        return out, _rel(f.ex_out / "manifest" / r["_file"], f.extractor), r["finished_at"]
    if name == "collect":
        raw = default_raw(f.root, f.day)
        rec = raw / ("collect.json" if f.slot == "morning" else "collect_judge.json")
        body = _json(rec) or {}
        return ([_file(raw / x["name"], f.root, "raw", str(x.get("sha256") or "")) for x in body.get("files", []) if x.get("name")],
                _rel(rec, f.root), None)
    if name == "predict":
        p = f.artifact()
        picks = _picks(_json(p) or {})
        codes = len({str(x.get("code")) for x in picks})
        return ([_file(p, f.root, p.stem, f.st["seal"].get("artifact", ""), record_count=len(picks), symbol_count=codes)],
                _rel(p.with_name("status.json"), f.root), None)
    if name in ("prepare", "deliver") and f.st["seal"].get("image_path"):
        img = _file(Path(f.st["seal"]["image_path"]), f.erume, "image", f.st["seal"].get("image", ""))
        return [img], _rel(f.erume_file("" if name == "prepare" else "registered.json"), f.erume), None
    return [], "", None


def build(f: Flight, name: str, halted: str = "") -> dict[str, Any]:
    from stoppred.autopilot import _json
    s, (src, dst) = f.step(name), ROUTE[name]
    status = status_of(f, name, halted)
    files, evidence, acquired = _artifacts(f, name) if status in ("SUCCESS", "PARTIAL_SUCCESS") else ([], "", None)
    bad = [x["file_name"] for x, ok in files if ok is False]
    quality = ("NG" if bad or (status in TROUBLE and s.get("code") == "E03") else "WARN" if status == "PARTIAL_SUCCESS" else
               "OK" if files and all(ok for _, ok in files) else "NOT_CHECKED")
    error = f"元の記録とハッシュが違う: {'・'.join(bad[:5])}（{len(bad)} 件）" if bad else \
        s["why"] if status in TROUBLE else ""
    # 版の表示は "1.0.0 (abc1234)"。ZIP で入れたものはコミットが分からない
    m = re.fullmatch(r"(.*?)(?: ?\(([0-9a-f]{7,40})\))?", f.st.get("versions", {}).get(VERSION_KEY[src], ""))
    version, commit = m.groups() if m else (None, None)
    names = list(ROUTE)
    parent = names[names.index(name) - 1] if name != names[0] else None
    run_id = f.st["run_id"]
    made = (_json(f.artifact()) or {}).get("generated_at") if name == "predict" and files else None
    return {
        "schema_version": SCHEMA, "run_id": run_id, "task_id": f"{run_id}/{name}",
        "parent_task_id": f"{run_id}/{parent}" if parent else None,
        "source_tool": src, "destination_tool": dst,
        "source_version": version if version not in ("", "不明", "見つからない") else None, "source_commit": commit,
        "business_date": (f.day if f.slot == "close" else f.cal.prev_business_day(f.day)).isoformat(),
        "prediction_date": f.day.isoformat(),
        "acquisition_time": _iso(acquired) if acquired else None,
        "generated_at": _iso(made) if made else None,
        "completed_at": _iso(s.get("at")) if status in FINISHED and s["state"] != "spooled" else None,
        "files": [x for x, _ in files],
        "processing_status": status, "quality_status": quality,
        "error_code": "E06" if bad else s.get("code") if status in TROUBLE else None, "error_message": mask_secrets(error) or None,
        "retry_count": max(0, s["attempts"] - 1), "revision": 1, "evidence_id": evidence or None}


def _marks(d: dict[str, Any]) -> list[tuple[Any, Any]]:
    return sorted((x.get("file_path") or "", x.get("file_hash") or "") for x in d.get("files", []))


def path_of(f: Flight, name: str, suffix: str = "") -> Path:
    return f.path.with_suffix("") / f"{name}{suffix}.link.json"


def write(f: Flight, name: str, halted: str = "") -> None:
    """今の様子を書く。出来上がったファイルの中身が前と変わっていれば、前の版を別の名前で残して版を1つ上げる。"""
    from stoppred.autopilot import _json, _write_json
    if not f.cfg.get("link", {}).get("enabled"):
        return
    try:
        if not f.st.get("run_id"):
            f.st["run_id"] = f"{f.day.isoformat()}-{f.slot}-{f.clock():%Y%m%dT%H%M%S}"
            f.save()
        p, new = path_of(f, name), build(f, name, halted)
        old = _json(p)
        if old:
            new["revision"] = old.get("revision", 1)
            if not new["files"] and old.get("files"):    # やり直しの途中。出来上がるまで前の版の中身を残す
                p.replace(path_of(f, name, f".r{new['revision']}"))
            else:
                kept = _json(path_of(f, name, f".r{new['revision']}"))
                before = old if old.get("files") else kept
                if before and _marks(before) == _marks(new):
                    pass
                elif before and new["files"]:
                    if before is old:
                        p.replace(path_of(f, name, f".r{new['revision']}"))
                    new["revision"] += 1
            if new == old:
                return
        _write_json(p, new)
    except Exception as e:  # noqa: BLE001  付け足しの記録の失敗で運転を止めない
        print(f"⚠ 共通の受け渡し情報を書けなかった（{name}）: {type(e).__name__}: {e}", flush=True)


def sync(f: Flight, halted: str = "") -> None:
    """運転の終わりに、記録とそろえる（人が resolve・retry したもの、一時停止になったもの）。"""
    if not f.cfg.get("link", {}).get("enabled"):
        return
    for name in ROUTE:
        if name not in f.st["steps"]:
            continue
        old = _status(path_of(f, name))
        if old != status_of(f, name, halted):
            write(f, name, halted)


def statuses(state_file: Path) -> dict[str, str]:
    """工程ごとの共通の状態（`autopilot status --json` に付ける）。書いていない工程は出さない。"""
    return {n: v for n in ROUTE if (v := _status(state_file.with_suffix("") / f"{n}.link.json"))}


def _status(p: Path) -> str:
    try:
        return json.loads(p.read_text(encoding="utf-8"))["processing_status"]
    except (OSError, ValueError, KeyError):
        return ""
