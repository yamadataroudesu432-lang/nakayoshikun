"""一括起動・一括終了・稼働チェック（start_all.bat / stop_all.bat / health_check.bat / setup.bat から呼ぶ）。

  python -m stoppred.tools.launcher start  [--only watch|gui] [--no-trio]   依存順（確認 → 抽出ロイド君 → 自動読み込み → メイン画面 → erume）に起動
  python -m stoppred.tools.launcher stop   [--only watch|gui] [--no-trio]   自分が起動した／仲良し君のプロセスだけを安全に止める
  （抽出ロイド君・erume も一緒に起動・終了するのは [trio] の設定でオンのとき。--only か --no-trio のときは仲良し君だけ。stoppred/trio.py）
  python -m stoppred.tools.launcher status                     動いているかだけ見る
  python -m stoppred.tools.launcher health [--full]            依存・設定・フォルダ・プロセス・ローカルAI の接続を調べる
  python -m stoppred.tools.launcher deps   [--quiet]           ライブラリがそろっているか（setup.bat が入れるか決める）
  python -m stoppred.tools.launcher note   EVENT RESULT        logs/launcher.log に1行書く（setup.bat の結果など）

仲良し君が動かすもの（実際にこのフォルダにあるもの）:
  watch  自動読み込み（python -m stoppred watch）。画面なし・常駐。二重起動は out/watch.lock で防ぐ
  gui    メイン画面（python -m stoppred gui）。tkinter の窓
  ※ Web サーバーは無い（ポートを開かない）。ローカルAI（Ollama・LM Studio）は別のアプリで、設定でオンのときだけ
    つながるかを調べる（起動・終了はしない）。erume も別アプリなので触らない。

止め方（ポート番号やプロセス名だけで止めない）:
  1. logs/run/<名前>.json に起動したときの PID と「プロセスの作られた時刻」を残す。同じ PID でも時刻が違えば別物として触らない
  2. 記録が無い自動読み込み（ログオン時のタスクが起動したもの）は out/monitor/watch.json の PID を、
     コマンドラインに「stoppred」と「watch」があるときだけ相手にする
  3. まず out/monitor/quit_<名前>.request で「閉じて」と頼む（見張り役・画面が1秒以内に自分で閉じる）
  4. 15秒たっても残っていたら、そのプロセスと子のプロセスだけを止める（Windows は taskkill /PID … /T /F）
  5. 止めたあと、本体と子が残っていないか確かめる

ログ: logs/launcher.log（1 MB で回し、5世代まで）。パスワード・API キーは書かない（設定の中身は書かない）。
動作を軽くするため、このモジュールは起動・終了・チェックのときだけ動き、常駐しない。
"""
from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import os
import platform
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from stoppred import __version__

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ("watch", "gui")                     # 起動する順（止めるのは逆順）
TITLES = {"watch": "自動読み込み", "gui": "メイン画面"}
REQUIRED_MODULES = [("pandas", "pandas"), ("openpyxl", "openpyxl"), ("xlrd", "xlrd"), ("PIL", "Pillow")]
REQUIRED_DIRS = ["config", "data/raw", "out", "logs"]
REQUIRED_CONFIGS = ["config/sources.toml", "config/outputs.toml", "config/watch.toml", "config/control.toml",
                    "config/gui.toml", "config/collect.toml", "config/setup.toml", "config/holidays.csv"]
QUIT_WAIT_SEC = 15
FORCE_WAIT_SEC = 10
IS_WIN = os.name == "nt"


# ---------------------------------------------------------------------------
# ログ
# ---------------------------------------------------------------------------
def get_logger(root: Path) -> logging.Logger:
    log = logging.getLogger("nakayoshikun.launcher")
    path = root / "logs" / "launcher.log"
    for h in list(log.handlers):
        if Path(getattr(h, "baseFilename", "")) == path.resolve():
            return log
        log.removeHandler(h)
        h.close()
    (root / "logs").mkdir(parents=True, exist_ok=True)
    h = logging.handlers.RotatingFileHandler(path, maxBytes=1_000_000, backupCount=5, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S"))
    log.addHandler(h)
    log.setLevel(logging.INFO)
    return log


def say(log: logging.Logger, mark: str, text: str, fix: str = "") -> None:
    """画面とログの両方に出す。mark は ✓ ⚠ ✗ ・ のどれか。"""
    print(f" {mark} {text}")
    if fix:
        print(f"     → 対処: {fix}")
    level = logging.ERROR if mark == "✗" else logging.WARNING if mark == "⚠" else logging.INFO
    log.log(level, f"{mark} {text}" + (f" / 対処: {fix}" if fix else ""))


# ---------------------------------------------------------------------------
# プロセス（psutil を使わない。Windows は ctypes、ほかは /proc）
# ---------------------------------------------------------------------------
if IS_WIN:
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    STILL_ACTIVE = 259

    class _PE32(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]

    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE


def _win_open(pid: int):
    return _k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))


