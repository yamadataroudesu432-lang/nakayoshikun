"""ローダーの共通部分と一括読み込み（設計書 11.1）。

ローダーは論理名ごとに1つ（stoppred/loaders/<名前>.py の load(ctx, logical)）。
必ず contracts.LOADER_TABLES の形の表を返す。

  必須データ … ファイルが無ければ MissingInputError（終了コード1）、
               レイアウトが外れたら LayoutError（終了コード5）
  推奨データ … 無い・外れたら空の表で続け、warnings に書く（設計書 14.2）

predict --allow-missing（代用して予想する）のときは、必須データが無い・別の日・読めないときも止めず、
ctx.extra["substitutes"] に記録して代わりの扱い（config/source_info.toml の substitute）で続ける。
当日の4本値（quote_today）だけは空にできないので、JAX 全銘柄_ナイトと PTS から作る（loaders/substitute.py）。
"""
from __future__ import annotations

import importlib
import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from stoppred.contracts import (DateGateError, LOADER_TABLES, LayoutError, MissingInputError, SummaryBookError, empty_table,
                                validate_loader_table)
from stoppred.core.calendar import Calendar, to_date
from stoppred.core.discover import FileInfo, Inventory, Source, find_sheet, is_summary_book
from stoppred.core.io_utils import list_sheets, read_csv_raw, read_excel_raw
from stoppred.core.layout import (DEFAULT_LAYOUT_DIR, LayoutHistory, LayoutResult, LayoutSpec,
                                  apply_layout, load_layout)

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"

# 論理名 → 束ねた結果のキー（契約は pts_night/pts_day とも LOADER_TABLES["pts"]）
TABLE_OF: dict[str, str] = {
    "quote_today": "quote_today",
    "limit_master": "limit_master",
    "pts_night": "pts_night", "pts_day": "pts_day",
    "short_sale_jax_night": "short_sale", "short_sale_jax_day": "short_sale",
    "short_sale_jpx": "short_sale",
    "limit_hits": "limit_hits",
    "disclosure": "disclosure", "disclosure_tdnet": "disclosure",
    "halt": "jpx_events", "buyback": "jpx_events", "distribution": "jpx_events",
    "alert": "jpx_events", "listing": "jpx_events", "market_change": "jpx_events",
    "delisting": "jpx_events", "ex_rights": "jpx_events",
    "sector_index": "sector_index",
    "margin_balance": "margin", "lending_restriction": "margin",
    "labels_daily": "labels",
}

def contract_of(logical: str) -> str:
    key = TABLE_OF[logical]
    return "pts" if key in ("pts_night", "pts_day") else key


# 読む順（マスターを先に読み、コード存在率の検査に使う）
LOAD_ORDER = [
    "limit_master", "quote_today", "pts_night", "pts_day",
    "short_sale_jax_night", "short_sale_jax_day", "short_sale_jpx", "limit_hits",
    "disclosure", "disclosure_tdnet", "halt", "buyback", "distribution", "alert",
    "listing", "market_change", "delisting", "ex_rights",
    "sector_index", "margin_balance", "lending_restriction", "labels_daily",
]

# 単独では読まず、ほかのローダーが候補として読む論理名（check-layout では検査する）
SUB_SOURCES = ["limit_master_night"]

# 束ねた結果のキー（features が受け取る）
BUNDLE_KEYS = ["quote_today", "limit_master", "pts_night", "pts_day", "short_sale",
               "limit_hits", "disclosure", "jpx_events", "sector_index", "margin",
               "labels"]


def load_toml(name: str, config_dir: Path = CONFIG_DIR) -> dict[str, Any]:
    with open(Path(config_dir) / name, "rb") as f:
        return tomllib.load(f)


