"""オリジナルの的中記号（stoppred/core/marks.py）と、その設定ウィンドウ・答え合わせ・成績への反映。"""
import json
from datetime import date, datetime, timezone

import pandas as pd
import pytest

from conftest import ROOT
from stoppred import api
from stoppred.core import marks as MK
from stoppred.evaluate.judge import history_path, run_judge
from stoppred.gui import stats as T

ROW = {"direction": "up", "return": 0.12, "prev_close": 100, "open": 103, "high": 118, "low": 99, "close": 112,
       "stop": 130, "mark": "〇", "confidence": "○", "rank": 3, "pnl_100": 1200}


@pytest.mark.parametrize("formula,expected", [
    ("AND(ABS(騰落率) < 1, NOT(ストップ到達))", False),
    ("=利益率>=10", True),
    ('既定記号="〇" AND 利益率 > -2', True),
    ("IF(S高, 高値率>=15, 安値率<=-15)", True),
    ("騰落率 ＞ ５%", True),                                  # 全角でも書ける
    ('確度<>"△"', True),
    ('OR(既定記号="◎", 既定記号="☆")', False),
    ("AND(順位<=3, 始値率>2, 損益>0)", True),
    ("終値 >= ストップ値段", False),
])
def test_formula(formula, expected):
    assert MK.evaluate(MK.compile_formula(formula), MK.row_values(ROW)) is expected


@pytest.mark.parametrize("bad", ['__import__("os")', "().__class__", "open(1)", "知らない項目 > 1", "AND(", ""])
def test_formula_rejects_unsafe_or_broken(bad):
    with pytest.raises(MK.MarkFormulaError):
        MK.compile_formula(bad)


def test_missing_values_do_not_match():
    v = MK.row_values({"direction": "down", "mark": "×", "stop": 80})
    assert MK.evaluate(MK.compile_formula("騰落率 < 5"), v) is False
    assert MK.row_values({**ROW, "direction": "down"})["利益率"] == pytest.approx(-12)


def test_rules_save_load_order_and_symbols(tmp_path):
    (tmp_path / "config").mkdir()
    rules = [MK.Rule("φ", "利益率 >= 10", "大勝ち"), MK.Rule("⁉", "騰落率 < 0", "逆", enabled=False),
             MK.Rule("△", 'AND(ABS(騰落率) < 1, 既定記号="×")', '"引き分け"')]
    MK.save_rules(tmp_path, rules)
    assert MK.load_rules(tmp_path) == rules
    assert MK.symbols(tmp_path) == ["◎", "☆", "〇", "×", "φ", "△"]       # 使わないものは出さない
    rows = [ROW, {**ROW, "return": 0.005, "mark": "×"}, {**ROW, "mark": "－"}]
    assert MK.apply(rows, rules) == ["φ", "△", ""]                          # 上から順・結果なしは付けない
    with pytest.raises(MK.MarkFormulaError):
        MK.save_rules(tmp_path, [MK.Rule("■", "AND(")])
    assert MK.load_rules(ROOT) and not any(r.enabled for r in MK.load_rules(ROOT))   # 配布の見本は切


NOW = datetime(2026, 12, 8, 7, 0, tzinfo=timezone.utc)


