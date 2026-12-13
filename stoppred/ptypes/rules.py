"""予想タイプごとの銘柄の選び方（決まった計算だけ。AI・機械学習は使わない）。

各関数は ctx（runner.Context）を受け取り、列 direction（up/down/flat）・code・score（大きいほど上位）・why（理由の短い文）、
任意で target_px（ストップ値段など）を持つ表を返す。データが無ければ NoData を投げる（runner が「データ不足」と記録して飛ばす）。
閾値の数字はユーザーの表に書いてあるもの（±3〜8%・10%・5倍・25日線 +30%/−20%・上位3業種・11営業日 など）を使い、
表に無い数字は config/predict_types.toml の how に書いた仮の値。本番の予想（stop_next_day v4）には一切触らない。
"""
from __future__ import annotations

import re
from typing import Any, Callable

import numpy as np
import pandas as pd


class NoData(Exception):
    """このタイプに要るデータが無い（飛ばす）。"""


def _num(s: Any) -> pd.Series:
    return pd.to_numeric(s, errors="coerce").astype(float)


def _out(df: pd.DataFrame, direction: str | pd.Series, score: pd.Series, why: str | pd.Series,
         target: pd.Series | None = None, extra: list[dict] | None = None) -> pd.DataFrame:
    """extra は1行ごとの型別の値（管理用の集計に使う。例 {"連続日数": 2}）。"""
    o = pd.DataFrame({"code": df["code"].astype(str).values})
    o["direction"] = direction.values if isinstance(direction, pd.Series) else direction
    o["score"] = np.asarray(score, dtype=float)
    o["why"] = why.values if isinstance(why, pd.Series) else why
    o["target_px"] = np.asarray(target, dtype=float) if target is not None else np.nan
    o["extra"] = extra if extra is not None and len(extra) == len(o) else None
    return o


def _txt(s: pd.Series, fmt: Callable[[Any], str]) -> pd.Series:
    """数の列 → 文の列（空の表でも文字の列にする）。"""
    return pd.Series([fmt(v) for v in s], index=s.index, dtype=object)


def _flag(mask: pd.Series, text: str) -> pd.Series:
    return pd.Series([text if bool(v) else "" for v in mask], index=mask.index, dtype=object)


def _empty() -> pd.DataFrame:
    return pd.DataFrame(columns=["code", "direction", "score", "why", "target_px"])


def _from_strategy(ctx, strategy: str) -> pd.DataFrame:
    """本番のパターンの predict.json（あればそのまま）か、同じ規則で作った予想。"""
    pj = ctx.out_day / strategy / "predict.json"
    pred = None
    if pj.exists():
        from stoppred.writers.json import read_prediction
        try:
            _meta, pred = read_prediction(pj)
            ctx.note(f"{strategy} の predict.json をそのまま記録")
        except (OSError, ValueError, KeyError):
            pred = None
    if pred is None:
        from stoppred.strategies.registry import load_strategy
        st = load_strategy(strategy, ctx.root)
        pred = st.score(st.select(ctx.f, st.cfg), st.cfg)
        ctx.note(f"{strategy} の predict.json が無いので同じ規則で作った")
    if pred is None or pred.empty:
        return _empty()
    pred = pred.copy()
    hr = _num(pred["hit_rate"]) if "hit_rate" in pred else pd.Series(0.0, index=pred.index)
    why = pred.get("conditions", pd.Series("", index=pred.index)).fillna("").astype(str)
    if "reference" in pred:
        why = why.where(~pred["reference"].fillna(False).astype(bool), "参考（条件外）")
    stop = _num(pred["stop"]) if "stop" in pred else None
    return _out(pred, pred["direction"].astype(str), hr.fillna(0), why, stop)


# ---------------------------------------------------------------------------
# 短期
# ---------------------------------------------------------------------------
def t1(ctx) -> pd.DataFrame:
    return _from_strategy(ctx, "stop_next_day")


def t16(ctx) -> pd.DataFrame:
    return _from_strategy(ctx, "hold_1week")


def t2(ctx) -> pd.DataFrame:
    u = ctx.uni
    parts = []
    for d, closed, alloc, tgt in (("up", "closed_stop_high", "allocation_high", "stop_high"),
                                  ("down", "closed_stop_low", "allocation_low", "stop_low")):
        x = u[u[closed].astype(bool) & u[alloc].astype(bool)]
        days = _num(x["limit_consecutive_days"]).fillna(1)
        parts.append(_out(x, d, days + _num(x["value"]).fillna(0).rank(pct=True),
                          days.map(lambda n: f"ストップ配分・連続{int(n)}日"), _num(x[tgt]),
                          [{"連続日数": int(n)} for n in days]))
    return pd.concat(parts, ignore_index=True)


