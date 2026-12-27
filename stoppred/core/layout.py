"""レイアウト検証（設計書 14.1 の L1〜L7）。

入力ファイルは「列の位置」ではなく「列の名前と値の中身」で確かめてから使う。
外れたら LayoutError を投げる。必須データなら終了コード5で止めるか、推奨データなら
使わずに続けるかは呼び出し側（loaders/__init__.py）が決める。自動で推測して読むことはしない
（名前の違うファイルを中身で探す core/autosub.py も、見つけた後はここで同じ検証を通す）。

config/layouts/<名前>.toml の形:

    name = "quote_today"
    header_search_rows = 10        # L3: 先頭何行から見出し行を探すか
    max_bad_ratio = 0.01           # L4: 型・値域の外れがこれを超えたら停止
    min_rows = 1000                # L5: 絶対の下限（これ未満は停止）
    row_warn_ratio = 0.20          # L5: 前営業日比 ±20% で警告
    row_stop_ratio = 0.50          # L5: 前営業日の 50% 未満で停止
    date_window_days = 7           # L4: 日付列は対象日の前後7日以内

    [columns.code]
    aliases = ["コード", "銘柄コード"]
    type = "code"                  # code / price / number / int / str / datetime / bool
    required = true
    scale = 1                      # 単位換算（千円なら 1000）
    min = 0                        # 値域（省略可）
    check_date_window = false

    [[checks]]                     # L6: 値の検算
    kind = "diff_equals"           # a - b == c
    cols = ["close", "prev_close", "change"]
    tolerance = 0.5
    min_match = 0.90
"""
from __future__ import annotations

import hashlib
import json
import tomllib
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from stoppred.contracts import LayoutError
from stoppred.core.io_utils import normalize_code, to_datetime, to_number

DEFAULT_LAYOUT_DIR = Path(__file__).resolve().parents[2] / "config" / "layouts"
_TYPES = {"code", "price", "number", "int", "str", "datetime", "bool"}


# ---------------------------------------------------------------------------
# 定義
# ---------------------------------------------------------------------------
@dataclass
class ColumnSpec:
    name: str
    aliases: list[str]
    type: str = "str"
    required: bool = False
    scale: float = 1.0
    min: float | None = None
    max: float | None = None
    check_date_window: bool = False


_EMPTY = ("", "nan", "None", "-", "－", "―", "‐", "—")   # 「-」は値なし（信用残の前日比など）


@dataclass
class LayoutSpec:
    name: str
    columns: dict[str, ColumnSpec]
    header_search_rows: int = 10
    max_bad_ratio: float = 0.01
    min_rows: int = 0
    row_warn_ratio: float = 0.20
    row_stop_ratio: float = 0.50
    date_window_days: int = 7
    checks: list[dict[str, Any]] = field(default_factory=list)
    keep_extra: bool = False          # True なら対応の無い列も元の名前で残す
    skip_rows_after_header: int = 0   # 見出しの直後の英語見出し行など（JPX の xls）
    allow_empty_code: bool = False    # コードが空の行を外れに数えずに落とす（「該当なし」の1行など）
    unknown_codes_ok: int = 0         # 値幅表に無いコードがこの数までなら止めずに注意だけ出す（数件しか無い一覧で、率だけでは1銘柄で止まるため）

    @property
    def required_columns(self) -> list[str]:
        return [c.name for c in self.columns.values() if c.required]


def load_layout(name: str, layout_dir: str | Path = DEFAULT_LAYOUT_DIR) -> LayoutSpec:
    path = Path(layout_dir) / f"{name}.toml"
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    cols: dict[str, ColumnSpec] = {}
    for cname, c in raw.get("columns", {}).items():
        t = c.get("type", "str")
        if t not in _TYPES:
            raise ValueError(f"{path}: columns.{cname}.type={t} は使えない")
        cols[cname] = ColumnSpec(
            name=cname, aliases=list(c.get("aliases", [cname])), type=t,
            required=bool(c.get("required", False)), scale=float(c.get("scale", 1)),
            min=c.get("min"), max=c.get("max"),
            check_date_window=bool(c.get("check_date_window", False)))
    return LayoutSpec(
        name=raw.get("name", name), columns=cols,
        header_search_rows=int(raw.get("header_search_rows", 10)),
        max_bad_ratio=float(raw.get("max_bad_ratio", 0.01)),
        min_rows=int(raw.get("min_rows", 0)),
        row_warn_ratio=float(raw.get("row_warn_ratio", 0.20)),
        row_stop_ratio=float(raw.get("row_stop_ratio", 0.50)),
        date_window_days=int(raw.get("date_window_days", 7)),
        checks=list(raw.get("checks", [])),
        keep_extra=bool(raw.get("keep_extra", False)),
        skip_rows_after_header=int(raw.get("skip_rows_after_header", 0)),
        allow_empty_code=bool(raw.get("allow_empty_code", False)),
        unknown_codes_ok=int(raw.get("unknown_codes_ok", 0)),
    )


