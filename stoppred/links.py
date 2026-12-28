"""抽出ロイド君・erume とのつながり（いま動いていて、つながっているか・in と out のどちら向きか）。

仲良し君と2つのアプリは、どちらもファイルだけでつながっている（ネットワークもポートも使わない）:

  抽出ロイド君 → 仲良し君   in  （受け取る）  抽出ロイド君の output/manifest/*.json と output/raw を collect が読む
  仲良し君 → erume          out （渡す）      out/<日付>/<パターン>/ に予想と _DONE を置き、erume が読みに来る。
                                               [notify] の送り先（type=command）なら erume のコマンドをすぐ起動する

なので「セッションしているか」は、相手のアプリのプロセスが今動いているかで決める:

  session   相手のフォルダから動いているプロセスがある（実行ファイル・コマンドライン・作業フォルダのどれかが相手のフォルダの中）
  ready     相手のフォルダはあるが、今は動いていない（次に動けばつながる）
  off       使わない設定（抽出ロイド君のデータを使わない／erume のフォルダも送り先も決まっていない）
  missing   設定した相手のフォルダが無い

T_N_E（デスクトップの受け渡しフォルダ。stoppred/tne.py）があれば、設定しなくても in / out を決める:
  in  = T_N_E/抽出ロイド君out（manifest があれば collect はいつもここを読む）
  out = T_N_E/仲良し君out（提供画像を置き、erume が読みに来る）。erume のフォルダが決まっていなくても「使う」になる
  仲良し君in・仲良し君out が足りなければ1回だけ自動で作る（tne.ensure。T_N_E そのものは作らない）。
erume のフォルダが設定に無いときは、仲良し君・抽出ロイド君・T_N_E の隣のフォルダから erume を探す
（中に scripts/deliver.mjs か scripts/import_images.py があるフォルダ。名前は問わない。10 分に1回まで）。

あわせて、最後のやりとりの時刻も出す（in: 抽出ロイド君の取得記録フォルダが最後に変わった時刻、
out: 一番新しい日付の _DONE / _JUDGED と notify.json の送った記録）。

軽さ:
  - psutil を使わない。Windows は ctypes でプロセス一覧（スナップショット1回）を取り、名前が python / node などの
    プロセスだけ、実行ファイル・コマンドライン・作業フォルダを読む（PowerShell や WMI は起動しない）。
  - 調べるのはメイン画面が開いていて、表示がオンで、窓が最小化されていないときだけ。間隔は [links] interval_sec（既定 30 秒）。
    別スレッドで調べ、結果が変わったときだけ画面と状況モニター（out/monitor/gui.json の "links"）を書き換える。
  - 取得記録は中身を読まず、フォルダの更新時刻を1回見るだけ。

  python -m stoppred links [--json]     今のつながりを1回だけ調べて出す（稼働チェックにも使う）
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

JST = timezone(timedelta(hours=9))
IS_WIN = sys.platform.startswith("win")

PEERS = ("extractor", "erume")
TITLE = {"extractor": "抽出ロイド君", "erume": "erume"}
DIRECTION = {"extractor": "in", "erume": "out"}
DIRECTION_TEXT = {"in": "in（受け取る: 抽出ロイド君 → 仲良し君）", "out": "out（渡す: 仲良し君 → erume）"}
STATE_TEXT = {"session": "接続中", "ready": "待機（今は動いていない）", "off": "使わない設定", "missing": "フォルダが無い"}
DEFAULT_NAMES = {"extractor": ["extractor-droid-no1", "extractor_droid_no1", "抽出ロイド君", "抽出roid君"],
                 "erume": ["erume"]}
# 中身（コマンドライン・作業フォルダ）まで読むプロセスの名前（.exe を除いた頭の部分）。
# これ以外は名前を見るだけで飛ばす（軽くするため）。py は python・pythonw・py.exe を含む
DEFAULT_PROCESS_NAMES = ["py", "node", "electron", "erume"]


def _now() -> datetime:
    return datetime.now(JST)


# ---------------------------------------------------------------------------
# 設定（config/control.toml の [links]）
# ---------------------------------------------------------------------------
def links_config(root: str | Path) -> dict[str, Any]:
    from stoppred.control import load_control
    try:
        lc = dict(load_control(root).get("links") or {})
    except Exception:  # noqa: BLE001  設定が読めなくても本体は止めない
        lc = {}
    return {"enabled": bool(lc.get("enabled", True)),
            "interval_sec": max(10, int(lc.get("interval_sec", 30) or 30)),
            "erume_dir": str(lc.get("erume_dir", "") or ""),
            "extractor_dir": str(lc.get("extractor_dir", "") or ""),
            "process_names": [str(x).lower() for x in (lc.get("process_names") or DEFAULT_PROCESS_NAMES)]}


def _abs(root: Path, raw: str) -> Path:
    p = Path(raw).expanduser()
    return p if p.is_absolute() else (root / p).resolve()


@dataclass
class Peer:
    key: str                      # extractor / erume
    direction: str                # in / out
    use: bool = True              # 使う設定か
    app_dir: str = ""             # 相手のアプリのフォルダ（プロセスを見分けるのに使う）
    how: str = ""                 # app_dir をどこから決めたか
    exists: bool = False
    via: str = ""                 # T_N_E の受け渡しフォルダ（in: 抽出ロイド君out / out: 仲良し君out）


ERUME_MARKERS = (("scripts", "deliver.mjs"), ("scripts", "import_images.py"))
_FIND_EVERY = 600.0
_found: dict[tuple[str, ...], tuple[float, str]] = {}


def _is_erume(d: Path) -> bool:
    return any((d.joinpath(*m)).is_file() for m in ERUME_MARKERS)


def find_erume(parents: list[Path]) -> str:
    """parents の直下から erume のフォルダを探す（名前は問わない。中の目印で決める）。
    結果は覚えておき、見つからないときの探し直しは 10 分に1回まで（軽くするため）。"""
    import time
    key = tuple(str(p) for p in parents)
    hit = _found.get(key)
    now = time.monotonic()
    if hit and (hit[1] and Path(hit[1]).is_dir() or not hit[1] and now - hit[0] < _FIND_EVERY):
        return hit[1]
    res = ""
    for par in parents:
        try:                                           # 写しがいくつかあれば、セットアップ済み（config.json がある）を先に
            names = sorted(os.listdir(par), key=lambda n: (not n.lower().startswith(("erume", "エルメ")),
                                                           not (par / n / "config" / "config.json").is_file(), n))
        except OSError:
            continue
        for n in names:
            d = par / n
            if not n.startswith(".") and d.is_dir() and _is_erume(d):
                res = str(d)
                break
        if res:
            break
    _found[key] = (now, res)
    return res


def _tne_base(root: Path) -> Path | None:
    try:
        from stoppred import tne
        return tne.active(root)
    except Exception:  # noqa: BLE001
        return None


def resolve_peers(root: str | Path, cfg: dict[str, Any] | None = None) -> dict[str, Peer]:
    """相手のアプリのフォルダを決める（設定を読む＋T_N_E と隣のフォルダを見るだけ。PC 全体は探さない）。"""
    root = Path(root)
    cfg = cfg or links_config(root)
    out: dict[str, Peer] = {}
    base = _tne_base(root)

    # 抽出ロイド君: [links] extractor_dir → collect の [auto_extract].app_dir → output の1つ上
    ex = Peer("extractor", "in")
    try:
        from stoppred import extractor as X
        from stoppred.collect import extractor_out_dir, load_collect_config
        st = X.load_settings(root)
        ex.use = st.use_extractor
        if cfg["extractor_dir"]:
            ex.app_dir, ex.how = str(_abs(root, cfg["extractor_dir"])), "設定（[links] extractor_dir）"
        else:
            ccfg = load_collect_config(root)
            od = extractor_out_dir(ccfg, root)
            ex.app_dir, ex.how = str(X.extractor_app_dir(od, ccfg, root)), "抽出ロイド君の output の場所から"
    except Exception:  # noqa: BLE001  場所が決まっていない
        if cfg["extractor_dir"]:
            ex.app_dir, ex.how = str(_abs(root, cfg["extractor_dir"])), "設定（[links] extractor_dir）"
    if base is not None:
        d = base / "抽出ロイド君out"
        if d.is_dir():
            ex.via = str(d)
            if (d / "manifest").is_dir():
                ex.use = True                      # collect は T_N_E の取得記録をいつも読む
    out["extractor"] = ex

    if ex.app_dir and Path(ex.app_dir).is_dir() and not (Path(ex.app_dir) / "cli.py").is_file():
        from stoppred.extractor import find_app
        app = find_app(root, ex.app_dir)
        if app is not None:                        # 設定が T_N_E や output の中を指している
            ex.app_dir, ex.how = str(app), f"自動で見つけた。{ex.how}の {ex.app_dir} は本体ではない"

    # erume: [links] erume_dir → [notify] の送り先 erume の cwd → image_dirs の中の erume フォルダ → 隣の erume フォルダ
    er = Peer("erume", "out")
    if cfg["erume_dir"]:
        er.app_dir, er.how = str(_abs(root, cfg["erume_dir"])), "設定（[links] erume_dir）"
    else:
        try:
            from stoppred.writers import load_outputs
            nt = dict(load_outputs(root).get("notify") or {})
            for t in nt.get("targets") or []:
                if t.get("type") == "command" and t.get("cwd") and t.get("enabled", True) and \
                        ("erume" in str(t.get("name", "")).lower() or "erume" in str(t.get("cwd")).lower()):
                    er.app_dir, er.how = str(_abs(root, str(t["cwd"]))), "送り先（config/outputs.local.toml の cwd）"
                    break
        except Exception:  # noqa: BLE001
            pass
    if not er.app_dir:
        try:
            from stoppred.gui.state import gui_config
            for d in gui_config(root).get("image_dirs") or []:
                p = _abs(root, str(d))
                for q in (p, *p.parents):
                    if q.name.lower() == "erume":
                        er.app_dir, er.how = str(q), "画像フォルダ（config/gui.toml の image_dirs）から"
                        break
                if er.app_dir:
                    break
        except Exception:  # noqa: BLE001
            pass
    if not er.app_dir:
        q = root.parent / "erume"
        if q.is_dir():
            er.app_dir, er.how = str(q), "仲良し君の隣のフォルダ"
    if not er.app_dir:
        parents: list[Path] = []
        for p in (root.parent, Path(ex.app_dir).parent if ex.app_dir else None, base.parent if base else None):
            if p is not None and p not in parents:
                parents.append(p)
        found = find_erume(parents)
        if found:
            er.app_dir, er.how = found, "隣のフォルダから自動で見つけた"
    if er.app_dir and Path(er.app_dir).is_dir() and not _is_erume(Path(er.app_dir)):
        wrong = Path(er.app_dir)                   # 設定が T_N_E/仲良し君out など、erume の本体ではない所を指している
        ups = list(wrong.parents)[:3]
        found = next((str(p) for p in ups if _is_erume(p)), "") or find_erume(list(dict.fromkeys(
            [root.parent, *ups[:2], *([Path(ex.app_dir).parent] if ex.app_dir else [])])))
        if found:
            er.app_dir, er.how = found, f"自動で見つけた。{er.how}の {wrong} は本体ではない"
    if base is not None:
        er.via = str(base / "仲良し君out")
    er.use = bool(er.app_dir) or bool(er.via)
    out["erume"] = er

    for p in out.values():
        p.exists = bool(p.app_dir) and Path(p.app_dir).is_dir()
    return out


# ---------------------------------------------------------------------------
# プロセス（psutil を使わない）
# ---------------------------------------------------------------------------
@dataclass
class Proc:
    pid: int
    name: str
    exe: str = ""
    cmdline: str = ""
    cwd: str = ""


if IS_WIN:
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _nt = ctypes.WinDLL("ntdll")
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                ctypes.POINTER(wintypes.DWORD)]
    _k32.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                                       ctypes.POINTER(ctypes.c_size_t)]
    _k32.IsWow64Process.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
    _nt.NtQueryInformationProcess.argtypes = [wintypes.HANDLE, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong,
                                              ctypes.POINTER(ctypes.c_ulong)]
    _nt.NtQueryInformationProcess.restype = ctypes.c_long
    _QUERY_LIMITED, _QUERY, _VM_READ = 0x1000, 0x0400, 0x0010
    _64BIT = ctypes.sizeof(ctypes.c_void_p) == 8

    class _UNICODE_STRING(ctypes.Structure):
        _fields_ = [("Length", ctypes.c_ushort), ("MaximumLength", ctypes.c_ushort), ("Buffer", ctypes.c_void_p)]

    class _PBI(ctypes.Structure):
        _fields_ = [("ExitStatus", ctypes.c_void_p), ("PebBaseAddress", ctypes.c_void_p),
                    ("AffinityMask", ctypes.c_void_p), ("BasePriority", ctypes.c_void_p),
                    ("UniqueProcessId", ctypes.c_void_p), ("InheritedFromUniqueProcessId", ctypes.c_void_p)]

    def _win_exe(h) -> str:
        buf = ctypes.create_unicode_buffer(1024)
        n = wintypes.DWORD(1024)
        return buf.value if _k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) else ""

    def _win_cmdline(h) -> str:
        """ProcessCommandLineInformation（60。Windows 8.1 以降）。権限は QUERY_LIMITED で足りる。"""
        size = ctypes.c_ulong(0)
        _nt.NtQueryInformationProcess(h, 60, None, 0, ctypes.byref(size))
        if not size.value or size.value > 1 << 20:
            return ""
        buf = ctypes.create_string_buffer(size.value)
        if _nt.NtQueryInformationProcess(h, 60, buf, size, ctypes.byref(size)) != 0:
            return ""
        us = _UNICODE_STRING.from_buffer(buf)
        return ctypes.wstring_at(us.Buffer, us.Length // 2) if us.Buffer and us.Length else ""

    def _read(h, addr: int, n: int) -> bytes | None:
        buf = ctypes.create_string_buffer(n)
        got = ctypes.c_size_t(0)
        if not _k32.ReadProcessMemory(h, ctypes.c_void_p(addr), buf, n, ctypes.byref(got)) or got.value != n:
            return None
        return buf.raw

    def _win_cwd(h) -> str:
        """作業フォルダ（PEB → ProcessParameters → CurrentDirectory）。64 ビットの Python から 64 ビットの相手だけ読む。"""
        if not _64BIT:
            return ""
        wow = wintypes.BOOL(False)
        if _k32.IsWow64Process(h, ctypes.byref(wow)) and wow.value:
            return ""
        pbi = _PBI()
        if _nt.NtQueryInformationProcess(h, 0, ctypes.byref(pbi), ctypes.sizeof(pbi), None) != 0 \
                or not pbi.PebBaseAddress:
            return ""
        raw = _read(h, pbi.PebBaseAddress + 0x20, 8)                 # PEB.ProcessParameters
        if not raw:
            return ""
        params = int.from_bytes(raw, "little")
        raw = _read(h, params + 0x38, 16)                            # CurrentDirectory.DosPath（UNICODE_STRING）
        if not raw:
            return ""
        length = int.from_bytes(raw[0:2], "little")
        addr = int.from_bytes(raw[8:16], "little")
        if not addr or not length or length > 4096:
            return ""
        s = _read(h, addr, length)
        return s.decode("utf-16-le", errors="replace") if s else ""

    def _win_detail(pid: int, name: str) -> Proc:
        p = Proc(pid, name)
        h = _k32.OpenProcess(_QUERY | _VM_READ, False, pid)
        full = bool(h)
        if not h:
            h = _k32.OpenProcess(_QUERY_LIMITED, False, pid)
        if not h:
            return p
        try:
            p.exe = _win_exe(h)
            try:
                p.cmdline = _win_cmdline(h)
            except (OSError, ValueError):
                pass
            if full:
                try:
                    p.cwd = _win_cwd(h)
                except (OSError, ValueError):
                    pass
        finally:
            _k32.CloseHandle(h)
        return p


def scan_processes(names: list[str] | None = None) -> list[Proc]:
    """名前が names のどれかに当たるプロセスだけ、実行ファイル・コマンドライン・作業フォルダを読む。"""
    from stoppred.tools.launcher import process_table
    heads = tuple(n.lower().removesuffix(".exe") for n in (names or DEFAULT_PROCESS_NAMES) if n)
    me = os.getpid()
    out: list[Proc] = []
    for pid, (_pp, name) in process_table().items():
        if pid == me or pid <= 4 or not heads or not name.lower().startswith(heads):
            continue
        if IS_WIN:
            out.append(_win_detail(pid, name))
            continue
        p = Proc(pid, name)
        d = Path(f"/proc/{pid}")
        try:
            p.cmdline = (d / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
        except OSError:
            pass
        for attr, f in (("exe", "exe"), ("cwd", "cwd")):
            try:
                setattr(p, attr, os.readlink(d / f))
            except OSError:
                pass
        out.append(p)
    return out


def _norm(s: str) -> str:
    return s.replace("\\", "/").rstrip("/").lower()


def _inside(path: str, base: str) -> bool:
    if not path or not base:
        return False
    p, b = _norm(path), _norm(base)
    return p == b or p.startswith(b + "/")


def match(proc: Proc, peer: Peer, root: Path, names: list[str]) -> bool:
    """このプロセスが相手のアプリのものか。フォルダが決まっていればその中、決まっていなければフォルダ名で見る。"""
    me = str(root)
    for v in (proc.exe, proc.cwd):
        if _inside(v, me) and not _inside(me, peer.app_dir or "\0"):
            return False                                   # 仲良し君自身のもの
    if peer.app_dir:
        base = _norm(peer.app_dir)
        if _inside(proc.exe, base) or _inside(proc.cwd, base):
            return True
        return base in _norm(proc.cmdline)
    parts = {n.lower() for n in names}
    for v in (proc.exe, proc.cwd, proc.cmdline):
        if any(seg in parts for seg in _norm(v).replace(" ", "/").split("/")):
            return True
    return False


# ---------------------------------------------------------------------------
# 最後のやりとり（中身は読まず、時刻だけ）
# ---------------------------------------------------------------------------
def _mtime(p: Path) -> float | None:
    try:
        return p.stat().st_mtime
    except OSError:
        return None


def _iso(t: float | None) -> str:
    return datetime.fromtimestamp(t, JST).isoformat(timespec="seconds") if t else ""


def last_in(root: Path, peer: Peer) -> tuple[str, str]:
    """抽出ロイド君の取得記録フォルダ（output/manifest）が最後に変わった時刻。"""
    try:
        from stoppred.collect import extractor_out_dir, load_collect_config
        od = extractor_out_dir(load_collect_config(root), root)
    except Exception:  # noqa: BLE001
        od = Path(peer.app_dir) / "output" if peer.app_dir else None
    ts = []
    if od is not None:
        ts.append(_mtime(od / "manifest") or _mtime(od))
    if peer.via:
        ts.append(_mtime(Path(peer.via) / "manifest"))
    t = max((x for x in ts if x), default=None)
    return _iso(t), "取得記録が増えた" if t else ""


def last_out(root: Path, via: str = "") -> tuple[str, str]:
    """一番新しい日付の out/<日付>/<パターン>/ の _DONE・_JUDGED と、notify.json の最後の送り。
    T_N_E があれば 仲良し君out/提供画像/予想画像・結果画像 の更新時刻も見る（フォルダの時刻だけ）。"""
    out = root / "out"
    best: tuple[float, str] = (0.0, "")
    if via:
        for sub, what in (("予想画像", "T_N_E に予想画像を置いた"), ("結果画像", "T_N_E に結果画像を置いた")):
            d = Path(via) / "提供画像" / sub
            try:
                with os.scandir(d) as it:
                    has = next(it, None) is not None     # 作っただけの空のフォルダは数えない
            except OSError:
                has = False
            t = _mtime(d) if has else None
            if t and t > best[0]:
                best = (t, what)
    try:
        days = sorted((d for d in os.listdir(out) if len(d) == 10 and d[4] == "-" and d[7] == "-"), reverse=True)
    except OSError:
        return _iso(best[0] or None), best[1]
    for day in days[:2]:
        try:
            strategies = [s for s in os.listdir(out / day) if (out / day / s).is_dir()]
        except OSError:
            continue
        for s in strategies:
            for f, what in (("_DONE", "予想を置いた（_DONE）"), ("_JUDGED", "答え合わせを置いた（_JUDGED）"),
                            ("notify.json", "すぐ送った（[notify]）")):
                t = _mtime(out / day / s / f)
                if t and t > best[0]:
                    best = (t, what)
        if best[0]:
            break
    return _iso(best[0] or None), best[1]


# ---------------------------------------------------------------------------
# まとめて調べる
# ---------------------------------------------------------------------------
@dataclass
class LinkState:
    key: str
    title: str
    direction: str
    state: str                    # session / ready / off / missing
    app_dir: str = ""
    how: str = ""
    pids: list[int] = field(default_factory=list)
    last_at: str = ""
    last_what: str = ""
    note: str = ""
    via: str = ""

    @property
    def connected(self) -> bool:
        return self.state == "session"

    def short(self) -> str:
        arrow = "in ←" if self.direction == "in" else "out →"
        return f"{arrow} {self.title}: {STATE_TEXT[self.state].split('（')[0]}"

    def lines(self) -> list[str]:
        mark = {"session": "●", "ready": "○", "off": "－", "missing": "✗"}[self.state]
        out = [f"{mark} {self.title}  {DIRECTION_TEXT[self.direction]}",
               f"   状態: {STATE_TEXT[self.state]}" + (f"（PID {', '.join(map(str, self.pids))}）" if self.pids else "")]
        if self.app_dir:
            out.append(f"   フォルダ: {self.app_dir}" + (f"（{self.how}）" if self.how else ""))
        if self.via:
            out.append(f"   受け渡し（T_N_E）: {self.via}"
                       + ("（ここから受け取る）" if self.direction == "in" else "（ここに置く。erume が読みに来る）"))
        if self.last_at:
            out.append(f"   最後のやりとり: {self.last_at[:16].replace('T', ' ')} {self.last_what}")
        if self.note:
            out.append(f"   {self.note}")
        return out

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["connected"] = self.connected
        return d


def check(root: str | Path, cfg: dict[str, Any] | None = None, *, procs: list[Proc] | None = None
          ) -> dict[str, LinkState]:
    """今のつながりを1回調べる（プロセス一覧を1回・フォルダの時刻を数回見るだけ）。"""
    root = Path(root).resolve()
    cfg = cfg or links_config(root)
    try:
        from stoppred import tne
        tne.ensure(root)                   # T_N_E があれば足りない 仲良し君in/out を作る（1回だけ）
    except Exception:  # noqa: BLE001
        pass
    peers = resolve_peers(root, cfg)
    if procs is None:
        try:
            procs = scan_processes(cfg["process_names"])
        except Exception:  # noqa: BLE001  一覧が取れない OS（macOS など）は動いているかを判定しない
            procs = []
    res: dict[str, LinkState] = {}
    for key in PEERS:
        peer = peers[key]
        names = DEFAULT_NAMES[key]
        pids = sorted(p.pid for p in procs if match(p, peer, root, names))
        if pids:
            state = "session"
        elif not peer.use:
            state = "off"
        elif peer.app_dir and not peer.exists:
            state = "missing"
        else:
            state = "ready"
        ls = LinkState(key, TITLE[key], peer.direction, state, peer.app_dir, peer.how, pids, via=peer.via)
        ls.last_at, ls.last_what = last_in(root, peer) if key == "extractor" else last_out(root, peer.via)
        if state == "off":
            ls.note = ("「設定 → 抽出ロイド君」で使う設定にするとつながる" if key == "extractor" else
                       "erume のフォルダが決まっていない。「設定 → つながり」で erume のフォルダを選ぶ")
        elif state == "missing":
            ls.note = "フォルダが見つからない。「設定 → つながり」か「設定 → 抽出ロイド君」で場所を直す"
        elif state == "ready" and key == "erume" and not peer.app_dir:
            ls.note = ("erume のフォルダは見つからないが、T_N_E の 仲良し君out に置けば erume が読みに来る"
                       "（動いているかまで見たいときは「設定 → つながり」で erume のフォルダを選ぶ）")
        elif state == "ready":
            ls.note = ("抽出ロイド君を起動するとつながる（仲良し君は output を読むだけ）" if key == "extractor" else
                       "erume を起動するとつながる（仲良し君は out に置くだけ。erume が読みに来る）")
        res[key] = ls
    return res


def summary(res: dict[str, LinkState]) -> dict[str, Any]:
    """状況モニター（out/monitor/gui.json の "links"）に入れる形。時刻は入れない（変わったときだけ書くため）。"""
    return {k: {"title": v.title, "direction": v.direction, "state": v.state, "connected": v.connected,
                "pids": v.pids, "app_dir": v.app_dir, "via": v.via, "last_at": v.last_at} for k, v in res.items()}


def cli(args: Any, root: Path) -> int:
    cfg = links_config(root)
    res = check(root, cfg)
    if getattr(args, "json", False):
        print(json.dumps({k: v.to_dict() for k, v in res.items()}, ensure_ascii=False, indent=1))
    else:
        print("■ 抽出ロイド君・erume とのつながり" + ("" if cfg["enabled"] else "（メイン画面の表示はオフ）"))
        for v in res.values():
            for line in v.lines():
                print(line)
        if not IS_WIN and not Path("/proc").is_dir():
            print("※ この OS ではプロセスを見られないので、「接続中」は出ません")
    return 0


__all__ = ["LinkState", "Peer", "Proc", "PEERS", "check", "cli", "links_config", "resolve_peers", "scan_processes",
           "summary", "match"]
