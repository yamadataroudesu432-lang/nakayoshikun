"""4ツールの受け渡しの記録（共通連携仕様 tool-link/1）。書くのは統合自動運転だけ。各ツールのファイルは読むだけで変えない。

  T_N_E/連携/<対象日>/<run_id>/<STEP番号>_<工程>.json        受け渡しの記録（28項目と補強の欄。schemas/tool-link-1.schema.json）
  T_N_E/連携/<対象日>/<run_id>/<STEP番号>_<工程>.r<版>.json  中身が変わる前の版（消さない）
  T_N_E/連携/<対象日>/<run_id>/run.json                      運転全体（工程の様子・再開の目印・二重を防ぐ鍵・状態の移り変わり）
  T_N_E/連携/運転の札.json                                   各ツールの予約を見送らせる札（[ticket] enabled = true のときだけ）

T_N_E が無いときは out/autopilot/link/ に同じ形で置く（札は置かない。ほかのツールが見ないため）。
分からない値は null のままにし、推測で埋めない。顧客の情報を入れる欄は無い。
記録が書けなくても終わった工程の成果物は残す。ただし、配信へは進まない（autopilot の「7つの証拠」）。
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator

from stoppred.control import JST
from stoppred.core.mask import mask_secrets

if TYPE_CHECKING:
    from stoppred.autopilot import Flight

SCHEMA = "tool-link/1"
SCHEMA_FILE = Path(__file__).resolve().parents[1] / "schemas" / "tool-link-1.schema.json"
DIR, TICKET = "連携", "運転の札.json"
EX, ER, NK, KO = "extractor", "erume", "nakayoshi", "koyashi"
VERSION_KEY = {EX: "抽出ロイド君", ER: "erume", NK: "仲良し君", KO: "肥し"}
SESSION = {"morning": "morning", "close": "night"}
# 工程 → (STEP番号, 作った側, 受け取る側, 元になった工程)。check は受け渡しではないので run.json にだけ残す
ROUTE: dict[str, tuple[str, str, str, str | None]] = {
    "extract": ("04", EX, NK, None), "collect": ("08", EX, NK, "extract"), "store_raw": ("07", EX, KO, "extract"),
    "predict": ("10", NK, ER, "collect"), "store_predict": ("12", NK, KO, "predict"), "prepare": ("13", NK, ER, "predict"),
    "deliver": ("16", ER, KO, "prepare"), "store_delivery": ("18", ER, KO, "deliver")}
CHECK_NO = "01"

# 自動運転の状態 → 共通の状態。running・done・failed と一時停止は status_of で細かく分ける
STATUS = {"pending": "PENDING", "running": "RUNNING", "waiting": "WAITING_DATA", "retry": "RETRYING", "spooled": "RETRYING",
          "done": "SUCCESS", "failed": "FAILED", "held": "BLOCKED", "confirm": "UNKNOWN", "off": "CANCELLED"}
STATUSES = ("PENDING", "QUEUED", "WAITING_DATA", "RUNNING", "VALIDATING", "WAITING_APPROVAL", "RETRYING", "PAUSED",
            "SUCCESS", "PARTIAL_SUCCESS", "FAILED", "BLOCKED", "UNKNOWN", "CANCELLED")
TROUBLE = ("FAILED", "BLOCKED", "UNKNOWN", "RETRYING", "PARTIAL_SUCCESS")   # 理由と番号を書く状態
CHECKING = ("collect", "prepare")                   # 中身を確かめる工程
DENIED = "E202"                                     # 取得元に断られた（やり直さない）

# 移れる先（設計の表のとおり）。人の指示が要るものは MANUAL
MOVES = {
    "PENDING": {"QUEUED", "CANCELLED", "PAUSED"},
    "QUEUED": {"RUNNING", "WAITING_DATA", "WAITING_APPROVAL", "BLOCKED", "PAUSED", "CANCELLED"},
    "WAITING_DATA": {"QUEUED", "BLOCKED", "PAUSED", "CANCELLED"},
    "WAITING_APPROVAL": {"QUEUED", "BLOCKED", "PAUSED", "CANCELLED"},
    "RUNNING": {"VALIDATING", "RETRYING", "FAILED", "BLOCKED", "UNKNOWN", "PAUSED", "CANCELLED"},
    "VALIDATING": {"SUCCESS", "PARTIAL_SUCCESS", "RETRYING", "FAILED", "BLOCKED", "UNKNOWN", "PAUSED"},
    "RETRYING": {"QUEUED", "FAILED", "BLOCKED", "PAUSED", "CANCELLED"},
    "PAUSED": set(), "SUCCESS": set(), "CANCELLED": set(), "PARTIAL_SUCCESS": set(), "FAILED": set(), "BLOCKED": set(), "UNKNOWN": set()}
MANUAL = {"PAUSED": {"QUEUED", "CANCELLED"}, "FAILED": {"QUEUED"}, "BLOCKED": {"QUEUED"}, "PARTIAL_SUCCESS": {"QUEUED"},
          "UNKNOWN": {"SUCCESS", "QUEUED"}}
_THROUGH = ("QUEUED", "RUNNING", "VALIDATING")      # 1回の更新の中で通り過ぎてよい状態


def route(old: str, new: str, *, by_person: bool = False, deliver: bool = False) -> list[str] | None:
    """old から new へ、表にある移り方だけをつないだ道筋（old は含めない）。無ければ None。"""
    if old == new:
        return []
    if deliver and new == "RETRYING":
        return None                                  # 配信は自動でやり直さない
    todo: list[tuple[str, list[str]]] = [(old, [])]
    seen = {old}
    while todo:
        at, way = todo.pop(0)
        nexts = MOVES[at] | (MANUAL.get(at, set()) if by_person else set())
        if new in nexts:
            return [*way, new]
        for n in _THROUGH:
            if n in nexts and n not in seen:
                seen.add(n)
                todo.append((n, [*way, n]))
    return None


# ---------------------------------------------------------------------------
# 形の検証（JSON Schema 2020-12 のうち、schemas/tool-link-1.schema.json が使う決まりだけ）
# ---------------------------------------------------------------------------
_TYPES = {"string": str, "integer": int, "array": list, "object": dict, "null": type(None)}


@lru_cache(maxsize=1)
def schema() -> dict[str, Any]:
    return json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))


def _is(v: Any, kind: str) -> bool:
    return isinstance(v, _TYPES[kind]) and not (kind == "integer" and isinstance(v, bool))


def _errors(v: Any, rule: dict[str, Any], at: str) -> Iterator[str]:
    kinds = rule.get("type")
    if kinds and not any(_is(v, k) for k in ([kinds] if isinstance(kinds, str) else kinds)):
        yield f"{at}: 種類が違う"
        return
    if "enum" in rule and v not in rule["enum"]:
        yield f"{at}: 決まった値ではない（{str(v)[:40]}）"
    if isinstance(v, str):
        if "pattern" in rule and not re.search(rule["pattern"], v):
            yield f"{at}: 形が違う（{v[:40]}）"
        if rule.get("format") in ("date", "date-time"):
            try:
                ok = date.fromisoformat(v).isoformat() == v if rule["format"] == "date" else \
                    datetime.fromisoformat(v).tzinfo is not None
            except ValueError:
                ok = False
            if not ok:
                yield f"{at}: 日時の形が違う（{v[:40]}）"
    if _is(v, "integer") and v < rule.get("minimum", v):
        yield f"{at}: 小さすぎる"
    if "not" in rule and not list(_errors(v, rule["not"], at)):
        yield f"{at}: 使えない名前か値"
    if isinstance(v, dict):
        yield from (f"{at}{k}: 無い" for k in rule.get("required", []) if k not in v)
        for k in v if "propertyNames" in rule else ():
            yield from _errors(k, rule["propertyNames"], f"{at}欄の名前 {k}")
        for k, r in rule.get("properties", {}).items():
            if k in v:
                yield from _errors(v[k], r, f"{at}{k}")
    if isinstance(v, list) and "items" in rule:
        for i, x in enumerate(v, 1):
            yield from _errors(x, rule["items"], f"{at}[{i}].")
    for r in rule.get("allOf", []):
        if "if" not in r:
            yield from _errors(v, r, at)
        elif not list(_errors(v, r["if"], at)):
            yield from _errors(v, r["then"], at)


def problems(record: Any) -> list[str]:
    """tool-link/1 の記録として使えない理由。空なら使える。"""
    return list(_errors(record, schema(), ""))


# ---------------------------------------------------------------------------
# 番号と置き場所
# ---------------------------------------------------------------------------
def folder(root: Path) -> tuple[Path, bool]:
    """(記録の置き場所, T_N_E の中か)"""
    from stoppred import tne
    from stoppred.autopilot import base_dir
    base = tne.active(root)
    return (base / DIR, True) if base else (base_dir(root) / "link", False)


def run_id(f: Flight) -> str:
    return run_id_of(f.day, f.slot, f.st.get("run_seq", 1))


def run_id_of(day: date, slot: str, seq: int = 1) -> str:
    return f"{day:%Y%m%d}-{SESSION[slot]}-{seq:02d}"


def run_dir(f: Flight) -> Path:
    return folder(f.root)[0] / f.day.isoformat() / run_id(f)


def path_of(f: Flight, name: str, suffix: str = "") -> Path:
    return run_dir(f) / f"{ROUTE[name][0]}_{name}{suffix}.json"


def enabled(f: Flight) -> bool:
    return bool(f.cfg.get("link", {}).get("enabled"))


# ---------------------------------------------------------------------------
# 状態
# ---------------------------------------------------------------------------
def status_of(f: Flight, name: str, halted: str = "") -> str:
    s = f.step(name)
    state = s["state"]
    if halted and (state in ("waiting", "retry") or s.get("by_person")):
        return "PAUSED"                              # まだ順番が来ていない工程は「まだ」のまま
    if state == "pending" and s.get("by_person"):
        return "QUEUED"                              # 人がやり直しを頼んだ
    if state == "running":
        if not s.get("called"):
            return "QUEUED"                          # まだどのツールも動かしていない
        if name == "deliver" and s.get("mode") == "approve":
            return "WAITING_APPROVAL"                # erume の画面での承認待ち（承認のあとの登録中も含む）
        return "VALIDATING" if name in CHECKING else "RUNNING"
    if state == "failed" and s.get("code") == DENIED:
        return "BLOCKED"
    if state == "done" and name == "deliver" and f.st.get("delivery_status") == "REGISTERED":
        return "VALIDATING"                          # 登録できただけ。送信を確かめるまで完了にしない
    if state == "done" and s.get("partial"):
        return "PARTIAL_SUCCESS"
    return STATUS[state]


def overall(f: Flight, halted: str = "") -> str:
    """運転全体の状態。人が見るべきものを先に出す。"""
    got = [status_of(f, n, halted) for n in f.st["steps"]]
    for s in ("UNKNOWN", "BLOCKED", "FAILED"):
        if s in got:
            return s
    if halted:
        return "PAUSED"
    from stoppred.autopilot import PASSED, STEPS
    if all(f.step(n)["state"] in PASSED for n in STEPS):
        if "VALIDATING" in got:
            return "VALIDATING"
        return "PARTIAL_SUCCESS" if {"PARTIAL_SUCCESS", "RETRYING"} & set(got) else "SUCCESS"
    return next((s for s in ("WAITING_APPROVAL", "RUNNING", "VALIDATING", "RETRYING", "WAITING_DATA") if s in got), "RUNNING")


# ---------------------------------------------------------------------------
# 中身
# ---------------------------------------------------------------------------
def iso(v: Any) -> str | None:
    """時差の無い時刻は日本時間（取得記録と同じ）とみなす。"""
    try:
        t = datetime.fromtimestamp(v, JST) if isinstance(v, (int, float)) else datetime.fromisoformat(str(v))
    except (OSError, ValueError):
        return None
    return (t if t.tzinfo else t.replace(tzinfo=JST)).isoformat(timespec="seconds")


def rel(p: Path, *bases: Path | None) -> str:
    """ツールのフォルダからの場所。外にあるときは名前だけ（PC のユーザー名などを書かない）。"""
    for b in bases:
        if b and p.is_relative_to(b):
            return p.relative_to(b).as_posix()
    return p.name


def total_hash(files: list[dict[str, Any]]) -> str:
    """いくつものファイルをまとめた印。「SHA-256 空白2つ 相対パス 改行」を相対パスの順に並べたものの SHA-256。"""
    lines = sorted((x["file_path"], x["file_hash"] or "") for x in files)
    return hashlib.sha256("".join(f"{h}  {p}\n" for p, h in lines).encode()).hexdigest()


def picks(body: dict[str, Any]) -> list[dict[str, Any]]:
    return [x for x in [*body.get("stop_high", []), *body.get("stop_low", [])] if isinstance(x, dict)]


class _Parts:
    """1つの工程が渡すもの。"""

    def __init__(self, data_type: str):
        self.data_type = data_type
        self.files: list[dict[str, Any]] = []
        self.bad: list[str] = []                     # 元の記録のハッシュと合わない・無いファイル
        self.sure = True                             # 全部を元の記録のハッシュと比べられた
        self.origin: Path | None = None              # 元の記録（取得記録など）
        self.origin_base: Path | None = None
        self.marker: Path | None = None
        self.record_count: int | None = None
        self.business: str | None = None
        self.made: Any = None
        self.rule: str | None = None

    def add(self, f: Flight, p: Path, base: Path | None, want: str = "", **counts: int | None) -> None:
        there = p.is_file()
        sha = f.sha(p) if there else None
        self.files.append({"file_name": p.name, "file_path": rel(p, base), "file_size": p.stat().st_size if there else None,
                           "file_hash": sha, "row_count": None, "symbol_count": None, **counts})
        if not there or (want and sha != want):
            self.bad.append(p.name)
        self.sure = self.sure and bool(want)


def _int(v: Any) -> int | None:
    return v if _is(v, "integer") else None


def data_type(f: Flight, name: str) -> str:
    kinds = {"extract": "extract.manifest", "collect": "extract.raw", "deliver": "delivery.result"}
    kinds |= {"predict": "predict", "prepare": "image.yoso"} if f.slot == "morning" else {"predict": "judge", "prepare": "image.record"}
    return kinds.get(name, "koyashi.import")


def _parts(f: Flight, name: str) -> _Parts:
    from stoppred.autopilot import KIND, _json
    from stoppred.core.datefmt import default_raw
    out = _Parts(data_type(f, name))
    if name == "extract":
        good = f.usable_runs()
        if good:
            r = good[-1]
            out.origin, out.origin_base = f.ex_out / "manifest" / r["_file"], f.extractor
            for x in r.get("files", []):
                out.add(f, f.ex_out / str(x.get("path", "")).replace("\\", "/"), f.extractor, str(x.get("sha256") or ""),
                        row_count=_int(x.get("rows")), symbol_count=_int(x.get("symbol_count")))
            out.record_count = len(out.files)
            out.business = max((str(x.get("market_date") or "") for x in r.get("files", [])), default="") or None
    elif name == "collect":
        raw = default_raw(f.root, f.day)
        out.origin, out.origin_base = raw / ("collect.json" if f.slot == "morning" else "collect_judge.json"), f.root
        body = _json(out.origin) or {}
        for x in body.get("files", []):
            if x.get("name"):
                out.add(f, raw / x["name"], f.root, str(x.get("sha256") or ""))
        out.record_count = len(out.files)
    elif name == "predict":
        p = f.artifact()
        body = _json(p) or {}
        rows = picks(body)
        out.add(f, p, f.root, f.st["seal"].get("artifact", ""), row_count=len(rows), symbol_count=len({str(x.get("code")) for x in rows}))
        out.marker = p.with_name("_DONE" if f.slot == "morning" else "_JUDGED")
        out.record_count, out.business, out.made = len(rows), body.get("trade_date"), body.get("generated_at")
        out.rule = body.get("rule_version")
    elif name == "prepare" and f.st["seal"].get("image_path"):
        out.add(f, Path(f.st["seal"]["image_path"]), f.erume, f.st["seal"].get("image", ""))
        out.origin, out.origin_base, out.record_count = f.erume_file(), f.erume, 1
    elif name == "deliver" and f.st.get("delivery_status"):
        reg = f.erume_file("registered.json")
        if reg.is_file():
            out.add(f, reg, f.erume)
            out.record_count = sum(x.get("kind") == KIND[f.slot] and x.get("date") == f.day.isoformat() for x in _json(reg, list) or [])
    elif name.startswith("store_"):
        out.record_count = (f.st.get("stored", {}).get(name) or {}).get("rows")
    return out


def _version(f: Flight, tool: str) -> tuple[str | None, str | None]:
    """版の表示は "1.0.0 (abc1234)"。ZIP で入れたものはコミットが分からない。"""
    m = re.fullmatch(r"(.*?)(?: ?\(([0-9a-f]{7,40})\))?", f.st.get("versions", {}).get(VERSION_KEY[tool], ""))
    version, commit = m.groups() if m else (None, None)
    return (version if version not in ("", "不明", "見つからない") else None), commit


def _date(v: Any) -> str | None:
    try:
        return date.fromisoformat(str(v)).isoformat()
    except ValueError:
        return None


def build(f: Flight, name: str, halted: str = "") -> dict[str, Any]:
    s, (no, src, dst, parent) = f.step(name), ROUTE[name]
    status = status_of(f, name, halted)
    ready = status in ("SUCCESS", "PARTIAL_SUCCESS") or (name == "deliver" and status == "VALIDATING" and s["state"] == "done")
    x = _parts(f, name) if ready else _Parts(data_type(f, name))
    code, why = s.get("code"), s["why"] if status in TROUBLE else ""
    if x.bad:
        code, why = "E304", f"元の記録と合わないファイル: {'・'.join(x.bad[:5])}（{len(x.bad)} 件）"
    elif status not in TROUBLE:
        code = None
    elif status == "FAILED":
        code, why = code or "E102", why or "理由不明"
    quality = "NG" if x.bad or (status in TROUBLE and code in ("E302", "E303", "E304", "E305")) else \
        "WARN" if status == "PARTIAL_SUCCESS" else "OK" if x.files and x.sure else "UNKNOWN"
    rid = run_id(f)
    task = f"{rid}-{no}"
    attempt = f"{task}-{max(1, s['attempts'])}"
    one = x.files[0] if len(x.files) == 1 else None
    sums = {k: (sum(v) if (v := [r[k] for r in x.files if r[k] is not None]) else None) for k in ("file_size", "row_count")}
    whole = one["file_hash"] if one else total_hash(x.files) if x.files else None
    at = iso(s.get("at") or f.clock())
    version, commit = _version(f, src)
    marker = None
    if x.marker and x.marker.is_file():
        marker = {"path": rel(x.marker, f.root), "at": iso(x.marker.stat().st_mtime), "sha256": f.sha(x.marker)}
    made = iso(x.made) if x.made else None
    timing = None
    if name == "predict" and f.slot == "morning" and made:
        timing = "事前" if datetime.fromisoformat(made) < datetime(f.day.year, f.day.month, f.day.day, 9, tzinfo=JST) else "事後"
    runs = f.usable_runs() if ready else []
    ev = f.st.get("evidence", {})
    return {
        "schema_version": SCHEMA, "run_id": rid, "task_id": task, "parent_task_id": f"{rid}-{ROUTE[parent][0]}" if parent else None,
        "source_tool": src, "destination_tool": dst, "source_version": version, "source_commit": commit,
        "business_date": None if src == ER else _date(x.business) or
        (f.day if f.slot == "close" else f.cal.prev_business_day(f.day)).isoformat() if name != "extract" else _date(x.business),
        "prediction_date": None if name == "extract" else f.day.isoformat(),
        "acquisition_time": iso(runs[-1]["finished_at"]) if runs else None,
        "generated_at": made or at, "completed_at": at if ready or status in ("FAILED", "BLOCKED", "CANCELLED") else None,
        "data_type": x.data_type,
        "file_name": one["file_name"] if one else x.origin.name if x.files and x.origin else None,
        "file_path": one["file_path"] if one else rel(x.origin, x.origin_base) if x.files and x.origin else None,
        "file_size": one["file_size"] if one else sums["file_size"], "file_hash": whole,
        "row_count": one["row_count"] if one else sums["row_count"], "symbol_count": one["symbol_count"] if one else None,
        "record_count": x.record_count,
        "processing_status": status, "quality_status": quality, "error_code": code, "error_message": mask_secrets(why) or None,
        "retry_count": max(0, s["attempts"] - 1), "revision": 1, "evidence_id": f"{attempt}:{whole[:12] if whole else '-'}",
        "attempt_id": attempt, "files": x.files, "supersedes": None, "marker": marker, "rule_version": x.rule,
        "inputs": [ev[n]["id"] for n in ("extract", "collect") if n in ev] if name == "predict" and ready else [],
        "timing": timing, "delivery_status": f.st.get("delivery_status") if name == "deliver" else None}


# ---------------------------------------------------------------------------
# 書く
# ---------------------------------------------------------------------------
def write(f: Flight, name: str, halted: str = "", *, by_person: bool = False) -> bool:
    """工程の今の様子を書く。中身が前と変わっていれば、前の版を別の名前で残して版を1つ上げる。書けなければ False。"""
    from stoppred.autopilot import _json, _write_json
    if not enabled(f):
        return False
    try:
        if name in ROUTE:
            new = build(f, name, halted)
            seen = f.st.setdefault("evidence", {})
            old = seen.get(name)
            if new["file_hash"]:
                if old and old["hash"] != new["file_hash"]:
                    new.update(revision=old["revision"] + 1, supersedes=old["id"])
                elif old:
                    new.update(revision=old["revision"], supersedes=old["supersedes"])
            bad = problems(new)
            if bad:
                raise ValueError(f"記録の形が決まりと合わない（{'・'.join(bad[:3])}）")
            p = path_of(f, name)
            before = _json(p)
            if before and before.get("file_hash") and before["file_hash"] != new["file_hash"]:
                p.replace(path_of(f, name, f".r{before['revision']}"))
            if before != new:
                _write_json(p, new)
            if new["file_hash"]:
                seen[name] = {"id": new["evidence_id"], "hash": new["file_hash"], "revision": new["revision"], "supersedes": new["supersedes"]}
                f.save()
        write_run(f, halted, moved=name, by_person=by_person)
        return True
    except Exception as e:  # noqa: BLE001  記録の失敗で、終わった工程を捨てない（配信の前に verify で止まる）
        print(f"⚠ 受け渡しの記録を書けなかった（{name}）: {type(e).__name__}: {e}", flush=True)
        return False


def check_run(f: Flight) -> None:
    """運転の記録が壊れて読めないなら始めない（作り直すと、どこまで確かめたかを忘れる）。"""
    from stoppred.autopilot import _json
    p = run_dir(f) / "run.json"
    if p.is_file() and _json(p) is None:
        raise ValueError(f"運転の記録が読めない: {p}（中身を確かめ、別の名前にしてから流す）")


def write_run(f: Flight, halted: str = "", *, moved: str = "", by_person: bool = False) -> None:
    from stoppred.autopilot import STEPS, _json, _write_json
    p = run_dir(f) / "run.json"
    old = _json(p)
    if old is None and p.exists():
        raise ValueError(f"{p.name} が壊れて読めない（作り直さない。別の名前にしてから、もう一度流す）")
    old = old or {}
    now = iso(f.clock())
    history, wrong = list(old.get("history", [])), list(old.get("wrong_moves", []))
    steps: dict[str, Any] = {}
    for n in STEPS:
        s = f.st["steps"].get(n)
        if s is None:
            continue
        status, before = status_of(f, n, halted), (old.get("steps", {}).get(n) or {}).get("status", "PENDING")
        way = route(before, status, by_person=by_person or before == "PAUSED" or bool(s.get("by_person")), deliver=n == "deliver")
        if way is None:
            wrong.append({"step": n, "from": before, "to": status, "at": now})
        for a, b in zip([before, *(way or [])], way or []):
            history.append({"step": n, "from": a, "to": b, "at": now})
        ev = f.st.get("evidence", {}).get(n)
        no = ROUTE[n][0] if n in ROUTE else CHECK_NO
        steps[n] = {"task_id": f"{run_id(f)}-{no}", "attempt_id": f"{run_id(f)}-{no}-{max(1, s['attempts'])}", "status": status,
                    "started_at": iso(s.get("started_at")) if s.get("started_at") else None, "at": iso(s.get("at")) if s.get("at") else None,
                    "verified": ev["hash"] if ev and status in ("SUCCESS", "PARTIAL_SUCCESS", "VALIDATING") else None,
                    "reason": mask_secrets(s.get("why") or "") or None}
    body = {"schema_version": SCHEMA, "data_type": "run", "run_id": run_id(f), "prediction_date": f.day.isoformat(),
            "session": SESSION[f.slot], "mode": f.mode, "delivery_mode": f.deliver_mode(), "processing_status": overall(f, halted),
            "started_at": old.get("started_at") or now, "updated_at": now, "versions": f.st.get("versions", {}), "steps": steps,
            "keys": f.st.get("keys", {}), "evidences": f.st.get("evidences", []), "history": history[-500:], "wrong_moves": wrong[-50:]}
    if {**old, "updated_at": now} != body:
        _write_json(p, body)


def sync(f: Flight, halted: str = "", *, by_person: bool = False) -> None:
    """記録とそろえる（人が resolve・retry したもの、一時停止になったもの、書けていなかったもの）。"""
    if not enabled(f):
        return
    for name in ROUTE:
        if name in f.st["steps"] and _status(path_of(f, name)) != status_of(f, name, halted):
            write(f, name, halted, by_person=by_person)
    try:
        write_run(f, halted, by_person=by_person)
    except Exception as e:  # noqa: BLE001
        print(f"⚠ 運転の記録を書けなかった: {type(e).__name__}: {e}", flush=True)


def verify(f: Flight, names: tuple[str, ...] | list[str]) -> list[str]:
    """書いた記録を読み直して、使えない理由を返す（配信へ進む前の確認）。"""
    from stoppred.autopilot import _json
    if not enabled(f):
        return ["受け渡しの記録がオフ（[link] enabled）"]
    out = []
    for name in names:
        d = _json(path_of(f, name))
        if d is None:
            out.append(f"{name} の記録が無いか読めない")
        elif bad := problems(d):
            out.append(f"{name} の記録の形が違う（{bad[0]}）")
        elif d["processing_status"] != status_of(f, name):
            out.append(f"{name} の記録が今の様子と合わない")
    run = _json(run_dir(f) / "run.json")
    if not run or run.get("run_id") != run_id(f):
        out.append("run.json が無いか読めない")
    return out


def statuses(root: Path, day: date, slot: str, seq: int = 1) -> dict[str, str]:
    """工程ごとの共通の状態（`autopilot status --json` に付ける）。"""
    from stoppred.autopilot import _json
    run = _json(folder(root)[0] / day.isoformat() / run_id_of(day, slot, seq) / "run.json") or {}
    return {n: v.get("status", "") for n, v in run.get("steps", {}).items()}


def _status(p: Path) -> str:
    try:
        return json.loads(p.read_text(encoding="utf-8"))["processing_status"]
    except (OSError, ValueError, KeyError, TypeError):
        return ""


# ---------------------------------------------------------------------------
# 運転の札
# ---------------------------------------------------------------------------
def ticket_path(root: Path) -> Path | None:
    base, shared = folder(root)
    return base / TICKET if shared else None


def put_ticket(root: Path, day: date, slot: str, seq: int, started: datetime, until: datetime) -> None:
    """今の時間帯の札を置く。期限は、その時間帯の最終締切。"""
    from stoppred.autopilot import _json, _write_json
    p = ticket_path(root)
    if p is None:
        return
    body = {"schema_version": SCHEMA, "data_type": "run.ticket", "run_id": run_id_of(day, slot, seq), "target_date": day.isoformat(),
            "session": SESSION[slot], "started_at": iso(started), "expires_at": iso(until)}
    old = _json(p) or {}
    if old.get("run_id") != body["run_id"] or old.get("expires_at") != body["expires_at"]:
        _write_json(p, body)


def drop_ticket(root: Path) -> None:
    """札を外す（オフにした・見張りを終えた）。各ツールの予約が元どおり動く。"""
    p = ticket_path(root)
    if p is not None:
        p.unlink(missing_ok=True)
