"""入力ファイルの中身の判定と、別の AI に貼れば直せる「修復プロンプト」の書き出し。

    python -m stoppred diagnose --raw data/raw/2026-12-08              # フォルダの全ファイル
    python -m stoppred diagnose --file data/raw/2026-12-08/xxx.csv      # 1本だけ

悪いファイルが見つかると out/errors/<日付>/ に
    修復プロンプト_<ファイル名>.md   … そのまま ChatGPT などに貼る文（ファイル名・正しい形・問題の場所・抜粋・直し方）
    一覧.md                          … どのファイルが何で悪いかの一覧
を書く。良いファイルには何も書かない。

重くしないための作り:
  - predict / judge / check-layout が止まった・ファイルを捨てたときだけ、その論理名のファイルだけを調べる
    （diagnose_after_run）。うまく読めた日は何もしない（ファイルを読み直さない）。
  - ファイル名だけで論理名を当てる（discover と違い md5 を取らない）。
  - 抜粋は各問題 最大 SAMPLE_MAX 行、修復プロンプトにファイル全文を付けるのは小さいファイルだけ。
本番の判定（core/layout.py の apply_layout）は変えない。ここは「なぜ悪いか」を詳しく言うための読み直し。
"""
from __future__ import annotations

import csv
import difflib
import io
import json
import re
import tomllib
import unicodedata
import zipfile
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from stoppred.core.discover import COLLECT_FILE, COLLECT_JUDGE_FILE, Source, _match, find_sheet, is_summary_book, load_sources
from stoppred.core.io_utils import normalize_code, to_datetime, to_number
from stoppred.core.layout import LayoutSpec, _find_header, apply_layout, load_layout, norm_header

ROOT = Path(__file__).resolve().parents[2]
SAMPLE_MAX = 8              # 1つの問題に付ける抜粋の行数
FULL_TEXT_MAX_LINES = 200   # これ以下の小さいファイルは修復プロンプトに全文を付ける
FULL_TEXT_MAX_BYTES = 40_000
HEAD_LINES = 15             # 大きいファイルは先頭この行数だけ付ける
PROMPTS_PER_LOGICAL = 20    # 同じ論理名で悪いファイルが多いとき（JSON 4,500本など）に書くプロンプトの上限
_EMPTY = ("", "nan", "None", "-", "－", "―", "‐", "—")
_SKIP_NAMES = {"_READY", COLLECT_FILE, COLLECT_JUDGE_FILE}
_MOJIBAKE = re.compile(r"[縺繧繝譁蜷螟荳逕菴]{3,}|Ã.|ã[\x80-\xbf]|�")
_TYPE_TEXT = {"code": "証券コード（4桁。英字を含むことがある 例 1301・285A）", "price": "値段（0より大きい数）",
              "number": "数値（カンマ・△▲の負号可）", "int": "整数", "str": "文字列", "bool": "有無（空・0・- は無し）",
              "datetime": "日付・日時（YYYY/MM/DD・YYYY-MM-DD・YYYYMMDD など）"}


# ---------------------------------------------------------------------------
# 結果の形
# ---------------------------------------------------------------------------
@dataclass
class Problem:
    kind: str                     # encoding / empty / format / truncated / header / column / value / rows / check / sheet / json / mojibake
    severity: str                 # error（このままでは使えない）/ warn（使えるが一部を捨てる）
    message: str
    where: str = ""               # 「12行目 5列目（前日終値）」など
    samples: list[str] = field(default_factory=list)
    fix: str = ""                 # AI への直し方の指示
    fixable: bool = True          # False なら AI では直せない（取り直しが要る）


@dataclass
class Diagnosis:
    path: Path
    logical: str | None = None
    source: Source | None = None
    spec: LayoutSpec | None = None
    kind: str = ""                # csv / xlsx / xls / json / unknown
    encoding: str | None = None
    size: int = 0
    lines_total: int = 0
    header_row: int | None = None   # 何行目（1始まり）
    header: list[str] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    verdict: str = ""             # 本番と同じ検査（apply_layout）の結果
    text: str | None = None       # 全文（小さいときだけ。修復プロンプトに付ける）
    head: list[str] = field(default_factory=list)
    target_date: date | None = None
    trade_date: date | None = None

    @property
    def errors(self) -> list[Problem]:
        return [p for p in self.problems if p.severity == "error"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def add(self, *a, **kw) -> Problem:
        p = Problem(*a, **kw)
        self.problems.append(p)
        return p

    def summary(self) -> str:
        if self.ok and not self.problems:
            return f"✓ {self.path.name}"
        mark = "✗" if self.errors else "⚠"
        first = (self.errors or self.problems)[0]
        more = f" ほか{len(self.problems) - 1}件" if len(self.problems) > 1 else ""
        return f"{mark} {self.path.name}（{self.logical or '不明'}）: {first.message}{more}"


# ---------------------------------------------------------------------------
# 論理名・日付
# ---------------------------------------------------------------------------
def match_logical(name: str, sources: dict[str, Source]) -> str | None:
    """ファイル名だけで論理名を当てる（md5 は取らない）。"""
    for k, s in sources.items():
        if s.is_given(name):
            return k
    for k, s in sources.items():
        if any(_match(name, p) for p in s.patterns):
            return k
    return None


def _dates(target_date: date | str | None, raw_dir: Path | None, root: Path) -> tuple[date | None, date | None]:
    from stoppred.core.calendar import Calendar, to_date
    t = None
    if target_date is not None:
        t = to_date(target_date)
    elif raw_dir is not None and re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_dir.name):
        t = to_date(raw_dir.name)
    if t is None:
        return None, None
    try:
        cal = Calendar.load(root / "config" / "holidays.csv")
        return t, cal.prev_business_day(t)
    except Exception:  # noqa: BLE001  カレンダーが無くても診断は続ける
        return t, None


