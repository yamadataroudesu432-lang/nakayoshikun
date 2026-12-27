"""フォルダ名・ファイル名の日付をどんな書き方でも読む（data/raw/<日付>/ を見つける土台）。

読める書き方の例（全角の数字・記号も同じに読む）:
  2026-01-01 / 2026_01_01 / 2026＿01＿01 / 2026.01.01 / 2026 01 01 / 2026-1-1 / 20260101
  2026年1月1日 / 令和8年1月1日 / R8.1.1
  202622 / 2026112（0 を詰めない書き方。読み方が2通りあるときは今日に近い方。今日の前後3年だけ）
  12月12日 / 1212（年が無いときは今日にいちばん近い年）
  後ろに付いた文字（2026-02-02(月)・2026年2月2日 月曜日・2026-02-02_予想 など）は読み飛ばす
  入れ子のフォルダ: 2026/01/01、2026/0101、202601/01、2026年/1月/1日、2026/12月12日
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

JST = timezone(timedelta(hours=9))
_SEP = r"\s*[-_./\\\s・~〜年月]+\s*"
_Y = r"((?:19|20)\d{2})"
_PATTERNS = [
    re.compile(rf"(?<!\d){_Y}{_SEP}(\d{{1,2}}){_SEP}(\d{{1,2}})(?!\d)"),      # 2026-1-1・2026年1月1日・2026/01/01
    re.compile(rf"(?<!\d){_Y}(\d{{2}})(\d{{2}})(?!\d)"),                      # 20260101
    re.compile(rf"(?<!\d){_Y}{_SEP}(\d{{2}})(\d{{2}})(?!\d)"),                # 2026/0101
    re.compile(rf"(?<!\d){_Y}(\d{{2}}){_SEP}(\d{{1,2}})(?!\d)"),              # 202601/01
]
# 0 を詰めない8桁未満（202622 → 2026-02-02、2026112 → 2026-01-12 か 2026-11-02 の今日に近い方）
_SHORT = re.compile(r"(?<!\d)(20\d{2})(\d{2,3})(?!\d)")
_NO_YEAR = re.compile(r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*日")                # 12月12日
_ERA = re.compile(r"(?:令和|(?<![A-Za-z])[RＲ])\s*(\d{1,2}|元)\s*(?=[年.\-_/\s])", re.IGNORECASE)


def today_jst() -> date:
    return datetime.now(JST).date()


# 抽出ロイド君が同じ名前の版違いに付ける「__時分秒_ハッシュ」。日付ではない（__200201_7b0d1e12 を 1/7 と読んでいた）
_VERSION_TAIL = re.compile(r"__\d{6}_[0-9a-f]{8}(?![0-9A-Za-z])")


def normalize(text: str) -> str:
    """全角→半角（NFKC）と、和暦（令和）を西暦に。"""
    s = _VERSION_TAIL.sub("", unicodedata.normalize("NFKC", text))
    s = s.replace("ー", "-").replace("−", "-").replace("‐", "-").replace("―", "-")

    def era(m: re.Match) -> str:
        n = 1 if m.group(1) == "元" else int(m.group(1))
        return str(2018 + n)
    return _ERA.sub(era, s)


def _mk(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _nearest_year(m: int, d: int, ref: date) -> date | None:
    cands = [x for x in (_mk(ref.year + k, m, d) for k in (-1, 0, 1)) if x]
    return min(cands, key=lambda x: abs((x - ref).days)) if cands else None


def find_date(text: str, *, ref: date | None = None, allow_no_year: bool = True) -> date | None:
    """文字列の中でいちばん前にある日付。無ければ None。"""
    s = normalize(text)
    hits: list[tuple[int, date]] = []
    for pat in _PATTERNS:
        for m in pat.finditer(s):
            d = _mk(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            if d:
                hits.append((m.start(), d))
                break
    r = ref or today_jst()
    for m in _SHORT.finditer(s):
        y, rest = int(m.group(1)), m.group(2)
        splits = [(rest[0], rest[1])] if len(rest) == 2 else [(rest[0], rest[1:]), (rest[:2], rest[2])]
        cands = [x for x in (_mk(y, int(a), int(b)) for a, b in splits) if x and abs((x - r).days) <= 3 * 366]
        if cands:
            hits.append((m.start(), min(cands, key=lambda x: abs((x - r).days))))
            break
    if hits:
        return min(hits, key=lambda h: h[0])[1]
    if allow_no_year:
        for m in _NO_YEAR.finditer(s):
            d = _nearest_year(int(m.group(1)), int(m.group(2)), ref or today_jst())
            if d:
                return d
    return None


def parse_folder(rel: str | Path, *, ref: date | None = None) -> date | None:
    """data/raw からの相対パス（入れ子もそのまま）を日付として読む。
    年の無い「1212」のような4桁だけのフォルダも、親が無ければ今日に近い年で読む。"""
    parts = [p for p in Path(rel).parts if p not in ("", ".")]
    if not parts:
        return None
    joined = "/".join(parts)
    d = find_date(joined, ref=ref)
    if d:
        return d
    s = normalize(parts[-1]).strip()
    m = re.fullmatch(r"(\d{2})[-_.\s]?(\d{2})", s)
    if len(parts) == 1 and m:
        return _nearest_year(int(m.group(1)), int(m.group(2)), ref or today_jst())
    return None


def _skip(p: Path) -> bool:
    return p.name.startswith((".", "_")) or not p.is_dir()


def scan_date_dirs(raw_root: str | Path, *, max_depth: int = 3, ref: date | None = None) -> dict[date, list[Path]]:
    """raw_root の下の日付フォルダ（日付 → フォルダ）。日付と読めたフォルダの中にはもう潜らない。"""
    root = Path(raw_root)
    out: dict[date, list[Path]] = {}

    def walk(d: Path, depth: int) -> None:
        try:
            kids = sorted(c for c in d.iterdir() if not _skip(c))
        except OSError:
            return
        for c in kids:
            rel = c.relative_to(root)
            dt = parse_folder(rel, ref=ref)
            if dt:
                out.setdefault(dt, []).append(c)
            elif depth < max_depth:
                walk(c, depth + 1)
    if root.is_dir():
        walk(root, 1)
    return out


def _rank(p: Path, d: date) -> tuple:
    from stoppred.core.ready import DONE, collect_state, input_files
    n, state = len(input_files(p)), collect_state(p)
    return (n > 0, state == DONE, state != "", p.name == d.isoformat(), n)


def pick_dir(cands: list[Path], d: date) -> Path:
    """同じ日付のフォルダが何個もあるとき: ファイルがある → collect が集め終わった → collect が作った → 2026-01-01 の形 → ファイルの多い方。"""
    return max(cands, key=lambda p: _rank(p, d))


def raw_dir_for(raw_root: str | Path, target: date) -> Path:
    """その日の入力フォルダ。どんな書き方のフォルダでも見つけ、無ければ data/raw/YYYY-MM-DD を返す（作らない）。"""
    root = Path(raw_root)
    iso = root / target.isoformat()
    if iso.is_dir():
        found = scan_date_dirs(root).get(target, [iso])
        return pick_dir(found, target) if len(found) > 1 else iso
    found = scan_date_dirs(root).get(target)
    return pick_dir(found, target) if found else iso


def raw_root_of(root: str | Path) -> Path:
    return Path(root) / "data" / "raw"


def default_raw(root: str | Path, target: date) -> Path:
    """ルートから見たその日の入力フォルダ（root/data/raw の下をどの書き方でも探す）。
    data/raw の直下に zip（2026-12-08.zip・日付フォルダごとのまとめ zip）があれば先に展開する。"""
    rr = raw_root_of(root)
    try:
        if any(p.suffix.lower() == ".zip" for p in rr.iterdir()):
            from stoppred.core.unzip import unpack_root
            unpack_root(rr)
    except OSError:
        pass
    found = raw_dir_for(rr, target)
    if not found.is_dir():
        # 日付フォルダが無くても、データベース（core/store.py）にしまってあれば戻す
        try:
            from stoppred.core.store import db_path, restore_files
            if db_path(root).exists():
                restore_files(root, target, found)
        except Exception:  # noqa: BLE001
            pass
    return found
