"""メイン画面に出す中身を集める（tkinter を使わない）。

フォルダとファイルを読むだけで、何も書かない。画面は数秒おきにこれを呼び直し、変わったところだけ描き直す。

  data/raw/<日付>/            入力（collect.json・collect_judge.json）
  out/<日付>/<パターン>/       出力（predict.json・judge.json・status.json・run.log・_DONE・_JUDGED）
  out/daily.log・out/setup.log 自動実行・セットアップの記録
"""
from __future__ import annotations

import csv
import json
import os
import re
import sys
import tomllib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from stoppred.core.calendar import Calendar
from stoppred.core.datefmt import default_raw, pick_dir, scan_date_dirs
from stoppred.core.discover import is_ready, ready_state

JST = timezone(timedelta(hours=9))
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
WEEKDAY_JA = "月火水木金土日"

# 終了コードの意味（README 5章）
EXIT_TEXT = {
    0: "正常",
    1: "必須ファイルが無い・壊れている・まだ集め終わっていない",
    2: "日付照合に失敗（別の営業日のデータ）",
    3: "休場日",
    4: "条件該当が10未満（参考で補った20銘柄は出ている）",
    5: "入力のレイアウト不一致",
    7: "同じ予想日・同じパターンがほかで動いている",
}
EXIT_TODO = {
    1: "run.log の ✗ 行のファイルを取り直す（前営業日の夜間PTSがまだ出ていない日など）",
    2: "正しい日のファイルに差し替える",
    3: "何もしなくてよい",
    4: "参考の行を確認し、必要なら手動で差し替える",
    5: "status.json の列名とファイル名を見て config/layouts/ に別名を足す",
}


def exit_text(code: int | None) -> str:
    if code is None:
        return ""
    return EXIT_TEXT.get(int(code), "想定外のエラー（実行ログを見る）")


def jst_now() -> datetime:
    return datetime.now(JST)


def fmt_date(d: date) -> str:
    return f"{d.isoformat()}（{WEEKDAY_JA[d.weekday()]}）"


# ---------------------------------------------------------------------------
# 営業日
# ---------------------------------------------------------------------------
def load_calendar(root: Path) -> Calendar | None:
    """config/holidays.csv を毎回読み直す（画面からカレンダーを更新したあとも古い中身を使わないように）。"""
    path = Path(root) / "config" / "holidays.csv"
    if not path.exists():
        return None
    holidays: set[date] = set()
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                v = (row.get("date") or "").strip()
                if v:
                    holidays.add(date.fromisoformat(v))
    except (OSError, ValueError):
        return None
    return Calendar(holidays, {d.year for d in holidays})


def is_business_day(cal: Calendar | None, d: date) -> bool:
    """休場日カレンダーに無い年・カレンダーが無いときは土日だけで決める。"""
    if d.weekday() >= 5:
        return False
    if cal is None or d.year not in cal.covered_years:
        return True
    return d not in cal.holidays


def shift_business_day(cal: Calendar | None, d: date, n: int) -> date:
    step = 1 if n >= 0 else -1
    left = abs(n)
    while left:
        d += timedelta(days=step)
        if is_business_day(cal, d):
            left -= 1
    return d


def default_target(cal: Calendar | None, now: datetime | None = None, target: dict[str, Any] | None = None) -> date:
    """画面を開いたときの日付（＝予想する日）。target は config/control.toml の [target]（無ければ既定）。
    既定（auto）: 営業日の大引け 15:30 より前は今日、15:30 以降は翌営業日。休場日は次の営業日。
    夜の答え合わせは、この日がまだ来ていなければ直前の営業日で流す（judge_date）。"""
    from stoppred.control import predict_target
    n = (now or jst_now()).astimezone(JST)
    return predict_target(n, lambda d: is_business_day(cal, d), target)


def judge_date(cal: Calendar | None, d: date, now: datetime | None = None) -> date:
    """答え合わせする日: d がまだ来ていない日なら、今日以前でいちばん近い営業日。"""
    from stoppred.control import judge_day
    today = (now or jst_now()).astimezone(JST).date()
    return judge_day(d, today, lambda x: is_business_day(cal, x))


def calendar_note(cal: Calendar | None, d: date) -> str:
    if cal is None:
        return "休場日カレンダー（config/holidays.csv）が読めない。土日だけで判定"
    if d.year not in cal.covered_years:
        return f"{d.year} 年の休場日がカレンダーに無い（「休場日カレンダー更新」で入る）"
    if d.weekday() >= 5:
        return "土日（休場）"
    if d in cal.holidays:
        return "東証の休場日"
    return ""


# ---------------------------------------------------------------------------
# 設定
# ---------------------------------------------------------------------------
def _toml(path: Path) -> dict[str, Any]:
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def gui_config(root: Path) -> dict[str, Any]:
    """config/gui.toml に、画面から変えた設定 config/gui.local.toml（この PC だけ）を重ねたもの。"""
    cfg = _toml(Path(root) / "config" / "gui.toml")
    cfg.update(_toml(Path(root) / "config" / "gui.local.toml"))
    return cfg


@dataclass(frozen=True)
class StrategyInfo:
    name: str
    title: str
    horizon_days: int


def strategies(root: Path) -> list[StrategyInfo]:
    """strategies/*.toml の一覧（stop_next_day を先頭に）。"""
    out = []
    for p in sorted((Path(root) / "strategies").glob("*.toml")):
        d = _toml(p)
        out.append(StrategyInfo(d.get("name", p.stem), d.get("title", p.stem), int(d.get("horizon_days", 1))))
    out.sort(key=lambda s: (s.name != "stop_next_day", s.name))
    return out or [StrategyInfo("stop_next_day", "翌日ストップ高安", 1)]


def types_every_predict(root: Path) -> bool:
    """予想のあとに予想タイプを全部流すか（config/predict_types.toml の [run] every_predict。一覧が無ければ流さない）。"""
    from stoppred.ptypes import load_catalog
    cat = load_catalog(root)
    return bool(cat["types"]) and bool(cat["run"].get("every_predict", True))


def daily_strategies(root: Path) -> list[str]:
    """毎日の自動実行と同じパターン（環境変数 STRATEGIES、既定 stop_next_day hold_1week long_term）。"""
    names = os.environ.get("STRATEGIES", "").split() or ["stop_next_day", "hold_1week", "long_term"]
    known = {s.name for s in strategies(root)}
    return [n for n in names if n in known] or ["stop_next_day"]


def schedule_times(root: Path) -> dict[str, str]:
    s = _toml(Path(root) / "config" / "setup.toml").get("schedule", {})
    return {"predict": str(s.get("predict", "06:00")), "judge": str(s.get("judge", "19:00")),
            "calibrate": str(s.get("calibrate", "09:00")), "enabled": bool(s.get("enabled", True))}


def extractor_location(root: Path) -> tuple[str, bool]:
    """抽出ロイド君の output フォルダと、それがあるか。"""
    try:
        from stoppred.collect import extractor_out_dir, load_collect_config
        p = extractor_out_dir(load_collect_config(Path(root)), Path(root))
    except Exception as e:  # noqa: BLE001
        return f"決まっていない（{e}）", False
    return str(p), p.is_dir()


# ---------------------------------------------------------------------------
# ファイル
# ---------------------------------------------------------------------------
_JSON_CACHE: dict[str, tuple[float, int, Any]] = {}


def read_json(path: Path) -> Any:
    """JSON を読む（更新時刻と大きさが同じなら前回の中身を使う）。読めなければ None。"""
    try:
        st = path.stat()
    except OSError:
        return None
    key = str(path)
    hit = _JSON_CACHE.get(key)
    if hit and hit[0] == st.st_mtime and hit[1] == st.st_size:
        return hit[2]
    try:
        with open(path, encoding="utf-8-sig") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None                                      # 書いている途中など。次の読み直しで読める
    _JSON_CACHE[key] = (st.st_mtime, st.st_size, d)
    return d


def tail(path: Path, max_lines: int = 400, max_bytes: int = 400_000) -> str:
    """ログの最後の部分（UTF-8 で読めなければ cp932）。"""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            b = f.read()
    except OSError:
        return ""
    for enc in ("utf-8", "cp932"):
        try:
            text = b.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = b.decode("utf-8", errors="replace")
    lines = text.splitlines()
    return "\n".join(lines[-max_lines:])


def mtime_str(ts: float | None, with_date: bool = True) -> str:
    if not ts:
        return ""
    t = datetime.fromtimestamp(ts)
    return t.strftime("%m/%d %H:%M" if with_date else "%H:%M")