# ---------------------------------------------------------------------------
# 結果
# ---------------------------------------------------------------------------
@dataclass
class LayoutResult:
    df: pd.DataFrame
    header_row: int
    header: list[str]
    fingerprint: str
    mapping: dict[str, str]          # 内部名 → 元の列名
    warnings: list[str] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)


def norm_header(v: Any) -> str:
    """見出しの比較用: NFKC・空白/改行除去・小文字。"""
    s = unicodedata.normalize("NFKC", "" if v is None else str(v))
    return "".join(s.split()).lower()


def fingerprint_of(header: list[str]) -> str:
    """L7: 見出し行の並びのハッシュ。"""
    return hashlib.sha1("|".join(norm_header(h) for h in header).encode("utf-8")).hexdigest()[:16]


def _find_header(raw: pd.DataFrame, spec: LayoutSpec) -> tuple[int, dict[str, int]]:
    """L3: 先頭 N 行から、別名に当たる列が最も多い行を見出し行とする。"""
    alias_map: dict[str, str] = {}
    for c in spec.columns.values():
        for a in c.aliases:
            alias_map.setdefault(norm_header(a), c.name)
    best_row, best_map = -1, {}
    for i in range(min(spec.header_search_rows, len(raw))):
        cells = [norm_header(v) for v in raw.iloc[i].tolist()]
        found: dict[str, int] = {}
        # 別名の並び順を優先順位とする（先に書いた別名ほど優先）
        for c in spec.columns.values():
            for a in c.aliases:
                na = norm_header(a)
                if na in cells:
                    found[c.name] = cells.index(na)
                    break
        if len(found) > len(best_map):
            best_row, best_map = i, found
    return best_row, best_map


