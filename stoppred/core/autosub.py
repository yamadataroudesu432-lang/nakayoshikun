"""取り込んだファイルの中身を自動で調べて、足りないデータの代わりに使えるものを探す（2026-12-14）。

ファイル名がどの入力（config/sources.toml の patterns）にも当たらない「未使用」のファイルについて、
先頭の数行（見出し）とシート名だけを読み、どの入力のレイアウト（config/layouts/<名前>.toml の列の別名）に
当てはまるかを調べる。当てはまったものは、その入力のふつうのローダーで読み直し、レイアウト検証（L1〜L7）と
日付の照合（E10）に通ったときだけ代わりに使う（loaders/__init__.py _auto）。推測だけでは使わない。

軽さのため:
  - 何かが足りない・読めないときだけ調べる（そろっている日は何もしない）
  - 中身は先頭 PEEK_ROWS 行と、シート名だけ。大きすぎるファイル（max_mb）は見ない
  - 見た結果は入力フォルダの .autosub.json に残し、同じファイル（名前・大きさ・更新時刻が同じ）は二度読まない
  - pandas を読まない（予想タイプのデータ判定・画面からも呼べる）

何を何で代用したかは必ず残す:
  - run.log・実行中ログ（warnings）、predict.json の data_quality.items（how・file・rows・keep）
  - out/<予想日>/substitutes.json（その日の代用の一覧。予想タイプの実行が読む）
  - out/substitute/代用の記録.csv（ずっと足していく記録。日時・予想日・項目・代用元・元ファイル・銘柄数・信用度）

設定は config/control.toml の [substitute]（auto_files・auto_types・auto_keep・max_mb）。
"""
from __future__ import annotations

import csv
import fnmatch
import io
import json
import os
import unicodedata
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

CACHE = ".autosub.json"
DAY_FILE = "substitutes.json"
RECORD_DIR = "substitute"
RECORD_FILE = "代用の記録.csv"
RECORD_HEAD = ["記録日時", "予想日", "相場日", "種類", "項目", "項目名", "代用元", "元ファイル", "銘柄数（件数）", "信用度の掛け率", "わけ"]
PEEK_ROWS = 12
PEEK_COLS = 80
PEEK_BYTES = 256 * 1024
SUFFIXES = {".csv", ".tsv", ".txt", ".xlsx", ".xlsm", ".xls"}
JST = timezone(timedelta(hours=9))

DEFAULTS = {"auto_files": True, "auto_types": True, "auto_keep": 0.9, "max_mb": 50.0,
            "skip": ["quote_today", "labels_daily", "limit_master_night"]}

# 同じレイアウトを使う入力（夜間と日中の PTS など）は中身では見分けられないので、ファイル名の手がかりで決める。
# 手がかりが無い・両方に当たるときは使わない（取り違えるより使わない方が安全）
HINTS: dict[str, list[str]] = {
    "pts_night": ["夜", "night", "nght", "ナイト"],
    "pts_day": ["昼", "day", "デイ"],
    "short_sale_jax_night": ["ナイト", "night", "夜"],
    "short_sale_jax_day": ["デイ", "day", "昼"],
    "limit_master": ["デイ", "day", "昼"],
    "limit_master_night": ["ナイト", "night", "夜"],
}
# 対になる入力。片方しか比べる相手が無い（もう片方が skip・そろっている）ときでも、名前が相手の方を指していれば使わない
# （例: limit_master が無い日に JAX_銘柄一覧API_ナイト をデイの値幅表として使わない。取得一覧 2026-12-15）
PAIRS = {"pts_night": "pts_day", "pts_day": "pts_night",
         "short_sale_jax_night": "short_sale_jax_day", "short_sale_jax_day": "short_sale_jax_night",
         "limit_master": "limit_master_night", "limit_master_night": "limit_master"}

