"""予想タイプの一覧・全部流す・答え合わせ（stoppred/ptypes）。"""
from __future__ import annotations

import json
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd
import pytest

from stoppred import ptypes as P

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).parent / "fixtures"


@pytest.fixture
def troot(tmp_path):
    """config と strategies だけ写した作業用のフォルダ（データベースもここに作る）。"""
    r = tmp_path / "app"
    r.mkdir()
    shutil.copytree(ROOT / "config", r / "config")
    shutil.copytree(ROOT / "strategies", r / "strategies")
    shutil.copytree(ROOT / "schemas", r / "schemas")
    shutil.copytree(ROOT / "plugins", r / "plugins")
    for p in (r / "config").glob("*.local.toml"):
        p.unlink()
    # 合成の相場（synth）に本物の JSON（fixtures/jpx_json）を混ぜるので、本物の日足で4本値を作り替えない
    (r / "config" / "control.local.toml").write_text("[substitute]\nquote_today = false\n", encoding="utf-8")
    return r


@pytest.fixture
def traw(troot):
    from synth import make_raw
    raw = make_raw(troot / "data" / "raw" / "2026-12-08", with_result_quote=True)
    for f in (FIX / "jpx_json").glob("*.json"):
        shutil.copy(f, raw)
    return raw


def test_catalog_has_every_row_in_the_users_words():
    cat = P.load_catalog(ROOT)
    short = [t for t in cat["types"] if t.group == "short"]
    long_ = [t for t in cat["types"] if t.group == "long"]
    assert [t.id for t in short] == [str(i) for i in range(1, 17)]
    assert [t.id for t in long_] == [f"L{i}" for i in range(1, 12)]
    assert [g.id for g in cat["genres"]] == [f"G{i}" for i in range(1, 12)]
    t1 = short[0].raw
    assert (t1["title"], t1["period"], t1["aim"], t1["status"]) == (
        "翌日ストップ高・安（現行 v4）", "翌日", "終値でストップに届く", "稼働")
    assert t1["stocks"] == "夜間PTSでストップ値近くまで買われ、代金1,000万円以上ある小型グロース株"
    assert short[14].raw["stocks"] == "25日線から +30% 以上、−20% 以下に離れた銘柄"
    l2 = long_[1].raw
    assert l2["missing"] == "1年より前の株価（月間株式相場表で一部補える）"
    assert l2["idea"] == "過去12か月上がった株はしばらく上がり続けやすい"
    g1 = cat["genres"][0].raw
    assert g1["data"] == "板（気配の厚み）、特別気配、寄り前の気配"
    for t in cat["types"]:
        assert t.raw.get("hit") in ("stop", "ret_pos", "gap", "flat")
        assert t.horizon >= 1
    # 説明の文もそのまま docs に
    doc = (ROOT / "docs" / "予想タイプ一覧.md").read_text(encoding="utf-8")
    assert "12/04→12/07 は続伸6/7・反落4/4。根拠が1日分なので重み0のまま。" in doc
    assert "TDnet の XBRL を毎日貯めれば、半年ほどで業績の推移が作れる。" in doc
    assert "これを使えるようになったら追加して" in doc


def test_on_off_is_saved_and_default_is_all_on(troot):
    m = P.enabled_map(troot)
    assert all(m.values()) and len(m) == 27
    m["4"] = False
    p = P.save_enabled(troot, m)
    assert p.name == "predict_types.local.toml"
    m2 = P.enabled_map(troot)
    assert m2["4"] is False and m2["5"] is True


def test_data_probe_finds_new_data_by_file_name(troot):
    cat = P.load_catalog(troot)
    g1 = cat["genres"][0]
    assert P.readiness(P.DataProbe(troot), g1)[0] == "missing"
    d = troot / "data" / "raw" / "2026-12-10"
    d.mkdir(parents=True)
    (d / "板情報_20261210.csv").write_text("x", encoding="utf-8")
    state, missing = P.readiness(P.DataProbe(troot), g1)
    assert state == "ok" and missing == []


