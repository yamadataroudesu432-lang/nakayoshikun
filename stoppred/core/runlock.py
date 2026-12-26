"""同じ予想日・同じパターンの予想と答え合わせを、PC の中で1度に1つだけにする（画面・コマンド・毎日の予約・統合コントローラー）。

鍵は logs/run/<予想日>_<パターン>.lock（出力先を変えた試しは別の鍵）。OS のファイルの鍵なので、途中で落ちても残らない。
あとから来た方は待たずに、何も書かずに終了コード 7 で終わる（先に動いている方の status.json・_DONE に触らない）。
鍵のファイルを作れないときは、今までどおり動く。設定 config/control.toml の [link] lock = false で使わない。
"""
from __future__ import annotations

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def lock_path(root: Path, day: str, strategy: str, out_root: str | Path | None = None) -> Path:
    out = Path(out_root or root / "out").resolve()
    tail = "" if out == (Path(root) / "out").resolve() else "_" + hashlib.sha256(str(out).encode()).hexdigest()[:8]
    return Path(root) / "logs" / "run" / f"{day}_{strategy}{tail}.lock"


@contextmanager
def hold(root: str | Path, day: str, strategy: str, out_root: str | Path | None = None) -> Iterator[bool]:
    """取れたら True、ほかで動いていれば False。"""
    from stoppred.control import load_control
    from stoppred.tne import _flag
    from stoppred.watch import SingleInstance
    root = Path(root)
    if not _flag((load_control(root).get("link") or {}).get("lock", True)):
        yield True
        return
    one = SingleInstance(lock_path(root, day, strategy, out_root))
    try:
        got = one.acquire()
    except OSError:                      # 書けない場所など。鍵が作れないだけで予想を止めない
        got = True
    try:
        yield got
    finally:
        if one.fh is not None:
            one.fh.close()
