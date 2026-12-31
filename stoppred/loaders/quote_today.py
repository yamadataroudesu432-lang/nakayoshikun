"""抽出roid君1号_jpxquote［JPX株価_現在値］（2分割を結合）と JPX株価_<コード>.json（jpx_json.py でまとめる）。

フォルダに「予想に使う日（前営業日）」と「答え合わせの日（対象日）」の両方の jpxquote が
置かれることがある（設計書 10.2）。ファイル名の日付は取得日なので信用せず（設計書 4章）、
中身で振り分ける:
  当日終値（現在値）  ＝ 翌日マスターの base_px → 予想側（quote_today）
  前日終値            ＝ 翌日マスターの base_px → 答え側（labels）
"""
from __future__ import annotations

from dataclasses import replace

import pandas as pd

from stoppred.contracts import DateGateError, LayoutError, SummaryBookError, UnreadableFileError
from stoppred.core.gates import classify_quote, date_gate, match_rate
from stoppred.core.layout import apply_layout
from stoppred.core.reference import apply_reference, canonical_sector, load_reference

COLS = ["code", "name", "market", "sector33", "prev_close", "open", "high", "low", "close",
        "change", "volume", "value", "trade_date"]


def _finish(df: pd.DataFrame, trade_date) -> pd.DataFrame:
    for c in COLS:
        if c not in df:
            df[c] = float("nan") if c not in ("name", "market", "sector33", "trade_date") else None
    df["trade_date"] = pd.to_datetime(df["trade_date"], errors="coerce").dt.normalize()
    df["trade_date"] = df["trade_date"].fillna(pd.Timestamp(trade_date))
    return df.drop_duplicates("code", keep="last")[COLS].reset_index(drop=True)


def _read_files(ctx, logical: str, src_logical: str, per_file) -> list[tuple[str, pd.DataFrame]]:
    """jpxquote（または代用の日報）を1本ずつ読む。読めないファイル（「取得なし」だけ等）は飛ばす。"""
    out = []
    files = list(ctx.inventory.get(src_logical))
    if src_logical == logical:
        # JPX株価_<コード>.json（1銘柄1ファイル）は日付ごとに1つの表にまとめて、jpxquote と同じに扱う
        from stoppred.loaders.jpx_json import frames_by_date, is_quote_json
        js = [fi for fi in files if is_quote_json(fi.path)]
        files = [fi for fi in files if not is_quote_json(fi.path)]
        if js:
            for name, raw in frames_by_date([fi.path for fi in js]):
                try:
                    df = ctx.apply(logical, raw, js[-1], spec=per_file, check_rows=False,
                                   check_known=False, record=False).df
                except LayoutError as e:
                    ctx.warnings.append(f"[{logical}] {name} は読めないので使わない: {e}")
                    ctx.gate(f"layout:{logical}", "warn", f"{name}: {e}")
                    continue
                out.append((name, df))
    for fi in files:
        try:
            if src_logical == logical:
                df = ctx.apply(logical, ctx.read_raw(fi, logical), fi, spec=per_file,
                               check_rows=False, check_known=False, record=False).df
            else:
                from stoppred.loaders.labels import to_ohlc
                df = to_ohlc(ctx.apply(src_logical, ctx.read_raw(fi, src_logical), fi).df)
        except SummaryBookError as e:
            ctx.gate(f"skip:{logical}", "ok", str(e))          # 中身の無いまとめの冊。警告にしない
            continue
        except LayoutError as e:
            if isinstance(e, UnreadableFileError) or ctx.source(logical).is_given(fi.name):
                ctx.extra.setdefault("quote_unreadable", []).append(e)
            ctx.warnings.append(f"[{logical}] {fi.name} は読めないので使わない: {e}")
            ctx.gate(f"layout:{logical}", "warn", f"{fi.name}: {e}")
            continue
        out.append((fi.name, df))
    return _join_same_day(out)


def _day_of(df: pd.DataFrame):
    d = pd.to_datetime(df["trade_date"], errors="coerce").dt.normalize().mode() if "trade_date" in df else []
    return d.iloc[0] if len(d) else None


def _join_same_day(named: list[tuple[str, pd.DataFrame]], small: int = 300) -> list[tuple[str, pd.DataFrame]]:
    """TradingView の表（tvquote_…csv）に無い銘柄だけの JPX株価 JSON を、同じ日付の TradingView の表に足す。
    数十銘柄だけでは「何日の相場か」の照合（一致率）が決まらず、別の営業日として捨ててしまうため。"""
    tv = {_day_of(df): i for i, (n, df) in enumerate(named) if n.startswith("tvquote_")}
    out, more = list(named), {}
    for n, df in named:
        i = tv.get(_day_of(df))
        if i is not None and not n.startswith("tvquote_") and len(df) < small:
            more.setdefault(i, []).append((n, df))
    for i, parts in more.items():
        name, base = named[i]
        out[i] = (f"{name}＋{'・'.join(n for n, _ in parts)}",
                  pd.concat([base, *(d for _, d in parts)], ignore_index=True))      # 同じ銘柄は後ろ（JPX）が残る
    gone = {n for parts in more.values() for n, _ in parts}
    return [x for x in out if x[0] not in gone]


