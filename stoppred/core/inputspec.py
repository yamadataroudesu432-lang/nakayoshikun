"""予想に使うファイル名とシート名の指定（config/inputs.local.toml。この PC だけの設定で、git には入れない）。

  [quote_today]                               # 入力の名前（config/sources.toml と同じ）
  files = ["抽出roid君1号_jpxquote_*.xlsx"]     # 使うファイル名。日付など毎日変わる所は * にする
  sheet = "JPX株価_現在値"                     # 使うシート名（空なら、いつもの決まり）
  only = false                                # true なら、このファイルが無いときに、いつものファイルで代わりをしない

指定が無い入力は、今までどおり config/sources.toml の決まりで選ぶ。
指定したファイルにも、列・行数・日付の確かめは今までどおり効く（別の日のファイルでは予想しない）。
load_sources（core/discover.py）がここを読んで Source に重ねるので、集める・選ぶ・読む・調べるの全部に同じ指定が効く。

シート名には * のほか、相場日（前営業日）に置き換わる YYYY-MM-DD・YYYYMMDD・MMDD を書ける。
"""
from __future__ import annotations

import fnmatch
import os
import re
import tomllib
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Iterable

LOCAL = "inputs.local.toml"
# 抽出ロイド君が付ける版の印（__HHMMSS_ハッシュ8桁）と、答え合わせ用に付ける印（__judge）は、名前の違いに数えない
_MARKS = re.compile(r"(?:__\d{6}_[0-9a-f]{8})?(?:__judge)?(?=\.[^.]+$)")
_STAMP = re.compile(r"(?<!\d)(?:20\d{6}[_-]\d{6}|20\d{2}[-_]\d{1,2}[-_]\d{1,2}|20\d{2}年\d{1,2}月\d{1,2}日|20\d{6})(?!\d)")
_EXPORT = re.compile(r"^抽出(?:roid|ロイド)君1?号?_(?P<mode>[A-Za-z][A-Za-z0-9_]*?)_(?:分割[\d*?]+_?)?(?:\*|20\d{6}|\.)")


@dataclass
class Spec:
    files: list[str] = field(default_factory=list)
    sheet: str = ""
    only: bool = False

    def __bool__(self) -> bool:
        return bool(self.files or self.sheet)


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", str(s))


def _plain(name: str) -> str:
    return _MARKS.sub("", nfc(name), count=1)


def match(name: str, pattern: str) -> bool:
    """指定したファイル名に当たるか。同じ名前か、* を使った形。英字の大文字・小文字は区別しない。"""
    p = nfc(pattern).lower()
    names = {nfc(name).lower(), _plain(name).lower()}
    return p in names or any(fnmatch.fnmatchcase(n, p) for n in names)


def dated(pattern: str) -> bool:
    """日付や時刻がそのまま入った名前か（その日のファイルにしか当たらない）。"""
    return bool(_STAMP.search(nfc(pattern)))


def to_pattern(name: str) -> str:
    """ファイル名の日付・時刻と版の印を * にする（明日のファイルにも当たるように）。"""
    return re.sub(r"\*+", "*", _STAMP.sub("*", _plain(name)))


def mode_of(pattern: str) -> str:
    """抽出ロイド君の表（抽出roid君1号_<モード>_<日時>.xlsx）なら、それを作る取得モード。分からなければ空。"""
    m = _EXPORT.match(nfc(pattern))
    return m.group("mode") if m else ""


def clean_file(text: str) -> str:
    """入力欄の1行をファイル名にする（場所ごと貼られたら名前だけ）。"""
    s = str(text).strip().strip('"').strip()
    return re.split(r"[\\/]", s)[-1].strip()


def _clean(v: Any) -> Spec:
    if not isinstance(v, dict):
        return Spec()
    raw = v.get("files", [])
    raw = [raw] if isinstance(raw, str) else raw if isinstance(raw, list) else []
    files = list(dict.fromkeys(x for x in (clean_file(r) for r in raw) if x))
    return Spec(files, str(v.get("sheet") or "").strip(), bool(v.get("only", False)) and bool(files))


