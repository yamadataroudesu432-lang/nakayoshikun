"""東証の休場日カレンダーを Python で作る（config/holidays.csv の自動入れ込み）。

  python -m stoppred calendar              # 今年と来年のうち、まだ入っていない年だけ足す（既定）
  python -m stoppred calendar --refresh    # 今年と来年を作り直す（差分を表示）
  python -m stoppred calendar --check      # 書き込まず、計算・内閣府の一覧と食い違いが無いか確かめる

休場日 = 国民の祝日・休日（祝日法）＋ 東証の年末年始（12/31・1/2・1/3）＋ 土日。
holidays.csv には平日に当たる休場日だけを書く（土日は Calendar が自分で休みにする）。

祝日の出どころは2つ:
  - 内閣府の「国民の祝日」CSV（https://www8.cao.go.jp/chosei/shukujitsu/syukujitsu.csv、Shift_JIS）。
    毎年2月ごろに翌年分まで公表される。特例（五輪の年の移動など）も入っている正式な一覧。
  - 祝日法の規則による計算（ネット不要）。春分・秋分は 1980〜2099 年に使える近似式。
source="auto" は内閣府の一覧が取れればそれを使い、その年が一覧に無い・ネットにつながらないときは計算で補う。
両方あるときは食い違いを notes に出す（祝日法が変わったら気づけるように）。

書き出す CSV は UTF-8（BOM付き）。Excel で開いても漢字が化けない。
"""
from __future__ import annotations

import csv
import io
import os
import shutil
import stat
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable

CAO_URL = "https://www8.cao.go.jp/chosei/shukujitsu/syukujitsu.csv"
RULES_FIRST_YEAR = 2020     # 天皇誕生日 2/23・スポーツの日の名称になった年。これより前は内閣府の一覧を使う
RULES_LAST_YEAR = 2099      # 春分・秋分の近似式が使える最後の年
SOURCES = ("auto", "cao", "rules")

# 2020・2021 年は東京五輪のための特例で、海の日・スポーツの日・山の日が動いた
_SPECIAL = {
    2020: {"海の日": date(2020, 7, 23), "スポーツの日": date(2020, 7, 24), "山の日": date(2020, 8, 10)},
    2021: {"海の日": date(2021, 7, 22), "スポーツの日": date(2021, 7, 23), "山の日": date(2021, 8, 8)},
}


# ---------------------------------------------------------------------------
# 祝日法による計算
# ---------------------------------------------------------------------------
def _nth_monday(year: int, month: int, n: int) -> date:
    d = date(year, month, 1)
    d += timedelta(days=(0 - d.weekday()) % 7)          # 最初の月曜
    return d + timedelta(weeks=n - 1)


def vernal_equinox_day(year: int) -> int:
    """春分日（3月の日）。国立天文台の暦要項と 1980〜2099 年で一致する近似式。"""
    return int(20.8431 + 0.242194 * (year - 1980) - int((year - 1980) / 4))


def autumnal_equinox_day(year: int) -> int:
    """秋分日（9月の日）。"""
    return int(23.2488 + 0.242194 * (year - 1980) - int((year - 1980) / 4))


def national_holidays(year: int) -> dict[date, str]:
    """その年の国民の祝日・休日（土日に当たる日も含む）。祝日法の規則から計算する。"""
    if not RULES_FIRST_YEAR <= year <= RULES_LAST_YEAR:
        raise ValueError(f"{year} 年は計算できません（{RULES_FIRST_YEAR}〜{RULES_LAST_YEAR} 年だけ）。"
                         "内閣府の一覧（--source cao）を使ってください")
    sp = _SPECIAL.get(year, {})
    base: dict[date, str] = {
        date(year, 1, 1): "元日",
        _nth_monday(year, 1, 2): "成人の日",
        date(year, 2, 11): "建国記念の日",
        date(year, 2, 23): "天皇誕生日",
        date(year, 3, vernal_equinox_day(year)): "春分の日",
        date(year, 4, 29): "昭和の日",
        date(year, 5, 3): "憲法記念日",
        date(year, 5, 4): "みどりの日",
        date(year, 5, 5): "こどもの日",
        sp.get("海の日", _nth_monday(year, 7, 3)): "海の日",
        sp.get("山の日", date(year, 8, 11)): "山の日",
        _nth_monday(year, 9, 3): "敬老の日",
        date(year, 9, autumnal_equinox_day(year)): "秋分の日",
        sp.get("スポーツの日", _nth_monday(year, 10, 2)): "スポーツの日",
        date(year, 11, 3): "文化の日",
        date(year, 11, 23): "勤労感謝の日",
    }
    out = dict(base)
    # 国民の休日（祝日法3条3項）: 前日と翌日が「国民の祝日」で、自身は祝日でない日
    for d in sorted(base):
        mid = d + timedelta(days=1)
        if mid not in base and (mid + timedelta(days=1)) in base:
            out[mid] = "国民の休日"
    # 振替休日（3条2項）: 祝日が日曜なら、その後で最も近い「国民の祝日」でない日
    for d in sorted(base):
        if d.weekday() == 6:
            s = d + timedelta(days=1)
            while s in base:
                s += timedelta(days=1)
            out.setdefault(s, f"振替休日（{base[d]}）")
    return dict(sorted(out.items()))