def iso_time(s: str | None) -> str:
    """'2026-12-08T15:56:41+09:00' → '12/08 15:56'。"""
    if not s:
        return ""
    try:
        return datetime.fromisoformat(str(s)).strftime("%m/%d %H:%M")
    except ValueError:
        return str(s)


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:,.0f} {unit}" if unit == "B" else f"{n:,.1f} {unit}"
        n /= 1024
    return str(n)


# ---------------------------------------------------------------------------
# 入力フォルダ・出力フォルダの状態
# ---------------------------------------------------------------------------
@dataclass
class FileRow:
    name: str
    size: int
    mtime: float


@dataclass
class RawState:
    path: Path
    exists: bool = False
    ready: bool = False
    why: str = ""                                            # 読んでよい・まだ読まない理由
    files: list[FileRow] = field(default_factory=list)
    collect: dict[str, Any] | None = None
    collect_judge: dict[str, Any] | None = None

    @property
    def n_files(self) -> int:
        return sum(1 for f in self.files if not f.name.startswith("_") and not f.name.startswith("collect"))

    @property
    def latest(self) -> float:
        return max((f.mtime for f in self.files), default=0.0)

    def signature(self) -> tuple:
        return (self.exists, self.ready, self.why if not self.ready and self.collect else "", len(self.files), self.latest)


def raw_state(root: Path, d: date) -> RawState:
    p = default_raw(root, d)
    rs = RawState(path=p, exists=p.is_dir())
    if not rs.exists:
        return rs
    try:
        for c in p.iterdir():
            if c.is_file():
                st = c.stat()
                rs.files.append(FileRow(c.name, st.st_size, st.st_mtime))
    except OSError:
        pass
    rs.files.sort(key=lambda f: f.name)
    rs.ready, rs.why = ready_state(p, Path(root) / "config" / "sources.toml")
    rs.collect = read_json(p / "collect.json")
    rs.collect_judge = read_json(p / "collect_judge.json")
    return rs


@dataclass
class OutState:
    path: Path
    strategy: str
    exists: bool = False
    done: bool = False
    judged: bool = False
    status: dict[str, Any] | None = None
    predict: dict[str, Any] | None = None
    judge: dict[str, Any] | None = None
    mtimes: tuple = ()

    @property
    def run_log(self) -> Path:
        return self.path / "run.log"

    def file(self, name: str) -> Path:
        return self.path / name

    @property
    def last_error(self) -> tuple[str, int, str] | None:
        """status.json が止まった記録なら (kind, 終了コード, 理由)。"""
        s = self.status or {}
        if not s or s.get("ok", True) and not s.get("error"):
            return None
        err = s.get("error") or {}
        return s.get("kind", ""), int(s.get("exit_code", err.get("exit_code", 1)) or 0), str(err.get("message", ""))

    def signature(self) -> tuple:
        return (self.exists, self.done, self.judged, self.mtimes)


OUT_FILES = ("predict.json", "judge.json", "status.json", "run.log", "_DONE", "_JUDGED",
             "predict.xlsx", "judge.xlsx")


def out_state(root: Path, d: date, strategy: str) -> OutState:
    p = Path(root) / "out" / d.isoformat() / strategy
    os_ = OutState(path=p, strategy=strategy, exists=p.is_dir())
    if not os_.exists:
        return os_
    mt = []
    for name in OUT_FILES:
        try:
            mt.append((name, (p / name).stat().st_mtime))
        except OSError:
            mt.append((name, None))
    os_.mtimes = tuple(mt)
    os_.done = (p / "_DONE").exists()
    os_.judged = (p / "_JUDGED").exists()
    os_.status = read_json(p / "status.json")
    os_.predict = read_json(p / "predict.json")
    os_.judge = read_json(p / "judge.json")
    return os_


# ---------------------------------------------------------------------------
# 日付の一覧（画面の左側）
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class DateRow:
    day: date
    raw: str        # ✓ 読み込める / … フォルダだけ / 空
    predict: str    # ✓ / ⚠4 / ✗1 / 空
    judge: str      # ✓ / ✗1 / 空


def _dated_dirs(parent: Path) -> set[date]:
    out = set()
    try:
        for c in parent.iterdir():
            if c.is_dir() and DATE_RE.match(c.name):
                try:
                    out.add(date.fromisoformat(c.name))
                except ValueError:
                    continue
    except OSError:
        pass
    return out


def predict_mark(o: OutState) -> str:
    err = o.last_error
    if o.done:
        code = (o.predict or {}).get("exit_code", 0)
        return "✓" if not code else f"⚠{code}"
    if err and err[0] == "predict":
        return f"✗{err[1]}"
    if o.predict is not None:
        return "⚠"
    return ""


def judge_mark(o: OutState) -> str:
    err = o.last_error
    if o.judged:
        return "✓"
    if err and err[0] == "judge":
        return f"✗{err[1]}"
    return ""


def list_dates(root: Path, strategy: str, extra: tuple[date, ...] = (), limit: int = 200) -> list[DateRow]:
    root = Path(root)
    raw_dirs = {d: pick_dir(ps, d) for d, ps in scan_date_dirs(root / "data" / "raw").items()}
    days = set(raw_dirs) | _dated_dirs(root / "out") | set(extra)
    srcs = root / "config" / "sources.toml"
    rows = []
    for d in sorted(days, reverse=True)[:limit]:
        rp = raw_dirs.get(d, root / "data" / "raw" / d.isoformat())
        raw = "✓" if rp.is_dir() and is_ready(rp, sources_path=srcs) else ("…" if rp.is_dir() else "")
        o = out_state(root, d, strategy)
        rows.append(DateRow(d, raw, predict_mark(o), judge_mark(o)))
    return rows


# ---------------------------------------------------------------------------
# 予想の20銘柄（提供スペースと一覧）
# ---------------------------------------------------------------------------
def view_rows(o: OutState) -> tuple[list[dict[str, Any]], bool]:
    """表示する行と、答え合わせ済みか。judge.json があればそれ（予想の列＋結果の列）、無ければ predict.json。"""
    src, judged = (o.judge, True) if o.judge else (o.predict, False)
    if not src:
        return [], False
    rows = []
    for key, direction in (("stop_high", "up"), ("stop_low", "down")):
        for r in src.get(key, []) or []:
            row = {"direction": direction, **r}
            if row.get("custom_mark"):                   # オリジナルの的中記号（core/marks.py）があればそれを出す
                row["base_mark"], row["mark"] = row.get("mark"), row["custom_mark"]
            rows.append(row)
    return rows, judged


def fmt_price(v: Any) -> str:
    """2303.5 → '2,303.5'、3240.0 → '3,240'。"""
    if v is None or v == "":
        return ""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    if f != f:                                           # NaN
        return ""
    if f == int(f):
        return f"{int(f):,}"
    return f"{f:,.1f}".rstrip("0").rstrip(".") if abs(f * 10 - round(f * 10)) < 1e-9 else f"{f:,.2f}"


def fmt_pct(v: Any, digits: int = 2) -> str:
    """0.0122 → '+1.22%'、0 → '0.00%'。"""
    if v is None or v == "":
        return ""
    try:
        f = float(v) * 100
    except (TypeError, ValueError):
        return str(v)
    if f != f:
        return ""
    s = f"{f:.{digits}f}%"
    return ("+" + s) if round(f, digits) > 0 else s


def fmt_num(v: Any, digits: int = 3) -> str:
    if v is None or v == "":
        return ""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return "" if f != f else f"{f:.{digits}f}"


def fmt_man(v: Any) -> str:
    """売買代金（円）→ '6,370万円'。"""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return ""
    if f != f:
        return ""
    return f"{f / 10000:,.0f}万円"


def display_name(r: dict[str, Any]) -> str:
    """提供スペースと同じく、参考の行は銘柄名の後ろに（参考）。predict が付けていればそのまま
    （strategies/stop_next_day.toml の reference_name_suffix）。"""
    name = str(r.get("name") or "")
    return f"{name}（参考）" if r.get("reference") and "参考" not in name else name


def remark(r: dict[str, Any]) -> str:
    """備考: ☆（場中に一時ストップ、解除されたまま引け）は「一時S高（1,300円）」（erume の書き方に合わせる）。"""
    if r.get("mark") != "☆":
        return ""
    word = "一時S高" if r.get("direction") == "up" else "一時S安"
    p = fmt_price(r.get("stop"))
    return f"{word}（{p}円）" if p else word


def summary_text(judge: dict[str, Any] | None) -> list[str]:
    """judge.json の summary → ['S高 ◎1 ☆0 〇7 ×2（到達 10%・方向 80%）', ...]。"""
    out = []
    s = (judge or {}).get("summary") or {}
    for key, title in (("stop_high", "S高"), ("stop_low", "S安")):
        g = s.get(key)
        if not g:
            continue
        marks = g.get("marks", {})
        m = " ".join(f"{k}{marks.get(k, 0)}" for k in ("◎", "☆", "〇", "×"))
        rr, dr = g.get("reach_rate"), g.get("direction_rate")
        rate = "" if rr is None else f"（到達 {rr * 100:.0f}%・方向 {dr * 100:.0f}%）"
        out.append(f"{title} {m}{rate}")
    return out


