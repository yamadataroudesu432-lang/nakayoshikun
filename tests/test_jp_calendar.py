"""休場日カレンダーを Python で作る（core/jp_calendar.py・python -m stoppred calendar）。"""
from datetime import date

import pytest

from conftest import ROOT
from stoppred.core.calendar import Calendar
from stoppred.core.jp_calendar import (autumnal_equinox_day, build_years, check_calendar, ensure_calendar,
                                       has_bom, national_holidays, parse_cao_csv, read_holidays_csv,
                                       vernal_equinox_day, write_holidays_csv)


def _no_net():
    raise OSError("ネットなし")


def test_rules_match_committed_holidays_csv():
    """リポジトリの holidays.csv（2026・2027）と、祝日法の計算が1日もずれない。"""
    have = read_holidays_csv(ROOT / "config" / "holidays.csv")
    built = build_years([2026, 2027], "rules")
    assert set(built.rows) == {d for d in have if d.year in (2026, 2027)}
    assert built.sources == {2026: "計算", 2027: "計算"}


def test_known_years():
    h25 = national_holidays(2025)
    for d in ["2025-01-13", "2025-02-24", "2025-03-20", "2025-05-06", "2025-07-21", "2025-09-15",
              "2025-09-23", "2025-10-13", "2025-11-24"]:
        assert date.fromisoformat(d) in h25, d
    assert h25[date(2025, 2, 24)] == "振替休日（天皇誕生日）"
    h26 = national_holidays(2026)
    assert h26[date(2026, 9, 22)] == "国民の休日"                # 敬老の日と秋分の日にはさまれた日
    assert h26[date(2026, 5, 6)] == "振替休日（憲法記念日）"       # 5/3 が日曜、5/4・5/5 は祝日なので 5/6
    h21 = national_holidays(2021)                                # 五輪の特例
    assert date(2021, 7, 22) in h21 and date(2021, 7, 23) in h21 and date(2021, 8, 9) in h21
    assert (vernal_equinox_day(2024), autumnal_equinox_day(2024)) == (20, 22)
    assert (vernal_equinox_day(2027), autumnal_equinox_day(2027)) == (21, 23)
    with pytest.raises(ValueError):
        national_holidays(2019)


def test_exchange_closures_and_weekdays_only():
    rows = build_years([2027], "rules").rows
    assert rows[date(2027, 12, 31)] == "年末休業"
    assert date(2027, 1, 2) not in rows                           # 土曜は書かない（Calendar が自分で休む）
    assert all(d.weekday() < 5 for d in rows)


def _cao_bytes(years, extra=None):
    lines = ["国民の祝日・休日月日,国民の祝日・休日名称"]
    for y in years:
        for d, n in national_holidays(y).items():
            n = "休日" if n.startswith("振替") or n == "国民の休日" else n
            lines.append(f"{d.year}/{d.month}/{d.day},{n}")
    for d, n in (extra or {}).items():
        lines.append(f"{d.year}/{d.month}/{d.day},{n}")
    return ("\r\n".join(lines) + "\r\n").encode("cp932")


def test_cao_csv_is_preferred_and_differences_are_reported():
    cao = parse_cao_csv(_cao_bytes([2026, 2027], {date(2027, 6, 1): "臨時の祝日"}))
    b = build_years([2026, 2027, 2028], "auto", cao=cao)
    assert b.sources == {2026: "内閣府", 2027: "内閣府", 2028: "計算"}   # 一覧に無い年は計算で補う
    assert b.rows[date(2026, 9, 22)] == "国民の休日"                     # 「休日」は計算の名前に
    assert b.rows[date(2027, 6, 1)] == "臨時の祝日"
    assert any("2027-06-01" in n for n in b.notes)


def test_auto_falls_back_to_rules_without_network():
    b = build_years([2026], "auto", fetch=_no_net)
    assert b.sources == {2026: "計算"} and "計算" in b.notes[0]
    with pytest.raises(RuntimeError):
        build_years([2026], "cao", fetch=_no_net)


def test_ensure_adds_only_missing_years_and_keeps_manual_rows(tmp_path):
    p = tmp_path / "holidays.csv"
    p.write_text("date,name\n2026-01-01,元日\n2026-06-01,臨時休場（手で足した）\n", encoding="utf-8")
    res = ensure_calendar(p, [2026, 2027], source="rules")
    rows = read_holidays_csv(p)
    assert res.added_years == [2027] and res.rewritten
    assert rows[date(2026, 6, 1)] == "臨時休場（手で足した）"            # 入っている年には触らない
    assert date(2026, 1, 12) not in rows
    assert date(2027, 3, 22) in rows
    assert has_bom(p)                                                    # Excel で化けないように BOM 付き
    res = ensure_calendar(p, [2026, 2027], source="rules")
    assert not res.rewritten                                             # 2回目は何もしない
    res = ensure_calendar(p, [2026], source="rules", refresh=True)       # 作り直すと差分が出る
    assert date(2026, 6, 1) in res.removed and date(2026, 1, 12) in res.added
    cal = Calendar.load(p)
    assert not cal.is_business_day("2026-01-12") and cal.is_business_day("2026-06-01")


