"""答え合わせのたびの結果配信のファクトチェック（stoppred/factcheck.py の 1〜4。入力は読み直さないので軽い）。

config/outputs.toml の [judge] formats に入れておくと、status（_JUDGED）より前に動く。
config/control.toml の [factcheck] auto = false なら何もしない。gate = true で食い違いがあれば
ctx.factcheck を見た status が _JUDGED を置かない（配信しない）。
"""
from __future__ import annotations

import json
from pathlib import Path


def write(ctx) -> list[Path]:
    if ctx.kind != "judge" or not ctx.ok or ctx.labels is None:
        return []
    from stoppred.control import load_control
    from stoppred.core.versions import judged_predict
    from stoppred.factcheck import check, judge_params
    from stoppred.writers.json import payload
    fc = load_control(ctx.root)["factcheck"]
    if not fc.get("auto", True):
        return []
    try:
        used = judged_predict(ctx.out_dir, {"prediction": ctx.prediction_info}, ctx.files["predict_json"])
        predict = json.loads(used.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        predict = None
    res = check(payload(ctx), predict, judge_params(ctx.root, ctx.strategy.name))
    res.update({"target_date": ctx.target_date, "strategy": ctx.strategy.name, "auto": True,
                "gate": bool(fc.get("gate", False))})
    ctx.factcheck = res
    if not res["ok"]:
        ctx.warnings.append(f"ファクトチェックで食い違い {len(res['problems'])} 件（{ctx.out_dir / 'factcheck.json'}）"
                            + ("。配信しない" if res["gate"] else ""))
    p = ctx.out_dir / "factcheck.json"
    p.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    return [p]
