"""7シートの Excel（B）。設計書 2.3。列は名前で固定する（並びは config/outputs.toml の [columns] の順）。

シート: 予想記録・提供スペース・集計・ストップ高予想・ストップ安予想・シミュレート結果・説明
（名前と順は strategies/<name>.toml の output_sheets）。predict のときは結果の列が空で、
judge のときは ◎☆〇×・騰落率・100株損益が入る。予想記録シートは〇×、提供スペースだけ ◎☆〇×。
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from stoppred.core.freshness import HEAD, notes_of

HEADER_FILL = PatternFill("solid", fgColor="DDEBF7")


def _merged(ctx) -> pd.DataFrame:
    pred = ctx.prediction.copy()
    if ctx.labels is not None and len(pred):
        pred = pred.merge(ctx.labels, on=["direction", "code"], how="left")
    return pred


def _display(ctx, df: pd.DataFrame, extra: list[str] = ()) -> pd.DataFrame:
    """内部名の表を表示名の表に。方向は S高／S安 に直す。"""
    cols = dict(ctx.outputs["columns"])
    jcols = ctx.outputs["judge_columns"]
    for k in extra:
        cols[k] = jcols.get(k, k)
    use = [c for c in cols if c in df.columns]
    out = df[use].copy()
    if "direction" in out:
        out["direction"] = out["direction"].map(ctx.outputs["labels"]).fillna(out["direction"])
    return out.rename(columns={c: cols[c] for c in use})


def _record_mark(mark, right: bool) -> str:
    """予想記録シートは方向の当たり外れだけ。騰落率の符号で決める（☆でも終値が逆なら ×）。"""
    if mark in ("◎", "☆", "〇", "×"):
        return "〇" if right else "×"
    return "" if mark is None or (isinstance(mark, float) and pd.isna(mark)) else str(mark)


def sheet_record(ctx, p: pd.DataFrame) -> pd.DataFrame:
    p = p.sort_values(["direction", "rank"], ascending=[False, True])
    if "mark" in p:
        up = p["direction"] == "up"
        right = (up & (p["return"] > 0)) | (~up & (p["return"] < 0))
        p = p.assign(mark=[_record_mark(m, bool(r)) for m, r in zip(p["mark"], right)])
    else:
        p = p.assign(mark="", **{"return": float("nan")})
    return _display(ctx, p, ["mark", "return"])


def sheet_space(ctx, p: pd.DataFrame) -> pd.DataFrame:
    p = p.sort_values(["direction", "rank"], ascending=[False, True])
    if "mark" not in p:
        p = p.assign(mark="", **{"return": float("nan")})
    keep = ["rank", "code", "name", "direction", "confidence", "conditions", "reason", "mark", "return"]
    cols = dict(ctx.outputs["columns"]) | {k: ctx.outputs["judge_columns"][k] for k in ("mark", "return")}
    out = p[keep].copy()
    out["direction"] = out["direction"].map(ctx.outputs["labels"])
    out = out.rename(columns={c: cols[c] for c in keep})
    # 予想信頼度（%）を確度の右に並べる（到達率見積りを % にしたもの。確度の記号は変えない）
    if "hit_rate" in p:
        from stoppred.writers.json import confidence_pct
        out.insert(out.columns.get_loc(cols["confidence"]) + 1, "予想信頼度（%）",
                   [confidence_pct(v) for v in p["hit_rate"]])
    return out


def sheet_summary(ctx, p: pd.DataFrame) -> pd.DataFrame:
    rows = []
    lab = ctx.outputs["labels"]
    for d in ("up", "down"):
        g = p.loc[p["direction"] == d]
        for conf in ("◎", "○", "△", "参考"):
            h = g.loc[g["confidence"] == conf]
            row = {"方向": lab[d], "確度": conf, "件数": len(h),
                   "到達率見積り（平均）": round(float(h["hit_rate"].mean()), 4) if len(h) else None}
            if "mark" in h:
                v = h.loc[h["mark"].isin(["◎", "☆", "〇", "×"])]
                for m in ("◎", "☆", "〇", "×"):
                    row[m] = int((v["mark"] == m).sum())
                row["到達率（◎＋☆）"] = round(float(v["mark"].isin(["◎", "☆"]).mean()), 4) if len(v) else None
                row["方向的中率"] = round(float(v["mark"].isin(["◎", "☆", "〇"]).mean()), 4) if len(v) else None
            rows.append(row)
    return pd.DataFrame(rows)


def _direction(d: str) -> Callable:
    def f(ctx, p: pd.DataFrame) -> pd.DataFrame:
        g = p.loc[p["direction"] == d].sort_values("rank")
        extra = ["mark", "return"] if "mark" in g else []
        return _display(ctx, g, extra)
    return f


def sheet_simulation(ctx, p: pd.DataFrame) -> pd.DataFrame:
    """100株を前日終値で建て当日終値で決済（S安予想は売りから）。predict のときは値が空。"""
    p = p.sort_values(["direction", "rank"], ascending=[False, True])
    if "pnl_100" not in p:
        p = p.assign(prev_close=float("nan"), close=float("nan"), pnl_100=float("nan"),
                     mark="", **{"return": float("nan")})
    keep = ["rank", "code", "name", "direction", "prev_close", "close", "return", "pnl_100", "mark"]
    out = _display(ctx, p[keep], ["prev_close", "close", "return", "pnl_100", "mark"])
    total = {c: None for c in out.columns}
    total[ctx.outputs["columns"]["name"]] = "合計"
    total[ctx.outputs["judge_columns"]["pnl_100"]] = float(p["pnl_100"].sum()) if p["pnl_100"].notna().any() else None
    return pd.concat([out, pd.DataFrame([total])], ignore_index=True)


def _man(yen: float) -> str:
    return f"{yen / 10000:,.0f}万円"


def rule_lines(params: dict) -> list[tuple[str, str]]:
    """説明シートの条件・確度・到達率の文。数字は stop_next_day.toml から作る（直書きしない）。"""
    c, cf, h = params.get("conditions"), params.get("confidence"), params.get("hit_rate")
    if not (c and cf and h):
        return []
    return [
        ("条件①", f"r ≥ {c['c1_r_min']:.2f} かつ 夜間PTS売買代金 ≥ {_man(c['c1_night_value_min_yen'])}"),
        ("条件②", f"当日が終値ストップ かつ r ≥ {c['c2_r_min']:.2f}"),
        ("条件③", f"（材料あり または 夜間PTS売買代金 ≥ {_man(c['c3_night_value_min_yen'])}） "
                 f"かつ r ≥ {c['c3_r_min']:.2f}"),
        ("条件④", f"S安のみ。空売り価格規制に抵触 かつ r ≥ {c['c4_r_min']:.2f}"),
        ("確度", f"◎ ①を含む・r≥{cf['top_r_min']:.2f}・配分 ／ ○ ②を含む・r≥{cf['mid_r_min']:.2f} ／ "
                 "△ それ以外（④のみは必ず△）／ 参考 条件外の数合わせ"),
        ("到達率見積り", "（条件の組み合わせ別到達率＋r帯別到達率）÷2。"
                       f"日中PTSだけで判定した行は ×{h['day_pts_factor']}"),
    ]


def data_lines(ctx) -> list[tuple[str, str]]:
    """予想に使ったデータの古い・無いもの（core/freshness.py）。答え合わせのときは出さない。"""
    if ctx.kind != "predict" or not (ctx.meta or {}).get("data_quality"):
        return []
    return [("データの注意", t) for t in notes_of(ctx.warnings)] or [("データの注意", "古いもの・無いものはありません")]


def sheet_explain(ctx, p: pd.DataFrame) -> pd.DataFrame:
    st = ctx.strategy
    items = [
        ("パターン", f"{st.title}（{st.name}）"),
        ("予想する日", ctx.target_date),
        ("特徴量の相場日", ctx.trade_date or ""),
        ("ルール版", st.params.get("rule_version", "")),
        ("作成日時", ctx.generated_at),
        ("終了コード", ctx.exit_code),
    ] + data_lines(ctx) + rule_lines(st.params) + [
        ("結果の記号", "◎ 終値ストップ ／ ☆ ザラ場でタッチ ／ 〇 方向は当たり ／ × 外れ ／ － 結果なし"),
    ]
    items += [("警告", w) for w in ctx.warnings if not str(w).startswith(HEAD)]
    return pd.DataFrame(items, columns=["項目", "内容"])


BUILDERS: dict[str, Callable] = {
    "予想記録": sheet_record,
    "提供スペース": sheet_space,
    "集計": sheet_summary,
    "ストップ高予想": _direction("up"),
    "ストップ安予想": _direction("down"),
    "シミュレート結果": sheet_simulation,
    "説明": sheet_explain,
}

PERCENT_HEADERS = ("到達率見積り", "騰落率", "到達率（◎＋☆）", "方向的中率", "到達率見積り（平均）")


def _no_formula(ws) -> None:
    """外から来た文字（銘柄名・開示の表題など）が「=」で始まっても、Excel の式にしないで文字のまま置く。"""
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            if cell.data_type == "f":
                cell.data_type = "s"


def _format(ws, df: pd.DataFrame) -> None:
    for i, col in enumerate(df.columns, start=1):
        cell = ws.cell(row=1, column=i)
        cell.font = Font(bold=True)
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center")
        width = max([len(str(col))] + [len(str(v)) for v in df[col].head(50).tolist()]) + 2
        ws.column_dimensions[get_column_letter(i)].width = min(max(width * 1.3, 6), 80)
        fmt = None
        if col in PERCENT_HEADERS:
            fmt = "0.0%"
        elif col == "r":
            fmt = "+0.000;-0.000;0.000"
        elif col in ("PTS売買代金", "100株損益"):
            fmt = "#,##0"
        if fmt:
            for r in range(2, len(df) + 2):
                ws.cell(row=r, column=i).number_format = fmt
    ws.freeze_panes = "A2"


def write(ctx) -> list[Path]:
    if not ctx.ok:
        return []
    p = _merged(ctx)
    if p.empty:
        p = pd.DataFrame(columns=list(dict.fromkeys(list(ctx.outputs["columns"]) + ["direction", "reference"])))
    path = ctx.path("predict_xlsx" if ctx.kind == "predict" else "judge_xlsx")
    tmp = path.with_name(path.stem + ".tmp.xlsx")
    sheets = ctx.strategy.output_sheets or list(BUILDERS)
    with pd.ExcelWriter(tmp, engine="openpyxl") as xw:
        for name in sheets:
            fn = BUILDERS.get(name)
            if fn is None:
                ctx.warnings.append(f"xlsx: 知らないシート名 {name}（飛ばした）")
                continue
            df = fn(ctx, p)
            df.to_excel(xw, sheet_name=name, index=False)
            _no_formula(xw.sheets[name])
            _format(xw.sheets[name], df)
    tmp.replace(path)
    return [path]
