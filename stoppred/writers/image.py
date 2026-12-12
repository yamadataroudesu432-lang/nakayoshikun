"""予想・答え合わせのたびに提供スペースの画像（PNG）を書く（stoppred/imaging.py）。

config/control.toml の [image] auto = true のときだけ動く（既定は切。メイン画面の「画像を書き出す」で必要なときだけ書けば軽い）。
config/outputs.toml の formats に入れておく。status（_DONE / _JUDGED）より前に動く。書けなくても予想そのものは変えない。
"""
from __future__ import annotations

from pathlib import Path


def write(ctx) -> list[Path]:
    if not ctx.ok or ctx.kind not in ("predict", "judge"):
        return []
    from stoppred.control import load_control
    cfg = load_control(ctx.root)
    if not cfg["image"].get("auto"):
        return []
    from stoppred.imaging import write_images
    from stoppred.writers.json import payload
    try:
        paths, why = write_images(ctx.root, ctx.out_dir, kind=ctx.kind, body=payload(ctx), cfg=cfg)
    except Exception as e:  # noqa: BLE001
        paths, why = [], f"{type(e).__name__}: {e}"
    if why:
        ctx.warnings.append(f"提供スペースの画像を書けなかった: {why}")
    return paths