# 代わりに使うときだけ、見出しに当たっていなければならない列（ふつうの読み込みより厳しくする）。
# 取得一覧 2026-12-16 版で確かめると、コード・市場区分だけの一覧（JPX上場銘柄一覧・fibo の全銘柄一覧など）が
# 市場区分の変更に、コード・備考だけの表（空売り残高・品貸料率一覧など）が権利落に当たってしまう。
# 出来事の表は「いつの出来事か」の日付の列があるものだけを代わりにする
NEED: dict[str, list[str]] = {
    "market_change": ["date"], "listing": ["date"], "delisting": ["date"], "ex_rights": ["date"],
    "alert": ["date"], "buyback": ["date"], "distribution": ["date"], "halt": ["date"], "limit_hits": ["date"],
}
# 名前がはっきり別の表を指しているファイルは、見出しが似ていても代わりにしない（NFKC・小文字で比べる）。
# 取得一覧 2026-12-16 版の Japannext・JAX のシートで、同じ列（symbol・reason、四本値）を持つ別の表
NOT_FROM: dict[str, list[str]] = {
    # Uマーケット（DAYU、値幅2倍）・昼X は使わない（設計書 3.1）。ランキング・歩み値などは一部の銘柄だけの表
    "pts_day": ["uマーケット", "dayu", "昼x", "ランキング", "ムーバー", "歩み値", "ディレクトリ", "売買単位調整", "空売り規制cb"],
    "pts_night": ["uマーケット", "dayu", "昼x", "ランキング", "ムーバー", "歩み値", "ディレクトリ", "売買単位調整", "空売り規制cb"],
    # JAX_売買停止銘柄・Japannext の歩み値（Status・Reason）は信用取引禁止ではない
    "lending_restriction": ["売買停止", "歩み値", "日々公表", "空売り規制", "トリガー", "信用残高", "信用取引残高"],
    # ETF の制限値幅・PTS の信用残高は、株の制限値幅・東証の信用残ではない
    "limit_hits": ["etf"],
    "margin_balance": ["jax", "japannext", "pts_", "日々公表"],
    # 1分足の「証券コード・時刻」は、トリガー抵触時刻ではない（取得一覧 2026-12-31 版の yminute）
    "short_sale_jpx": ["yminute", "1分足"],
}


def _name_denied(name: str, logical: str) -> str:
    low = unicodedata.normalize("NFKC", name).lower()
    for w in NOT_FROM.get(logical, []):
        if unicodedata.normalize("NFKC", w).lower() in low:
            return w
    return ""


def settings(root: str | Path | None) -> dict[str, Any]:
    """config/control.toml（＋ control.local.toml）の [substitute]。読めなければ既定値。"""
    cfg: dict[str, Any] = {}
    if root is not None:
        try:
            from stoppred.control import load_control
            cfg = dict(load_control(root).get("substitute") or {})
        except Exception:  # noqa: BLE001
            cfg = {}
    out = {**DEFAULTS, **{k: v for k, v in cfg.items() if k in DEFAULTS}}
    out["auto_files"] = bool(out["auto_files"])
    out["auto_types"] = bool(out["auto_types"])
    try:
        out["auto_keep"] = min(1.0, max(0.0, float(out["auto_keep"])))
    except (TypeError, ValueError):
        out["auto_keep"] = DEFAULTS["auto_keep"]
    try:
        out["max_mb"] = max(0.0, float(out["max_mb"]))
    except (TypeError, ValueError):
        out["max_mb"] = DEFAULTS["max_mb"]
    out["skip"] = [str(x) for x in (out.get("skip") or [])]
    return out


def norm(v: Any) -> str:
    """見出しの比較用（core/layout.norm_header と同じ: NFKC・空白除去・小文字）。"""
    s = unicodedata.normalize("NFKC", "" if v is None else str(v))
    return "".join(s.split()).lower()


# ---------------------------------------------------------------------------
# 先頭の数行だけを見る
# ---------------------------------------------------------------------------
def _cells(row: Iterable[Any]) -> list[str]:
    out = []
    for v in list(row)[:PEEK_COLS]:
        s = norm(v)[:60]
        out.append(s)
    while out and not out[-1]:
        out.pop()
    return out


