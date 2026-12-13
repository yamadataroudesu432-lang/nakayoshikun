"""管理側が見る、予想タイプの全項目のデータ（集計と明細）。

  detail(root)   1行 = 1つの予想（タイプ・日・方向・銘柄）。答え合わせの値・持っている間の動き・窓・ストップ・
                 型別の値・途中経過まで全部の列
  summary(root)  1行 = タイプ×方向（「全体」も）。全タイプ共通の項目 ＋ 型ごとの項目（config/predict_types.toml の report）

人に見せる側（提供スペースの画像）は今の仕様のままで、ここは管理用（メイン画面「表示 → 予想タイプの一覧…」の
「集計」「明細」タブ、export の「予想タイプの集計」「予想タイプの明細」、python -m stoppred types stats）。
重さ: SQLite を2〜3回 SELECT して pandas で数えるだけ（ファイルは読まない）。開いたとき・押したときだけ動く。
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from stoppred import ptypes as P

MIN_VERIFIED = 30            # 答え合わせがこれ未満のタイプは「検証中」
RECENT = 20                  # 直近20回（予想した日の数）
SQUEEZE = 0.10               # 踏み上げ: 持っている間に予想の向きへ 10% 以上動いた
REPORT_TEXT = {"stop": "ストップ系", "gap": "窓・初動系", "supply": "需給・戻り系", "event": "TOB・IPO",
               "hold": "保有系", "long": "長期"}
DIR_TEXT = {"up": "上昇", "down": "下落", "flat": "横ばい", "all": "全体"}

DETAIL_HEADERS = {
    "date": "予想日", "type_id": "タイプ", "title": "予想タイプ", "group_text": "区分", "report_text": "型",
    "direction_text": "方向", "rank": "順位", "code": "コード", "name": "銘柄名", "score": "点数",
    "band": "信頼度帯", "confidence_pct": "予想信頼度（%）", "entry_date": "基準日", "entry_px": "基準値段",
    "target_px": "目標値段（ストップ）", "settle_date": "決済日", "state": "状態", "exit_px": "決済日の終値",
    "ret": "騰落率", "gain": "予想の向きの損益率", "pnl_100": "100株損益（円）", "excess": "市場の中央値との差",
    "mark": "的中", "mfe": "持っている間の一番有利な動き", "mae": "持っている間の一番不利な動き",
    "peak_days": "天井・底までの日数", "gap": "寄付きの窓（予想の向き）", "gap_filled": "窓埋め",
    "touch": "ストップに触れた", "close_reach": "引けでストップ", "no_trade": "寄らず（張り付き）",
    "allocation": "配分", "interim_gain": "途中経過（予想の向き）", "interim_date": "途中経過の日",
    "why": "理由", "also": "同じ日に選んだ別のタイプ", "extra": "型別の値",
}

SUMMARY_HEADERS = {
    "type_id": "タイプ", "title": "予想タイプ", "group_text": "区分", "report_text": "型", "direction_text": "方向",
    "picks": "予想した数", "judged": "答え合わせ済み", "pending": "結果待ち", "no_result": "結果なし（値が無い）",
    "hits": "的中", "hit_rate": "的中率（全期間）", "hit_rate_recent": f"的中率（直近{RECENT}回）",
    "band_rates": "信頼度帯別の的中率", "avg_gain": "平均騰落率（予想の向き）", "avg_win": "勝ちの平均",
    "avg_loss": "負けの平均", "worst": "最大の負け", "pnl_100": "累計損益（100株・円）",
    "avg_excess": "市場の中央値との差（平均）", "verdict": "判定", "skipped_days": "データ不足で飛ばした日数",
    "error_days": "エラーの日数", "overlap_rate": "他タイプと重なった割合", "overlap_with": "よく重なるタイプ",
    # ストップ系
    "reach_close": "到達率（引け）", "reach_touch": "到達率（タッチ）", "alloc_rate": "配分率",
    "avg_streak": "平均の連続日数", "no_trade_rate": "寄らず率",
    # 窓・初動系
    "avg_gap": "平均の窓（予想の向き）", "gap_fill_rate": "窓埋め率", "avg_peak_days": "天井・底までの平均日数",
    # 需給・戻り系
    "squeeze_rate": "踏み上げ率（10%以上）", "rebound_rate": "戻り率",
    # TOB・IPO
    "tob_gap": "TOB価格との差", "by_listing_days": "上場日数別の的中率",
    # 保有系
    "avg_mfe": "保有中の最大上昇（平均）", "avg_mae": "保有中の最大下落（平均）",
    # 長期
    "win_share": "勝ち銘柄の割合", "max_drawdown": "最大下落", "turnover": "入れ替え数（平均）",
    "monthly": "月次の途中経過", "first_date": "最初の日", "last_date": "最後の日",
}
# 型ごとに埋める項目（ほかの型では空にする）
REPORT_COLUMNS = {
    "stop": ("reach_close", "reach_touch", "alloc_rate", "avg_streak", "no_trade_rate"),
    "gap": ("avg_gap", "gap_fill_rate", "avg_peak_days"),
    "supply": ("squeeze_rate", "rebound_rate", "avg_peak_days"),
    "event": ("tob_gap", "by_listing_days", "avg_peak_days"),
    "hold": ("avg_mfe", "avg_mae", "avg_peak_days"),
    "long": ("win_share", "max_drawdown", "turnover", "monthly", "avg_mfe", "avg_mae"),
}


def _db(root: Path) -> Path | None:
    from stoppred.core.store import db_path
    p = db_path(root)
    return p if p.exists() else None


def _read(root: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    p = _db(root)
    if p is None:
        return pd.DataFrame(), pd.DataFrame()
    with closing(sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True, timeout=10)) as con:
        try:
            d = pd.read_sql_query(
                "SELECT p.*, r.exit_date, r.exit_px, r.open_px, r.ret, r.gain, r.excess, r.hit, r.mfe, r.mae, "
                "r.peak_days, r.gap, r.gap_filled, r.touch, r.close_reach, r.no_trade, r.allocation, r.mark, "
                "r.judged_at FROM ptype_picks p LEFT JOIN ptype_results r ON r.date=p.date AND r.type_id=p.type_id "
                "AND r.direction=p.direction AND r.code=p.code", con)
            runs = pd.read_sql_query("SELECT * FROM ptype_runs", con)
        except (pd.errors.DatabaseError, sqlite3.Error):
            return pd.DataFrame(), pd.DataFrame()
        if len(d):        # 結果待ちの途中経過（いちばん新しい日足）
            pend = d.loc[d["judged_at"].isna(), ["code"]].drop_duplicates()
            if len(pend):
                q = ("SELECT b.code, b.date AS interim_date, b.close AS interim_close FROM bars b JOIN "
                     "(SELECT code, MAX(date) AS md FROM bars GROUP BY code) m ON b.code=m.code AND b.date=m.md")
                try:
                    last = pd.read_sql_query(q, con)
                    d = d.merge(last, on="code", how="left")
                except (pd.errors.DatabaseError, sqlite3.Error):
                    pass
    return d, runs


def detail(root: str | Path) -> pd.DataFrame:
    root = Path(root)
    d, _runs = _read(root)
    if d.empty:
        return pd.DataFrame(columns=list(DETAIL_HEADERS) + ["direction", "hit", "judged_at", "report"])
    cat = P.load_catalog(root)
    info = {x.id: x for x in cat["types"]}
    d["title"] = d["type_id"].map(lambda t: info[t].title if t in info else "")
    d["group_text"] = d["type_id"].map(lambda t: P.GROUP_TEXT.get(info[t].group, "") if t in info else "")
    d["report"] = d["type_id"].map(lambda t: str(info[t].raw.get("report", "")) if t in info else "")
    d["report_text"] = d["report"].map(REPORT_TEXT).fillna("")
    d["direction_text"] = d["direction"].map(DIR_TEXT).fillna(d["direction"])
    d["state"] = np.where(d["judged_at"].isna(), "結果待ち", np.where(d["mark"] == "－", "結果なし", "答え合わせ済み"))
    sign = np.where(d["direction"] == "down", -1.0, 1.0)
    d["pnl_100"] = d["gain"] * d["entry_px"] * 100
    d["confidence_pct"] = np.where(d["type_id"] == "1", (d["score"] * 100).round(1), np.nan)
    d["band"] = _bands(d)
    if "interim_close" in d:
        later = d["interim_date"].fillna("") > d["entry_date"].fillna("")
        ig = sign * (d["interim_close"] / d["entry_px"] - 1)
        d["interim_gain"] = np.where(d["judged_at"].isna() & later & (d["direction"] != "flat"), ig, np.nan)
        d["interim_date"] = np.where(d["judged_at"].isna() & later, d["interim_date"], None)
    else:
        d["interim_gain"], d["interim_date"] = np.nan, None
    d["extra"] = d["extra"].fillna("")
    order = {x.id: i for i, x in enumerate(cat["types"])}
    d["_o"] = d["type_id"].map(order).fillna(999)
    d = d.sort_values(["date", "_o", "direction", "rank"], ascending=[False, True, False, True])
    return d.drop(columns="_o").reset_index(drop=True)


def _bands(d: pd.DataFrame) -> pd.Series:
    """信頼度帯: タイプ1は予想信頼度（到達率見積り）で 高≥50% / 中≥20% / 低。ほかはタイプの中の点数の3分位。"""
    out = pd.Series("", index=d.index, dtype=object)
    for tid, g in d.groupby("type_id"):
        s = pd.to_numeric(g["score"], errors="coerce")
        if tid == "1":
            out.loc[g.index] = np.where(s >= 0.5, "高", np.where(s >= 0.2, "中", "低"))
        elif s.notna().sum() >= 3:
            r = s.rank(pct=True)
            out.loc[g.index] = np.where(r > 2 / 3, "高", np.where(r > 1 / 3, "中", "低"))
        else:
            out.loc[g.index] = "中"
    return out


def _rate(s: pd.Series) -> float | None:
    s = s.dropna()
    return float(s.mean()) if len(s) else None


def _pct_text(v: float | None, n: int) -> str:
    return "—" if v is None else f"{v:.0%}（{n}件）"


def _summ(g: pd.DataFrame, runs_t: pd.DataFrame, report: str, all_rows: pd.DataFrame) -> dict[str, Any]:
    done = g[g["state"] == "答え合わせ済み"]
    hit = pd.to_numeric(done["hit"], errors="coerce")
    gain = pd.to_numeric(done["gain"], errors="coerce")
    row: dict[str, Any] = {
        "picks": len(g), "judged": len(done), "pending": int((g["state"] == "結果待ち").sum()),
        "no_result": int((g["state"] == "結果なし").sum()), "hits": int(hit.sum()) if len(hit) else 0,
        "hit_rate": _rate(hit),
        "avg_gain": _rate(gain), "avg_win": _rate(gain[gain > 0]), "avg_loss": _rate(gain[gain <= 0]),
        "worst": float(gain.min()) if gain.notna().any() else None,
        "pnl_100": float(pd.to_numeric(done["pnl_100"], errors="coerce").sum()) if len(done) else 0.0,
        "avg_excess": _rate(pd.to_numeric(done["excess"], errors="coerce")),
        "verdict": "検証中" if len(done) < MIN_VERIFIED else "検証済み",
        "skipped_days": int((runs_t["status"] == "no_data").sum()) if len(runs_t) else 0,
        "error_days": int((runs_t["status"] == "error").sum()) if len(runs_t) else 0,
        "first_date": g["date"].min() if len(g) else None, "last_date": g["date"].max() if len(g) else None,
    }
    days = sorted(done["date"].unique())[-RECENT:]
    row["hit_rate_recent"] = _rate(pd.to_numeric(done.loc[done["date"].isin(days), "hit"], errors="coerce"))
    parts = []
    for b in ("高", "中", "低"):
        x = pd.to_numeric(done.loc[done["band"] == b, "hit"], errors="coerce").dropna()
        parts.append(f"{b} {_pct_text(_rate(x), len(x))}")
    row["band_rates"] = "／".join(parts)
    also = g["also"].fillna("")
    row["overlap_rate"] = float((also != "").mean()) if len(g) else None
    cnt: dict[str, int] = {}
    for a in also:
        for t in [x for x in str(a).split("・") if x]:
            cnt[t] = cnt.get(t, 0) + 1
    row["overlap_with"] = "・".join(f"{k}（{v}）" for k, v in sorted(cnt.items(), key=lambda kv: -kv[1])[:3])

    num = lambda c: pd.to_numeric(done[c], errors="coerce")   # noqa: E731
    if report == "stop":
        row["reach_close"] = _rate(num("close_reach"))
        row["reach_touch"] = _rate(num("touch"))
        row["alloc_rate"] = _rate(num("allocation"))
        row["no_trade_rate"] = _rate(num("no_trade"))
        streak = [json.loads(e).get("連続日数") for e in g["extra"] if e]
        streak = [s for s in streak if s is not None]
        row["avg_streak"] = float(np.mean(streak)) if streak else None
    if report in ("gap", "supply", "event", "hold"):
        row["avg_peak_days"] = _rate(num("peak_days"))
    if report == "gap":
        row["avg_gap"] = _rate(num("gap"))
        row["gap_fill_rate"] = _rate(num("gap_filled"))
    if report == "supply":
        mfe = num("mfe")
        row["squeeze_rate"] = _rate((mfe >= SQUEEZE).astype(float).where(mfe.notna()))
        row["rebound_rate"] = _rate((gain > 0).astype(float).where(gain.notna()))
    if report == "event":
        row["tob_gap"] = "データ不足（TOB の買付価格を読んでいない）" if (g["type_id"] == "6").any() else ""
        lst = []
        for e, h in zip(g["extra"], g["hit"]):
            n = json.loads(e).get("上場からの営業日") if e else None
            if n is not None:
                lst.append((n, h))
        if lst:
            by: dict[int, list] = {}
            for n, h in lst:
                by.setdefault(int(n), []).append(h)
            row["by_listing_days"] = "／".join(
                f"{n}日目 {_pct_text(_rate(pd.Series(v, dtype=float)), int(pd.Series(v).notna().sum()))}"
                for n, v in sorted(by.items()))
    if report in ("hold", "long"):
        row["avg_mfe"] = _rate(num("mfe"))
        row["avg_mae"] = _rate(num("mae"))
    if report == "long":
        row["win_share"] = _rate((gain > 0).astype(float).where(gain.notna()))
        row["max_drawdown"] = float(num("mae").min()) if num("mae").notna().any() else None
        sets = [set(x["code"]) for _, x in g.groupby("date")]
        row["turnover"] = float(np.mean([len(b - a) for a, b in zip(sets, sets[1:])])) if len(sets) > 1 else None
        pend = g[g["state"] == "結果待ち"]
        if "interim_gain" in pend and pend["interim_gain"].notna().any():
            m = pend.assign(month=pend["date"].str[:7]).groupby("month")["interim_gain"].agg(["mean", "count"])
            row["monthly"] = "／".join(f"{k} 予想分 {v['mean']:+.1%}（{int(v['count'])}件）" for k, v in m.iterrows())
    return row


def summary(root: str | Path) -> pd.DataFrame:
    root = Path(root)
    d = detail(root)
    _d, runs = _read(root)
    cat = P.load_catalog(root)
    rows = []
    for item in cat["types"]:
        g = d[d["type_id"] == item.id]
        rt = runs[runs["type_id"] == item.id] if len(runs) else runs
        report = str(item.raw.get("report", ""))
        dirs = ["all"] + [x for x in ("up", "down", "flat") if (g["direction"] == x).any()]
        if len(dirs) == 2:
            dirs = dirs[1:]                        # 片方向だけのタイプは「全体」を出さない
        for dr in dirs:
            gg = g if dr == "all" else g[g["direction"] == dr]
            r = _summ(gg, rt, report, d)
            keep = set(REPORT_COLUMNS.get(report, ()))
            for k in {c for cols in REPORT_COLUMNS.values() for c in cols} - keep:
                r.pop(k, None)
            r.update(type_id=item.id, title=item.title, group_text=P.GROUP_TEXT.get(item.group, ""),
                     report_text=REPORT_TEXT.get(report, ""), direction_text=DIR_TEXT[dr], direction=dr)
            rows.append(r)
    out = pd.DataFrame(rows)
    for c in SUMMARY_HEADERS:
        if c not in out:
            out[c] = None
    return out


def to_japanese(df: pd.DataFrame, headers: dict[str, str]) -> pd.DataFrame:
    cols = [c for c in headers if c in df.columns]
    return df[cols].rename(columns=headers)