def settle_date(cal: Calendar | None, d: date, horizon_days: int) -> date:
    """d に予想したものを答え合わせする日（翌日パターンは d、1週間保有は d から5営業日目）。"""
    return shift_business_day(cal, d, horizon_days - 1) if horizon_days > 1 else d


# ---------------------------------------------------------------------------
# 画像（提供スペースの PNG など。config/gui.toml の image_dirs）
# ---------------------------------------------------------------------------
def find_images(root: Path, d: date, extra_dirs: list[str] | None = None, limit: int = 40) -> list[Path]:
    """out/<日付>/ の下の PNG と、image_dirs の中でファイル名に日付（20261210 / 2026-12-10）を含む PNG。"""
    root = Path(root)
    found: list[Path] = []
    od = root / "out" / d.isoformat()
    if od.is_dir():
        found += sorted(p for p in od.rglob("*.png") if "versions" not in p.relative_to(od).parts)   # 前の版は出さない
    keys = (d.strftime("%Y%m%d"), d.isoformat())
    for s in extra_dirs or []:
        p = Path(s).expanduser()
        p = p if p.is_absolute() else (root / p)
        if not p.is_dir():
            continue
        try:
            found += sorted(c for c in p.rglob("*.png") if any(k in c.name for k in keys))
        except OSError:
            continue
    seen, out = set(), []
    for f in found:
        if f not in seen:
            seen.add(f)
            out.append(f)
    return out[:limit]


# ---------------------------------------------------------------------------
# ボタンで流すコマンド
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Step:
    label: str
    args: tuple[str, ...]          # python -m stoppred の後ろ
    ok_codes: tuple[int, ...] = ()  # 空でなければ、終了コードがこの中に無いときに残りの工程を流さない（一括ボタン）


@dataclass
class Options:
    dry_run: bool = False
    strict: bool = False
    wait_min: float = 0
    force: bool = False
    allow_missing: bool = False     # 足りなくても代用して予想する（predict --allow-missing）


def build_job(kind: str, d: date, strategy: str, opts: Options, *, root: Path,
              cal: Calendar | None = None) -> list[Step]:
    """ボタン1つ分のコマンドの並び。kind は下の JOB_TITLES のキー。"""
    ds = d.isoformat()
    dry = ("--dry-run",) if opts.dry_run else ()
    wait = ("--wait-min", f"{opts.wait_min:g}") if opts.wait_min else ()
    force = ("--force",) if opts.force else ()
    # 「代用して予想」と「警告も停止扱い」は一緒に使えない（predict の引数も排他）。代用を優先する
    strict = ("--strict",) if opts.strict and not opts.allow_missing else ()
    allow = ("--allow-missing",) if opts.allow_missing else ()
    infos = {s.name: s for s in strategies(root)}
    # 答え合わせは相場が終わった日だけ。大引け後に翌営業日を表示しているときは直前の営業日で流す
    jd = judge_date(cal, d) if kind in ("judge", "evening", "collect_judge", "factcheck") else d
    js = jd.isoformat()
    jnote = f"（{js} の分）" if jd != d else ""

    def predict(st: str) -> Step:
        label = f"予想（{st}" + ("・足りなければ代用" if allow else "") + "）"
        return Step(label, ("predict", "--date", ds, "--strategy", st, *strict, *allow, *dry))

    def collect(purpose: str) -> Step:
        label = "予想用のデータを取り込む" if purpose == "predict" else "答え合わせ用のデータを取り込む" + jnote
        extra = ("--for", "judge") if purpose == "judge" else ()
        return Step(label, ("collect", "--date", js if purpose == "judge" else ds, *extra, *wait, *force, *dry))

    def types_after() -> list[Step]:
        """予想のあとに予想タイプを全部流す（config/predict_types.toml [run] every_predict。試しに流すときは流さない）。"""
        if opts.dry_run or not types_every_predict(root):
            return []
        return [Step("予想タイプを全部流す（一覧の全タイプ・低い優先度）", ("types", "run", "--date", ds))]

    if kind == "collect":
        return [collect("predict")]
    if kind == "inputs_fetch":
        return [Step("指定したファイルを抽出ロイド君から持ってくる", ("inputs", "fetch", "--date", ds, "--auto-extract"))]
    if kind == "predict":
        return [predict(strategy), *types_after()]
    if kind == "types_run":
        return [Step("予想タイプを全部流す（一覧の全タイプ・低い優先度）", ("types", "run", "--date", ds))]
    if kind == "types_run_force":
        return [Step("予想タイプを全部流し直す（長期も）", ("types", "run", "--date", ds, "--force"))]
    if kind == "types_judge":
        return [Step("予想タイプの答え合わせ", ("types", "judge"))]
    if kind == "collect_judge":
        return [collect("judge")]
    if kind == "judge":
        h = infos.get(strategy, StrategyInfo(strategy, strategy, 1)).horizon_days
        t = settle_date(cal, jd, h)
        label = f"答え合わせ（{strategy}）" + (f"：{js} の予想を {t.isoformat()} の終値で" if t != jd else jnote)
        return [Step(label, ("judge", "--date", t.isoformat(), "--strategy", strategy, *dry))]
    if kind == "morning":                               # scripts/daily_predict と同じ並び
        return [Step("休場日カレンダーの確認", ("calendar", "--quiet")), collect("predict"),
                *[predict(s) for s in daily_strategies(root)], *types_after()]
    if kind == "evening":                               # scripts/daily_judge と同じ並び
        return [collect("judge"),
                *[Step(f"答え合わせ（{s}）{jnote}", ("judge", "--date", js, "--strategy", s, "--skip-missing", *dry))
                  for s in daily_strategies(root)],
                *([] if opts.dry_run or not types_every_predict(root) else [Step("予想タイプの答え合わせ", ("types", "judge"))])]
    if kind == "calibrate":
        return [Step(f"較正（{strategy}）", ("calibrate", "--strategy", strategy))]
    if kind == "calendar":
        return [Step("休場日カレンダー更新", ("calendar",))]
    if kind == "calendar_refresh":
        return [Step("休場日カレンダーを作り直す", ("calendar", "--refresh"))]
    if kind == "calendar_check":
        return [Step("休場日カレンダーの確認", ("calendar", "--check"))]
    if kind == "check_layout":
        return [Step("入力の検査", ("check-layout", "--raw", str(default_raw(root, d)),
                                   "--date", ds, "--strategy", strategy))]
    if kind == "doctor":
        return [Step("運用チェック", ("doctor", "--date", ds))]
    if kind == "setup":
        return [Step("セットアップ", ("setup", "--no-open"))]   # この画面から流すので、もう1枚は開かない
    if kind == "unschedule":
        return [Step("自動実行を消す", ("setup", "--unschedule"))]
    # ---- 予想のトリガー（ボタン）とオプション機能（config/control.toml。docs/トリガーとオプション機能.md）
    if kind == "force_predict":
        from stoppred.control import load_control
        notify = "on" if load_control(root)["force"].get("notify") else "off"
        return [Step(f"強制的に予想を出す（{strategy}）",
                     ("predict", "--date", ds, "--strategy", strategy, "--force", "--notify", notify, *dry))]
    if kind == "factcheck":
        return [Step(f"結果配信のファクトチェック（{strategy}）{jnote}", ("factcheck", "--date", js, "--strategy", strategy))]
    if kind in ("url_analyze", "url_extract"):
        purpose = url_purpose(d)
        act = "analyze" if kind == "url_analyze" else "extract"
        label = ("取得できなかったURLの一括解析" if act == "analyze" else "取得できなかったURLの一括抽出") + \
            f"（{'予想用' if purpose == 'predict' else '答え合わせ用'}）"
        return [Step(label, ("urls", act, "--date", ds, "--for", purpose))]
    if kind.startswith("image"):                       # image / image_both / image_separate / image_up / image_down
        split = kind.split("_", 1)[1] if "_" in kind else ""
        from stoppred.imaging import SPLITS
        return [Step("画像を書き出す" + (f"（{SPLITS[split]}）" if split in SPLITS else ""),
                     ("image", "--date", ds, "--strategy", strategy, *(("--split", split) if split in SPLITS else ())))]
    if kind == "extract":
        return [Step("抽出ロイド君で抽出", ("extractor", "run", "--date", ds))]
    if kind == "cleanup":
        return [Step("いらないデータの削除", ("cleanup", "--yes"))]
    if kind == "scout":                                 # 新しい銘柄を探す（AI の解説は設定で有効なときだけ）
        return [Step("新しい銘柄を探す", ("scout", "--date", ds, *dry))]
    if kind == "backtest":
        start = shift_business_day(cal, d, -20)
        return [Step(f"バックテスト（{strategy}）",
                     ("backtest", "--from", start.isoformat(), "--to", ds, "--strategy", strategy))]
    if kind == "export":                                # 窓を通さないときは config/export.toml の項目・形式
        from stoppred.export import load_settings
        c = load_settings(root)
        return [export_step(d, strategy, c["items"] or None, c["formats"], str(c.get("dest") or ""))]
    raise ValueError(f"知らない操作: {kind}")