def exchange_closures(year: int) -> dict[date, str]:
    """東証の年末年始の休業日（祝日でない日）。"""
    return {date(year, 1, 2): "年始休業", date(year, 1, 3): "年始休業", date(year, 12, 31): "年末休業"}


# ---------------------------------------------------------------------------
# 内閣府の一覧
# ---------------------------------------------------------------------------
def parse_cao_csv(data: bytes | str) -> dict[date, str]:
    """内閣府の syukujitsu.csv（見出し「国民の祝日・休日月日,国民の祝日・休日名称」、日付は 2026/1/1）を読む。"""
    if isinstance(data, bytes):
        for enc in ("utf-8-sig", "cp932"):
            try:
                text = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise ValueError("内閣府の祝日 CSV の文字コードが読めない")
    else:
        text = data
    out: dict[date, str] = {}
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 2:
            continue
        v = row[0].strip().replace("-", "/")
        parts = v.split("/")
        if len(parts) != 3 or not all(p.strip().isdigit() for p in parts):
            continue                                       # 見出し行など
        y, m, d = (int(p) for p in parts)
        name = row[1].strip()
        out[date(y, m, d)] = name                         # 振替休日・国民の休日は「休日」と書かれている
    if not out:
        raise ValueError("内閣府の祝日 CSV に日付の行が無い")
    return out


def fetch_cao(url: str = CAO_URL, timeout: float = 10.0) -> dict[date, str]:
    """内閣府の一覧をダウンロードして読む（プロキシは環境変数 HTTPS_PROXY に従う）。"""
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "stoppred-calendar/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:   # noqa: S310 固定の https URL
        return parse_cao_csv(r.read())


# ---------------------------------------------------------------------------
# 年ごとの休場日を作る
# ---------------------------------------------------------------------------
@dataclass
class BuildResult:
    rows: dict[date, str] = field(default_factory=dict)     # 平日の休場日だけ
    sources: dict[int, str] = field(default_factory=dict)   # 年 → "内閣府" / "計算"
    notes: list[str] = field(default_factory=list)


def _weekday_only(rows: dict[date, str]) -> dict[date, str]:
    return {d: n for d, n in rows.items() if d.weekday() < 5}


def build_years(years: Iterable[int], source: str = "auto", *,
                cao: dict[date, str] | None = None, fetch=fetch_cao) -> BuildResult:
    """years の休場日（平日分）を作る。cao を渡せばダウンロードしない（テスト用）。"""
    if source not in SOURCES:
        raise ValueError(f"source は {SOURCES} のどれか: {source}")
    years = sorted(set(years))
    res = BuildResult()
    if source in ("auto", "cao") and cao is None:
        try:
            cao = fetch()
        except Exception as e:  # noqa: BLE001  ネットにつながらない・形式が変わった
            if source == "cao":
                raise RuntimeError(f"内閣府の祝日一覧を取れませんでした: {e}") from e
            res.notes.append(f"内閣府の祝日一覧を取れなかったので、祝日法の規則で計算しました（{type(e).__name__}）")
            cao = None
    cao_years = {d.year for d in cao} if cao else set()
    for y in years:
        computed = None
        if RULES_FIRST_YEAR <= y <= RULES_LAST_YEAR:
            computed = national_holidays(y)
        if y in cao_years and source != "rules":
            nat = {d: n for d, n in cao.items() if d.year == y}
            if computed is not None:                       # 「休日」は計算の名前（振替休日（…）・国民の休日）に
                nat = {d: (computed.get(d, n) if n == "休日" else n) for d, n in nat.items()}
            res.sources[y] = "内閣府"
            if computed is not None:
                a, b = set(_weekday_only(nat)), set(_weekday_only(computed))
                for d in sorted(a - b):
                    res.notes.append(f"⚠ {d} は内閣府の一覧だけにある祝日（{nat[d]}）。内閣府の一覧を使います")
                for d in sorted(b - a):
                    res.notes.append(f"⚠ {d} は計算だけにある祝日（{computed[d]}）。内閣府の一覧を使います")
        elif source == "cao":
            raise RuntimeError(f"{y} 年は内閣府の一覧にまだ載っていません（毎年2月ごろに翌年分が出ます）")
        else:
            if computed is None:
                raise ValueError(f"{y} 年は計算できません（{RULES_FIRST_YEAR}〜{RULES_LAST_YEAR} 年だけ）")
            nat = computed
            res.sources[y] = "計算"
        merged = dict(nat)
        for d, n in exchange_closures(y).items():
            merged.setdefault(d, n)
        res.rows.update(_weekday_only(merged))
    res.rows = dict(sorted(res.rows.items()))
    return res