def t3(ctx) -> pd.DataFrame:
    u = ctx.uni
    up = u[u["closed_stop_high"].astype(bool)]
    dn = u[u["touched_stop_high"].astype(bool) & ~u["closed_stop_high"].astype(bool)]
    return pd.concat([_out(up, "up", _num(up["value"]).rank(pct=True), "前日S高引け → 続伸"),
                      _out(dn, "down", _num(dn["value"]).rank(pct=True), "前日ザラ場でS高タッチのみ → 反落")],
                     ignore_index=True)


def t4(ctx) -> pd.DataFrame:
    u = ctx.uni
    if not (u["pts_session"] == "night").any():
        raise NoData("夜間PTSの約定が1銘柄も無い")
    x = u[(u["pts_session"] == "night") & (_num(u["pts_night_value"]) >= 10_000_000)].copy()
    move = _num(x["pts_price"]) / _num(x["close"]) - 1
    near_stop = (_num(x["r_up"]) >= 0.9) | (_num(x["r_down"]) >= 0.9)
    x = x[(move.abs() >= 0.03) & (move.abs() <= 0.08) & ~near_stop]
    move = move.loc[x.index]
    return _out(x, np.where(move > 0, "up", "down"), move.abs() * 100,
                move.map(lambda m: f"夜間PTS {m:+.1%}"), extra=[{"夜間PTSの動き": round(float(m), 4)} for m in move])


def _disclosure(ctx) -> pd.DataFrame:
    d = ctx.tables.get("disclosure")
    if d is None or d.empty:
        raise NoData("TDnet の開示が読めていない")
    d = d.copy()
    d["code"] = d["code"].astype(str)
    d["title"] = d["title"].fillna("").astype(str)
    d["disclosed_at"] = pd.to_datetime(d["disclosed_at"], errors="coerce")
    return d


def t5(ctx) -> pd.DataFrame:
    d = _disclosure(ctx)
    since = ctx.trade_date + pd.Timedelta(hours=15)
    d = d[d["disclosed_at"].isna() | (d["disclosed_at"] >= since)]
    up = d[d["title"].str.contains("上方修正")]
    dn = d[d["title"].str.contains("下方修正") & ~d["title"].str.contains("上方修正")]
    u = ctx.uni
    traded = u[_num(u["pts_night_value"]).fillna(0) > 0].set_index("code")
    parts = []
    for x, direction, label in ((up, "up", "上方修正"), (dn, "down", "下方修正")):
        codes = [c for c in dict.fromkeys(x["code"]) if c in traded.index]
        rows = traded.loc[codes].reset_index()
        parts.append(_out(rows, direction, _num(rows["pts_night_value"]).rank(pct=True),
                          f"引け後に{label}・夜間PTSで約定"))
    return pd.concat(parts, ignore_index=True)


def t6(ctx) -> pd.DataFrame:
    x = ctx.f[ctx.f["tob"].astype(bool)]
    return _out(x, "flat", _num(x["value"]).fillna(0).rank(pct=True), "TOB 発表済み（本番では除外）")


DILUTION = re.compile(r"第三者割当|新株予約権|MSワラント|行使価額修正|行使価額の修正")


def t7(ctx) -> pd.DataFrame:
    d = _disclosure(ctx)
    d = d[d["title"].str.contains(DILUTION) & ~d["title"].str.contains("行使状況|取得及び消却|消却")]
    u = ctx.uni
    u = u[u["market"].fillna("").str.contains("スタンダード|グロース")].set_index("code")
    codes = [c for c in dict.fromkeys(d["code"]) if c in u.index]
    rows = u.loc[codes].reset_index()
    first = d.drop_duplicates("code").set_index("code")["title"]
    return _out(rows, "down", -_num(rows["value"]).fillna(0).rank(pct=True) + 1,
                rows["code"].map(lambda c: "希薄化: " + str(first.get(c, ""))[:30]))


def _events(ctx, kind: str) -> pd.DataFrame:
    e = ctx.tables.get("jpx_events")
    if e is None or e.empty:
        raise NoData("JPX の出来事の一覧が読めていない")
    e = e[e["event"] == kind].copy()
    e["code"] = e["code"].astype(str)
    e["date"] = pd.to_datetime(e["date"], errors="coerce")
    return e