def is_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    if IS_WIN:
        h = _win_open(pid)
        if not h:
            return False
        try:
            code = wintypes.DWORD()
            if not _k32.GetExitCodeProcess(h, ctypes.byref(code)):
                return False
            return code.value == STILL_ACTIVE
        finally:
            _k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:                                               # ゾンビ（終わったが親が回収していない）は動いていない扱い
        st = Path(f"/proc/{pid}/stat").read_text()
        return st[st.rindex(")") + 2] != "Z"
    except (OSError, ValueError, IndexError):
        return True


def create_time(pid: int) -> str | None:
    """プロセスが作られた時刻（PID の使い回しを見分けるため）。取れなければ None。"""
    if IS_WIN:
        h = _win_open(pid)
        if not h:
            return None
        try:
            c, e, k, u = (wintypes.FILETIME() for _ in range(4))
            if not _k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u)):
                return None
            return str((c.dwHighDateTime << 32) | c.dwLowDateTime)
        finally:
            _k32.CloseHandle(h)
    try:
        st = Path(f"/proc/{pid}/stat").read_text()
        return st[st.rindex(")") + 2:].split()[19]
    except (OSError, ValueError, IndexError):
        return None


def process_table() -> dict[int, tuple[int, str]]:
    """{pid: (親の pid, 実行ファイル名)}。子のプロセスを探すのに使う。"""
    table: dict[int, tuple[int, str]] = {}
    if IS_WIN:
        snap = _k32.CreateToolhelp32Snapshot(0x2, 0)               # TH32CS_SNAPPROCESS
        if not snap or snap == wintypes.HANDLE(-1).value:
            return table
        try:
            pe = _PE32()
            pe.dwSize = ctypes.sizeof(_PE32)
            ok = _k32.Process32FirstW(snap, ctypes.byref(pe))
            while ok:
                table[int(pe.th32ProcessID)] = (int(pe.th32ParentProcessID), pe.szExeFile)
                ok = _k32.Process32NextW(snap, ctypes.byref(pe))
        finally:
            _k32.CloseHandle(snap)
        return table
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            st = (d / "stat").read_text()
            r = st.rindex(")")
            table[int(d.name)] = (int(st[r + 2:].split()[1]), st[st.index("(") + 1:r])
        except (OSError, ValueError, IndexError):
            continue
    return table


def _born_after(child: int, parent: int, born=None) -> bool:
    """child が parent より後に作られたか。Windows は親が終わっても子の「親の PID」が残り、その PID が別の
    プロセスに使い回されると、無関係な古いプロセスが子に見える（2026-12-15 実機: erume の子の PID が使い回され、
    朝から動いている別のアプリを「erume のプロセスが残っている」と出した）。時刻が取れなければ子として扱う。"""
    born = born or create_time
    c, p = born(child), born(parent)
    try:
        return c is None or p is None or int(c) >= int(p)
    except ValueError:
        return True


def descendants(pid: int, table: dict[int, tuple[int, str]] | None = None, *, born=None,
                skip: set[int] | frozenset[int] = frozenset()) -> list[int]:
    """pid の子・孫。skip にある PID は、その下も含めて数えない（一緒に起動した別のアプリ）。"""
    table = process_table() if table is None else table
    out, todo = [], [pid]
    while todo:
        p = todo.pop()
        for c, (pp, _name) in table.items():
            if pp == p and c not in out and c != pid and c not in skip and (not IS_WIN or _born_after(c, p, born)):
                out.append(c)
                todo.append(c)
    return out


def command_line(pid: int) -> str:
    """プロセスのコマンドライン（記録が無い自動読み込みを確かめるときだけ使う）。"""
    if IS_WIN:
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine"],
                               capture_output=True, text=True, timeout=20,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return r.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""
    try:
        return Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
    except OSError:
        return ""


