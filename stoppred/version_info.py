"""いま動いている仲良し君の版と、入れ替え忘れの見分け（軽い。ファイルの先頭を読むだけで、通信はしない）。

  - 版は stoppred/__init__.py の __version__（docs/VERSION と同じ）。メイン画面の題名・実行中ログ・
    logs/launcher.log・out/watch.log・稼働チェックに出す。
  - newer_copies: このフォルダの中（nakayoshikun/nakayoshikun）か隣に、もっと新しい版の仲良し君があれば知らせる。
    zip を展開しただけで上書きできていない・古いフォルダの方を開いている、に気づくため。
  - stale_running: 動いたままの画面・自動読み込みが、いまのフォルダの版と違うか（上書きしたが起動し直していない）。
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from stoppred import __version__

_VER = re.compile(r'^__version__\s*=\s*["\']([0-9][0-9.]*)["\']', re.M)


def _key(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split(".") if x.isdigit())


def version_of(folder: str | Path) -> str:
    """仲良し君のフォルダの版。仲良し君でなければ空文字。"""
    try:
        with open(Path(folder) / "stoppred" / "__init__.py", encoding="utf-8") as f:
            m = _VER.search(f.read(2000))
    except (OSError, UnicodeError):
        return ""
    return m[1] if m else ""


def newer_copies(root: str | Path) -> list[tuple[str, Path]]:
    """root より新しい版の仲良し君（中と隣の1段だけ）。新しい順。"""
    root = Path(root).resolve()
    mine = version_of(root) or __version__
    out = []
    for base in (root, root.parent):
        try:
            with os.scandir(base) as it:
                kids = [Path(e.path) for e in it if e.is_dir() and not e.name.startswith(".")]
        except OSError:
            continue
        for k in kids:
            for d in (k, k / "nakayoshikun"):          # 「名前_日時/nakayoshikun」の形に展開したときも
                v = version_of(d) if d != root else ""
                if v and _key(v) > _key(mine):
                    out.append((v, d))
    return sorted(set(out), key=lambda x: (_key(x[0]), str(x[1])), reverse=True)


def newer_lines(root: str | Path) -> tuple[str, str] | None:
    """(知らせる文, 対処)。無ければ None。"""
    got = newer_copies(root)
    if not got:
        return None
    v, d = got[0]
    return (f"もっと新しい版 {v} が {d} にある。いま使っているのは版 {version_of(root) or __version__}（{root}）",
            f"stop_all.bat のあと、{d} の中身を {root} に上書きして、setup.bat → start_all.bat")


def stale_running(root: str | Path, tool: str) -> str:
    """動いている tool（watch / gui）の版が、いまのフォルダの版と違えばその版（記録が無い古い版は「不明」）。同じなら空文字。"""
    root = Path(root)
    p = root / "out" / "monitor" / "watch.json" if tool == "watch" else root / "logs" / "run" / f"{tool}.json"
    try:
        rec = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    v = str(rec.get("version") or "不明") if isinstance(rec, dict) else ""
    return "" if v == __version__ else v


__all__ = ["newer_copies", "newer_lines", "stale_running", "version_of"]
