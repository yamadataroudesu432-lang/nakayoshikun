"""提供スペースの表（メイン画面の見本・画像の書き出し）の中身と、行・セルの手直し。

予想そのもの（predict.json・judge.json）は書き換えない。手直しは out/<日付>/<パターン>/image_edits.json に別に残し、
見本と書き出す画像にだけ重ねる（予想の記録・答え合わせ・erume に渡す JSON は今までどおり）。

  image_edits.json = {"predict": 手直し, "judge": 手直し}
  手直し = {"cells":  {"up:7001:name": "書き換えた文字", ...},   セルの書き換え（方向:行:列）
            "hidden": ["up:7007", ...],                        隠した行
            "order":  {"up": ["7008", "7001", ...]},           行の並び（書いていない行は後ろ）
            "added":  {"up": ["new1", ...]}}                   足した空の行（文字はダブルクリックで入れる）

列（どの列を・どの順で・見出しの名前）は config/control.toml の [image]（「設定」→「画像の列」と見本の右クリック）。
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

EDITS = "image_edits.json"
DIRECTIONS = (("up", "上昇", "#FF0000"), ("down", "下落", "#0000FF"))
FIXED = ("date", "direction")


@dataclass
class Row:
    rid: str
    values: list[tuple[str, str]]          # 列ごとの (文字, 色)
    edited: set[str] = field(default_factory=set)
    added: bool = False


@dataclass
class Group:
    direction: str
    title: str
    color: str
    rows: list[Row]


def empty() -> dict[str, Any]:
    return {"cells": {}, "hidden": [], "order": {}, "added": {}}


def load_edits(out_dir: str | Path, kind: str) -> dict[str, Any]:
    try:
        body = json.loads((Path(out_dir) / EDITS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty()
    e = body.get(kind) if isinstance(body, dict) else None
    out = empty()
    if isinstance(e, dict):
        for k in out:
            if isinstance(e.get(k), type(out[k])):
                out[k] = e[k]
    return out


def save_edits(out_dir: str | Path, kind: str, edits: dict[str, Any]) -> Path:
    p = Path(out_dir) / EDITS
    try:
        body = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(body, dict):
            body = {}
    except (OSError, ValueError):
        body = {}
    if is_empty(edits):
        body.pop(kind, None)
    else:
        body[kind] = edits
    p.parent.mkdir(parents=True, exist_ok=True)
    if not body:
        try:
            p.unlink()
        except OSError:
            pass
        return p
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(body, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, p)
    return p


def is_empty(e: dict[str, Any]) -> bool:
    return not (e.get("cells") or e.get("hidden") or any(e.get("order", {}).values())
                or any(e.get("added", {}).values()))


def _rids(rows: list[dict[str, Any]]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for r in rows:
        base = str(r.get("code") or "row")
        n = seen.get(base, 0)
        seen[base] = n + 1
        out.append(base if n == 0 else f"{base}#{n + 1}")
    return out


def build(body: dict[str, Any], *, judged: bool, keys: list[str], edits: dict[str, Any] | None = None,
          dirs: tuple[str, ...] | list[str] = ("up", "down"), show_hidden: bool = False,
          counts: dict[str, int] | None = None) -> list[Group]:
    """表の中身（方向ごとの行。手直しを重ねたもの）。
    counts は予想する銘柄数（{"up": 3, "down": 5}。control.pick_counts）。予想の上から数えてその数だけ使い、
    0 の方向は出さない（前に10で予想した日でも、今の設定の数で描く）。None なら予想にある行を全部。"""
    from stoppred.imaging import cell_values
    e = edits or empty()
    hidden = set(e.get("hidden") or [])
    groups = []
    for key, (direction, title, color) in zip(("stop_high", "stop_low"), DIRECTIONS):
        if direction not in dirs:
            continue
        limit = None if counts is None else max(0, int(counts.get(direction, 0)))
        if limit == 0:
            continue
        src = sorted(({"direction": direction, **r} for r in body.get(key) or []),
                     key=lambda r: int(r.get("rank") or 0))[:limit]
        rows = [Row(rid, cell_values(r, judged, keys)) for rid, r in zip(_rids(src), src)]
        for rid in (e.get("added") or {}).get(direction, []):
            rows.append(Row(rid, [("", "black") for _ in keys], added=True))
        order = (e.get("order") or {}).get(direction) or []
        if order:
            pos = {rid: i for i, rid in enumerate(order)}
            rows.sort(key=lambda r: pos.get(r.rid, len(pos)))
        cells = e.get("cells") or {}
        for row in rows:
            for i, k in enumerate(keys):
                v = cells.get(f"{direction}:{row.rid}:{k}")
                if v is not None and k not in FIXED:
                    row.values[i] = (str(v), "black")
                    row.edited.add(k)
        if not show_hidden:
            rows = [r for r in rows if f"{direction}:{r.rid}" not in hidden]
        if rows:
            groups.append(Group(direction, title, color, rows))
    return groups


# ---------------------------------------------------------------------------
# 手直しの操作（どれも edits を書き換えて返す。保存は save_edits）
# ---------------------------------------------------------------------------
def _order(e: dict[str, Any], groups_all: list[Group], direction: str) -> list[str]:
    cur = (e.setdefault("order", {})).get(direction)
    rids = [r.rid for g in groups_all if g.direction == direction for r in g.rows]
    if not cur:
        cur = rids
    cur = [x for x in cur if x in rids] + [x for x in rids if x not in cur]
    e["order"][direction] = cur
    return cur


def set_cell(e: dict[str, Any], direction: str, rid: str, key: str, text: str | None) -> dict[str, Any]:
    k = f"{direction}:{rid}:{key}"
    if text is None:
        e.setdefault("cells", {}).pop(k, None)
    else:
        e.setdefault("cells", {})[k] = text
    return e


def move_row(e: dict[str, Any], groups_all: list[Group], direction: str, rid: str, delta: int) -> dict[str, Any]:
    cur = _order(e, groups_all, direction)
    if rid in cur:
        i = cur.index(rid)
        j = max(0, min(len(cur) - 1, i + delta))
        cur.insert(j, cur.pop(i))
    return e


def add_row(e: dict[str, Any], groups_all: list[Group], direction: str, after: str | None = None) -> str:
    added = e.setdefault("added", {}).setdefault(direction, [])
    n = 1
    existing = {x for v in e["added"].values() for x in v}
    while f"new{n}" in existing:
        n += 1
    rid = f"new{n}"
    cur = _order(e, groups_all, direction)
    added.append(rid)
    cur.insert(cur.index(after) + 1 if after in cur else len(cur), rid)
    return rid


def remove_row(e: dict[str, Any], direction: str, rid: str) -> dict[str, Any]:
    """足した行は消し、元からある行は隠す。"""
    added = (e.get("added") or {}).get(direction) or []
    if rid in added:
        added.remove(rid)
        for k in [k for k in (e.get("cells") or {}) if k.startswith(f"{direction}:{rid}:")]:
            del e["cells"][k]
        if rid in ((e.get("order") or {}).get(direction) or []):
            e["order"][direction].remove(rid)
    else:
        h = e.setdefault("hidden", [])
        if f"{direction}:{rid}" not in h:
            h.append(f"{direction}:{rid}")
    return e


def unhide_all(e: dict[str, Any]) -> dict[str, Any]:
    e["hidden"] = []
    return e


def reset_row(e: dict[str, Any], direction: str, rid: str) -> dict[str, Any]:
    for k in [k for k in (e.get("cells") or {}) if k.startswith(f"{direction}:{rid}:")]:
        del e["cells"][k]
    return e


__all__ = ["EDITS", "FIXED", "Group", "Row", "add_row", "build", "empty", "is_empty", "load_edits", "move_row",
           "remove_row", "reset_row", "save_edits", "set_cell", "unhide_all"]
