"""erume（エルメの配信アプリ）に配信予約を頼む（メイン画面の「予想を出す」「結果を出す」の最後の工程）。

  python -m stoppred erume --kind morning --date 2026-12-16 [--mode register|draft|check] [--timing 07:00]

erume のフォルダで `node scripts/deliver.mjs --kind <morning|result> --date <日付> …` を1回流すだけ（erume の中身は変えない）。
erume が読むのは T_N_E/仲良し君out/提供画像/予想画像|結果画像/<予想日>.png（stop_next_day の画像。仲良し君の image が置く）。

  register … 配信登録まで。erume の決まりどおり、erume の操作画面の「配信前の確認」で確認番号を承認したときだけ登録する
             （--approval-dir に erume の logs を渡す）。erume の操作画面が開いていなければ承認できないので、下書きまでにする
  draft    … エルメに下書き保存まで（配信はしない）
  check    … 確認一覧を出すだけ（エルメに保存しない）

erume のフォルダは stoppred/links.py の resolve_peers（[links] erume_dir → 送り先の cwd → 隣のフォルダ）で決める。
軽くするため、ここでは PC 全体を探さない。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

MODES = {"register": "配信予約（erume の画面で承認）", "draft": "下書きまで", "check": "確認だけ（保存しない）"}
KINDS = {"morning": "朝の配信（予想）", "result": "結果の配信"}
TIMING_RE = re.compile(r"^([01]?\d|2[0-3]):[0-5]\d$")


def norm_timing(v: str) -> str:
    """配信の時刻: 空・「設定どおり」なら ""（erume の設定の sendTime）、「すぐ」なら now、HH:MM ならそのまま。"""
    s = str(v or "").strip().translate(str.maketrans("０１２３４５６７８９：", "0123456789:"))
    if not s or "設定" in s:
        return ""
    if s in ("now", "すぐ", "すぐに配信"):
        return "now"
    if TIMING_RE.match(s):
        h, m = s.split(":")
        return f"{int(h):02d}:{m}"
    raise ValueError(f"配信の時刻「{v}」が読めない（07:00 のように HH:MM か「すぐ」「erume の設定どおり」）")


def erume_dir(root: str | Path) -> tuple[Path | None, str]:
    from stoppred.links import resolve_peers
    try:
        p = resolve_peers(root)["erume"]
    except Exception as e:  # noqa: BLE001
        return None, f"erume の場所を決められなかった: {type(e).__name__}: {e}"
    if not p.app_dir:
        return None, "erume のフォルダが見つからない"
    d = Path(p.app_dir)
    if not (d / "scripts" / "deliver.mjs").is_file():
        return None, f"erume のフォルダに scripts/deliver.mjs が無い: {d}"
    return d, p.how


def approval_dir(d: Path) -> Path:
    """erume の操作画面が承認を見るフォルダ（erume の config の upload.screenshotDir。既定 logs）。"""
    cfg: dict[str, Any] = {}
    for name in ("config.json", "config.example.json"):
        f = d / "config" / name
        if f.is_file():
            try:
                cfg = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                cfg = {}
            break
    loc = d / "config" / "config.local.json"
    if loc.is_file():
        try:
            up = (json.loads(loc.read_text(encoding="utf-8")).get("upload") or {})
            if up.get("screenshotDir"):
                cfg.setdefault("upload", {})["screenshotDir"] = up["screenshotDir"]
        except (OSError, ValueError, AttributeError):
            pass
    sd = str((cfg.get("upload") or {}).get("screenshotDir") or "logs")
    p = Path(sd)
    return p if p.is_absolute() else d / p


def erume_screen_up(root: str | Path) -> bool:
    """erume の操作画面が動いているか（127.0.0.1 の erume のポートに GET /api/status。1.5 秒まで）。"""
    try:
        from stoppred.trio import http_ok, trio_config
        return http_ok(trio_config(root)["erume_port"], "/api/status")
    except Exception:  # noqa: BLE001
        return False


def build_command(d: Path, kind: str, day: str, mode: str, timing: str, node: str) -> list[str]:
    cmd = [node, str(d / "scripts" / "deliver.mjs"), "--kind", kind, "--date", day]
    if mode == "register":
        cmd += ["--register", "--approval-dir", str(approval_dir(d))]
    elif mode == "draft":
        cmd += ["--draft"]
    if timing:
        cmd += ["--timing", timing]
    return cmd


def run(root: str | Path, kind: str, day: str, *, mode: str = "register", timing: str = "") -> int:
    """deliver.mjs を流して、その終了コードを返す。流せないときは理由と直し方を出して 2。"""
    if kind not in KINDS:
        print(f"✗ --kind は morning か result（{kind}）", file=sys.stderr)
        return 2
    if mode not in MODES:
        print(f"✗ --mode は register / draft / check（{mode}）", file=sys.stderr)
        return 2
    try:
        timing = norm_timing(timing)
    except ValueError as e:
        print(f"✗ {e}", file=sys.stderr)
        return 2
    d, how = erume_dir(root)
    if d is None:
        print(f"✗ {how}", file=sys.stderr)
        print("  直し方: 「設定」→「つながり」で erume のフォルダを決める（control.toml [links] erume_dir）", file=sys.stderr)
        return 2
    node = shutil.which("node")
    if not node:
        print("✗ Node.js（node）が見つからない。erume の配信には Node.js が要る", file=sys.stderr)
        print("  直し方: erume の 起動セットアップ.bat を一度流す（Node.js が入る）か、https://nodejs.org/ から入れる",
              file=sys.stderr)
        return 2
    if mode == "register" and not erume_screen_up(root):
        print("⚠ erume の操作画面が開いていないので、配信前の確認（承認）ができない。下書きまでにする")
        print("  配信予約まで進めるなら、erume を起動してからもう一度押す（「設定」→「一緒に起動」でまとめて起動できる）")
        mode = "draft"
    cmd = build_command(d, kind, day, mode, timing, node)
    print(f"erume: {d}（{how}）")
    print(f"{KINDS[kind]}・{day}・{MODES[mode]}" + (f"・時刻 {timing}" if timing else "・時刻は erume の設定どおり"))
    if mode == "register":
        print("erume の操作画面の「配信前の確認」に一覧が出たら、確認番号を承認すると配信予約になる（承認しなければ下書きのまま）")
    env = {**os.environ}
    kw: dict[str, Any] = {}
    if sys.platform.startswith("win"):
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        p = subprocess.Popen(cmd, cwd=d, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, **kw)
    except OSError as e:
        print(f"✗ erume を流せなかった: {e}", file=sys.stderr)
        return 2
    assert p.stdout is not None
    for raw in p.stdout:
        sys.stdout.write(raw.decode("utf-8", errors="replace"))
        sys.stdout.flush()
    code = p.wait()
    print(("✓" if code == 0 else "✗") + f" erume の終了コード {code}")
    return code


def cli(args: Any, root: Path) -> int:
    return run(root, args.kind, args.date, mode=args.mode, timing=args.timing or "")