def _source_info(logical: str | None, root: Path) -> dict[str, Any]:
    if not logical:
        return {}
    try:
        with open(root / "config" / "source_info.toml", "rb") as f:
            return dict(tomllib.load(f).get(logical, {}))
    except (OSError, tomllib.TOMLDecodeError):
        return {}


# ---------------------------------------------------------------------------
# 1本の診断
# ---------------------------------------------------------------------------
def diagnose_file(path: str | Path, *, logical: str | None = None, root: str | Path = ROOT,
                  target_date: date | str | None = None, sources: dict[str, Source] | None = None) -> Diagnosis:
    path, root = Path(path), Path(root)
    if sources is None:
        sources, _ = load_sources(root / "config" / "sources.toml")
    logical = logical or match_logical(path.name, sources)
    d = Diagnosis(path=path, logical=logical, source=sources.get(logical) if logical else None)
    d.target_date, d.trade_date = _dates(target_date, path.parent, root)
    if d.source is not None:
        try:
            d.spec = load_layout(d.source.layout, root / "config" / "layouts")
            if d.source.multi:
                d.spec = replace(d.spec, min_rows=0)       # 分割の1本ずつでは行数の下限を見ない
        except (OSError, ValueError):
            d.spec = None
    try:
        raw = path.read_bytes()
    except OSError as e:
        d.add("format", "error", f"ファイルを開けない（{e}）", fix="", fixable=False)
        return d
    d.size = len(raw)
    if not raw.strip():
        d.add("empty", "error", "ファイルが空（0バイト、または空白だけ）",
              fix="中身が無いので直せない。取得し直す。", fixable=False)
        return d

    ext = path.suffix.lower()
    if logical is None:
        d.add("format", "warn", "ファイル名がどの入力（config/sources.toml の patterns）にも当たらない",
              fix="正しいファイル名に付け直す（取得元が付ける名前）。")
    if ext == ".json":
        _check_json(d, raw)
    elif ext in (".xlsx", ".xlsm", ".xls"):
        _check_excel(d, raw, ext)
    else:
        _check_csv(d, raw)
    return d


