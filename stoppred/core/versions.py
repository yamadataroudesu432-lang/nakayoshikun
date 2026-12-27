"""予想の前の版と、予想の証拠（N-04・N-09）。

out/<予想日>/<パターン>/
  predict.json ほか                    いつもの場所。いちばん新しい予想（名前も形も今までどおり）
  evidence.json                        この予想の証拠。作った日時・使った入力と SHA-256・条件の版・predict.json の SHA-256
  universe.csv                         予想の対象にした銘柄とストップ値段（見逃し率の分母に使う）
  versions/<番号>_<作成時刻>/          出し直す前の一式の写し（中身は書き換えない）

答え合わせ（evaluate/judge.py）は、寄り付き（予想日の 9:00・日本時間）までに作った最後の版を使う。
後から出し直しても、前の版と成績は変わらない。
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

JST = timezone(timedelta(hours=9))
OPEN = time(9, 0)                # 寄り付き。これより後に作った予想は「事後」（成績に入れない）
DELIVER_UNTIL = time(8, 30)      # 配信に使うのは、ここまでに作った予想だけ（今までの決まり）
DIR = "versions"
EVIDENCE = "evidence.json"
UNIVERSE = "universe.csv"
SCHEMA = "nakayoshi-evidence/1"
CURRENT = "current"
_NAME = re.compile(r"^(\d+)_")


def sha256(p: str | Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def when(generated_at: Any) -> datetime | None:
    """predict.json の generated_at。時差が無ければ日本時間。読めなければ None。"""
    try:
        t = datetime.fromisoformat(str(generated_at))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=JST)


def made_by(generated_at: Any, target: date, limit: time = OPEN) -> bool | None:
    """予想日の limit までに作ったか。作った時刻が分からなければ None。"""
    t = when(generated_at)
    return None if t is None else t <= datetime.combine(target, limit, JST)


def _numbers(out_dir: Path) -> list[tuple[int, Path]]:
    d = out_dir / DIR
    if not d.is_dir():
        return []
    return sorted((int(m[1]), p) for p in d.iterdir() if p.is_dir() and (m := _NAME.match(p.name)))


def _read(p: Path) -> dict[str, Any] | None:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def archive(out_dir: Path, predict_name: str = "predict.json") -> Path | None:
    """いまの予想の一式を versions/ に写す。予想がまだ無ければ何もしない。

    いつもの場所のファイルは消さない（消してから書くと、その間に読みに来た erume から予想が見えなくなるため）。
    写しきってから名前を付けるので、途中で止まっても半端な版は残らない。"""
    body = _read(out_dir / predict_name)
    if body is None:
        return None
    t = when(body.get("generated_at"))
    stamp = f"{t.astimezone(JST):%Y%m%d-%H%M%S}" if t else "unknown"
    n = max((k for k, _ in _numbers(out_dir)), default=0) + 1
    dst = out_dir / DIR / f"{n:03d}_{stamp}"
    tmp = out_dir / DIR / f".tmp_{os.getpid()}"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for p in out_dir.iterdir():
        if p.is_file() and ".tmp" not in p.name:
            shutil.copy2(p, tmp / p.name)
    tmp.replace(dst)
    return dst


def _write(p: Path, text: str) -> None:
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(p)


def write_universe(out_dir: Path, table) -> Path | None:
    """予想の対象にした銘柄と、その日のストップ値段。"""
    need = {"code", "in_universe", "stop_high", "stop_low"}
    if table is None or not need <= set(table.columns):
        return None
    rows = table.loc[table["in_universe"].astype(bool), ["code", "stop_high", "stop_low"]]
    p = out_dir / UNIVERSE
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["code", "stop_high", "stop_low"])
        w.writerows((c, "" if h != h else h, "" if lo != lo else lo) for c, h, lo in rows.itertuples(index=False))
    tmp.replace(p)
    return p


def write_evidence(ctx, table=None) -> list[Path]:
    """予想を書いたあと、合図（_DONE）を置く前に呼ぶ。predict.json の形は変えず、別のファイルに残す。"""
    from stoppred import __version__
    out_dir, target = ctx.out_dir, date.fromisoformat(ctx.target_date)
    pj = ctx.path("predict_json")
    uni = write_universe(out_dir, table)
    inputs = []
    for f in (ctx.meta or {}).get("files", []) or []:
        p = Path(str(f.get("path", "")))
        rec: dict[str, Any] = {"logical": f.get("logical", ""), "name": p.name}
        try:
            rec.update(size=p.stat().st_size, sha256=sha256(p))
        except OSError as e:
            rec.update(size=None, sha256=None, error=type(e).__name__)
        inputs.append(rec)
    in_time = made_by(ctx.generated_at, target)
    body = {
        "schema": SCHEMA, "strategy": ctx.strategy.name, "target_date": ctx.target_date,
        "trade_date": ctx.trade_date, "generated_at": ctx.generated_at,
        "version": max((k for k, _ in _numbers(out_dir)), default=0) + 1,
        "timing": "事前" if in_time else "事後",
        "deliverable_time": bool(made_by(ctx.generated_at, target, DELIVER_UNTIL)),
        "rule_version": str(ctx.strategy.params.get("rule_version", "")),
        "program_version": __version__, "forced": bool(ctx.force),
        "predict": {"file": pj.name, "sha256": sha256(pj) if pj.exists() else None},
        "universe": {"file": uni.name, "sha256": sha256(uni)} if uni else None,
        "inputs": inputs,
    }
    p = out_dir / EVIDENCE
    _write(p, json.dumps(body, ensure_ascii=False, indent=1) + "\n")
    return [p] + ([uni] if uni else [])


def for_judge(out_dir: Path, target: date, predict_name: str = "predict.json") -> tuple[Path, dict[str, Any]] | None:
    """答え合わせに使う予想の場所と、judge.json に残す説明。予想が無ければ None。

    寄り付きまでに作った版のうち、いちばん後のもの。1つも無ければ今の予想（事後の印を付ける）。"""
    cur = out_dir / predict_name
    found: list[tuple[datetime, int, Path, str]] = []
    places = [(k, p / predict_name, p.name) for k, p in _numbers(out_dir)]
    places.append((10 ** 9, cur, CURRENT))
    for k, p, name in places:
        body = _read(p)
        t = when(body.get("generated_at")) if body else None
        if t is not None and made_by(body["generated_at"], target):
            found.append((t, k, p, name))
    if found:
        _, _, p, name = max(found, key=lambda x: (x[0], x[1]))
        timing = "事前"
    elif cur.exists():
        p, name = cur, CURRENT
        timing = "不明" if when((_read(cur) or {}).get("generated_at")) is None else "事後"
    else:
        return None
    return p, {"version": name, "timing": timing, "generated_at": (_read(p) or {}).get("generated_at"),
               "sha256": sha256(p)}


def judged_predict(out_dir: Path, judge: dict[str, Any] | None, predict_name: str = "predict.json") -> Path:
    """judge.json が使った予想の場所（前の版を使っていれば versions/ の中）。"""
    name = str(((judge or {}).get("prediction") or {}).get("version") or CURRENT)
    if name != CURRENT and _NAME.match(name) and "/" not in name and "\\" not in name:
        return out_dir / DIR / name / predict_name
    return out_dir / predict_name