def test_run_all_types_records_picks_and_skips_missing_data(troot, traw):
    from stoppred.ptypes.runner import run_types
    res = run_types("2026-12-08", root=troot)
    st = {r["id"]: r for r in res.rows}
    assert st["1"]["status"] == "ok" and st["1"]["n"] > 0          # 本番と同じ規則
    assert [p["code"] for p in st["5"]["picks"]] == ["285A"]           # 引け後の上方修正・夜間PTSで約定
    assert st["5"]["picks"][0]["direction"] == "up"
    assert [p["code"] for p in st["6"]["picks"]] == ["7006"]           # TOB は横ばい
    assert st["6"]["picks"][0]["direction"] == "flat"
    assert st["14"]["status"] == "no_data" and "日足" in st["14"]["note"]
    assert st["L4"]["status"] == "no_data" and "TOPIX" in st["L4"]["note"]
    assert st["L1"]["status"] == "ok"                                 # JSON の PER・PBR（2銘柄だけ）
    assert "1301" in [p["code"] for p in st["L1"]["picks"]]
    # 同じ日に別のタイプにも選ばれた銘柄
    p285 = st["5"]["picks"][0]
    assert "4" in p285["also"].split("・")
    # 書き出し
    j = json.loads((troot / "out" / "2026-12-08" / "types" / "types.json").read_text(encoding="utf-8"))
    assert len(j["types"]) == 27
    csv = pd.read_csv(troot / "out" / "2026-12-08" / "types" / "picks.csv", encoding="utf-8-sig", dtype=str)
    assert {"タイプ", "コード", "決済日", "同じ日に選んだ別のタイプ"} <= set(csv.columns)
    # 長期は1日1回（2回目は流さない）。JSON も読み直さない
    res2 = run_types("2026-12-08", root=troot)
    st2 = {r["id"]: r for r in res2.rows}
    assert st2["L1"]["status"] == "skipped" and st2["L1"]["n"] == st["L1"]["n"]
    assert not any("JSON を1回読んだ" in n for n in res2.notes)
    assert st2["5"]["status"] == "ok"                                  # 短期は毎回


def test_off_types_are_not_run(troot, traw):
    from stoppred.ptypes.runner import run_types
    m = P.enabled_map(troot)
    m.update({k: False for k in m if k != "5"})
    P.save_enabled(troot, m)
    res = run_types("2026-12-08", root=troot)
    st = {r["id"]: r["status"] for r in res.rows}
    assert st["5"] == "ok" and st["1"] == "off" and st["L1"] == "off"
    assert not any("JSON" in n and "読んだ" in n for n in res.notes)   # 長期が全部オフなら JSON は読まない


def _bars(con, rows):
    con.executemany("INSERT OR REPLACE INTO bars VALUES (?,?,?,?,?,?,?,?,?)", rows)


def test_settle_marks_hits_and_stats(troot, traw):
    from stoppred.ptypes import runner as R
    R.run_types("2026-12-08", root=troot, only=["1", "4", "5", "6"])
    with closing(R.connect(troot)) as con, con:
        picks = pd.read_sql_query("SELECT * FROM ptype_picks", con)
        codes = sorted(set(picks["code"]))
        filler = [(f"9{i:03d}", d, 100, 100, 100, 100, 1, 100, "t") for i in range(310)
                  for d in ("2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11", "2026-12-14")]
        _bars(con, filler)
        rows = []
        for c in codes:
            e = float(picks.loc[picks["code"] == c, "entry_px"].iloc[0])
            for d in ("2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11", "2026-12-14"):
                up = 1.06 if c == "285A" else 1.0
                rows.append((c, d, e * up, e * up, e * up, e * up, 1, 1, "t"))
        _bars(con, rows)
    res = R.judge_types(troot)
    assert res.settled > 0
    with closing(R.connect(troot)) as con:
        r = pd.read_sql_query("SELECT * FROM ptype_results", con)
    hit = r.set_index(["type_id", "code"])["hit"]
    assert hit[("4", "285A")] == 1          # 寄付きが上に窓
    assert hit[("5", "285A")] == 1          # 3営業日後に上
    assert hit[("6", "7006")] == 1          # 動かなかった
    assert hit[("1", "285A")] == 0          # ストップ（13500）には届かず
    s = R.stats(troot)
    row = s[(s["type_id"] == "5") & (s["direction"] == "up")].iloc[0]
    assert row["judged"] == 1 and row["hit_rate"] == 1.0 and row["verdict"] == "検証中"
    assert row["avg_gap"] > 0 and row["gap_fill_rate"] == 0          # 窓・初動系の項目
    s1 = s[(s["type_id"] == "1") & (s["direction"] == "all")].iloc[0]
    assert s1["reach_close"] == 0 and "高" in s1["band_rates"]          # ストップ系の項目・信頼度帯
    assert pd.isna(s1.get("avg_gap"))                                  # 型の違う項目は空
    csv = pd.read_csv(troot / "out" / "types" / "stats.csv", encoding="utf-8-sig")
    assert {"的中率（全期間）", "的中率（直近20回）", "信頼度帯別の的中率", "累計損益（100株・円）", "判定",
            "データ不足で飛ばした日数", "他タイプと重なった割合", "到達率（引け）", "窓埋め率"} <= set(csv.columns)
    from stoppred.ptypes.report import detail
    dt = detail(troot)
    assert set(dt["state"]) == {"答え合わせ済み"}
    r285 = dt[(dt["type_id"] == "5") & (dt["code"] == "285A")].iloc[0]
    assert abs(r285["gain"] - 0.06) < 1e-9 and r285["pnl_100"] > 0


