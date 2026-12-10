"""メイン画面に出す中身を集める（tkinter を使わない）。

フォルダとファイルを読むだけで、何も書かない。画面は数秒おきにこれを呼び直し、変わったところだけ描き直す。

  data/raw/<日付>/            入力（_READY・collect.json・collect_judge.json）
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

JST = timezone(timedelta(hours=9))
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
WEEKDAY_JA = "月火水木金土日"

# 終了コードの意味（README 5章）
EXIT_TEXT = {
    0: "正常",
    1: "必須ファイルが無い・壊れている・_READY が無い",
    2: "日付照合に失敗（別の営業日のデータ）",
    3: "休場日",
    4: "条件該当が10未満（参考で補った20銘柄は出ている）",
    5: "入力のレイアウト不一致",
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


def default_target(cal: Calendar | None, now: datetime | None = None) -> date:
    """画面を開いたときの日付: 今日（JST）が営業日なら今日、休場日なら次の営業日。
    朝の予想も夜の答え合わせも「今日」の日付で流すので、営業日の間は今日のまま。"""
    today = (now or jst_now()).astimezone(JST).date()
    return today if is_business_day(cal, today) else shift_business_day(cal, today, 1)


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
    return _toml(Path(root) / "config" / "gui.toml")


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


def daily_strategies(root: Path) -> list[str]:
    """毎日の自動実行と同じパターン（環境変数 STRATEGIES、既定 stop_next_day hold_1week）。"""
    names = os.environ.get("STRATEGIES", "").split() or ["stop_next_day", "hold_1week"]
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
        return (self.exists, self.ready, len(self.files), self.latest)


def raw_state(root: Path, d: date) -> RawState:
    p = Path(root) / "data" / "raw" / d.isoformat()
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
    rs.ready = (p / "_READY").exists()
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
    raw: str        # ✓ _READY あり / … フォルダだけ / 空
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
    days = _dated_dirs(root / "data" / "raw") | _dated_dirs(root / "out") | set(extra)
    rows = []
    for d in sorted(days, reverse=True)[:limit]:
        rp = root / "data" / "raw" / d.isoformat()
        raw = "✓" if (rp / "_READY").exists() else ("…" if rp.is_dir() else "")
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
            rows.append({"direction": direction, **r})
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
        found += sorted(od.rglob("*.png"))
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


@dataclass
class Options:
    dry_run: bool = False
    strict: bool = False
    wait_min: float = 0
    force: bool = False


def build_job(kind: str, d: date, strategy: str, opts: Options, *, root: Path,
              cal: Calendar | None = None) -> list[Step]:
    """ボタン1つ分のコマンドの並び。kind は下の JOB_TITLES のキー。"""
    ds = d.isoformat()
    dry = ("--dry-run",) if opts.dry_run else ()
    wait = ("--wait-min", f"{opts.wait_min:g}") if opts.wait_min else ()
    force = ("--force",) if opts.force else ()
    strict = ("--strict",) if opts.strict else ()
    infos = {s.name: s for s in strategies(root)}

    def predict(st: str) -> Step:
        return Step(f"予想（{st}）", ("predict", "--date", ds, "--strategy", st, *strict, *dry))

    def collect(purpose: str) -> Step:
        label = "入力を集める" if purpose == "predict" else "答え合わせの入力を集める"
        extra = ("--for", "judge") if purpose == "judge" else ()
        return Step(label, ("collect", "--date", ds, *extra, *wait, *force, *dry))

    if kind == "collect":
        return [collect("predict")]
    if kind == "predict":
        return [predict(strategy)]
    if kind == "collect_judge":
        return [collect("judge")]
    if kind == "judge":
        h = infos.get(strategy, StrategyInfo(strategy, strategy, 1)).horizon_days
        t = settle_date(cal, d, h)
        label = f"答え合わせ（{strategy}）" + (f"：{ds} の予想を {t.isoformat()} の終値で" if t != d else "")
        return [Step(label, ("judge", "--date", t.isoformat(), "--strategy", strategy, *dry))]
    if kind == "morning":                               # scripts/daily_predict と同じ並び
        return [Step("休場日カレンダーの確認", ("calendar", "--quiet")), collect("predict"),
                *[predict(s) for s in daily_strategies(root)]]
    if kind == "evening":                               # scripts/daily_judge と同じ並び
        return [collect("judge"),
                *[Step(f"答え合わせ（{s}）", ("judge", "--date", ds, "--strategy", s, "--skip-missing", *dry))
                  for s in daily_strategies(root)]]
    if kind == "calibrate":
        return [Step(f"較正（{strategy}）", ("calibrate", "--strategy", strategy))]
    if kind == "calendar":
        return [Step("休場日カレンダー更新", ("calendar",))]
    if kind == "calendar_refresh":
        return [Step("休場日カレンダーを作り直す", ("calendar", "--refresh"))]
    if kind == "calendar_check":
        return [Step("休場日カレンダーの確認", ("calendar", "--check"))]
    if kind == "check_layout":
        return [Step("入力の検査", ("check-layout", "--raw", str(Path(root) / "data" / "raw" / ds),
                                   "--date", ds, "--strategy", strategy))]
    if kind == "setup":
        return [Step("セットアップ", ("setup", "--no-open"))]   # この画面から流すので、もう1枚は開かない
    if kind == "unschedule":
        return [Step("自動実行を消す", ("setup", "--unschedule"))]
    if kind == "backtest":
        start = shift_business_day(cal, d, -20)
        return [Step(f"バックテスト（{strategy}）",
                     ("backtest", "--from", start.isoformat(), "--to", ds, "--strategy", strategy))]
    raise ValueError(f"知らない操作: {kind}")


JOB_TITLES = {
    "collect": "入力を集める",
    "predict": "予想する",
    "collect_judge": "答え合わせの入力を集める",
    "judge": "答え合わせ",
    "morning": "朝の処理をまとめて",
    "evening": "夜の処理をまとめて",
    "calibrate": "較正（到達率表の更新案）",
    "calendar": "休場日カレンダー更新",
    "calendar_refresh": "休場日カレンダーを作り直す",
    "calendar_check": "休場日カレンダーの確認",
    "check_layout": "入力の検査",
    "setup": "セットアップ",
    "unschedule": "自動実行を消す",
    "backtest": "バックテスト（直近20営業日）",
}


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


__all__ = ["DateRow", "EXIT_TEXT", "OutState", "Options", "RawState", "Step", "build_job", "default_target",
           "find_images", "fmt_pct", "fmt_price", "list_dates", "load_calendar", "out_state", "raw_state",
           "remark", "schedule_status", "settle_date", "shift_business_day", "strategies", "view_rows"]
