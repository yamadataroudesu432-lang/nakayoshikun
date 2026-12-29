"""ローダーの共通部分と一括読み込み（設計書 11.1）。

ローダーは論理名ごとに1つ（stoppred/loaders/<名前>.py の load(ctx, logical)）。
必ず contracts.LOADER_TABLES の形の表を返す。

  必須データ … ファイルが無ければ MissingInputError（終了コード1）、
               レイアウトが外れたら LayoutError（終了コード5）
  推奨データ … 無い・外れたら空の表で続け、warnings に書く（設計書 14.2）

predict --allow-missing（代用して予想する）のときは、必須データが無い・別の日・読めないときも止めず、
ctx.extra["substitutes"] に記録して代わりの扱い（config/source_info.toml の substitute）で続ける。
当日の4本値（quote_today）だけは空にできないので、JAX 全銘柄_ナイトと PTS から作る（loaders/substitute.py）。
値幅表（limit_master）は、--allow-missing が無くても東証の決まりで計算する（loaders/limit_calc.py）。
"""
from __future__ import annotations

import importlib
import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from stoppred.contracts import (DateGateError, LOADER_TABLES, LayoutError, MissingInputError, StopPredError,
                                SummaryBookError, UnreadableFileError, empty_table, validate_loader_table)
from stoppred.core.calendar import Calendar, to_date
from stoppred.core.discover import FileInfo, Inventory, Source, find_sheet, is_summary_book
from stoppred.core.inputspec import pick_sheet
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


def unreadable(path: Path, e: Exception, logical: str) -> UnreadableFileError:
    """開けなかったファイルの原因と対処を1文にする。"""
    path = Path(path)
    if isinstance(e, PermissionError):
        why = "開く権限が無い（Excel などで開いたままなら閉じる。閉じてもだめならファイルの権限を確かめる）"
    elif isinstance(e, UnicodeError):
        why = "どの文字コードでも読めない（途中で切れたか、CSV ではない中身。取り直す）"
    elif path.suffix.lower() in (".xlsx", ".xlsm", ".xls", ".ods"):
        why = "Excel として開けない（ダウンロードの途中で切れたか壊れている。取り直す）"
    else:
        why = "読めない（取り直す）"
    return UnreadableFileError(f"[{logical}] {path.name}: {why}［{type(e).__name__}］",
                               logical=logical, file=path.name)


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
        """1本を生の表で読む。ファイルそのものが開けないときは UnreadableFileError（1本壊れても全体を落とさない）。"""
        try:
            return self._read_raw(fi, logical, sheet)
        except StopPredError as e:
            e.logical = e.logical or logical            # 修復プロンプト（core/diagnose.py）が調べる論理名
            raise
        except Exception as e:  # noqa: BLE001  pandas・openpyxl・xlrd・csv・OS がそれぞれ別の例外を投げる
            raise unreadable(fi.path, e, logical) from e

    def sheets(self, fi: FileInfo, logical: str) -> list[str]:
        """シート名の一覧。開けないときは read_raw と同じ UnreadableFileError。"""
        try:
            return list_sheets(fi.path)
        except Exception as e:  # noqa: BLE001
            raise unreadable(fi.path, e, logical) from e

    def _read_raw(self, fi: FileInfo, logical: str, sheet: str | None = None) -> pd.DataFrame:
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
            if sheet is not None:
                sh = sheet
            elif src.uses_given_sheet(fi.name):
                sh = self.given_sheet(fi, src)
            else:
                sh = self.resolve_sheet(fi, src.sheet, src.summary_sheets)
            return read_excel_raw(fi.path, sh)
        df, _enc = read_csv_raw(fi.path, src.encodings)
        return df

    def given_sheet(self, fi: FileInfo, src: Source) -> str:
        """人が指定したシート（core/inputspec.py）。無ければ、ほかのシートで代わりをせずに LayoutError。"""
        names = list_sheets(fi.path)
        hit, why = pick_sheet(names, src.given_sheet, self.trade_date)
        if hit is not None:
            return hit
        if is_summary_book(names, src.summary_sheets):
            raise SummaryBookError(f"{fi.name}: 中身の無い冊（シート {names} だけ）なので読まない", file=fi.name)
        raise LayoutError(f"{fi.name}: {why}", file=fi.name, column=None)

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

    def substitute(self, logical: str, reason: str, *, how: str | None = None, **extra: Any) -> None:
        """必須データを代わりの扱いで済ませたことを残す（predict.json の data_quality・run.log・画面に出る）。
        how を渡すと何で代用したか（自動で見つけたファイルなど）。extra は keep・source_file・rows・auto。"""
        from stoppred.core.readiness import substitute_text
        if how is None:
            how = substitute_text(logical, self.layout_dir.parent)
            if logical == "quote_today":            # 何で作ったかは作ったあとに分かる（loaders/substitute.py build_quote）
                how = "手元の別のデータから代わりの4本値を作る"
        subs = self.extra.setdefault("substitutes", [])
        if any(x["logical"] == logical for x in subs):
            return
        subs.append({"logical": logical, "reason": reason, "how": how, **extra})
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
    """必須が欠けたとき止めずに代わりで続けるか。--allow-missing が無くても、[substitute] の設定で続けるものがある。"""
    if ctx.allow_missing or (logical == "quote_today" and ctx.extra.get("quote_alt")):
        return True
    if not ctx.extra.get("jax_alt"):
        return False
    # JAX が取れない日（[substitute] jax_missing、既定オン）: 値幅表は東証の決まりで計算する（loaders/limit_calc.py）。
    # JAX の空売り規制は、東証の確定分があるときだけ無しで続ける
    return logical == "limit_master" or (logical == "short_sale_jax_night"
                                         and bool(ctx.inventory.get("short_sale_jpx")))