@dataclass
class LoadContext:
    target_date: date                 # 予想する日（data/raw/<この日>/）
    trade_date: date                  # 特徴量に使う相場日（前営業日）
    inventory: Inventory
    calendar: Calendar
    cfg: dict[str, Any]               # config/features.toml
    layout_dir: Path = DEFAULT_LAYOUT_DIR
    history: LayoutHistory | None = None
    known_codes: set[str] | None = None
    warnings: list[str] = field(default_factory=list)
    files: list[dict[str, Any]] = field(default_factory=list)
    gates: list[dict[str, Any]] = field(default_factory=list)
    layout_diffs: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    # -- 共通処理 -----------------------------------------------------------
    def source(self, logical: str) -> Source:
        return self.inventory.sources[logical]

    def layout(self, logical: str) -> LayoutSpec:
        return load_layout(self.source(logical).layout, self.layout_dir)

    def read_raw(self, fi: FileInfo, logical: str, sheet: str | None = None) -> pd.DataFrame:
        src = self.source(logical)
        suffix = fi.path.suffix.lower()
        if suffix == ".ods":
            try:
                import odf  # noqa: F401
            except ImportError as e:
                raise LayoutError(f"{fi.name}: .ods（LibreOffice）を読むには odfpy が要る"
                                  "（.venv の python -m pip install -e \".[ods]\"。または Excel で .xlsx に保存し直す）",
                                  file=fi.name, column=None) from e
        if suffix in (".xlsx", ".xlsm", ".xls", ".ods"):
            sh = sheet if sheet is not None else self.resolve_sheet(fi, src.sheet, src.summary_sheets)
            return read_excel_raw(fi.path, sh)
        df, _enc = read_csv_raw(fi.path, src.encodings)
        return df

    def resolve_sheet(self, fi: FileInfo, sheet: str | None, summary: list[str] | None = None) -> str | int:
        if sheet in (None, "*"):
            return 0
        names = list_sheets(fi.path)
        if sheet == "MMDD":
            want = self.trade_date.strftime("%m%d")
            if want in names:
                return want
            # 別の日のシートを読むと、答えの日の情報が混ざることがある（12/07 の zip は 1207 だけ）。読まずに止める（E10）
            raise DateGateError(f"{fi.name}: 相場日 {self.trade_date} のシート {want} が無い（あるのは {names}）",
                                file=fi.name)
        hit = find_sheet(names, sheet)
        if hit is not None:
            return hit
        if is_summary_book(names, summary):
            raise SummaryBookError(f"{fi.name}: 中身の無い冊（シート {names} だけ。分割保存のまとめか、1銘柄も取れなかった回）なので読まない",
                                   file=fi.name)
        raise LayoutError(f"{fi.name}: シート「{sheet}」が無い（あるのは {names}）",
                          file=fi.name, column=None)

    def apply(self, logical: str, raw: pd.DataFrame, fi: FileInfo, *,
              spec: LayoutSpec | None = None, check_rows: bool = True,
              check_known: bool = True, record: bool = True) -> LayoutResult:
        spec = spec or self.layout(logical)
        prev_rows = None
        if check_rows and self.history is not None:
            prev = self.history.prev(logical, before=self.target_date.isoformat())
            prev_rows = prev["rows"] if prev else None
        res = apply_layout(raw, spec, logical=logical, file=fi.name,
                           target_date=self.trade_date, prev_rows=prev_rows,
                           known_codes=self.known_codes if check_known else None,
                           min_known_ratio=float(self.cfg["gates"]["known_code_min"]))
        self.warnings.extend(res.warnings)
        self.files.append({"logical": logical, "path": str(fi.path), "name": fi.name,
                           "md5": fi.md5, "rows": int(len(res.df)),
                           "header_row": res.header_row, "fingerprint": res.fingerprint})
        if record and self.history is not None:
            diff = self.history.record(logical, self.target_date.isoformat(), res)
            if diff:
                self.layout_diffs.append(diff)
                self.warnings.append(f"[{logical}] レイアウトが前回から変わった（layout_diff.txt）")
        return res

    def gate(self, name: str, status: str, detail: str) -> None:
        self.gates.append({"name": name, "status": status, "detail": detail})

    # -- 代用（predict --allow-missing） ---------------------------------------
    @property
    def allow_missing(self) -> bool:
        return bool(self.extra.get("allow_missing"))

    def substitute(self, logical: str, reason: str) -> None:
        """必須データを代わりの扱いで済ませたことを残す（predict.json の data_quality・run.log・画面に出る）。"""
        from stoppred.core.readiness import substitute_text
        how = substitute_text(logical, self.layout_dir.parent)
        if logical == "quote_today":            # 何で作ったかは作ったあとに分かる（loaders/substitute.py build_quote）
            how = "手元の別のデータから代わりの4本値を作る"
        subs = self.extra.setdefault("substitutes", [])
        if any(x["logical"] == logical for x in subs):
            return
        subs.append({"logical": logical, "reason": reason, "how": how})
        self.warnings.append(f"[{logical}] 代用: {reason} → {how}")
        self.gate(f"substitute:{logical}", "warn", f"{reason} → {how}")

    def dropped(self, logical: str, reason: str = "") -> None:
        """推奨データを使わなかった（無い・別の日・読めない）。データの集まり具合の計算に使う。
        reason は「ファイルはあるのに使えなかった」わけ（画面の「足りないデータ」タブに出す）。"""
        lst = self.extra.setdefault("dropped", [])
        if logical not in lst:
            lst.append(logical)
        if reason:
            self.extra.setdefault("dropped_why", {}).setdefault(logical, reason)


