"""入力フォルダの探索: 読んでよいかの確認（_READY か、書き終わったかの自動判定）、論理名ごとのファイル選択、md5 重複排除（E09）。"""
from __future__ import annotations

import fnmatch
import tomllib
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from stoppred.contracts import MissingInputError
from stoppred.core.io_utils import md5_of
# 読んでよいかの判定は pandas を使わない別のファイル（自動読み込みを軽くするため）。
# collect.json（python -m stoppred collect が置く記録）の pins で論理名ごとに使うファイルを固定できる
from stoppred.core.ready import (  # noqa: F401
    _NOT_INPUT,
    COLLECT_FILE,
    COLLECT_JUDGE_FILE,
    _is_partial,
    input_files,
    is_ready,
    ready_state,
)

DEFAULT_SOURCES = Path(__file__).resolve().parents[2] / "config" / "sources.toml"
_RESERVED = {"ready_marker", "default_encodings", "ignore", "ready_mode", "settle_sec"}


def read_pins(raw_dir: str | Path) -> dict[str, str]:
    """collect.json の pins（論理名 → ファイル名）。無い・読めなければ空。"""
    import json
    try:
        d = json.loads((Path(raw_dir) / COLLECT_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    pins = d.get("pins") if isinstance(d, dict) else None
    return {str(k): str(v) for k, v in (pins or {}).items() if isinstance(v, str)}


@dataclass(frozen=True)
class FileInfo:
    path: Path
    md5: str
    size: int
    mtime: float

    @property
    def name(self) -> str:
        return self.path.name


@dataclass
class Source:
    logical: str
    patterns: list[str]
    required: bool
    loader: str
    layout: str
    sheet: str | None = None
    multi: bool = False
    encodings: list[str] = field(default_factory=list)
    fallback: str | None = None                       # ファイルが無いとき代わりに読む論理名


@dataclass
class Inventory:
    raw_dir: Path
    sources: dict[str, Source]
    files: dict[str, list[FileInfo]]                  # 論理名 → 使うファイル
    duplicates: list[tuple[FileInfo, FileInfo]]       # (捨てた, 残した)
    unmatched: list[FileInfo]                         # どの論理名にも当たらない
    ignored: list[FileInfo]                           # [ignore] に当たった
    warnings: list[str] = field(default_factory=list)
    candidates: dict[str, list[FileInfo]] = field(default_factory=dict)   # 1本に絞る前の候補（日付で選び直す用）

    def get(self, logical: str) -> list[FileInfo]:
        return self.files.get(logical, [])

    def missing_required(self) -> list[str]:
        return [k for k, s in self.sources.items() if s.required and not self.files.get(k)
                and not (s.fallback and self.files.get(s.fallback))]

    def summary_lines(self) -> list[str]:
        """run.log の先頭に出す入力一覧（✓／⚠／✗）。"""
        lines = []
        for k, s in self.sources.items():
            fs = self.files.get(k, [])
            if fs:
                for f in fs:
                    lines.append(f"✓ {k:22s} {f.name}  md5={f.md5}  {f.size:,}B")
            else:
                if s.fallback and self.files.get(s.fallback):
                    lines.append(f"⚠ {k:22s} （ファイルなし → {s.fallback} で代用）")
                    continue
                mark = "✗" if s.required else "⚠"
                lines.append(f"{mark} {k:22s} （ファイルなし{'・必須' if s.required else ''}）")
        for dropped, kept in self.duplicates:
            lines.append(f"・重複のため不使用 {dropped.name}（{kept.name} と md5 一致）")
        for f in self.unmatched:
            lines.append(f"・未使用 {f.name}")
        return lines


def load_sources(path: str | Path = DEFAULT_SOURCES) -> tuple[dict[str, Source], dict[str, Any]]:
    with open(path, "rb") as f:
        cfg = tomllib.load(f)
    default_enc = list(cfg.get("default_encodings", ["utf-8-sig", "cp932"]))
    sources: dict[str, Source] = {}
    for k, v in cfg.items():
        if k in _RESERVED or not isinstance(v, dict):
            continue
        sources[k] = Source(
            logical=k,
            patterns=list(v["patterns"]),
            required=bool(v.get("required", False)),
            loader=v.get("loader", k),
            layout=v.get("layout", k),
            sheet=v.get("sheet"),
            multi=bool(v.get("multi", False)),
            encodings=list(v.get("encodings", default_enc)),
            fallback=v.get("fallback"),
        )
    return sources, cfg


def _nfc(s: str) -> str:
    # macOS から来たファイル名は濁点が分解（NFD）されていることがある
    return unicodedata.normalize("NFC", s)


def _match(name: str, pattern: str) -> bool:
    return fnmatch.fnmatchcase(_nfc(name), _nfc(pattern))


def discover(raw_dir: str | Path, sources_path: str | Path = DEFAULT_SOURCES, *,
             require_ready: bool = True, pins: dict[str, str] | None = None) -> Inventory:
    """pins（論理名 → ファイル名）を渡すか、フォルダに collect.json があれば、その論理名は
    パターン・無視リストに関係なくそのファイルだけを使う（ファイルが無ければ警告して通常どおり探す）。"""
    raw = Path(raw_dir)
    sources, cfg = load_sources(sources_path)
    marker = cfg.get("ready_marker", "_READY")
    if not raw.is_dir():
        raise MissingInputError(f"入力フォルダがありません: {raw}")
    if require_ready:
        ok, why = ready_state(raw, sources_path)
        if not ok:
            raise MissingInputError(f"まだ読めません（{why}）: {raw}")

    ignore_patterns = list(cfg.get("ignore", {}).get("patterns", []))
    all_files = sorted(p for p in raw.iterdir() if p.is_file() and p.name != marker
                       and not p.name.startswith(".") and p.name not in _NOT_INPUT
                       and not _is_partial(p.name))
    infos = [FileInfo(p, md5_of(p), p.stat().st_size, p.stat().st_mtime) for p in all_files]

    # md5 重複排除：同じ中身は1本だけ（名前の短い方を残す＝決定的）。
    # 論理名ごとに行う。全体で行うと、別の種類のファイルと中身が偶然同じとき（11/19 の実例:
    # 夜に取った jax_JAX_全銘柄_デイ__193521_….csv と未明の jax_JAX_全銘柄_ナイト.csv が同じ中身）
    # 短い名前の方（無視リストのナイト）だけが残り、デイのマスターが消えてしまう。
    unique = sorted(infos, key=lambda f: (len(f.name), f.name))
    duplicates: list[tuple[FileInfo, FileInfo]] = []

    def dedupe(hits: list[FileInfo]) -> list[FileInfo]:
        seen: dict[str, FileInfo] = {}
        out = []
        for fi in sorted(hits, key=lambda f: (len(f.name), f.name)):   # 短い名前（原本）を残す
            if fi.md5 in seen:
                duplicates.append((fi, seen[fi.md5]))
            else:
                seen[fi.md5] = fi
                out.append(fi)
        return out

    files: dict[str, list[FileInfo]] = {}
    candidates: dict[str, list[FileInfo]] = {}
    used: set[Path] = set()
    ignored: list[FileInfo] = []
    warnings: list[str] = []
    pins = read_pins(raw) if pins is None else dict(pins)
    pinned: dict[str, FileInfo] = {}
    for k, name in pins.items():
        fi = next((f for f in unique if f.name == name), None)
        if k not in sources:
            warnings.append(f"collect.json の pins に知らない論理名 {k}")
        elif fi is None:
            warnings.append(f"{k}: 固定されたファイル {name} がフォルダに無い（通常どおり探す）")
        else:
            pinned[k] = fi
            used.add(fi.path)
            warnings.append(f"{k}: collect.json の指定で {name} を使う")
    for fi in unique:
        if fi.path in used:
            continue
        if any(_match(fi.name, p) for p in ignore_patterns):
            ignored.append(fi)
            used.add(fi.path)

    for k, s in sources.items():
        if k in pinned:
            files[k] = [pinned[k]]
            continue
        chosen: list[FileInfo] = []
        for pat in s.patterns:              # 上のパターンが優先
            hits = [fi for fi in unique if fi.path not in used and _match(fi.name, pat)]
            if hits:
                used.update(f.path for f in hits)          # 重複で落とした分も「使用済み」
                hits = dedupe(hits)
                chosen = hits
                break
        if not chosen:
            continue
        if not s.multi and len(chosen) > 1:
            candidates[k] = sorted(chosen, key=lambda f: f.name)
            # 最新（mtime、同じなら名前の大きい方）を1本だけ使う
            chosen.sort(key=lambda f: (f.mtime, f.name))
            warnings.append(f"{k}: {len(chosen)} 本が当たったので最新の {chosen[-1].name} を使う")
            chosen = [chosen[-1]]
        chosen.sort(key=lambda f: f.name)
        files[k] = chosen
        used.update(f.path for f in candidates.get(k, chosen))

    unmatched = [fi for fi in unique if fi.path not in used]
    return Inventory(raw, sources, files, duplicates, unmatched, ignored, warnings, candidates)