def _role_by_date(ctx, df: pd.DataFrame) -> str:
    """マスターが無いときの振り分け: jpxquote の日付列（多数決）が相場日なら input、対象日なら result。
    日付列が無い（日報など）ときは従来どおり input とみなす。"""
    if "trade_date" not in df or df["trade_date"].isna().all():
        return "input"
    d = pd.to_datetime(df["trade_date"], errors="coerce").dt.normalize().mode()
    if d.empty:
        return "input"
    d = d.iloc[0].date()
    if d == ctx.target_date:
        return "result"
    if d == ctx.trade_date:
        return "input"
    return "unknown"


def _role_by_pts(ctx, df: pd.DataFrame) -> str:
    """マスターも日付列も無いときの振り分け: 相場日の夜間PTSの値段が当日終値でなく前日終値に合えば答え側（result）。
    PTS が読めなければ従来どおり input。"""
    if "pts_ref" not in ctx.extra:
        ref = None
        if "pts_night" in ctx.inventory.sources and ctx.inventory.get("pts_night"):
            from stoppred.loaders._pts import _date_in_name
            fi = next((c for c in ctx.inventory.candidates.get("pts_night", [])
                       if _date_in_name(c.name) == ctx.trade_date), ctx.inventory.get("pts_night")[0])
            try:
                p = apply_layout(ctx.read_raw(fi, "pts_night"), ctx.layout("pts_night"), logical="pts_night",
                                 file=fi.name, target_date=ctx.trade_date).df
                ref = p.drop_duplicates("code").set_index("code")["close"].astype(float)
            except (LayoutError, OSError, KeyError):
                ref = None
        ctx.extra["pts_ref"] = ref
    ref = ctx.extra["pts_ref"]
    if ref is None or "prev_close" not in df:
        return "input"
    p = df["code"].map(ref)
    near_close = (p / df["close"] - 1).abs().median()
    near_prev = (p / df["prev_close"] - 1).abs().median()
    lim = ctx.cfg["gates"].get("pts_night_close_dev_max", 0.015)      # _pts.py の照合と同じ
    return "result" if near_prev < near_close and near_prev <= lim else "input"


def _classify(ctx, named, groups, rates, *, undated: bool = False, logical_name: str = "quote_today") -> None:
    master = ctx.extra.get("limit_master_df")
    g = ctx.cfg["gates"]
    ref = None
    if undated:
        from stoppred.loaders.day_ref import reference
        ref = reference(ctx)
        if ref is None and named and not ctx.extra.get("labels_only"):
            unsure = ctx.extra.get("undated_unsure")
            if unsure:
                ctx.extra.setdefault("stale_quotes", []).append(unsure)
                return
            ctx.extra["quote_day_unsure"] = True          # 夜間PTSの代わりを確かめる基準にしない（loaders/day_ref.py）
            ctx.warnings.append(f"[{logical_name}] {'・'.join(n for n, _ in named)} には日付が無く、比べられる日付入りのデータも無いので、"
                                f"相場日 {ctx.trade_date} のものか確かめていない")
    for name, df in named:
        if ref is not None:
            # 日報 CSV には日付が無いので、日付の入ったデータと比べる（loaders/day_ref.py）。分かった日付も知らせる
            from stoppred.loaders.day_ref import quote_day, text
            day = quote_day(ctx, df, ref)
            role = {ctx.trade_date: "input", ctx.target_date: "result"}.get(day, "unknown")
            cr, pr = (match_rate(df, c, ref.df.rename(columns={"close": "base_px"}), "base_px",
                                 g["price_match_tolerance"])[0] for c in ("close", "prev_close"))
            if role == "unknown":
                why = f"{name} は {text(day)}で、相場日 {ctx.trade_date} の相場ではない（{ref.name} と比べた）"
                ctx.warnings.append(f"[{logical_name}] {why}。使わない")
                ctx.extra.setdefault("stale_quotes", []).append(why)
        elif master is not None:
            role, cr, pr = classify_quote(df, master, min_rate=g["date_match_min"],
                                          tol=g["price_match_tolerance"])
        else:
            role, cr, pr = _role_by_date(ctx, df), float("nan"), float("nan")
            if role == "input" and ("trade_date" not in df or df["trade_date"].isna().all()):
                role = _role_by_pts(ctx, df)
                if role == "input":
                    ctx.extra["quote_undated"] = True   # 相場日のものか、あとで夜間PTSと比べる（loaders/limit_calc.py）
        rates.append((name, role, cr, pr))
        groups[role].append(df)
        ctx.gate("date_gate:quote", "warn" if role == "unknown" else "ok",
                 f"{name}: 当日終値=基準 {cr:.1%} / 前日終値=基準 {pr:.1%} → {role}")