def _can_sub(ctx: LoadContext, logical: str) -> bool:
    """必須が欠けたとき止めずに代わりで続けるか。当日の4本値は [substitute] quote_today（既定オン）でも続ける。"""
    return ctx.allow_missing or (logical == "quote_today" and bool(ctx.extra.get("quote_alt")))


def _call_loader(ctx: LoadContext, logical: str) -> pd.DataFrame | None:
    src = ctx.source(logical)
    use_fallback = (not ctx.inventory.get(logical) and src.fallback
                    and bool(ctx.inventory.get(src.fallback)))
    if not ctx.inventory.get(logical) and not use_fallback:
        if src.required and logical == "limit_master" and ctx.extra.get("labels_only"):
            # 答え合わせ（load_labels）だけならマスターは無くてよい。jpxquote の日付列で振り分ける
            ctx.warnings.append("[limit_master] ファイルなし（答え合わせのみなので jpxquote の日付列で判定）")
            return None
        if src.required:
            err = MissingInputError(f"必須ファイルがありません: {logical}（{src.patterns}）", logical=logical)
            if _can_sub(ctx, logical):
                ctx.extra.setdefault("sub_errors", {})[logical] = err
                ctx.substitute(logical, "ファイルなし")
                return None
            raise err
        ctx.warnings.append(f"[{logical}] ファイルなし（推奨データ。使わずに続行）")
        ctx.dropped(logical)
        return None
    mod = importlib.import_module(f"stoppred.loaders.{src.loader}")
    try:
        df = mod.load(ctx, logical)
    except DateGateError as e:
        if src.required and not _can_sub(ctx, logical):
            raise
        if src.required:
            ctx.extra.setdefault("sub_errors", {})[logical] = e
            ctx.substitute(logical, f"別の日のデータ（{e}）")
            return None
        ctx.warnings.append(f"[{logical}] 別の日のデータのため不使用: {e}")
        ctx.gate(f"date_gate:{logical}", "warn", str(e))
        ctx.dropped(logical, f"別の日のデータ（{e}）")
        return None
    except LayoutError as e:
        if src.required and not _can_sub(ctx, logical):
            raise
        if src.required:
            ctx.extra.setdefault("sub_errors", {})[logical] = e
            ctx.substitute(logical, f"読めない（{e}）")
            return None
        ctx.warnings.append(f"[{logical}] レイアウト不一致のため不使用: {e}")
        ctx.gate(f"layout:{logical}", "warn", str(e))
        ctx.dropped(logical, f"読めない（{e}）")
        return None
    except MissingInputError as e:          # 2倍値幅帯のマスター（E02）など
        if not (src.required and _can_sub(ctx, logical)):
            raise
        ctx.extra.setdefault("sub_errors", {})[logical] = e
        ctx.substitute(logical, f"使えない（{e}）")
        return None
    validate_loader_table(contract_of(logical), df)
    return df