# ---------------------------------------------------------------------------
# 一括ボタン（メイン画面の「予想を出す」「結果を出す」のボックス）
# 工程の選び方・予想の種類・結果画像の種類・erume の配信のしかたは config/gui.local.toml の bulk_* に残す。
# ---------------------------------------------------------------------------
# (キー, 画面の言葉, 最初の状態)。予想する・答え合わせ もはずせる（画像と配信だけやり直すときのため）
BULK_STEPS = {
    "predict": (("extract", "先に抽出ロイド君で抽出する", False),
                ("collect", "予想に使うデータを取り込む", True),
                ("run", "予想する", True),
                ("image", "予想の画像を作る", True),
                ("erume", "erume で配信予約", True)),
    "result": (("extract", "先に抽出ロイド君で抽出する", False),
               ("collect", "結果に使うデータを取り込む", True),
               ("run", "答え合わせ", True),
               ("image", "結果の画像を作る", True),
               ("erume", "erume で配信予約", True)),
}
BULK_ALL = "all"                       # 予想の種類: 毎日の全パターン
BULK_TYPE = "type:"                    # 予想の種類: 予想タイプ（config/predict_types.toml）。type:4 など
ERUME_STRATEGY = "stop_next_day"       # erume が配るのはこのパターンの画像（T_N_E の <予想日>.png）
ERUME_MODES = {"register": "配信予約まで（erume の画面で承認したときだけ登録）",
               "draft": "下書きまで（配信はしない）", "check": "確認だけ（エルメに保存しない）"}
TIMING_CHOICES = ("erumeの設定どおり", "すぐ", "前回と同じ")


def predict_kinds(root: Path) -> list[tuple[str, str]]:
    """予想の種類の選択肢（キー, 画面の言葉）。予想パターン（strategies/*.toml）と、オンの予想タイプ。
    どちらもファイルから毎回作るので、パターンやタイプが増えればそのまま選択肢に出る。"""
    out = [(s.name, f"{s.title}（{s.name}）") for s in strategies(root)]
    daily = daily_strategies(root)
    if len(daily) > 1:
        out.append((BULK_ALL, "毎日の全パターン（" + "・".join(daily) + "）"))
    try:
        from stoppred.ptypes import enabled_map, load_catalog
        cat = load_catalog(root)
        on = enabled_map(root, cat)
        for t in cat["types"]:
            if on.get(t.id, True):
                out.append((BULK_TYPE + t.id, f"予想タイプ {t.id}: {t.title}"))
    except Exception:  # noqa: BLE001  一覧が読めなくても予想パターンは選べる
        pass
    return out


def bulk_strategies(root: Path, kind: str) -> list[str]:
    """予想の種類 → 流す予想パターン。予想タイプは本番の予想（stop_next_day）の入力で流す。"""
    if kind == BULK_ALL:
        return daily_strategies(root)
    names = {s.name for s in strategies(root)}
    if kind in names:
        return [kind]
    return [ERUME_STRATEGY if ERUME_STRATEGY in names else (sorted(names) or [ERUME_STRATEGY])[0]]


def bulk_type_id(kind: str) -> str:
    return kind[len(BULK_TYPE):] if kind.startswith(BULK_TYPE) else ""


def bulk_can(root: Path, kind: str, step: str) -> tuple[bool, str]:
    """この予想の種類でこの工程ができるか（できないときは画面に出すわけ）。"""
    tid = bulk_type_id(kind)
    if step in ("image", "erume") and tid and tid != "1":
        return False, "予想タイプの画像はまだ無い（画像と配信は予想パターンのとき）"
    if step == "erume" and ERUME_STRATEGY not in bulk_strategies(root, kind):
        return False, f"erume が配るのは {ERUME_STRATEGY} の画像だけ"
    return True, ""


def bulk_settings(cfg: dict[str, Any]) -> dict[str, Any]:
    """config/gui.local.toml の bulk_* を読む（無ければ最初の状態）。"""
    out: dict[str, Any] = {"kind": str(cfg.get("bulk_kind") or ERUME_STRATEGY)}
    for which, steps in BULK_STEPS.items():
        saved = cfg.get(f"bulk_{which}_steps")
        if isinstance(saved, list):
            out[which] = {k for k, _t, _d in steps if k in saved}
        else:
            out[which] = {k for k, _t, d in steps if d}
    split = str(cfg.get("bulk_result_image") or "both")
    out["result_image"] = split if split in ("both", "separate", "up", "down") else "both"
    mode = str(cfg.get("bulk_erume_mode") or "register")
    out["erume_mode"] = mode if mode in ERUME_MODES else "register"
    out["predict_time"] = str(cfg.get("bulk_predict_time") or TIMING_CHOICES[0])
    out["result_time"] = str(cfg.get("bulk_result_time") or TIMING_CHOICES[0])
    out["erume_test"] = bool(cfg.get("bulk_erume_test", False))   # erume のテスト用のタグに送る（本番には送らない）
    return out


def extract_modes(root: Path) -> tuple[str, str]:
    """抽出ロイド君のモード（予想用, 結果用）。config/collect.toml の [auto_extract] predict_mode / judge_mode。"""
    try:
        from stoppred.collect import load_collect_config
        ae = load_collect_config(root).get("auto_extract") or {}
    except Exception:  # noqa: BLE001
        ae = {}
    return str(ae.get("predict_mode") or "batch_stop_pre"), str(ae.get("judge_mode") or "batch_stop")


def build_bulk(which: str, d: date, kind: str, chosen: set[str], opts: Options, *, root: Path,
               cal: Calendar | None = None, result_image: str = "both", erume_mode: str = "register",
               timing: str = "", erume_test: bool = False) -> list[Step]:
    """一括ボタン1つ分の工程。which = predict（予想を出す）/ result（結果を出す）。
    予想する・答え合わせ・画像・erume は、失敗したら後ろを流さない（ok_codes）。試し実行のときは画像と erume を流さない。"""
    from stoppred.erume_deliver import norm_timing
    root = Path(root)
    strats = bulk_strategies(root, kind)
    tid = bulk_type_id(kind)
    infos = {s.name: s for s in strategies(root)}
    pmode, jmode = extract_modes(root)
    steps: list[Step] = []
    t = norm_timing(timing)
    tm = (("--timing", t) if t else ()) + (("--test",) if erume_test else ())
    if which == "predict":
        ds = d.isoformat()
        base = build_job("collect", d, strats[0], opts, root=root, cal=cal)
        if "extract" in chosen:
            steps.append(Step("抽出ロイド君で抽出（予想用）", ("extractor", "run", "--mode", pmode, "--date", ds, "--no-collect")))
        if "collect" in chosen:
            steps += base
        if "run" in chosen:
            for st in strats:
                p = build_job("predict", d, st, opts, root=root, cal=cal)[0]
                steps.append(Step(p.label, p.args, ok_codes=(0, 4)))
            if tid:
                steps.append(Step(f"予想タイプ {tid} を流す", ("types", "run", "--date", ds, "--only", tid)))
            elif not opts.dry_run and types_every_predict(root):
                steps.append(Step("予想タイプを全部流す（一覧の全タイプ・低い優先度）", ("types", "run", "--date", ds)))
        if opts.dry_run:
            return steps
        if "image" in chosen and bulk_can(root, kind, "image")[0]:
            for st in strats:
                steps.append(Step(f"予想の画像を作る（{st}）", ("image", "--date", ds, "--strategy", st, "--kind", "predict"),
                                  ok_codes=(0,)))
        if "erume" in chosen and bulk_can(root, kind, "erume")[0]:
            steps.append(Step("erume で配信予約（朝の配信）", ("erume", "--kind", "morning", "--date", ds,
                                                         "--mode", erume_mode, *tm), ok_codes=(0,)))
        return steps
    if which != "result":
        raise ValueError(f"知らない一括ボタン: {which}")
    jd = judge_date(cal, d)
    js = jd.isoformat()
    if "extract" in chosen:
        steps.append(Step(f"抽出ロイド君で抽出（結果用・{js}）", ("extractor", "run", "--mode", jmode, "--date", js, "--no-collect")))
    if "collect" in chosen:
        steps += build_job("collect_judge", d, strats[0], opts, root=root, cal=cal)
    if "run" in chosen:
        if kind == BULK_ALL:
            for s in build_job("evening", d, strats[0], opts, root=root, cal=cal)[1:]:
                steps.append(Step(s.label, s.args, ok_codes=() if s.args[0] == "types" else (0, 4)))
        else:
            for st in strats:
                j = build_job("judge", d, st, opts, root=root, cal=cal)[0]
                steps.append(Step(j.label, j.args, ok_codes=(0, 4)))
            if tid or (not opts.dry_run and types_every_predict(root)):
                steps.append(Step("予想タイプの答え合わせ", ("types", "judge")))
    if opts.dry_run:
        return steps
    from stoppred.imaging import SPLITS
    split = result_image if result_image in SPLITS else "both"
    if "image" in chosen and bulk_can(root, kind, "image")[0]:
        for st in strats:
            if infos.get(st, StrategyInfo(st, st, 1)).horizon_days > 1:
                continue                                   # 1週間保有などは決済日まで結果が出ない
            steps.append(Step(f"結果の画像を作る（{st}・{SPLITS[split]}）",
                              ("image", "--date", js, "--strategy", st, "--kind", "judge", "--split", split),
                              ok_codes=(0,)))
    if "erume" in chosen and bulk_can(root, kind, "erume")[0]:
        steps.append(Step("erume で配信予約（結果の配信）", ("erume", "--kind", "result", "--date", js,
                                                        "--mode", erume_mode, *tm), ok_codes=(0,)))
    return steps


