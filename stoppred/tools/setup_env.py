"""一括セットアップ（python -m stoppred setup）。setup.bat / setup.command / setup.sh から呼ばれる。

setup.bat（Windows）などの役目は「Python を見つける → .venv を作る → pip install -e .[dev]」まで。
その後のこの PC での初期設定は全部ここでやる。何度実行しても同じ結果になる（登録し直し・足りない分だけ足す）。

  1. 環境の確認（Python 3.11 以上・pandas / openpyxl / xlrd）
  2. フォルダを作る（data/raw・data/history・out）
  3. 休場日カレンダーを入れる（config/holidays.csv。内閣府の祝日一覧 → だめなら祝日法で計算。core/jp_calendar.py）
  4. 抽出ロイド君の output フォルダを探す（見つけた場所は config/collect.local.toml に書く）
  5. 毎日の自動実行を登録する（Windows: タスク スケジューラ / macOS・Linux: crontab。時刻は config/setup.toml）
  6. 動作確認（合成データで predict を1回。--test なら python -m pytest も）
  7. メイン画面（Windows はデスクトップに「仲良し君」のショートカットを作る。最後にメイン画面を開く）

結果は画面と out/setup.log に出る。✗ が1つでもあれば終了コード1。
"""
from __future__ import annotations

import os
import platform
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable
from xml.sax.saxutils import escape

MIN_PY = (3, 11)
CRON_BEGIN = "# >>> nakayoshikun（python -m stoppred setup が書いた。消すときは setup --unschedule）>>>"
CRON_END = "# <<< nakayoshikun <<<"
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]


@dataclass(frozen=True)
class Task:
    key: str          # predict / judge / calibrate
    name: str         # タスク スケジューラに出る名前
    script: str       # scripts/ の下のファイル名（拡張子なし）
    days: tuple[str, ...]
    description: str


TASKS = (
    Task("predict", "仲良し君 予想", "daily_predict", tuple(WEEKDAYS),
         "抽出ロイド君の取得記録からデータを取り込んで翌営業日のストップ高安を予想する（collect → predict）"),
    Task("judge", "仲良し君 答え合わせ", "daily_judge", tuple(WEEKDAYS),
         "大引け後の4本値を集めて答え合わせする（collect --for judge → judge）"),
    Task("calibrate", "仲良し君 較正", "weekly_calibrate", ("Saturday",),
         "到達率表の更新案を出す（設定は書き換えない）"),
)


# ---------------------------------------------------------------------------
# 画面とログ
# ---------------------------------------------------------------------------
@dataclass
class Report:
    lines: list[str] = field(default_factory=list)
    errors: int = 0
    warnings: int = 0
    echo: bool = True

    def _add(self, line: str) -> None:
        self.lines.append(line)
        if self.echo:
            print(line, flush=True)

    def head(self, title: str) -> None:
        self._add("")
        self._add(f"■ {title}")

    def ok(self, msg: str) -> None:
        self._add(f"  ✓ {msg}")

    def warn(self, msg: str) -> None:
        self.warnings += 1
        self._add(f"  ⚠ {msg}")

    def err(self, msg: str) -> None:
        self.errors += 1
        self._add(f"  ✗ {msg}")

    def info(self, msg: str) -> None:
        self._add(f"    {msg}")


Runner = Callable[..., tuple[int, str]]   # run(cmd, input_text=None) -> (終了コード, 出力)


