"""営業日・休場日の判定（設計書 E15）。外部ライブラリに頼らず config/holidays.csv を読む。

holidays.csv は `python -m stoppred calendar` が祝日法の計算・内閣府の祝日一覧から作る（core/jp_calendar.py）。
"""
from __future__ import annotations

import csv
import io
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from stoppred.contracts import HolidayError

DEFAULT_HOLIDAYS = Path(__file__).resolve().parents[2] / "config" / "holidays.csv"


def to_date(d: date | str) -> date:
    if isinstance(d, date):
        return d
    return date.fromisoformat(str(d)[:10])


class Calendar:
    def __init__(self, holidays: set[date], covered_years: set[int]):
        self.holidays = holidays
        self.covered_years = covered_years

    @classmethod
    def load(cls, path: str | Path = DEFAULT_HOLIDAYS) -> "Calendar":
        return _load_cached(str(Path(path).resolve()))

    def _check_covered(self, d: date) -> None:
        if d.year not in self.covered_years:
            raise ValueError(
                f"{d.year} 年の休場日が config/holidays.csv にありません"
                f"（python -m stoppred calendar --years {d.year} で入ります）")

    def is_business_day(self, d: date | str) -> bool:
        d = to_date(d)
        if d.weekday() >= 5:
            return False
        self._check_covered(d)
        return d not in self.holidays

    def require_business_day(self, d: date | str) -> None:
        """休場日なら HolidayError（終了コード3）。"""
        d = to_date(d)
        if not self.is_business_day(d):
            raise HolidayError(f"{d.isoformat()} は東証の休場日です")

    def add_business_days(self, d: date | str, n: int) -> date:
        """n 営業日後（n<0 なら前）。d 自身が休場日でも数え方は同じ。"""
        d = to_date(d)
        step = 1 if n >= 0 else -1
        left = abs(n)
        while left:
            d += timedelta(days=step)
            if self.is_business_day(d):
                left -= 1
        return d

    def prev_business_day(self, d: date | str) -> date:
        return self.add_business_days(d, -1)

    def next_business_day(self, d: date | str) -> date:
        return self.add_business_days(d, 1)

    def business_days_between(self, start: date | str, end: date | str) -> list[date]:
        """start〜end（両端含む）の営業日。"""
        s, e = to_date(start), to_date(end)
        out = []
        while s <= e:
            if self.is_business_day(s):
                out.append(s)
            s += timedelta(days=1)
        return out

    def count_business_days(self, start: date | str, end: date | str) -> int:
        """start の翌営業日から end までの営業日数（start<end のとき正）。"""
        s, e = to_date(start), to_date(end)
        if e <= s:
            return 0
        return len(self.business_days_between(s + timedelta(days=1), e))


def parse_holiday_date(v: str) -> date:
    """2026-01-01 のほか、Excel で保存し直したときの 2026/1/1 も読む。"""
    v = v.strip().replace("/", "-")
    try:
        return date.fromisoformat(v)
    except ValueError:
        y, m, d = (int(x) for x in v.split("-")[:3])
        return date(y, m, d)


def read_holiday_rows(path: str | Path) -> dict[date, str]:
    """holidays.csv（列 date,name）を読む。UTF-8（BOM の有無どちらも）か、Excel が保存した Shift_JIS。"""
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "cp932"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError(f"{path} の文字コードが読めません")
    out: dict[date, str] = {}
    for row in csv.DictReader(io.StringIO(text)):
        v = (row.get("date") or "").strip()
        if v:
            out[parse_holiday_date(v)] = (row.get("name") or "").strip()
    return out


@lru_cache(maxsize=8)
def _load_cached(path: str) -> Calendar:
    holidays = set(read_holiday_rows(path))
    years = {d.year for d in holidays}
    return Calendar(holidays, years)