def test_ensure_rewrites_old_file_without_bom(tmp_path):
    p = tmp_path / "holidays.csv"
    write_holidays_csv(p, build_years([2026, 2027], "rules").rows)
    p.write_bytes(p.read_bytes()[3:])                                     # BOM を外す（以前の状態）
    assert not has_bom(p)
    res = ensure_calendar(p, [2026, 2027], source="rules")
    assert res.rewritten and has_bom(p) and res.sources == {}
    ok, lines = check_calendar(p, [2026, 2027], source="rules")
    assert ok and not any("BOM" in x for x in lines)


def test_check_reports_missing(tmp_path):
    p = tmp_path / "holidays.csv"
    rows = build_years([2026], "rules").rows
    rows.pop(date(2026, 9, 22))
    write_holidays_csv(p, rows)
    ok, lines = check_calendar(p, [2026, 2027], source="rules")
    assert not ok
    assert any("2026-09-22" in x for x in lines) and any("2027 年の休場日が" in x for x in lines)


def test_cli(tmp_path, capsys):
    from stoppred.__main__ import main
    (tmp_path / "config").mkdir()
    assert main(["calendar", "--source", "rules", "--years", "2026", "2027", "--root", str(tmp_path)]) == 0
    assert has_bom(tmp_path / "config" / "holidays.csv")
    assert main(["calendar", "--check", "--source", "rules", "--years", "2026", "2027",
                 "--root", str(tmp_path)]) == 0
    capsys.readouterr()
    assert main(["calendar", "--quiet", "--source", "rules", "--years", "2026", "--root", str(tmp_path)]) == 0
    assert capsys.readouterr().out == ""                                 # 何も変えなければ何も出さない


# --- Windows で holidays.csv を書き換えられないとき（2026-12-10 実機: WinError 5） -------------------------
def _old_file_without_bom(p):
    write_holidays_csv(p, build_years([2026, 2027], "rules").rows)
    p.write_bytes(p.read_bytes()[3:])


def test_replace_is_retried_until_the_lock_goes_away(tmp_path, monkeypatch):
    from pathlib import Path
    p = tmp_path / "holidays.csv"
    _old_file_without_bom(p)
    real, calls = Path.replace, []

    def flaky(self, target):
        calls.append(1)
        if len(calls) < 3:                                   # ウイルス対策の検査中など、少し待てば通る
            raise PermissionError(5, "アクセスが拒否されました")
        return real(self, target)
    monkeypatch.setattr(Path, "replace", flaky)
    write_holidays_csv(p, read_holidays_csv(p), wait=0)
    assert len(calls) == 3 and has_bom(p) and not (tmp_path / "holidays.csv.tmp").exists()


def test_locked_file_gives_friendly_error_and_keeps_original(tmp_path, monkeypatch):
    import shutil
    from pathlib import Path
    from stoppred.core.jp_calendar import HolidaysWriteError
    p = tmp_path / "holidays.csv"
    _old_file_without_bom(p)
    before = p.read_bytes()

    def denied(*a, **k):
        raise PermissionError(5, "アクセスが拒否されました")
    monkeypatch.setattr(Path, "replace", denied)
    monkeypatch.setattr(shutil, "copyfile", denied)          # Excel で開いている（上書きもできない）
    with pytest.raises(HolidaysWriteError) as e:
        write_holidays_csv(p, read_holidays_csv(p), wait=0)
    assert "Excel" in str(e.value) and "読み取り専用" in str(e.value)
    assert p.read_bytes() == before and not (tmp_path / "holidays.csv.tmp").exists()
    # 年がそろっていて BOM の書き直しだけができないなら、止めずに警告だけ
    res = ensure_calendar(p, [2026, 2027], source="rules")
    assert not res.rewritten and res.notes and res.notes[0].startswith("⚠")
    # 足りない年を入れられないなら止める
    with pytest.raises(HolidaysWriteError):
        ensure_calendar(p, [2026, 2027, 2028], source="rules")


def test_readonly_attribute_is_cleared(tmp_path):
    import os
    import stat
    from stoppred.core.jp_calendar import _clear_readonly
    p = tmp_path / "holidays.csv"
    p.write_text("date,name\n", encoding="utf-8")
    os.chmod(p, stat.S_IREAD)
    assert _clear_readonly(p) is True and os.access(p, os.W_OK)
    assert _clear_readonly(p) is False


def test_file_saved_again_by_excel_is_still_read(tmp_path):
    """Excel で開いて保存すると Shift_JIS・2026/1/12 の形になる。それでも読め、次の calendar で直る。"""
    p = tmp_path / "holidays.csv"
    rows = build_years([2026, 2027], "rules").rows
    p.write_bytes(("date,name\r\n" + "".join(f"{d.year}/{d.month}/{d.day},{n}\r\n" for d, n in rows.items()))
                  .encode("cp932"))
    assert read_holidays_csv(p) == rows
    assert not Calendar.load(p).is_business_day("2026-01-12")
    res = ensure_calendar(p, [2026, 2027], source="rules")
    assert res.rewritten and has_bom(p) and "2026-01-12" in p.read_text(encoding="utf-8-sig")