def _peek_text(path: Path, encodings: list[str]) -> dict[str, list[list[str]]]:
    with open(path, "rb") as f:
        blob = f.read(PEEK_BYTES)
    text = None
    if blob[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            text = blob.decode("utf-16")
        except UnicodeDecodeError:
            text = None
    for enc in ([] if text is not None else list(encodings) + ["utf-8-sig", "cp932"]):
        try:
            text = blob.decode(enc)
            break
        except UnicodeDecodeError:
            # 途中で切った最後の1文字が壊れているだけのことがあるので、末尾を少し落として試す
            try:
                text = blob[:-4].decode(enc)
                break
            except UnicodeDecodeError:
                continue
    if text is None:
        return {}
    lines = [ln for ln in text.splitlines()[:PEEK_ROWS + 1] if ln.strip()][:PEEK_ROWS]
    from stoppred.core.io_utils import sniff_delimiter
    delim = sniff_delimiter("\n".join(lines))
    rows = [_cells(r) for r in csv.reader(io.StringIO("\n".join(lines)), delimiter=delim)]
    return {"": [r for r in rows if r]}


def _peek_xlsx(path: Path) -> dict[str, list[list[str]]]:
    import openpyxl
    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    try:
        out = {}
        for ws in wb.worksheets:
            rows = []
            for r in ws.iter_rows(max_row=PEEK_ROWS, values_only=True):
                c = _cells(r)
                if c:
                    rows.append(c)
            out[str(ws.title)] = rows
        return out
    finally:
        wb.close()


def _peek_xls(path: Path) -> dict[str, list[list[str]]]:
    try:
        import xlrd
    except ImportError:
        return {}
    wb = xlrd.open_workbook(str(path), on_demand=True)
    try:
        out = {}
        for i in range(wb.nsheets):
            sh = wb.sheet_by_index(i)
            rows = [c for c in (_cells(sh.row_values(j)) for j in range(min(PEEK_ROWS, sh.nrows))) if c]
            out[str(sh.name)] = rows
            wb.unload_sheet(i)
        return out
    finally:
        wb.release_resources()


def peek_file(path: str | Path, encodings: list[str] | None = None) -> dict[str, list[list[str]]]:
    """{シート名（CSV は ""）: 先頭の行（見出しの比較用に直したセル）}。読めなければ {}。"""
    p = Path(path)
    suf = p.suffix.lower()
    try:
        if suf in (".xlsx", ".xlsm") or (suf == ".xls" and zipfile.is_zipfile(p)):
            return _peek_xlsx(p)
        if suf == ".xls":
            return _peek_xls(p)
        return _peek_text(p, list(encodings or ["utf-8-sig", "cp932"]))
    except Exception:  # noqa: BLE001  読めないファイルは「中身が分からない」だけ
        return {}


def _load_cache(raw_dir: Path) -> dict[str, Any]:
    try:
        d = json.loads((raw_dir / CACHE).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and d.get("v") == 1 else {"v": 1, "files": {}}
    except (OSError, ValueError):
        return {"v": 1, "files": {}}


def scan(raw_dir: str | Path, paths: Iterable[str | Path], *, encodings: list[str] | None = None,
         max_mb: float = DEFAULTS["max_mb"], write_cache: bool = True) -> dict[str, dict[str, list[list[str]]]]:
    """paths（raw_dir の中のファイル）の先頭を見る。前に見た同じファイルは .autosub.json から返す。
    戻り値は {ファイル名: peek_file の結果}。大きすぎる・知らない拡張子のファイルは入らない。"""
    raw = Path(raw_dir)
    cache = _load_cache(raw)
    files = cache.setdefault("files", {})
    out: dict[str, dict[str, list[list[str]]]] = {}
    changed = False
    limit = max_mb * 1024 * 1024
    for p in paths:
        p = Path(p)
        if p.suffix.lower() not in SUFFIXES:
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        if limit and st.st_size > limit:
            continue
        key = p.name
        sig = [st.st_size, int(st.st_mtime)]
        hit = files.get(key)
        if isinstance(hit, dict) and hit.get("sig") == sig:
            out[key] = hit.get("sheets") or {}
            continue
        sheets = peek_file(p, encodings)
        files[key] = {"sig": sig, "sheets": sheets}
        out[key] = sheets
        changed = True
    if changed and write_cache:
        try:
            tmp = raw / (CACHE + ".tmp")
            tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, raw / CACHE)
        except OSError:
            pass                     # 書けないフォルダでも調べた結果は使う（次回また読むだけ）
    return out


def cached(raw_dir: str | Path) -> dict[str, dict[str, list[list[str]]]]:
    """.autosub.json に残っている分だけ（ファイルは読まない。画面・予想タイプの一覧用）。"""
    return {k: (v or {}).get("sheets") or {} for k, v in _load_cache(Path(raw_dir)).get("files", {}).items()}


# ---------------------------------------------------------------------------
# どの入力のレイアウトに当てはまるか
# ---------------------------------------------------------------------------
# どの一覧にもある列。これだけが当たっても、どの入力の代わりかは決めない
GENERIC = {"code", "name", "market", "sector33", "section", "sector", "date"}


def score_layout(sheets: dict[str, list[list[str]]], spec) -> tuple[float, str | None, list[str]]:
    """(当たった列の割合, シート名, 当たった列)。必須の列が1つでも無い・当たった列が2つ未満なら (0, None, [])。"""
    best: tuple[float, str | None, list[str]] = (0.0, None, [])
    cols = list(spec.columns.values())
    if not cols:
        return best
    for sheet, rows in (sheets or {}).items():
        for cells in rows[: max(1, int(getattr(spec, "header_search_rows", 10)))]:
            have = set(cells)
            found = [c.name for c in cols if any(norm(a) in have for a in c.aliases)]
            if len(found) < 2 or any(c.required and c.name not in found for c in cols):
                continue
            if not set(found) - GENERIC:          # コード・銘柄名だけ当たる一覧は、どの入力か分からない
                continue
            sc = len(found) / len(cols)
            if sc > best[0]:
                best = (sc, sheet, found)
    return best


def _hint_ok(name: str, logical: str, rivals: list[str]) -> bool:
    low = unicodedata.normalize("NFKC", name).lower()
    mine = [h for h in HINTS.get(logical, []) if unicodedata.normalize("NFKC", h).lower() in low]
    if not mine:
        return False
    for r in rivals:
        if r != logical and any(unicodedata.normalize("NFKC", h).lower() in low for h in HINTS.get(r, [])):
            return False
    return True


def classify(name: str, sheets: dict[str, list[list[str]]], specs: dict[str, Any], *,
             min_score: float = 0.25) -> tuple[str | None, str | None, float, str]:
    """ファイル1本が、どの入力（論理名）の代わりになるか。specs は {論理名: LayoutSpec}。
    戻り値 (論理名, シート名, 当たった割合, メモ)。決められなければ論理名は None でメモにわけ。"""
    scored = []
    denied = []
    for logical, spec in specs.items():
        sc, sheet, found = score_layout(sheets, spec)
        if sc < min_score:
            continue
        if not set(NEED.get(logical, [])) <= set(found):
            continue
        w = _name_denied(name, logical)
        if w:
            denied.append(f"{logical}（名前の「{w}」が別の表を指している）")
            continue
        scored.append((sc, logical, sheet))
    if not scored:
        if denied:
            return None, None, 0.0, "見出しは " + "・".join(denied) + " に似ているが使わない"
        return None, None, 0.0, "どの入力の見出しにも当たらない"
    top = max(s for s, _, _ in scored)
    tied = [(lg, sh) for s, lg, sh in scored if abs(s - top) < 1e-9]
    if len(tied) == 1:
        lg = tied[0][0]
        other = PAIRS.get(lg)
        if other and _hint_ok(name, other, [lg, other]):
            return None, None, top, f"見出しは {lg} に当たるが、名前が {other} の方を指している"
        return lg, tied[0][1], top, ""
    rivals = [lg for lg, _ in tied]
    pick = [(lg, sh) for lg, sh in tied if _hint_ok(name, lg, rivals)]
    if len(pick) == 1:
        return pick[0][0], pick[0][1], top, ""
    return None, None, top, f"見出しが {'・'.join(rivals)} のどれにも当たり、名前でも見分けられない"


# 抽出ロイド君の出力ファイル名の <日時>（20261214_153000）。これは「書き出した日時＝取得した日」で、データの日ではない
# （抽出ロイド君1号 取得一覧 2026-12-15「日付の見分け方」）。シート名・原本の名前の日付（2026-12-14・JN20261214・
# TDnet_20261211）はデータの日（売買日・公表日）
_STAMP = r"(?<!\d)(20\d{2})(\d{2})(\d{2})_[0-2]\d[0-5]\d[0-5]\d(?!\d)"
_DAY = r"(?<!\d)(20\d{2})[-_/年]?(\d{2})[-_/月]?(\d{2})(?!\d)"


def _dates(text: str, pattern: str):
    import re
    from datetime import date
    for m in re.finditer(pattern, unicodedata.normalize("NFKC", text or "")):
        try:
            yield m, date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            continue


def wrong_day(name: str, mtime: float, trade, target, sheet: str | None = None) -> str:
    """別の日のデータを取り違えないための照合。使えないなら、そのわけ（使えるなら ""）。

    - 名前の <日時>（YYYYMMDD_HHMMSS、抽出ロイド君の出力ファイル）は取得した日: 相場日より前・予想日より後なら使わない
      （週末・祝日をはさむと、相場日と予想日の間の日に取ることがあるので、その間は使う）
    - それ以外の名前の日付・シート名の日付はデータの日: 相場日か予想日でなければ使わない
    - 相場日より前に作られたファイル（更新時刻）は使わない
    中身に日付の無い入力（PTS など）は、ふつう名前の日付で照合しているので、別の日のものを取り違えないため。"""
    import re
    base = unicodedata.normalize("NFKC", name or "")
    for m, d in _dates(base, _STAMP):
        if trade is not None and d < trade:
            return f"名前の取得日 {d} が相場日 {trade} より前"
        if target is not None and d > target:
            return f"名前の取得日 {d} が予想日 {target} より後（答えが混ざる）"
    rest = re.sub(_STAMP, "_", base)
    for where, text in (("名前", rest), ("シート名", sheet or "")):
        for _m, d in _dates(text, _DAY):
            if d not in (trade, target):
                return f"{where}の日付 {d} が相場日 {trade}・予想日 {target} と違う"
    if trade is not None and datetime.fromtimestamp(mtime).date() < trade:
        return f"相場日 {trade} より前に作られたファイル"
    return ""


class _Col:
    def __init__(self, name: str, aliases: list[str], required: bool):
        self.name, self.aliases, self.required = name, aliases, required


class _Spec:
    def __init__(self, columns: dict[str, _Col], header_search_rows: int):
        self.columns, self.header_search_rows = columns, header_search_rows


def light_specs(config_dir: str | Path, sources: dict[str, Any], skip: list[str]) -> dict[str, Any]:
    """config/layouts の列の別名だけを読む（pandas を読まない。予想前の見積もり・自動読み込みから使う）。"""
    import tomllib
    out: dict[str, Any] = {}
    for k, src in sources.items():
        if k in skip:
            continue
        try:
            with open(Path(config_dir) / "layouts" / f"{src.layout}.toml", "rb") as f:
                raw = tomllib.load(f)
        except (OSError, tomllib.TOMLDecodeError):
            continue
        cols = {n: _Col(n, list(c.get("aliases", [n])), bool(c.get("required", False)))
                for n, c in (raw.get("columns") or {}).items()}
        out[k] = _Spec(cols, int(raw.get("header_search_rows", 10)))
    return out


def suggest(inv, root: str | Path, missing: list[str], trade, target) -> dict[str, tuple[str, str | None]]:
    """予想の前の見積もり用: 足りない論理名 → (代わりになりそうなファイル名, シート名)。検証は予想のときにする。
    未使用のファイルの見出しだけを見る（.autosub.json があれば読まない）。設定 auto_files がオフなら {}。"""
    cfg = settings(root)
    want = [k for k in missing if k not in cfg["skip"]]
    if not cfg["auto_files"] or not want or not inv.unmatched:
        return {}
    peeks = scan(inv.raw_dir, [f.path for f in inv.unmatched], max_mb=cfg["max_mb"])
    specs = light_specs(Path(root) / "config", inv.sources, cfg["skip"])
    out: dict[str, tuple[str, str | None]] = {}
    for f in sorted(inv.unmatched, key=lambda f: f.mtime, reverse=True):
        sheets = peeks.get(f.name)
        if not sheets:
            continue
        lg, sheet, _sc, _memo = classify(f.name, sheets, specs)
        if lg in want and lg not in out and not wrong_day(f.name, f.mtime, trade, target, sheet):
            out[lg] = (f.name, sheet)
    return out


# ---------------------------------------------------------------------------
# 予想タイプのデータ判定: ファイル名に当たらないときに、見出し・シート名で探す
# ---------------------------------------------------------------------------
def content_hit(sheets: dict[str, list[list[str]]], patterns: list[str]) -> str | None:
    """見出し・シート名のどれかが patterns（*付きのファイル名の一部）に当たれば、その語を返す。"""
    pats = [norm(x) for x in patterns or [] if str(x).strip()]
    pats = [p if "*" in p else f"*{p}*" for p in pats]
    for sheet, rows in (sheets or {}).items():
        words = [norm(sheet)] + [c for r in rows[:PEEK_ROWS] for c in r]
        for w in words:
            if w and any(fnmatch.fnmatchcase(w, p) for p in pats):
                return w
    return None


# ---------------------------------------------------------------------------
# 記録
# ---------------------------------------------------------------------------
def write_day(out_day: str | Path, target: str, trade: str, entries: list[dict[str, Any]],
              *, key: str = "inputs") -> Path | None:
    """out/<予想日>/substitutes.json に、その日の代用を入れる（key ごとに上書き。ほかの key は残す）。"""
    d = Path(out_day)
    p = d / DAY_FILE
    try:
        cur = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, ValueError):
        cur = {}
    cur = cur if isinstance(cur, dict) else {}
    cur.update({"target_date": target, "trade_date": trade or cur.get("trade_date", ""), key: entries,
                "updated_at": datetime.now(JST).isoformat(timespec="seconds")})
    try:
        d.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, p)
        return p
    except OSError:
        return None