def _check_magic(d: Diagnosis, raw: bytes, ext: str) -> str:
    """中身の本当の形式。拡張子と違えば問題にする。"""
    head = raw[:512].lstrip()
    if raw[:4] == b"PK\x03\x04":
        real = "xlsx"
    elif raw[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        real = "xls"
    elif head[:1] in (b"{", b"["):
        real = "json"
    elif head[:15].lower().startswith((b"<!doctype", b"<html", b"<?xml", b"<head", b"<body")):
        real = "html"
    else:
        real = "text"
    want = {".xlsx": "xlsx", ".xlsm": "xlsx", ".xls": "xls", ".json": "json"}.get(ext, "text")
    if real == want or (want == "xls" and real == "xlsx"):      # 中身が xlsx の .xls は読める
        return real
    if real == "html":
        snippet = raw[:300].decode("utf-8", "replace").replace("\n", " ")
        d.add("format", "error", f"中身が HTML（Web ページ）になっている。拡張子は {ext} なのに、"
              "取得元のエラーページやログイン画面を保存した可能性が高い",
              where="ファイルの先頭", samples=[snippet],
              fix="この HTML の中に表（<table>）があれば、正しい形の表に書き直す。エラーページなら直せないので取得し直す。",
              fixable=False)
    else:
        d.add("format", "error", f"拡張子は {ext} だが、中身は {real} 形式",
              where="ファイルの先頭", samples=[repr(raw[:80])],
              fix=f"中身の形式（{real}）に合った拡張子で保存し直すか、正しい形式に変換する。")
    return real


def _decode(d: Diagnosis, raw: bytes, encodings: list[str]) -> str | None:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        d.add("encoding", "error", "文字コードが UTF-16（Excel の「Unicode テキスト」で保存した形）。読めるのは "
              + "・".join(encodings), where="ファイルの先頭（BOM）",
              fix="UTF-8（BOM 付き）で保存し直す。区切りがタブならカンマに直す。")
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            return None
    best: tuple[int, str, UnicodeDecodeError] | None = None
    utf8_fail: int | None = None
    for enc in encodings:
        try:
            text = raw.decode(enc)
            d.encoding = enc
            if utf8_fail is not None and any(b >= 0x80 for b in raw[:utf8_fail]):
                _mixed_encoding(d, raw, utf8_fail, enc)
            return text
        except UnicodeDecodeError as e:
            start = e.start + (3 if enc.lower().replace("_", "-") == "utf-8-sig" and raw[:3] == b"\xef\xbb\xbf" else 0)
            if enc.replace("-", "").lower().startswith("utf8"):
                utf8_fail = start
            if best is None or start > best[0]:
                best = (start, enc, e)
    assert best is not None
    if utf8_fail is not None and any(b >= 0x80 for b in raw[:utf8_fail]):
        other = next((e for e in encodings if not e.replace("-", "").lower().startswith("utf8")), "cp932")
        _mixed_encoding(d, raw, utf8_fail, other, readable=False)
        d.encoding = "utf-8（途中に別の文字コードの行が混ざる）"
        return raw.decode("utf-8-sig", "replace")
    pos, enc, err = best
    line = raw.count(b"\n", 0, pos) + 1
    col = pos - (raw.rfind(b"\n", 0, pos) + 1) + 1
    ls, le = raw.rfind(b"\n", 0, pos) + 1, raw.find(b"\n", pos)
    snippet = raw[ls: le if le >= 0 else len(raw)].decode(enc, "replace")
    d.add("encoding", "error",
          f"文字コードが読めない（{'・'.join(encodings)} のどれでも読めない）。"
          f"{enc} で読むと {pos} バイト目に読めないバイト {raw[pos:pos + 4].hex(' ')} がある",
          where=f"{line}行目 {col}バイト目あたり", samples=[f"{line}: {snippet}"],
          fix="文字コードが混ざっている（途中から別の文字コードの行が足された）か、壊れたバイトが入っている。"
              "� になっている文字を前後の文脈から正しい文字に直し、全体を UTF-8（BOM 付き）にそろえる。"
              "直せない文字は推測で埋めず、行番号を報告する。")
    d.encoding = enc + "（読めないバイトを � に置き換え）"
    return raw.decode(enc, "replace")


def _mixed_encoding(d: Diagnosis, raw: bytes, pos: int, enc: str, *, readable: bool = True) -> None:
    """前半は UTF-8 として読めるのに途中から読めない＝別の文字コードの行が混ざっている。
    本番は丸ごと {enc} で読むので、UTF-8 だった前半の日本語が化ける。"""
    line = raw.count(b"\n", 0, pos) + 1
    ls, le = raw.rfind(b"\n", 0, pos) + 1, raw.find(b"\n", pos)
    seg = raw[ls: le if le >= 0 else len(raw)]
    d.add("encoding", "error",
          f"文字コードが混ざっている。{line - 1}行目までは UTF-8 なのに、{line}行目から UTF-8 ではない文字"
          f"（{raw[pos:pos + 2].hex(' ')}。Shift_JIS らしい）がある。"
          + (f"全体を {enc} として読むので、UTF-8 の部分が文字化けする" if readable
             else "このままではどの文字コードでも読めない"),
          where=f"{line}行目（{pos} バイト目）",
          samples=[f"{line}（{enc} として）: {seg.decode(enc, 'replace')[:160]}",
                   f"{line}（UTF-8 として）: {seg.decode('utf-8', 'replace')[:160]}"],
          fix="文字コードを UTF-8（BOM 付き）にそろえる。Shift_JIS の行は Shift_JIS として読み直した文字に置き換える。")


def _text_lines_info(d: Diagnosis, text: str) -> None:
    lines = text.splitlines()
    d.lines_total = len(lines)
    if len(lines) <= FULL_TEXT_MAX_LINES and len(text.encode("utf-8")) <= FULL_TEXT_MAX_BYTES:
        d.text = text
    d.head = lines[:HEAD_LINES]
    if "\x00" in text:
        n = next(i for i, ln in enumerate(lines, 1) if "\x00" in ln)
        d.add("format", "error", "中身に NUL 文字（\\x00）がある。書き込み途中で壊れたか、テキストではない",
              where=f"{n}行目から", fix="NUL 文字を取り除く。行が途中で切れていたら直せないので取得し直す。",
              fixable=False)
    bad = [(i, ln) for i, ln in enumerate(lines, 1) if _MOJIBAKE.search(ln)]
    if bad and not any(p.kind == "encoding" for p in d.problems):
        d.add("mojibake", "warn" if len(bad) < 3 else "error",
              f"文字化けらしい文字（縺・繧・Ã・� など）が {len(bad)} 行にある（UTF-8 を Shift_JIS として"
              "保存し直した・その逆などで化けた）",
              where="、".join(f"{i}行目" for i, _ in bad[:SAMPLE_MAX]),
              samples=[f"{i}: {ln[:160]}" for i, ln in bad[:SAMPLE_MAX]],
              fix="化けた文字列を元の日本語に戻す（UTF-8 のバイトを Shift_JIS として読んだ化け方なら、"
                  "Shift_JIS で書き戻して UTF-8 として読み直すと戻る）。戻せない所は推測で埋めず報告する。")


# -- CSV ---------------------------------------------------------------------
def _check_csv(d: Diagnosis, raw: bytes) -> None:
    d.kind = "csv"
    real = _check_magic(d, raw, d.path.suffix.lower())
    if real in ("xlsx", "xls", "html"):
        return
    encs = list(d.source.encodings) if d.source else ["utf-8-sig", "cp932"]
    text = _decode(d, raw, encs)
    if text is None:
        return
    _text_lines_info(d, text)

    rows: list[list[str]] = []
    linenos: list[int] = []
    reader = csv.reader(io.StringIO(text))
    start = 1
    try:
        for r in reader:
            rows.append(r)
            linenos.append(start)
            start = reader.line_num + 1
    except csv.Error as e:
        d.add("format", "error", f"CSV として読めない（{e}）", where=f"{reader.line_num}行目",
              fix="引用符（\"）の閉じ忘れ・余計な引用符を直す。")
    # 引用符の閉じ忘れ: 1つの値に改行が入ったまま最後まで行ってしまう
    for r, ln in zip(rows, linenos):
        if any("\n" in v for v in r) and any(v.count("\n") > 3 for v in r):
            d.add("format", "error", "引用符（\"）が閉じていない。ここから後ろが1つの値として読まれてしまう",
                  where=f"{ln}行目", samples=[f"{ln}: {text.splitlines()[ln - 1][:160]}"],
                  fix="この行の引用符を閉じる（または余計な \" を消す）。")
            break
    if not text.endswith(("\n", "\r")) and len(rows) >= 2:
        last, prev = rows[-1], rows[-2]
        if len([v for v in last if v.strip()]) < len([v for v in prev if v.strip()]):
            d.add("truncated", "error", "最後の行が途中で切れている（改行で終わっておらず、列も足りない）。"
                  "ダウンロード・コピーが途中で止まった可能性が高い",
                  where=f"{linenos[-1]}行目（最終行）", samples=[f"{linenos[-1]}: {','.join(last)}"],
                  fix="最後の行を消す（値を推測で埋めない）。ファイルの後ろが足りないので、全部要るなら取得し直す。",
                  fixable=False)
    # 区切り文字: 見出しらしい行が1列しかなく、タブやセミコロンが入っている
    first = next((r for r in rows if any(v.strip() for v in r)), [])
    if len(first) == 1 and ("\t" in first[0] or ";" in first[0]):
        sep = "タブ" if "\t" in first[0] else "セミコロン（;）"
        d.add("format", "error", f"区切り文字が {sep} になっている（カンマ区切りの CSV が要る）",
              where=f"{linenos[0]}行目", samples=[first[0][:160]],
              fix=f"{sep} 区切りをカンマ区切りに直す（値の中にカンマがあれば \"…\" で囲む）。")
    width = max(map(len, rows), default=0)            # 1回だけ数える（行ごとに数えると行数の2乗の時間がかかる）
    df = pd.DataFrame([r + [""] * (width - len(r)) for r in rows], dtype=object)
    _check_table(d, df, linenos, unit="行目")


# -- Excel -------------------------------------------------------------------
def _check_excel(d: Diagnosis, raw: bytes, ext: str) -> None:
    d.kind = ext.lstrip(".")
    real = _check_magic(d, raw, ext)
    if real == "text":
        d.errors[-1].fix = ("中身は CSV などのテキスト。拡張子を .csv にするか、Excel で開いて "
                            f"{ext} 形式で保存し直す。")
        return
    if real != "xlsx" and real != "xls":
        return
    if real == "xlsx":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                bad = z.testzip()
            if bad:
                d.add("truncated", "error", f"Excel ファイルの中の {bad} が壊れている",
                      fix="直せないので取得し直す。", fixable=False)
                return
        except zipfile.BadZipFile as e:
            d.add("truncated", "error", f"Excel（xlsx）として開けない（{e}）。保存・ダウンロードが途中で切れた可能性が高い"
                  f"（大きさ {len(raw):,} バイト）", fix="直せないので取得し直す。", fixable=False)
            return
    from stoppred.core.io_utils import _cell_to_str, list_sheets
    try:
        names = list_sheets(d.path)
    except Exception as e:  # noqa: BLE001
        d.add("truncated", "error", f"Excel を開けない（{type(e).__name__}: {e}）",
              fix="直せないので取得し直す。", fixable=False)
        return
    want = d.source.sheet if d.source else None
    sheet: str | int = 0
    if d.source is not None and d.source.uses_given_sheet(d.path.name):
        from stoppred.core.inputspec import pick_sheet
        hit, why = pick_sheet(names, d.source.given_sheet, d.trade_date)
        if hit is None:
            d.add("sheet", "error", why, fix="メイン画面の「設定」→「使うファイル」でシート名を直す。", fixable=False)
            return
        sheet = hit
    elif want == "MMDD":
        mmdd = d.trade_date.strftime("%m%d") if d.trade_date else None
        if mmdd and mmdd in names:
            sheet = mmdd
        elif mmdd:
            d.add("sheet", "error", f"相場日 {d.trade_date} のシート「{mmdd}」が無い（あるのは {names}）。"
                  "別の日のファイルを置いた可能性が高い",
                  fix="別の日のデータなので AI では直せない。相場日のファイルを取得し直す。", fixable=False)
            return
    elif want and want != "*":
        if find_sheet(names, want) is not None:
            sheet = find_sheet(names, want)
        elif d.source is not None and is_summary_book(names, d.source.summary_sheets):
            d.verdict = (f"中身の無い冊（シート {names} だけ）。分割保存のまとめ（中身は分割01〜の冊）か、"
                         "1銘柄も取れなかった回。仲良し君はこの冊を読まずに飛ばす（ファイルとしての問題はない）")
            return
        else:
            near = difflib.get_close_matches(want, names, n=1)
            d.add("sheet", "error", f"シート「{want}」が無い（あるのは {names}）",
                  fix=f"シート名を「{want}」に直す" + (f"（「{near[0]}」がそれらしい）" if near else "") + "。")
            return
    try:
        engine = "xlrd" if real == "xls" else "openpyxl"
        df = pd.read_excel(d.path, sheet_name=sheet, header=None, dtype=object, engine=engine)
    except Exception as e:  # noqa: BLE001
        d.add("truncated", "error", f"シートを読めない（{type(e).__name__}: {e}）",
              fix="直せないので取得し直す。", fixable=False)
        return
    df = df.map(_cell_to_str)
    d.lines_total = len(df)
    lines = [",".join(_csv_cell(v) for v in r) for r in df.values.tolist()]
    d.head = lines[:HEAD_LINES]
    if len(lines) <= FULL_TEXT_MAX_LINES:
        d.text = "\n".join(lines)
    d.encoding = f"（Excel・シート「{sheet if isinstance(sheet, str) else names[0]}」）"
    _check_table(d, df, [i + 1 for i in range(len(df))], unit="行目（Excel の行番号）")


def _csv_cell(v: str) -> str:
    return f'"{v}"' if any(c in v for c in ',"\n') else v


# -- 表の中身（見出し・列・値・行数・検算） ------------------------------------
def _check_table(d: Diagnosis, df: pd.DataFrame, linenos: list[int], *, unit: str) -> None:
    if d.spec is None:
        return
    spec = d.spec
    keep = df.apply(lambda c: c.map(lambda v: str(v).strip() not in ("", "nan", "None"))).any(axis=1) \
        if not df.empty else pd.Series(dtype=bool)
    df = df.loc[keep].reset_index(drop=True) if len(df) else df
    linenos = [ln for ln, k in zip(linenos, keep.tolist()) if k] if len(keep) else []
    if df.empty:
        d.add("empty", "error", "表に1行も中身が無い", fix="中身が無いので直せない。取得し直す。", fixable=False)
        return

    # 本番と同じ検査（止まる理由をそのまま載せる）
    try:
        apply_layout(df, spec, logical=d.logical or spec.name, file=d.path.name, target_date=d.trade_date)
        d.verdict = "本番と同じ検査: 通る"
    except Exception as e:  # noqa: BLE001
        d.verdict = f"本番と同じ検査: 止まる — {e}"

    hrow, found = _find_header(df, spec)
    if hrow < 0:
        d.add("header", "error",
              f"先頭{spec.header_search_rows}行に見出し行が無い（知っている列名が1つも無い）",
              where=f"先頭{spec.header_search_rows}行",
              samples=[f"{linenos[i]}: {','.join(map(str, df.iloc[i].tolist()))[:160]}"
                       for i in range(min(5, len(df)))],
              fix="先頭に見出し行を1行足す（列名は下の「正しい形」の表の「見出しに使える名前」の最初のもの）。"
                  "どの列が何かは値の中身（コードは4桁、値段は数など）から判断する。")
        return
    d.header_row = linenos[hrow]
    d.header = [str(v) for v in df.iloc[hrow].tolist()]
    missing = [c for c in spec.required_columns if c not in found]
    for cname in missing:
        c = spec.columns[cname]
        used = set(found.values())
        score = {h: max(difflib.SequenceMatcher(None, norm_header(a), norm_header(h)).ratio() for a in c.aliases)
                 for j, h in enumerate(d.header) if j not in used and str(h).strip()}
        near = [h for h, r in sorted(score.items(), key=lambda x: -x[1]) if r >= 0.5][:2]
        hint = f"。似た見出し（これの名前違いかも）: {near}" if near else ""
        d.add("column", "error", f"必須の列「{c.aliases[0]}」（{cname}）が無い。使える名前: {c.aliases}{hint}",
              where=f"見出し行（{d.header_row}{unit}）", samples=[",".join(d.header)[:200]],
              fix=f"見出しを「{c.aliases[0]}」に直す。列そのものが無いなら、値を推測で作らず「無い」と報告する。")

    body = df.iloc[hrow + 1 + spec.skip_rows_after_header:]
    blines = linenos[hrow + 1 + spec.skip_rows_after_header:]
    width = len([h for h in d.header if str(h).strip()])
    ragged = [(ln, r) for ln, r in zip(blines, body.values.tolist())
              if len([v for v in r if str(v).strip()]) > width]
    if ragged:
        d.add("format", "warn" if len(ragged) < 3 else "error",
              f"見出しより値の多い行が {len(ragged)} 行ある（値の中のカンマを \"…\" で囲んでいない・列がずれた）",
              where="、".join(f"{ln}{unit}" for ln, _ in ragged[:SAMPLE_MAX]),
              samples=[f"{ln}: {','.join(map(str, r))[:160]}" for ln, r in ragged[:SAMPLE_MAX]],
              fix="列がずれた行を見出しにそろえる（カンマを含む値は \"…\" で囲む）。")

    n = len(body)
    window = None
    if d.trade_date is not None:
        t = pd.Timestamp(d.trade_date)
        window = (t - pd.Timedelta(days=spec.date_window_days), t + pd.Timedelta(days=spec.date_window_days + 1))
    for cname, j in found.items():
        c = spec.columns[cname]
        bad: list[tuple[int, str, str]] = []
        for ln, v in zip(blines, body.iloc[:, j].tolist()):
            s = str(v).strip()
            if s in _EMPTY:
                if c.type == "code" and not spec.allow_empty_code and norm_header(s) != norm_header(d.header[j]):
                    bad.append((ln, s, "空"))
                continue
            if c.type == "code":
                if norm_header(s) == norm_header(d.header[j]):      # 見出しの繰り返し
                    continue
                if normalize_code(s) is None:
                    bad.append((ln, s, "証券コードの形ではない"))
            elif c.type in ("price", "number", "int"):
                x = to_number(s)
                if x != x:
                    bad.append((ln, s, "数として読めない"))
                    continue
                x *= c.scale
                if c.type == "price" and x <= 0:
                    bad.append((ln, s, "値段が0以下"))
                elif c.min is not None and x < c.min:
                    bad.append((ln, s, f"{c.min} より小さい"))
                elif c.max is not None and x > c.max:
                    bad.append((ln, s, f"{c.max} より大きい"))
            elif c.type == "datetime":
                ts = pd.to_datetime(to_datetime(s), errors="coerce")
                if pd.isna(ts):
                    bad.append((ln, s, "日付として読めない"))
                elif c.check_date_window and window is not None and not (window[0] <= ts < window[1]):
                    bad.append((ln, s, f"相場日 {d.trade_date} の前後{spec.date_window_days}日の外"))
        if not bad:
            continue
        pos = {ln: i for i, ln in enumerate(blines)}
        rowtext = {ln: ",".join(_csv_cell(str(x)) for x in body.iloc[pos[ln]].tolist()).rstrip(",")
                   for ln, _, _ in bad[:SAMPLE_MAX]}
        ratio = len(bad) / n if n else 0
        over = ratio > spec.max_bad_ratio
        is_date = all("前後" in r for _, _, r in bad)
        d.add("value", "error" if over else "warn",
              f"列「{d.header[j]}」（{cname}・{_TYPE_TEXT.get(c.type, c.type)}）の値が {len(bad)}/{n} 行おかしい"
              f"（{ratio:.1%}。{spec.max_bad_ratio:.0%} を超えると止まる"
              + ("。超えていないのでその行だけ捨てて使う）" if not over else "）"),
              where="、".join(f"{ln}{unit}" for ln, _, _ in bad[:SAMPLE_MAX]) + (" ほか" if len(bad) > SAMPLE_MAX else ""),
              samples=[f"{ln}: {rowtext.get(ln, '')[:200]}　← 「{v}」{why}" for ln, v, why in bad[:SAMPLE_MAX]],
              fix=("日付が相場日と合わない。別の日のデータなので AI では直せない。取得し直す。" if is_date else
                   f"この列は {_TYPE_TEXT.get(c.type, c.type)}。全角数字・単位・余計な記号は取り除いて直す。"
                   "列がずれて別の列の値が入っているなら、行全体を見出しにそろえる。"
                   "本当の値が分からないものは推測で埋めず、その行番号を報告する。"),
              fixable=not is_date)

    if spec.min_rows and n < spec.min_rows:
        d.add("rows", "error", f"データの行数 {n} が下限 {spec.min_rows} より少ない（取得が途中で切れた・分割の片方だけ？）",
              where=f"最終行は {linenos[-1]}{unit}",
              fix="足りない行は作れないので AI では直せない。取得し直すか、分割されたファイルを全部そろえる。",
              fixable=False)


# -- JSON（JPX株価_<コード>.json） -------------------------------------------
_JSON_NEED = {"ZXD": "日付", "DPP": "現在値", "PRP": "前日終値", "DHP": "高値", "DLP": "安値"}


def _check_json(d: Diagnosis, raw: bytes) -> None:
    d.kind = "json"
    real = _check_magic(d, raw, ".json")
    if real != "json":
        return
    text = _decode(d, raw, ["utf-8-sig"])
    if text is None:
        return
    _text_lines_info(d, text)
    try:
        obj = json.loads(text)
    except json.JSONDecodeError as e:
        lines = text.splitlines()
        ln = lines[e.lineno - 1] if 0 < e.lineno <= len(lines) else ""
        cut = e.pos >= len(text.rstrip()) - 1
        d.add("truncated" if cut else "json", "error",
              ("JSON が途中で終わっている（ファイルの最後が切れている）" if cut else f"JSON の書き方が壊れている（{e.msg}）"),
              where=f"{e.lineno}行目 {e.colno}文字目",
              samples=[f"{e.lineno}: {ln[max(0, e.colno - 80): e.colno + 80]}"],
              fix=("後ろが足りないので値は作れない。閉じかっこを足して形だけ直し、欠けたことを報告する（できれば取得し直す）。"
                   if cut else "かっこ・カンマ・引用符の過不足を直して正しい JSON にする。値は変えない。"),
              fixable=not cut)
        return
    data = ((obj or {}).get("section1") or {}).get("data") if isinstance(obj, dict) else None
    if data is None and "該当なし" in d.path.name:
        return
    if not isinstance(data, dict) or not data:
        d.add("json", "error", "section1.data が無い・空（銘柄の値が入っていない）", where="section1.data",
              fix="値が無いので AI では作れない。取得し直す。", fixable=False)
        return
    key, rec = next(iter(data.items()))
    if not isinstance(rec, dict):
        d.add("json", "error", f"section1.data[\"{key}\"] が表（オブジェクト）でない", where=f"section1.data.{key}",
              fix="取得し直す。", fixable=False)
        return
    miss = [f"{k}（{v}）" for k, v in _JSON_NEED.items() if k not in rec]
    if miss:
        d.add("json", "error", f"必要な項目が無い: {miss}", where=f"section1.data.{key}",
              fix="項目名が変わっただけなら元の名前に戻す。値が無いなら推測で作らず報告する。")
    bad = [f"{k}={rec[k]!r}" for k in ("DPP", "PRP", "DHP", "DLP", "DOP")
           if k in rec and str(rec[k]).strip() not in _EMPTY and to_number(rec[k]) != to_number(rec[k])]
    if bad:
        d.add("value", "error", f"値段が数として読めない: {bad}", where=f"section1.data.{key}",
              fix="カンマ区切りの数字（例 \"1,234\"）か \"-\" にする。")
    if d.trade_date and "ZXD" in rec:
        ts = pd.to_datetime(to_datetime(rec["ZXD"]), errors="coerce")
        if pd.notna(ts) and abs((ts.date() - d.trade_date).days) > 7:
            d.add("value", "warn", f"日付 ZXD={rec['ZXD']} が相場日 {d.trade_date} から離れている（別の日のデータ）",
                  where=f"section1.data.{key}.ZXD", fix="別の日のデータなので直せない。", fixable=False)


# ---------------------------------------------------------------------------
# フォルダ・止まったあと
# ---------------------------------------------------------------------------
def files_of(raw_dir: str | Path, logicals: list[str] | None, sources: dict[str, Source]) -> list[Path]:
    raw = Path(raw_dir)
    if not raw.is_dir():
        return []
    out = []
    for p in sorted(raw.iterdir()):
        if not p.is_file() or p.name in _SKIP_NAMES or p.name.startswith(".") or p.name.endswith(".tmp"):
            continue
        if logicals is None or match_logical(p.name, sources) in logicals:
            out.append(p)
    return out


def diagnose_folder(raw_dir: str | Path, target_date: date | str | None = None, *, root: str | Path = ROOT,
                    logicals: list[str] | None = None) -> list[Diagnosis]:
    root = Path(root)
    sources, _ = load_sources(root / "config" / "sources.toml")
    return [diagnose_file(p, root=root, target_date=target_date, sources=sources)
            for p in files_of(raw_dir, logicals, sources)]


def failed_logicals(error: dict[str, Any] | None, gates: list[dict[str, Any]] | None) -> list[str]:
    """止まった理由（status.json の error）と、捨てた入力（gates の layout:・substitute:）から、調べる論理名。"""
    out: list[str] = []
    if error and error.get("logical") and error.get("exit_code") in (1, 2, 5):
        out.append(str(error["logical"]))
    for g in gates or []:
        name = str(g.get("name", ""))
        kind, _, logical = name.partition(":")
        if kind in ("layout", "date_gate") or (kind == "substitute" and "読めない" in str(g.get("detail", ""))):
            out.append(logical)
    return list(dict.fromkeys(x for x in out if x))


def diagnose_after_run(raw_dir: str | Path | None, target_date: date | str, *, root: str | Path = ROOT,
                       error: dict[str, Any] | None = None, gates: list[dict[str, Any]] | None = None,
                       out_root: str | Path | None = None) -> list[Path]:
    """predict / judge のあとで呼ぶ。止まった・捨てた論理名のファイルだけを調べ、悪ければ修復プロンプトを書く。
    何も無ければファイルを1つも読まずに終わる。ここで失敗しても本処理は止めない。"""
    try:
        logicals = failed_logicals(error, gates)
        if not logicals:
            return []
        root = Path(root)
        from stoppred.core.calendar import to_date
        t = to_date(target_date)
        from stoppred.core.datefmt import default_raw
        raw = Path(raw_dir) if raw_dir else default_raw(root, t)
        diags = diagnose_folder(raw, t, root=root, logicals=logicals)
        out = Path(out_root or root / "out") / "errors" / t.isoformat()
        return write_reports(diags, out, root=root, raw_dir=raw)
    except Exception:  # noqa: BLE001  診断は付け足し。本処理の結果を変えない
        return []


# ---------------------------------------------------------------------------
# 修復プロンプト
# ---------------------------------------------------------------------------
def _safe_name(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]', "_", name)


def prompt_path(out_dir: Path, d: Diagnosis) -> Path:
    return out_dir / f"修復プロンプト_{_safe_name(d.path.name)}.md"


def render_prompt(d: Diagnosis, *, root: str | Path = ROOT, raw_dir: Path | None = None) -> str:
    root = Path(root)
    info = _source_info(d.logical, root)
    big = d.text is None
    L: list[str] = []
    w = L.append
    w(f"# 入力ファイルの修復依頼: {d.path.name}")
    w("")
    w("あなた（AI）へのお願い: 株価予想ツール「仲良し君」が読み込めなかった入力ファイルを、下の「正しい形」に合うよう直してください。")
    w("値を推測で作ってはいけません。分からない・欠けている値は直さずに、行番号と理由を「直せなかった所」に書いてください。")
    w("")
    w("## 1. ファイル")
    w(f"- ファイル名: `{d.path.name}`")
    if d.logical:
        w(f"- 種類: {info.get('label', d.logical)}（論理名 `{d.logical}`、"
          f"{'必須' if d.source and d.source.required else '推奨'}データ）")
    if info.get("role"):
        w(f"- 使い道: {info['role']}")
    if info.get("site"):
        w(f"- 取得元: {info['site']} {info.get('url', '')}".rstrip())
    w(f"- 形式: {d.kind or '不明'}　文字コード: {d.encoding or '不明'}　大きさ: {d.size:,} バイト"
      + (f"　行数: {d.lines_total:,}" if d.lines_total else ""))
    if d.target_date:
        w(f"- 予想する日: {d.target_date}　相場日（中身の日付はこの日のはず）: {d.trade_date or '不明'}")
    if d.verdict:
        w(f"- {d.verdict}")
    w("")
    w("## 2. 正しい形")
    _render_schema(d, w)
    w("")
    w("## 3. 見つかった問題")
    for i, p in enumerate(d.problems, 1):
        sev = "エラー" if p.severity == "error" else "注意"
        w(f"{i}. **[{sev}] {p.message}**")
        if p.where:
            w(f"   - 場所: {p.where}")
        if p.samples:
            w("   - 中身（`行番号: 内容`）:")
            w("     ```text")
            for s in p.samples:
                w(f"     {s}")
            w("     ```")
        if p.fix:
            w(f"   - 直し方: {p.fix}" + ("" if p.fixable else "（AI では直せない。取得し直しが要る）"))
    w("")
    w("## 4. 直すときの決まり")
    w("- 直してよいのは、上の問題の箇所と、それと同じ種類の誤りだけ。ほかの行・値は1文字も変えない。")
    w("- 数値を作ったり、ほかの行から推測して埋めたりしない。分からなければ「直せなかった所」に書く。")
    w("- 見出し行は「正しい形」の表の「見出しに使える名前」のどれか（最初の名前が一番よい）にする。列の順番は変えなくてよい。")
    if d.kind == "csv":
        w("- 返すのはカンマ区切りの CSV。カンマ・改行・\" を含む値は \"…\" で囲む。保存は UTF-8（BOM 付き）。")
    elif d.kind in ("xlsx", "xls"):
        w("- 返すのはカンマ区切りの CSV（Excel の表をそのまま CSV にした形）。人が Excel に貼り付けて"
          f"元のシート名{('「' + d.source.sheet + '」') if d.source and d.source.sheet not in (None, '*', 'MMDD') else ''}で保存し直す。")
    elif d.kind == "json":
        w("- 返すのは正しい JSON。キーの名前と値（文字列のまま）は変えない。")
    if any(not p.fixable for p in d.errors):
        w("- 「AI では直せない」と書いた問題は直そうとせず、何が欠けているかだけを報告する。")
    w("")
    w("## 5. 返してほしいもの")
    if big:
        w(f"このファイルは {d.lines_total:,} 行あり全文は貼っていません（先頭と問題の行だけ）。次の2つを返してください。")
        w("1. 直した行の一覧（`行番号: 直した後の行全体`。消す行は `行番号: （削除）`）")
        w("2. 同じ直しを全行にかける Python スクリプト（標準ライブラリだけ。"
          f"`python fix.py 元のファイル 直したファイル` で動き、文字コードは {d.encoding or 'UTF-8'} で読み UTF-8（BOM 付き）で書く）")
    else:
        w("1. 直したファイルの全文（コードブロック1つに入れる。省略しない）")
    w("- 変えた所の一覧（行番号・前・後・理由）")
    w("- 直せなかった所の一覧（行番号・理由）。無ければ「なし」")
    w("")
    w("## 6. ファイルの中身")
    if not big:
        w("全文（`行番号: 内容` ではなく、そのままの中身）:")
        w("```text")
        w(d.text.rstrip("\n") if d.text else "")
        w("```")
    else:
        w(f"先頭 {len(d.head)} 行:")
        w("```text")
        for i, ln in enumerate(d.head, 1):
            w(f"{i}: {ln[:300]}")
        w("```")
    w("")
    w("---")
    w("（ここから下は人向けのメモ。AI に貼るのは上だけでよい）")
    dest = (raw_dir or d.path.parent) / d.path.name
    w(f"- 直したら `{dest}` を上書きする（念のため元のファイルは別の名前で残しておく）。")
    w(f"- 確かめ: `python -m stoppred diagnose --file \"{dest}\"`（✓ なら直っている）")
    if any(not p.fixable for p in d.errors) and info.get("when"):
        w(f"- 取り直すなら: {info['when']}（{info.get('extractor', '')}）")
    return "\n".join(L) + "\n"


def _render_schema(d: Diagnosis, w) -> None:
    if d.kind == "json":
        w("JPX の株価照会の JSON（1銘柄1ファイル）。`section1.data[\"<コード>/T\"]` に次の項目が文字列で入る"
          "（カンマ区切りの数字、値が無いときは \"-\"）:")
        for k, v in _JSON_NEED.items():
            w(f"- `{k}`: {v}")
        w("- そのほか DOP（始値）・DYWP（前日比）・DV（売買高）・DJ（売買代金）・LISS_CNV（市場区分）・JSEC_CNV（33業種）など")
        return
    spec = d.spec
    if spec is None:
        w("この名前のファイルの決まりは見つからなかった（config/sources.toml・config/layouts/）。"
          "ファイル名が正しいか確かめる。")
        return
    fmt = {"csv": "カンマ区切りの CSV（文字コードは "
                  + "・".join(d.source.encodings if d.source else ["utf-8-sig", "cp932"]) + "）",
           "xlsx": "Excel（xlsx）", "xls": "Excel（xls）"}.get(d.kind, d.kind)
    w(f"- 形式: {fmt}" + (f"、シート「{d.source.sheet}」" if d.source and d.source.sheet not in (None, "*") else ""))
    if d.source and d.source.sheet == "MMDD":
        w("  （シート名は相場日の月日 MMDD。例 12月7日なら 1207）")
    w(f"- 見出し行: 先頭 {spec.header_search_rows} 行のどこかに1行。その下が1銘柄1行のデータ"
      + ("（見出しのすぐ下に英語の見出しがもう1行ある）" if spec.skip_rows_after_header else ""))
    if d.header_row:
        w(f"- このファイルの見出し行: {d.header_row}行目 → `{','.join(d.header)[:300]}`")
    w("")
    w("| 列 | 見出しに使える名前 | 中身 | 必須 |")
    w("| --- | --- | --- | --- |")
    for c in spec.columns.values():
        cond = _TYPE_TEXT.get(c.type, c.type)
        if c.min is not None:
            cond += f"、{c.min} 以上"
        if c.max is not None:
            cond += f"、{c.max} 以下"
        if c.check_date_window:
            cond += f"、相場日の前後{spec.date_window_days}日以内"
        w(f"| {c.name} | {' / '.join(c.aliases)} | {cond} | {'○' if c.required else ''} |")
    w("")
    w(f"- 値のおかしい行が列ごとに {spec.max_bad_ratio:.0%} を超えると読み込みを止める")
    if spec.min_rows:
        w(f"- データは {spec.min_rows:,} 行以上（全銘柄）")
    for chk in spec.checks:
        if chk.get("kind") == "diff_equals":
            a, b, c = chk["cols"]
            w(f"- 検算: {a} − {b} ＝ {c}（{float(chk.get('min_match', 0.9)):.0%} 以上の行で）")
        elif chk.get("kind") == "greater":
            a, b = chk["cols"]
            w(f"- 検算: {a} ＞ {b}（{float(chk.get('min_match', 0.9)):.0%} 以上の行で）")


def write_reports(diags: list[Diagnosis], out_dir: str | Path, *, root: str | Path = ROOT,
                  raw_dir: Path | None = None) -> list[Path]:
    """悪いファイルごとに修復プロンプト、まとめて 一覧.md を書く。悪いファイルが無ければ何も書かない。"""
    bad = [d for d in diags if not d.ok]
    if not bad:
        return []
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    per: dict[str, int] = {}
    skipped = 0
    for d in bad:
        k = d.logical or "?"
        per[k] = per.get(k, 0) + 1
        if per[k] > PROMPTS_PER_LOGICAL:
            skipped += 1
            continue
        p = prompt_path(out, d)
        p.write_text(render_prompt(d, root=root, raw_dir=raw_dir), encoding="utf-8-sig")
        written.append(p)
    idx = out / "一覧.md"
    lines = ["# 読み込めなかった入力ファイル", "",
             "それぞれの「修復プロンプト_…md」を開き、区切り線（---）より上を全部コピーして別の AI（ChatGPT など）に貼ると、"
             "直し方と直したファイルが返ってくる。「AI では直せない」と書いたものは取得し直す。", "",
             "| ファイル | 種類 | 問題 | 修復プロンプト |", "| --- | --- | --- | --- |"]
    names = {p.name for p in written}
    for d in bad:
        pn = prompt_path(out, d).name
        first = d.errors[0]
        tail = "（AI では直せない）" if not first.fixable else ""
        lines.append(f"| {d.path.name} | {d.logical or '不明'} | {first.message}{tail}"
                     f"{f' ほか{len(d.errors) - 1}件' if len(d.errors) > 1 else ''} | "
                     f"{f'[{pn}]({pn})' if pn in names else '（同じ種類が多いので省略）'} |")
    if skipped:
        lines += ["", f"同じ種類で悪いファイルが多いので、{skipped} 本は修復プロンプトを省いた（上の {PROMPTS_PER_LOGICAL} 本と同じ直し方）。"]
    idx.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
    written.append(idx)
    return written