def _decode(b: bytes) -> str:
    for enc in ("utf-8", "cp932"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return b.decode("utf-8", errors="replace")


def run_cmd(cmd: list[str], *, input_text: str | None = None, cwd: str | Path | None = None,
            env: dict | None = None, timeout: float | None = 120) -> tuple[int, str]:
    """コマンドを流して (終了コード, 標準出力＋標準エラー) を返す。見つからなければ 127。"""
    try:
        p = subprocess.run(cmd, input=input_text.encode("utf-8") if input_text is not None else None,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=cwd, env=env, timeout=timeout)
    except FileNotFoundError:
        return 127, f"{cmd[0]} が見つからない"
    except subprocess.TimeoutExpired:
        return 124, f"{cmd[0]} が {timeout} 秒で終わらなかった"
    return p.returncode, _decode(p.stdout or b"")


# ---------------------------------------------------------------------------
# 設定
# ---------------------------------------------------------------------------
def load_setup_config(root: Path) -> dict:
    p = root / "config" / "setup.toml"
    if not p.exists():
        return {}
    with open(p, "rb") as f:
        return tomllib.load(f)


def _hhmm(v: str) -> str:
    h, m = str(v).strip().split(":")
    h_i, m_i = int(h), int(m)
    if not (0 <= h_i < 24 and 0 <= m_i < 60):
        raise ValueError(f"時刻が変: {v}")
    return f"{h_i:02d}:{m_i:02d}"


def venv_python(root: Path) -> Path | None:
    for rel in (".venv/Scripts/python.exe", ".venv/bin/python"):
        p = root / rel
        if p.exists():
            return p
    return None


# ---------------------------------------------------------------------------
# 1. 環境
# ---------------------------------------------------------------------------
def check_env(rep: Report) -> None:
    rep.head("1. 環境")
    v = sys.version_info
    if (v.major, v.minor) >= MIN_PY:
        rep.ok(f"Python {v.major}.{v.minor}.{v.micro}（{sys.executable}）")
    else:
        rep.err(f"Python {v.major}.{v.minor} は古い。{MIN_PY[0]}.{MIN_PY[1]} 以上を入れて setup をやり直す")
    if sys.prefix == sys.base_prefix:
        rep.warn("仮想環境（.venv）の外で動いています。setup.bat から実行すると .venv を作って使います")
    missing = []
    for mod in ("pandas", "openpyxl", "xlrd"):
        try:
            m = __import__(mod)
            rep.ok(f"{mod} {getattr(m, '__version__', '')}")
        except ImportError:
            missing.append(mod)
    if missing:
        rep.err(f"{'・'.join(missing)} が入っていない。pip install -e \".[dev]\" を実行する")


# ---------------------------------------------------------------------------
# 2. フォルダ
# ---------------------------------------------------------------------------
def make_dirs(root: Path, rep: Report, dry_run: bool) -> None:
    rep.head("2. フォルダ")
    for rel in ("data/raw", "data/history", "out"):
        p = root / rel
        if p.is_dir():
            rep.ok(f"{rel}/ はあります")
        elif dry_run:
            rep.ok(f"{rel}/ を作る予定")
        else:
            p.mkdir(parents=True, exist_ok=True)
            rep.ok(f"{rel}/ を作りました")


# ---------------------------------------------------------------------------
# 提供スペース画像のフォント（1回だけ取ってくる。取れなくても代わりのフォントで描けるので注意だけ）
# ---------------------------------------------------------------------------
def setup_fonts(root: Path, rep: Report, dry_run: bool, fetch=None) -> None:
    from stoppred import fonts
    rep.head("画像のフォント（assets/fonts/）")
    if dry_run:
        rep.ok("Libre Baskerville・Noto Sans JP が無ければ取ってくる予定")
        return
    try:
        res = fonts.download(root, fetch=fetch)
    except Exception as e:  # noqa: BLE001
        res = {r: f"{type(e).__name__}: {e}" for r in fonts.FILES}
    for role, r in res.items():
        name = fonts.FILES[role]
        if r in ("ok", "あり"):
            rep.ok(f"{name}: " + ("取ってきました" if r == "ok" else "あります"))
        else:
            rep.warn(f"{name} を取れなかった（{r}）。画像は代わりのフォントで描きます。あとで python -m stoppred fonts")


# ---------------------------------------------------------------------------
# 3. 休場日カレンダー
# ---------------------------------------------------------------------------
def setup_calendar(root: Path, cfg: dict, rep: Report, dry_run: bool, *, today: date | None = None,
                   fetch=None) -> None:
    from stoppred.core.jp_calendar import default_years, ensure_calendar, fetch_cao
    rep.head("3. 休場日カレンダー（config/holidays.csv）")
    c = cfg.get("calendar", {})
    years = default_years(today, int(c.get("years_ahead", 1)))
    try:
        res = ensure_calendar(root / "config" / "holidays.csv", years, source=c.get("source", "auto"),
                              write=not dry_run, fetch=fetch or fetch_cao)
    except Exception as e:  # noqa: BLE001
        rep.err(f"休場日を入れられなかった: {e}")
        return
    for y in years:
        src = res.sources.get(y)
        rep.ok(f"{y} 年: " + (f"入れました（出どころ: {src}）" if src else "入っています"))
    for n in res.notes:
        (rep.warn if n.startswith("⚠") else rep.info)(n.lstrip("⚠ "))
    if res.rewritten:
        rep.info("UTF-8（BOM付き）で書き直しました。Excel で開いても漢字が化けません")


# ---------------------------------------------------------------------------
# 4. 抽出ロイド君
# ---------------------------------------------------------------------------
def normalize_extractor(p: Path) -> Path:
    """抽出ロイド君のフォルダか output フォルダのどちらを渡されても output を返す。"""
    p = p.expanduser()
    if (p / "manifest").is_dir() or p.name == "output":
        return p
    if (p / "output").is_dir():
        return p / "output"
    return p


def _manifest_info(out_dir: Path) -> tuple[int, str]:
    files = sorted((out_dir / "manifest").glob("*.json")) if (out_dir / "manifest").is_dir() else []
    return len(files), (files[-1].stem if files else "")


def find_extractor(root: Path, cfg: dict) -> list[Path]:
    """config/setup.toml の [extractor] の場所から、抽出ロイド君の output らしいフォルダを探す（新しい取得記録がある順）。"""
    e = cfg.get("extractor", {})
    names = [n.lower() for n in e.get("names", ["extractor-droid-no1"])]
    found: dict[Path, float] = {}
    for base in e.get("search", [".."]):
        b = (root / base) if base.startswith("..") else Path(base).expanduser()
        try:
            children = list(b.iterdir()) if b.is_dir() else []
        except OSError:
            continue
        for c in children:
            try:
                if not c.is_dir() or not any(c.name.lower().startswith(n) for n in names):
                    continue
                out = c / "output"
                if not out.is_dir():
                    continue
                m = out / "manifest"
                found[out.resolve()] = max((f.stat().st_mtime for f in m.glob("*.json")), default=0.0) \
                    if m.is_dir() else -1.0
            except OSError:
                continue
    return sorted(found, key=lambda p: -found[p])


def _toml_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def write_local_collect(root: Path, out_dir: Path) -> Path:
    """config/collect.local.toml の extractor_out だけを書き換える（使う／使わない・自動抽出の設定は残す）。"""
    from stoppred.extractor import save_settings
    return save_settings(root, extractor_out=out_dir)


def setup_extractor(root: Path, cfg: dict, rep: Report, dry_run: bool, given: str | None) -> Path | None:
    from stoppred.collect import (
        ENV_EXTRACTOR_OUT,
        extractor_out_dir,
        load_collect_config,
    )
    rep.head("4. 抽出ロイド君の output フォルダ")
    chosen: Path | None = None
    if given:
        chosen = normalize_extractor(Path(given))
        if not chosen.is_dir():
            rep.err(f"渡されたフォルダが無い: {given}")
            return None
    else:
        try:
            cur = extractor_out_dir(load_collect_config(root), root, tne=False)
        except Exception:  # noqa: BLE001
            cur = None
        if cur is not None and cur.is_dir():
            n, last = _manifest_info(cur)
            rep.ok(f"{cur}（取得記録 {n} 件{'、最新 ' + last if last else ''}）")
            if os.environ.get(ENV_EXTRACTOR_OUT):
                rep.info(f"環境変数 {ENV_EXTRACTOR_OUT} の場所を使っています")
            if n == 0:
                rep.warn("取得記録（output/manifest/*.json）がまだ無い。抽出ロイド君を一度動かすとできます")
            from stoppred.extractor import extractor_app_dir
            app = extractor_app_dir(cur, load_collect_config(root), root)
            if (app / "cli.py").is_file():
                rep.ok(f"抽出ロイド君の本体: {app}")
            else:
                rep.warn(f"抽出ロイド君の本体（cli.py がある所）が見つからない: {app}。データは読めるが、抽出と一緒に起動ができない。"
                         "「設定 → つながり」で本体のフォルダを選ぶ")
            return cur
        cands = find_extractor(root, cfg)
        if not cands:
            rep.warn("抽出ロイド君のフォルダが見つからなかった。"
                     "抽出ロイド君のフォルダを setup.bat の上にドラッグ＆ドロップすると、そこを使います"
                     "（または python -m stoppred setup --extractor-out <フォルダ>）")
            rep.info("抽出ロイド君を使わず手でファイルを置く運用なら、このままでよい（毎日のスクリプトを COLLECT=0 で）")
            return None
        chosen = cands[0]
        if len(cands) > 1:
            rep.info("候補が複数あったので、取得記録が一番新しいものを使います: " + " / ".join(map(str, cands)))
    n, last = _manifest_info(chosen)
    if not dry_run:
        p = write_local_collect(root, chosen)
        rep.ok(f"{chosen}（取得記録 {n} 件{'、最新 ' + last if last else ''}）→ {p.relative_to(root).as_posix()} に書きました")
    else:
        rep.ok(f"{chosen}（取得記録 {n} 件）を使う予定")
    if n == 0:
        rep.warn("取得記録（output/manifest/*.json）がまだ無い。抽出ロイド君を一度動かすとできます")
    return chosen


# ---------------------------------------------------------------------------
# 5. 毎日の自動実行
# ---------------------------------------------------------------------------
def task_times(cfg: dict) -> dict[str, str]:
    s = cfg.get("schedule", {})
    return {"predict": _hhmm(s.get("predict", "06:00")), "judge": _hhmm(s.get("judge", "19:00")),
            "calibrate": _hhmm(s.get("calibrate", "09:00"))}


def task_xml(task: Task, command: Path, workdir: Path, hhmm: str, *, user: str | None,
             wake: bool, start_when_available: bool, start: date | None = None) -> str:
    """タスク スケジューラに渡す XML（schtasks /Create /XML）。"""
    start = start or date.today()
    days = "".join(f"<{d}/>" for d in task.days)
    principal_user = f"<UserId>{escape(user)}</UserId>" if user else ""
    tf = lambda b: "true" if b else "false"   # noqa: E731
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>{escape(task.description)}</Description>
  </RegistrationInfo>
  <Triggers>
    <CalendarTrigger>
      <StartBoundary>{start.isoformat()}T{hhmm}:00</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByWeek>
        <DaysOfWeek>{days}</DaysOfWeek>
        <WeeksInterval>1</WeeksInterval>
      </ScheduleByWeek>
    </CalendarTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      {principal_user}
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>{tf(start_when_available)}</StartWhenAvailable>
    <WakeToRun>{tf(wake)}</WakeToRun>
    <ExecutionTimeLimit>PT6H</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>"{escape(str(command))}"</Command>
      <WorkingDirectory>{escape(str(workdir))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


_SCHTASKS_DAYS = {"Monday": "MON", "Tuesday": "TUE", "Wednesday": "WED", "Thursday": "THU",
                  "Friday": "FRI", "Saturday": "SAT", "Sunday": "SUN"}


def schedule_windows(root: Path, cfg: dict, rep: Report, dry_run: bool, run: Runner) -> None:
    s = cfg.get("schedule", {})
    times = task_times(cfg)
    user = None
    if os.environ.get("USERNAME"):
        user = (os.environ.get("USERDOMAIN", "") + "\\" + os.environ["USERNAME"]).lstrip("\\")
    for t in TASKS:
        bat = root / "scripts" / f"{t.script}.bat"
        when = f"{'平日' if len(t.days) == 5 else '土曜'} {times[t.key]}"
        if dry_run:
            rep.ok(f"「{t.name}」を {when} に登録する予定（{bat}）")
            continue
        xml = task_xml(t, bat, root, times[t.key], user=user, wake=bool(s.get("wake_to_run", True)),
                       start_when_available=bool(s.get("start_when_available", True)))
        with tempfile.TemporaryDirectory() as td:
            xp = Path(td) / "task.xml"
            xp.write_text(xml, encoding="utf-16")
            code, out = run(["schtasks", "/Create", "/TN", t.name, "/XML", str(xp), "/F"])
        how = "XML"
        if code != 0:                                    # XML が通らない環境向けの予備（スリープ解除などは付かない）
            days = ",".join(_SCHTASKS_DAYS[d] for d in t.days)
            code, out2 = run(["schtasks", "/Create", "/TN", t.name, "/TR", f'"{bat}"', "/SC", "WEEKLY",
                              "/D", days, "/ST", times[t.key], "/F"])
            out = out.strip() + " / " + out2.strip()
            how = "簡易"
        if code == 0 and run(["schtasks", "/Query", "/TN", t.name])[0] == 0:
            rep.ok(f"「{t.name}」を {when} に登録しました" + ("（スリープ解除・起動後の実行の設定は付いていません）"
                                                       if how == "簡易" else ""))
        else:
            rep.err(f"「{t.name}」を登録できなかった: {out.strip()[:300]}")
    schedule_watch_windows(root, rep, dry_run, run, user)
    rep.info("確認・変更: スタートメニューで「タスク スケジューラ」を開き、「タスク スケジューラ ライブラリ」の「仲良し君 …」")


WATCH_TASK = "仲良し君 自動読み込み"


def watch_enabled(root: Path) -> bool:
    from stoppred.watch import load_watch_config
    try:
        return bool(load_watch_config(root).get("enabled", True))
    except Exception:  # noqa: BLE001
        return False


def watch_task_xml(command: Path, args: str, workdir: Path, *, user: str | None) -> str:
    """ログオンしたら自動読み込み（python -m stoppred watch）を起動し、止めずに動かし続けるタスク。"""
    principal_user = f"<UserId>{escape(user)}</UserId>" if user else ""
    trigger_user = f"<UserId>{escape(user)}</UserId>" if user else ""
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>data/raw にファイルが入ったら自動で読み、config/watch.toml の level まで（分析→予想→erume）進める</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      {trigger_user}
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      {principal_user}
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
    <RestartOnFailure>
      <Interval>PT5M</Interval>
      <Count>999</Count>
    </RestartOnFailure>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>"{escape(str(command))}"</Command>
      <Arguments>{escape(args)}</Arguments>
      <WorkingDirectory>{escape(str(workdir))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def schedule_watch_windows(root: Path, rep: Report, dry_run: bool, run: Runner, user: str | None) -> None:
    if not watch_enabled(root):
        rep.info("config/watch.toml の enabled = false なので自動読み込みは登録しません")
        if not dry_run:
            run(["schtasks", "/Delete", "/TN", WATCH_TASK, "/F"])
        return
    py = gui_python(root, "Windows") or Path("pythonw.exe")       # 黒い画面を出さない pythonw
    if dry_run:
        rep.ok(f"「{WATCH_TASK}」をログオン時に登録する予定（{py} -m stoppred watch）")
        return
    xml = watch_task_xml(py, "-m stoppred watch", root, user=user)
    with tempfile.TemporaryDirectory() as td:
        xp = Path(td) / "task.xml"
        xp.write_text(xml, encoding="utf-16")
        code, out = run(["schtasks", "/Create", "/TN", WATCH_TASK, "/XML", str(xp), "/F"])
    if code != 0:
        code, out2 = run(["schtasks", "/Create", "/TN", WATCH_TASK, "/TR", f'"{py}" -m stoppred watch',
                          "/SC", "ONLOGON", "/F"])
        out = out.strip() + " / " + out2.strip()
    if code == 0:
        run(["schtasks", "/Run", "/TN", WATCH_TASK])               # 今すぐ動かす（動いていれば二重には動かない）
        rep.ok(f"「{WATCH_TASK}」をログオン時に登録して動かしました（ログは out/watch.log）")
    else:
        rep.err(f"「{WATCH_TASK}」を登録できなかった: {out.strip()[:300]}")


def unschedule_windows(rep: Report, run: Runner) -> None:
    code, _ = run(["schtasks", "/Delete", "/TN", WATCH_TASK, "/F"])
    if code == 0:
        rep.ok(f"「{WATCH_TASK}」を消しました")
    for t in TASKS:
        code, out = run(["schtasks", "/Delete", "/TN", t.name, "/F"])
        if code == 0:
            rep.ok(f"「{t.name}」を消しました")
        else:
            rep.info(f"「{t.name}」は登録されていませんでした")


def cron_block(root: Path, cfg: dict, *, jst: bool, watch: bool = False) -> str:
    times = task_times(cfg)
    q = lambda p: "'" + str(p).replace("'", "'\\''") + "'"   # noqa: E731
    lines = [CRON_BEGIN]
    if not jst:
        lines.append("CRON_TZ=Asia/Tokyo")
    dow = {"predict": "1-5", "judge": "1-5", "calibrate": "6"}
    for t in TASKS:
        h, m = times[t.key].split(":")
        lines.append(f"{int(m)} {int(h)} * * {dow[t.key]} {q(root / 'scripts' / (t.script + '.sh'))}")
    if watch:                                            # 自動読み込み（起動したら動かし続ける）
        py = root / ".venv" / "bin" / "python"
        lines.append(f"@reboot cd {q(root)} && {q(py) if py.exists() else 'python3'} -m stoppred watch"
                     " >/dev/null 2>&1")
    lines.append(CRON_END)
    return "\n".join(lines) + "\n"


def replace_cron_block(current: str, block: str | None) -> str:
    """crontab の中身から前回の nakayoshikun の区画を除き、block を末尾に足す（None なら消すだけ）。"""
    out, skip = [], False
    for line in current.splitlines():
        if line.strip() == CRON_BEGIN:
            skip = True
            continue
        if skip and line.strip() == CRON_END:
            skip = False
            continue
        if not skip:
            out.append(line)
    while out and not out[-1].strip():
        out.pop()
    text = "\n".join(out) + ("\n" if out else "")
    if block:
        text += ("\n" if out else "") + block
    return text


def _is_jst() -> bool:
    off = datetime.now().astimezone().utcoffset()
    return off == timedelta(hours=9)


def schedule_cron(root: Path, cfg: dict, rep: Report, dry_run: bool, run: Runner,
                  *, remove: bool = False) -> None:
    code, cur = run(["crontab", "-l"])
    if code == 127:
        rep.warn("crontab が無いので自動実行を登録できなかった。scripts/crontab.example を参考に登録する")
        return
    if code != 0:
        cur = ""                                         # まだ crontab が無い（no crontab for user）
    block = None if remove else cron_block(root, cfg, jst=_is_jst(), watch=watch_enabled(root))
    new = replace_cron_block(cur, block)
    if dry_run:
        rep.ok("crontab にこれを書く予定:\n" + (block or "（nakayoshikun の区画を消す）"))
        return
    for sh in ("daily_predict.sh", "daily_judge.sh", "weekly_calibrate.sh"):
        p = root / "scripts" / sh
        if p.exists():
            p.chmod(p.stat().st_mode | 0o111)
    code, out = run(["crontab", "-"], input_text=new)
    if code != 0:
        rep.err(f"crontab に書けなかった: {out.strip()[:300]}")
        return
    if remove:
        rep.ok("crontab から nakayoshikun の区画を消しました")
        return
    times = task_times(cfg)
    rep.ok(f"crontab に登録しました（予想 平日 {times['predict']}・答え合わせ 平日 {times['judge']}・較正 土曜 {times['calibrate']}）")
    if not _is_jst():
        rep.warn("PC の時計が日本時間ではありません。CRON_TZ=Asia/Tokyo を付けましたが、macOS の cron はこれを読みません")
    rep.info("確認: crontab -l")


def setup_schedule(root: Path, cfg: dict, rep: Report, dry_run: bool, *, system: str, run: Runner) -> None:
    rep.head("5. 毎日の自動実行")
    if not cfg.get("schedule", {}).get("enabled", True):
        rep.info("config/setup.toml の [schedule] enabled = false なので登録しません")
        return
    try:
        task_times(cfg)
    except Exception as e:  # noqa: BLE001
        rep.err(f"config/setup.toml の時刻が読めない: {e}")
        return
    if system == "Windows":
        schedule_windows(root, cfg, rep, dry_run, run)
        if not _is_jst():
            rep.warn("PC の時計が日本時間ではありません。タスクは PC の時計の時刻で動きます")
    else:
        schedule_cron(root, cfg, rep, dry_run, run)


# ---------------------------------------------------------------------------
# 6. 動作確認
# ---------------------------------------------------------------------------
def smoke_test(root: Path, rep: Report, *, run_tests: bool, run: Runner, today: date | None = None) -> None:
    rep.head("6. 動作確認")
    try:
        from stoppred.core.calendar import Calendar
        from stoppred.core.jp_calendar import default_years
        cal = Calendar.load(root / "config" / "holidays.csv")
        for y in default_years(today):
            cal.is_business_day(date(y, 6, 1))
        rep.ok("休場日カレンダーを読めました")
    except Exception as e:  # noqa: BLE001
        rep.err(f"休場日カレンダーを読めない: {e}")
    synth = root / "tests" / "synth.py"
    if synth.exists():
        try:
            sys.path.insert(0, str(synth.parent))
            from synth import make_raw  # type: ignore

            from stoppred.api import run_predict
            with tempfile.TemporaryDirectory() as td:
                raw = make_raw(Path(td) / "raw" / "2026-12-08", with_result_quote=True)
                res = run_predict("2026-12-08", "stop_next_day", raw, root=root, out_root=Path(td) / "out",
                                  write=True, history_dir=Path(td) / "history")
                written = [Path(p).name for p in res.context.written]
            if res.exit_code in (0, 4) and "predict.xlsx" in written:
                rep.ok("合成データで予想を1回作れました（predict.json・predict.xlsx まで）")
            else:
                rep.err(f"合成データの予想が終了コード {res.exit_code} で止まった: {res.context.error}")
        except Exception as e:  # noqa: BLE001
            rep.err(f"合成データの予想で失敗: {type(e).__name__}: {e}")
        finally:
            if str(synth.parent) in sys.path:
                sys.path.remove(str(synth.parent))
    if run_tests:
        rep.info("python -m pytest を流しています（数分かかります）…")
        env = {**os.environ, "PYTHONUTF8": "1"}
        code, out = run_cmd([sys.executable, "-m", "pytest", "-q"], cwd=root, env=env, timeout=1800)
        tail = [ln for ln in out.strip().splitlines() if ln.strip()][-1:] or [""]
        (rep.ok if code == 0 else rep.err)(f"pytest: {tail[0]}")


# ---------------------------------------------------------------------------
# 7. メイン画面（デスクトップのショートカット・最後に開く）
# ---------------------------------------------------------------------------
SHORTCUT_NAME = "仲良し君.lnk"
GUI_ICON = Path(__file__).resolve().parent.parent / "gui" / "nakayoshi.ico"
Popen = Callable[..., object]


def gui_python(root: Path, system: str) -> Path | None:
    """メイン画面を開く .venv の Python。Windows は黒い画面を出さない pythonw.exe（無ければ python.exe）。"""
    rels = (".venv/Scripts/pythonw.exe", ".venv/Scripts/python.exe") if system == "Windows" else (".venv/bin/python",)
    for rel in rels:
        if (root / rel).exists():
            return root / rel
    return None


DESKTOP_FOLDER_ID = "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}"     # FOLDERID_Desktop
SHORTCUT_OK, SHORTCUT_ERR = "NAKAYOSHI_OK", "NAKAYOSHI_ERR"
MANUAL_SHORTCUT = "このフォルダの main.bat を右クリック →「送る」→「デスクトップ (ショートカットを作成)」でも作れます"


def desktop_dir(system: str = "Windows", environ: dict | None = None) -> Path | None:
    """デスクトップの実際の場所。Windows は Windows 自身に聞く（OneDrive に移したデスクトップ・日本語名でも合う）。
    1. SHGetKnownFolderPath(FOLDERID_Desktop)  2. レジストリ User Shell Folders  3. %USERPROFILE% の下にあるもの。
    PowerShell を起動しないので軽い。分からなければ None。"""
    if system != "Windows":
        return None
    env = os.environ if environ is None else environ
    if os.name == "nt" and environ is None:              # 環境を渡されたとき（テスト）はそれだけで決める
        try:
            import ctypes
            import uuid
            guid = (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(DESKTOP_FOLDER_ID).bytes_le)
            buf = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(buf)) == 0:
                val = buf.value
                ctypes.windll.ole32.CoTaskMemFree(buf)
                if val:
                    return Path(val)
        except Exception:  # noqa: BLE001
            pass
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
                val = os.path.expandvars(winreg.QueryValueEx(k, "Desktop")[0])
                if val:
                    return Path(val)
        except OSError:
            pass
    home = env.get("USERPROFILE") or env.get("HOME")
    if home:
        for rel in ("OneDrive/Desktop", "OneDrive/デスクトップ", "Desktop", "デスクトップ"):
            if (Path(home) / rel).is_dir():
                return Path(home) / rel
    return None


def _powershell_exe(environ: dict | None = None) -> str:
    """PATH が壊れていても見つかるように System32 の powershell.exe を直接使う（無ければ PATH の powershell）。"""
    env = os.environ if environ is None else environ
    sysroot = env.get("SystemRoot") or env.get("SYSTEMROOT")
    if sysroot:
        p = Path(sysroot) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        if p.exists():
            return str(p)
    return "powershell"


def shortcut_command(root: Path, target: Path, icon: Path | None = None, lnk: Path | None = None,
                     exe: str = "powershell") -> list[str]:
    """デスクトップに「仲良し君.lnk」（target -m stoppred gui）を作る PowerShell。
    lnk が無ければデスクトップの場所を PowerShell が Windows に聞く。
    進み具合の表示（CLIXML）を止め、成功は NAKAYOSHI_OK <場所>、失敗は NAKAYOSHI_ERR <理由> と言語モードを出す。"""
    import base64
    q = lambda v: "'" + str(v).replace("'", "''") + "'"   # noqa: E731
    where = (f"$p={q(lnk)};" if lnk else
             f"$d=[Environment]::GetFolderPath('Desktop');$p=[IO.Path]::Combine($d,{q(SHORTCUT_NAME)});")
    ps = ("$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue';"
          "try{" + where +
          "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($p);"
          f"$s.TargetPath={q(target)};$s.Arguments='-m stoppred gui';$s.WorkingDirectory={q(root)};"
          + (f"$s.IconLocation={q(str(icon) + ',0')};" if icon else "")
          + "$s.Description='仲良し君 メイン画面（予想・答え合わせをボタンで流して結果を見る）';$s.Save();"
          f"Write-Output ('{SHORTCUT_OK} '+$p)"
          "}catch{"
          f"Write-Output ('{SHORTCUT_ERR} '+$_.Exception.Message);"
          f"Write-Output ('{SHORTCUT_ERR} 言語モード='+$ExecutionContext.SessionState.LanguageMode);exit 1}}")
    enc = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
    return [exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc]


def shortcut_vbs(root: Path, target: Path, icon: Path | None, lnk: Path) -> str:
    """PowerShell が使えないとき（組織のポリシー・見つからない）の予備: cscript で同じものを作る VBScript。"""
    q = lambda v: '"' + str(v).replace('"', '""') + '"'   # noqa: E731
    return "\r\n".join([
        "On Error Resume Next",
        "Set s = CreateObject(\"WScript.Shell\").CreateShortcut(" + q(lnk) + ")",
        "s.TargetPath = " + q(target),
        's.Arguments = "-m stoppred gui"',
        "s.WorkingDirectory = " + q(root),
        *(["s.IconLocation = " + q(str(icon) + ",0")] if icon else []),
        's.Description = "仲良し君 メイン画面"',
        "s.Save",
        f'If Err.Number <> 0 Then WScript.Echo "{SHORTCUT_ERR} " & Err.Description & " (" & Err.Number & ")" : WScript.Quit 1',
        f'WScript.Echo "{SHORTCUT_OK}"', ""])


def shortcut_is_current(lnk: Path, root: Path) -> bool:
    """もう同じショートカットがあるか（このフォルダを作業フォルダにしているか）。ファイルを読むだけなので軽い。
    フォルダを動かした・別の仲良し君を指している・壊れている（0 バイト）ときは作り直す。"""
    try:
        data = lnk.read_bytes()
    except OSError:
        return False
    return len(data) > 76 and data[:4] == b"\x4c\x00\x00\x00" and str(root).encode("utf-16-le") in data


def _mtime(p: Path | None) -> float | None:
    try:
        return p.stat().st_mtime_ns if p is not None else None
    except OSError:
        return None


def shortcut_fix(detail: str, code: int | None = None) -> str:
    """失敗の理由から「対処」を1つ選ぶ。"""
    d = (detail or "").lower()
    if code == 127 or "見つからない" in d:
        return f"PowerShell も cscript も見つからない（PATH が壊れている・機能が外されている）。{MANUAL_SHORTCUT}"
    if "constrainedlanguage" in d or "言語モード=constrained" in d or "restrictedlanguage" in d:
        return f"会社・学校のポリシーで PowerShell の機能が制限されている。{MANUAL_SHORTCUT}"
    if any(k in d for k in ("access", "denied", "アクセス", "拒否", "0x80070005", "(70)")):
        return ("デスクトップに書き込む許可が無い。Windows セキュリティ →「ウイルスと脅威の防止」→「ランサムウェアの防止」の"
                "「コントロールされたフォルダー アクセス」が有効なら、powershell.exe（と python）を許可する。" + MANUAL_SHORTCUT)
    if code == 124 or "終わらなかった" in d:
        return f"PowerShell の起動が遅すぎた（ウイルス対策の検査中など）。少し待ってメイン画面の ツール → ショートカットを作る。{MANUAL_SHORTCUT}"
    return f"{MANUAL_SHORTCUT}。logs/launcher.log に詳しい理由があります"


def _shortcut_log(root: Path, level: str, text: str) -> None:
    """logs/launcher.log（1 MB で回す）に1行。ログが書けなくても何もしない。"""
    try:
        from stoppred.tools.launcher import get_logger
        getattr(get_logger(Path(root)), level)(f"shortcut: {text}")
    except Exception:  # noqa: BLE001
        pass


def ensure_desktop_shortcut(root: Path, run: Runner, *, system: str = "Windows", force: bool = False,
                            desktop: Path | None = None, environ: dict | None = None) -> tuple[str, str, str]:
    """("ok" | "skip" | "warn", 説明, 対処)。Windows だけ。
    同じショートカットがもうあれば作らない（force=True ならいつも作り直す）。
    作れたかは PowerShell の出力でなく、.lnk が本当にできたかで決める（出力の文字化け・CLIXML に左右されない）。
    PowerShell がだめなら cscript（VBScript）で作る。失敗しても例外は出さない。理由は logs/launcher.log に残す。"""
    root = Path(root)
    if system != "Windows":
        return "skip", "デスクトップのショートカットは Windows だけ", ""
    target = gui_python(root, system)
    if target is None:
        return "warn", ".venv が無い", "setup.bat をダブルクリックすると作る"
    desk = desktop or desktop_dir(system, environ)
    lnk = desk / SHORTCUT_NAME if desk else None
    if desk is not None and not desk.is_dir():
        detail = f"デスクトップのフォルダが無い: {desk}"
        fix = ("OneDrive にデスクトップを移している場合、OneDrive が止まっている・同期が終わっていない。"
               f"OneDrive を起動してからもう一度。{MANUAL_SHORTCUT}")
        _shortcut_log(root, "warning", f"⚠ {detail} / 対処: {fix}")
        return "warn", detail, fix
    if lnk is not None and not force and shortcut_is_current(lnk, root):
        return "skip", f"デスクトップの「{SHORTCUT_NAME[:-4]}」はもうある（作り直さない）: {lnk}", ""
    icon = GUI_ICON if GUI_ICON.exists() else None
    before = _mtime(lnk)

    def made_now(p: Path | None) -> bool:                # 本当に .lnk ができた（作り直した）か
        return p is not None and p.exists() and (before is None or _mtime(p) != before or p != lnk)

    tries: list[str] = []
    code, out = run(shortcut_command(root, target, icon, lnk, _powershell_exe(environ)))
    lines = [ln.strip() for ln in (out or "").splitlines() if ln.strip()]
    said = next((ln[len(SHORTCUT_OK):].strip() for ln in lines if ln.startswith(SHORTCUT_OK)), "")
    made = lnk or (Path(said) if said.lower().endswith(".lnk") else None)
    if made_now(made) or (made is not None and code == 0 and said and made.exists()):
        _shortcut_log(root, "info", f"✓ 作った: {made}")
        return "ok", str(made), ""
    errs = [ln[len(SHORTCUT_ERR):].strip() for ln in lines if ln.startswith(SHORTCUT_ERR)]
    tries.append("PowerShell: " + (" / ".join(errs) or " / ".join(ln for ln in lines if not ln.startswith("<"))[-200:]
                                   or f"終了コード {code}"))
    last_code = code
    if lnk is not None:                                  # 予備: cscript（VBScript）
        vbs = Path(tempfile.gettempdir()) / "nakayoshi_shortcut.vbs"
        try:
            vbs.write_bytes(b"\xff\xfe" + shortcut_vbs(root, target, icon, lnk).encode("utf-16-le"))
            sysroot = (environ or os.environ).get("SystemRoot", "")
            cs = Path(sysroot) / "System32" / "cscript.exe" if sysroot else None
            code2, out2 = run([str(cs) if cs and cs.exists() else "cscript", "//NoLogo", "//E:vbscript", str(vbs)])
            if made_now(lnk):
                _shortcut_log(root, "info", f"✓ 作った（cscript。PowerShell は {tries[0]}）: {lnk}")
                return "ok", str(lnk), ""
            tries.append("cscript: " + (" / ".join(ln.strip().removeprefix(SHORTCUT_ERR).strip()
                                                   for ln in (out2 or "").splitlines() if ln.strip())[-200:]
                                        or f"終了コード {code2}"))
            last_code = code if code2 == 127 else code2
        except OSError as e:
            tries.append(f"cscript: {e}")
        finally:
            try:
                vbs.unlink()
            except OSError:
                pass
    detail = " ／ ".join(tries)[-400:]
    fix = shortcut_fix(detail, last_code)
    _shortcut_log(root, "warning", f"⚠ 作れなかった（{lnk or 'デスクトップの場所が不明'}）: {detail} / 対処: {fix}")
    return "warn", detail, fix


def make_desktop_shortcut(root: Path, run: Runner, *, system: str = "Windows",
                          desktop: Path | None = None, environ: dict | None = None) -> tuple[bool, str]:
    """(作れたか, .lnk の場所 か 理由と対処)。メイン画面の「ツール」メニューから（いつも作り直す）。"""
    status, msg, fix = ensure_desktop_shortcut(root, run, system=system, force=True, desktop=desktop, environ=environ)
    return status == "ok", (msg if status == "ok" else f"{msg}\n→ 対処: {fix}" if fix else msg)


def can_open_gui(system: str, environ: dict | None = None) -> tuple[bool, str]:
    env = os.environ if environ is None else environ
    if env.get("NAKAYOSHI_NO_GUI"):
        return False, "NAKAYOSHI_NO_GUI が付いているので開かない"
    if system in ("Windows", "Darwin"):
        return True, ""
    if env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"):
        return True, ""
    return False, "画面の無い環境なので開かない"


def open_main_screen(root: Path, system: str, run: Runner, *, popen: Popen | None = None,
                     environ: dict | None = None) -> tuple[str, str]:
    """メイン画面を別のプロセスで開く。("ok" | "skip" | "warn", 説明)。
    setup のウィンドウ（黒い画面）を閉じてもメイン画面は残る。"""
    ok, why = can_open_gui(system, environ)
    if not ok:
        return "skip", why
    target = gui_python(root, system)
    check = venv_python(root)
    if target is None or check is None:
        return "warn", ".venv が無いので開けない（setup.bat / setup.command から実行すると開く）"
    code, out = run([str(check), "-c", "import tkinter, stoppred.gui.app"])
    if code != 0:
        last = [ln for ln in (out or "").strip().splitlines() if ln.strip()][-1:] or [""]
        hint = "Python に画面の部品（tcl/tk）が入っていない。python.org の Python を「tcl/tk and IDLE」付きで入れ直し、.venv を消して setup をやり直す" \
            if "tkinter" in last[0] or "_tkinter" in last[0] else last[0][:200]
        return "warn", f"メイン画面を開けなかった: {hint}"
    env = {**(os.environ if environ is None else environ), "PYTHONUTF8": "1"}
    env.pop("NAKAYOSHI_NO_GUI", None)
    kw: dict = {"cwd": str(root), "env": env, "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL, "close_fds": True}
    if system == "Windows":
        kw["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0x8) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
    else:
        kw["start_new_session"] = True
    try:
        (popen or subprocess.Popen)([str(target), "-m", "stoppred", "gui"], **kw)
    except OSError as e:
        return "warn", f"メイン画面を開けなかった: {e}"
    return "ok", "メイン画面を開きました"


def setup_main_screen(root: Path, cfg: dict, rep: Report, dry_run: bool, *, system: str, run: Runner,
                      open_gui: bool, popen: Popen | None = None, environ: dict | None = None) -> None:
    rep.head("7. メイン画面")
    gcfg = cfg.get("gui", {}) if isinstance(cfg.get("gui"), dict) else {}
    launcher = {"Windows": "main.bat", "Darwin": "main.command"}.get(system, "main.sh")
    if system == "Windows" and gcfg.get("desktop_shortcut", True):
        if dry_run:
            rep.ok(f"デスクトップに「{SHORTCUT_NAME[:-4]}」のショートカットを作る予定（.venv の pythonw.exe -m stoppred gui）")
        elif gui_python(root, system) is None:
            rep.info(".venv の外で動いているのでショートカットは作らない（setup.bat から実行すると作ります）")
        else:
            try:
                status, msg, fix = ensure_desktop_shortcut(root, run, system=system, environ=environ)
            except Exception as e:  # noqa: BLE001  ショートカットで setup を止めない
                status, msg, fix = "warn", f"{type(e).__name__}: {e}", MANUAL_SHORTCUT
            if status == "ok":
                rep.ok(f"デスクトップに「{SHORTCUT_NAME[:-4]}」のショートカットを作りました（{msg}）")
            elif status == "skip":
                rep.ok(msg)
            else:
                rep.warn(f"デスクトップのショートカットを作れなかった: {msg}（{launcher} をダブルクリックしても開けます）")
                if fix:
                    rep.info(f"→ 対処: {fix}")
    how = {"Windows": "デスクトップの「仲良し君」か、このフォルダの main.bat をダブルクリック",
           "Darwin": "このフォルダの main.command をダブルクリック"}.get(system, "このフォルダで bash main.sh を実行")
    rep.info(f"次からは{how}するとメイン画面が開きます")
    if dry_run or not open_gui:
        return
    if not gcfg.get("open_after_setup", True):
        rep.info("config/setup.toml の [gui] open_after_setup = false なので開きません")
        return
    status, msg = open_main_screen(root, system, run, popen=popen, environ=environ)
    (rep.ok if status == "ok" else rep.warn if status == "warn" else rep.info)(msg)


# ---------------------------------------------------------------------------
# 本体
# ---------------------------------------------------------------------------
def run_setup(root: str | Path, *, extractor_out: str | None = None, schedule: bool = True,
              unschedule: bool = False, run_tests: bool = False, dry_run: bool = False,
              system: str | None = None, run: Runner | None = None, today: date | None = None,
              fetch=None, echo: bool = True, open_gui: bool = False, popen: Popen | None = None,
              environ: dict | None = None) -> int:
    """open_gui=True（python -m stoppred setup の既定）なら最後にメイン画面を開く。テストやメイン画面から流すときは False。"""
    root = Path(root).resolve()
    system = system or platform.system()
    run = run or run_cmd
    rep = Report(echo=echo)
    cfg = load_setup_config(root)
    rep._add(f"仲良し君 一括セットアップ（{root}）" + ("　※ 試し実行: 何も変えません" if dry_run else ""))
    if unschedule:
        rep.head("毎日の自動実行を消す")
        if system == "Windows":
            unschedule_windows(rep, run)
        else:
            schedule_cron(root, cfg, rep, dry_run, run, remove=True)
        return _finish(root, rep, dry_run)
    check_env(rep)
    make_dirs(root, rep, dry_run)
    setup_calendar(root, cfg, rep, dry_run, today=today, fetch=fetch)
    if fetch is None:                    # テスト（fetch を渡す）ではネットに出ない
        setup_fonts(root, rep, dry_run)
    setup_extractor(root, cfg, rep, dry_run, extractor_out)
    if schedule:
        setup_schedule(root, cfg, rep, dry_run, system=system, run=run)
    else:
        rep.head("5. 毎日の自動実行")
        rep.info("--no-schedule なので登録しません")
    if not dry_run:
        smoke_test(root, rep, run_tests=run_tests, run=run, today=today)
    setup_main_screen(root, cfg, rep, dry_run, system=system, run=run, open_gui=open_gui, popen=popen,
                      environ=environ)
    return _finish(root, rep, dry_run)


def _finish(root: Path, rep: Report, dry_run: bool) -> int:
    rep._add("")
    if rep.errors:
        rep._add(f"✗ うまくいかなかった項目が {rep.errors} 個あります（上の ✗ の行）。直してからもう一度 setup を実行してください")
    elif rep.warnings:
        rep._add(f"✓ セットアップ完了（確認してほしい点が {rep.warnings} 個: 上の ⚠ の行）")
    else:
        rep._add("✓ セットアップ完了")
    rep._add("  抽出ロイド君の自動取得（05:30 予想直前・17:30 大引け後）と erume の配信は、それぞれの側で設定します（README 7章）")
    if not dry_run:
        rep._add("  毎日の操作と確認はメイン画面で: Windows はデスクトップの「仲良し君」か main.bat、macOS は main.command をダブルクリック（Linux は bash main.sh）")
    if not dry_run and (root / "out").is_dir():
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(root / "out" / "setup.log", "a", encoding="utf-8") as f:
            f.write(f"===== {stamp} =====\n" + "\n".join(rep.lines) + "\n\n")
    return 1 if rep.errors else 0


__all__ = ["CRON_BEGIN", "CRON_END", "SHORTCUT_NAME", "TASKS", "Report", "cron_block", "desktop_dir",
           "ensure_desktop_shortcut", "find_extractor", "load_setup_config", "make_desktop_shortcut",
           "normalize_extractor", "open_main_screen", "replace_cron_block", "run_setup", "shortcut_command",
           "task_xml", "write_local_collect"]
