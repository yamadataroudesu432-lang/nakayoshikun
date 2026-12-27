"""読み込みの土台: 文字コード判定・空行除去・証券コード正規化・数値/日付変換・md5。

ここで読む表は「見出し行を決める前の生の表」（header=None、全セル文字列）。
見出し行の決定と列名の対応は core/layout.py が行う。
"""
from __future__ import annotations

import hashlib
import os
import re
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable

import pandas as pd

DEFAULT_ENCODINGS = ("utf-8-sig", "cp932")
# 書き出す CSV の文字コード。BOM 付き UTF-8 にすると Excel（日本語 Windows）でダブルクリックしても漢字が化けない。
# BOM なしの UTF-8 は Excel が Shift_JIS と思って読むので化ける。CSV は必ず write_csv で書く（tests/test_encoding.py が見張る）
CSV_WRITE_ENCODING = "utf-8-sig"
EXCEL_EPOCH = datetime(1899, 12, 30)   # E17
_NULL_TOKENS = {"", "-", "－", "—", "―", "nan", "NaN", "None", "null", "NULL", "#N/A", "N/A"}


# ---------------------------------------------------------------------------
# ファイル
# ---------------------------------------------------------------------------
def md5_of(path: str | Path, chunk: int = 1 << 20) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def replace_retry(tmp: str | Path, dst: str | Path, *, tries: int = 10, wait: float = 0.2) -> None:
    """os.replace。Windows でウイルス対策・画面・ほかの予想がちょうど開いている瞬間（WinError 5・32）は、少し待ってやり直す。"""
    for i in range(tries):
        try:
            os.replace(tmp, dst)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(wait)


