"""入力フォルダを読んでよいかの自動判定（合図のファイルは使わない）。

- collect が作るフォルダ: collect.json の先頭の state を見る（集め始めに collecting、終わりに done か waiting）。
- 手で置いたフォルダ: 書きかけのファイルが無く、最後の変更から settle_sec 秒たったら読む。
前の版が置いた _READY は、あっても無くても同じ（入力としても数えない）。

自動読み込み（watch）が軽く動くように、pandas などの重いものは読み込まない。
"""
from __future__ import annotations

import json
import re
import time
import tomllib
from pathlib import Path
from typing import Any

DEFAULT_SOURCES = Path(__file__).resolve().parents[2] / "config" / "sources.toml"
# python -m stoppred collect が置く記録（入力ファイルではない）
COLLECT_FILE = "collect.json"
COLLECT_JUDGE_FILE = "collect_judge.json"
OLD_MARKER = "_READY"                                 # 前の版が置いた空のファイル。過去のフォルダに残っていても無視する
_NOT_INPUT = {COLLECT_FILE, COLLECT_JUDGE_FILE, OLD_MARKER}
# collect.json の state
COLLECTING = "collecting"                             # コピーしている途中（途中で止まったときもこのまま残る）
WAITING = "waiting"                                   # 翌朝の取得など、必要な取得記録がまだ無い
DONE = "done"                                         # 集め終わった
_STATE_HEAD = re.compile(rb'^\s*\{\s*"state"\s*:\s*"(\w+)"')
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


def input_files(raw_dir: str | Path) -> list[Path]:
    raw = Path(raw_dir)
    try:
        return sorted(p for p in raw.iterdir() if p.is_file()
                      and not p.name.startswith(".") and p.name not in _NOT_INPUT)
    except OSError:
        return []


def collect_state(raw_dir: str | Path) -> str:
    """collect.json の state。collect が作ったフォルダでなければ空文字。

    state は collect.json の先頭に書くので、最初の少しだけ読む（日付の一覧は何百フォルダも見るため）。
    state の無い前の版の collect.json は、集め終わったものとして扱う。"""
    try:
        with open(Path(raw_dir) / COLLECT_FILE, "rb") as f:
            m = _STATE_HEAD.match(f.read(200))
    except FileNotFoundError:
        return ""
    except OSError:
        return COLLECTING                             # 置き換えている瞬間など。次に見たときに決まる
    return m.group(1).decode("ascii") if m else DONE


def _added_by_hand(raw: Path) -> bool:
    """取得を待っているフォルダに、collect のあとで人がファイルを足したか。"""
    from stoppred.core.unzip import extracted_files
    try:
        seen = json.loads((raw / COLLECT_FILE).read_text(encoding="utf-8")).get("seen")
    except (OSError, ValueError, AttributeError):
        return False
    if seen is None:
        return False
    known = set(seen) | extracted_files(raw)
    return any(p.name not in known and p.suffix.lower() != ".zip" for p in input_files(raw))


def ready_state(raw_dir: str | Path, sources_path: str | Path | None = None, *,
                now: float | None = None) -> tuple[bool, str]:
    """(読んでよいか, 理由)。

    collect が作ったフォルダは、集め終わっていれば（state = done）すぐ読む。集めている途中は待つ。
    取得を待っているフォルダ（waiting）は、人がファイルを足したときだけ下の自動判定に進む。
    手で置いたフォルダは、書きかけ（.tmp・.crdownload など）が無く、最後の書き込みから settle_sec 秒たっていれば読む。"""
    raw = Path(raw_dir)
    if not raw.is_dir():
        return False, "入力フォルダが無い"
    state = collect_state(raw)
    if state == DONE:
        return True, "集め終わっている"
    if state == COLLECTING:
        return False, "データを集めている途中（終わらないときは、もう一度データを取り込む）"
    if state and not _added_by_hand(raw):
        return False, "抽出ロイド君の取得がまだそろっていない"
    files = input_files(raw)
    from stoppred.core.unzip import pending_zips
    waiting = pending_zips(raw)
    if waiting:
        return False, f"zip をまだ展開していない（{waiting[0]}）"
    if not files:
        return False, "ファイルがまだ無い"
    partial = [p.name for p in files if _is_partial(p.name)]
    if partial:
        return False, f"書き込み中のファイルがある（{partial[0]}）"
    settle = float(_ready_cfg(sources_path).get("settle_sec", 60))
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
    return True, f"書き終わっている（{settle:.0f} 秒以上変化なし）"


def is_ready(raw_dir: str | Path, *, sources_path: str | Path | None = None) -> bool:
    """読んでよいか（ready_state）。"""
    return ready_state(raw_dir, sources_path)[0]