JOB_TITLES = {
    "collect": "予想用のデータを取り込む",
    "inputs_fetch": "指定したファイルを抽出ロイド君から持ってくる",
    "predict": "予想する",
    "collect_judge": "答え合わせ用のデータを取り込む",
    "judge": "答え合わせ",
    "morning": "朝の処理をまとめて",
    "evening": "夜の処理をまとめて",
    "calibrate": "較正（到達率表の更新案）",
    "calendar": "休場日カレンダー更新",
    "calendar_refresh": "休場日カレンダーを作り直す",
    "calendar_check": "休場日カレンダーの確認",
    "check_layout": "入力の検査",
    "setup": "セットアップ",
    "doctor": "運用チェック",
    "unschedule": "自動実行を消す",
    "backtest": "バックテスト（直近20営業日）",
    "export": "予想データのダウンロード",
    "force_predict": "強制的に予想を出す",
    "factcheck": "結果配信のファクトチェック",
    "url_analyze": "取得できなかったURLの一括解析",
    "url_extract": "取得できなかったURLの一括抽出",
    "extract": "抽出ロイド君で抽出",
    "cleanup": "いらないデータの削除",
    "image": "画像を書き出す",
    "scout": "新しい銘柄を探す",
    "types_run": "予想タイプを全部流す",
    "types_run_force": "予想タイプを全部流し直す（長期も）",
    "types_judge": "予想タイプの答え合わせ",
}
BULK_TITLES = {"predict": "予想を出す（一括）", "result": "結果を出す（一括）"}

# ボタンのトリガー（config/control.toml の [trigger] on_button）で止める操作
BUTTON_TRIGGER_KINDS = {"predict", "morning", "force_predict"}


def url_purpose(d: date, now: datetime | None = None) -> str:
    """表示中の日 d の「取得できなかった URL」を、予想用・答え合わせ用のどちらで見るか。
    d の 15:30 を過ぎていれば答え合わせ用、それより前は予想用。"""
    n = now or jst_now()
    n = n.replace(tzinfo=None) if n.tzinfo else n
    return "judge" if n >= datetime(d.year, d.month, d.day, 15, 30) else "predict"


def control_config(root: Path) -> dict[str, Any]:
    from stoppred.control import load_control
    return load_control(root)


def export_step(d: date, strategy: str, items: list[str] | None, formats: list[str],
                dest: str = "") -> Step:
    """「予想データのダウンロード」の1ステップ。items=None なら一括（全部）。"""
    what = ("--all",) if items is None else ("--items", ",".join(items))
    label = "予想データのダウンロード（" + ("一括" if items is None else f"{len(items)}項目") \
        + "・" + "・".join({"xlsx": "Excel", "csv": "CSV"}.get(f, f) for f in formats) + "）"
    extra = ("--dest", dest) if dest else ()
    return Step(label, ("export", "--date", d.isoformat(), "--strategy", strategy, *what,
                        "--format", ",".join(formats), *extra))


def export_dir(root: Path, d: date, strategy: str, dest: str = "") -> Path:
    """ダウンロードの書き出し先（config/export.toml の dest。空なら out/日付/パターン/export）。"""
    if dest:
        p = Path(dest)
        return p if p.is_absolute() else Path(root) / p
    return Path(root) / "out" / d.isoformat() / strategy / "export"


def child_python() -> str:
    """ボタンで流すコマンドの Python。pythonw.exe（画面なし）で開いたときは隣の python.exe を使う。"""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        p = exe.with_name("python.exe")
        if p.exists():
            return str(p)
    return str(exe)


def command_line(step: Step) -> list[str]:
    return [child_python(), "-m", "stoppred", *step.args]


def shown_command(step: Step) -> str:
    """ログに出すコマンド（python -m stoppred …）。"""
    parts = []
    for a in step.args:
        parts.append(f'"{a}"' if (" " in a or not a) else a)
    return "python -m stoppred " + " ".join(parts)


# ---------------------------------------------------------------------------
# 自動実行の登録状況（schtasks / crontab。少し時間がかかるので画面は別スレッドで呼ぶ）
# ---------------------------------------------------------------------------
def run_hidden(cmd: list[str], input_text: str | None = None, timeout: float = 30) -> tuple[int, str]:
    """コマンドを流して (終了コード, 出力)。Windows では黒い画面を出さない（画面なしの pythonw から呼ぶため）。"""
    import subprocess

    from stoppred.tools.setup_env import _decode
    kw = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if sys.platform.startswith("win") else {}
    try:
        p = subprocess.run(cmd, input=input_text.encode("utf-8") if input_text is not None else None,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout, **kw)
    except FileNotFoundError:
        return 127, f"{cmd[0]} が見つからない"
    except subprocess.TimeoutExpired:
        return 124, f"{cmd[0]} が {timeout} 秒で終わらなかった"
    return p.returncode, _decode(p.stdout or b"")


def schedule_status(root: Path, system: str | None = None, run=None) -> list[str]:
    import platform

    from stoppred.tools.setup_env import CRON_BEGIN, CRON_END, TASKS
    system = system or platform.system()
    run = run or run_hidden
    out = []
    if system == "Windows":
        for t in TASKS:
            code, text = run(["schtasks", "/Query", "/TN", t.name, "/FO", "CSV", "/NH"])
            if code != 0:
                out.append(f"✗ 「{t.name}」は登録されていない")
                continue
            cells = next(csv.reader([ln for ln in text.splitlines() if ln.strip()][-1:] or [""]), [])
            nxt = cells[1] if len(cells) > 1 else ""
            state = cells[2] if len(cells) > 2 else ""
            out.append(f"✓ 「{t.name}」 次回 {nxt}　{state}".rstrip())
        return out
    code, text = run(["crontab", "-l"])
    if code == 127:
        return ["⚠ crontab が無い"]
    lines = text.splitlines() if code == 0 else []
    if CRON_BEGIN not in [ln.strip() for ln in lines]:
        return ["✗ crontab に登録されていない（セットアップで登録する）"]
    inside, keep = False, []
    for ln in lines:
        if ln.strip() == CRON_BEGIN:
            inside = True
            continue
        if ln.strip() == CRON_END:
            break
        if inside and ln.strip():
            keep.append("✓ " + ln.strip())
    return keep


__all__ = ["DateRow", "EXIT_TEXT", "OutState", "Options", "RawState", "Step", "build_job", "default_target", "judge_date",
           "find_images", "fmt_pct", "fmt_price", "list_dates", "load_calendar", "out_state", "raw_state",
           "remark", "schedule_status", "settle_date", "shift_business_day", "strategies", "view_rows"]


# ---------------------------------------------------------------------------
# 入力データの集まり具合と信用度（core/readiness.py）。入力フォルダが変わったときだけ数え直す
# ---------------------------------------------------------------------------
_READINESS: dict[str, tuple[tuple, Any]] = {}


