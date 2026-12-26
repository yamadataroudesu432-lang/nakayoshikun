"""予想に使うデータが「無い」「古い」ことを、予想を読む人に分かる文にする（2026-12-26）。

features.build が読み込みのあとに1回だけ呼ぶ。読み込み済みの表・記録とファイルの更新日時だけを見る（ファイルは開き直さない）。
文は、予想の warnings（predict.json・status.json・run.log）の先頭と、predict.xlsx の「説明」シート、メイン画面、通知に出る。
予想の選び方・信用度・predict.json の項目は変えない（warnings は前からある文字の一覧）。

  無い・代用 … core/readiness.data_quality の items（重みのある入力だけ）
  古い       … 中身の一番新しい日付（ctx.extra["data_days"]。ローダーが残す）か、ファイルを保存した日が相場日より前
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

HEAD = "データの注意: "


def note_day(ctx, logical: str, value: Any) -> None:
    """ローダーが、読んだ表の一番新しい日付を残す。日付が1つも無ければ何もしない。"""
    import pandas as pd
    t = pd.to_datetime(value, errors="coerce")
    if isinstance(t, (pd.Series, pd.Index)):
        t = t.max()
    if pd.isna(t):
        return
    days = ctx.extra.setdefault("data_days", {})
    days[logical] = max(t.date(), days.get(logical, date.min))


def _old(ctx, inv, logical: str) -> str:
    """古いときだけ、何日のものか。分からない・新しいときは空。"""
    want = ctx.trade_date
    day = (ctx.extra.get("data_days") or {}).get(logical)
    if day is not None:
        return f"中身の一番新しい日付が {day:%m/%d}" if day < want else ""
    if logical == "disclosure_tdnet":
        days = ctx.extra.get("tdnet_days") or []
        if days and want not in days:
            return "あるのは " + "・".join(f"{d:%m/%d}" for d in days) + " の開示"
        return ""
    files = inv.get(logical)
    if not files:
        return ""
    saved = datetime.fromtimestamp(max(f.mtime for f in files)).date()
    return f"保存した日が {saved:%m/%d}" if saved < want else ""


def data_notes(ctx, inv, dq: dict[str, Any], info: dict[str, dict]) -> list[str]:
    """古い・無いデータごとに1文。必須を先に並べる。全部そろっていれば空。"""
    want = f"{ctx.trade_date:%m/%d}"
    out: list[tuple[bool, str]] = []
    told: set[str] = set()
    tdnet_ok = ctx.trade_date in (ctx.extra.get("tdnet_days") or [])
    for i in dq.get("items", []):
        k = i["logical"]
        told.add(k)
        if k == "disclosure" and tdnet_ok:
            continue                            # TDnet の一覧に相場日の全開示があるので、無くてよい（source_info.toml）
        reason = i.get("reason") or ""
        state = "無く、別の日のものしか無い" if reason.startswith("別の日のデータ") else ("使えない" if reason and reason != "ファイルなし" else "無い")
        if i["status"] in ("substituted", "fallback"):
            how = "代わりのデータ（jpx 日報）で予想した" if i["status"] == "fallback" and k == "quote_today" \
                else f"代わり: {i.get('how') or '別のデータ'}"
        else:
            how = "使わずに予想した"
        out.append((bool(i.get("required")), f"{i.get('label', k)}（{want} の分）が{state}。{how}"))
    for k, src in inv.sources.items():
        if k in told or float(info.get(k, {}).get("weight", 0)) <= 0 or not inv.get(k):
            continue
        old = _old(ctx, inv, k)
        if old:
            out.append((src.required, f"{info[k].get('label', k)}が古い（{old}。要るのは {want} の分）。"
                                      "そのまま読んだので、この項目は当てにならない"))
    return [HEAD + t for _req, t in sorted(out, key=lambda x: not x[0])]


def notes_of(warnings: list[str] | None) -> list[str]:
    """warnings の中のデータの注意だけ（見出しを取った文）。"""
    return [w[len(HEAD):] for w in warnings or [] if str(w).startswith(HEAD)]
