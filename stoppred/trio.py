"""3アプリを一緒に起動する（抽出ロイド君・仲良し君・erume）。設定は config/control.toml の [trio]。

どれか1つを起動すると、残りの2つも起動する（もう動いているものは起動しない＝二重起動しない）。
  仲良し君を起動したとき   start_all.bat（launcher start）・main.bat／デスクトップの「仲良し君」（メイン画面）
  抽出ロイド君・erume を起動したとき
                           仲良し君の自動読み込み（watch。ログオン時のタスク）が check_sec 秒ごとに
                           「止まっていた → 動き出した」を見て、残りを起動する（ほかのアプリのファイルは変えない）

相手のアプリは、相手自身の起動の入口で起動する（中身は書き換えない・相手の二重起動防止とセットアップをそのまま使う）:
  抽出ロイド君  <抽出ロイド君>/start_all.bat（無ければ 起動.bat）を新しい窓で。Mac/Linux は .venv の python で tools/launcher.py start
  erume         <erume>/起動セットアップ.bat を最小化した新しい窓で（この窓を閉じると erume の操作画面も止まる＝erume の決まり）。
                Mac/Linux は node scripts/bootstrap.mjs
  仲良し君      自動読み込み・メイン画面（stoppred.tools.launcher の start_tool）

動いているかの見分け方（軽い。ファイルを1つ読むのと 127.0.0.1 への接続だけ。ポート番号だけで止めることはしない）:
  抽出ロイド君  <抽出ロイド君>/run/server.json（本体が自分で書く）の PID が生きている
  erume         127.0.0.1:<erume_port>（既定 5152）が受け付ける。起動の確認は GET /api/status が 200
  仲良し君      logs/run/gui.json（メイン画面）

止める（stop_all.bat。[trio] stop_together = true のとき）: ここから起動したものだけ（logs/run/trio.json の記録で確かめる）。
  抽出ロイド君  相手の tools/launcher.py stop（取得中なら止めない＝相手の決まり）
  erume         erume の一括終了 scripts/service.mjs stop に頼む（配信などの途中なら止めない＝相手の決まり）。
                それが無い古い erume だけ、起動した窓のプロセス（PID と作られた時刻が記録と同じもの）と子を止める

記録: logs/run/trio.json（何をいつ起動したか）・logs/launcher.log（結果）・logs/trio_<名前>.out.log（Mac/Linux の相手の出力）。
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

IS_WIN = os.name == "nt"
APPS = ("extractor", "nakayoshi", "erume")             # 起動する順（in → 分析 → out）
TITLE = {"extractor": "抽出ロイド君", "nakayoshi": "仲良し君", "erume": "erume"}
DEFAULTS: dict[str, Any] = {
    "enabled": True,          # false なら一緒に起動しない（それぞれ単独で起動する）
    "extractor": True,        # 抽出ロイド君も起動する
    "nakayoshi": True,        # 抽出ロイド君・erume が起動したら仲良し君（メイン画面）も開く
    "erume": True,            # erume も起動する
    "follow": True,           # 自動読み込みが動いている間、抽出ロイド君・erume が起動したのを見て残りを起動する
    "check_sec": 10,          # 上の見張りの間隔（5〜300 秒）
    "open_browser": True,     # 抽出ロイド君・erume のブラウザも開く（false なら開かない）
    "wait_sec": 120,          # 起動したあと、応答するまで待つ秒数（30〜900）
    "stop_together": True,    # stop_all.bat で、ここから起動した抽出ロイド君・erume も止める
    "erume_port": 5152,       # erume の操作画面のポート（erume の既定 5152）
}
CLEAN_ENV = ("VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH", "PYTHONEXECUTABLE", "__PYVENV_LAUNCHER__", "PYTHONSTARTUP")
_NOPROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))
ENV_MARK = "NAKAYOSHI_TRIO"                             # これが付いた仲良し君の画面は、もう一度一緒に起動しない


# ---------------------------------------------------------------------------
# 設定
# ---------------------------------------------------------------------------
def trio_config(root: str | Path) -> dict[str, Any]:
    try:
        from stoppred.control import load_control
        raw = dict(load_control(root).get("trio") or {})
    except Exception:  # noqa: BLE001  設定が読めなくても既定で動く
        raw = {}
    out = dict(DEFAULTS)
    for k, d in DEFAULTS.items():
        v = raw.get(k, d)
        if isinstance(d, bool):
            out[k] = bool(v)
        else:
            try:
                out[k] = int(v)
            except (TypeError, ValueError):
                out[k] = d
    out["check_sec"] = min(300, max(5, out["check_sec"]))
    out["wait_sec"] = min(900, max(30, out["wait_sec"]))
    if not 1 <= out["erume_port"] <= 65535:
        out["erume_port"] = DEFAULTS["erume_port"]
    return out


def peer_dirs(root: str | Path) -> dict[str, Path | None]:
    """抽出ロイド君・erume のフォルダ（links.py と同じ決め方。無ければ None）。"""
    try:
        from stoppred.links import links_config, resolve_peers
        p = resolve_peers(root, links_config(root))
        return {k: (Path(v.app_dir) if v.exists else None) for k, v in p.items()}
    except Exception:  # noqa: BLE001
        return {"extractor": None, "erume": None}


# ---------------------------------------------------------------------------
# 動いているか
# ---------------------------------------------------------------------------
def _pid_alive(pid: Any) -> bool:
    from stoppred.tools.launcher import is_alive
    try:
        return is_alive(int(pid))
    except (TypeError, ValueError):
        return False


def extractor_info(app: Path | None) -> dict[str, Any] | None:
    """抽出ロイド君の本体が動いていれば run/server.json の中身（PID が生きているものだけ）。"""
    if app is None:
        return None
    try:
        d = json.loads((app / "run" / "server.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and _pid_alive(d.get("pid")) else None


def port_open(port: int, timeout: float = 0.3) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def http_ok(port: int, path: str, timeout: float = 1.5) -> bool:
    try:
        with _NOPROXY.open(f"http://127.0.0.1:{int(port)}{path}", timeout=timeout) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


def is_up(root: Path, app: str, dirs: dict[str, Path | None], cfg: dict[str, Any], *, strict: bool = False) -> bool:
    """strict = 起動の確認（応答まで見る）。strict でなければ見張り用の軽い見方。"""
    if app == "extractor":
        info = extractor_info(dirs.get("extractor"))
        if not info:
            return False
        return http_ok(int(info.get("port") or 5000), "/api/jobs", timeout=5) if strict else True
    if app == "erume":
        port = cfg["erume_port"]
        return http_ok(port, "/api/status") if strict else port_open(port)
    from stoppred.tools.launcher import find_running
    return find_running(root, "gui") is not None


# ---------------------------------------------------------------------------
# 記録（logs/run/trio.json）
# ---------------------------------------------------------------------------
def record_path(root: Path) -> Path:
    return root / "logs" / "run" / "trio.json"


def read_record(root: Path) -> dict[str, Any]:
    try:
        d = json.loads(record_path(root).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def write_record(root: Path, rec: dict[str, Any]) -> None:
    p = record_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


class _Lock:
    """一緒に起動の処理を同時に2つ流さないためのロック（logs/run/trio.lock）。"""

    def __init__(self, root: Path) -> None:
        from stoppred.watch import SingleInstance
        self.lk = SingleInstance(root / "logs" / "run" / "trio.lock")

    def __enter__(self) -> bool:
        return self.lk.acquire()

    def __exit__(self, *a: Any) -> None:
        try:
            if self.lk.fh:
                self.lk.fh.close()
        except OSError:
            pass


# ---------------------------------------------------------------------------
# 起動
# ---------------------------------------------------------------------------
# 一緒に起動を流しているプロセス（画面・見張りの子として動き、その下で相手のアプリが起動する）
def _starters_path(root: Path) -> Path:
    return root / "logs" / "run" / "trio_start.json"


def running_starters(root: str | Path) -> list[int]:
    """いま流れている「一緒に起動」の PID（PID と作られた時刻が記録と同じものだけ）。"""
    from stoppred.tools.launcher import create_time, is_alive
    try:
        items = json.loads(_starters_path(Path(root)).read_text(encoding="utf-8"))
        return [int(x["pid"]) for x in items if is_alive(int(x["pid"])) and create_time(int(x["pid"])) == x["create_time"]]
    except (OSError, ValueError, TypeError, KeyError):
        return []


def _note_starter(root: Path, pid: int) -> None:
    from stoppred.tools.launcher import create_time
    keep = [{"pid": p, "create_time": create_time(p)} for p in running_starters(root) if p != pid]
    p = _starters_path(root)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps([*keep, {"pid": pid, "create_time": create_time(pid)}]), encoding="utf-8")
        os.replace(tmp, p)
    except OSError:
        pass


def _stop_starters(root: Path) -> None:
    """流れている途中の「一緒に起動」だけを止める（このあと相手を起動してしまわないように）。起動した相手には触らない。"""
    from stoppred.tools.launcher import kill_tree
    rec = read_record(root)
    peers = {int(e.get("pid") or 0) for e in (rec.get("started") or {}).values()} - {0}
    for pid in running_starters(root):
        if pid != os.getpid():
            kill_tree(pid, skip=peers or {-1})


def _child_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in CLEAN_ENV and k != ENV_MARK}
    return env


def _app_python(app: Path) -> Path | None:
    p = app / ".venv" / ("Scripts/python.exe" if IS_WIN else "bin/python")
    return p if p.exists() else None


def launch_command(app: str, d: Path, cfg: dict[str, Any]) -> tuple[list[str], str] | None:
    """(コマンド, 説明)。起動の入口が見つからなければ None。"""
    if app == "extractor":
        if IS_WIN:
            for name in ("start_all.bat", "起動.bat"):
                if (d / name).is_file():
                    args = ["--no-browser"] if name == "start_all.bat" and not cfg["open_browser"] else []
                    return [os.environ.get("COMSPEC", "cmd.exe"), "/c", str(d / name), *args], name
            return None
        py = _app_python(d)
        if py is None or not (d / "tools" / "launcher.py").is_file():
            return None
        return [str(py), "-X", "utf8", str(d / "tools" / "launcher.py"), "start",
                *([] if cfg["open_browser"] else ["--no-browser"])], "tools/launcher.py start"
    # erume
    extra = ([] if cfg["open_browser"] else ["--no-open"]) + \
        ([] if cfg["erume_port"] == DEFAULTS["erume_port"] else ["--port", str(cfg["erume_port"])])
    if IS_WIN:
        bat = d / "起動セットアップ.bat"
        if bat.is_file():
            return [os.environ.get("COMSPEC", "cmd.exe"), "/c", str(bat), *extra], bat.name
        return None
    if (d / "scripts" / "bootstrap.mjs").is_file():
        return ["node", str(d / "scripts" / "bootstrap.mjs"), *extra], "node scripts/bootstrap.mjs"
    return None


def _spawn_peer(root: Path, app: str, cmd: list[str], d: Path) -> subprocess.Popen:
    kw: dict[str, Any] = {"cwd": str(d), "env": _child_env()}
    if IS_WIN:
        # 相手は自分の窓で動く（エラーはその窓に出て、相手の bat が閉じずに止まる）。erume は最小化。
        # 標準入出力は渡さない（stdin などを1つでも渡すと、仲良し君の出力先＝start_all.bat の窓・trio.out.log・
        # パイプを相手が引き継ぎ、相手の窓には何も出ず、pause も待たずに閉じ、呼んだ側もパイプが閉じるまで待たされる）
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 7 if app == "erume" else 1         # SW_SHOWMINNOACTIVE / SW_SHOWNORMAL
        kw.update(creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=si)
    else:
        out = open(root / "logs" / f"trio_{app}.out.log", "ab")
        out.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} 起動 =====\n".encode())
        out.flush()
        kw.update(start_new_session=True, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
    return subprocess.Popen(cmd, **kw)


@dataclass
class Launched:
    app: str
    pid: int = 0
    how: str = ""


Say = Callable[[str, str, str], None]          # (印 ✓⚠✗・, 文, 対処)


def _default_say(mark: str, text: str, fix: str = "") -> None:
    print(f" {mark} {text}" + (f"\n     → 対処: {fix}" if fix else ""))


def launch_peer(root: Path, app: str, dirs: dict[str, Path | None], cfg: dict[str, Any], say: Say,
                rec: dict[str, Any]) -> Launched | bool:
    """抽出ロイド君・erume のどちらかを、動いていなければ起動する。起動したら Launched、起動しなくてよければ True、
    起動できなければ False。"""
    title = TITLE[app]
    d = dirs.get(app)
    if d is None:
        say("⚠", f"{title}: フォルダが見つからないので起動しない",
            "「設定 → つながり」で" + ("抽出ロイド君" if app == "extractor" else "erume") + "のフォルダを指定する")
        return True
    if is_up(root, app, dirs, cfg):
        if app == "erume" and not http_ok(cfg["erume_port"], "/api/status"):
            say("✗", f"erume のポート {cfg['erume_port']} を別のソフトが使っている（erume の応答が無い）。起動しない・止めもしない",
                "そのソフトを終了するか、「設定」の control.toml [trio] erume_port と erume の --port を合わせて変える")
            return False
        say("✓", f"{title}はもう動いている。二重には起動しない")
        return True
    got = launch_command(app, d, cfg)
    if got is None:
        want = ("start_all.bat か 起動.bat" if IS_WIN else ".venv と tools/launcher.py") if app == "extractor" \
            else ("起動セットアップ.bat" if IS_WIN else "scripts/bootstrap.mjs")
        say("✗", f"{title}: 起動の入口（{want}）が {d} に無い",
            f"「設定 → つながり」の{title}に、{title}の本体のフォルダ（{want} がある所）を選ぶ。"
            "T_N_E などデータの受け渡しのフォルダではない")
        return False
    cmd, how = got
    try:
        p = _spawn_peer(root, app, cmd, d)
    except OSError as e:
        fix = "Node.js が入っているか確かめる（erume の 起動セットアップ を一度ダブルクリック）" if app == "erume" else \
            f"{title}のフォルダで {how} をダブルクリックして原因を見る"
        say("✗", f"{title}を起動できなかった: {e}", fix)
        return False
    from stoppred.tools.launcher import create_time
    ent = {"at": time.time(), "how": how, "dir": str(d), "pid": p.pid, "create_time": create_time(p.pid)}
    rec.setdefault("started", {})[app] = ent
    write_record(root, rec)                            # 応答を待たずに残す（待っている間に stop_all.bat を押しても止められる）
    say("・", f"{title}を起動した（{how}・{d}）。応答を待つ")
    return Launched(app, p.pid, how)


def wait_ready(root: Path, launched: list[Launched], dirs: dict[str, Path | None], cfg: dict[str, Any], say: Say,
               rec: dict[str, Any]) -> bool:
    """起動したものが応答するまで待つ（全部まとめて。最大 wait_sec 秒）。"""
    todo = {x.app: x for x in launched}
    t0 = last = time.monotonic()
    ok = True
    while todo and time.monotonic() - t0 < cfg["wait_sec"]:
        for app in list(todo):
            if is_up(root, app, dirs, cfg, strict=True):
                took = time.monotonic() - t0
                ent = rec.get("started", {}).get(app, {})
                if app == "extractor":
                    info = extractor_info(dirs.get("extractor")) or {}
                    ent["server_pid"] = info.get("pid")
                    ent["port"] = info.get("port")
                    url = f"http://127.0.0.1:{info.get('port') or 5000}"
                else:
                    ent["ui"] = _erume_ui(dirs.get("erume"))
                    url = f"http://127.0.0.1:{cfg['erume_port']}"
                say("✓", f"{TITLE[app]}が応答した（{took:.0f} 秒・{url}）")
                del todo[app]
        if todo and time.monotonic() - last >= 10:
            say("・", "… " + "・".join(TITLE[a] for a in todo) + f" を待っている（{int(time.monotonic() - t0)} 秒）")
            last = time.monotonic()
        if todo:
            time.sleep(1.0)
    for app in todo:
        ok = False
        where = "抽出ロイド君の窓と <抽出ロイド君>/logs/launcher.log" if app == "extractor" else \
            ("タスクバーの erume の窓と <erume>/logs/bootstrap_log.txt" if IS_WIN else
             "logs/trio_erume.out.log と <erume>/logs/bootstrap_log.txt")
        say("✗", f"{TITLE[app]}が {cfg['wait_sec']} 秒たっても応答しない（初回のセットアップ中なら、まだ続いているかもしれない）",
            f"原因は {where} に出ている。直したら {TITLE[app]}をふつうに起動し直す")
    return ok


def start(root: str | Path, origin: str = "cli", *, say: Say | None = None,
          start_self: Callable[[], bool] | None = None, wait: bool = True) -> int:
    """残りのアプリを起動する。origin = 起動のきっかけ（そのアプリは起動しない）。
    start_self: 仲良し君の起動（start_all.bat が自分の起動を渡す）。無ければ origin が他アプリのときメイン画面を開く。
    戻り値 0=うまくいった（起動不要を含む）・1=起動できないものがあった・2=ほかの一緒に起動が流れていた"""
    root = Path(root)
    say = say or _default_say
    cfg = trio_config(root)
    if not cfg["enabled"]:
        say("・", "一緒に起動しない設定（[trio] enabled = false）")
        return 0 if start_self is None else (0 if start_self() else 1)
    os.environ[ENV_MARK] = "1"                         # ここから開くメイン画面は、もう一度一緒に起動しない
    with _Lock(root) as got:
        if not got:
            say("・", "ほかで一緒に起動が流れている（二重には流さない）")
            return 2 if start_self is None else (0 if start_self() else 1)
        dirs = peer_dirs(root)
        rec = read_record(root)
        rec.update({"last_start": time.time(), "origin": origin})
        rec.setdefault("started", {})
        write_record(root, rec)                        # 見張り（watch）がこの起動を「新しく動き出した」と数えないように先に書く
        launched: list[Launched] = []
        ok = True
        for app in APPS:
            if app == "nakayoshi":
                if start_self is not None:              # start_all.bat: 仲良し君は抽出ロイド君のあと・erume の前
                    ok = start_self() and ok
                elif origin != "nakayoshi" and cfg["nakayoshi"]:
                    ok = _start_nakayoshi(root, say) and ok
                continue
            if app == origin:
                continue
            if not cfg[app]:
                say("・", f"{TITLE[app]}は一緒に起動しない設定（[trio] {app} = false）")
                continue
            x = launch_peer(root, app, dirs, cfg, say, rec)
            if isinstance(x, Launched):
                launched.append(x)
            elif x is False:
                ok = False
        write_record(root, rec)
        if launched and wait:
            ok = wait_ready(root, launched, dirs, cfg, say, rec) and ok
            write_record(root, rec)
        return 0 if ok else 1


def _start_nakayoshi(root: Path, say: Say) -> bool:
    from stoppred.tools import launcher as Lc
    log = Lc.get_logger(root)
    ok = True
    if Lc.watch_enabled(root) and not Lc.find_running(root, "watch"):
        ok = Lc.start_tool(root, "watch", log)
    return Lc.start_tool(root, "gui", log) and ok


def spawn_background(root: str | Path, origin: str) -> bool:
    """別のプロセスで start を流す（メイン画面・見張りを待たせない）。設定でオフなら何もしない。"""
    root = Path(root)
    cfg = trio_config(root)
    if not cfg["enabled"] or not any(cfg[a] for a in ("extractor", "erume", "nakayoshi")):
        return False
    from stoppred.tools.launcher import venv_python
    py = venv_python(root, windowed=False)
    if not py.exists():
        py = Path(sys.executable)
    (root / "logs").mkdir(parents=True, exist_ok=True)
    out = open(root / "logs" / "trio.out.log", "ab")
    out.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} 一緒に起動（きっかけ: {TITLE.get(origin, origin)}） =====\n"
              .encode())
    out.flush()
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    env.pop(ENV_MARK, None)
    kw: dict[str, Any] = {"cwd": str(root), "stdin": subprocess.DEVNULL, "stdout": out, "stderr": subprocess.STDOUT,
                          "env": env}
    if IS_WIN:
        kw["creationflags"] = 0x00000008 | 0x00000200 | 0x08000000 | 0x00004000
        # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW | BELOW_NORMAL_PRIORITY_CLASS
    else:
        kw["start_new_session"] = True
    try:
        p = subprocess.Popen([str(py), "-m", "stoppred", "trio", "start", "--from", origin], **kw)
        _note_starter(root, p.pid)
        return True
    except OSError:
        return False
    finally:
        out.close()


# ---------------------------------------------------------------------------
# 止める（stop_all.bat）
# ---------------------------------------------------------------------------
def stop(root: str | Path, *, say: Say | None = None, force_setting: bool = False) -> bool:
    """ここから起動した抽出ロイド君・erume だけを止める（記録と同じものだけ）。"""
    root = Path(root)
    say = say or _default_say
    cfg = trio_config(root)
    if not (cfg["stop_together"] or force_setting):
        say("・", "抽出ロイド君・erume は止めない設定（[trio] stop_together = false）")
        return True
    _stop_starters(root)
    rec = read_record(root)
    started = rec.get("started") or {}
    dirs = peer_dirs(root)
    ok = True
    for app in ("erume", "extractor"):                   # 起動と逆の順
        ent = started.get(app)
        if not ent:
            if dirs.get(app) is not None and is_up(root, app, dirs, cfg):
                say("・", f"{TITLE[app]}は一緒に起動したものではないので止めない（動いたまま。止めるときは{TITLE[app]}の側で）")
            continue
        done = _stop_erume(root, ent, cfg, say, dirs.get("erume")) if app == "erume" else _stop_extractor(ent, dirs, say)
        if done:
            started.pop(app, None)
        ok = done and ok
    rec["started"] = started
    write_record(root, rec)
    return ok


def _erume_ui(d: Path | None) -> list[int] | None:
    """erume が残す操作画面の起動の記録（logs/run/ui.json）から、同じ起動かを見分ける番号。合言葉は写さない。"""
    try:
        s = json.loads((d / "logs" / "run" / "ui.json").read_text(encoding="utf-8")) if d else {}
        return [int(s["pid"]), int(s["startedAt"])]
    except (OSError, ValueError, TypeError, KeyError):
        return None


def _node() -> str | None:
    n = shutil.which("node")
    if not n and IS_WIN:
        p = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs" / "node.exe"
        n = str(p) if p.is_file() else None
    return n


def _ask_erume_stop(d: Path, cfg: dict[str, Any]) -> tuple[int, str]:
    """erume 自身の一括終了に頼む。(0=止まった・4=処理の途中なので止めなかった・ほか=止められない, 最後の行)"""
    node = _node()
    if not node:
        return -1, "Node.js が見つからない"
    try:
        r = subprocess.run([node, str(d / "scripts" / "service.mjs"), "stop", "--port", str(cfg["erume_port"])],
                           cwd=str(d), env=_child_env(), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=180,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as e:
        return -1, str(e)
    tail = [s.strip() for s in (r.stdout or r.stderr or "").splitlines() if s.strip()][-4:]
    return r.returncode, " / ".join(tail)


def _stop_erume(root: Path, ent: dict[str, Any], cfg: dict[str, Any], say: Say, found: Path | None = None) -> bool:
    from stoppred.tools.launcher import create_time, descendants, is_alive, kill_tree
    pid = int(ent.get("pid") or 0)
    d = Path(ent["dir"]) if ent.get("dir") else found   # 前の版の記録には場所が無い → 今見つかる erume

    def ours() -> bool:
        return bool(pid and is_alive(pid) and create_time(pid) == ent.get("create_time"))

    same_ui = bool(ent.get("ui")) and _erume_ui(d) == ent["ui"] and port_open(cfg["erume_port"])
    if not ours() and not same_ui:                     # 起動の窓だけ終わって操作画面が残っていることもある
        say("✓", "erume: 一緒に起動した erume はもう止まっている")
        return True
    if d and (d / "scripts" / "service.mjs").is_file():   # 画面の記録（ui.json）が無い・壊れているときも頼む（KI-64）
        known = _erume_ui(d) is not None
        code, tail = _ask_erume_stop(d, cfg)           # 配信などの途中なら止めない（erume の決まり）
        if code == 4:
            say("⚠", f"erume は止めなかった（配信などの処理の途中）: {tail}",
                "終わってから、もう一度 stop_all.bat か erume の stop_all.bat をダブルクリック")
            return False
        if code != 0:
            say("✗", f"erume を止められなかった: {tail}", "erume の stop_all.bat をダブルクリックし、出た → を見る" if known else
                "配信などが終わっていることを見て、erume の窓を閉じる")
            return False
        if not known and ours() and port_open(cfg["erume_port"]):
            say("⚠", "erume は止めなかった（操作画面の記録が無く、処理の途中か確かめられない）", "配信などが終わっていることを見て、erume の窓を閉じる")
            return False
        t0 = time.monotonic()
        while time.monotonic() - t0 < 5 and ours():
            time.sleep(0.2)
        if ours():
            kill_tree(pid)                             # 操作画面は終わっている。残った起動の窓だけ閉じる
        say("✓", "erume を止めた（erume の一括終了）")
        return True
    kids = descendants(pid)
    kill_tree(pid)
    t0 = time.monotonic()
    while time.monotonic() - t0 < 10 and any(is_alive(p) for p in [pid, *kids]):
        time.sleep(0.2)
    left = [p for p in [pid, *kids] if is_alive(p)]
    if left:
        say("✗", f"erume のプロセスが残っている（PID {', '.join(map(str, left))}）", "タスクバーの erume の窓を閉じる")
        return False
    still = port_open(cfg["erume_port"])
    say("✓" if not still else "⚠", f"erume を止めた（PID {pid}・子 {len(kids)} 個も残っていない）"
        + ("" if not still else f"。ただしポート {cfg['erume_port']} はまだ使われている（別に起動した erume か別のアプリ。触らない）"))
    return True


def _stop_extractor(ent: dict[str, Any], dirs: dict[str, Path | None], say: Say) -> bool:
    d = dirs.get("extractor") or (Path(ent["dir"]) if ent.get("dir") else None)
    info = extractor_info(d)
    if not info:
        say("✓", "抽出ロイド君: 一緒に起動した抽出ロイド君はもう止まっている")
        return True
    sp = ent.get("server_pid")
    if sp and int(info.get("pid") or 0) != int(sp):
        say("・", f"抽出ロイド君は別に起動し直されている（PID {info.get('pid')}）。止めない")
        return True
    if not sp and float(info.get("started_ts") or 0) < float(ent.get("at") or 0) - 5:
        say("・", "抽出ロイド君は一緒に起動する前から動いていた。止めない")
        return True
    py = _app_python(d) if d else None
    if py is None or not (d / "tools" / "launcher.py").is_file():
        say("✗", "抽出ロイド君を止める入口（.venv と tools/launcher.py）が無い", "抽出ロイド君の stop_all.bat をダブルクリック")
        return False
    try:
        r = subprocess.run([str(py), "-X", "utf8", str(d / "tools" / "launcher.py"), "stop", "--port",
                            str(info.get("port") or 5000)], cwd=str(d), env=_child_env(), stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as e:
        say("✗", f"抽出ロイド君を止められなかった: {e}", "抽出ロイド君の stop_all.bat をダブルクリック")
        return False
    if r.returncode == 0:
        say("✓", f"抽出ロイド君を止めた（相手の stop・PID {info.get('pid')}）")
        return True
    tail = [s.strip() for s in (r.stdout or "").splitlines() if s.strip()][-4:]
    if r.returncode == 2:
        say("⚠", "抽出ロイド君は止めなかった（取得中など。相手の決まりで、取得を勝手に止めない）: " + " / ".join(tail),
            "取得が終わってから抽出ロイド君の stop_all.bat をダブルクリック")
        return False
    say("✗", f"抽出ロイド君を止められなかった（終了コード {r.returncode}）: " + " / ".join(tail),
        "抽出ロイド君の stop_all.bat をダブルクリックし、出た → を見る")
    return False


# ---------------------------------------------------------------------------
# 見張り（自動読み込み watch の中で、check_sec 秒ごとに1回だけ動く）
# ---------------------------------------------------------------------------
class Follower:
    """抽出ロイド君・erume が「止まっていた → 動き出した」ときだけ、残りを起動する（別プロセスで）。
    1回の見張りはファイル1つと 127.0.0.1 への接続1つだけ（軽い）。自分で止めたアプリを起こし直すことはしない。"""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.prev: dict[str, bool] | None = None
        self.next_at = 0.0
        self._cfg: tuple[Any, dict[str, Any]] | None = None
        self._dirs: tuple[float, dict[str, Path | None]] | None = None

    def cfg(self) -> dict[str, Any]:
        from stoppred.control import config_mtime
        m = config_mtime(self.root)
        if self._cfg is None or self._cfg[0] != m:
            self._cfg = (m, trio_config(self.root))
        return self._cfg[1]

    def dirs(self) -> dict[str, Path | None]:
        now = time.monotonic()
        if self._dirs is None or now - self._dirs[0] > 600:   # フォルダは 10 分に1回だけ決め直す
            self._dirs = (now, peer_dirs(self.root))
        return self._dirs[1]

    def tick(self, now: float | None = None) -> str | None:
        """起動のきっかけを見つけたらそのアプリ名を返す（別プロセスで start を流した）。"""
        now = time.monotonic() if now is None else now
        if now < self.next_at:
            return None
        cfg = self.cfg()
        self.next_at = now + cfg["check_sec"]
        if not (cfg["enabled"] and cfg["follow"]):
            self.prev = None
            return None
        dirs = self.dirs()
        state = {a: is_up(self.root, a, dirs, cfg) for a in ("extractor", "erume")}
        prev, self.prev = self.prev, state
        if prev is None:
            return None                                   # 見張りを始めたときに動いていたものは、きっかけにしない
        rose = [a for a in state if state[a] and not prev[a]]
        if not rose:
            return None
        with _Lock(self.root) as free:
            if not free:
                return None                               # 一緒に起動が流れている最中（それが起こしたもの）
        started = read_record(self.root).get("started") or {}
        limit = time.time() - cfg["wait_sec"] - 60
        rose = [a for a in rose if float((started.get(a) or {}).get("at") or 0) < limit]
        if not rose:
            return None                                   # 一緒に起動が起こしたもの（自分で起動したものではない）
        return rose[0] if spawn_background(self.root, rose[0]) else None


# ---------------------------------------------------------------------------
# 状態（health_check・python -m stoppred trio status）
# ---------------------------------------------------------------------------
def status_lines(root: str | Path) -> list[tuple[str, str]]:
    root = Path(root)
    cfg = trio_config(root)
    dirs = peer_dirs(root)
    out: list[tuple[str, str]] = []
    on = [TITLE[a] for a in APPS if cfg[a]]
    out.append(("・", "3アプリを一緒に起動: " + (("使う（" + "・".join(on) + "）") if cfg["enabled"] else "使わない設定")
                + ("・抽出ロイド君／erume の起動にも合わせる（自動読み込みが動いている間・"
                   f"{cfg['check_sec']} 秒ごと）" if cfg["enabled"] and cfg["follow"] else "")))
    for app in APPS:
        if app == "nakayoshi":
            up = is_up(root, app, dirs, cfg)
            out.append(("・", f"  仲良し君（メイン画面）: {'動いている' if up else '止まっている'}"))
            continue
        d = dirs.get(app)
        if d is None:
            out.append(("⚠" if cfg["enabled"] and cfg[app] else "・", f"  {TITLE[app]}: フォルダが見つからない"))
            continue
        cmd = launch_command(app, d, cfg)
        up = is_up(root, app, dirs, cfg)
        mark = "⚠" if cmd is None and cfg["enabled"] and cfg[app] else "・"
        out.append((mark, f"  {TITLE[app]}: {'動いている' if up else '止まっている'}・{d}・起動の入口 "
                    + (cmd[1] if cmd else "見つからない")))
    try:
        from stoppred.tools.launcher import find_running
        if cfg["enabled"] and cfg["follow"] and not find_running(root, "watch"):
            out.append(("・", "  自動読み込みが止まっているので、抽出ロイド君・erume を先に起動したときは合わせない"
                              "（仲良し君から起動すれば3つとも起動する）"))
    except Exception:  # noqa: BLE001
        pass
    return out


def cli(args: Any, root: Path) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    from stoppred.tools.launcher import get_logger
    log = get_logger(root)

    def say(mark: str, text: str, fix: str = "") -> None:
        _default_say(mark, text, fix)
        log.info(f"trio {mark} {text}" + (f" / 対処: {fix}" if fix else ""))

    action = getattr(args, "action", "status")
    if action == "start":
        origin = getattr(args, "origin", None) or "cli"
        log.info(f"==== trio start（きっかけ: {TITLE.get(origin, origin)}）")
        code = start(root, origin, say=say, wait=not getattr(args, "no_wait", False))
        log.info(f"==== trio start 終了 {code}")
        return 1 if code == 1 else 0
    if action == "stop":
        log.info("==== trio stop")
        return 0 if stop(root, say=say, force_setting=True) else 1
    for m, t in status_lines(root):
        print(f" {m} {t}")
    return 0