def raw_signature(root: Path, d: date) -> tuple:
    p = default_raw(root, d)
    try:
        st = p.stat()
        names = os.listdir(p)
    except OSError:
        return (str(p), None)
    try:
        spec = (Path(root) / "config" / "inputs.local.toml").stat().st_mtime    # 使うファイルの指定を変えたら数え直す
    except OSError:
        spec = 0
    # 読めるかどうかは時間がたつだけでも変わる（書き終わってから settle_sec 秒）ので、これも見る
    return (str(p), st.st_mtime, len(names), is_ready(p, sources_path=Path(root) / "config" / "sources.toml"), spec)


def readiness(root: Path, d: date, cal: Calendar | None):
    """core.readiness.assess の結果。同じフォルダの中身なら前の結果を返す（ファイルが多いと数秒かかるため）。"""
    from stoppred.core.readiness import assess
    sig = raw_signature(root, d)
    hit = _READINESS.get(sig[0])
    if hit and hit[0] == sig:
        return hit[1]
    r = assess(default_raw(root, d), d, Path(root), cal=cal)
    _READINESS[sig[0]] = (sig, r)
    return r


def forget_readiness() -> None:
    """数え直させる（「数え直す」ボタン）。"""
    _READINESS.clear()


def cached_readiness(root: Path, d: date):
    """数え直さずに、前の結果があれば返す（無ければ None）。画面を止めないため。"""
    sig = raw_signature(root, d)
    hit = _READINESS.get(sig[0])
    return hit[1] if hit and hit[0] == sig else None


def source_info(root: Path) -> dict[str, Any]:
    """config/source_info.toml（取得元・代用のしかた・掛け率）。"""
    from stoppred.core.readiness import load_info
    return load_info(root)


def quality_text(predict: dict[str, Any]) -> str:
    """predict.json の data_quality を1行に（例「データ: レベル 2/5・信用度 48%・代用 夜間PTS・空売り規制（東証の確定分）」）。"""
    dq = (predict or {}).get("data_quality") or {}
    if not dq:
        return ""
    text = f"データ: レベル {dq.get('level', '－')}/5・信用度 {pct(dq.get('confidence'))}"
    labels = {i.get("logical"): i.get("label", i.get("logical")) for i in dq.get("items", []) or []}
    subs = [labels.get(k, k) for k in dq.get("substituted", []) or []]
    if subs:
        text += "・代用 " + "・".join(subs)
    return text


def data_notes_text(predict: dict[str, Any], top: int = 3) -> str:
    """予想に使ったデータの古い・無いもの（core/freshness.py）の名前を1行に。カードが縦に伸びないように中身は書かない。"""
    from stoppred.core.freshness import notes_of
    names = [re.split(r"（\d\d/\d\d の分）が|が古い（", t)[0] for t in notes_of((predict or {}).get("warnings"))]
    if not names:
        return ""
    more = " ほか" if len(names) > top else ""
    return f"⚠ 古い・無いデータ {len(names)} 件: {'・'.join(names[:top])}{more}（詳しくは predict.xlsx の「説明」）"


def level_view(r: Any, predict: dict[str, Any] | None, pred_mtime: float | None, raw_latest: float) -> dict[str, Any]:
    """画面に出すレベル・信用度。入力フォルダが予想のあと変わっていなければ、予想で実際に使った値（predict.json の
    data_quality）を出す。ファイルはあっても中身が読めずに代用した入力は、流してみないと分からないため。"""
    v = {"level": r.level, "level_text": r.level_text, "confidence": r.confidence, "coverage": r.coverage,
         "actual": False, "subs": {}, "unused": {}, "how": {}, "estimate": r.confidence}
    dq = (predict or {}).get("data_quality") or {}
    if dq and pred_mtime and raw_latest <= pred_mtime + 1:
        try:
            v.update(level=int(dq.get("level", r.level)), level_text=str(dq.get("level_text", r.level_text)),
                     confidence=float(dq.get("confidence", r.confidence)),
                     coverage=float(dq.get("coverage", r.coverage)), actual=True)
        except (TypeError, ValueError):
            return v
        v["subs"] = {i.get("logical"): str(i.get("reason") or "") for i in dq.get("items", []) or []
                     if i.get("status") == "substituted"}
        # 何で代用したか（当日の4本値を JPX株価の日足・JPXクオートなどから作ったとき。loaders/substitute.py）
        v["how"] = {i.get("logical"): str(i.get("how") or "") + (f"・信用度の掛け率 {pct(i['keep'])}" if i.get("keep") is not None else "")
                    for i in dq.get("items", []) or [] if i.get("status") == "substituted" and i.get("how")}
        # ファイルはあるのに予想で使えなかったもの（必須は代用・推奨は使わずに続けた）。見積もりより信用度が下がる元
        v["unused"] = {i.get("logical"): str(i.get("reason") or "") for i in dq.get("items", []) or []
                       if i.get("status") in ("substituted", "dropped")}
    return v


def fill_placeholders(text: str, trade: date | None) -> str:
    """source_info.toml の <相場日> を実際の日付（YYYY-MM-DD）にする。分からなければそのまま。"""
    if not text or trade is None:
        return text or ""
    return text.replace("<相場日>", trade.isoformat())


def level_color(level: int) -> str:
    return {5: "#1E7B34", 4: "#1E7B34", 3: "#B36B00", 2: "#C0392B", 1: "#C0392B"}.get(level, "#7A7A7A")


def pct(v: Any) -> str:
    try:
        return f"{float(v) * 100:.0f}%"
    except (TypeError, ValueError):
        return "－"


