"""status.json と終わりの合図 _DONE / _JUDGED（B）。設計書 11.2・14.2。

- 成功（終了コード0）: status.json を書いてから合図を置く。
- 候補不足（4）: outputs.toml の done_on_few_candidates が true なら合図を置く。
- 予想信頼度（data_quality.confidence）が outputs.toml の min_confidence（%）に届かない: 予想のファイルは書くが、
  合図を置かない（erume は配信せず、notify も送らない）。status.json の held に理由を書く。
- 止まった（1・2・3・5）: 合図を置かず、前回の合図が残っていれば消す。status.json に原因を書く。
"""
from __future__ import annotations

import json
from pathlib import Path

from stoppred.contracts import EXIT_FEW_CANDIDATES, EXIT_OK


def marker_key(kind: str) -> str:
    return "done" if kind == "predict" else "judged"


def min_confidence(ctx) -> float:
    """予想提供の許可の基準（%）。outputs.toml の [predict] min_confidence（1〜100。0 なら見ない）。"""
    try:
        v = float((ctx.outputs.get("predict") or {}).get("min_confidence", 0) or 0)
    except (TypeError, ValueError):
        return 0.0
    return min(100.0, max(0.0, v))


def confidence_pct(ctx) -> float | None:
    dq = (ctx.meta or {}).get("data_quality") or {}
    c = dq.get("confidence")
    return None if c is None else float(c) * 100


def held_by_confidence(ctx) -> str:
    """信頼度が基準に届かず提供しない理由（届いていれば空）。"""
    if ctx.kind != "predict" or not ctx.ok or getattr(ctx, "force", False):
        return ""
    th = min_confidence(ctx)
    if th <= 0:
        return ""
    c = confidence_pct(ctx)
    if c is None:
        return f"予想信頼度が分からないので提供しない（基準 {th:.0f}%）"
    if c + 1e-9 < th:
        return f"予想信頼度 {c:.0f}% が基準 {th:.0f}% に届かないので提供しない（_DONE を置かない・erume に送らない）"
    return ""


def held_by_factcheck(ctx) -> str:
    """結果配信のファクトチェックで食い違いがあり、config/control.toml の [factcheck] gate = true なら止める理由。"""
    fc = getattr(ctx, "factcheck", None)
    if ctx.kind != "judge" or not fc or fc.get("ok", True) or not fc.get("gate"):
        return ""
    return f"ファクトチェックで食い違いが {len(fc.get('problems') or [])} 件あるので配信しない（_JUDGED を置かない）"


def should_mark(ctx) -> bool:
    if not ctx.ok:
        return False
    if held_by_confidence(ctx):
        return False
    if held_by_factcheck(ctx):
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
    held = held_by_confidence(ctx)
    if held:
        d["held"] = held
        d["min_confidence"] = min_confidence(ctx)
    if getattr(ctx, "force", False):
        d["forced"] = True
    fc = getattr(ctx, "factcheck", None)
    if fc:
        d["factcheck"] = {"ok": fc.get("ok"), "problems": len(fc.get("problems") or [])}
        if held_by_factcheck(ctx):
            d["held"] = held_by_factcheck(ctx)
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