def _calc_limits(ctx: LoadContext) -> bool:
    """値幅表が無く、計算で代用することにしたか。"""
    return any(x["logical"] == "limit_master" and not x.get("auto") for x in ctx.extra.get("substitutes", []))


def _call_loader(ctx: LoadContext, logical: str) -> pd.DataFrame | None:
    """ふつうに読む。無い・読めないときは、未使用のファイルの中身から代わりを探す（core/autosub.py・_auto）。"""
    ctx.extra["_auto_try"] = logical
    try:
        return _call_loader_plain(ctx, logical)
    finally:
        ctx.extra.pop("_auto_try", None)


def _fail(ctx: LoadContext, logical: str, why: str) -> pd.DataFrame | None:
    """読めなかったとき、代わりのファイルを自動で探して読む。読めたら表、無ければ None。"""
    if ctx.extra.get("_auto_try") != logical:
        return None
    ctx.extra.pop("_auto_try", None)            # 1つの論理名で1回だけ
    if ctx.source(logical).only:                # 「このファイルだけ」の指定。ほかのファイルで代わりをしない
        return None
    try:
        if logical == "pts_night":
            df = _night_board(ctx, why)
            if df is not None:
                return df
        return _auto(ctx, logical, why)
    except Exception as e:  # noqa: BLE001  探すのに失敗しても、ふつうの扱い（止める・代用・使わない）に戻すだけ
        ctx.warnings.append(f"[{logical}] 代わりのファイルを探せなかった: {type(e).__name__}: {e}")
        return None


def _call_loader_plain(ctx: LoadContext, logical: str) -> pd.DataFrame | None:
    src = ctx.source(logical)
    use_fallback = (not ctx.inventory.get(logical) and src.fallback
                    and bool(ctx.inventory.get(src.fallback)))
    if not ctx.inventory.get(logical) and not use_fallback:
        if src.required and logical == "limit_master" and ctx.extra.get("labels_only"):
            # 答え合わせ（load_labels）だけならマスターは無くてよい。jpxquote の日付列で振り分ける
            ctx.warnings.append("[limit_master] ファイルなし（答え合わせのみなので jpxquote の日付列で判定）")
            return None
        alt = _fail(ctx, logical, "ファイルなし")
        if alt is not None:
            return alt
        if src.required:
            err = MissingInputError(f"必須ファイルがありません: {logical}（{src.given or src.patterns}）", logical=logical)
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
        alt = _fail(ctx, logical, f"別の日のデータ（{e}）")
        if alt is not None:
            return alt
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
        alt = _fail(ctx, logical, f"読めない（{e}）")
        if alt is not None:
            return alt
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
        alt = _fail(ctx, logical, f"使えない（{e}）")
        if alt is not None:
            return alt
        if not (src.required and _can_sub(ctx, logical)):
            raise
        ctx.extra.setdefault("sub_errors", {})[logical] = e
        ctx.substitute(logical, f"使えない（{e}）")
        return None
    validate_loader_table(contract_of(logical), df)
    return df


# ---------------------------------------------------------------------------
# 未使用のファイルの中身から、足りない入力の代わりを探す（2026-12-14。core/autosub.py）
# ---------------------------------------------------------------------------
def _auto_specs(ctx: LoadContext, skip: list[str]) -> dict[str, LayoutSpec]:
    """見比べる入力のレイアウト（論理名 → LayoutSpec）。1回の読み込みで1度だけ作る。"""
    specs = ctx.extra.get("_auto_specs")
    if specs is None:
        specs = {}
        for k, src in ctx.inventory.sources.items():
            if k in skip:
                continue
            try:
                specs[k] = load_layout(src.layout, ctx.layout_dir)
            except (OSError, ValueError, tomllib.TOMLDecodeError):
                continue
        ctx.extra["_auto_specs"] = specs
    return specs


