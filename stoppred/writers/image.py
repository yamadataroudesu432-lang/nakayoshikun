"""予想・答え合わせのたびに提供スペースの画像（PNG）を書く（stoppred/imaging.py）。

config/control.toml の [image] auto = true のときは全部のパターンで書く（既定は切。メイン画面の「画像を書き出す」で必要なときだけ書けば軽い）。
[image] auto が切でも、T_N_E のフォルダがあり [tne] auto_images = true（既定）なら、erume が朝に読む
stop_next_day（翌日ストップ）の画像だけは書く（T_N_E/仲良し君out/提供画像/ に置くため。ほかのパターンは書かない＝軽い）。
config/outputs.toml の formats に入れておく。status（_DONE / _JUDGED）より前に動く。書けなくても予想そのものは変えない。
"""
from __future__ import annotations

from pathlib import Path


def write(ctx) -> list[Path]:
    if not ctx.ok or ctx.kind not in ("predict", "judge"):
        return []
    from stoppred.control import load_control
    cfg = load_control(ctx.root)
    if not cfg["image"].get("auto") and (ctx.trial or not _for_tne(ctx, cfg)):
        return []
    from stoppred.imaging import write_images
    from stoppred.writers.json import payload
    try:
        paths, why = write_images(ctx.root, ctx.out_dir, kind=ctx.kind, body=payload(ctx), cfg=cfg,
                                  to_tne=not ctx.trial)
    except Exception as e:  # noqa: BLE001
        paths, why = [], f"{type(e).__name__}: {e}"
    if why:
        ctx.warnings.append(f"提供スペースの画像を書けなかった: {why}")
    return paths


def _for_tne(ctx, cfg) -> bool:
    """T_N_E に置く用途（erume が朝に読む）。T_N_E が無い PC では False（今までどおり書かない）。"""
    try:
        from stoppred import tne
        tc = tne.config(ctl=cfg)
        if not (tc.get("auto_images") and tc.get("save_images")):
            return False
        if getattr(getattr(ctx, "strategy", None), "name", "") != tne.MAIN_STRATEGY:
            return False
        return tne.active(ctx.root, tc) is not None
    except Exception:  # noqa: BLE001
        return False