def t8(ctx) -> pd.DataFrame:
    e = _events(ctx, "distribution")
    u = ctx.f.set_index("code")
    pre = e[e["date"] > ctx.trade_date]
    post = e[e["date"].dt.normalize() == ctx.trade_date.normalize()]
    parts = []
    for x, direction, label in ((pre, "down", "分売の実施前（発表で下げ）"), (post, "up", "分売の実施日の翌日（戻り）")):
        codes = [c for c in dict.fromkeys(x["code"]) if c in u.index]
        rows = u.loc[codes].reset_index()
        parts.append(_out(rows, direction, _num(rows["value"]).fillna(0).rank(pct=True), label))
    return pd.concat(parts, ignore_index=True)


def t9(ctx) -> pd.DataFrame:
    e = _events(ctx, "buyback")
    e = e[e["date"].isna() | (e["date"] >= ctx.trade_date.normalize())]
    u = ctx.f.set_index("code")
    codes = [c for c in dict.fromkeys(e["code"]) if c in u.index]
    rows = u.loc[codes].reset_index()
    return _out(rows, "up", _num(rows["value"]).fillna(0).rank(pct=True), "自己株式立会外買付")


def t10(ctx) -> pd.DataFrame:
    u = ctx.uni
    x = u[u["short_sale_trigger"].astype(bool) & (u["day_ret"] <= -0.10)]
    return _out(x, "up", -x["day_ret"], x["day_ret"].map(lambda r: f"前日 {r:+.1%}・空売り規制に抵触"))


def t11(ctx) -> pd.DataFrame:
    u = ctx.uni
    ratio, chg = _num(u["short_long_ratio"]), _num(u["short_change"])
    if ratio.notna().sum() == 0:
        raise NoData("信用残（取組比率）が読めていない")
    up = u[(ratio >= 1.0) & (chg > 0) & (u["lending_restricted"].astype(bool) | (u["day_ret"] > 0))]
    dn = u[(ratio <= 0.1) & (u["day_ret"] < 0)]
    return pd.concat([
        _out(up, "up", _num(up["short_long_ratio"]), up["short_long_ratio"].map(lambda r: f"取組比率 {r:.2f}・売残増")),
        _out(dn, "down", -_num(dn["day_ret"]), dn["short_long_ratio"].map(lambda r: f"取組比率 {r:.2f}（買い残に偏り）"))],
        ignore_index=True)


def t12(ctx) -> pd.DataFrame:
    u = ctx.uni
    rank = _num(u["sector_rank_up"])
    if rank.notna().sum() == 0:
        raise NoData("業種別の前日比率が読めていない")
    x = u[(rank <= 3) & (_num(u["value"]) >= ctx.run["min_value_yen"])].copy()
    lag = _num(x["sector_change_pct"]) / 100 - x["day_ret"]
    x = x[lag > 0]
    lag = lag.loc[x.index]
    return _out(x, "up", lag * 100, x["sector33"].fillna("").astype(str) + "（上位3業種）で出遅れ")


def t13(ctx) -> pd.DataFrame:
    e = _events(ctx, "listing")
    e = e[e["date"].notna()]
    u = ctx.f.set_index("code")
    rows = []
    for c, d in e.drop_duplicates("code")[["code", "date"]].itertuples(index=False):
        if c not in u.index:
            continue
        n = ctx.business_days(d.date(), ctx.trade_date.date())
        if n is not None and 11 <= n <= 15:
            rows.append((c, n))
    if not rows:
        return _empty()
    x = u.loc[[c for c, _ in rows]].reset_index()
    bars = ctx.bars(25)
    since = {}
    for c, _n in rows:
        b = bars[bars["code"] == c].sort_values("date")
        since[c] = (float(b["close"].iloc[-1]) / float(b["close"].iloc[0]) - 1) if len(b) >= 2 else float(
            u.loc[c, "day_ret"] if pd.notna(u.loc[c, "day_ret"]) else 0)
    mom = x["code"].map(since).astype(float)
    nmap = dict(rows)
    return _out(x, np.where(mom >= 0, "up", "down"), mom.abs() * 100,
                x["code"].map(lambda c: f"上場から{nmap[c]}営業日・上場後 {since[c]:+.1%}"),
                extra=[{"上場からの営業日": nmap[c]} for c in x["code"]])


def _need_bars(ctx, days: int) -> pd.DataFrame:
    b = ctx.bars(days + 1)
    if b.empty or b["date"].nunique() < days:
        raise NoData(f"日足が {days} 日分そろっていない（{b['date'].nunique() if len(b) else 0}日分）")
    return b


