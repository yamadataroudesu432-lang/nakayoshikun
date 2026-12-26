"""erume（エルメの配信アプリ）に配信予約を頼む（メイン画面の「予想を出す」「結果を出す」の最後の工程）。

  python -m stoppred erume --kind morning --date 2026-12-16 [--mode register|draft|check] [--timing 07:00]

erume のフォルダで `node scripts/deliver.mjs --kind <morning|result> --date <日付> …` を1回流すだけ（erume の中身は変えない）。
erume が読むのは T_N_E/仲良し君out/提供画像/予想画像|結果画像/<予想日>.png（stop_next_day の画像。仲良し君の image が置く）。

  register … 配信登録まで。erume の決まりどおり、erume の操作画面の「配信前の確認」で確認番号を承認したときだけ登録する
             （--approval-dir に erume の logs を渡す）。erume の操作画面が開いていなければ承認できないので、下書きまでにする
  draft    … エルメに下書き保存まで（配信はしない）
  check    … 確認一覧を出すだけ（エルメに保存しない）

  --test   … erume の「テスト用のタグ」に送る（本番の友だちには送らない。erume の broadcast.test）

erume のフォルダは stoppred/links.py の resolve_peers（[links] erume_dir → 送り先の cwd → 隣のフォルダ）で決める。
軽くするため、ここでは PC 全体を探さない。

erume の配信設定（配信の時刻・管理用タイトル・配信先のタグ）を仲良し君から読み書きする:
  python -m stoppred erume-settings show [--json]
  python -m stoppred erume-settings set --morning-time 07:00 --result-tags "フェーズ②,新規登録" [--dry-run]
読み書きは erume 自身の一括セットアップ（scripts/setup.py --export / --apply）に頼む。erume の検証・.bak の
バックアップ・タグのファイル（config/tags.json）の決まりがそのまま効き、同じ処理を仲良し君に二重に持たない。
押したときに1回流すだけで、常駐はしない。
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
SETTING_KINDS = {"morning": "朝の配信", "result": "結果の配信"}
TAG_KINDS = {"morning": "朝の配信", "result": "結果の配信", "test": "テスト用"}
SETUP_TIMEOUT = 60


def norm_timing(v: str) -> str:
    """配信の時刻: 空・「設定どおり」なら ""（erume の設定の sendTime）、「すぐ」なら now、
    「前回と同じ」なら same（コピー元の配信の時刻のまま）、HH:MM ならそのまま。"""
    s = str(v or "").strip().translate(str.maketrans("０１２３４５６７８９：", "0123456789:"))
    if not s or "設定" in s:
        return ""
    if s in ("now", "すぐ", "すぐに配信"):
        return "now"
    if s in ("same", "前回と同じ"):
        return "same"
    if TIMING_RE.match(s):
        h, m = s.split(":")
        return f"{int(h):02d}:{m}"
    raise ValueError(f"配信の時刻「{v}」が読めない（07:00 のように HH:MM か「すぐ」「前回と同じ」「erume の設定どおり」）")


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


def build_command(d: Path, kind: str, day: str, mode: str, timing: str, node: str, test: bool = False,
                  extra: dict[str, str] | None = None) -> list[str]:
    cmd = [node, str(d / "scripts" / "deliver.mjs"), "--kind", kind, "--date", day]
    if mode == "register":
        cmd += ["--register", "--approval-dir", str(approval_dir(d))]
    elif mode == "draft":
        cmd += ["--draft"]
    if timing:
        cmd += ["--timing", timing]
    if test:
        cmd += ["--test"]
    for k, v in (extra or {}).items():
        cmd += [f"--{k}", v] if v else []
    return cmd


def run(root: str | Path, kind: str, day: str, *, mode: str = "register", timing: str = "", test: bool = False,
        extra: dict[str, str] | None = None) -> int:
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
    cmd = build_command(d, kind, day, mode, timing, node, test, extra)
    print(f"erume: {d}（{how}）")
    print(f"{KINDS[kind]}・{day}・{MODES[mode]}" + (f"・時刻 {timing}" if timing else "・時刻は erume の設定どおり")
          + ("・テスト用のタグに送る" if test else ""))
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
    return run(root, args.kind, args.date, mode=args.mode, timing=args.timing or "", test=bool(getattr(args, "test", False)),
               extra={k: getattr(args, k.replace("-", "_"), "") for k in ("caller", "delivery-mode", "deadline", "image-sha256")})


# ---------------------------------------------------------------------------
# erume の配信設定（時刻・タイトル・配信先のタグ）。erume の scripts/setup.py に頼む
# ---------------------------------------------------------------------------
def _setup_script(d: Path) -> Path:
    return d / "scripts" / "setup.py"


def _run_setup(d: Path, args: list[str]) -> tuple[int, str]:
    """erume の scripts/setup.py を erume のフォルダで1回流す（標準ライブラリだけで動くので仲良し君の Python で足りる）。"""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    kw: dict[str, Any] = {}
    if sys.platform.startswith("win"):
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        p = subprocess.run([sys.executable, "-s", str(_setup_script(d)), *args], cwd=d, env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=SETUP_TIMEOUT, **kw)
    except subprocess.TimeoutExpired:
        return 2, f"erume の設定の読み書きが {SETUP_TIMEOUT} 秒で終わらなかった"
    except OSError as e:
        return 2, f"erume の scripts/setup.py を流せなかった: {e}"
    out = (p.stdout or b"").decode("utf-8", errors="replace") + (p.stderr or b"").decode("utf-8", errors="replace")
    return p.returncode, out.strip()


def _local_override(d: Path) -> str:
    """erume の config/config.local.json に broadcast があれば、ここで保存した値より優先される（erume の決まり）。"""
    f = d / "config" / "config.local.json"
    if not f.is_file() or os.environ.get("LME_CONFIG"):
        return ""
    try:
        loc = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return f"erume の {f.name} が読めない（中身を確かめてください）"
    if isinstance(loc, dict) and "broadcast" in loc:
        return (f"erume の config/{f.name} に broadcast があり、ここで保存した時刻・タイトルより優先される"
                "（同じ項目を消すか、そちらを直してください）")
    return ""


def find_erume_for_settings(root: str | Path) -> tuple[Path | None, str]:
    """erume のフォルダ（配信予約と同じ決め方）。scripts/setup.py が無い古い erume なら理由を返す。"""
    d, how = erume_dir(root)
    if d is None:
        return None, how
    if not _setup_script(d).is_file():
        return None, f"erume のフォルダに scripts/setup.py が無い（古い erume）: {d}"
    return d, how


def read_settings(root: str | Path) -> dict[str, Any]:
    """erume の配信設定を読む。{"ok", "dir", "how", "settings", "warning", "error"}。
    settings は erume の書き出し（deliveries.morning/result の sendTime・nameFormat・copyTitlePattern、tags の morning/result/test）。"""
    d, how = find_erume_for_settings(root)
    res: dict[str, Any] = {"ok": False, "dir": str(d) if d else "", "how": how, "settings": {}, "warning": "", "error": ""}
    if d is None:
        res["error"] = how
        return res
    import tempfile
    fd, tmp = tempfile.mkstemp(prefix="erume_settings_", suffix=".json")
    os.close(fd)
    try:
        code, out = _run_setup(d, ["--export", tmp])
        if code != 0:
            res["error"] = f"erume の設定を読めなかった（終了コード {code}）: {out[-400:]}"
            return res
        try:
            res["settings"] = json.loads(Path(tmp).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            res["error"] = f"erume の書き出しが読めない: {e}"
            return res
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    res["settings"].pop("_comment", None)
    res["warning"] = _local_override(d)
    res["ok"] = True
    return res


def clean_tags(values: Any) -> list[str]:
    """タグの並び（改行・カンマ・読点区切りの文字列でも可）。空白を落とし、重複を除く（順番は残す）。"""
    if isinstance(values, str):
        values = re.split(r"[\n,、，]", values)
    out: list[str] = []
    for t in values or []:
        t = str(t).strip()
        if t and t not in out:
            out.append(t)
    return out


def make_bundle(cur: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """変わった項目だけの一括セットアップ内容（erume の setup.py --apply に渡す形）。
    new = {"deliveries": {kind: {"sendTime", "nameFormat"}}, "tags": {kind: [...]}}。書いていない項目は erume で変えない。"""
    bundle: dict[str, Any] = {}
    cd = cur.get("deliveries") or {}
    for kind, vals in (new.get("deliveries") or {}).items():
        if kind not in SETTING_KINDS:
            raise ValueError(f"配信の種類は morning か result（{kind}）")
        c = {}
        for key in ("sendTime", "nameFormat"):
            if key not in vals:
                continue
            v = str(vals[key] or "").strip()
            if key == "sendTime":
                v = norm_send_time(v)
            elif not v:
                raise ValueError(f"{SETTING_KINDS[kind]}の管理用タイトルを空にはできません（{{md}} は 12月10日、{{date}} は 2026/12/10）")
            if v != str((cd.get(kind) or {}).get(key, "")):
                c[key] = v
        if c:
            bundle.setdefault("deliveries", {})[kind] = c
    ct = cur.get("tags") or {}
    for kind, vals in (new.get("tags") or {}).items():
        if kind not in TAG_KINDS:
            raise ValueError(f"タグの種類は morning / result / test（{kind}）")
        tags = clean_tags(vals)
        if not tags:
            raise ValueError(f"{TAG_KINDS[kind]}のタグを1つ以上選んでください（空にすると全員に送られるおそれがあるため）")
        if tags != list(ct.get(kind) or []):
            bundle.setdefault("tags", {})[kind] = tags
    return bundle


def norm_send_time(v: str) -> str:
    """erume の sendTime（now・same・HH:MM）。「erume の設定どおり」は erume 側の値なので使えない。"""
    t = norm_timing(v)
    if not t:
        raise ValueError("erume の配信の時刻は「すぐ」「前回と同じ」か 07:00 のような時刻にしてください")
    return t


def apply_settings(root: str | Path, new: dict[str, Any], *, dry_run: bool = False,
                   current: dict[str, Any] | None = None) -> dict[str, Any]:
    """erume の配信設定を変える。{"ok", "changed", "bundle", "output", "error"}。変わる項目が無ければ erume を流さない。"""
    res: dict[str, Any] = {"ok": False, "changed": False, "bundle": {}, "output": "", "error": ""}
    d, how = find_erume_for_settings(root)
    if d is None:
        res["error"] = how
        return res
    if current is None:
        r = read_settings(root)
        if not r["ok"]:
            res["error"] = r["error"]
            return res
        current = r["settings"]
    try:
        bundle = make_bundle(current, new)
    except ValueError as e:
        res["error"] = str(e)
        return res
    res["bundle"] = bundle
    if not bundle:
        res["ok"] = True
        res["output"] = "erume の配信設定は変わっていない（何も書かない）"
        return res
    import tempfile
    fd, tmp = tempfile.mkstemp(prefix="erume_bundle_", suffix=".json")
    os.close(fd)
    try:
        Path(tmp).write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
        code, out = _run_setup(d, ["--apply", tmp, *(["--dry-run"] if dry_run else [])])
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    res["output"] = out.split("── セットアップの状態")[0].strip()   # erume の残りの準備の一覧は配信設定と関係ないので出さない
    if code != 0:
        res["error"] = f"erume が保存しなかった（終了コード {code}）"
        return res
    res["ok"] = True
    res["changed"] = not dry_run
    return res


def _settings_lines(s: dict[str, Any]) -> list[str]:
    def when(v: str) -> str:
        return {"now": "すぐ配信", "same": "前回と同じ"}.get(v, f"{v} に予約")
    lines = []
    for kind, label in SETTING_KINDS.items():
        d = (s.get("deliveries") or {}).get(kind) or {}
        lines.append(f"{label}: 時刻 {when(str(d.get('sendTime', 'now')))}・タイトル {d.get('nameFormat', '')}")
    for kind, label in TAG_KINDS.items():
        t = (s.get("tags") or {}).get(kind) or []
        lines.append(f"{label}のタグ（どれか1つでも付いている人）: " + ("・".join(t) if t else "（なし）"))
    return lines


def settings_cli(args: Any, root: Path) -> int:
    if args.action == "show":
        r = read_settings(root)
        if args.json:
            print(json.dumps(r, ensure_ascii=False, indent=2))
            return 0 if r["ok"] else 2
        if not r["ok"]:
            print(f"✗ {r['error']}", file=sys.stderr)
            print("  直し方: 「設定」→「つながり」で erume のフォルダを決める（control.toml [links] erume_dir）", file=sys.stderr)
            return 2
        print(f"erume: {r['dir']}（{r['how']}）")
        print("\n".join(_settings_lines(r["settings"])))
        if r["warning"]:
            print(f"⚠ {r['warning']}")
        return 0
    new: dict[str, Any] = {}
    for kind in SETTING_KINDS:
        for key, attr in (("sendTime", f"{kind}_time"), ("nameFormat", f"{kind}_title")):
            v = getattr(args, attr, None)
            if v is not None:
                new.setdefault("deliveries", {}).setdefault(kind, {})[key] = v
    for kind in TAG_KINDS:
        v = getattr(args, f"{kind}_tags", None)
        if v is not None:
            new.setdefault("tags", {})[kind] = v
    if not new:
        print("✗ 変える項目がない（--morning-time など）", file=sys.stderr)
        return 2
    r = apply_settings(root, new, dry_run=args.dry_run)
    if r["output"]:
        print(r["output"])
    if not r["ok"]:
        print(f"✗ {r['error']}", file=sys.stderr)
        return 2
    return 0
