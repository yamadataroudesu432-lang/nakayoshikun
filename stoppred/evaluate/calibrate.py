"""較正（B）。設計書 2.1・8章 工程7・10.3。

data/history/<パターン>/records.csv（judge が貯めた予想と結果）から、条件の組み合わせ別・r帯別の
到達率（◎＋☆）を数え直し、strategies/<パターン>.toml の [hit_rate] の更新案を
out/calibrate_<パターン>_<最終日>.toml（設計書 10.3） に書く。比較表（更新前・更新後・件数）も CSV で出す。
**設定ファイルは自動では書き換えない。** 人が比較表を見て、採るものだけを toml に写す。

件数が min_n（既定は [hit_rate] combo_min_n）未満の行は「据え置き」とし、案の値も今の値のままにする。
補助スコア（新A・C・D・E）の加点幅は、予想時の特徴量を履歴に貯める仕組みができてから対象にする。
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from stoppred.core.io_utils import write_csv
from stoppred.evaluate.judge import history_path
from stoppred.strategies.registry import ROOT, load_config

VALID = ("◎", "☆", "〇", "×")


@dataclass
class CalibrateResult:
    combo: pd.DataFrame
    r_band: pd.DataFrame
    extra: pd.DataFrame
    lines: list[str] = field(default_factory=list)
    written: list[Path] = field(default_factory=list)


def _band_label(r: float, mins: list[float]) -> str:
    for m in mins:
        if r >= m:
            return f"{m:.2f}"
    return "below"


def _table(g: pd.core.groupby.DataFrameGroupBy) -> pd.DataFrame:
    return pd.DataFrame({"n": g.size(), "reach": g["reached"].sum(),
                         "rate_new": g["reached"].mean()})


def _compare(new: pd.DataFrame, old: dict[str, float], min_n: int) -> pd.DataFrame:
    keys = list(dict.fromkeys(list(old) + list(new.index)))
    rows = []
    for k in keys:
        n = int(new.loc[k, "n"]) if k in new.index else 0
        reach = int(new.loc[k, "reach"]) if k in new.index else 0
        r_new = float(new.loc[k, "rate_new"]) if k in new.index else None
        r_old = old.get(k)
        adopt = n >= min_n and r_new is not None
        rows.append({"key": k, "n": n, "reach": reach, "rate_old": r_old, "rate_new": r_new,
                     "diff": (r_new - r_old) if (r_new is not None and r_old is not None) else None,
                     "proposal": round(r_new, 3) if adopt else r_old,
                     "status": "更新案" if adopt else f"据え置き（n<{min_n}）"})
    return pd.DataFrame(rows)


def load_history(strategy: str, root: Path, start: str | None, end: str | None,
                 history_dir: str | Path | None = None) -> pd.DataFrame:
    p = history_path(strategy, root, history_dir)
    if not p.exists():
        return pd.DataFrame(columns=["date", "direction", "code", "conditions", "r", "mark",
                                     "reached", "reference", "pts_session"])
    h = pd.read_csv(p, dtype={"code": str, "date": str, "conditions": str}, encoding="utf-8-sig")
    h["conditions"] = h["conditions"].fillna("")
    if start:
        h = h.loc[h["date"] >= start]
    if end:
        h = h.loc[h["date"] <= end]
    h = h.loc[h["mark"].isin(VALID)].copy()
    h["reached"] = h["mark"].isin(["◎", "☆"])
    h["reference"] = h["reference"].astype(str).str.lower().isin(["true", "1"])
    return h


def read_records_csv(path: str | Path) -> pd.DataFrame:
    """予想記録 CSV を読む。2本の CSV が1本につながったファイルにも耐える。

    実例（2026-12-08 の添付）: 予想記録.csv（18列）の最終行の末尾に、改行なしで
    提供スペース_20261207.csv（BOM＋8列の見出し＋20行）がくっついていた。そのまま読むと
    681行目が25列になり ParserError で止まる。途中の BOM と、見出しと同じ行（日付,方向,…）を
    区切りとして分け、「予想ストップ値段」列を持つ表（＝予想記録）だけを縦に足して返す。
    """
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "cp932"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError(f"予想記録 CSV の文字コードが分からない: {path}")
    text = text.lstrip("\ufeff").replace("\r\n", "\n")
    parts = [t for t in text.split("\ufeff") if t.strip()]
    tables: list[pd.DataFrame] = []
    for part in parts:
        rows = list(csv.reader(io.StringIO(part)))
        rows = [r for r in rows if any(c.strip() for c in r)]
        if not rows:
            continue
        head = rows[0]
        body = [r for r in rows[1:] if r != head]          # 同じ見出しが途中にもう一度ある
        body = [(r + [""] * len(head))[:len(head)] for r in body]
        tables.append(pd.DataFrame(body, columns=head, dtype=str))
    recs = [t for t in tables if "予想ストップ値段" in t.columns]
    if not recs:
        raise ValueError(f"予想記録の表（予想ストップ値段 列）が見つからない: {path}")
    df = pd.concat(recs, ignore_index=True)
    return df.replace({"": None})


def history_from_records(path: str | Path, suffix: str = "・配分") -> pd.DataFrame:
    """過去の運用の「予想記録」CSV（tests/fixtures/records/予想記録.csv の形）を履歴の形に直す。

    r = (PTS − 前日終値) ÷ |予想ストップ値段 − 前日終値|（予想方向が正。PTS 未取得・約定なしは 0）。
    記号は 結果 列（S高引け／一時S高…）と 的中 列（〇×）から ◎☆〇× に戻す。手動追加の行は除く。
    """
    df = read_records_csv(path)
    up = df["方向"].isin(["ストップ高", "上昇"])
    base = pd.to_numeric(df["前日終値"], errors="coerce")
    stop = pd.to_numeric(df["予想ストップ値段"], errors="coerce")
    pts = pd.to_numeric(df["PTS"], errors="coerce")
    sign = up.map({True: 1.0, False: -1.0})
    r = ((pts - base) / (stop - base).abs() * sign)
    r = r.where(~df["PTS区分"].isin(["未取得", "約定なし"]), 0.0).fillna(0.0)
    fn = df["使用した関数名"].fillna("")
    cond = fn.str.extract(r"pick_(?:up|down) ([①②③④]+(?:" + suffix + r")?)")[0].fillna("")
    ref = fn.str.contains("参考")
    word = up.map({True: "S高", False: "S安"})
    res = df["結果"].fillna("")
    closed = [w + "引け" in x for w, x in zip(word, res)]
    touched = [("一時" + w) in x for w, x in zip(word, res)]
    mark = ["◎" if c else "☆" if t else ("〇" if h == "〇" else "×")
            for c, t, h in zip(closed, touched, df["的中"])]
    out = pd.DataFrame({
        "date": df["日付"], "direction": up.map({True: "up", False: "down"}), "code": df["コード"],
        "conditions": cond.where(~ref, ""), "r": r, "mark": mark, "reference": ref,
        "pts_session": df["PTS区分"].map({"夜間": "night", "日中": "day"}).fillna("none"),
    })
    out = out.loc[(out["conditions"] != "") | out["reference"]].copy()
    out["reached"] = out["mark"].isin(["◎", "☆"])
    return out.reset_index(drop=True)


def history_from_backtest(path: str | Path) -> pd.DataFrame:
    """backtest の rows.csv（backtest_<パターン>_<期間>_rows.csv）を履歴の形に直す。

    値幅表で代用した日（price_table_substitute=True）と、結果の無い行（－）は除く。
    """
    df = pd.read_csv(path, dtype={"code": str, "date": str, "conditions": str}, encoding="utf-8-sig")
    df["conditions"] = df["conditions"].fillna("")
    if "price_table_substitute" in df:
        sub = df["price_table_substitute"].astype(str).str.lower().isin(["true", "1"])
        df = df.loc[~sub]
    df = df.loc[df["mark"].isin(VALID)].copy()
    df["reached"] = df["mark"].isin(["◎", "☆"])
    df["reference"] = df["reference"].astype(str).str.lower().isin(["true", "1"])
    if "pts_session" not in df:
        df["pts_session"] = "none"
    return df[["date", "direction", "code", "conditions", "r", "mark", "reached", "reference",
               "pts_session"]].reset_index(drop=True)


def run_calibrate(strategy: str = "stop_next_day", *, root: str | Path = ROOT,
                  start: str | None = None, end: str | None = None, min_n: int | None = None,
                  out_root: str | Path | None = None, history_dir: str | Path | None = None,
                  write: bool = True, records: str | Path | None = None,
                  backtest_rows: str | Path | None = None) -> CalibrateResult:
    root = Path(root)
    cfg = load_config(strategy, root)
    h_cfg = cfg.params["hit_rate"]
    suffix = cfg.params["conditions"].get("allocation_suffix", "・配分")
    min_n = int(min_n if min_n is not None else h_cfg["combo_min_n"])
    mins = [float(b["min"]) for b in h_cfg["r_bands"]]

    if records or backtest_rows:                  # 過去の予想記録・バックテストの結果から
        parts = []
        if records:
            parts.append(history_from_records(records, suffix))
        if backtest_rows:
            parts.append(history_from_backtest(backtest_rows))
        h = pd.concat(parts, ignore_index=True)
        if start:
            h = h.loc[h["date"] >= start]
        if end:
            h = h.loc[h["date"] <= end]
    else:
        h = load_history(strategy, root, start, end, history_dir)
    cond = h.loc[~h["reference"]].copy()
    cond["combo"] = cond["conditions"].str.replace(suffix, "", regex=False)
    cond["band"] = cond["r"].astype(float).map(lambda r: _band_label(r, mins))

    combo = _compare(_table(cond.groupby("combo")),
                     {k: float(v["rate"]) for k, v in h_cfg["combo"].items()}, min_n)
    old_band = {f"{float(b['min']):.2f}": float(b["rate"]) for b in h_cfg["r_bands"]}
    old_band["below"] = float(h_cfg.get("below", {}).get("rate", 0.0))
    band = _compare(_table(cond.groupby("band")), old_band, min_n)

    # 参考行の到達率・日中PTSだけの行の到達率（day_pts_factor の目安）
    ref = h.loc[h["reference"]]
    night = cond.loc[cond["pts_session"] == "night", "reached"]
    day = cond.loc[cond["pts_session"] == "day", "reached"]
    extra = pd.DataFrame([
        {"key": "reference_rate", "n": len(ref), "rate_old": h_cfg["reference_rate"],
         "rate_new": float(ref["reached"].mean()) if len(ref) else None},
        {"key": "night_pts_rows", "n": len(night), "rate_old": None,
         "rate_new": float(night.mean()) if len(night) else None},
        {"key": "day_pts_rows", "n": len(day), "rate_old": None,
         "rate_new": float(day.mean()) if len(day) else None},
    ])

    days = sorted(h["date"].unique()) if len(h) else []
    period = f"{days[0]}〜{days[-1]}" if days else "（履歴なし）"
    lines = [f"較正 {strategy}: 期間 {period}、{len(days)} 営業日、条件該当 {len(cond)} 件・参考 {len(ref)} 件",
             f"件数が {min_n} 未満の行は据え置き。設定ファイルは書き換えていません。",
             "", "[組み合わせ別]", combo.to_string(index=False),
             "", "[r帯別]", band.to_string(index=False),
             "", "[その他]", extra.to_string(index=False)]
    res = CalibrateResult(combo=combo, r_band=band, extra=extra, lines=lines)

    if write:
        out = Path(out_root or root / "out")
        out.mkdir(parents=True, exist_ok=True)
        tag = f"{strategy}_{days[-1] if days else 'empty'}"
        toml_path = out / f"calibrate_{tag}.toml"
        toml_path.write_text(_proposal_toml(strategy, period, min_n, combo, band, h_cfg),
                             encoding="utf-8")
        csv_path = out / f"calibrate_{tag}_compare.csv"
        write_csv(pd.concat([combo.assign(table="combo"), band.assign(table="r_band"),
                             extra.assign(table="extra")], ignore_index=True), csv_path)
        res.written = [toml_path, csv_path]
    return res


def _fmt(v) -> str:
    return "-" if v is None or (isinstance(v, float) and pd.isna(v)) else f"{v:.3f}"


def _proposal_toml(strategy: str, period: str, min_n: int, combo: pd.DataFrame,
                   band: pd.DataFrame, h_cfg: dict) -> str:
    out = [f"# 較正の更新案（{strategy}）。期間 {period}。自動では反映しない。",
           f"# 採るものだけを strategies/{strategy}.toml の [hit_rate] に写す。n<{min_n} は今の値のまま。",
           "", "[hit_rate.combo]"]
    for _, r in combo.iterrows():
        if r["proposal"] is None or pd.isna(r["proposal"]):
            out.append(f'# "{r["key"]}" = 今の表に無く、件数も不足（n={r["n"]}）')
            continue
        if r["status"] == "更新案":
            body = f'rate = {float(r["proposal"]):.3f}, n = {int(r["n"])}'
        else:                                   # 据え置きは今の行をそのまま（n も今の値）
            old = h_cfg["combo"].get(r["key"], {})
            body = f'rate = {float(old["rate"]):.3f}' + (f', n = {int(old["n"])}' if "n" in old else "")
        out.append(f'"{r["key"]}" = {{ {body} }}'
                   f'  # 旧 {_fmt(r["rate_old"])} → 実績 {_fmt(r["rate_new"])}（{r["status"]}）')
    for b in h_cfg["r_bands"]:
        key = f"{float(b['min']):.2f}"
        row = band.loc[band["key"] == key].iloc[0]
        out += ["", "[[hit_rate.r_bands]]", f"min = {float(b['min']):.2f}",
                f"rate = {float(row['proposal']):.3f}  # 旧 {_fmt(row['rate_old'])} → 実績 "
                f"{_fmt(row['rate_new'])}（n={int(row['n'])}、{row['status']}）"]
    return "\n".join(out) + "\n"