def test_bars_based_types_with_enough_history(troot, traw):
    """日足が貯まれば 14（出来高急増）・15（25日線からの乖離）も流れる。"""
    from stoppred.ptypes import runner as R
    from stoppred.ptypes.bars import ensure
    from stoppred.core.calendar import Calendar
    cal = Calendar.load(troot / "config" / "holidays.csv")
    days = [cal.add_business_days("2026-12-07", -i).isoformat() for i in range(30)][::-1]
    with closing(R.connect(troot)) as con, con:
        ensure(con)
        rows = []
        for i in range(1300, 1650):
            for d in days:
                rows.append((str(i), d, 1000, 1000, 1000, 1000, 1000, 1e8, "t"))
        _bars(con, rows)
        # 1301: 今日の代金が平常の6倍
        _bars(con, [("1301", days[-1], 1000, 1000, 1000, 1000, 1000, 6e8, "t")])
    from synth import make_raw  # noqa: F401  （traw で入力はある）
    res = R.run_types("2026-12-08", root=troot, only=["14", "15"])
    st = {r["id"]: r for r in res.rows}
    assert st["14"]["status"] == "ok" and st["15"]["status"] == "ok"


def test_cli_list_and_data(troot, capsys):
    from stoppred.__main__ import main
    assert main(["types", "list", "--root", str(troot)]) == 0
    out = capsys.readouterr().out
    assert "翌日ストップ高・安（現行 v4）" in out and "L11" in out
    assert main(["types", "data", "--root", str(troot)]) == 0
    assert "板・注文フロー" in capsys.readouterr().out


def test_judge_records_labels_into_bars(troot, monkeypatch):
    from stoppred.ptypes import runner as R
    monkeypatch.setenv("NAKAYOSHI_STORE", "1")
    with closing(R.connect(troot)):
        pass
    lab = pd.DataFrame({"code": ["1301"], "trade_date": [pd.Timestamp("2026-12-08")], "prev_close": [100.0],
                        "open": [101.0], "high": [105.0], "low": [99.0], "close": [104.0]})
    R.record_labels(troot, lab)
    with closing(sqlite3.connect(troot / "data" / "store" / "nakayoshi.sqlite")) as con:
        assert con.execute("SELECT close FROM bars WHERE code='1301' AND date='2026-12-08'").fetchone()[0] == 104.0


def test_buttons_run_all_types_after_predict(troot):
    """メイン画面の「予想する」「朝の処理」のあとに全タイプ、「夜の処理」のあとに答え合わせ。試しに流すときは流さない。"""
    from datetime import date
    from stoppred.gui import state as S
    d = date(2026, 12, 8)
    cal = S.load_calendar(troot)
    p = S.build_job("predict", d, "stop_next_day", S.Options(), root=troot, cal=cal)
    assert [s.args[:2] for s in p] == [("predict", "--date"), ("types", "run")]
    m = S.build_job("morning", d, "stop_next_day", S.Options(), root=troot, cal=cal)
    assert m[-1].args == ("types", "run", "--date", "2026-12-08")
    e = S.build_job("evening", d, "stop_next_day", S.Options(), root=troot, cal=cal)
    assert e[-1].args == ("types", "judge")
    assert all(s.args[0] != "types" for s in S.build_job("predict", d, "stop_next_day", S.Options(dry_run=True),
                                                           root=troot, cal=cal))
    cfg = troot / "config" / "predict_types.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8").replace("every_predict = true", "every_predict = false"),
                   encoding="utf-8")
    assert len(S.build_job("predict", d, "stop_next_day", S.Options(), root=troot, cal=cal)) == 1


def _can_open_window() -> bool:
    try:
        import tkinter
        r = tkinter.Tk()
        r.destroy()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.skipif(not _can_open_window(), reason="tkinter か画面（DISPLAY）が無い")