def t14(ctx) -> pd.DataFrame:
    b = _need_bars(ctx, 21)
    td = ctx.trade_date.date().isoformat()
    b = b[b["date"] <= td]
    today = b[b["date"] == td].set_index("code")["value"]
    prev = b[b["date"] < td].groupby("code")["value"].apply(lambda s: s.tail(20).mean())
    ratio = (today / prev).dropna()
    u = ctx.uni.set_index("code")
    u = u[u.index.isin(ratio.index)]
    ratio = ratio.loc[u.index]
    pick = u[(ratio >= 5) & (u["day_ret"] > 0)].reset_index()
    r = pick["code"].map(ratio)
    return _out(pick, "up", r, r.map(lambda v: f"売買代金が20日平均の{v:.1f}倍"))


def t15(ctx) -> pd.DataFrame:
    b = _need_bars(ctx, 25)
    td = ctx.trade_date.date().isoformat()
    b = b[b["date"] <= td].sort_values("date")
    g = b.groupby("code")["close"]
    ma = g.apply(lambda s: s.tail(25).mean() if len(s) >= 25 else np.nan)
    last = g.last()
    dev = (last / ma - 1).dropna()
    u = ctx.uni.set_index("code")
    u = u[u.index.isin(dev.index) & (_num(u["value"]) >= ctx.run["min_value_yen"])]
    dev = dev.loc[u.index]
    up = u[dev <= -0.20].reset_index()
    dn = u[dev >= 0.30].reset_index()
    return pd.concat([
        _out(up, "up", -up["code"].map(dev), up["code"].map(lambda c: f"25日線から {dev[c]:+.0%}")),
        _out(dn, "down", dn["code"].map(dev), dn["code"].map(lambda c: f"25日線から {dev[c]:+.0%}"))],
        ignore_index=True)


# ---------------------------------------------------------------------------
# 長期（群れを選ぶ）
# ---------------------------------------------------------------------------
def _long(ctx) -> pd.DataFrame:
    m = ctx.metrics()
    if m is None or m.empty:
        raise NoData("JPX株価 JSON（日足・投資指標）が無い")
    return m


def _pct(s: pd.Series, ascending: bool = True) -> pd.Series:
    return _num(s).rank(pct=True, ascending=ascending).fillna(0)


def L1(ctx) -> pd.DataFrame:
    m = _long(ctx)
    x = m[m["market"].fillna("").str.contains("プライム") & (_num(m["pbr"]) < 1) & (_num(m["per"]) > 0)].copy()
    ret = (x["n_dividend"] + x["n_buyback"]) > 0
    score = _pct(x["pbr"], ascending=False) + _pct(x["dividend_yield"]) + ret.astype(float)
    why = _txt(x["pbr"], lambda v: f"PBR {v:.2f}") + _flag(ret, "・還元の開示あり")
    return _out(x, "up", score, why)


def L2(ctx) -> pd.DataFrame:
    m = _long(ctx)
    x = m[(_num(m["ret_1m"]).abs() <= 0.05) & (_num(m["avg_value_60"]) >= 100_000_000)
          & (_num(m["hist_days"]) >= 200)].copy()
    x = x[_num(x["ret_12_1"]) > 0]
    return _out(x, "up", _num(x["ret_12_1"]),
                _txt(x["ret_12_1"], lambda r: f"12か月〜1か月前 {r:+.0%}") + _txt(x["ret_1m"], lambda r: f"・直近1か月 {r:+.0%}"))


def L3(ctx) -> pd.DataFrame:
    m = _long(ctx)
    x = m[(_num(m["market_cap"]) >= 100_000_000_000) & _num(m["vol_60"]).notna() & (_num(m["hist_days"]) >= 60)]
    return _out(x, "up", -_num(x["vol_60"]), x["vol_60"].map(lambda v: f"値動き 年率{v:.0%}"))


def L5(ctx) -> pd.DataFrame:
    m = _long(ctx)
    if not ctx.has_tdnet_log():
        raise NoData("TDnet の台帳（data/history/long_term/tdnet.csv）がまだ無い")
    x = m[m["market"].fillna("").str.contains("プライム") & ((m["n_dividend"] + m["n_buyback"]) > 0)]
    return _out(x, "up", x["n_dividend"] + x["n_buyback"] + _pct(x["dividend_yield"]),
                pd.Series([f"増配{int(a)}回・自社株買い{int(b)}回" for a, b in zip(x["n_dividend"], x["n_buyback"])],
                          index=x.index, dtype=object))