def _drop_stale_master(ctx: LoadContext, parts: dict) -> None:
    """値幅表を1本しか比べずに読んだ日（ナイトが無いなど）に、あとで日付の入ったデータが見つかって別の日の表と
    分かったとき: 使わずに計算で作る（[substitute] jax_missing）。それもできなければ止める。"""
    ref = ctx.extra.get("day_ref")
    dfs = [d for d in parts.get("limit_master", []) if d is not None and len(d)]
    if ref is None or not dfs or ctx.extra.get("labels_only"):
        return
    from stoppred.loaders.day_ref import master_day
    day = master_day(ctx, dfs[0], ref)
    if day == ctx.target_date:
        return
    name = next((f["name"] for f in ctx.files if f["logical"] in ("limit_master", "limit_master_night")), "値幅表")
    why = (f"{name} は" + (f"{day} の売買に使う値幅表" if day else "どの日の値幅表か分からない表")
           + f"で、予想日 {ctx.target_date} 用ではない（{ref.name} の終値と比べた）")
    if not _can_sub(ctx, "limit_master"):
        raise DateGateError(f"[limit_master] {why}", logical="limit_master", file=name)
    parts["limit_master"] = []
    ctx.substitute("limit_master", f"別の日のデータ（{why}）")


def _night_board(ctx: LoadContext, why: str) -> pd.DataFrame | None:
    """相場日の夜間PTS（FSA四本値_夜）がまだ公表されていないとき、取った時刻までの 相場情報_夜 で代用する。
    （FSA四本値_夜 は夜間取引が終わる翌朝6時より後に出るので、前の晩に集めると必ず前の日の分しか無い）"""
    from stoppred.core import autosub
    root = Path(ctx.extra.get("_root") or ctx.layout_dir.parent.parent)
    if ctx.extra.get("labels_only") or not autosub.settings(root)["auto_files"]:
        return None
    from stoppred.core.readiness import load_info
    from stoppred.loaders.day_ref import night_from_board
    got = night_from_board(ctx)
    if got is None:
        return None
    df, name = got
    validate_loader_table("pts", df)
    keep = float(load_info(root).get("pts_night", {}).get("keep_board", 1.0))
    ctx.substitute("pts_night", why, how=f"{name}（取った時刻までの夜間取引・{len(df):,} 銘柄。売買代金は見積もり）",
                   keep=keep, source_file=name, rows=int(len(df)), auto=True)
    return df


