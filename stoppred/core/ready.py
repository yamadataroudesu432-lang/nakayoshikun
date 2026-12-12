"""入力フォルダを読んでよいかの判定（_READY か、書き終わったかの自動判定）。

自動読み込み（watch）が軽く動くように、pandas などの重いものは読み込まない。
"""
from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

DEFAULT_SOURCES = Path(__file__).resolve().parents[2] / "config" / "sources.toml"
# python -m stoppred collect が置く記録（入力ファイルではない）
COLLECT_FILE = "collect.json"
COLLECT_JUDGE_FILE = "collect_judge.json"
_NOT_INPUT = {COLLECT_FILE, COLLECT_JUDGE_FILE}
# 書きかけのファイル（ブラウザの保存途中・Excel の一時ファイルなど）。これがある間は読まない
_PARTIAL_SUFFIXES = (".tmp", ".part", ".crdownload", ".download", ".partial", ".!ut")


def _ready_cfg(sources_path: str | Path | None) -> dict[str, Any]:
    try:
        with open(sources_path or DEFAULT_SOURCES, "rb") as f:
            return tomllib.load(f)
    except OSError:
        return {}


def _is_partial(name: str) -> bool:
    n = name.lower()
    return n.endswith(_PARTIAL_SUFFIXES) or n.startswith("~$")


def input_files(raw_dir: str | Path, marker: str = "_READY") -> list[Path]:
    raw = Path(raw_dir)
    try:
        return sorted(p for p in raw.iterdir() if p.is_file() and p.name != marker
                      and not p.name.startswith(".") and p.name not in _NOT_INPUT)
    except OSError:
        return []


def ready_state(raw_dir: str | Path, sources_path: str | Path | None = None, *,
                now: float | None = None) -> tuple[bool, str]:
    """(読んでよいか, 理由)。

    ready_mode = "auto"（既定）: _READY があればそれで読む。無くても、ファイルが入っていて
      書きかけ（.tmp・.crdownload など）が無く、最後の書き込みから settle_sec 秒たっていれば読む。
      collect が作りかけのフォルダ（collect.json があり _READY が無い）は待つ。
    ready_mode = "marker": 前と同じく _READY が無ければ読まない。"""
    import time
    raw = Path(raw_dir)
    cfg = _ready_cfg(sources_path)
    marker = cfg.get("ready_marker", "_READY")
    if (raw / marker).exists():
        return True, f"{marker} あり"
    if not raw.is_dir():
        return False, "入力フォルダが無い"
    if str(cfg.get("ready_mode", "auto")).lower() == "marker":
        return False, f"{marker} が無い（データを取り込み終わっていない）"
    if (raw / COLLECT_FILE).exists():
        return False, f"collect が集めている途中（{marker} がまだ無い）"
    files = input_files(raw, marker)
    from stoppred.core.unzip import pending_zips
    waiting = pending_zips(raw)
    if waiting:
        return False, f"zip をまだ展開していない（{waiting[0]}）"
    if not files:
        return False, "ファイルがまだ無い"
    partial = [p.name for p in files if _is_partial(p.name)]
    if partial:
        return False, f"書き込み中のファイルがある（{partial[0]}）"
    settle = float(cfg.get("settle_sec", 60))
    from stoppred.core.unzip import extracted_files
    unzipped = extracted_files(raw)                      # zip から出したものは書き終わっている
    own = [p for p in files if p.name not in unzipped and p.suffix.lower() != ".zip"]
    if not own:
        return True, "zip から展開したファイル（書き終わっている）"
    try:
        newest = max(p.stat().st_mtime for p in own)
    except OSError:
        return False, "ファイルを確かめられない（書き込み中）"
    age = (time.time() if now is None else now) - newest
    if age < settle:
        return False, f"書き込み中かもしれない（最後の変更から {max(age, 0):.0f} 秒。{settle:.0f} 秒待つ）"
    return True, f"自動（{marker} なし・{settle:.0f} 秒以上変化なし）"


def is_ready(raw_dir: str | Path, marker: str = "_READY", *, sources_path: str | Path | None = None) -> bool:
    """読んでよいか。_READY があるか、自動判定（ready_state）で書き終わっていれば True。"""
    if (Path(raw_dir) / marker).exists():
        return True
    return ready_state(raw_dir, sources_path)[0]