def apply_layout(raw: pd.DataFrame, spec: LayoutSpec, *, logical: str, file: str,
                 target_date: date | None = None, prev_rows: int | None = None,
                 known_codes: set[str] | None = None, min_known_ratio: float = 0.90) -> LayoutResult:
    """生の表（header=None・全セル文字列）に L1〜L6 をかけ、内部名の表を返す。"""
    def fail(msg: str, column: str | None = None) -> LayoutError:
        return LayoutError(f"[{logical}] {file}: {msg}", logical=logical, file=file, column=column)

    if raw is None or raw.empty:
        raise fail("表が空")

    # L3・L1・L2
    hrow, found = _find_header(raw, spec)
    if hrow < 0:
        raise fail(f"先頭{spec.header_search_rows}行に見出し行が見つからない（既知の列名が1つも無い）")
    missing = [c for c in spec.required_columns if c not in found]
    if missing:
        aliases = {c: spec.columns[c].aliases for c in missing}
        raise fail(f"必須列が無い {missing}（探した別名: {aliases}）", column=",".join(missing))
    header = [str(v) for v in raw.iloc[hrow].tolist()]
    body = raw.iloc[hrow + 1 + spec.skip_rows_after_header:].reset_index(drop=True)

    warnings: list[str] = []
    out: dict[str, pd.Series] = {}
    bad_counts: dict[str, int] = {}
    n = len(body)

    # 見出し行の繰り返し（分割ファイルの結合時など）を落とす
    if n and "code" in found:
        hdr_cell = norm_header(header[found["code"]])
        mask = body.iloc[:, found["code"]].map(norm_header) != hdr_cell
        body = body.loc[mask].reset_index(drop=True)
        n = len(body)

    window = None
    if target_date is not None:
        t = pd.Timestamp(target_date)
        window = (t - pd.Timedelta(days=spec.date_window_days),
                  t + pd.Timedelta(days=spec.date_window_days + 1))

    for cname, c in spec.columns.items():
        if cname not in found:
            continue
        s = body.iloc[:, found[cname]]
        nonempty = s.map(lambda v: str(v).strip() not in _EMPTY).astype(bool)
        if c.type == "code":
            conv = s.map(normalize_code)
            bad = (nonempty & conv.isna()).astype(bool)
            if not spec.allow_empty_code:
                bad |= ~nonempty                # コードの空も外れ
        elif c.type in ("price", "number", "int"):
            conv = s.map(to_number).astype(float) * c.scale
            bad = nonempty & conv.isna()
            if c.type == "price":
                bad |= nonempty & (conv <= 0)
            if c.min is not None:
                bad |= nonempty & (conv < c.min)
            if c.max is not None:
                bad |= nonempty & (conv > c.max)
        elif c.type == "datetime":
            conv = s.map(to_datetime)
            conv = pd.to_datetime(conv, errors="coerce")
            bad = nonempty & conv.isna()
            if c.check_date_window and window is not None:
                bad |= conv.notna() & ((conv < window[0]) | (conv >= window[1]))
        elif c.type == "bool":
            conv = s.map(lambda v: str(v).strip() not in ("", "0", "false", "False", "－", "-", "nan"))
            bad = pd.Series(False, index=s.index)
        else:
            conv = s.map(lambda v: unicodedata.normalize("NFKC", str(v)).strip())
            bad = pd.Series(False, index=s.index)
        out[cname] = conv
        bad_counts[cname] = int(bad.sum())

    df = pd.DataFrame(out)
    if spec.keep_extra:
        used = set(found.values())
        for j, h in enumerate(header):
            if j not in used and h and h not in df.columns:
                df[h] = body.iloc[:, j].values

    # L4: 外れ率
    for cname, k in bad_counts.items():
        if n and k / n > spec.max_bad_ratio:
            raise fail(f"列 {cname}（{header[found[cname]]}）の型・値域の外れが {k}/{n} 行"
                       f"（{k / n:.1%} > {spec.max_bad_ratio:.0%}）", column=cname)
        if k:
            warnings.append(f"[{logical}] 列 {cname} の外れ {k} 行を除外")
    if "code" in df.columns:
        df = df.loc[df["code"].notna()].reset_index(drop=True)

    # L5: 行数
    rows = len(df)
    if rows < spec.min_rows:
        raise fail(f"行数 {rows} が下限 {spec.min_rows} 未満（取得の途中切れ・分割の片方欠け？）")
    if prev_rows:
        ratio = rows / prev_rows
        if ratio < spec.row_stop_ratio:
            raise fail(f"行数 {rows} が前営業日 {prev_rows} の {ratio:.0%}（{spec.row_stop_ratio:.0%} 未満）")
        if spec.row_warn_ratio > 0 and abs(ratio - 1) > spec.row_warn_ratio:
            warnings.append(f"[{logical}] 行数 {rows} が前営業日 {prev_rows} の {ratio:.0%}")

    # L6: 値の検算
    stats: dict[str, Any] = {"rows": rows}
    for chk in spec.checks:
        kind = chk.get("kind")
        if kind == "diff_equals":
            a, b, c = chk["cols"]
            if not all(x in df.columns for x in (a, b, c)):
                continue
            sub = df[[a, b, c]].dropna()
            if len(sub) == 0:
                continue
            ok = (np.abs(sub[a] - sub[b] - sub[c]) <= float(chk.get("tolerance", 0.5))).mean()
            stats[f"check_{a}-{b}={c}"] = float(ok)
            if ok < float(chk.get("min_match", 0.90)):
                raise fail(f"検算 {a}-{b}={c} の一致率 {ok:.1%}（列の中身が別の列の可能性）", column=c)
        elif kind == "greater":
            a, b = chk["cols"]
            if a in df.columns and b in df.columns:
                sub = df[[a, b]].dropna()
                if len(sub):
                    ok = (sub[a] > sub[b]).mean()
                    stats[f"check_{a}>{b}"] = float(ok)
                    if ok < float(chk.get("min_match", 0.90)):
                        raise fail(f"検算 {a}>{b} の一致率 {ok:.1%}", column=a)
        else:
            raise ValueError(f"{spec.name}: 未知の checks.kind={kind}")
    if known_codes is not None and "code" in df.columns and rows:
        known = df["code"].isin(known_codes)
        ratio = known.mean()
        stats["known_code_ratio"] = float(ratio)
        if ratio < min_known_ratio:
            unknown = sorted(set(df.loc[~known, "code"]))
            if len(unknown) > spec.unknown_codes_ok:
                raise fail(f"コードがマスターに存在する率 {ratio:.1%}（{min_known_ratio:.0%} 未満。コード列の破損？）",
                           column="code")
            warnings.append(f"[{logical}] 値幅表に無い銘柄 {'・'.join(unknown)} がある（外国株など。予想の対象にならないので続ける）")

    mapping = {k: header[v] for k, v in found.items()}
    return LayoutResult(df, hrow, header, fingerprint_of(header), mapping, warnings, stats)


# ---------------------------------------------------------------------------
# L5・L7 の履歴
# ---------------------------------------------------------------------------
class LayoutHistory:
    """data/history/layouts.json に論理名ごとの最新の指紋・見出し・行数を持つ。"""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.data: dict[str, Any] = {}
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))

    def prev(self, logical: str, before: str | None = None) -> dict[str, Any] | None:
        """before（YYYY-MM-DD）より前の最新記録。"""
        recs = self.data.get(logical, [])
        if before:
            recs = [r for r in recs if r["date"] < before]
        return recs[-1] if recs else None

    def record(self, logical: str, date_str: str, result: LayoutResult) -> str | None:
        """記録して、前回と指紋が違えば差分テキストを返す。"""
        prev = self.prev(logical, before=date_str)
        recs = [r for r in self.data.get(logical, []) if r["date"] != date_str]
        recs.append({"date": date_str, "fingerprint": result.fingerprint,
                     "header": result.header, "rows": int(result.stats.get("rows", len(result.df)))})
        recs.sort(key=lambda r: r["date"])
        self.data[logical] = recs[-30:]
        if prev and prev["fingerprint"] != result.fingerprint:
            old, new = prev["header"], result.header
            lines = [f"[{logical}] 見出しが変わった（{prev['date']} → {date_str}）"]
            for h in old:
                if h not in new:
                    lines.append(f"  - {h}")
            for h in new:
                if h not in old:
                    lines.append(f"  + {h}")
            if set(old) == set(new):
                lines.append("  （列の並びだけが変わった）")
            return "\n".join(lines)
        return None

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
