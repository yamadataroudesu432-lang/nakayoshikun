"""jax 全銘柄_デイ／ナイト: 翌営業日の基準値段・ストップ値段・貸借区分（設計書 3.1）。

抽出roid君1号の取得時刻によって、翌営業日用の値幅表はデイとナイトのどちらかになる
（夜に取るとデイは当日用＝基準値段が前日終値、ナイトが翌日用。朝に取るとデイが翌日用）。
両方あるときは、予想側 jpxquote の終値（＝翌日の基準値段）との一致率が高い方を使う。
jpxquote が無い日は jpx 日報の終値で比べる。比べられないときはデイを使う。
"""
from __future__ import annotations

from dataclasses import replace

import pandas as pd

from stoppred.contracts import DateGateError, LayoutError
from stoppred.core.gates import double_band_gate, match_rate
from stoppred.core.layout import apply_layout

NIGHT = "limit_master_night"


def _read(ctx, logical: str, fi) -> pd.DataFrame:
    """比べるだけの読み込み（ctx.files・レイアウト履歴には残さない）。"""
    res = apply_layout(ctx.read_raw(fi, logical), ctx.layout(logical), logical=logical,
                       file=fi.name, target_date=ctx.trade_date)
    return res.df.drop_duplicates("code", keep="last").reset_index(drop=True)


def _closes(ctx) -> list[tuple[str, pd.DataFrame]]:
    """比べる相手: jpxquote（無ければ jpx 日報）の code・close。読めないファイルは飛ばす。"""
    out = []
    for logical in ("quote_today", "labels_daily"):
        if logical not in ctx.inventory.sources:
            continue
        if logical == "labels_daily":
            # 日報 CSV には日付が無く、夜は前営業日のまま残っていることがある。日付の入ったデータがあればそちらで比べる
            from stoppred.loaders.day_ref import reference
            ref = reference(ctx)
            if ref is not None:
                return [(ref.name, ref.df[["code", "close"]])]
        files = list(ctx.inventory.get(logical))
        if logical == "quote_today":
            # JPX株価_<コード>.json は1銘柄1ファイル。1本ずつ読むと遅いので日付ごとにまとめる（loaders/jpx_json.py）
            from stoppred.loaders.jpx_json import frames_by_date, is_quote_json
            js = [fi.path for fi in files if is_quote_json(fi.path)]
            files = [fi for fi in files if not is_quote_json(fi.path)]
            for name, raw in frames_by_date(js):
                try:
                    df = apply_layout(raw, replace(ctx.layout(logical), min_rows=0), logical=logical,
                                      file=name, target_date=ctx.trade_date).df
                except Exception:   # noqa: BLE001
                    continue
                if "close" in df and "code" in df:
                    out.append((name, df[["code", "close"]]))
        for fi in files:
            try:
                spec = ctx.layout(logical)
                if logical == "quote_today":
                    spec = replace(spec, min_rows=0)
                df = apply_layout(ctx.read_raw(fi, logical), spec, logical=logical, file=fi.name,
                                  target_date=ctx.trade_date).df
                if logical == "labels_daily":
                    from stoppred.loaders.labels import to_ohlc
                    df = to_ohlc(df)
            except Exception:   # noqa: BLE001  比べられないだけなので止めない
                continue
            if "close" in df and "code" in df:
                out.append((fi.name, df[["code", "close"]]))
        if out:
            return out
    return out


