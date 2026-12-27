"""★ 二人の約束（設計書 15.1・15.2）。

ローダー → 特徴量 → パターン の受け渡しに使う表の列定義と、
A（入力側）と B（判定・出力側）の境目になる型をここに集める。

変更のルール:
  - 片方だけで変えない。変えたら CONTRACT_VERSION を上げて相手に知らせる。
  - 列を足すのは版の MINOR を上げる。既存の列名・意味を変えるのは MAJOR を上げる。

列名はすべて本ツール内部の名前（英小文字のスネークケース）。入力ファイルの
列名（「前日終値」など）は config/layouts/*.toml の別名で吸収し、ここには書かない。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd

CONTRACT_VERSION = "1.0"

# ---------------------------------------------------------------------------
# 終了コード（設計書 10.4・14.2）。値はここが正。
# ---------------------------------------------------------------------------
EXIT_OK = 0
EXIT_MISSING_INPUT = 1     # 必須ファイルが無い・壊れている・まだ集め終わっていない
EXIT_DATE_GATE = 2         # 日付照合に失敗（別営業日のデータ）
EXIT_HOLIDAY = 3           # 休場日
EXIT_FEW_CANDIDATES = 4    # 候補が n 未満（出力はされる）… B が使う
EXIT_LAYOUT = 5            # 入力のレイアウト不一致
# 6 はファクトチェックの食い違い（stoppred/factcheck.py）
EXIT_BUSY = 7              # 同じ予想日・同じパターンがほかで動いている（core/runlock.py）。ticket では「見送る」


class StopPredError(Exception):
    """本ツールが意図して止めるときの例外。exit_code を持つ。"""

    exit_code: int = EXIT_MISSING_INPUT

    def __init__(self, message: str, *, logical: str | None = None,
                 file: str | None = None, column: str | None = None):
        super().__init__(message)
        self.logical = logical
        self.file = file
        self.column = column

    def to_status(self) -> dict[str, Any]:
        """status.json に書く形（writers/status.py が使う）。"""
        return {
            "exit_code": self.exit_code,
            "error": type(self).__name__,
            "message": str(self),
            "logical": self.logical,
            "file": self.file,
            "column": self.column,
        }


class MissingInputError(StopPredError):
    exit_code = EXIT_MISSING_INPUT


class DateGateError(StopPredError):
    exit_code = EXIT_DATE_GATE


class HolidayError(StopPredError):
    exit_code = EXIT_HOLIDAY


class LayoutError(StopPredError):
    exit_code = EXIT_LAYOUT


class SummaryBookError(LayoutError):
    """読むシートが無く、控えのシート（sources.toml の summary_sheets）だけの冊。
    抽出ロイド君の分割保存で、全部を分割01〜に書き終えたときの最後の冊（「N本に分割して保存」の1行だけ）や、
    1銘柄も取れなかった回（JPX株価情報［Message］だけ）。読む冊が足りなければ行数の検査（E05）で止まる。
    中身が無いだけで壊れてはいないので、黙って飛ばす（修復プロンプトも書かない）。"""


class UnreadableFileError(LayoutError):
    """ファイルそのものが開けない（途中で切れた Excel・文字コードが読めない CSV・Excel で開いたまま・読む権限が無い）。
    扱いはレイアウト不一致と同じ（推奨は使わずに続行・必須は代用するか止める）で、終了コードは 1（壊れている）。"""
    exit_code = EXIT_MISSING_INPUT


class SameDayLeakError(StopPredError):
    """E20: 検証で同じ日の値を特徴量と正解の両方に使った。"""
    exit_code = EXIT_MISSING_INPUT


# ---------------------------------------------------------------------------
# 列定義
# ---------------------------------------------------------------------------
# dtype: "code"（4桁英数字の文字列）/ "str" / "float" / "int" / "bool" / "datetime"
@dataclass(frozen=True)
class Col:
    name: str
    dtype: str
    nullable: bool = True
    desc: str = ""


def _cols(*cols: Col) -> tuple[Col, ...]:
    return cols


# 各ローダーが返す表（論理名 → 列）。ローダーはこの列を必ず持つ表を返す。
LOADER_TABLES: dict[str, tuple[Col, ...]] = {
    # JPX株価_現在値（2分割を結合済み）。1行1銘柄。価格は円、代金は円。
    "quote_today": _cols(
        Col("code", "code", False, "証券コード（文字列。285A など英字入りあり）"),
        Col("name", "str", True, "銘柄名"),
        Col("market", "str", True, "市場区分（JPXの表記のまま）"),
        Col("sector33", "str", True, "33業種名"),
        Col("prev_close", "float", True, "前日終値＝その日の基準値段"),
        Col("open", "float"), Col("high", "float"), Col("low", "float"),
        Col("close", "float", True, "現在値（大引け後は終値）"),
        Col("change", "float", True, "前日比"),
        Col("volume", "float", True, "売買高（株）"),
        Col("value", "float", True, "売買代金（円）"),
        Col("trade_date", "datetime", True, "相場日（ファイル内の日付。無ければ照合ゲートで決める）"),
    ),
    # jax 全銘柄_デイ。翌営業日の基準値段とストップ値段（拡大措置・権利落ち反映済み）。
    "limit_master": _cols(
        Col("code", "code", False), Col("name", "str"),
        Col("margin_class", "str", True, "L貸借 / S制度 / N対象外"),
        Col("lot_size", "float"),
        Col("base_px", "float", False, "翌営業日の基準値段（円）"),
        Col("max_px", "float", False, "翌営業日のストップ高値段"),
        Col("min_px", "float", False, "翌営業日のストップ安値段"),
    ),
    # Japannext PTS（夜間・日中で同じ形）。代金は円。
    "pts": _cols(
        Col("code", "code", False), Col("name", "str"),
        Col("open", "float"), Col("high", "float"), Col("low", "float"),
        Col("close", "float", True, "PTS終値"),
        Col("vwap", "float"),
        Col("value", "float", True, "PTS売買代金（円）"),
        Col("prev_close", "float", True, "PTS側の前日終値（＝東証終値）。無ければ NaN"),
        Col("section", "str", True, "prime / standard / growth など"),
        Col("stock_type", "str", True, "普通株 / ETF など"),
    ),
    # 空売り価格規制の抵触（JAXナイト・JAXデイ・JPX を縦に積む）。
    "short_sale": _cols(
        Col("code", "code", False),
        Col("trigger_time", "datetime", True, "抵触日時。08:20:00 は前日からの繰越"),
        Col("source", "str", False, "jax_night / jax_day / jpx"),
        Col("carried_over", "bool", False, "前日からの繰越（08:20:00）なら True"),
    ),
    # 適時開示。
    "disclosure": _cols(
        Col("code", "code", False),
        Col("disclosed_at", "datetime", True),
        Col("category", "str", True, "分類コード（2101〜2106 は ETF で読み込み時に捨てる）"),
        Col("title", "str", True),
    ),
    # 売買停止・自己株式立会外買付・立会外分売・注意喚起・新規上場・市場区分変更・
    # 上場廃止・権利落 を1つの「出来事」表にまとめる。
    "jpx_events": _cols(
        Col("code", "code", False),
        Col("event", "str", False,
            "halt / buyback / distribution / alert / listing / market_change / delisting / ex_rights"),
        Col("date", "datetime", True, "出来事の日付（上場日・実施日・停止開始など）"),
        Col("end_date", "datetime", True, "停止終了・再開日時（無ければ NaT）"),
        Col("text", "str", True, "理由・事由・目的など"),
    ),
    # jpx 制限値幅_該当銘柄（ストップ配分・連続日数）。
    "limit_hits": _cols(
        Col("code", "code", False),
        Col("date", "datetime", True),
        Col("direction", "str", True, "up / down（分からなければ空）"),
        Col("allocation", "bool", False, "ストップ配分なら True"),
        Col("consecutive_days", "float", True),
    ),
    # jindex 市場指数の 33業種分。
    "sector_index": _cols(
        Col("sector33", "str", False, "33業種名（quote_today.sector33 と同じ表記に直したもの）"),
        Col("change_pct", "float", False, "前日比率（%）"),
    ),
    # 信用残・貸借申込制限。1行1銘柄。
    "margin": _cols(
        Col("code", "code", False),
        Col("short_long_ratio", "float", True, "取組比率（％。JPX の表のまま、売残÷買残×100）"),
        Col("short_change", "float", True, "売残の前日比（株）"),
        Col("lending_restricted", "bool", False, "日証金の貸借申込制限あり"),
    ),
    # 答え合わせ用の当日4本値（jpxquote 大引け後 または jpx 日報）。
    "labels": _cols(
        Col("code", "code", False),
        Col("trade_date", "datetime", False, "結果の相場日"),
        Col("prev_close", "float", False, "前日終値＝基準値段"),
        Col("open", "float"), Col("high", "float"), Col("low", "float"),
        Col("close", "float", False),
    ),
}

# A → B の境目：特徴量の表（1行1銘柄、universe 外も含む。B は in_universe で絞る）。
FEATURE_COLUMNS: tuple[Col, ...] = _cols(
    # 識別
    Col("code", "code", False), Col("name", "str"), Col("market", "str"),
    Col("sector33", "str"),
    Col("in_universe", "bool", False, "対象銘柄なら True（設計書 2.4・v3.2・v3.5）"),
    Col("exclude_reason", "str", True, "対象外の理由（対象なら空文字）"),
    # 当日（予想の前営業日）の東証の値
    Col("today_base_px", "float", True, "当日の基準値段（＝jpxquote の前日終値）"),
    Col("open", "float"), Col("high", "float"), Col("low", "float"),
    Col("close", "float", True, "当日の東証終値"),
    Col("value", "float", True, "当日の東証売買代金（円）"),
    Col("today_stop_high", "float", True, "当日のストップ高値段"),
    Col("today_stop_low", "float", True, "当日のストップ安値段"),
    Col("closed_stop_high", "bool", False, "当日終値がストップ高（条件②・新E）"),
    Col("closed_stop_low", "bool", False, "当日終値がストップ安"),
    Col("touched_stop_high", "bool", False, "ザラ場でS高に触れたが終値は届かず"),
    Col("touched_stop_low", "bool", False, "ザラ場でS安に触れたが終値は届かず"),
    Col("allocation_high", "bool", False, "S高でストップ配分（v3.3）"),
    Col("allocation_low", "bool", False, "S安でストップ配分（v3.3）"),
    Col("limit_consecutive_days", "float", True, "制限値幅の連続日数"),
    # 予想する日（翌営業日）の値幅
    Col("base_px", "float", True, "翌営業日の基準値段（jax マスター優先）"),
    Col("stop_high", "float", True, "翌営業日のストップ高値段"),
    Col("stop_low", "float", True, "翌営業日のストップ安値段"),
    Col("limit_source", "str", False, "master / table"),
    Col("margin_class", "str"),
    # PTS と r
    Col("pts_session", "str", False, "night / day / none（v3.4: 夜間代金が閾値未満なら day）"),
    Col("pts_price", "float", True, "r に使った PTS 値段"),
    Col("pts_value", "float", True, "r に使ったセッションの PTS 売買代金（円）"),
    Col("pts_night_value", "float", True, "夜間 PTS 売買代金（円）。条件①③の代金判定はこれ"),
    Col("pts_traded", "bool", False, "PTS に約定あり（無ければ r=0・E14）"),
    Col("r_up", "float", False, "S高方向の r（ストップ到達で +1）"),
    Col("r_down", "float", False, "S安方向の r（ストップ到達で +1。符号反転済み）"),
    # 材料
    Col("material_good", "bool", False, "好材料あり"),
    Col("material_bad", "bool", False, "悪材料あり"),
    Col("material_text", "str", True, "材料の要約（理由文用。例: 好材料: 上方修正）"),
    Col("tob", "bool", False, "TOB 発表済み（v3.2 で除外）"),
    Col("halted", "bool", False, "売買停止中"),
    # 需給
    Col("short_sale_trigger", "bool", False, "空売り価格規制に抵触（条件④）"),
    Col("short_sale_time", "datetime", True, "抵触日時"),
    Col("short_sale_source", "str", True, "jax_night / jax_day / jpx"),
    Col("short_long_ratio", "float", True, "取組比率（新C。倍＝売残÷買残）"),
    Col("short_change", "float", True, "売残前日比（新C）"),
    Col("lending_restricted", "bool", False, "貸借申込制限（新D）"),
    # 業種
    Col("sector_change_pct", "float", True, "33業種指数の前日比率（新A）"),
    Col("sector_rank_up", "float", True, "前日比率の高い順の順位（1が最強）"),
    Col("sector_rank_down", "float", True, "前日比率の低い順の順位（1が最弱）"),
)

FEATURE_COLUMN_NAMES: tuple[str, ...] = tuple(c.name for c in FEATURE_COLUMNS)


@dataclass
class FeatureSet:
    """A が B に渡すもの。stoppred.features.build() の戻り値。"""

    target_date: str                 # 予想する日 YYYY-MM-DD
    trade_date: str                  # 特徴量に使った相場日（target_date の前営業日）
    table: pd.DataFrame              # FEATURE_COLUMNS の表
    warnings: list[str] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)
    # meta の約束したキー:
    #   files: list[dict(logical, path, md5, rows)]  … run.log 用
    #   gates: list[dict(name, status "ok"/"warn"/"fail", detail)]
    #   universe_count: int
    #   material_coverage: float（0〜1。適時開示の銘柄カバー率）
    #   material_incomplete: bool（カバー率が閾値未満）
    contract_version: str = CONTRACT_VERSION


# ---------------------------------------------------------------------------
# 検証
# ---------------------------------------------------------------------------
class ContractError(Exception):
    pass


def _check_dtype(s: pd.Series, dtype: str) -> bool:
    if dtype == "code":
        return s.map(lambda v: isinstance(v, str)).all()
    if dtype == "str":
        return s.map(lambda v: v is None or isinstance(v, str)
                     or (isinstance(v, float) and pd.isna(v))).all()
    if dtype in ("float", "int"):
        return pd.api.types.is_numeric_dtype(s) or s.isna().all()
    if dtype == "bool":
        return pd.api.types.is_bool_dtype(s)
    if dtype == "datetime":
        return pd.api.types.is_datetime64_any_dtype(s) or s.isna().all()
    raise ValueError(f"未知の dtype: {dtype}")


def validate(df: pd.DataFrame, cols: tuple[Col, ...], *, label: str = "") -> None:
    """列のそろい・型・非NULL を確かめる。外れたら ContractError。"""
    missing = [c.name for c in cols if c.name not in df.columns]
    if missing:
        raise ContractError(f"{label}: 列が足りない {missing}")
    for c in cols:
        s = df[c.name]
        if not c.nullable and s.isna().any():
            raise ContractError(f"{label}.{c.name}: NULL を含む")
        if len(s) and not _check_dtype(s.dropna() if c.dtype != "bool" else s, c.dtype):
            raise ContractError(f"{label}.{c.name}: 型が {c.dtype} でない")


def validate_loader_table(table: str, df: pd.DataFrame) -> None:
    """table は LOADER_TABLES のキー（pts_night / pts_day は "pts"）。"""
    key = "pts" if table in ("pts_night", "pts_day") else table
    validate(df, LOADER_TABLES[key], label=table)


def validate_features(df: pd.DataFrame) -> None:
    validate(df, FEATURE_COLUMNS, label="features")
    if df["code"].duplicated().any():
        raise ContractError("features: code が重複している")


def empty_table(cols: tuple[Col, ...]) -> pd.DataFrame:
    """列定義どおりの空の表（推奨データが無いときに使う）。"""
    data: dict[str, Any] = {}
    for c in cols:
        if c.dtype == "bool":
            data[c.name] = pd.Series([], dtype=bool)
        elif c.dtype in ("float", "int"):
            data[c.name] = pd.Series([], dtype=float)
        elif c.dtype == "datetime":
            data[c.name] = pd.Series([], dtype="datetime64[ns]")
        else:
            data[c.name] = pd.Series([], dtype=object)
    return pd.DataFrame(data)