def load(config_dir: str | Path) -> dict[str, Spec]:
    """指定の一覧（入力の名前 → Spec）。ファイルが無ければ空。書き方がまちがっていれば TOMLDecodeError（黙って外さない）。"""
    try:
        with open(Path(config_dir) / LOCAL, "rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        return {}
    out = {str(k): _clean(v) for k, v in data.items()}
    return {k: s for k, s in out.items() if s}


def save(config_dir: str | Path, specs: dict[str, Spec]) -> Path:
    from stoppred.extractor import _toml_value
    out = ["# 予想に使うファイル名とシート名の指定（この PC だけ。git には入れない）。",
           "# メイン画面の「設定」→「使うファイル」か python -m stoppred inputs が書く。",
           "# 指定の無い入力は config/sources.toml の決まりで選ぶ。"]
    for k, s in specs.items():
        s = _clean({"files": s.files, "sheet": s.sheet, "only": s.only})
        if s:
            out += ["", f"[{k}]", f"files = {_toml_value(s.files)}", f"sheet = {_toml_value(s.sheet)}",
                    f"only = {_toml_value(s.only)}"]
    path = Path(config_dir) / LOCAL
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("\n".join(out) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


# ---------------------------------------------------------------------------
# シート
# ---------------------------------------------------------------------------
def sheet_text(want: str, trade: date | None) -> str:
    """YYYY-MM-DD・YYYYMMDD・MMDD を相場日に置き換える。"""
    if trade is None:
        return want
    for token, fmt in (("YYYY-MM-DD", "%Y-%m-%d"), ("YYYYMMDD", "%Y%m%d"), ("MMDD", "%m%d")):
        want = want.replace(token, trade.strftime(fmt))
    return want


def pick_sheet(names: list[str], want: str, trade: date | None) -> tuple[str | None, str]:
    """(使うシート, 選べない理由)。* で2つ以上に当たるときは、どれか決められないので選ばない。"""
    from stoppred.core.discover import find_sheet
    want = sheet_text(want, trade)
    hit = find_sheet(names, want)
    if hit is not None:
        return hit, ""
    if "*" in want or "?" in want:
        hits = [n for n in names if fnmatch.fnmatchcase(nfc(n), nfc(want))]
        if len(hits) == 1:
            return hits[0], ""
        if hits:
            return None, f"指定したシート「{want}」に当たるものが {len(hits)} つある（{hits}）。1つに決まる名前にする"
    return None, f"指定したシート「{want}」が無い（あるのは {names}）"


# ---------------------------------------------------------------------------
# 抽出ロイド君のフォルダにあるファイル
# ---------------------------------------------------------------------------
_SKIP_DIRS = {"manifest", "resume", "lineage", "__pycache__"}
_EXT = {".xlsx", ".xlsm", ".xls", ".csv", ".json", ".ods"}


def walk(dirs: Iterable[str | Path], *, limit: int = 200_000) -> list[Path]:
    """フォルダの中の表のファイル（入れ子も）。同じ場所は1回だけ。"""
    out: list[Path] = []
    seen: set[str] = set()
    for base in dirs:
        for here, sub, names in os.walk(base):
            sub[:] = sorted(x for x in sub if x not in _SKIP_DIRS and not x.startswith("."))
            key = os.path.realpath(here)
            if key in seen:
                sub[:] = []
                continue
            seen.add(key)
            for n in names:
                if n.startswith((".", "~$")) or os.path.splitext(n)[1].lower() not in _EXT:
                    continue
                out.append(Path(here) / n)
                if len(out) >= limit:
                    return out
    return out


def places(root: str | Path, given: str | Path | None = None) -> list[Path]:
    """指定したファイルを探す所: 抽出ロイド君の output と、T_N_E の抽出ロイド君out（あれば）。"""
    from stoppred.collect import extractor_out_dir, load_collect_config
    root = Path(root)
    cfg = load_collect_config(root)
    out: list[Path] = []
    for tne in ((True,) if given else (False, True)):
        try:
            p = extractor_out_dir(cfg, root, given, tne=tne)
        except Exception:  # noqa: BLE001  場所が決まっていないだけ
            continue
        if p.is_dir() and p.resolve() not in [x.resolve() for x in out]:
            out.append(p)
    return out


def available(root: str | Path, text: str = "", *, limit: int = 300) -> list[tuple[Path, float]]:
    """選べるファイル（新しい順）。1銘柄1ファイルのように名前の形が同じものは、新しい1本だけ出す。"""
    q = nfc(text).strip().lower()
    best: dict[str, tuple[Path, float]] = {}
    for p in walk(places(root)):
        if q and q not in nfc(p.name).lower():
            continue
        try:
            mt = p.stat().st_mtime
        except OSError:
            continue
        key = re.sub(r"(?<=_)\d{3}[0-9A-Z](?=\.json$)", "*", to_pattern(p.name))
        if key not in best or mt > best[key][1]:
            best[key] = (p, mt)
    return sorted(best.values(), key=lambda x: (-x[1], x[0].name))[:limit]


# ---------------------------------------------------------------------------
# コマンド（python -m stoppred inputs）
# ---------------------------------------------------------------------------
def labels(root: str | Path) -> dict[str, str]:
    """入力の名前 → 画面に出す名前（config/source_info.toml の label）。sources.toml の順。"""
    from stoppred.core.discover import load_sources
    root = Path(root)
    sources, _ = load_sources(root / "config" / "sources.toml")
    try:
        with open(root / "config" / "source_info.toml", "rb") as f:
            info = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        info = {}
    return {k: str((info.get(k) or {}).get("label") or k) for k in sources}


def check(root: str | Path, day: str | date) -> tuple[bool, list[str]]:
    """data/raw/<予想日> で、指定がどのファイル・どのシートに当たるか。予想はしない。"""
    from stoppred.core.calendar import Calendar, to_date
    from stoppred.core.datefmt import default_raw
    from stoppred.core.discover import discover
    from stoppred.core.io_utils import list_sheets
    root = Path(root)
    specs = load(root / "config")
    if not specs:
        return True, ["指定は無い（いつもの決まりで選ぶ）"]
    t = to_date(day)
    trade = Calendar.load(root / "config" / "holidays.csv").prev_business_day(t)
    raw = default_raw(root, t)
    if not raw.is_dir():
        return False, [f"✗ 入力フォルダがまだ無い: {raw}（先に python -m stoppred inputs fetch --date {t}）"]
    inv = discover(raw, root / "config" / "sources.toml", require_ready=False)
    name, lines, ok = labels(root), [], True
    for k, s in specs.items():
        head = f"{name.get(k, k)}（{k}）"
        if k not in inv.sources:
            lines.append(f"✗ {head}: 知らない入力の名前")
            ok = False
            continue
        files = [f for f in inv.get(k) if not s.files or inv.sources[k].is_given(f.name)]
        if not files:
            lines.append(f"✗ {head}: 指定したファイル（{'・'.join(s.files)}）が無い")
            ok = False
            continue
        for f in files:
            line = f"✓ {head}: {f.name}"
            if s.sheet and f.path.suffix.lower() in (".xlsx", ".xlsm", ".xls", ".ods"):
                try:
                    sh, why = pick_sheet(list_sheets(f.path), s.sheet, trade)
                except Exception as e:  # noqa: BLE001
                    sh, why = None, f"Excel として開けない（{type(e).__name__}）"
                line = f"{line}［{sh}］" if sh else f"✗ {head}: {f.name}: {why}"
                ok &= bool(sh)
            lines.append(line)
    return ok, lines


def run_command(args: Any, root: Path) -> int:
    cfg = Path(root) / "config"
    name = labels(root)
    specs = load(cfg)

    def show(k: str) -> str:
        s = specs.get(k)
        if not s:
            return f"  {k:22s} {name[k]}: いつもの決まり"
        return (f"📌 {k:22s} {name[k]}: {'・'.join(s.files) or 'いつものファイル'}"
                + (f"［シート {s.sheet}］" if s.sheet else "") + ("（このファイルだけ）" if s.only else ""))

    if args.action in ("set", "clear"):
        if args.input not in name:
            print("✗ --input は次のどれか: " + "・".join(name))
            return 1
        if args.action == "clear":
            specs.pop(args.input, None)
        else:
            new = _clean({"files": args.file or [], "sheet": args.sheet or "", "only": args.only})
            if not new:
                print("✗ --file か --sheet のどちらかが要る")
                return 1
            specs[args.input] = new
            for x in new.files:
                if dated(x):
                    print(f"⚠ {x} は日付が入っているので、その日のファイルにしか当たらない（毎日使うなら {to_pattern(x)}）")
        print(f"保存した → {save(cfg, specs)}")
        print(show(args.input))
        return 0
    if args.action == "files":
        from datetime import datetime
        got = available(root, args.find or "")
        for p, mt in got:
            print(f"{datetime.fromtimestamp(mt):%m/%d %H:%M}  {p.name}   → {to_pattern(p.name)}")
        print(f"{len(got)} 本" if got else "ファイルが見つからない（抽出ロイド君の output の場所を確かめる）")
        return 0 if got else 1
    if args.action in ("check", "fetch"):
        if not args.date:
            print("✗ --date が要る（予想する日 YYYY-MM-DD）")
            return 1
        code = 0
        if args.action == "fetch":
            from stoppred.collect import run_collect
            res = run_collect(args.date, root=root, auto_extract=True if args.auto_extract else None,
                              fetch_given=args.auto_extract)
            print("\n".join(res.lines()))
            code = res.exit_code
        ok, lines = check(root, args.date)
        print("\n".join(lines))
        return code or (0 if ok else 1)
    for k in name:
        print(show(k))
    return 0