def test_types_window_lists_toggles_and_shows_admin_data(troot, traw):
    import tkinter as tk
    from stoppred.gui.types_window import TypesWindow
    from stoppred.ptypes.runner import run_types
    run_types("2026-12-08", root=troot, only=["1", "5", "6"])
    r = tk.Tk()
    r.withdraw()
    jobs = []
    try:
        w = TypesWindow(r, troot, run_job=jobs.append)
        w.w.update()
        assert len(w.t_types.get_children()) == 27 and len(w.t_genres.get_children()) == 11
        assert w.t_types.item("L11", "values")[2] == "季節性"
        assert len(w.t_sum.get_children()) >= 27 and len(w.t_det.get_children()) > 0
        w.t_types.selection_set(["4"])
        w._toggle()                                      # 押したらすぐ保存される
        assert P.enabled_map(troot)["4"] is False
        w._job("types_run")
        assert jobs == ["types_run"]
    finally:
        r.destroy()


@pytest.mark.skipif(not _can_open_window(), reason="tkinter か画面（DISPLAY）が無い")
def test_types_window_on_off_buttons_save_and_survive_reopen(troot, traw):
    """オン・オフ・全部オン・全部オフ: 押すとすぐ保存され、開き直しても残り、予想のときもそのとおりに流す。"""
    import tkinter as tk
    from stoppred.gui.types_window import ON_TEXT, TypesWindow
    from stoppred.ptypes.runner import run_types

    def shown(w):
        return {i: w.t_types.item(i, "values")[0] for i in w.t_types.get_children()}
    r = tk.Tk()
    r.withdraw()
    try:
        w = TypesWindow(r, troot)
        w.w.update()
        assert set(shown(w).values()) == {ON_TEXT[True]}
        w.t_types.selection_set(["2", "L3"])
        w._set_selected(False)                            # 選んだタイプをオフ
        assert shown(w)["2"] == shown(w)["L3"] == ON_TEXT[False] and shown(w)["1"] == ON_TEXT[True]
        assert P.enabled_map(troot)["2"] is False and P.enabled_map(troot)["L3"] is False  # 保存を押さなくても残る
        w._set_selected(False)                            # もう一度オフでもオンには戻らない
        assert P.enabled_map(troot)["2"] is False
        w._all(False)                                     # 全部オフ
        assert set(shown(w).values()) == {ON_TEXT[False]} and not any(P.enabled_map(troot).values())
        w._all(True)                                      # 全部オン
        assert set(shown(w).values()) == {ON_TEXT[True]} and all(P.enabled_map(troot).values())
        assert "27 タイプをオンにしました" in w.note.cget("text") and not w.t_types.selection()
        w.t_types.selection_set(["15"])
        w._set_selected(False)
        w.w.destroy()
        w2 = TypesWindow(r, troot)                        # 開き直す
        w2.w.update()
        assert shown(w2)["15"] == ON_TEXT[False] and shown(w2)["14"] == ON_TEXT[True]
        assert "off" in w2.t_types.item("15", "tags")
        w2._all(True)
        w2._all(True)
        assert "もう全部オンでした" in w2.note.cget("text")
        w2.t_types.selection_set(["2"])
        w2._set_selected(False)
    finally:
        r.destroy()
    st = {x["id"]: x["status"] for x in run_types("2026-12-08", root=troot, only=["2", "15"]).rows}
    assert st["2"] == "off" and st["15"] != "off"


def test_uses_tables_that_predict_saved_without_rereading(troot, monkeypatch):
    """予想（predict）がデータベースに入れた表をそのまま使い、入力ファイルは読み直さない。"""
    monkeypatch.setenv("NAKAYOSHI_STORE", "1")
    from synth import make_raw
    traw = make_raw(troot / "data" / "raw" / "2026-12-08", with_result_quote=True)
    from stoppred.api import run_predict
    from stoppred.ptypes import runner as R
    res = run_predict("2026-12-08", "stop_next_day", traw, root=troot, history_dir=troot / "hist")
    assert res.exit_code in (0, 4)
    import stoppred.features as F

    def boom(*a, **k):
        raise AssertionError("入力を読み直した")
    monkeypatch.setattr(F, "build", boom)
    out = R.run_types("2026-12-08", root=troot, only=["1", "5"])
    assert any("ファイルは読み直していない" in n for n in out.notes)
    st = {r["id"]: r for r in out.rows}
    assert "predict.json をそのまま記録" in st["1"]["note"]
    # 本番の予想と同じ銘柄・同じ順
    pj = json.loads((troot / "out" / "2026-12-08" / "stop_next_day" / "predict.json").read_text(encoding="utf-8"))
    assert [p["code"] for p in st["1"]["picks"] if p["direction"] == "up"] == [r["code"] for r in pj["stop_high"]]
    # 予想信頼度（%）が predict.json に並ぶ（到達率見積りを %）
    r0 = pj["stop_high"][0]
    assert r0["confidence_pct"] == round(r0["hit_rate"] * 100, 1)