def _auto(ctx: LoadContext, logical: str, why: str) -> pd.DataFrame | None:
    from dataclasses import replace

    from stoppred.core import autosub
    root = Path(ctx.extra.get("_root") or ctx.layout_dir.parent.parent)
    cfg = ctx.extra.get("_auto_cfg")
    if cfg is None:
        cfg = ctx.extra["_auto_cfg"] = autosub.settings(root)
    if not cfg["auto_files"] or logical in cfg["skip"] or ctx.extra.get("labels_only"):
        return None
    inv = ctx.inventory
    used = ctx.extra.setdefault("auto_used", set())
    pool = [f for f in inv.unmatched if f.path not in used]
    if not pool:
        return None
    src = inv.sources[logical]
    peeks = autosub.scan(inv.raw_dir, [f.path for f in pool], encodings=src.encodings, max_mb=cfg["max_mb"])
    specs = _auto_specs(ctx, cfg["skip"])
    if logical not in specs:
        return None
    notes = ctx.extra.setdefault("auto_notes", {})
    cands = []
    for f in pool:
        sheets = peeks.get(f.name)
        if not sheets:
            continue
        if f.name not in notes:
            notes[f.name] = autosub.classify(f.name, sheets, specs)
        lg, sheet, sc, memo = notes[f.name]
        if lg == logical:
            bad = _auto_wrong_day(ctx, f, sheet)
            if bad:
                ctx.warnings.append(f"[{logical}] {f.name} は代わりに使わない: {bad}")
                continue
            cands.append((sc, f.mtime, f, sheet))
        elif lg is None and memo and logical in memo:
            ctx.warnings.append(f"[{logical}] {f.name} は代わりに使わない: {memo}")
    if not cands:
        return None
    cands.sort(key=lambda x: (x[0], x[1]), reverse=True)   # よく当たる方・新しい方から
    saved_files, saved_src = inv.files.get(logical), src
    saved_cand = inv.candidates.get(logical)
    for sc, _mt, fi, sheet in cands:
        sh = src.sheet
        if sheet and sh != "MMDD":
            sh = sheet
        inv.sources[logical] = replace(src, sheet=sh, multi=False, given=[], given_sheet="")
        inv.files[logical] = [fi]
        inv.candidates.pop(logical, None)
        nwarn = len(ctx.warnings)
        try:
            mod = importlib.import_module(f"stoppred.loaders.{src.loader}")
            df = mod.load(ctx, logical)
            validate_loader_table(contract_of(logical), df)
        except Exception as e:  # noqa: BLE001  検証に通らないものは使わない（次の候補へ）
            del ctx.warnings[nwarn:]
            ctx.warnings.append(f"[{logical}] {fi.name} の中身は{_label(ctx, logical)}に似ているが、検証に通らないので使わない: {e}")
            ctx.gate(f"autosub:{logical}", "warn", f"{fi.name}: 検証に通らない（{e}）")
            continue
        finally:
            inv.sources[logical] = saved_src
            if saved_cand is not None:
                inv.candidates[logical] = saved_cand
        if df is None or not len(df):
            inv.files[logical] = saved_files or []
            continue
        used.add(fi.path)
        inv.unmatched = [f for f in inv.unmatched if f.path != fi.path]
        rows = int(df["code"].nunique()) if "code" in df else int(len(df))
        from stoppred.core.readiness import load_info
        keep = float(load_info(root).get(logical, {}).get("keep_auto", cfg["auto_keep"]))
        how = (f"中身を調べて見つけた {fi.name}" + (f"［{sheet}］" if sheet else "")
               + f"（見出しの {sc:.0%} が当たり、検証に通った・{rows:,} 件）")
        ctx.extra.setdefault("dropped", [])
        if logical in ctx.extra["dropped"]:
            ctx.extra["dropped"].remove(logical)
        ctx.substitute(logical, why, how=how, keep=keep, source_file=fi.name, rows=rows, auto=True)
        ctx.gate(f"autosub:{logical}", "ok", f"{fi.name} を {logical} として使う（{why}）")
        return df
    inv.files[logical] = saved_files or []
    if not saved_files:
        inv.files.pop(logical, None)
    return None


def _auto_wrong_day(ctx: LoadContext, fi: FileInfo, sheet: str | None = None) -> str:
    from stoppred.core.autosub import wrong_day
    return wrong_day(fi.name, fi.mtime, ctx.trade_date, ctx.target_date, sheet)


def _label(ctx: LoadContext, logical: str) -> str:
    try:
        from stoppred.core.readiness import load_info
        return str(load_info(Path(ctx.extra.get("_root") or ctx.layout_dir.parent.parent))
                   .get(logical, {}).get("label") or logical)
    except Exception:  # noqa: BLE001
        return logical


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
    ctx.extra["_root"] = str(Path(config_dir).parent)
    ctx.extra["allow_missing"] = bool(allow_missing) and not labels_only
    if not labels_only:
        from stoppred.loaders import limit_calc
        from stoppred.loaders.substitute import enabled
        ctx.extra["quote_alt"] = enabled(Path(config_dir).parent)
        ctx.extra["jax_alt"] = limit_calc.enabled(Path(config_dir).parent)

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
        if logical == "quote_today" and df is not None and len(df):
            ctx.extra["day_prices"] = df[["code", "close", "prev_close"]]     # 日付の無い夜間PTSの照合（loaders/day_ref.py）
        if df is not None:
            parts.setdefault(TABLE_OF[logical], []).append(df)
        if logical == "quote_today" and df is not None and len(df) and _calc_limits(ctx):
            # このあとの照合（夜間PTS・日報・コード存在率）に使う仮の値幅表。拡大や権利落ちは全部読んでから
            ctx.extra["limit_master_df"] = limit_calc.compute(df)
            ctx.known_codes = set(ctx.extra["limit_master_df"]["code"])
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
                x["rows"] = int(len(q))

    _drop_stale_master(ctx, parts)
    if _calc_limits(ctx):
        m = limit_calc.fill(ctx, parts)
        if m is not None:
            validate_loader_table("limit_master", m)
            parts["limit_master"] = [m]

    out: dict[str, pd.DataFrame] = {}
    for key in BUNDLE_KEYS:
        cname = "pts" if key in ("pts_night", "pts_day") else key
        dfs = [d for d in parts.get(key, []) if d is not None and len(d)]
        out[key] = (pd.concat(dfs, ignore_index=True) if dfs else empty_table(LOADER_TABLES[cname]))
    return out, ctx
