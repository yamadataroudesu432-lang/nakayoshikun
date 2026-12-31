"""予想・答え合わせに足りないデータだけを、抽出ロイド君に取らせる（2026-12-20）。

これまでの自動抽出（collect の [auto_extract]、PR 41）は、足りない入力があると一括のモードを丸ごと流していた
（たとえば当日の4本値が1つ欠けただけで「ストップ予想 大引け後」全部。jpxquote を全銘柄 JPX で取る日は約100〜150分）。
ここでは、足りない入力（論理名）ごとに「どの一括の、どの取得か」（config/collect.toml の [gapfill.parts]）を引き、
一括のうちその取得だけを流させる。抽出ロイド君の一括は「選んだ取得だけ流す」（batch_include）ができ、
取得ごとの項目も一括の決まり（batch_items）でしぼられるので、取りに行くのは足りない所とその近くだけになる。
jpxquote は抽出ロイド君の「続きから」（output/resume）で、取り終わった銘柄を飛ばす。

軽くする決まり:
  - 足りないものが無ければ何もしない。抽出ロイド君の起動もしない
  - 抽出ロイド君の画面がいま取得中なら、その取得が終わるのを待ってから集め直す（同じものを2回取らない）。
    見るのは run/server.json と 127.0.0.1 への GET だけ（10 秒に1回）
  - 同じ一括に入る取得はまとめて1回で流す（抽出ロイド君の起動は一括ごとに1回）
  - 表に無い入力・取得記録だけが無いときは、これまでどおり一括を丸ごと流す（extractor.modes_for）
  - 抽出ロイド君の中身が変わって「選んだ取得だけ」が動かせないとき（終了コード 3）も、一括を丸ごと流す

抽出ロイド君は、仲良し君の tools/extract_only.py を抽出ロイド君の Python・本体のフォルダで動かす
（cli.py の run と同じエンジンに batch_include を渡すだけ。抽出ロイド君の側は何も変えない）。
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

HELPER = Path(__file__).resolve().parent / "tools" / "extract_only.py"
EXIT_NO_HELPER = 9        # extract_only.py: 抽出ロイド君の中を読めない（版が違う）→ 一括を丸ごと流す
EXIT_BUSY = 3             # 抽出ロイド君がほかの取得をしているので始めなかった（抽出ロイド君の fetchlock.BUSY_EXIT）→ 何も流し直さない
RECORD = ".gapfill.json"    # data/raw/<予想日>/ に残す記録（頭が「.」なので入力としては読まない）


@dataclass
class Part:
    """抽出ロイド君に1回で流す分: 一括のモード（parent）と、その中で流す取得（children）。"""
    parent: str
    children: list[str] = field(default_factory=list)
    logicals: list[str] = field(default_factory=list)

    def label(self) -> str:
        return f"{self.parent}（{'・'.join(self.children)} だけ）" if self.children else f"{self.parent}（丸ごと）"


def settings(cfg: dict[str, Any]) -> dict[str, Any]:
    g = cfg.get("gapfill") or {}
    return {"enabled": bool(g.get("enabled", True)),
            "wait_running": bool(g.get("wait_running", True)),
            "wait_max_min": float(g.get("wait_max_min", 30)),
            "parts": dict(g.get("parts") or {}),
            "judge_parts": dict(g.get("judge_parts") or {})}


def is_enabled(cfg: dict[str, Any]) -> bool:
    return settings(cfg)["enabled"]


def _split(spec: str) -> tuple[str, str]:
    parent, _, child = str(spec).partition(":")
    return parent.strip(), child.strip()


def plan(missing: list[str], lacking_modes: list[str], purpose: str, cfg: dict[str, Any],
         given: dict[str, str] | None = None) -> list[Part]:
    """足りない論理名から、流す分の並びを作る（一括ごとにまとめる。重複なし・足りない順）。

    表（[gapfill.parts]、答え合わせは [gapfill.judge_parts] を先に見る）に無い論理名は、これまでどおり
    [auto_extract.modes] の一括を丸ごと。取得記録だけが無いモード（lacking_modes）は、そのモードで
    足りない取得を流せば記録もできるので、丸ごとにするのは足りない入力が1つも無いときだけ。
    given は、人が指定したファイルが無い入力 → それを作るモード（core/inputspec.py）。分かっていれば表よりそちらを流す。
    """
    from stoppred.extractor import modes_for

    st = settings(cfg)
    table = {**st["parts"], **(st["judge_parts"] if purpose == "judge" else {})}
    parts: dict[str, Part] = {}
    whole: list[str] = []
    for k in missing:
        mode = (given or {}).get(k)
        if mode:
            if mode not in whole:
                whole.append(mode)
            continue
        spec = table.get(k)
        if not spec:
            for m in modes_for([k], [], purpose, cfg):
                if m not in whole:
                    whole.append(m)
            continue
        parent, child = _split(spec)
        p = parts.setdefault(parent, Part(parent))
        if child and child not in p.children:
            p.children.append(child)
        p.logicals.append(k)
    covered = set(parts)
    if not missing:
        whole += [m for m in lacking_modes if m not in whole]
    out = list(parts.values())
    for m in whole:
        if m in covered:
            # 丸ごと流す一括と同じなら、選んだ取得だけにしないで丸ごと（取り直す範囲は丸ごとが含む）
            for p in out:
                if p.parent == m:
                    p.children = []
            continue
        out.append(Part(m))
    return out


# ---------------------------------------------------------------------------
# 抽出ロイド君がいま取得中か（画面が動いているときだけ。読むだけ・軽い）
# ---------------------------------------------------------------------------
def active_job(app: Path) -> dict[str, Any] | None:
    """抽出ロイド君の画面がいま流している取得（{"job_id","mode"}）。画面が動いていない・取得していなければ None。"""
    from stoppred.trio import extractor_info

    info = extractor_info(app)
    if not info:
        return None
    try:
        from stoppred.appwatch import _http_json
        d = _http_json(int(info.get("port") or 5000), "/api/jobs/active", timeout=1.5)
    except Exception:  # noqa: BLE001
        return None
    return d if isinstance(d, dict) and d.get("job_id") else None


def wait_idle(app: Path, *, max_sec: float, poll_sec: float = 10, sleep=time.sleep,
              probe: Callable[[Path], dict[str, Any] | None] | None = None,
              progress: Callable[[str], None] | None = None) -> tuple[bool, str]:
    """抽出ロイド君が取得中なら終わるまで待つ。(待ったか, 何を待ったか)。max_sec を過ぎたら待つのをやめる。"""
    probe = probe or active_job
    job = probe(app)
    if not job:
        return False, ""
    what = str(job.get("mode") or job.get("job_id"))
    if progress:
        progress(f"抽出ロイド君がいま {what} を取得中なので、終わるのを待ちます（最大 {max_sec / 60:g} 分）")
    waited = 0.0
    while job and waited < max_sec:
        sleep(poll_sec)
        waited += poll_sec
        job = probe(app)
    return True, what


# ---------------------------------------------------------------------------
# 流す
# ---------------------------------------------------------------------------
def run_parts(out_dir: Path, parts: list[Part], *, cfg: dict[str, Any], root: Path | None = None,
              runner: Callable[..., Any] | None = None,
              progress: Callable[[str], None] | None = None) -> list:
    """分ごとに抽出ロイド君を流す。選んだ取得だけの分は tools/extract_only.py、丸ごとの分は [auto_extract].command。"""
    import subprocess

    from stoppred import extractor as X

    ae = cfg.get("auto_extract") or {}
    app = X.extractor_app_dir(out_dir, cfg, root)
    timeout = float(ae.get("timeout_min", 240)) * 60
    run = runner or subprocess.run
    py = X.extractor_python(app)
    done: list = []
    for p in parts:
        if not p.children:
            done += X.run_extraction(out_dir, [p.parent], cfg=cfg, root=root, runner=runner, progress=progress)
            continue
        cmd = [py, str(HELPER), p.parent, ",".join(p.children)]
        r = X.ExtractRun(f"{p.parent}:{','.join(p.children)}", cmd, str(app))
        if not (app / "cli.py").is_file():
            r.message = f"抽出ロイド君のフォルダに cli.py が無い: {app}（[auto_extract].app_dir で指定できる）"
            done.append(r)
            continue
        if progress:
            progress(f"抽出ロイド君に {p.label()} を取らせます（足りない: {'・'.join(p.logicals)}）")
        t0 = time.monotonic()
        try:
            cp = run(cmd, cwd=str(app), timeout=timeout)
            r.exit_code = int(getattr(cp, "returncode", 0) or 0)
        except FileNotFoundError as e:
            r.message = str(e)
        except subprocess.TimeoutExpired:
            r.exit_code = 124
            r.message = f"（{timeout / 60:g} 分で打ち切り）"
        except OSError as e:
            r.message = str(e)
        r.seconds = time.monotonic() - t0
        if r.exit_code == EXIT_BUSY:
            r.message = "（抽出ロイド君がほかの取得をしていて始めなかった。終わってからもう一度集める）"
        if r.exit_code == EXIT_NO_HELPER:
            r.message = "（抽出ロイド君の版が違い、選んだ取得だけは流せない。一括を丸ごと流す）"
            done.append(r)
            if progress:
                progress(r.line())
            done += X.run_extraction(out_dir, [p.parent], cfg=cfg, root=root, runner=runner, progress=progress)
            continue
        if progress:
            progress(r.line())
        done.append(r)
    return done


def record(raw_dir: Path, purpose: str, parts: list[Part], runs: list, waited: str = "",
           note: str = "") -> Path | None:
    """何を取りに行かせたか（取りに行かなかったときは何を取ればよいかと、その理由 note）を
    data/raw/<予想日>/.gapfill.json に残す（毎回上書き。小さい）。"""
    if not raw_dir.is_dir():
        return None                     # collect がフォルダを作らなかった日は何も置かない
    try:
        body = {"purpose": purpose, "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "waited_for": waited, "fetched": bool(runs), "note": note,
                "parts": [{"parent": p.parent, "children": p.children, "logicals": p.logicals} for p in parts],
                "runs": [{"mode": r.mode, "exit_code": r.exit_code, "seconds": round(r.seconds, 1),
                          "message": r.message} for r in runs]}
        path = raw_dir / RECORD
        path.write_text(json.dumps(body, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return path
    except OSError:
        return None


__all__ = ["EXIT_BUSY", "EXIT_NO_HELPER", "HELPER", "Part", "active_job", "is_enabled", "plan", "record", "run_parts",
           "settings", "wait_idle"]