# ---------------------------------------------------------------------------
# カーソルを合わせたときの説明（app.py の Tooltip が使う。キーは画面の部品ごと）
# ---------------------------------------------------------------------------
HELP: dict[str, str] = {
    # 上の帯
    "nav.prev": "前の営業日を表示する（休場日は飛ばす）。",
    "nav.next": "次の営業日を表示する（休場日は飛ばす）。",
    "nav.today": "今日を表示する。休場日なら次の営業日。",
    "nav.date": "表示する日（予想する日）。YYYY-MM-DD で打って Enter でも移れる。",
    "nav.strategy": "予想パターン。stop_next_day は翌日のストップ高・安、hold_1week は1週間持つ予想、long_term は3か月持つ長期目線の予想。",
    "stats.bar": "直近1週間・1カ月・1年（今日から数えた日数、予想した日で数える）の成績。"
                 "件数は結果の出た予想の数、利益は予想した方向に前日終値で建てて当日終値で決済したときの騰落率の平均"
                 "（S安予想は下がれば +）。記号は的中列の記号の割合（◎☆〇× と、「表示 → 的中記号の設定」で足したオリジナルの記号）。"
                 "材料は data/history/<パターン>/records.csv。メニュー「表示」で出す・出さないを切り替えられる。",
    "nav.refresh": "フォルダを読み直して表示を新しくする（数秒ごとに自動でも読み直している）。",
    "zoom.minus": "画面の文字・表を 10% 小さくする（Ctrl+−。50% まで）。選んだ倍率は次に開いたときも同じ。",
    "zoom.plus": "画面の文字・表を 10% 大きくする（Ctrl+＋。200% まで）。選んだ倍率は次に開いたときも同じ。",
    "zoom.reset": "いまの表示倍率。押すと 100% に戻る（Ctrl+0）。",
    # 左の一覧
    "list.dates": "日付ごとの状態。入力＝データが集まったか、予想＝予想ができたか（_DONE）、"
                  "答合せ＝答え合わせが済んだか（_JUDGED）。✓ 済み・⚠ 警告つき・✗ 止まった（数字は終了コード）。"
                  "クリックするとその日を表示する。",
    # カード
    "card.raw": "抽出ロイド君の取得から集めた入力（data/raw/日付/）。集め終わるか、"
                "手で置いたファイルが書き終わって 60 秒たつと、自動で「読み込める」になる。",
    "card.level": "予想に使うデータがどれだけそろったか。レベル 5＝全部そろった・4＝必須はそろった・"
                  "3〜1＝必須の一部を代わりのもので済ませる（数字が小さいほど信用度が低い）・0＝予想できない。"
                  "信用度は、全部そろったときの予想と同じ銘柄がどれだけ残るかの目安（過去7日で測った値。当たる確率ではない）。"
                  "足りないものは「足りないデータ」タブに取得元つきで出る。",
    "card.pred": "この日の予想（out/日付/パターン/）。_DONE は「予想を書き終わった」の合図で、erume はこれを見て配信する。"
                 "代用して予想したときは、使ったデータのレベルと信用度も出る。",
    "card.judge": "予想の答え合わせ（大引け後）。◎ 終値ストップ・☆ 一時ストップ・〇 方向は当たり・× 外れ。",
    "card.auto": "Windows のタスク スケジューラ（macOS・Linux は crontab）に登録した毎日の自動実行。"
                 "画面を閉じていても決まった時刻に動く。",
    # 操作
    "btn.collect": "① 抽出ロイド君の取得記録（output/manifest）と、data・output フォルダの中の前日・当日の日付フォルダ"
                   "（2026-12-13・20261213・2026年12月13日 など、どの書き方でも）から、この日の予想に使うファイルを "
                   "data/raw/日付/ に集める（python -m stoppred collect）。",
    "btn.predict": "② 集めたデータから翌営業日のストップ高10・ストップ安10を予想して、predict.json・predict.xlsx と _DONE を書く"
                   "（python -m stoppred predict）。「足りなくても代用して予想する」に印があれば、足りないデータを代わりのもので済ませる。",
    "btn.morning": "毎朝の自動実行と同じ並びで、休場日カレンダーの確認 → ① → ② を続けて流す。",
    "btn.collect_judge": "③ 大引け後の4本値（答え）を data/raw/日付/ に集める（collect --for judge）。",
    "btn.judge": "④ 予想と大引け後の値段を比べて ◎☆〇× を付け、judge.json・judge.xlsx と _JUDGED を書く（python -m stoppred judge）。",
    "btn.evening": "毎晩の自動実行と同じ並びで、③ → ④ を続けて流す。",
    "btn.calibrate": "これまでの予想記録から到達率表の更新案を出す。設定は書き換えない（較正）。",
    "btn.calendar": "東証の休場日カレンダー（config/holidays.csv）に、まだ入っていない年を足す。",
    "btn.check_layout": "この日の入力ファイルの列や形が、いつもと変わっていないか調べる（check-layout）。",
    "btn.setup": "初期設定をもう一度やる（フォルダ・休場日・抽出ロイド君の場所・毎日の自動実行の登録・動作確認）。",
    "btn.scout": "今日の予想に入っていない銘柄から、上昇・下落の兆し（材料・PTS・ストップタッチ・高値圏引け・需給・業種）が"
                 "重なる銘柄を点数順に出す（scout）。予想とは別の参考。ローカルAIを設定でオンにしていれば、上位に短い解説を付ける"
                 "（オフなら AI は一切使わない）。優先度を下げて動かす。結果は out/<日付>/scout/（scout.csv は Excel で開ける）。",
    "btn.doctor": "毎日の流れが回っているかを、表示している日までの5営業日分まとめて確かめる（doctor）。"
                  "抽出ロイド君の「大引け後」「予想直前」が何時に動いたか・夜間PTSと4本値が待ち時間に間に合ったか・"
                  "予想と答え合わせが自動実行で出たか・erume への知らせが届いたか。何も書き換えない。結果は out/doctor.log。",
    "btn.stop": "流している処理を止める。",
    # 予想のトリガー・オプション機能（config/control.toml。メニュー「設定」で切り替え）
    "btn.force_predict": "強制的に予想を出す: 必須のデータが足りなくても代わりのもので済ませ、集め終わっていなくても読み、"
                         "予想信頼度の基準（outputs.toml の min_confidence）でも止めずに _DONE を置く（predict --force）。"
                         "status.json に forced が残る。erume に送るかは「設定」→「オプション機能」。",
    "btn.stop_analysis": "分析の中断: この画面で流している処理と、自動読み込み（ファイルが入った時・時刻トリガー）が流している"
                         "分析・予想を止める。自動読み込みは同じファイルの組では流し直さない（ファイルが変われば、また動く）。",
    "btn.cleanup": "いらないデータの削除: 古い入力（data/raw）・修復プロンプト・書きかけの一時ファイル・大きくなったログ。"
                   "先に消すものの一覧と大きさを出し、確かめてから消す。何日残すかは「設定」→「オプション機能」。",
    "btn.url_analyze": "取得できなかった URL の一括解析: この日の足りない入力と抽出ロイド君の失敗した取得の URL に、"
                       "今つながるか・なぜ取れないか（まだ公開前・URL が変わった・アクセス制限・ネットワーク）を調べる。"
                       "結果は out/日付/urls.md。ファイルそのものは落とさない（軽い）。",
    "btn.url_extract": "取得できなかった URL の一括抽出: 取れなかった分のモードを抽出ロイド君にまとめて流させ、集め直す。"
                       "予想用は予想日の 8:30 まで、答え合わせ用は 15:30 以降だけ（答えが混ざるのを防ぐ）。",
    "btn.extract": "抽出ロイド君の抽出: 抽出ロイド君の cli.py を1回流し、終わったら「① 予想用のデータを取り込む」。"
                   "モードは「設定」→「オプション機能」（空なら 15:30 より後は batch_stop、前は batch_stop_pre）。"
                   "選んでいる日と、いま取るデータが使える日が違うときは、先に知らせて使える日に集める。",
    "btn.image_columns": "画像の列を選ぶ: 提供スペース（画像）に出す列を決まった一覧から選んで並べる（「設定」→「画像の列」）。"
                         "見本と predict.json・judge.json の image に入り、erume が画像を作るときに読む。",
    "btn.image_export": "画像を書き出す: 提供スペースの画像を PNG で out/日付/パターン/ に書く（答え合わせ済みなら的中記録）。"
                        "上昇と下落を1枚に・別々の2枚に・上昇だけ・下落だけを選べる（右の欄。いつもの出し方は「設定」→「画像の列」）。",
    "btn.sheet_select": "選んだところを画像に: 下のシートをドラッグで選んだセルだけを PNG にする（out/日付/パターン/image_<種類>_select_時刻.png）。"
                        "ダブルクリックで文字を直す、見出しのダブルクリックで列名を変える、右クリックで行・列の編集。",
    "btn.sheet_reset": "手直しを全部元に戻す: シートで直した文字・行の並べ替え・追加・隠した行を消して元の予想どおりに戻す。"
                       "予想ファイル（predict.json・judge.json）はもともと変わらない。",
    "opt.image_split": "画像の出し方。見本もこの出し方で描く。「画像を書き出す」はこの出し方で PNG を書く。",
    "btn.factcheck": "結果配信のファクトチェック: 答え合わせの ◎☆〇×・騰落率・100株損益・集計を数字から計算し直し、"
                     "予想と銘柄が合っているか・入力の4本値と同じかを確かめる。食い違いは実行ログと factcheck.json。",
    "bulk.predict": "予想を出す: チェックした工程を上から順に流す（データの取り込み → 予想 → 予想の画像 → erume で配信予約）。"
                    "予想・画像・erume のどこかが失敗したら、その先は流さない（実行ログに理由）。チェックと選んだものは次に開いたときも同じ。",
    "bulk.result": "結果を出す: チェックした工程を上から順に流す（結果用のデータの取り込み → 答え合わせ → 結果の画像 → erume で配信予約）。"
                   "15:30 より前は直前の営業日の分。答え合わせ・画像・erume のどこかが失敗したら、その先は流さない。",
    "bulk.kind": "予想の種類。予想パターン（strategies フォルダ）と、オンの予想タイプ（「表示」→「予想タイプの一覧」）が並ぶ。"
                 "パターンやタイプが増えれば、ここに自動で出る。画像と erume の配信は予想パターンのときだけ"
                 "（erume が配るのは stop_next_day の画像）。",
    "bulk.kind_result": "結果を出すときも、左の「予想の種類」と同じものを答え合わせする。",
    "bulk.predict.extract": "先に抽出ロイド君に予想用のモード（collect.toml の [auto_extract] predict_mode）を1回流させる。"
                            "数分〜数十分かかる。ふだんは抽出ロイド君が自分で取っているので、切のままでよい。",
    "bulk.predict.collect": "抽出ロイド君が取ったファイル（T_N_E・output）から、この日の予想に使うデータを data/raw に取り込む（① と同じ）。",
    "bulk.predict.run": "取り込んだデータで予想する（② と同じ）。予想タイプを選んだときは、本番の予想のあとにそのタイプだけ流す。",
    "bulk.predict.image": "予想の提供スペースの画像を PNG で書く（出し方は「設定」→「画像の列」）。T_N_E があれば erume が読む場所にも置く。",
    "bulk.predict.erume": "erume に朝の配信の配信予約を頼む（erume の deliver.mjs）。配信登録は erume の操作画面の「配信前の確認」で"
                          "確認番号を承認したときだけ（erume の決まり）。erume の画面が開いていなければ下書きまで。"
                          "しかた・テスト用のタグに送るか・erume の時刻やタグは「設定」→「erume の配信」。",
    "bulk.result.extract": "先に抽出ロイド君に結果用のモード（collect.toml の [auto_extract] judge_mode）を1回流させる。15:30 以降に使う。",
    "bulk.result.collect": "答え合わせに使う当日の4本値などを取り込む（③ と同じ）。",
    "bulk.result.run": "予想と当日の値動きを照らして ◎☆〇× を付ける（④ と同じ）。",
    "bulk.result.image": "結果（的中記録）の画像を PNG で書く。右で種類（1枚に・別々の2枚・上昇だけ・下落だけ）を選ぶ。"
                         "T_N_E があれば erume 用の9列の画像も書く。",
    "bulk.result.erume": "erume に結果の配信の配信予約を頼む。承認は erume の操作画面で（承認しなければ下書きのまま）。",
    "bulk.result_image": "結果画像の種類。選んだものは次に開いたときも同じ。",
    "bulk.timing": "配信の時刻。「erume の設定どおり」なら erume の config の sendTime、「すぐ」は登録後すぐに配信、"
                   "「前回と同じ」はコピー元の配信の時刻のまま、07:00 のように書けばその時刻に予約する"
                   "（erume は配信まで10分以上あること・今日の画像だけ、などを確かめる）。"
                   "erume の設定そのもの（時刻・タイトル・配信先のタグ）は「設定」→「erume の配信」。",
    "btn.open_out": "この日の予想の出力フォルダ（out/日付/パターン/）を開く。",
    "btn.open_raw": "この日の入力フォルダ（data/raw/日付/）を開く。",
    "btn.export": "この日の予想で使ったデータ（予想結果・特徴量・入力の表・使ったファイルなど）を Excel / CSV で書き出す。"
                  "項目を選んで書き出す（項目別）か、全部まとめて書き出す（一括）。CSV は UTF-8 BOM つきで Excel で文字化けしない。"
                  "押したときだけ別に流すので、普段の動作は重くならない（python -m stoppred export）。",
    "btn.open_xlsx": "この日の予想（または答え合わせ）の Excel を開く。見たら閉じる（開いたままだと次の予想が書けない）。",
    # 選ぶもの
    "opt.allow_missing": "必須のデータが足りない・別の日のものしか無いときも止めずに、代わりのもので予想する"
                         "（夜間PTSが無ければ日中PTSで判定、など）。どれを代わりにしたかと信用度は予想に残る。"
                         "印を外すと、足りないときは今までどおり止まる。",
    "opt.dry_run": "ファイルを書かずに、何ができるかだけ見る（--dry-run）。",
    "opt.strict": "警告が1つでもあれば止める（--strict）。「足りなくても代用して予想する」と一緒には使えない。",
    "opt.force": "手でそろえたフォルダ（collect.json が無い）も、抽出ロイド君の取得から集め直す（collect --force）。",
    "opt.wait": "抽出ロイド君の取得がまだ終わっていなければ、最大この分数だけ待つ（collect --wait-min）。0 は待たない。",
    # タブ
    "tab.preview": "提供スペースと同じ列で描いた予想の見本。答え合わせ後は結果つき。配信する画像そのものは erume が作る。",
    "tab.missing": "予想に使うデータの一覧。足りないものは、取得元のサイト名・URL・ファイル名・いつ出るか・無いときの扱いを出す。"
                   "ダブルクリックで取得元のページを開く。",
    "tab.list": "予想した銘柄の全部の列（条件・r・到達率見積りなど）。",
    "tab.log": "この画面から流したコマンドの出力（out/gui.log にも残る）。",
    "live.button": "実行中ログ: いま何をしているかを時刻つきの日本語で流す画面に切り替える（F9 でも切り替わる）。"
                   "● は処理が動いている印、数字はまだ見ていない行の数。logs/実行中ログ.log にも残る。",
    "live.main": "メイン画面（日付の一覧・ボタン・下の欄）に戻る。",
    "tab.runlog": "予想・答え合わせの記録（out/日付/パターン/run.log）。使ったファイル・各チェックの結果・代用した中身が出る。",
    "tab.files": "入力フォルダにあるファイルと、collect が何をどこから集めたか（collect.json）。",
    "tab.images": "この日の画像（提供スペースなど）。erume の画像フォルダは config/gui.toml の image_dirs に書くとここに出る。",
    "tab.auto": "毎日の自動実行の記録（out/daily.log・out/setup.log）と登録状況。",
    "drop.zone": "ここにファイル・フォルダ・zip をドラッグ＆ドロップすると、入力フォルダ data/raw に入れる（コピー。元は消さない）。"
                 "日付の名前の zip・フォルダはその日へ、それ以外は表示中の日のフォルダへ。zip はすぐ展開する。"
                 "同じ名前で中身が違うときは上書きしてよいか聞く。クリックでファイルを選ぶこともできる。"
                 "オン／オフは「表示」メニュー（config/gui.local.toml の drop_enabled）。",
    "tab.codes": "エラーコードの一覧（終了コード・入力の想定エラー E01〜E21・入力の診断・起動の BAT）。意味・原因・対処を見る。",
    # 足りないデータの列
    "col.mark": "✓ ある・⚠ 代わりのファイルで読む／推奨が無い・✗ 必須が無い（予想は止まる。代用すれば続ける）。",
    "col.label": "データの名前。",
    "col.need": "必須＝無いと予想が止まる（代用すれば続ける）。推奨＝無くても予想できる。",
    "col.status": "今の状態。",
    "col.site": "取得元のサイト名。",
    "col.url": "取得元の URL。ダブルクリックで開く。<相場日> は表示中の日の前営業日に置き換えている。",
    "col.file": "data/raw/日付/ に置かれるファイル名（抽出ロイド君が保存する名前）。",
    "col.when": "いつ出るか。取り直すならこの時刻より後に。",
    "col.how": "無いとき、代用して予想するとどう扱うか。",
    "col.keep": "これが無いとき、全部そろったときと同じ銘柄が残る割合（過去7日で測った値）。信用度はこれを掛けたもの。",
    # 足りないデータのタブのボタン
    "miss.open_url": "選んだデータの取得元のページをブラウザで開く。",
    "miss.copy_url": "選んだデータの取得元の URL をコピーする（抽出ロイド君の設定やブラウザに貼る）。",
    "miss.open_raw": "この日の入力フォルダ（data/raw/日付/）を開く。手で取ったファイルはここに置く。",
    "miss.recount": "入力フォルダを数え直す（ファイルを足したあとなど。数秒ごとに自動でも見直している）。",
    "miss.goto": "足りないデータの一覧（取得元のサイト名・URL・ファイル名つき）を開く。",
    # 予想の一覧の列
    "lcol.direction": "S高＝ストップ高の予想、S安＝ストップ安の予想。",
    "lcol.rank": "方向ごとの順位（ストップに届きそうな順）。",
    "lcol.code": "銘柄コード。",
    "lcol.name": "銘柄名。（参考）は条件に合う銘柄が10に足りないとき r の順で補った行。",
    "lcol.base": "翌営業日の基準値段（ふつうは当日の終値）。",
    "lcol.stop": "翌営業日のストップ値段（基準値段 ± 値幅）。",
    "lcol.pts": "判定に使った PTS の値段（夜間PTS。代金が少なければ日中PTS）。",
    "lcol.pts_value": "その PTS の売買代金（万円）。",
    "lcol.r": "PTS の値段が基準値段からストップ値段までのどこにいるか（1 でストップちょうど、0 未満は逆向き）。",
    "lcol.conditions": "合った条件。① r が 0.90 以上で夜間PTSの代金 1,000万円以上 ② 当日が終値ストップ "
                       "③ 材料ありか夜間PTSの代金 1,000万円以上で r が 0.25 以上 ④ 空売り価格規制（S安だけ）。"
                       "「・配分」はストップ配分中。数字は strategies/stop_next_day.toml。",
    "lcol.confidence": "確度と予想信頼度（%）。確度は ◎ ①を含む・r 1.00 以上・配分中 ／ ○ ②を含む・r 0.50 以上 ／ △ それ以外 ／ 参考。"
                       "予想信頼度（%）は到達率見積りを % にしたもの（predict.json の confidence_pct・予想記録の Excel にも出る）。",
    "lcol.hit_rate": "r の帯ごとに過去の予想で測った「ストップに届いた割合」の見積り（較正で更新）。",
    "lcol.mark": "答え合わせの結果。◎ 終値ストップ・☆ 一時ストップ・〇 方向は当たり・× 外れ。",
    "lcol.return": "基準値段から終値までの騰落率。",
    "lcol.pnl_100": "100株を基準値段で買って（S安は売って）終値で手じまったときの損益。",
    "lcol.material": "材料（適時開示の見出しなど）。",
    "lcol.sector": "33業種（同じ業種は方向ごとに3銘柄まで）。",
    "lcol.reason": "その銘柄を選んだ理由（予想記録に書く文）。",
}
