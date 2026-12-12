"""期間別の成績（直近1週間・1カ月・1年）。メイン画面の上の帯と、カレンダーの HTML が使う。

材料は答え合わせのたびに judge が追記する data/history/<パターン>/records.csv だけ（1パターン1ファイル）。
ファイルの更新時刻と大きさが変わらない限り読み直さない（メイン画面は4秒ごとに表示を確かめるので、
そのたびに CSV を読まないようにする）。pandas も使わない（標準の csv だけ）。

  件数   結果の出た予想の数（－ 結果なし は数えない）
  利益%  予想した方向に前日終値で建て、当日終値で決済したときの騰落率の平均（S安予想は下がれば +）
  ◎☆〇× 結果の記号の割合（◎ 終値ストップ ／ ☆ ザラ場でタッチ ／ 〇 方向は当たり ／ × 外れ）
  △     確度△で出した予想のうち、方向が当たった（◎☆〇）割合。△ は結果の記号ではなく予想の確度なので、
         「△の予想がどれだけ当たったか」として出す
"""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

MARKS = ("◎", "☆", "〇", "×")
PERIODS = (("1週間", 7), ("1カ月", 30), ("1年", 365))
HIT = {"◎", "☆", "〇"}


@dataclass(frozen=True)
class Rec:
    day: date
    direction: str
    mark: str
    confidence: str
    profit: float | None          # 方向込みの騰落率（0.05 = +5%）


@dataclass
class PeriodStat:
    label: str
    days: int
    n: int = 0
    profit_pct: float | None = None                    # 平均の利益%
    rates: dict[str, float | None] = field(default_factory=dict)   # 記号 → 割合（0〜1）
    tri_n: int = 0
    tri_rate: float | None = None                       # 確度△の予想の当たり率

    def as_dict(self) -> dict[str, Any]:
        return {"label": self.label, "days": self.days, "n": self.n, "profit_pct": self.profit_pct,
                "rates": self.rates, "tri_n": self.tri_n, "tri_rate": self.tri_rate}


def history_csv(root: Path, strategy: str) -> Path:
    return Path(root) / "data" / "history" / strategy / "records.csv"


def _f(v: str | None) -> float | None:
    try:
        x = float(v) if v not in (None, "") else None
    except ValueError:
        return None
    return None if x is None or math.isnan(x) else x


def read_records(path: Path) -> list[Rec]:
    out: list[Rec] = []
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                mark = (r.get("mark") or "").strip()
                if mark not in MARKS:
                    continue
                try:
                    d = date.fromisoformat((r.get("date") or "")[:10])
                except ValueError:
                    continue
                ret = _f(r.get("return"))
                direction = (r.get("direction") or "").strip()
                profit = None if ret is None else (-ret if direction == "down" else ret)
                out.append(Rec(d, direction, mark, (r.get("confidence") or "").strip(), profit))
    except OSError:
        return []
    return out


_CACHE: dict[Path, tuple[tuple[int, int], list[Rec]]] = {}


def records(root: Path, strategy: str) -> tuple[tuple[int, int] | None, list[Rec]]:
    """(ファイルの印, 行)。印（更新時刻・大きさ）が前と同じなら読み直さない。"""
    p = history_csv(root, strategy)
    try:
        st = p.stat()
    except OSError:
        _CACHE.pop(p, None)
        return None, []
    sig = (st.st_mtime_ns, st.st_size)
    hit = _CACHE.get(p)
    if hit and hit[0] == sig:
        return sig, hit[1]
    recs = read_records(p)
    _CACHE[p] = (sig, recs)
    return sig, recs


def summarize(recs: list[Rec], label: str = "", days: int = 0) -> PeriodStat:
    s = PeriodStat(label, days, n=len(recs))
    if recs:
        s.rates = {m: sum(r.mark == m for r in recs) / len(recs) for m in MARKS}
        prof = [r.profit for r in recs if r.profit is not None]
        s.profit_pct = (sum(prof) / len(prof) * 100) if prof else None
    else:
        s.rates = {m: None for m in MARKS}
    tri = [r for r in recs if r.confidence == "△"]
    s.tri_n = len(tri)
    s.tri_rate = (sum(r.mark in HIT for r in tri) / len(tri)) if tri else None
    return s


def period_stats(recs: list[Rec], today: date) -> list[PeriodStat]:
    """今日から数えて直近7日・30日・365日（予想した日で数える。今日を含む）。"""
    out = []
    for label, days in PERIODS:
        lo = today.toordinal() - days + 1
        out.append(summarize([r for r in recs if lo <= r.day.toordinal() <= today.toordinal()], label, days))
    return out


def by_day(recs: list[Rec]) -> dict[str, PeriodStat]:
    """日ごとの集計（カレンダーのマスに出す）。"""
    groups: dict[date, list[Rec]] = {}
    for r in recs:
        groups.setdefault(r.day, []).append(r)
    return {d.isoformat(): summarize(g) for d, g in groups.items()}


def fmt_rate(v: float | None) -> str:
    return "－" if v is None else f"{v * 100:.0f}%"


def fmt_profit(v: float | None) -> str:
    return "－" if v is None else f"{v:+.2f}%"


# ---------------------------------------------------------------------------
# この PC だけの画面の設定（config/gui.local.toml）。gui.toml の上に重ねて読む
# ---------------------------------------------------------------------------
LOCAL_NAME = "gui.local.toml"


def _dump_value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_dump_value(x) for x in v) + "]"
    s = str(v).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{s}"'


def save_local(root: Path, **values: Any) -> Path:
    """config/gui.local.toml に書く（ほかの項目は残す）。次に開いたときも同じ状態になる。"""
    import tomllib
    p = Path(root) / "config" / LOCAL_NAME
    cur: dict[str, Any] = {}
    try:
        with open(p, "rb") as f:
            cur = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        cur = {}
    cur.update(values)
    lines = ["# メイン画面の設定のうち、画面から変えたもの（この PC だけ）。config/gui.toml より優先。"]
    lines += [f"{k} = {_dump_value(v)}" for k, v in cur.items() if not isinstance(v, dict)]
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".toml.tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(p)
    return p
