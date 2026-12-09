"""バックテスト用の組み合わせ表（config/backtest_compose.toml）を、届いた zip フォルダの中身から作る。

  python -m stoppred.tools.plan_compose <raw_root> [--records tests/fixtures/records/予想記録.csv] [--write]

raw_root の下には抽出roid君1号の zip フォルダ（名前＝取得した日）が並んでいる前提。
ファイル名の日付は信用せず、中身で日付を決める:
  - JAX マスター: 予想記録の「前日終値」（＝その日の基準値段）と一致する日 → その日向けのマスター
  - jpx 日報: 終値がマスター(T)の base_px と一致 → T の前営業日の相場（予想側）
  - PTS 四本値: Japannext の日付入りファイル名（中身の日付列が無いため）。夜間は終値と翌日基準値段のずれ中央値も見る
  - 空売り（JPX xls）: シート名 MMDD
表は人が読める形で書き出し（どの論理名をどのフォルダから取るか）、日次の predict では使わない。
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

import pandas as pd

from stoppred.core.calendar import Calendar
from stoppred.core.discover import discover
from stoppred.core.io_utils import read_csv_raw
from stoppred.evaluate.calibrate import read_records_csv
from stoppred.features import ROOT

DATE_IN_NAME = re.compile(r"(20\d\d-\d\d-\d\d)")
REQUIRED = ["limit_master", "labels_daily", "pts_night", "pts_day", "short_sale_jax_night", "short_sale_jpx"]


def _csv(path: Path) -> pd.DataFrame:
    raw, _ = read_csv_raw(path, ["utf-8-sig", "cp932"])
    df = raw.iloc[1:].copy()
    df.columns = [str(c).strip() for c in raw.iloc[0]]
    return df


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.replace(",", ""), errors="coerce")


def index_folders(raw_root: Path, records: pd.DataFrame | None, cal: Calendar) -> dict:
    srcs = ROOT / "config" / "sources.toml"
    masters: dict[date, tuple[str, Path]] = {}
    dailies: list[tuple[str, Path, pd.Series]] = []
    pts: dict[tuple[str, date], tuple[str, Path]] = {}
    jpx_short: dict[date, str] = {}
    jax_short: dict[str, Path] = {}
    master_px: dict[date, pd.Series] = {}
    undated: dict[str, tuple] = {}
    rec = None
    if records is not None:
        rec = records.assign(b=_num(records["前日終値"]))
    for d in sorted(p for p in raw_root.iterdir() if p.is_dir()):
        inv = discover(d, srcs, require_ready=False)
        for f in (inv.candidates.get("limit_master") or inv.get("limit_master")):
            m = _csv(f.path)
            base = pd.Series(_num(m["base_px"]).values, index=m["symbol"].astype(str))
            t = None
            if rec is not None:
                x = rec.assign(mb=rec["コード"].map(base)).dropna(subset=["mb"])
                sc = (x["mb"] == x["b"]).groupby(x["日付"]).agg(["mean", "size"])
                sc = sc[sc["size"] >= 5].sort_values("mean")
                if len(sc) and sc["mean"].iloc[-1] >= 0.9:
                    t = date.fromisoformat(sc.index[-1])
            if t and t not in masters:
                masters[t] = (d.name, f.path)
                master_px[t] = base
        for f in inv.get("labels_daily"):
            df = _csv(f.path)
            close = _num(df["後場終値"]).fillna(_num(df["前場終値"]))
            idx_ = df["証券コード"].astype(str)
            dailies.append((d.name, f.path, pd.Series(close.values, index=idx_),
                            pd.Series((close - _num(df["前日比"])).values, index=idx_)))
        und = [None, None]
        for i, k in enumerate(("pts_night", "pts_day")):
            fs = inv.candidates.get(k) or inv.get(k)
            for f in fs:
                m = DATE_IN_NAME.search(f.name)
                if m:
                    pts.setdefault((k, date.fromisoformat(m.group(1))), (d.name, f.path))
            if fs and not any(DATE_IN_NAME.search(f.name) for f in fs):
                und[i] = fs[0].path
        if und[0] is not None:
            undated[d.name] = tuple(und)
        for f in inv.get("short_sale_jpx"):
            try:
                import xlrd
                for sh in xlrd.open_workbook(f.path, on_demand=True).sheet_names():
                    if re.fullmatch(r"\d{4}", sh):
                        mm, dd = int(sh[:2]), int(sh[2:])
                        for y in (2026, 2025):
                            try:
                                jpx_short.setdefault(date(y, mm, dd), d.name)
                                break
                            except ValueError:
                                pass
            except Exception:
                pass
        if inv.get("short_sale_jax_night"):
            jax_short[d.name] = inv.get("short_sale_jax_night")[0].path
    # 日報の日付: 終値＝マスター(T)の基準値段 → 相場日は T の前営業日
    daily_by_date: dict[date, str] = {}
    #  もう一つ: 前日終値（終値−前日比）＝マスター(T')の基準値段 → 相場日は T'
    for folder, path, close, prev in dailies:
        best = None
        for t, base in master_px.items():
            j = pd.concat([close, base], axis=1, join="inner").dropna()
            if len(j) > 1000 and (j.iloc[:, 0] == j.iloc[:, 1]).mean() >= 0.95:
                best = cal.prev_business_day(t)
                break
            j = pd.concat([prev, base], axis=1, join="inner").dropna()
            if len(j) > 1000 and (j.iloc[:, 0] == j.iloc[:, 1]).mean() >= 0.95:
                best = t
                break
        if best and best not in daily_by_date:
            daily_by_date[best] = folder
    # 名前に日付の無い PTS（10/21 など）は、日付入りが1本も無いフォルダに限り、
    # 夜間終値と「そのフォルダのマスター(T)」のずれ中央値が 1% 以下なら T の前営業日分とみなす
    for folder, (night, day) in undated.items():
        t = next((t for t, (fd, _) in masters.items() if fd == folder), None)
        if not t or night is None:
            continue
        n = _csv(night)
        nc = pd.Series(_num(n["close"]).values, index=n["seccode"].astype(str))
        j = pd.concat([nc, master_px[t]], axis=1, join="inner").dropna()
        if len(j) > 100 and (j.iloc[:, 0] / j.iloc[:, 1] - 1).abs().median() <= 0.01:
            td = cal.prev_business_day(t)
            pts.setdefault(("pts_night", td), (folder, night))
            if day is not None:
                pts.setdefault(("pts_day", td), (folder, day))
    return dict(masters={t: v[0] for t, v in masters.items()}, daily=daily_by_date,
                pts={k: v[0] for k, v in pts.items()}, jpx_short=jpx_short, jax_short=set(jax_short))


def plan(idx: dict, cal: Calendar, start: date, end: date) -> tuple[dict, list[dict]]:
    """対象日ごとに {論理名: フォルダ}。そろわない日は理由を返す。"""
    table: dict[str, dict[str, str]] = {}
    report = []
    for t in cal.business_days_between(start, end):
        td = cal.prev_business_day(t)
        need = {
            "limit_master": idx["masters"].get(t),
            "labels_daily": idx["daily"].get(td),
            "pts_night": idx["pts"].get(("pts_night", td)),
            "pts_day": idx["pts"].get(("pts_day", td)),
            "short_sale_jpx": idx["jpx_short"].get(td),
        }
        # 夜間の空売り（JAX）は夜間PTSと同じフォルダから（同じ夜の取得）
        need["short_sale_jax_night"] = need["pts_night"] if need["pts_night"] in idx["jax_short"] else None
        missing = [k for k, v in need.items() if not v]
        labels = idx["daily"].get(t)
        report.append({"date": t.isoformat(), "missing": ",".join(missing), "labels_from": labels or ""})
        if missing:
            if labels:                       # 入力はそろわないが答え（その日の日報）はある → 答えだけ書く（hold_1week の途中の日用）
                table[t.isoformat()] = {"labels": labels}
            continue
        entry = dict(need)
        if labels:
            entry["labels"] = labels
        table[t.isoformat()] = entry
    return table, report


def to_toml(table: dict) -> str:
    lines = ["# バックテスト専用の組み合わせ表（★ A と B で決める）。日次の predict では読まない（設計書14章「推測して読まない」）。",
             "# [days.\"予想対象日\"] 論理名 = \"取りに行くフォルダ名（raw_root の下）\"。labels は答え（その日の4本値＝その日の日報）を取るフォルダ。",
             "# 書いた分だけ組み合わせる。出所は backtest の rows.sources_from・provenance.csv・status.json・run.log に出る。",
             "# 作り方: python -m stoppred.tools.plan_compose <raw_root> --write（中身で日付を決める。ファイル名の日付は PTS だけ使う）", ""]
    for d, e in sorted(table.items()):
        lines.append(f'[days."{d}"]')
        for k, v in e.items():
            lines.append(f'{k} = "{v}"')
        lines.append("")
    if not table:
        lines.append("[days]")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("raw_root")
    ap.add_argument("--records", default=str(ROOT / "tests" / "fixtures" / "records" / "予想記録.csv"))
    ap.add_argument("--start", default="2026-10-01")
    ap.add_argument("--end", default="2026-12-31")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    cal = Calendar.load(ROOT / "config" / "holidays.csv")
    rec = read_records_csv(a.records) if Path(a.records).exists() else None
    idx = index_folders(Path(a.raw_root), rec, cal)
    table, report = plan(idx, cal, date.fromisoformat(a.start), date.fromisoformat(a.end))
    rep = pd.DataFrame(report)
    print(rep.to_string(index=False))
    print(f"そろう日: {sum(1 for e in table.values() if len(e) > 1)}（答えだけの日 {sum(1 for e in table.values() if len(e) == 1)}）")
    if a.write:
        (ROOT / "config" / "backtest_compose.toml").write_text(to_toml(table), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
