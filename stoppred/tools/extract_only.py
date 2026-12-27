"""抽出ロイド君の一括のうち、選んだ取得だけを流す（仲良し君の stoppred/gapfill.py が使う）。

抽出ロイド君の Python で、抽出ロイド君の本体のフォルダ（cli.py がある所）をカレントにして動かす:

    <抽出ロイド君の python> <この.py> <一括のモード> <取得,取得,...>
    例: python extract_only.py batch_stop_pre jax,tdnet

抽出ロイド君の cli.py run と同じエンジン（core.runner.run_job）に、一括の「選んだ取得だけ流す」
（opts["batch_include"]。抽出ロイド君の画面の項目選択と同じ）を渡すだけ。取得記録（output/manifest）も
ふだんどおり一括のモード名で残るので、仲良し君の collect はいつもどおり読める。

終了コード: 0 取れた / 1 取得が失敗・止まった / 2 引数がおかしい /
3 抽出ロイド君がほかの取得をしているので始めなかった（抽出ロイド君の cli.py の fetchlock.BUSY_EXIT をそのまま返す。
仲良し君は何も流し直さない） / 9 抽出ロイド君の中を読めない（版が違う。仲良し君は一括を丸ごと流し直す）
"""
from __future__ import annotations

import os
import sys


def main(argv: list[str]) -> int:
    if len(argv) != 2 or not argv[0] or not argv[1]:
        print("使い方: extract_only.py <一括のモード> <取得,取得,...>")
        return 2
    mode, children = argv[0], [c.strip() for c in argv[1].split(",") if c.strip()]
    # この.py のフォルダ（仲良し君の stoppred/tools）ではなく、抽出ロイド君の本体のフォルダから読む
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path[:] = [p for p in sys.path if os.path.abspath(p or ".") != here]
    sys.path.insert(0, os.getcwd())
    try:
        import cli                                   # noqa: PLC0415  抽出ロイド君の cli.py
        from core import store                       # noqa: PLC0415
        from core.settings import MODES, load_settings  # noqa: PLC0415
        run_and_print = cli._run_and_print           # noqa: SLF001
    except Exception as e:  # noqa: BLE001
        print(f"抽出ロイド君の中を読めない（{type(e).__name__}: {e}）。一括を丸ごと流してください")
        return 9
    meta = MODES.get(mode)
    if not meta or meta.get("engine") != "batch":
        print(f"一括のモードではない: {mode}")
        return 2
    known = list(meta.get("batch_modes") or [])
    picked = [c for c in children if c in known]
    if not picked:
        print(f"{mode} に入っていない取得: {','.join(children)}（入っているのは {','.join(known)}）")
        return 2
    store.init_db()
    store.seed_stocks_if_empty()
    opts = load_settings()
    opts["batch_include"] = picked
    print(f"一括 {mode} のうち {','.join(picked)} だけを流します（足りないデータだけ。仲良し君から）")
    return int(run_and_print(mode, ["BULK"], opts) or 0)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
