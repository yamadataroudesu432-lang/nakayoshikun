"""期間別の成績（stoppred/gui/stats.py）と、予想と結果のカレンダー HTML（stoppred/gui/calendar_page.py）。"""
import json
from datetime import date
from pathlib import Path

import pytest

from conftest import ROOT
from stoppred.gui import calendar_page as C
from stoppred.gui import state as S
from stoppred.gui import stats as T

HEAD = "date,trade_date,direction,rank,code,name,conditions,confidence,r,hit_rate,pts_session,reference,mark,return,pnl_100,reached\n"


def _w(p: Path, text: str = "") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "config").mkdir(parents=True)
    (root / "strategies").mkdir()
    for name in ("holidays.csv", "gui.toml"):
        (root / "config" / name).write_bytes((ROOT / "config" / name).read_bytes())
    for p in (ROOT / "strategies").glob("*.toml"):
        (root / "strategies" / p.name).write_bytes(p.read_bytes())
    return root


def _history(root: Path, rows: list[str], strategy="stop_next_day") -> Path:
    return _w(T.history_csv(root, strategy), HEAD + "\n".join(rows) + "\n")


def test_period_stats_marks_profit_and_triangle(repo):
    _history(repo, [
        "2026-12-10,2026-12-09,up,1,7001,A,①,◎,1,0.5,,False,◎,0.20,100,True",
        "2026-12-10,2026-12-09,up,2,7002,B,④,△,0.1,0.1,,False,△,-0.05,-50,False",   # 的中列の△
        "2026-12-10,2026-12-09,down,1,7003,C,②,△,0.3,0.2,,False,〇,-0.04,40,False",   # S安で下げ → +4%
        "2026-12-01,2026-11-30,up,1,7004,D,①,○,1,0.5,,False,☆,0.10,100,True",
        "2026-12-10,2026-12-09,up,3,7005,E,④,△,0.1,0.1,,False,－,,,False",           # 結果なしは数えない
        "2026-01-05,2026-01-02,up,1,7006,F,①,◎,1,0.5,,False,×,-0.10,-100,False",
    ])
    _, recs = T.records(repo, "stop_next_day")
    assert len(recs) == 5
    week, month, year = T.period_stats(recs, date(2026, 12, 12), ["◎", "☆", "〇", "△", "×"])
    assert (week.label, week.n, month.n, year.n) == ("1週間", 3, 4, 5)
    assert week.rates == {"◎": 1 / 3, "☆": 0, "〇": 1 / 3, "△": 1 / 3, "×": 0}   # 確度の△は関係ない
    assert week.profit_pct == pytest.approx((20 - 5 + 4) / 3)
    assert month.rates["☆"] == 0.25
    assert T.fmt_rate(week.rates["◎"]) == "33%" and T.fmt_profit(week.profit_pct) == "+6.33%"
    empty = T.period_stats([], date(2026, 12, 12))[0]
    assert empty.n == 0 and empty.profit_pct is None and T.fmt_rate(empty.rates["◎"]) == "－"


def test_records_are_cached_until_file_changes(repo):
    p = _history(repo, ["2026-12-10,,up,1,7001,A,①,◎,1,0.5,,False,◎,0.2,100,True"])
    sig1, r1 = T.records(repo, "stop_next_day")
    sig2, r2 = T.records(repo, "stop_next_day")
    assert sig1 == sig2 and r1 is r2                                 # 読み直していない
    p.write_text(p.read_text(encoding="utf-8") + "2026-12-11,,up,1,7002,B,①,◎,1,0.5,,False,×,-0.1,-10,False\n",
                 encoding="utf-8")
    sig3, r3 = T.records(repo, "stop_next_day")
    assert sig3 != sig1 and len(r3) == 2
    assert T.records(repo, "hold_1week") == (None, [])


def test_show_stats_setting_persists_in_local_toml(repo):
    assert S.gui_config(repo).get("show_stats") is True                # gui.toml の既定
    T.save_local(repo, show_stats=False)
    assert S.gui_config(repo)["show_stats"] is False
    T.save_local(repo, other=["a/b", 'x"y'])                           # ほかの項目は残る
    cfg = S.gui_config(repo)
    assert cfg["show_stats"] is False and cfg["other"] == ["a/b", 'x"y']


def test_image_kind():
    assert C.image_kind("提供スペース_予想_20261210.png") == "pred"
    assert C.image_kind("提供スペース_的中記録_20261210.png") == "res"
    assert C.image_kind("judge_2026-12-10.png") == "res"
    assert C.image_kind("chart.png") == "other"