def read_day(out_day: str | Path) -> dict[str, Any]:
    try:
        d = json.loads((Path(out_day) / DAY_FILE).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def append_record(out_root: str | Path, target: str, trade: str, entries: list[dict[str, Any]]) -> Path | None:
    """out/substitute/代用の記録.csv に1行ずつ足す（UTF-8 BOM、Excel でそのまま開ける）。"""
    if not entries:
        return None
    d = Path(out_root) / RECORD_DIR
    p = d / RECORD_FILE
    now = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")
    try:
        d.mkdir(parents=True, exist_ok=True)
        new = not p.exists() or p.stat().st_size == 0
        with open(p, "a", encoding="utf-8-sig" if new else "utf-8", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(RECORD_HEAD)
            for e in entries:
                keep = e.get("keep")
                w.writerow([now, target, trade, e.get("kind", ""), e.get("logical", ""), e.get("label", ""),
                            e.get("how", ""), e.get("file", ""),
                            "" if e.get("rows") in (None, "") else int(e["rows"]),
                            "" if keep in (None, "") else f"{float(keep):.2f}", e.get("reason", "")])
        return p
    except OSError:
        return None


__all__ = ["CACHE", "DAY_FILE", "DEFAULTS", "HINTS", "NEED", "NOT_FROM", "PAIRS", "RECORD_FILE", "append_record", "cached", "classify",
           "content_hit", "light_specs", "norm", "suggest", "wrong_day", "peek_file", "read_day", "scan", "score_layout",
           "settings", "write_day"]