# ---------------------------------------------------------------------------
# holidays.csv の読み書き
# ---------------------------------------------------------------------------
def read_holidays_csv(path: str | Path) -> dict[date, str]:
    """無ければ空。Excel で保存し直した Shift_JIS・2026/1/1 の形でも読む（core/calendar.py と同じ読み方）。"""
    from stoppred.core.calendar import read_holiday_rows
    p = Path(path)
    return read_holiday_rows(p) if p.exists() else {}


class HolidaysWriteError(OSError):
    """holidays.csv を書き換えられない（Excel などで開いている・読み取り専用・ウイルス対策のロック）。"""

    def __init__(self, path: Path, cause: BaseException):
        self.path, self.cause = path, cause
        super().__init__(
            f"{path.name} を書き換えられません（{cause}）。"
            "Excel などで開いていたら閉じて、もう一度実行してください。"
            "閉じても同じなら、ファイルを右クリック →「プロパティ」で「読み取り専用」が外れているか、"
            "ウイルス対策ソフトがブロックしていないかを確かめてください")


def _clear_readonly(p: Path) -> bool:
    """Windows の「読み取り専用」を外す（外したら True）。"""
    try:
        mode = p.stat().st_mode
        if not mode & stat.S_IWRITE:
            os.chmod(p, mode | stat.S_IWRITE)
            return True
    except OSError:
        pass
    return False


def write_holidays_csv(path: str | Path, rows: dict[date, str], *, tries: int = 10,
                       wait: float = 0.3) -> None:
    """UTF-8（BOM付き）・CRLF で書く。Excel でそのまま開ける。

    一時ファイルに書いてから差し替える。Windows で差し替えが拒否されたら（WinError 5: ウイルス対策の検査中・
    読み取り専用・Excel で開いている）、読み取り専用を外して少し待ちながら tries 回やり直し、それでもだめなら
    中身を上書きコピーする。全部だめなら一時ファイルを消して HolidaysWriteError（元のファイルはそのまま）。
    """
    p = Path(path)
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "name"])
        for d in sorted(rows):
            w.writerow([d.isoformat(), rows[d]])
    last: BaseException | None = None
    for i in range(max(tries, 1)):
        try:
            tmp.replace(p)
            return
        except PermissionError as e:
            last = e
            if i == 0 and p.exists() and _clear_readonly(p):
                continue
            time.sleep(wait)
    try:
        shutil.copyfile(tmp, p)                              # 名前の付け替えだけが拒否される環境向け
        tmp.unlink(missing_ok=True)
        return
    except OSError as e:
        tmp.unlink(missing_ok=True)
        raise HolidaysWriteError(p, last or e) from e


def has_bom(path: str | Path) -> bool:
    p = Path(path)
    return p.exists() and p.read_bytes()[:3] == b"\xef\xbb\xbf"


