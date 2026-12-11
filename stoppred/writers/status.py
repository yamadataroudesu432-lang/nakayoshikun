"""status.json と終わりの合図 _DONE / _JUDGED（B）。設計書 11.2・14.2。

- 成功（終了コード0）: status.json を書いてから合図を置く。
- 候補不足（4）: outputs.toml の done_on_few_candidates が true なら合図を置く。
- 止まった（1・2・3・5）: 合図を置かず、前回の合図が残っていれば消す。status.json に原因を書く。
"""
from __future__ import annotations

import json
from pathlib import Path

from stoppred.contracts import EXIT_FEW_CANDIDATES, EXIT_OK


def marker_key(kind: str) -> str:
    return "done" if kind == "predict" else "judged"


def should_mark(ctx) -> bool:
    if not ctx.ok:
        return False
    if ctx.exit_code == EXIT_OK:
        return True
    if ctx.exit_code == EXIT_FEW_CANDIDATES and ctx.kind == "predict":
        return bool(ctx.outputs["predict"].get("done_on_few_candidates", True))
    return False


def status_dict(ctx) -> dict:
    d = {
        "strategy": ctx.strategy.name,
        "kind": ctx.kind,
        "target_date": ctx.target_date,
        "trade_date": ctx.trade_date,
        "generated_at": ctx.generated_at,
        "exit_code": ctx.exit_code,
        "ok": should_mark(ctx),
        "warnings": list(ctx.warnings),
        "files": [p.name for p in ctx.written],
    }
    dq = (ctx.meta or {}).get("data_quality")
    if dq:
        d["data_quality"] = {k: dq[k] for k in ("level", "level_text", "coverage", "confidence", "substituted")
                             if k in dq}
    if ctx.error:
        d["error"] = ctx.error
    return d


def write(ctx) -> list[Path]:
    marker = ctx.path(marker_key(ctx.kind))
    if marker.exists():
        marker.unlink()                         # 書き直しの途中で erume が読まないように
    p = ctx.path("status")
    p.write_text(json.dumps(status_dict(ctx), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    out = [p]
    if should_mark(ctx):
        marker.write_text("", encoding="utf-8")
        out.append(marker)
    return out