def load(ctx, logical: str) -> pd.DataFrame:
    spec = ctx.layout(logical)
    per_file = replace(spec, min_rows=0)          # 行数（L5）は結合後に見る
    g = ctx.cfg["gates"]
    groups: dict[str, list[pd.DataFrame]] = {"input": [], "result": [], "unknown": []}
    rates: list = []
    fallback = ctx.source(logical).fallback
    used_fallback = False
    _classify(ctx, _read_files(ctx, logical, logical, per_file), groups, rates)
    if not groups["input"] and fallback and ctx.inventory.get(fallback):
        # 予想側の jpxquote が無い日は jpx 日報で代用する（4本値・前日比・代金・業種がそろう）。
        # 日報も中身で照合し、予想側と判定されたものだけを使う。
        n_input = len(groups["input"])
        _classify(ctx, _read_files(ctx, logical, fallback, None), groups, rates, undated=True, logical_name=fallback)
        if len(groups["input"]) > n_input:
            used_fallback = True
            spec = ctx.layout(fallback)
            ctx.warnings.append(f"[{logical}] 予想側の jpxquote が無いので {fallback}（jpx 日報）で代用")
            ctx.gate(f"fallback:{logical}", "warn", f"{logical} の代わりに {fallback} を使う")

    if groups["unknown"]:
        ctx.warnings.append("jpxquote のうち別営業日と判定したファイルを使わない（E01）")
    if not groups["input"] and ctx.extra.get("labels_only"):
        _set_labels(ctx, groups)
        return _finish(pd.DataFrame(columns=COLS), ctx.trade_date)
    if not groups["input"]:
        broken = ctx.extra.get("quote_unreadable")
        if broken and not rates:                # 照合する表が1つも読めなかった。日付違いではなく壊れたファイルが原因
            raise UnreadableFileError(str(broken[0]) + (f"（ほか {len(broken) - 1} 本も開けない）" if len(broken) > 1 else ""),
                                      logical=logical, file=broken[0].file)
        if ctx.extra.get("stale_quotes"):
            raise DateGateError("・".join(ctx.extra["stale_quotes"]), logical=logical)
        best = max((cr for _, _, cr, _ in rates), default=0.0)
        date_gate(best, min_rate=g["date_match_min"],
                  what="jpxquote の当日終値と翌日マスター base_px")
        raise DateGateError("予想に使う日の jpxquote が見つからない")

    df = pd.concat(groups["input"], ignore_index=True)
    if ctx.extra.get("quote_alt") and not used_fallback:
        # 行数が足りずに止まっても、読めた分は代わりの4本値の一番上に使う（loaders/substitute.py build_quote）
        part = _finish(df.copy(), ctx.trade_date)
        part["sector33"] = part["sector33"].map(lambda v: canonical_sector(v) or v)
        ctx.extra["quote_partial"] = part
    if len(df) < spec.min_rows:
        raise LayoutError(f"[{logical}] 結合後の行数 {len(df)} が下限 {spec.min_rows} 未満"
                          "（分割ファイルの片方欠け？）", logical=logical)
    if ctx.history is not None:
        prev = ctx.history.prev(logical, before=ctx.target_date.isoformat())
        if prev and len(df) < prev["rows"] * spec.row_stop_ratio:
            raise LayoutError(f"[{logical}] 行数 {len(df)} が前営業日 {prev['rows']} の半分未満",
                              logical=logical)
    out = _finish(df, ctx.trade_date)
    ctx.extra.pop("quote_partial", None)
    if used_fallback:
        # 日報で代用した日は、市場区分・33業種を銘柄参照表で上書き（日報の業種ずれ・ETF の区別。core/reference.py）
        ref = load_reference(ctx.layout_dir.parent)
        out, n = apply_reference(out, ref)
        ctx.gate("reference:quote", "ok" if len(ref) else "warn",
                 f"銘柄参照表で市場区分・業種を補正 {n}/{len(out)} 銘柄" if len(ref) else "銘柄参照表なし")
    else:
        # jpxquote は自分の値を使う。業種の略し方（「倉庫運輸関連」など）だけ33業種の書き方にそろえる
        out["sector33"] = out["sector33"].map(lambda v: canonical_sector(v) or v)
    _set_labels(ctx, groups)
    return out


def _set_labels(ctx, groups) -> None:
    if not groups["result"]:
        return
    lab = pd.concat(groups["result"], ignore_index=True).drop_duplicates("code", keep="last")
    lab = lab.dropna(subset=["prev_close", "close"]).copy()
    lab["trade_date"] = pd.Timestamp(ctx.target_date)
    ctx.extra["labels_quote"] = lab[["code", "trade_date", "prev_close", "open", "high", "low",
                                     "close"]].reset_index(drop=True)