@dataclass
class EnsureResult:
    path: Path
    added_years: list[int] = field(default_factory=list)
    added: dict[date, str] = field(default_factory=dict)
    removed: dict[date, str] = field(default_factory=dict)
    sources: dict[int, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    rewritten: bool = False                                # 中身か文字コードを書き直したか

    def lines(self) -> list[str]:
        out = []
        for y in sorted(self.sources):
            out.append(f"✓ {y} 年の休場日を入れました（出どころ: {self.sources[y]}）")
        for d, n in sorted(self.added.items()):
            out.append(f"  + {d} {n}")
        for d, n in sorted(self.removed.items()):
            out.append(f"  - {d} {n}")
        out.extend(self.notes)
        if not self.sources and not self.notes:
            out.append(f"✓ 休場日カレンダーは入っています（{self.path.name}）")
        return out


def default_years(today: date | None = None, ahead: int = 1) -> list[int]:
    t = today or _today_jst()
    return list(range(t.year, t.year + ahead + 1))


def _today_jst() -> date:
    from datetime import datetime, timezone
    return datetime.now(timezone(timedelta(hours=9))).date()


def ensure_calendar(path: str | Path, years: Iterable[int] | None = None, *, source: str = "auto",
                    refresh: bool = False, write: bool = True, cao: dict[date, str] | None = None,
                    fetch=fetch_cao) -> EnsureResult:
    """holidays.csv に years の休場日を入れる。

    refresh=False（既定）: まだ1日も入っていない年だけ足す。入っている年には触らない（手で足した臨時休場も残る）。
    refresh=True: years を作り直す（入っていた行との差分を added/removed に出す）。
    BOM の無い古いファイルは、中身が同じでも BOM付きで書き直す（Excel の文字化け対策）。
    """
    p = Path(path)
    years = sorted(set(years or default_years()))
    current = read_holidays_csv(p)
    covered = {d.year for d in current}
    todo = years if refresh else [y for y in years if y not in covered]
    res = EnsureResult(path=p)
    new = dict(current)
    if todo:
        built = build_years(todo, source, cao=cao, fetch=fetch)
        res.sources = built.sources
        res.notes.extend(built.notes)
        old_rows = {d: n for d, n in current.items() if d.year in todo}
        for d in old_rows:
            new.pop(d)
        new.update(built.rows)
        if refresh:
            res.added = {d: n for d, n in built.rows.items() if d not in old_rows}
            res.removed = {d: n for d, n in old_rows.items() if d not in built.rows}
        res.added_years = [y for y in todo if y not in covered]
    need_write = new != current or not has_bom(p)
    if need_write and write:
        p.parent.mkdir(parents=True, exist_ok=True)
        try:
            write_holidays_csv(p, new)
        except HolidaysWriteError as e:
            if new != current:
                raise                                        # 足りない年を入れられない → 止める
            # 年はそろっていて、BOM 付きへの書き直しだけができなかった → 動作には困らないので警告で続ける
            res.notes.append(f"⚠ 休場日はそろっていますが、Excel 向けの BOM 付きへの書き直しはできませんでした: {e}")
            return res
        res.rewritten = True
        from stoppred.core.calendar import _load_cached
        _load_cached.cache_clear()
    return res


def check_calendar(path: str | Path, years: Iterable[int] | None = None, *, source: str = "auto",
                   cao: dict[date, str] | None = None, fetch=fetch_cao) -> tuple[bool, list[str]]:
    """holidays.csv と、計算（または内閣府の一覧）を比べる。書き込まない。"""
    p = Path(path)
    years = sorted(set(years or default_years()))
    current = read_holidays_csv(p)
    built = build_years(years, source, cao=cao, fetch=fetch)
    lines = list(built.notes)
    ok = True
    for y in years:
        have = {d for d in current if d.year == y}
        want = {d for d in built.rows if d.year == y}
        if not have:
            ok = False
            lines.append(f"✗ {y} 年の休場日が {p.name} にありません（python -m stoppred calendar で入ります）")
            continue
        extra, missing = sorted(have - want), sorted(want - have)
        for d in missing:
            ok = False
            lines.append(f"✗ {d}（{built.rows[d]}）が {p.name} にありません")
        for d in extra:
            lines.append(f"⚠ {d}（{current[d]}）は {p.name} だけにあります（臨時休場を手で足したのなら問題なし）")
        if not missing:
            lines.append(f"✓ {y} 年は一致（出どころ: {built.sources.get(y)}、平日の休場日 {len(want)} 日）")
    if not has_bom(p):
        lines.append(f"⚠ {p.name} が BOM なしの UTF-8 です（Excel で漢字が化ける）。python -m stoppred calendar で直ります")
    return ok, lines


__all__ = ["CAO_URL", "BuildResult", "EnsureResult", "HolidaysWriteError", "autumnal_equinox_day", "build_years",
           "check_calendar", "default_years", "ensure_calendar", "exchange_closures", "fetch_cao",
           "has_bom", "national_holidays", "parse_cao_csv", "read_holidays_csv", "vernal_equinox_day",
           "write_holidays_csv"]
