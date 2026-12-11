"""信用度の掛け率（config/source_info.toml の keep）を過去の日で測る。

    python -m stoppred.tools.measure_confidence --raw-root <日付フォルダの親> [--from D1] [--to D2] [--write]

全部そろって予想できる日ごとに、入力を1つずつ抜いて「代用して予想」（predict --allow-missing と同じ）をやり直し、
全部そろったときの20銘柄（S高10・S安10、参考も含む）のうち同じ銘柄が残った割合を数える。
その平均を keep にする（当たる確率ではなく、全部そろったときの予想にどれだけ近いかの目安）。
答え（その日の4本値）がある日は、◎＋☆の到達率も並べて出す（日数が少ないので参考）。
組み合わせ表（config/backtest_compose.toml）はバックテストと同じように当てる。
--write で source_info.toml の keep・keep_fallback と [measured] を書き換える。
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# 測る項目: 名前 → (抜く論理名, 書き込む先のキー)
ABLATIONS: dict[str, tuple[tuple[str, ...], str]] = {
    "quote_today": (("quote_today", "labels_daily"), "keep"),
    "quote_today@fallback": (("quote_today",), "keep_fallback"),
    "limit_master": (("limit_master", "limit_master_night"), "keep"),
    "pts_night": (("pts_night",), "keep"),
    "pts_day": (("pts_day",), "keep"),
    "short_sale_jax_night": (("short_sale_jax_night",), "keep"),
    "short_sale_jpx": (("short_sale_jpx",), "keep"),
    "short_sale_jax_day": (("short_sale_jax_day",), "keep"),
    "limit_hits": (("limit_hits",), "keep"),
    "disclosure_tdnet": (("disclosure_tdnet",), "keep"),
    "disclosure": (("disclosure",), "keep"),
    "halt": (("halt",), "keep"),
    "buyback": (("buyback",), "keep"),
    "distribution": (("distribution",), "keep"),
    "alert": (("alert",), "keep"),
    "sector_index": (("sector_index",), "keep"),
    "margin_balance": (("margin_balance",), "keep"),
    "lending_restriction": (("lending_restriction",), "keep"),
    "listing": (("listing",), "keep"),
    "market_change": (("market_change",), "keep"),
    "delisting": (("delisting",), "keep"),
    "ex_rights": (("ex_rights",), "keep"),
}


@dataclass
class Result:
    name: str
    overlaps: list[float] = field(default_factory=list)
    days: list[str] = field(default_factory=list)
    reach: list[float] = field(default_factory=list)
    reach_full: list[float] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)

    @property
    def keep(self) -> float | None:
        return round(sum(self.overlaps) / len(self.overlaps), 2) if self.overlaps else None


def _picks(fs, st) -> "object":
    pred = st.score(st.select(fs.table, st.cfg), st.cfg)
    return pred


def _set(pred) -> set[tuple[str, str]]:
    return {(d, c) for d, c in zip(pred["direction"], pred["code"])}


def _reach(pred, lab, st) -> float | None:
    if lab is None or lab.empty or pred.empty:
        return None
    res = st.label(pred, lab)
    m = res["mark"].isin(["◎", "☆", "〇", "×"])
    return float(res.loc[m, "mark"].isin(["◎", "☆"]).mean()) if m.any() else None


def _copy_without(src: Path, dst: Path, inv, logicals: tuple[str, ...]) -> int:
    """logicals のパターンに当たるファイルを全部抜いて写す（下のパターンの別名ファイルも残さない）。"""
    from stoppred.core.discover import _match
    drop = set()
    for k in logicals:
        for f in list(inv.get(k)) + list(inv.candidates.get(k, [])):
            drop.add(f.path.name)
    pats = [p for k in logicals if k in inv.sources for p in inv.sources[k].patterns]
    dst.mkdir(parents=True, exist_ok=True)
    n = 0
    for f in src.iterdir():
        if not f.is_file():
            continue
        if f.name in drop or any(_match(f.name, p) for p in pats):
            n += 1
            continue
        shutil.copy2(f, dst / f.name)
    return n


def measure(raw_root: Path, start: date | None, end: date | None, *, root: Path = ROOT,
            strategy: str = "stop_next_day", echo=print) -> tuple[dict[str, Result], list[str]]:
    from stoppred.contracts import StopPredError
    from stoppred.core.calendar import Calendar
    from stoppred.core.discover import discover
    from stoppred.evaluate.backtest import compose_dir, labels_for, load_compose
    from stoppred.features import build
    from stoppred.strategies.registry import load_strategy

    cal = Calendar.load(root / "config" / "holidays.csv")
    st = load_strategy(strategy, root)
    compose = load_compose(root)
    tmp = Path(tempfile.mkdtemp(prefix="stoppred_conf_"))
    names = sorted({p.name for p in raw_root.iterdir() if p.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.name)}
                   | {d for d, m in compose.items() if set(m) - {"labels"}})
    results = {k: Result(k) for k in ABLATIONS}
    good: list[str] = []
    try:
        for ds in names:
            d = date.fromisoformat(ds)
            if (start and d < start) or (end and d > end) or not cal.is_business_day(d):
                continue
            d_dir = raw_root / ds
            if not d_dir.is_dir():
                d_dir = tmp / f"_empty_{ds}"
                d_dir.mkdir(parents=True, exist_ok=True)
            try:
                use, _pv = compose_dir(d, d_dir, raw_root, compose, root, tmp / "composed")
                fs = build(d, use, strategy=strategy, root=root, require_ready=False, history_dir=tmp / "h")
            except (StopPredError, FileNotFoundError, OSError) as e:
                echo(f"  {ds}: 全部そろわないので測らない（{str(e)[:80]}）")
                continue
            full = _picks(fs, st)
            if full.empty:
                continue
            good.append(ds)
            try:
                lab = labels_for(cal.add_business_days(d, st.cfg.horizon_days - 1), raw_root, cal, root, compose)
            except Exception:  # noqa: BLE001
                lab = None
            r_full = _reach(full, lab, st)
            inv = discover(use, root / "config" / "sources.toml", require_ready=False)
            fset = _set(full)
            line = [f"  {ds}: 全部そろった予想 {len(fset)} 銘柄" + (f"・到達率 {r_full:.0%}" if r_full is not None else "")]
            for name, (logicals, _key) in ABLATIONS.items():
                if name == "quote_today":
                    if not (inv.get("quote_today") or inv.get("labels_daily")):
                        continue                # 当日の4本値（JPX株価か日報）をどちらも抜いて、JAX ナイトから作る
                elif name == "quote_today@fallback":
                    if not (inv.get("quote_today") and inv.get("labels_daily")):
                        continue                # JPX株価を抜いて日報で読む
                elif not inv.get(logicals[0]):
                    continue                    # その日にもともと無い入力は測れない
                dst = tmp / "abl" / ds / name.replace("@", "_")
                _copy_without(use, dst, inv, logicals)
                try:
                    fs2 = build(d, dst, strategy=strategy, root=root, require_ready=False,
                                history_dir=tmp / "h2", allow_missing=True)
                    p2 = _picks(fs2, st)
                except StopPredError as e:
                    results[name].failed.append(f"{ds}: {e}")
                    results[name].overlaps.append(0.0)
                    results[name].days.append(ds)
                    continue
                ov = len(fset & _set(p2)) / len(fset)
                results[name].overlaps.append(ov)
                results[name].days.append(ds)
                r2 = _reach(p2, lab, st)
                if r2 is not None and r_full is not None:
                    results[name].reach.append(r2)
                    results[name].reach_full.append(r_full)
                line.append(f"{name} {ov:.0%}")
                shutil.rmtree(dst, ignore_errors=True)
            echo(" / ".join(line))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return results, good


def write_keep(path: Path, results: dict[str, Result], good: list[str], note: str) -> None:
    text = path.read_text(encoding="utf-8")
    for name, res in results.items():
        if res.keep is None:
            continue
        logical, key = name.split("@")[0], ABLATIONS[name][1]
        pat = re.compile(rf"(\n\[{re.escape(logical)}\](?:(?!\n\[).)*?\n{key} = )([0-9.]+)", re.S)
        text, n = pat.subn(lambda m: f"{m.group(1)}{res.keep}", text, count=1)
        if not n:
            print(f"  {logical}.{key} の行が無いので書かない", file=sys.stderr)
    days = ", ".join(f'"{d}"' for d in good)
    sec = r"(\n\[measured\](?:(?!\n\[).)*?\n"
    text = re.sub(sec + r"days = )\[[^\]]*\]", lambda m: f"{m.group(1)}[{days}]", text, count=1, flags=re.S)
    text = re.sub(sec + r'note = )"[^"]*"', lambda m: f'{m.group(1)}"{note}"', text, count=1, flags=re.S)
    path.write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m stoppred.tools.measure_confidence", description=__doc__.split("\n")[0])
    ap.add_argument("--raw-root", required=True, help="日付フォルダ（YYYY-MM-DD）の親")
    ap.add_argument("--from", dest="start", default=None)
    ap.add_argument("--to", dest="end", default=None)
    ap.add_argument("--strategy", default="stop_next_day")
    ap.add_argument("--write", action="store_true", help="config/source_info.toml の keep を書き換える")
    a = ap.parse_args(argv)
    start = date.fromisoformat(a.start) if a.start else None
    end = date.fromisoformat(a.end) if a.end else None
    results, good = measure(Path(a.raw_root), start, end, strategy=a.strategy)
    print(f"\n全部そろった日 {len(good)} 日: {', '.join(good)}")
    print(f"{'入力':24s} {'残る割合':>8s} {'日数':>4s}  到達率（全部→抜いた）")
    for name, r in results.items():
        if r.keep is None:
            continue
        reach = ""
        if r.reach:
            reach = f"{sum(r.reach_full) / len(r.reach_full):.0%} → {sum(r.reach) / len(r.reach):.0%}"
        print(f"{name:24s} {r.keep:>8.0%} {len(r.overlaps):>4d}  {reach}"
              + (f"  （予想できなかった日 {len(r.failed)}）" if r.failed else ""))
    if a.write:
        note = (f"{len(good)} 日（{good[0]}〜{good[-1]}）で1つずつ抜いて予想し直し、同じ銘柄が残った割合の平均"
                if good else "")
        write_keep(ROOT / "config" / "source_info.toml", results, good, note)
        print("config/source_info.toml を書き換えました")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