def load_all(inventory: Inventory, target_date: date | str, *, calendar: Calendar | None = None,
             history: LayoutHistory | None = None, config_dir: Path = CONFIG_DIR,
             layout_dir: Path = DEFAULT_LAYOUT_DIR, only: list[str] | None = None,
             labels_only: bool = False, allow_missing: bool = False) -> tuple[dict[str, pd.DataFrame], LoadContext]:
    """data/raw/<target_date>/ の全論理名を読み、contracts の表に束ねて返す。
    allow_missing=True なら必須データが欠けても代用して続ける（predict --allow-missing）。"""
    cal = calendar or Calendar.load(Path(config_dir) / "holidays.csv")
    t = to_date(target_date)
    ctx = LoadContext(target_date=t, trade_date=cal.prev_business_day(t), inventory=inventory,
                      calendar=cal, cfg=load_toml("features.toml", config_dir),
                      layout_dir=Path(layout_dir), history=history)
    ctx.warnings.extend(inventory.warnings)
    ctx.extra["labels_only"] = labels_only
    ctx.extra["allow_missing"] = bool(allow_missing) and not labels_only
    if not labels_only:
        from stoppred.loaders.substitute import enabled
        ctx.extra["quote_alt"] = enabled(Path(config_dir).parent)

    parts: dict[str, list[pd.DataFrame]] = {}
    for logical in LOAD_ORDER:
        if logical not in inventory.sources:
            continue
        if only is not None and logical not in only:
            continue
        df = _call_loader(ctx, logical)
        if logical == "limit_master" and df is not None:
            ctx.known_codes = set(df["code"])
            ctx.extra["limit_master_df"] = df
        if df is not None:
            parts.setdefault(TABLE_OF[logical], []).append(df)
        # 予想側と答え側の jpxquote を振り分けた結果（quote_today ローダーが置く）
        if logical == "quote_today" and "labels_quote" in ctx.extra:
            parts.setdefault("labels", []).append(ctx.extra["labels_quote"])

    want_sub = ctx.allow_missing or ctx.extra.get("quote_alt")
    if want_sub and "quote_today" in inventory.sources and (only is None or "quote_today" in only) \
            and not any(d is not None and len(d) for d in parts.get("quote_today", [])):
        # 当日の4本値は空にできない。途中までの JPX株価・JPX株価の日足・JPXクオート（[substitute] quote_today）、
        # それでも足りない銘柄は JAX 全銘柄_ナイト（基準値段＝当日終値）と PTS の前日終値から作る（--allow-missing）
        from stoppred.loaders.substitute import build_quote
        q = build_quote(ctx, parts, use_jpx=bool(ctx.extra.get("quote_alt")), use_masters=ctx.allow_missing)
        if q is None:
            notes = "・".join(ctx.extra.get("sub_notes") or [])
            first = (ctx.extra.get("sub_errors") or {}).get("quote_today")
            if first is not None and not ctx.allow_missing:
                # 代わりも作れないなら、もとのわけ（ファイルなし・別の日・読めない）で止める
                first.args = (f"{first.args[0]}（代わりの4本値も作れない" + (f": {notes}" if notes else "") + "）",)
                raise first
            raise MissingInputError("当日の4本値（JPX株価・jpx 日報）が無く、代わりも作れない"
                                    "（JPX株価の日足・JPXクオート、または --allow-missing のとき JAX 全銘柄_ナイトか夜間PTS が要る）"
                                    + (f": {notes}" if notes else ""), logical="quote_today")
        validate_loader_table("quote_today", q)
        parts["quote_today"] = [q]
        sub = ctx.extra["quote_substitute"]
        if not any(x["logical"] == "quote_today" for x in ctx.extra.get("substitutes", [])):
            ctx.substitute("quote_today", "ファイルなし")
        for x in ctx.extra.get("substitutes", []):
            if x["logical"] == "quote_today":
                x["how"], x["keep"] = sub["how"], sub["keep"]

    out: dict[str, pd.DataFrame] = {}
    for key in BUNDLE_KEYS:
        cname = "pts" if key in ("pts_night", "pts_day") else key
        dfs = [d for d in parts.get(key, []) if d is not None and len(d)]
        out[key] = (pd.concat(dfs, ignore_index=True) if dfs else empty_table(LOADER_TABLES[cname]))
    return out, ctx