def test_calendar_page_builds_and_skips_when_unchanged(repo):
    d = repo / "out" / "2026-12-10" / "stop_next_day"
    _w(d / "judge.json", json.dumps({"stop_high": [{"rank": 1, "code": "7001", "name": "銘柄<A>",
                                                    "confidence": "◎", "mark": "◎", "return": 0.2}],
                                     "stop_low": []}, ensure_ascii=False))
    _w(repo / "out" / "2026-12-11" / "stop_next_day" / "predict.json",
       json.dumps({"stop_high": [{"rank": 1, "code": "7002", "name": "B", "confidence": "△"}], "stop_low": []}))
    ext = repo / "imgs"
    _w(ext / "提供スペース_予想_20261210.png", "x")
    _w(ext / "提供スペース_的中記録_20261210.png", "x")
    _w(ext / "提供スペース_予想_20261209.png", "x")                   # out に無い日も画像だけで出る
    (repo / "config" / "gui.toml").write_text('image_dirs = ["imgs"]\n', encoding="utf-8")
    _history(repo, ["2026-12-10,,up,1,7001,A,①,◎,1,0.5,,False,◎,0.2,100,True"])

    page, wrote = C.build(repo, today=date(2026, 12, 12))
    assert wrote and page == repo / "out" / "calendar" / "index.html"
    html = page.read_text(encoding="utf-8")
    blob = html.split("const DATA = ", 1)[1].split(";\n", 1)[0]
    data = json.loads(blob.replace("<\\/", "</"))
    day = data["days"]["2026-12-10"]
    assert [x["name"] for x in day["img"]["pred"]] == ["提供スペース_予想_20261210.png"]
    assert [x["name"] for x in day["img"]["res"]] == ["提供スペース_的中記録_20261210.png"]
    assert day["img"]["pred"][0]["src"].startswith("file:")
    s = day["s"]["stop_next_day"]
    assert s["judged"] and s["picks"][0][:3] == ["S高", 1, "7001"] and s["picks"][0][6] == 20.0
    assert s["stat"]["n"] == 1
    assert data["days"]["2026-12-11"]["s"]["stop_next_day"]["judged"] is False
    assert "2026-12-09" in data["days"]
    assert data["periods"]["stop_next_day"][0]["rates"]["◎"] == 1.0
    assert "<script>" in html and "/*DATA*/" not in html

    assert C.build(repo, today=date(2026, 12, 12)) == (page, False)      # 何も変わっていなければ書かない
    _w(ext / "提供スペース_的中記録_20261211.png", "x")
    assert C.build(repo, today=date(2026, 12, 12))[1] is True             # 新しい結果が来たら作り直す


def test_cli_calendar_html(repo, capsys):
    from stoppred.__main__ import main
    assert main(["calendar-html", "--root", str(repo)]) == 0
    assert "作りました" in capsys.readouterr().out
    assert (repo / "out" / "calendar" / "index.html").exists()


def app_symbols(root):
    from stoppred.core import marks as MK
    return MK.symbols(root)


def _can_open_window() -> bool:
    try:
        import tkinter
        r = tkinter.Tk()
        r.destroy()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.skipif(not _can_open_window(), reason="tkinter か画面（DISPLAY）が無い")
def test_app_stats_bar_and_toggle(repo):
    from stoppred.gui.app import App
    today = S.jst_now().date().isoformat()
    _history(repo, [f"{today},,up,1,7001,A,①,◎,1,0.5,,False,◎,0.2,100,True",
                    f"{today},,up,2,7002,B,④,△,0.1,0.1,,False,×,-0.1,-10,False"])
    assert "△" not in app_symbols(repo)                               # 確度の△は記号の並びに入らない
    app = App(repo, today)
    try:
        app.tk.update()
        week = app.stats_cells[0]
        assert week["n"].cget("text") == "2件"
        assert week["profit"].cget("text") == "利益 +5.00%"
        assert week["◎"].cget("text") == "◎50%" and week["×"].cget("text") == "×50%"
        assert app.stats_frame.winfo_manager() == "pack"
        from stoppred.core import marks as MK
        MK.save_rules(repo, [MK.Rule("△", "利益率 < 0")])                  # 記号を足すと帯にも出る
        app._marks_saved()
        assert app.stats_cells[0]["△"].cget("text") == "△0%"             # 既にある記録は書き換えない
        app.show_stats_var.set(False)
        app._stats_toggled()
        assert app.stats_frame.winfo_manager() == ""
        assert S.gui_config(repo)["show_stats"] is False                  # 次に開いたときも出さない
    finally:
        app.tk.destroy()
    app = App(repo, today)
    try:
        app.tk.update()
        assert app.show_stats_var.get() is False and app.stats_frame.winfo_manager() == ""
    finally:
        app.tk.destroy()