def L6(ctx) -> pd.DataFrame:
    m = _long(ctx)
    if not ctx.has_tdnet_log():
        raise NoData("TDnet の台帳（data/history/long_term/tdnet.csv）がまだ無い")
    x = m[m["market"].fillna("").str.contains("スタンダード|グロース") & (m["n_upward"] >= 2)]
    return _out(x, "up", x["n_upward"] + _num(x["avg_value_60"]).rank(pct=True).fillna(0),
                x["n_upward"].map(lambda n: f"1年で上方修正{int(n)}回"))


def L8(ctx) -> pd.DataFrame:
    m = _long(ctx)
    x = m[m["market"].fillna("").str.contains("スタンダード") & (_num(m["market_cap"]) >= 10_000_000_000)].copy()
    applied = set()
    d = ctx.tables.get("disclosure")
    if d is not None and len(d):
        t = d["title"].fillna("").astype(str)
        applied = set(d.loc[t.str.contains("プライム市場") & t.str.contains("区分|変更|申請"), "code"].astype(str))
    flag = x["code"].isin(applied)
    return _out(x, "up", _pct(x["market_cap"]) + flag.astype(float) * 2,
                _txt(x["market_cap"], lambda v: f"時価総額 {v / 1e8:,.0f}億円") + _flag(flag, "・プライムへの区分変更の開示"))


def L10(ctx) -> pd.DataFrame:
    h = ctx.margin_history(120)
    if h is None or h.empty or h["_date"].nunique() < 120:
        raise NoData("信用残が半年（120営業日）分たまっていない")
    r = h.groupby("code")["short_long_ratio"].agg(["min", "max", "count"])
    r = r[r["count"] >= 100]
    heavy = r[r["max"] <= 0.2].index          # ずっと買い長（売残÷買残が小さい）
    light = r[r["min"] >= 1.0].index          # ずっと売り長
    u = ctx.uni.set_index("code")
    a = u[u.index.isin(heavy)].reset_index()
    b = u[u.index.isin(light)].reset_index()
    return pd.concat([_out(a, "down", _num(a["value"]).rank(pct=True), "半年ずっと買い長（上値が重い）"),
                      _out(b, "up", _num(b["value"]).rank(pct=True), "半年ずっと売り長（軽い）")], ignore_index=True)


def L11(ctx) -> pd.DataFrame:
    m = _long(ctx)
    parts = []
    e = ctx.tables.get("jpx_events")
    if e is not None and len(e):
        ex = e[e["event"] == "ex_rights"].copy()
        ex["date"] = pd.to_datetime(ex["date"], errors="coerce")
        soon = ex[(ex["date"] > ctx.trade_date) & (ex["date"] <= ctx.trade_date + pd.Timedelta(days=31))]
        x = m[m["code"].isin(set(soon["code"].astype(str))) & (_num(m["dividend_yield"]) >= 0.03)]
        parts.append(_out(x, "up", _num(x["dividend_yield"]) * 100,
                          x["dividend_yield"].map(lambda v: f"権利落ちが1か月以内・配当利回り {v:.1%}")))
    if ctx.t.month in (12, 1):
        from stoppred.ptypes import bars as B
        year = ctx.trade_date.year if ctx.t.month == 12 else ctx.trade_date.year - 1
        td = ctx.trade_date.date().isoformat()
        first = B.first_full_date(ctx.con, f"{year}-01-01", td)
        if first and first < td:                    # 年初と相場日の2日の終値だけ読む（1年分は読まない）
            ytd = (B.closes_on(ctx.con, td) / B.closes_on(ctx.con, first) - 1).dropna()
            small = m[(_num(m["market_cap"]) < 30_000_000_000) & m["code"].isin(ytd[ytd <= -0.30].index)]
            parts.append(_out(small, "up", -small["code"].map(ytd),
                              small["code"].map(lambda c: f"{year}年 {ytd[c]:+.0%}（節税売りのあとの戻り）")))
    return pd.concat(parts, ignore_index=True) if parts else _empty()


RULES: dict[str, Callable] = {
    "1": t1, "2": t2, "3": t3, "4": t4, "5": t5, "6": t6, "7": t7, "8": t8, "9": t9, "10": t10,
    "11": t11, "12": t12, "13": t13, "14": t14, "15": t15, "16": t16,
    "L1": L1, "L2": L2, "L3": L3, "L5": L5, "L6": L6, "L8": L8, "L10": L10, "L11": L11,
}
# L4・L7・L9 はデータが届くまで作らない（needs が満たされないので runner が「データ不足」で飛ばす）
