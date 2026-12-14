"""run.log（B）。設計書 10.5。

先頭に 使ったファイル名・md5・判定した相場日付・universe 件数・各ゲートの結果（✓／⚠／✗）を並べ、
そのあとに警告と予想の要約を書く。⚠ は予想は出ているが精度が下がっている状態、✗ は止まった原因。
predict と judge は同じ run.log に追記する。
"""
from __future__ import annotations

from pathlib import Path

GATE_MARK = {"ok": "✓", "warn": "⚠", "fail": "✗"}


def lines(ctx) -> list[str]:
    st = ctx.strategy
    out = [f"===== {ctx.kind} {st.name} target={ctx.target_date} generated_at={ctx.generated_at} ====="]
    out.append(f"ルール版: {st.params.get('rule_version', '')}　相場日: {ctx.trade_date or '-'}")
    meta = ctx.meta or {}
    for f in meta.get("files", []):
        out.append(f"  file {f.get('logical', '')}: {Path(str(f.get('path', ''))).name} "
                   f"md5={f.get('md5', '')} rows={f.get('rows', '')}")
    for line in meta.get("inventory", []) or []:
        out.append(f"  {line}")
    if "universe_count" in meta:
        out.append(f"  universe: {meta['universe_count']} 銘柄")
    dq = meta.get("data_quality")
    if dq:
        out.append(f"  データ: レベル {dq['level']}/5（{dq['level_text']}）集まり具合 {dq['coverage']:.0%}"
                   f" 信用度（目安）{dq['confidence']:.0%}"
                   + (f" 代用: {'・'.join(dq['substituted'])}" if dq.get("substituted") else ""))
    for x in meta.get("substitutes", []) or []:      # 何を何で代用したか（core/autosub.py の記録と同じ中身）
        keep = x.get("keep")
        out.append(f"  代用 {x.get('logical', '')}: {x.get('reason', '')} → {x.get('how', '')}"
                   + (f"　元ファイル {x['source_file']}" if x.get("source_file") else "")
                   + (f"　{int(x['rows']):,} 件" if x.get("rows") not in (None, "") else "")
                   + (f"　信用度の掛け率 {float(keep):.2f}" if keep not in (None, "") else ""))
    for g in meta.get("gates", []):
        out.append(f"  {GATE_MARK.get(g.get('status'), '?')} {g.get('name', '')}: {g.get('detail', '')}")
    if ctx.error:
        e = ctx.error
        out.append(f"  ✗ 停止 exit={e.get('exit_code')} {e.get('error')}: {e.get('message')}"
                   + (f"（{e.get('file')} {e.get('column') or ''}）" if e.get("file") else ""))
    for w in ctx.warnings:
        out.append(f"  ⚠ {w}")
    pred = ctx.prediction
    if pred is not None and len(pred):
        lab = ctx.labels.set_index(["direction", "code"]) if ctx.labels is not None else None
        for d, title in (("up", "S高"), ("down", "S安")):
            g = pred.loc[pred["direction"] == d].sort_values("rank")
            out.append(f"  [{title}] {len(g)} 銘柄（参考 {int(g['reference'].sum())}）")
            for _, r in g.iterrows():
                mark = ""
                if lab is not None and (d, r["code"]) in lab.index:
                    mark = f" → {lab.loc[(d, r['code']), 'mark']}"
                out.append(f"    {int(r['rank']):>2} {r['code']} {r['confidence']} "
                           f"{r['conditions'] or '参考'} r={float(r['r']):+.3f} "
                           f"到達率={float(r['hit_rate']):.3f}{mark}")
    out.append(f"  終了コード: {ctx.exit_code}")
    return out


def write(ctx) -> list[Path]:
    p = ctx.path("log")
    with open(p, "a", encoding="utf-8") as f:
        f.write("\n".join(lines(ctx)) + "\n")
    return [p]