def kill_tree(pid: int, skip: set[int] | frozenset[int] = frozenset()) -> None:
    """そのプロセスと子だけを止める（ほかのプロセスには触らない。skip とその下にも触らない）。"""
    if IS_WIN and skip:                                  # /T は skip の下まで止めてしまうので、1つずつ止める
        for p in [pid, *descendants(pid, skip=skip)]:
            subprocess.run(["taskkill", "/PID", str(p), "/F"], capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return
    if IS_WIN:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return
    import signal
    kids = descendants(pid, skip=skip)
    for p in [pid, *kids]:
        try:
            os.kill(p, signal.SIGTERM)
        except OSError:
            pass
    t0 = time.monotonic()
    while time.monotonic() - t0 < 3 and any(is_alive(p) for p in [pid, *kids]):
        time.sleep(0.2)
    for p in [pid, *kids]:
        if is_alive(p):
            try:
                os.kill(p, signal.SIGKILL)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# 記録（logs/run/<名前>.json）
# ---------------------------------------------------------------------------
def run_file(root: Path, tool: str) -> Path:
    return root / "logs" / "run" / f"{tool}.json"


def read_record(root: Path, tool: str) -> dict[str, Any] | None:
    try:
        return json.loads(run_file(root, tool).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_record(root: Path, tool: str, rec: dict[str, Any]) -> None:
    p = run_file(root, tool)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def clear_record(root: Path, tool: str) -> None:
    try:
        run_file(root, tool).unlink()
    except OSError:
        pass


def watch_lock_held(root: Path) -> bool:
    """out/watch.lock を誰かが持っているか（自動読み込みが動いているか）。持てたらすぐ放す。"""
    from stoppred.watch import SingleInstance
    lk = SingleInstance(root / "out" / "watch.lock")
    if lk.acquire():
        try:
            lk.fh.close()
        except OSError:
            pass
        return False
    return True


def lock_file(root: Path, tool: str) -> Path:
    """二重起動を防ぐロック。watch は前からの out/watch.lock、gui は logs/run/gui.lock。"""
    return root / "out" / "watch.lock" if tool == "watch" else root / "logs" / "run" / f"{tool}.lock"


def tool_lock_held(root: Path, tool: str) -> bool:
    if tool == "watch":
        return watch_lock_held(root)
    from stoppred.watch import SingleInstance
    lk = SingleInstance(lock_file(root, tool))
    if lk.acquire():
        try:
            lk.fh.close()
        except OSError:
            pass
        return False
    return True


def _parent_of(pid: int, table: dict[int, tuple[int, str]] | None) -> int:
    if table is not None:
        return table.get(pid, (0, ""))[0]
    try:
        st = Path(f"/proc/{pid}/stat").read_text()
        return int(st[st.rindex(")") + 2:].split()[1])
    except (OSError, ValueError, IndexError):
        return 0


def self_and_ancestors(pid: int | None = None) -> set[int]:
    """自分と親・祖父…の PID。Windows の .venv の python.exe は本物の Python を子として起動するので、
    一括起動の記録（親の PID）を「自分のこと」と見分けるのに使う。起動・終了のときに1回だけ調べる（軽い）。"""
    pid = pid or os.getpid()
    table = process_table() if IS_WIN else None
    out: set[int] = set()
    while pid and pid not in out and len(out) < 64:
        out.add(pid)
        pid = _parent_of(pid, table)
    out.discard(0)
    return out


@dataclass
class Registration:
    """起動した経路に関係なく、メイン画面が自分で持つロックと記録（KI-15）。"""
    root: Path
    tool: str
    lock: Any
    mine: set[int]

    def release(self) -> None:
        rec = read_record(self.root, self.tool)
        if rec and int(rec.get("pid") or 0) in self.mine:
            clear_record(self.root, self.tool)
        try:
            self.lock.fh.close()
        except (OSError, AttributeError):
            pass


def register_self(root: Path, tool: str = "gui") -> tuple[Registration | None, "Running | None"]:
    """main.bat・デスクトップの「仲良し君」・start_all.bat のどれから開いても同じ記録（logs/run/<tool>.json）を残す。
    もう1つ動いていれば (None, そのプロセス) を返す（呼んだ側は開かずに終わる）。"""
    from stoppred.watch import SingleInstance
    lk = SingleInstance(lock_file(root, tool))
    if not lk.acquire():
        return None, find_running(root, tool) or Running(0, "ロック")
    mine = self_and_ancestors()
    rec = read_record(root, tool)
    if rec:
        pid = int(rec.get("pid") or 0)
        if pid not in mine and is_alive(pid) and create_time(pid) == rec.get("create_time"):
            try:                                        # ロックを持たない古い版の画面が動いている
                lk.fh.close()
            except OSError:
                pass
            return None, Running(pid, "記録")
        if pid in mine:                                 # 一括起動が書いた記録（親の PID）。そのまま使う
            return Registration(root, tool, lk, mine), None
    me = os.getpid()
    write_record(root, tool, {"pid": me, "create_time": create_time(me), "tool": tool,
                              "started_at": datetime.now().isoformat(timespec="seconds"),
                              "python": sys.executable, "by": "self", "version": __version__})
    return Registration(root, tool, lk, mine), None


@dataclass
class Running:
    pid: int
    how: str                     # "記録" / "見張り役の状態" / "ロック"


def find_running(root: Path, tool: str) -> Running | None:
    """仲良し君の tool が動いていれば、その PID（本物と確かめたもの）を返す。"""
    rec = read_record(root, tool)
    if rec:
        pid = int(rec.get("pid") or 0)
        if is_alive(pid) and create_time(pid) == rec.get("create_time"):
            return Running(pid, "記録")
        clear_record(root, tool)                       # 古い記録（もう動いていない・PID が別物）は消す
    if tool == "watch" and watch_lock_held(root):
        try:
            st = json.loads((root / "out" / "monitor" / "watch.json").read_text(encoding="utf-8"))
            pid = int(st.get("pid") or 0)
        except (OSError, ValueError, TypeError):
            pid = 0
        if pid and is_alive(pid):
            cl = command_line(pid).lower()
            if "stoppred" in cl and "watch" in cl:
                return Running(pid, "見張り役の状態")
        return Running(0, "ロック")                    # 動いているが PID を確かめられない（触らない）
    if tool != "watch" and tool_lock_held(root, tool):
        return Running(0, "ロック")
    return None


# ---------------------------------------------------------------------------
# 調べる
# ---------------------------------------------------------------------------
@dataclass
class Check:
    errors: int = 0
    warns: int = 0
    lines: list[str] = field(default_factory=list)


def venv_python(root: Path, windowed: bool = False) -> Path:
    if IS_WIN:
        p = root / ".venv" / "Scripts" / ("pythonw.exe" if windowed else "python.exe")
        if windowed and not p.exists():
            p = root / ".venv" / "Scripts" / "python.exe"
        return p
    return root / ".venv" / "bin" / "python"


def missing_modules() -> list[str]:
    import importlib.util
    return [pkg for mod, pkg in REQUIRED_MODULES if importlib.util.find_spec(mod) is None]


def check_version(root: Path, log: logging.Logger, c: Check) -> None:
    """いまの版と、入れ替え忘れ（もっと新しい版が中か隣にある）。"""
    from stoppred.version_info import newer_lines
    say(log, "✓", f"仲良し君の版 {__version__}（{root}）")
    new = newer_lines(root)
    if new:
        c.warns += 1
        say(log, "⚠", *new)


def check_env(root: Path, log: logging.Logger, c: Check, *, for_start: bool) -> None:
    v = sys.version_info
    if v < (3, 11):
        c.errors += 1
        say(log, "✗", f"Python {v.major}.{v.minor} は古い（3.11 以上が要る）", "setup.bat をもう一度ダブルクリック")
    else:
        say(log, "✓", f"Python {v.major}.{v.minor}.{v.micro}（{sys.executable}）")
    try:
        in_venv = Path(sys.prefix).resolve() == (root / ".venv").resolve()
    except OSError:
        in_venv = False
    if not venv_python(root).exists():
        c.errors += 1
        say(log, "✗", "仮想環境 .venv がない", "setup.bat をダブルクリック（初回だけ）")
    elif not in_venv:
        c.warns += 1
        say(log, "⚠", ".venv でない Python で動いている", "start_all.bat / health_check.bat から開く")
    else:
        say(log, "✓", "仮想環境 .venv")
    miss = missing_modules()
    if miss:
        c.errors += 1
        say(log, "✗", f"ライブラリが足りない: {', '.join(miss)}", "setup.bat をもう一度ダブルクリック（足りない分だけ入れる）")
    else:
        say(log, "✓", "ライブラリ: " + "・".join(p for _m, p in REQUIRED_MODULES))
    try:
        import tkinter  # noqa: F401
        say(log, "✓", "画面の部品 tkinter")
    except ImportError:
        c.errors += 1
        say(log, "✗", "tkinter が無い（メイン画面が開けない）",
            "python.org の Python 3.12 を「tcl/tk and IDLE」付きで入れ直し、.venv を消して setup.bat")
    import importlib.util
    if importlib.util.find_spec("tkinterdnd2") is None:       # 任意（無ければクリックで選ぶ形になる）
        c.warns += 1
        say(log, "⚠", "tkinterdnd2 が無い（メイン画面の左下にファイルをドラッグ＆ドロップできない。クリックで選ぶのは使える）",
            "setup.bat をもう一度ダブルクリック（無いときだけ入れる）")
    else:
        say(log, "✓", "ドラッグ＆ドロップの部品 tkinterdnd2")
    for d in REQUIRED_DIRS:
        p = root / d
        if not p.is_dir():
            if d in ("out", "logs", "data/raw"):
                p.mkdir(parents=True, exist_ok=True)
                say(log, "✓", f"フォルダ {d}/ を作った")
            else:
                c.errors += 1
                say(log, "✗", f"フォルダ {d}/ がない", "zip をもう一度展開し直す")
    bad_cfg = []
    for f in REQUIRED_CONFIGS:
        p = root / f
        if not p.exists():
            bad_cfg.append(f"{f}（ない）")
            continue
        if p.suffix == ".toml":
            try:
                tomllib.loads(p.read_text(encoding="utf-8"))
            except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
                bad_cfg.append(f"{f}（書き方の誤り: {str(e)[:80]}）")
    for p in sorted((root / "config").glob("*.local.toml")):
        try:
            tomllib.loads(p.read_text(encoding="utf-8"))
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
            bad_cfg.append(f"config/{p.name}（書き方の誤り: {str(e)[:80]}）")
    if bad_cfg:
        c.errors += 1
        say(log, "✗", "設定ファイル: " + " / ".join(bad_cfg),
            "ない物は zip から戻す。*.local.toml の誤りは画面の「設定」で保存し直すか、そのファイルを消す（既定に戻る）")
    else:
        say(log, "✓", f"設定ファイル（{len(REQUIRED_CONFIGS)} 本と *.local.toml）")


def check_local_ai(root: Path, log: logging.Logger, c: Check) -> None:
    """ローカルAI は任意。オンのときだけ、つながるかを1回だけ調べる（起動はしない）。"""
    try:
        from stoppred.ai import load_ai_config
        from stoppred.ai.config import endpoint_of
        a = load_ai_config(root)["ai"]
    except Exception as e:  # noqa: BLE001
        c.warns += 1
        say(log, "⚠", f"ローカルAI の設定が読めない: {type(e).__name__}", "「設定」→「ローカルAI」で保存し直す")
        return
    if not a.get("enabled"):
        say(log, "・", "ローカルAI: オフ（使わない設定。調べない）")
        return
    url = endpoint_of(a)
    from urllib.parse import urlparse
    import socket
    u = urlparse(url)
    host, port = u.hostname or "127.0.0.1", u.port or (443 if u.scheme == "https" else 80)
    try:
        with socket.create_connection((host, port), timeout=2):
            pass
        say(log, "✓", f"ローカルAI: {url} につながる")
    except OSError:
        c.warns += 1
        say(log, "⚠", f"ローカルAI: {url}（{host}:{port}）につながらない。AI の解説だけ付かない（予想は動く）",
            "Ollama・LM Studio を起動する。使わないなら「設定」→「ローカルAI」でオフ")


def check_links(root: Path, log: logging.Logger, c: Check) -> None:
    """抽出ロイド君（in）・erume（out）が今動いていてつながっているか（stoppred/links.py。起動・終了はしない）。
    相手が動いていないのは普通のことなので ⚠ にしない。設定したフォルダが無いときだけ ⚠。"""
    try:
        from stoppred import links as L
        res = L.check(root)
    except Exception as e:  # noqa: BLE001
        say(log, "・", f"抽出ロイド君・erume とのつながりを確かめられない: {type(e).__name__}")
        return
    for v in res.values():
        arrow = "in ←" if v.direction == "in" else "out →"
        text = f"{arrow} {v.title}: {L.STATE_TEXT[v.state]}" + (f"（PID {', '.join(map(str, v.pids))}）" if v.pids else "") \
            + (f"・{v.app_dir}" if v.app_dir else "")
        if v.state == "missing":
            c.warns += 1
            say(log, "⚠", text, "「設定 → つながり」か「設定 → 抽出ロイド君」でフォルダの場所を直す")
        else:
            say(log, "✓" if v.state == "session" else "・", text)


def check_appmonitor(root: Path, log: logging.Logger, c: Check) -> None:
    """3アプリの見守りモニターが読むもの（抽出ロイド君の状態の問い合わせ・erume のログ・仲良し君の out/monitor）を1回読む。
    相手が止まっているのは普通のことなので ⚠ にしない。読み取りで例外が出たときだけ ⚠（モニターは動くが、その欄が読めない）。"""
    try:
        from stoppred import appwatch as AW
        cfg = AW.load_config(root)
        res = AW.Watcher(root, cfg).poll()
    except Exception as e:  # noqa: BLE001
        c.warns += 1
        say(log, "⚠", f"見守りモニター: 様子を読めない（{type(e).__name__}）", "python -m stoppred appmonitor --once で原因を見る")
        return
    say(log, "・", "見守りモニター: " + ("使う" if cfg["enabled"] else "使わない設定（[appmonitor] enabled = false）")
        + f"・{cfg['fps']} こま／秒・{cfg['poll_sec']} 秒ごと")
    for v in res.values():
        text = f"  {v.title}: {v.label}" + (f"（{AW.progress_text(v)}）" if AW.progress_text(v) else "") \
            + (f" — {v.error or v.message}" if (v.error or v.message) else "")
        if v.message.startswith("読めませんでした"):
            c.warns += 1
            say(log, "⚠", text, "python -m stoppred appmonitor --once で原因を見る")
        else:
            say(log, "・", text)                        # 相手のエラーは相手の画面・ログで直す（ここでは数えない）


def check_trio(root: Path, log: logging.Logger, c: Check) -> None:
    """3アプリを一緒に起動（[trio]）の設定と、抽出ロイド君・erume の起動の入口があるか。動いていないのは普通なので ⚠ にしない。"""
    try:
        from stoppred import trio as T
        lines = T.status_lines(root)
    except Exception as e:  # noqa: BLE001
        c.warns += 1
        say(log, "⚠", f"一緒に起動の設定を読めない（{type(e).__name__}）", "python -m stoppred trio status で原因を見る")
        return
    for mark, text in lines:
        if mark == "⚠":
            c.warns += 1
            say(log, mark, text.strip(), "「設定 → つながり」でフォルダを直すか、「設定 → 一緒に起動」でそのアプリを外す")
        else:
            say(log, mark, text)


# ---------------------------------------------------------------------------
# 起動・終了
# ---------------------------------------------------------------------------
def watch_enabled(root: Path) -> bool:
    try:
        from stoppred.watch import load_watch_config
        return bool(load_watch_config(root).get("enabled", True))
    except Exception:  # noqa: BLE001
        return True


def spawn(root: Path, tool: str) -> subprocess.Popen:
    py = venv_python(root, windowed=True)
    if not py.exists():
        py = Path(sys.executable)
    out = open(root / "logs" / f"{tool}.out.log", "ab")        # 落ちたときの理由（Python のエラー）が残る
    out.write(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} 起動 =====\n".encode())
    out.flush()
    env = dict(os.environ, PYTHONUTF8="1")
    kw: dict[str, Any] = {"cwd": str(root), "stdin": subprocess.DEVNULL, "stdout": out, "stderr": subprocess.STDOUT,
                          "env": env}
    if IS_WIN:
        kw["creationflags"] = 0x00000008 | 0x00000200 | (0x08000000 if tool == "watch" else 0)
        # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW（見張り役は黒い窓を出さない）
    else:
        kw["start_new_session"] = True
    p = subprocess.Popen([str(py), "-m", "stoppred", tool], **kw)
    out.close()
    return p


def start_tool(root: Path, tool: str, log: logging.Logger) -> bool:
    name = TITLES[tool]
    r = find_running(root, tool)
    if r:
        say(log, "✓", f"{name}はもう動いている（PID {r.pid or '不明'}・{r.how}）。二重には起動しない")
        from stoppred.version_info import stale_running
        old = stale_running(root, tool)
        if old:
            say(log, "⚠", f"動いている{name}は入れ替える前の版（{old}）。いまのフォルダは版 {__version__}",
                "stop_all.bat をダブルクリックしてから start_all.bat")
        return True
    from stoppred import control as C
    C.clear_quit(root, tool)                             # 前の終了の頼みが残っていたら消す（すぐ閉じないように）
    p = spawn(root, tool)
    ct = None
    for _ in range(20):                                   # 作られた時刻が取れるまで少し待つ
        ct = create_time(p.pid)
        if ct:
            break
        time.sleep(0.05)
    write_record(root, tool, {"pid": p.pid, "create_time": ct, "tool": tool,
                              "started_at": datetime.now().isoformat(timespec="seconds"),
                              "python": str(venv_python(root, windowed=True)), "version": __version__})
    t0 = time.monotonic()                                 # 起動して 4 秒、落ちないかを見る
    while time.monotonic() - t0 < 4:
        if p.poll() is not None:
            break
        time.sleep(0.2)
    if p.poll() is not None:
        clear_record(root, tool)
        tail = ""
        try:
            tail = (root / "logs" / f"{tool}.out.log").read_text(encoding="utf-8", errors="replace")[-600:]
        except OSError:
            pass
        if tool == "watch" and watch_lock_held(root):
            say(log, "✓", f"{name}はほかから起動済みだった（ログオン時のタスクなど）。二重には起動しない")
            return True
        say(log, "✗", f"{name}が起動後すぐ止まった（終了コード {p.returncode}）。logs/{tool}.out.log の最後:\n"
            + "\n".join("       " + s for s in tail.strip().splitlines()[-8:]),
            "health_check.bat を流して ✗ の行を直す")
        return False
    if tool == "watch":                                   # 見張り役が自分の状態を書くまで待つ（本当に動き出したか）
        st = root / "out" / "monitor" / "watch.json"
        ok = False
        while time.monotonic() - t0 < 15:
            try:
                # Windows の .venv の python は本物の Python を子として起動するので、子の PID でもよい
                wpid = json.loads(st.read_text(encoding="utf-8")).get("pid")
                ok = wpid == p.pid or wpid in descendants(p.pid)
            except (OSError, ValueError):
                ok = False
            if ok or p.poll() is not None:
                break
            time.sleep(0.3)
        if not ok and p.poll() is None:
            say(log, "⚠", f"{name}は動いているが、状態（out/monitor/watch.json）をまだ書いていない（PID {p.pid}）",
                "状況モニターが「設定」でオフなら気にしなくてよい。out/watch.log を見る")
            return True
    say(log, "✓", f"{name}を起動した（PID {p.pid}）")
    return True


def erume_delivering(pid: int, skip: set[int] | frozenset[int] = frozenset()) -> bool:
    """この本体が頼んだ erume の配信（node … deliver.mjs）が、子として動いているか。"""
    table = process_table()
    return any("deliver.mjs" in command_line(p) for p in descendants(pid, table, skip=skip)
               if table[p][1].lower().startswith("node"))


def stop_tool(root: Path, tool: str, log: logging.Logger) -> bool:
    name = TITLES[tool]
    r = find_running(root, tool)
    if not r:
        say(log, "✓", f"{name}は動いていない")
        clear_record(root, tool)
        return True
    from stoppred import control as C
    from stoppred.trio import running_starters
    peers = set(running_starters(root))                  # 一緒に起動の途中なら、その下の抽出ロイド君・erume は画面の子ではない（KI-43）
    if r.pid and erume_delivering(r.pid, peers):         # 閉じると、子の配信も途中で止まる
        say(log, "✗", f"{name}は erume に頼んだ配信の途中なので止めない（動いたまま）", "終わってから、もう一度 stop_all.bat")
        return False
    kids_before = descendants(r.pid, skip=peers) if r.pid else []
    C.request_quit(root, tool)
    t0 = time.monotonic()
    while time.monotonic() - t0 < QUIT_WAIT_SEC:
        if (r.pid and not is_alive(r.pid)) or (not r.pid and not tool_lock_held(root, tool)):
            break
        time.sleep(0.3)
    gone = (not is_alive(r.pid)) if r.pid else not tool_lock_held(root, tool)
    how = "自分で閉じた"
    if not gone:
        if not r.pid:
            C.clear_quit(root, tool)
            say(log, "✗", f"{name}が止まらず、PID も確かめられない（ほかのプロセスを巻き込まないよう触らない）",
                f"タスク マネージャーで python / pythonw の「stoppred {tool}」を終了する")
            return False
        kill_tree(r.pid, skip=peers)
        how = "強制的に止めた（閉じる頼みに 15 秒答えなかった）"
        t1 = time.monotonic()
        while time.monotonic() - t1 < FORCE_WAIT_SEC and is_alive(r.pid):
            time.sleep(0.2)
    C.clear_quit(root, tool)
    left = [p for p in [r.pid, *kids_before] if p and is_alive(p)]
    if left:
        say(log, "✗", f"{name}のプロセスが残っている（PID {', '.join(map(str, left))}）",
            "タスク マネージャーで残った python / pythonw を終了する")
        return False
    clear_record(root, tool)
    say(log, "✓", f"{name}を止めた（PID {r.pid}・{how}・子プロセス {len(kids_before)} 個も残っていない）")
    return True


def status(root: Path, log: logging.Logger, c: Check) -> None:
    for tool in TOOLS:
        r = find_running(root, tool)
        if r:
            say(log, "✓", f"{TITLES[tool]}: 動いている（PID {r.pid or '不明'}・{r.how}）")
        elif tool == "watch" and not watch_enabled(root):
            say(log, "・", f"{TITLES[tool]}: 止まっている（config/watch.toml の enabled = false）")
        else:
            c.warns += 1
            say(log, "⚠", f"{TITLES[tool]}: 止まっている", "start_all.bat をダブルクリック")
    st = root / "out" / "monitor" / "watch.json"
    if find_running(root, "watch") and st.exists():
        age = time.time() - st.stat().st_mtime
        try:
            from stoppred.watch import load_watch_config
            iv = float(load_watch_config(root).get("interval_sec", 30))
        except Exception:  # noqa: BLE001
            iv = 30.0
        if age > max(600.0, iv * 20):
            c.warns += 1
            say(log, "⚠", f"自動読み込みの状態が {int(age // 60)} 分書き換わっていない（固まっているかも）",
                "stop_all.bat → start_all.bat。out/watch.log を見る")


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(prog="python -m stoppred.tools.launcher")
    ap.add_argument("action", choices=["start", "stop", "status", "health", "deps", "note"])
    ap.add_argument("rest", nargs="*")
    ap.add_argument("--only", choices=TOOLS, default=None)
    ap.add_argument("--full", action="store_true", help="health のとき python -m stoppred doctor も流す")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--no-trio", dest="no_trio", action="store_true", help="抽出ロイド君・erume は起動・終了しない")
    ap.add_argument("--root", default=None, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    root = Path(a.root).resolve() if a.root else ROOT
    os.chdir(root)
    if a.action == "deps":
        miss = missing_modules()
        if not a.quiet:
            print("足りない: " + ", ".join(miss) if miss else "そろっている")
        return 1 if miss else 0
    log = get_logger(root)
    env = f"版 {__version__} / Python {platform.python_version()} {sys.executable} / {platform.system()} {platform.release()}"
    if a.action == "note":
        log.info("note " + " ".join(a.rest)[:300])
        return 0
    tools = [a.only] if a.only else list(TOOLS)
    log.info(f"==== {a.action} {' '.join(tools)} 開始 ({env})")
    c = Check()
    if a.action in ("start", "status", "health"):
        check_version(root, log, c)
    if a.action == "start":
        print(" [1/2] 起動の前の確認")
        check_env(root, log, c, for_start=True)
        check_local_ai(root, log, c)
        if c.errors:
            say(log, "✗", f"確認で {c.errors} 件の問題があるので起動しない（上の → 対処 を見る）")
            log.info(f"==== start 終了 失敗（確認 ✗{c.errors}）")
            return 1
        def start_self() -> bool:
            ok = True
            for t in tools:
                if t == "watch" and not watch_enabled(root):
                    say(log, "・", "自動読み込みは起動しない（config/watch.toml の enabled = false）")
                    continue
                ok = start_tool(root, t, log) and ok
            return ok

        if a.only or a.no_trio:
            os.environ["NAKAYOSHI_TRIO"] = "1"         # 開くメイン画面が抽出ロイド君・erume を起動しないように
            print(" [2/2] 起動（自動読み込み → メイン画面の順）")
            ok = start_self()
        else:
            from stoppred import trio as T
            print(" [2/2] 起動（抽出ロイド君 → 自動読み込み → メイン画面 → erume の順。動いているものは起動しない）")
            ok = T.start(root, "nakayoshi", say=lambda m, t, f="": say(log, m, t, f), start_self=start_self) != 1
        log.info(f"==== start 終了 {'成功' if ok else '失敗'}")
        return 0 if ok else 1
    if a.action == "stop":
        ok = True
        for t in reversed(tools):
            ok = stop_tool(root, t, log) and ok
        if not (a.only or a.no_trio):
            from stoppred import trio as T
            ok = T.stop(root, say=lambda m, t, f="": say(log, m, t, f)) and ok
        log.info(f"==== stop 終了 {'成功' if ok else '失敗'}")
        return 0 if ok else 1
    if a.action == "status":
        status(root, log, c)
        log.info(f"==== status 終了（⚠{c.warns}）")
        return 0
    # health
    print(" [1/3] 環境・ライブラリ・フォルダ・設定")
    check_env(root, log, c, for_start=False)
    print(" [2/3] 動いているもの")
    status(root, log, c)
    print(" [3/3] つなぐ先")
    check_local_ai(root, log, c)
    check_links(root, log, c)
    check_appmonitor(root, log, c)
    check_trio(root, log, c)
    say(log, "・", "ポート: 仲良し君は Web サーバーを持たない（開くポートは無い）")
    if a.full:
        print(" [+] 運用チェック（python -m stoppred doctor）")
        r = subprocess.run([sys.executable, "-m", "stoppred", "doctor"], cwd=root)
        if r.returncode not in (0,):
            c.warns += 1
    verdict = "問題なし" if not c.errors and not c.warns else f"✗ {c.errors} 件・⚠ {c.warns} 件"
    print(f"\n 結果: {verdict}")
    log.info(f"==== health 終了 {verdict}")
    return 1 if c.errors else 0


if __name__ == "__main__":
    sys.exit(main())