def test_judge_writes_custom_mark_without_touching_mark(synth_raw, tmp_path, monkeypatch):
    monkeypatch.setattr(MK, "load_rules", lambda root: [MK.Rule("●", "利益率 > 0"), MK.Rule("◇", "利益率 <= 0")])
    out, hist = tmp_path / "out", tmp_path / "hist"
    api.run_predict("2026-12-08", raw_dir=synth_raw, out_root=out, history_dir=hist, now=NOW)
    run_judge("2026-12-08", raw_dir=synth_raw, out_root=out, history_dir=hist, now=NOW)
    j = json.loads((out / "2026-12-08" / "stop_next_day" / "judge.json").read_text(encoding="utf-8"))
    picks = [p for p in j["stop_high"] + j["stop_low"] if p["mark"] != "－"]
    assert picks and all(p["custom_mark"] in ("●", "◇") for p in picks)
    assert all(p["mark"] in ("◎", "☆", "〇", "×") for p in picks)            # 決まった記号はそのまま
    h = pd.read_csv(history_path("stop_next_day", history_dir=hist), dtype=str, keep_default_na=False)
    assert set(h.loc[h["mark"] != "－", "custom_mark"]) <= {"●", "◇"}

    # 記号の設定を変えたら、過去の答え合わせにも当て直せる（決まった記号は変えない）
    from stoppred.evaluate.judge import reapply_custom_marks
    monkeypatch.setattr(MK, "load_rules", lambda root: [MK.Rule("γ", "S高")])
    n = reapply_custom_marks(tmp_path, "stop_next_day", history_dir=hist)
    assert n == 20
    j2 = json.loads((out / "2026-12-08" / "stop_next_day" / "judge.json").read_text(encoding="utf-8"))
    assert {p["custom_mark"] for p in j2["stop_high"] if p["mark"] != "－"} == {"γ"}
    assert {p["custom_mark"] for p in j2["stop_low"]} == {""}
    assert [p["mark"] for p in j2["stop_high"]] == [p["mark"] for p in j["stop_high"]]
    h2 = pd.read_csv(history_path("stop_next_day", history_dir=hist), dtype=str, keep_default_na=False)
    assert set(h2.loc[(h2["direction"] == "up") & (h2["mark"] != "－"), "custom_mark"]) == {"γ"}


def test_stats_count_custom_marks(tmp_path):
    p = T.history_csv(tmp_path, "stop_next_day")
    p.parent.mkdir(parents=True)
    p.write_text("date,direction,mark,return,confidence,custom_mark\n"
                 "2026-12-10,up,◎,0.2,◎,\n2026-12-10,up,×,-0.005,△,△\n2026-12-10,up,×,-0.1,○,\n", encoding="utf-8")
    _, recs = T.records(tmp_path, "stop_next_day")
    week = T.period_stats(recs, date(2026, 12, 12), ["◎", "☆", "〇", "×", "△"])[0]
    assert week.rates == {"◎": 1 / 3, "☆": 0, "〇": 0, "×": 1 / 3, "△": 1 / 3}


def _can_open_window() -> bool:
    try:
        import tkinter
        r = tkinter.Tk()
        r.destroy()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.skipif(not _can_open_window(), reason="tkinter か画面（DISPLAY）が無い")
def test_marks_dialog(tmp_path):
    import tkinter as tk
    from stoppred.gui.marks_dialog import MarksDialog
    (tmp_path / "config").mkdir()
    d = tmp_path / "out" / "2026-12-10" / "stop_next_day"
    d.mkdir(parents=True)
    (d / "judge.json").write_text(json.dumps({"stop_high": [ROW, {**ROW, "return": -0.03, "mark": "×"}],
                                              "stop_low": []}), encoding="utf-8")
    saved = []
    root = tk.Tk()
    try:
        dlg = MarksDialog(root, tmp_path, on_saved=lambda: saved.append(1))
        dlg.sym_var.set("β")
        dlg.formula_var.set("利益率 > 0")
        dlg.test()
        assert "2 件のうち 1 件" in dlg.test_lbl.cget("text")
        dlg.add()
        dlg.sym_var.set("■")
        dlg.formula_var.set("AND(")
        dlg.test()
        assert dlg.test_lbl.cget("text").startswith("✗")
        dlg.formula_entry.delete(0, "end")
        dlg.func_cb.current(4)                                          # ABS(
        dlg._insert_func()
        assert dlg.formula_var.get() == "ABS()"
        dlg.var_cb.current(0)
        dlg._insert_var()
        assert dlg.formula_var.get() == "ABS(騰落率)"
        assert dlg.save() and saved == [1]
        assert [r.symbol for r in MK.load_rules(tmp_path)] == ["β"]
        dlg.close()
    finally:
        root.destroy()
