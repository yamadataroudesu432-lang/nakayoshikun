"""入力フォルダの探索: 読んでよいかの確認（集め終わったか・書き終わったかの自動判定）、論理名ごとのファイル選択、md5 重複排除（E09）。"""
from __future__ import annotations

import fnmatch
import re
import tomllib
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from stoppred.contracts import MissingInputError
from stoppred.core import inputspec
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
# ready_marker・ready_mode は前の版の設定（_READY を待つやり方）。古い sources.toml に残っていても無視する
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


def is_collected(raw_dir: str | Path) -> bool:
    """予想用の collect が作ったフォルダか（collect.json がある）。"""
    return (Path(raw_dir) / COLLECT_FILE).is_file()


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
    join: list[str] = field(default_factory=list)     # multi のとき、先のパターンが当たっても一緒に読む名前
    fallback: str | None = None                       # ファイルが無いとき代わりに読む論理名
    summary_sheets: list[str] = field(default_factory=list)   # このシートだけの冊は中身なしとして飛ばす
    given: list[str] = field(default_factory=list)    # 人が指定したファイル名（config/inputs.local.toml。core/inputspec.py）
    given_sheet: str = ""                             # 人が指定したシート名
    only: bool = False                                # 指定したファイルが無いとき、いつものファイルで代わりをしない

    def is_given(self, name: str) -> bool:
        return any(inputspec.match(name, p) for p in self.given)

    def matches(self, name: str) -> bool:
        """この入力のファイルか（指定か、いつものパターン）。"""
        return self.is_given(name) or any(_match(name, p) for p in self.patterns)

    def uses_given_sheet(self, name: str) -> bool:
        """指定したシートを読むファイルか。ファイルも指定してあるなら、そのファイルだけ。"""
        return bool(self.given_sheet) and (not self.given or self.is_given(name))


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
    zip_lines: list[str] = field(default_factory=list)  # zip を展開した・展開できなかった記録（core/unzip.py）
    empty: list[FileInfo] = field(default_factory=list)  # 0 バイトのファイル（読まない）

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
            lines.append(f"・未使用 {f.name}（どの入力の名前にも当たらない。config/sources.toml の patterns）")
        for f in self.ignored:
            lines.append(f"・無視リスト {f.name}（config/sources.toml の [ignore]）")
        for f in self.empty:
            lines.append(f"✗ 空のファイル {f.name}（0 バイト。取り直す）")
        lines += self.zip_lines
        return lines


def find_sheet(sheet_names: list[str], want: str) -> str | None:
    """シート名を探す。同じ名前が無ければ、全角半角・「_」・空白の違いだけのもの（JPX株価現在値 ＝ JPX株価_現在値）。"""
    if want in sheet_names:
        return want
    key = lambda s: re.sub(r"[\s_＿]", "", unicodedata.normalize("NFKC", str(s)))
    hit = [n for n in sheet_names if key(n) == key(want)]
    return hit[0] if len(hit) == 1 else None


def is_summary_book(sheet_names: list[str], summary_sheets: list[str] | None) -> bool:
    """読むシートが無く、控えのシート（summary_sheets）だけの冊か。シート名の一覧だけで決める（中身は読まない）。"""
    return bool(summary_sheets) and bool(sheet_names) and set(sheet_names) <= set(summary_sheets)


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
            join=list(v.get("join", [])),
            fallback=v.get("fallback"),
            summary_sheets=list(v.get("summary_sheets", [])),
        )
    for k, spec in inputspec.load(Path(path).parent).items():
        if k in sources:
            s = sources[k]
            s.given, s.given_sheet, s.only = list(spec.files), spec.sheet, spec.only
            if s.only:
                s.fallback = None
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
    if not raw.is_dir():
        raise MissingInputError(f"入力フォルダがありません: {raw}")
    from stoppred.core.unzip import unpack_dir
    zrep = unpack_dir(raw)                    # zip で届いたものは先に展開する（同じ zip は二度展開しない）
    if require_ready:
        ok, why = ready_state(raw, sources_path)
        if not ok:
            raise MissingInputError(f"まだ読めません（{why}）: {raw}")

    ignore_patterns = list(cfg.get("ignore", {}).get("patterns", []))
    all_files = sorted(p for p in raw.iterdir() if p.is_file()
                       and not p.name.startswith(".") and p.name not in _NOT_INPUT
                       and not _is_partial(p.name) and p.suffix.lower() != ".zip")
    infos = [FileInfo(p, md5_of(p), p.stat().st_size, p.stat().st_mtime) for p in all_files]
    empty = [f for f in infos if f.size == 0]               # 0 バイトは読まずに報告する（黙って飛ばさない）
    infos = [f for f in infos if f.size > 0]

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
    warnings: list[str] = [f"空のファイル（0 バイト）なので読まない: {f.name}" for f in empty]
    warnings += [x.lstrip("✗ ") for x in zrep.lines() if x.startswith("✗")]
    if zrep.waiting:
        warnings += [f"zip をまだ展開できない: {x}" for x in zrep.waiting]
    pins = read_pins(raw) if pins is None else dict(pins)
    # 人が指定したファイル（config/inputs.local.toml）が一番先。無視リスト・固定・いつものパターンより優先し、
    # 1冊に何枚もシートがあるときのために、同じファイルをいくつの入力に指定してもよい
    for k, s in sources.items():
        if not s.given:
            continue
        hits: list[FileInfo] = []
        for pat in s.given:
            hits += [f for f in unique if f not in hits and inputspec.match(f.name, pat)]
            if hits and not s.multi:
                break
        if not hits:
            warnings.append(f"{k}: 指定したファイル（{'・'.join(s.given)}）がフォルダに無い"
                            + ("（このファイルだけを使う設定なので、代わりは探さない）" if s.only else "（いつもの決まりで探す）"))
            continue
        used.update(f.path for f in hits)
        hits = dedupe(hits)
        if not s.multi and len(hits) > 1:
            candidates[k] = sorted(hits, key=lambda f: f.name)
            hits = [max(hits, key=lambda f: (f.mtime, f.name))]
        files[k] = sorted(hits, key=lambda f: f.name)
        warnings.append(f"{k}: 指定したファイルを使う（{'・'.join(f.name for f in files[k][:3])}"
                        + (f" ほか {len(files[k]) - 3} 本" if len(files[k]) > 3 else "") + "）")
    pinned: dict[str, FileInfo] = {}
    for k, name in pins.items():
        if k in files or (k in sources and sources[k].only):
            continue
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
        if k in files or s.only:
            continue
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
        extra = [fi for fi in unique if chosen and fi.path not in used and any(_match(fi.name, p) for p in s.join)]
        if extra:
            used.update(f.path for f in extra)
            chosen = chosen + dedupe(extra)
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
    zip_lines = zrep.lines() + [f"・zip {r.get('zip')} は展開済み（{len(r.get('extracted', []))} 本）"
                                for r in _zip_record(raw)]
    return Inventory(raw, sources, files, duplicates, unmatched, ignored, warnings, candidates,
                     zip_lines=list(dict.fromkeys(zip_lines)), empty=empty)


def _zip_record(raw: Path) -> list[dict]:
    from stoppred.core.unzip import _load_record
    return [v for v in _load_record(raw).values() if isinstance(v, dict)]