def write_csv(df: pd.DataFrame, path: str | Path, **kw) -> Path:
    """表を CSV に書く（UTF-8 BOM付き・index なし）。Excel で開いても文字化けしない。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    kw.setdefault("index", False)
    df.to_csv(p, encoding=CSV_WRITE_ENCODING, **kw)
    return p


def read_text_any(path: str | Path, encodings: Iterable[str] = DEFAULT_ENCODINGS) -> tuple[str, str]:
    """文字コードを順に試して読む（E07）。戻り値 (本文, 使った文字コード)。"""
    raw = Path(path).read_bytes()
    last: Exception | None = None
    # Excel の「Unicode テキスト」などの UTF-16（BOM つき、または NUL だらけ）は先に見分ける
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return raw.decode("utf-16"), "utf-16"
        except UnicodeDecodeError as e:
            last = e
    elif len(raw) >= 4 and raw[:200].count(b"\x00") > len(raw[:200]) // 4:
        for enc in ("utf-16-le", "utf-16-be"):
            try:
                return raw.decode(enc), enc
            except UnicodeDecodeError as e:
                last = e
    for enc in encodings:
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError as e:
            last = e
    raise UnicodeDecodeError("multi", raw[:1], 0, 1, f"どの文字コードでも読めない: {path} ({last})")


def read_csv_raw(path: str | Path, encodings: Iterable[str] = DEFAULT_ENCODINGS) -> tuple[pd.DataFrame, str]:
    """CSV を header=None・全列 str で読む。戻り値 (表, 文字コード)。

    行ごとに列数が違っても（先頭にメタ情報行がある等、E08）落とさずに最大列数へ揃える。
    """
    import csv
    import io
    text, enc = read_text_any(path, encodings)
    rows = list(csv.reader(io.StringIO(text), delimiter=sniff_delimiter(text)))
    width = max((len(r) for r in rows), default=0)
    rows = [r + [""] * (width - len(r)) for r in rows]
    df = pd.DataFrame(rows, dtype=object)
    return drop_empty_rows(df), enc


def sniff_delimiter(text: str) -> str:
    """区切り文字。タブ区切り（Excel の「テキスト（タブ区切り）」・.tsv）ならタブ、ほかはカンマ。
    先頭の数十行で、行ごとのタブの数がそろっていてカンマより多ければタブとみなす。"""
    lines = [ln for ln in text.splitlines()[:50] if ln.strip()]
    if not lines:
        return ","
    tabs = sum(ln.count("\t") for ln in lines)
    commas = sum(ln.count(",") for ln in lines)
    return "\t" if tabs > commas and tabs >= len(lines) // 2 else ","


def list_sheets(path: str | Path) -> list[str]:
    p = Path(path)
    if p.suffix.lower() == ".ods":
        return list(pd.ExcelFile(p, engine="odf").sheet_names)
    if p.suffix.lower() == ".xls":
        try:
            import xlrd
            return xlrd.open_workbook(str(p), on_demand=True).sheet_names()
        except Exception:
            pass   # 拡張子が .xls でも中身が xlsx のことがある
    import openpyxl
    wb = openpyxl.load_workbook(str(p), read_only=True)
    try:
        return list(wb.sheetnames)
    finally:
        wb.close()


def read_excel_raw(path: str | Path, sheet: str | int = 0) -> pd.DataFrame:
    """Excel を header=None で読む。セルは文字列に直し、日付型は ISO 文字列にする。"""
    p = Path(path)
    engine = None
    if p.suffix.lower() == ".xls":
        engine = "xlrd"
    elif p.suffix.lower() == ".ods":
        engine = "odf"                                   # LibreOffice の .ods（odfpy が要る）
    try:
        df = pd.read_excel(p, sheet_name=sheet, header=None, dtype=object, engine=engine)
    except Exception:
        if engine == "xlrd":   # 中身が xlsx の .xls
            df = pd.read_excel(p, sheet_name=sheet, header=None, dtype=object, engine="openpyxl")
        else:
            raise
    df = df.map(_cell_to_str)
    return drop_empty_rows(df)


def _cell_to_str(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        if pd.isna(v):
            return ""
        if v.is_integer():
            return str(int(v))
        return repr(v)
    if isinstance(v, (pd.Timestamp, datetime)):
        return v.isoformat(sep=" ")
    return str(v)


def drop_empty_rows(df: pd.DataFrame) -> pd.DataFrame:
    """全列が空の行を落とす（E18: LibreOffice 変換で 384 行に見えて実データ 34 件）。"""
    if df.empty:
        return df
    mask = df.apply(lambda col: col.map(lambda v: str(v).strip() not in ("", "nan", "None"))).any(axis=1)
    return df.loc[mask].reset_index(drop=True)


# ---------------------------------------------------------------------------
# 値
# ---------------------------------------------------------------------------
_CODE_RE = re.compile(r"^[0-9][0-9A-Z]{2}[0-9A-Z]$")


def normalize_code(v) -> str | None:
    """証券コードを4桁の文字列にする（E06）。数値に変換しない。

    - 全角→半角、前後空白除去、英字は大文字
    - "1301.0" → "1301"（Excel 由来）
    - 5桁で末尾が0なら4桁に（権利落ファイル。13010 → 1301、285A0 → 285A）
    - 4桁英数字にならなければ None
    """
    if v is None:
        return None
    s = unicodedata.normalize("NFKC", str(v)).strip().upper()
    if not s or s in _NULL_TOKENS:
        return None
    if re.fullmatch(r"\d+\.0+", s):
        s = s.split(".")[0]
    if len(s) == 5 and s.endswith("0"):
        s = s[:4]
    return s if _CODE_RE.match(s) else None


def is_valid_code(v) -> bool:
    return isinstance(v, str) and bool(_CODE_RE.match(v))


def to_number(v) -> float:
    """'1,234' '△12' '▲12' '+3.5' '12%' '－' を数値に。読めなければ NaN。"""
    if v is None:
        return float("nan")
    if isinstance(v, (int, float)):
        return float(v)
    s = unicodedata.normalize("NFKC", str(v)).strip()
    if s in _NULL_TOKENS:
        return float("nan")
    neg = False
    if s[:1] in ("△", "▲"):
        neg, s = True, s[1:]
    s = s.replace(",", "").replace("%", "").replace("円", "").strip()
    try:
        x = float(s)
    except ValueError:
        return float("nan")
    return -x if neg else x


def to_datetime(v, *, default_date: datetime | None = None) -> pd.Timestamp:
    """日付・日時を Timestamp に。Excel 日付シリアル（E17）、YYYYMMDD、YYYYMMDDhhmm、
    'YYYY/MM/DD hh:mm:ss'、時刻だけ（default_date と組み合わせる）に対応。"""
    if v is None:
        return pd.NaT
    if isinstance(v, (pd.Timestamp, datetime)):
        return pd.Timestamp(v)
    s = unicodedata.normalize("NFKC", str(v)).strip()
    if s in _NULL_TOKENS:
        return pd.NaT
    if re.fullmatch(r"\d{4,5}(\.\d+)?", s):        # Excel シリアル（1990〜2173年）
        x = float(s)
        if 30000 <= x <= 99999:
            return pd.Timestamp(EXCEL_EPOCH + timedelta(days=x))
    if re.fullmatch(r"\d{8}", s):
        return pd.to_datetime(s, format="%Y%m%d", errors="coerce")
    if re.fullmatch(r"\d{12}", s):
        return pd.to_datetime(s, format="%Y%m%d%H%M", errors="coerce")
    if re.fullmatch(r"\d{14}", s):
        return pd.to_datetime(s, format="%Y%m%d%H%M%S", errors="coerce")
    if re.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?", s):
        if default_date is None:
            return pd.NaT
        hh, mm, *ss = s.split(":")
        return pd.Timestamp(default_date).normalize() + pd.Timedelta(
            hours=int(hh), minutes=int(mm), seconds=int(ss[0]) if ss else 0)
    s = re.sub(r"\s*(JST|\+09:?00)$", "", s)        # 「2026-10-21 16:59:30 JST」（jindex の古い形式）
    m = re.match(r"^(\d{4}/\d{1,2}/\d{1,2})\s*[（(]", s)     # 「2026/12/22 （2026/11/18）」
    if m:
        s = m.group(1)
    m = re.fullmatch(r"(\d{4})年(\d{1,2})月(\d{1,2})日(.*)", s)
    if m:
        s = f"{m.group(1)}-{m.group(2)}-{m.group(3)} {m.group(4).strip()}".strip()
    return pd.to_datetime(s.replace("/", "-"), errors="coerce")


def nfkc(v) -> str:
    return unicodedata.normalize("NFKC", "" if v is None else str(v)).strip()