def _choose(ctx, logical: str):
    """(論理名, FileInfo) を返す。デイとナイトの両方があれば終値の一致率で選ぶ。"""
    day = [(logical, f) for f in ctx.inventory.get(logical)]
    if day and ctx.source(logical).is_given(day[0][1].name):
        ctx.gate("limit_master:choose", "ok", f"指定した {day[0][1].name} を使う")
        return day[0]
    night = [(NIGHT, f) for f in ctx.inventory.get(NIGHT)] if NIGHT in ctx.inventory.sources and not ctx.source(logical).only else []
    cands = day[:1] + night[:1]
    if len(cands) == 1:
        if cands[0][0] == NIGHT:
            ctx.gate("limit_master:choose", "ok", f"デイが無いのでナイト {cands[0][1].name} を使う")
        return cands[0]
    closes = _closes(ctx)
    if not closes and getattr(ctx, "allow_missing", False):
        # 代用して予想するとき（当日の4本値が無い）: ナイトは夜に取っても朝に取っても基準値段＝当日終値（翌営業日用）
        ctx.warnings.append("[limit_master] 比べる jpxquote・日報が無いので、翌営業日用のナイトを使う（代用して予想）")
        ctx.gate("limit_master:choose", "warn", "比べる終値なし → ナイト（代用して予想）")
        return cands[1]
    if not closes:
        ctx.warnings.append("[limit_master] デイとナイトの両方があるが、比べる jpxquote・日報が無いのでデイを使う")
        ctx.gate("limit_master:choose", "warn", "比べる終値なし → デイ")
        return cands[0]
    g = ctx.cfg["gates"]
    scored = []
    for lg, fi in cands:
        try:
            m = _read(ctx, lg, fi)
        except LayoutError as e:
            ctx.warnings.append(f"[limit_master] {fi.name} は読めないので候補から外す: {e}")
            continue
        best = max(match_rate(q, "close", m, "base_px", g["price_match_tolerance"])[0] for _, q in closes)
        scored.append((best, lg, fi))
    if not scored:
        return cands[0]
    detail = " / ".join(f"{fi.name} {r:.1%}" for r, _, fi in scored)
    best_rate, lg, fi = max(scored, key=lambda x: (x[0], x[1] == logical))   # 同率ならデイ
    if best_rate >= g["date_match_min"]:
        _unsure(ctx, scored, closes, lg, fi)
    if best_rate < g["date_match_min"]:
        ctx.warnings.append(f"[limit_master] 終値と基準値段の一致率がどれも低い（{detail}）。デイを使う")
        ctx.gate("limit_master:choose", "warn", f"{detail} → デイ")
        return cands[0]
    ctx.gate("limit_master:choose", "ok", f"終値=基準値段 {detail} → {fi.name}")
    return lg, fi


def _unsure(ctx, scored, closes, lg: str, fi) -> None:
    """日報だけを頼りにデイを選んだが、ナイトと中身が違うとき。日報とデイがそろって1日古いのか、予想日に取り直した
    のか見分けられないので、黙って使わずに止める（日付の入ったデータがあれば _closes がそちらで比べている）。"""
    if lg == NIGHT or len(scored) < 2 or "day_ref" not in ctx.extra or ctx.extra["day_ref"] is not None:
        return
    if ctx.extra.get("labels_only"):
        return
    other = next(f for _, k, f in scored if k == NIGHT)
    same, _ = match_rate(_read(ctx, lg, fi), "base_px", _read(ctx, NIGHT, other).rename(columns={"base_px": "night_px"}),
                         "night_px", ctx.cfg["gates"]["price_match_tolerance"])
    if same >= 0.8:
        return
    why = (
        f"{closes[0][0]}（日付なし）と {fi.name} は同じ日のものだが、{other.name} とは違う日のもの。"
        f"相場日 {ctx.trade_date} のものか確かめられないので使わない（1日古いファイルで予想しないため。"
        "相場日の JPXクオートか Japannext の銘柄ディレクトリ_夜 があれば確かめられる）")
    ctx.extra["undated_unsure"] = why               # 日報も当日の4本値に使わない（loaders/quote_today.py）
    raise DateGateError(f"[limit_master] {why}", logical="limit_master", file=fi.name)


def _check_day(ctx, lg: str, fi, df: pd.DataFrame) -> None:
    """日付の入ったデータと比べ、予想日用の値幅表でなければ使わない。"""
    ref = ctx.extra.get("day_ref")
    if ref is None or ctx.extra.get("labels_only"):
        return
    from stoppred.loaders.day_ref import master_day
    day = master_day(ctx, df, ref)
    if day != ctx.target_date:
        what = f"{day} の売買に使う値幅表" if day else "どの日の値幅表か分からない"
        raise DateGateError(f"[{lg}] {fi.name} は{what}で、予想日 {ctx.target_date} 用ではない（{ref.name} の終値と比べた）",
                            logical="limit_master", file=fi.name)


def load(ctx, logical: str) -> pd.DataFrame:
    lg, fi = _choose(ctx, logical)
    res = ctx.apply(lg, ctx.read_raw(fi, lg), fi, check_known=False)
    df = res.df.drop_duplicates("code", keep="last").reset_index(drop=True)
    _check_day(ctx, lg, fi, df)
    g = ctx.cfg["gates"]
    info = double_band_gate(df, ratio=g["double_band_ratio"], tolerance=g["double_band_tolerance"],
                            sample=int(g["double_band_sample"]), share=g["double_band_share"])
    ctx.gate("double_band", "ok",
             f"東証表との幅比 中央値 {info['ratio_median']:.2f}（2倍 {info['double']}/{info['checked']}）")
    for c in ("name", "margin_class"):
        if c not in df:
            df[c] = None
    for c in ("lot_size",):
        if c not in df:
            df[c] = float("nan")
    return df[["code", "name", "margin_class", "lot_size", "base_px", "max_px", "min_px"]]
