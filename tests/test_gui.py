"""メイン画面（stoppred/gui）。中身を集める state.py は tkinter なしで確かめる。
画面そのものは tkinter と画面（DISPLAY）があるときだけ、開いて閉じられるかを確かめる。"""
import json
import os
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

from conftest import ROOT
from stoppred.gui import state as S


def _w(p: Path, text: str = "") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def _pred(code="7001", ref=False, **kw):
    return {"rank": 1, "code": code, "name": f"銘柄{code}" + ("（参考）" if ref else ""), "base": 2303.5,
            "stop": 2803.5, "pts": 2500.0, "pts_value": 63704980.0, "r": 0.9, "conditions": "①③",
            "confidence": "◎", "hit_rate": 0.53, "material": "", "sector": "電気機器", "reference": ref,
            "reason": "", **kw}


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "config").mkdir(parents=True)
    (root / "strategies").mkdir()
    for name in ("holidays.csv", "setup.toml", "sources.toml", "source_info.toml"):
        (root / "config" / name).write_bytes((ROOT / "config" / name).read_bytes())
    for p in (ROOT / "strategies").glob("*.toml"):
        (root / "strategies" / p.name).write_bytes(p.read_bytes())
    return root


# ---------------------------------------------------------------------------
# 営業日
# ---------------------------------------------------------------------------
def test_default_target_is_today_or_next_business_day(repo):
    cal = S.load_calendar(repo)
    jst = S.JST
    assert S.default_target(cal, datetime(2026, 12, 11, 0, 30, tzinfo=jst)) == date(2026, 12, 11)   # 金
    assert S.default_target(cal, datetime(2026, 12, 12, 9, 0, tzinfo=jst)) == date(2026, 12, 14)    # 土→月
    assert S.default_target(cal, datetime(2026, 12, 31, 9, 0, tzinfo=jst)) == date(2027, 1, 4)      # 年末年始
    # 大引け（15:30）より後は翌営業日を予想する（12/14 月の夜に開いたら 12/15 火）
    assert S.default_target(cal, datetime(2026, 12, 14, 15, 29, tzinfo=jst)) == date(2026, 12, 14)
    assert S.default_target(cal, datetime(2026, 12, 14, 15, 30, tzinfo=jst)) == date(2026, 12, 15)
    assert S.default_target(cal, datetime(2026, 12, 14, 20, 0, tzinfo=jst)) == date(2026, 12, 15)
    assert S.default_target(cal, datetime(2026, 12, 11, 18, 0, tzinfo=jst)) == date(2026, 12, 14)   # 金の夜→月
    assert S.default_target(cal, datetime(2026, 12, 30, 16, 0, tzinfo=jst)) == date(2027, 1, 4)     # 大納会の夜→大発会
    # 設定で切り替え: いつも今日（前の決め方）・いつも翌営業日・切り替える時刻
    assert S.default_target(cal, datetime(2026, 12, 14, 20, 0, tzinfo=jst), {"mode": "today"}) == date(2026, 12, 14)
    assert S.default_target(cal, datetime(2026, 12, 14, 7, 0, tzinfo=jst), {"mode": "next"}) == date(2026, 12, 15)
    assert S.default_target(cal, datetime(2026, 12, 14, 12, 0, tzinfo=jst),
                            {"mode": "auto", "switch_at": "11:30"}) == date(2026, 12, 15)
    # 答え合わせは、まだ来ていない日なら直前の営業日
    now = datetime(2026, 12, 14, 20, 0, tzinfo=jst)
    assert S.judge_date(cal, date(2026, 12, 15), now) == date(2026, 12, 14)
    assert S.judge_date(cal, date(2026, 12, 14), now) == date(2026, 12, 14)
    assert S.judge_date(cal, date(2026, 12, 14), datetime(2026, 12, 13, 20, 0, tzinfo=jst)) == date(2026, 12, 11)  # 日曜→金
    assert S.shift_business_day(cal, date(2026, 12, 11), 1) == date(2026, 12, 14)
    assert S.shift_business_day(cal, date(2026, 12, 14), -1) == date(2026, 12, 11)
    assert S.calendar_note(cal, date(2026, 12, 12)) == "土日（休場）"
    assert "カレンダーに無い" in S.calendar_note(cal, date(2031, 6, 2))


def test_calendar_is_read_fresh_and_missing_is_weekdays_only(repo):
    (repo / "config" / "holidays.csv").unlink()
    assert S.load_calendar(repo) is None
    assert S.is_business_day(None, date(2026, 12, 31))          # カレンダーが無いときは土日だけで判定
    assert not S.is_business_day(None, date(2026, 12, 12))


# ---------------------------------------------------------------------------
# 入力・出力の状態と日付の一覧
# ---------------------------------------------------------------------------
def test_states_and_date_list(repo):
    raw = repo / "data" / "raw"
    _w(raw / "2026-12-10" / "jax_JAX_全銘柄_ナイト.csv", "x")
    _w(raw / "2026-12-10" / "collect.json", json.dumps({"collected_at": "2026-12-10T06:00:40", "manifests": [{}],
                                                        "missing_required": ["pts_night"]}))
    _w(raw / "2026-12-09" / "a.csv", "x")                                    # 置いたばかり（まだ読まない）
    o = repo / "out"
    d10 = o / "2026-12-10" / "stop_next_day"
    _w(d10 / "predict.json", json.dumps({"exit_code": 0, "stop_high": [_pred()], "stop_low": []}))
    _w(d10 / "_DONE")
    _w(d10 / "judge.json", json.dumps({"stop_high": [_pred(mark="☆", **{"return": 0.05})], "stop_low": [],
                                       "summary": {"stop_high": {"n": 1, "marks": {"◎": 0, "☆": 1, "〇": 0, "×": 0},
                                                                 "reach_rate": 1.0, "direction_rate": 1.0}}}))
    _w(d10 / "_JUDGED")
    _w(d10 / "status.json", json.dumps({"kind": "judge", "exit_code": 0, "ok": True}))
    d09 = o / "2026-12-09" / "stop_next_day"
    _w(d09 / "status.json", json.dumps({"kind": "predict", "exit_code": 1, "ok": False,
                                        "error": {"exit_code": 1, "message": "[pts_night] 必須ファイルがありません"}}))
    d08 = o / "2026-12-08" / "stop_next_day"
    _w(d08 / "predict.json", json.dumps({"exit_code": 4, "stop_high": [], "stop_low": []}))
    _w(d08 / "_DONE")
    _w(d08 / "status.json", json.dumps({"kind": "judge", "exit_code": 1, "ok": False,
                                        "error": {"exit_code": 1, "message": "4本値がありません"}}))
    _w(o / "2026-12-07" / "not-a-strategy.txt")
    _w(o / "daily.log")

    rows = S.list_dates(repo, "stop_next_day", extra=(date(2026, 12, 11),))
    got = {r.day.isoformat(): (r.raw, r.predict, r.judge) for r in rows}
    assert [r.day for r in rows] == sorted((r.day for r in rows), reverse=True)
    assert got["2026-12-11"] == ("", "", "")
    assert got["2026-12-10"] == ("✓", "✓", "✓")
    assert got["2026-12-09"] == ("…", "✗1", "")
    assert got["2026-12-08"] == ("", "⚠4", "✗1")
    assert got["2026-12-07"] == ("", "", "")

    rs = S.raw_state(repo, date(2026, 12, 10))
    assert rs.ready and rs.n_files == 1 and rs.collect["missing_required"] == ["pts_night"]
    os_ = S.out_state(repo, date(2026, 12, 9), "stop_next_day")
    assert os_.last_error == ("predict", 1, "[pts_night] 必須ファイルがありません")
    o10 = S.out_state(repo, date(2026, 12, 10), "stop_next_day")
    assert o10.done and o10.judged and o10.last_error is None
    rows, judged = S.view_rows(o10)
    assert judged and rows[0]["direction"] == "up" and rows[0]["mark"] == "☆"
    assert S.remark(rows[0]) == "一時S高（2,803.5円）"
    assert S.summary_text(o10.judge) == ["S高 ◎0 ☆1 〇0 ×0（到達 100%・方向 100%）"]


def test_view_rows_uses_predict_until_judged(repo):
    d = repo / "out" / "2026-12-11" / "stop_next_day"
    _w(d / "predict.json", json.dumps({"stop_high": [_pred("1301")], "stop_low": [_pred("1302", ref=True)]}))
    rows, judged = S.view_rows(S.out_state(repo, date(2026, 12, 11), "stop_next_day"))
    assert not judged and [r["direction"] for r in rows] == ["up", "down"]
    assert S.display_name(rows[1]) == "銘柄1302（参考）"                   # predict が付けた（参考）を重ねない
    assert S.display_name({"name": "カンロ", "reference": True}) == "カンロ（参考）"


def test_formatters():
    assert S.fmt_price(2303.5) == "2,303.5"
    assert S.fmt_price(3240.0) == "3,240"
    assert S.fmt_price(None) == "" and S.fmt_price(float("nan")) == ""
    assert S.fmt_pct(0.0122) == "+1.22%"
    assert S.fmt_pct(-0.0766) == "-7.66%"
    assert S.fmt_pct(0.0) == "0.00%"
    assert S.fmt_man(63704980.0) == "6,370万円"
    assert S.remark({"mark": "◎", "direction": "up", "stop": 100}) == ""
    assert S.remark({"mark": "☆", "direction": "down", "stop": 1300.0}) == "一時S安（1,300円）"
    assert S.exit_text(4).startswith("条件該当が10未満")
    assert S.exit_text(99).startswith("想定外")


# ---------------------------------------------------------------------------
# ボタンで流すコマンド
# ---------------------------------------------------------------------------
def test_build_job_matches_daily_scripts(repo, monkeypatch):
    monkeypatch.delenv("STRATEGIES", raising=False)
    cal = S.load_calendar(repo)
    d = date(2026, 12, 8)
    o = S.Options()
    m = S.build_job("morning", d, "stop_next_day", o, root=repo, cal=cal)
    assert [s.args for s in m] == [
        ("calendar", "--quiet"),
        ("collect", "--date", "2026-12-08"),
        ("predict", "--date", "2026-12-08", "--strategy", "stop_next_day"),
        ("predict", "--date", "2026-12-08", "--strategy", "hold_1week"),
        ("predict", "--date", "2026-12-08", "--strategy", "long_term"),
    ]
    e = S.build_job("evening", d, "stop_next_day", o, root=repo, cal=cal)
    assert e[0].args == ("collect", "--date", "2026-12-08", "--for", "judge")
    assert e[1].args == ("judge", "--date", "2026-12-08", "--strategy", "stop_next_day", "--skip-missing")
    assert len(e) == 4

    o = S.Options(dry_run=True, strict=True, wait_min=30, force=True)
    assert S.build_job("collect", d, "stop_next_day", o, root=repo, cal=cal)[0].args == \
        ("collect", "--date", "2026-12-08", "--wait-min", "30", "--force", "--dry-run")
    assert S.build_job("predict", d, "stop_next_day", o, root=repo, cal=cal)[0].args == \
        ("predict", "--date", "2026-12-08", "--strategy", "stop_next_day", "--strict", "--dry-run")
    # 1週間保有は「表示している日の予想」を5営業日目の日付で答え合わせする
    j = S.build_job("judge", d, "hold_1week", S.Options(), root=repo, cal=cal)[0]
    assert j.args == ("judge", "--date", "2026-12-14", "--strategy", "hold_1week")
    assert "2026-12-14 の終値" in j.label
    cl = S.build_job("check_layout", d, "stop_next_day", S.Options(), root=repo, cal=cal)[0]
    assert cl.args[:3] == ("check-layout", "--raw", str(repo / "data" / "raw" / "2026-12-08"))
    assert S.build_job("setup", d, "x", S.Options(), root=repo)[0].args == ("setup", "--no-open")   # もう1枚開かない
    assert S.build_job("unschedule", d, "x", S.Options(), root=repo)[0].args == ("setup", "--unschedule")
    for kind in S.JOB_TITLES:
        assert S.build_job(kind, d, "stop_next_day", S.Options(), root=repo, cal=cal)
    with pytest.raises(ValueError):
        S.build_job("nope", d, "stop_next_day", S.Options(), root=repo)

    monkeypatch.setenv("STRATEGIES", "stop_next_day unknown")
    assert S.daily_strategies(repo) == ["stop_next_day"]


def test_build_job_judge_on_next_business_day(repo, monkeypatch):
    """大引け後に翌営業日（12/15）を表示していても、夜の答え合わせは相場が終わった 12/14 の分で流す。予想は 12/15。"""
    monkeypatch.delenv("STRATEGIES", raising=False)
    monkeypatch.setattr(S, "jst_now", lambda: datetime(2026, 12, 14, 20, 0, tzinfo=S.JST))
    cal = S.load_calendar(repo)
    d = date(2026, 12, 15)
    e = S.build_job("evening", d, "stop_next_day", S.Options(), root=repo, cal=cal)
    assert e[0].args == ("collect", "--date", "2026-12-14", "--for", "judge")
    assert e[1].args == ("judge", "--date", "2026-12-14", "--strategy", "stop_next_day", "--skip-missing")
    assert "2026-12-14 の分" in e[1].label
    j = S.build_job("judge", d, "stop_next_day", S.Options(), root=repo, cal=cal)[0]
    assert j.args == ("judge", "--date", "2026-12-14", "--strategy", "stop_next_day")
    assert S.build_job("factcheck", d, "stop_next_day", S.Options(), root=repo, cal=cal)[0].args[:3] == \
        ("factcheck", "--date", "2026-12-14")
    p = S.build_job("predict", d, "stop_next_day", S.Options(), root=repo, cal=cal)[0]
    assert p.args[:3] == ("predict", "--date", "2026-12-15")
    m = S.build_job("morning", d, "stop_next_day", S.Options(), root=repo, cal=cal)
    assert m[1].args == ("collect", "--date", "2026-12-15")


def test_build_job_allow_missing(repo):
    cal = S.load_calendar(repo)
    d = date(2026, 12, 8)
    o = S.Options(allow_missing=True, strict=True)              # 一緒には使えないので代用を優先する
    st = S.build_job("predict", d, "stop_next_day", o, root=repo, cal=cal)[0]
    assert st.args == ("predict", "--date", "2026-12-08", "--strategy", "stop_next_day", "--allow-missing")
    assert "代用" in st.label
    m = S.build_job("morning", d, "stop_next_day", S.Options(allow_missing=True), root=repo, cal=cal)
    assert all("--allow-missing" in s.args for s in m if s.args[0] == "predict")
    assert not any("--allow-missing" in s.args for s in m if s.args[0] != "predict")


def test_help_covers_every_widget():
    """画面に付けた説明（self.tip の key・ボタンの btn.<kind>・列の col./lcol.）が state.HELP に全部ある。"""
    pytest.importorskip("tkinter")                   # 後で stoppred.gui.app を読む（KI-01）
    import re
    src = (ROOT / "stoppred" / "gui" / "app.py").read_text(encoding="utf-8")
    keys = set(re.findall(r'"((?:nav|list|card|btn|opt|tab|col|miss|lcol|bulk)\.[a-z_]+)"', src))
    kinds = {"collect", "predict", "morning", "collect_judge", "judge", "evening", "extract", "force_predict"}
    keys |= {f"btn.{k}" for k in kinds}
    # 一括ボックスの工程（bulk.<予想/結果>.<工程>）と、ボックスのボタン
    keys |= {f"bulk.{w}.{k}" for w, steps in S.BULK_STEPS.items() for k, _t, _d in steps}
    keys |= {f"bulk.{w}" for w in S.BULK_STEPS}
    from stoppred.gui.app import App, LIST_COLS
    keys |= {f"lcol.{k}" for k, *_ in LIST_COLS} | {f"col.{k}" for k, *_ in App.MISS_COLS}
    missing = sorted(k for k in keys if k not in S.HELP)
    assert not missing, missing
    assert len(keys) >= 30 and all(S.HELP[k].strip() for k in keys)


def test_level_view_quality_text_and_placeholders(tmp_path):
    from stoppred.core.readiness import Readiness
    r = Readiness(date(2026, 12, 8), date(2026, 12, 7), tmp_path, True, True, [], 0.9, 0.95, 4, "必須はそろった",
                  True, True)
    pred = {"data_quality": {"level": 1, "level_text": "代用あり", "confidence": 0.38, "coverage": 0.69,
                             "substituted": ["pts_night"],
                             "items": [{"logical": "pts_night", "label": "夜間PTS", "status": "substituted",
                                        "reason": "別の日"}]}}
    v = S.level_view(r, pred, pred_mtime=200.0, raw_latest=100.0)          # 入力は予想のあと変わっていない
    assert v["actual"] and v["level"] == 1 and v["confidence"] == 0.38 and v["subs"] == {"pts_night": "別の日"}
    v = S.level_view(r, pred, pred_mtime=100.0, raw_latest=200.0)          # 予想のあとファイルが増えた
    assert not v["actual"] and v["level"] == 4 and v["subs"] == {}
    assert S.quality_text(pred) == "データ: レベル 1/5・信用度 38%・代用 夜間PTS"
    assert S.quality_text({}) == ""
    assert S.fill_placeholders("NGHT_<相場日>.csv", date(2026, 12, 7)) == "NGHT_2026-12-07.csv"
    assert S.fill_placeholders("NGHT_<相場日>.csv", None) == "NGHT_<相場日>.csv"
    assert S.pct(0.384) == "38%" and S.pct(None) == "－"
    assert S.level_color(5) == S.level_color(4) != S.level_color(1)


def test_readiness_is_cached_until_folder_changes(repo):
    from synth import make_raw
    raw = make_raw(repo / "data" / "raw" / "2026-12-08")
    cal = S.load_calendar(repo)
    d = date(2026, 12, 8)
    S.forget_readiness()
    assert S.cached_readiness(repo, d) is None
    r1 = S.readiness(repo, d, cal)
    assert S.readiness(repo, d, cal) is r1 and S.cached_readiness(repo, d) is r1
    assert r1.can_predict and r1.level >= 4
    os.utime(next(raw.glob("*.csv")))                         # 書き直された → まだ読まない
    r2 = S.readiness(repo, d, cal)
    assert r2 is not r1 and not r2.ready


def test_command_line_uses_console_python_next_to_pythonw(tmp_path, monkeypatch):
    pyw = _w(tmp_path / "Scripts" / "pythonw.exe")
    _w(tmp_path / "Scripts" / "python.exe")
    monkeypatch.setattr(sys, "executable", str(pyw))
    cmd = S.command_line(S.Step("x", ("predict", "--date", "2026-12-08")))
    assert cmd == [str(tmp_path / "Scripts" / "python.exe"), "-m", "stoppred", "predict", "--date", "2026-12-08"]
    assert S.shown_command(S.Step("x", ("check-layout", "--raw", "C:/a b"))) == \
        'python -m stoppred check-layout --raw "C:/a b"'


def test_gui_subcommand_is_registered():
    from stoppred.__main__ import COMMANDS, parser
    a = parser().parse_args(["gui", "--date", "2026-12-08"])
    assert a.cmd == "gui" and a.date == "2026-12-08" and "gui" in COMMANDS


# ---------------------------------------------------------------------------
# 自動実行の登録状況・画像・ログ
# ---------------------------------------------------------------------------
def test_schedule_status_windows_and_cron(tmp_path):
    from stoppred.tools.setup_env import CRON_BEGIN, CRON_END

    def win(cmd, input_text=None):
        if cmd[3] == "仲良し君 較正":
            return 1, "エラー: 指定されたファイルが見つかりません。"
        return 0, f'"\\{cmd[3]}","2026/12/11 6:00:00","準備完了"\r\n'
    lines = S.schedule_status(tmp_path, system="Windows", run=win)
    assert lines[0] == "✓ 「仲良し君 予想」 次回 2026/12/11 6:00:00　準備完了"
    assert lines[2].startswith("✗ 「仲良し君 較正」")

    cron = f"0 1 * * * other\n{CRON_BEGIN}\n0 6 * * 1-5 '/r/scripts/daily_predict.sh'\n{CRON_END}\n"
    assert S.schedule_status(tmp_path, system="Linux", run=lambda c, input_text=None: (0, cron)) == \
        ["✓ 0 6 * * 1-5 '/r/scripts/daily_predict.sh'"]
    assert S.schedule_status(tmp_path, system="Linux", run=lambda c, input_text=None: (1, ""))[0].startswith("✗")
    assert S.schedule_status(tmp_path, system="Darwin", run=lambda c, input_text=None: (127, ""))[0].startswith("⚠")


def test_find_images_and_tail(repo, tmp_path):
    _w(repo / "out" / "2026-12-10" / "stop_next_day" / "a.png")
    ext = tmp_path / "erume_images"
    _w(ext / "提供スペース_予想_20261210.png")
    _w(ext / "提供スペース_予想_20261209.png")
    _w(ext / "sub" / "x_2026-12-10_y.png")
    got = [p.name for p in S.find_images(repo, date(2026, 12, 10), [str(ext), "no/such/dir"])]
    assert got == ["a.png", "x_2026-12-10_y.png", "提供スペース_予想_20261210.png"]

    log = repo / "out" / "daily.log"
    log.write_bytes("\n".join(f"行{i}" for i in range(1000)).encode("cp932"))      # 古い cp932 のログも読める
    assert S.tail(log, 3) == "行997\n行998\n行999"
    assert S.tail(repo / "nope.log") == ""


def test_gui_toml_is_valid_and_image_dirs_empty():
    import tomllib
    with open(ROOT / "config" / "gui.toml", "rb") as f:
        assert tomllib.load(f)["image_dirs"] == []


def test_main_launchers_exist():
    bat = (ROOT / "main.bat").read_bytes().decode("utf-8")
    assert "-m stoppred gui" in bat and "pythonw.exe" in bat and "setup.bat" in bat
    for name in ("main.sh", "main.command"):
        assert os.access(ROOT / name, os.X_OK) or sys.platform.startswith("win"), name


# ---------------------------------------------------------------------------
# 画面そのもの（tkinter と画面があるときだけ）
# ---------------------------------------------------------------------------
def _can_open_window() -> bool:
    try:
        import tkinter
        r = tkinter.Tk()
        r.destroy()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.skipif(not _can_open_window(), reason="tkinter か画面（DISPLAY）が無い")
def test_app_opens_and_shows_state(repo):
    from stoppred.gui.app import App
    d = repo / "out" / "2026-12-10" / "stop_next_day"
    _w(d / "predict.json", json.dumps({"exit_code": 0, "generated_at": "2026-12-10T06:01:00+09:00",
                                       "stop_high": [_pred("1301"), _pred("1302", ref=True)],
                                       "stop_low": [_pred("1303")]}))
    _w(d / "_DONE")
    app = App(repo, "2026-12-10")
    try:
        app.tk.update()
        app.refresh(force=True)
        app.tk.update()
        assert app.card_pred.main.cget("text").startswith("✓ 予想あり")
        assert len(app.list.get_children()) == 3
        assert app.preview.find_all()                       # 提供スペースの見本を描いた
        assert app.tree.exists("2026-12-10")
        # 提供スペースのシート: 範囲を選ぶ・書き換える（予想ファイルは変えない）
        app.nb.select(app.tab_preview)
        app.draw_preview()
        app.tk.update()
        cells = [c for c in app.sheet_cells if c[4] == "up" and c[6] not in ("date", "direction")]
        first, last = cells[0], [c for c in cells if c[5] == "1302"][1]
        app.sheet_sel = (first[0] + 1, first[1] + 1, last[2] - 1, last[3] - 1)
        app._draw_selection()
        cols, rows = app.selected()
        assert rows == {"up": ["1301", "1302"]} and len(cols) == 2
        assert "disabled" not in app.sel_btn.state()
        from stoppred import sheet as SH
        SH.set_cell(app.sheet_edits, "up", "1301", cols[1], "手直し")
        app._sheet_save()
        assert (d / SH.EDITS).exists() and "手直し" not in (d / "predict.json").read_text(encoding="utf-8")
        assert any("手直し" in app.preview.itemcget(i, "text")
                   for i in app.preview.find_all() if app.preview.type(i) == "text")
        app.sheet_edits = SH.empty()
        app._sheet_save()
        assert not (d / SH.EDITS).exists()
        app.move(1)
        assert app.day == date(2026, 12, 11)
        # データの集まり具合・足りないデータ（取得元つき）
        from synth import make_raw
        make_raw(repo / "data" / "raw" / "2026-12-08")
        for p in (repo / "data" / "raw" / "2026-12-08").glob("*FSA四本値_夜.csv"):
            p.unlink()
        app.set_day(date(2026, 12, 8))
        app._show_readiness(S.readiness(repo, date(2026, 12, 8), app.cal))
        app.tk.update()
        assert app.lv_main.cget("text").startswith("レベル")
        assert "信用度" in app.lv_conf.cget("text")
        assert app.allow_var.get() is True                       # 足りなくても代用して予想する（既定）
        assert app.miss_tv.get_children()[0] == "pts_night"       # 足りない必須が先頭
        vals = app.miss_tv.item("pts_night", "values")
        assert any(str(v).startswith("https://www.japannext.co.jp/") for v in vals)
        assert "取得元" in app.miss_detail.get("1.0", "end")
        assert len(app.dock.key) == len(app.nb.tabs())
        app.allow_var.set(False)
        app._allow_changed()
        assert "代用すれば" in app.lv_conf.cget("text")
        assert "--allow-missing" not in S.build_job("predict", app.day, app.strategy, app.options(),
                                                    root=repo, cal=app.cal)[0].args
        # カーソルを合わせたときの説明
        from stoppred.gui.app import Tooltip
        t = Tooltip(app.stop_btn, "説明")
        state = {"focus": True, "inside": True}
        t._focused = lambda: state["focus"]               # 画面を使っているか（テストでは手で決める）
        t._inside = lambda: state["inside"]               # カーソルが部品の上か
        t.cur = "説明"
        t.show()
        assert t.tip is not None
        t.hide()
        assert t.tip is None
        # 常に最前面にはしない（他のアプリの上に重ならない）
        t.show()
        assert not t.tip.wm_attributes("-topmost")
        assert Tooltip.active is t
        # 別のアプリに切り替えた・最小化したときは消える
        Tooltip.hide_all()
        assert t.tip is None and Tooltip.active is None
        # 別のアプリを使っている間は出さない（カーソルが部品の上に残っていても）
        t.cur = "説明"
        state["focus"] = False
        t.show()
        assert t.tip is None
        # 出ている途中で別のアプリに切り替わったら、見張りが消す（カーソルがそのままでも）
        state["focus"] = True
        t.show()
        assert t.tip is not None
        state["focus"] = False
        t._watch()
        assert t.tip is None
        # カーソルが部品から外れたら、見張りが消す
        state["focus"] = True
        t.quiet = False
        t.show()
        state["inside"] = False
        t._watch()
        assert t.tip is None and t.cur == ""
        # クリックした後は（ブラウザが開くなど）、一度外に出るまで出し直さない
        state["inside"] = True
        t.cur = "説明"
        t._quiet()
        t.show()
        assert t.tip is None
        t.quiet = False
        # 長く出しっぱなしにはしない
        t.show()
        t.shown_at -= Tooltip.MAX_SHOW + 1
        t._watch()
        assert t.tip is None
        # 予想データのダウンロード（項目を選ぶ窓）
        app.set_day(date(2026, 12, 10))
        before = set(app.tk.winfo_children())
        app.export_dialog()
        app.tk.update()
        wins = [w for w in app.tk.winfo_children() if w not in before and isinstance(w, __import__("tkinter").Toplevel)]
        assert wins and "予想データのダウンロード" in wins[0].title()
        wins[0].destroy()
    finally:
        app.tk.destroy()


def test_icon_files_are_valid():
    """デスクトップのショートカット（.ico）とメイン画面のタイトルバー（.png）の絵。"""
    here = ROOT / "stoppred" / "gui"
    ico, png = (here / "nakayoshi.ico").read_bytes(), (here / "nakayoshi.png").read_bytes()
    assert ico[:4] == b"\x00\x00\x01\x00" and int.from_bytes(ico[4:6], "little") >= 4   # 16〜256px が入っている
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    import tomllib
    pp = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "*.ico" in pp["tool"]["setuptools"]["package-data"]["stoppred.gui"]


@pytest.mark.skipif(not _can_open_window(), reason="tkinter か画面（DISPLAY）が無い")
def test_monitor_tabs_detach_resize_and_drop(repo, tmp_path):
    """下の欄: 仕切りで高さを変える・タブを別の窓にして戻す・配置を残して次に戻す。左下の受け口・エラーコードのタブ。"""
    import tomllib
    import types
    from stoppred.gui.app import App
    app = App(repo, "2026-12-10")
    try:
        app.tk.update()
        app._restore_layout()
        app.tk.update()
        dock = app.dock
        assert "tab.codes" in dock.frames and "tab.log" in dock.frames
        dock.set_sash(80)
        app.tk.update()
        assert dock.sash() == 80
        # 別の窓に切り離す → 前に出す → 戻す（元の並びの場所に）
        before = list(app.nb.tabs())
        assert dock.detach(app.tab_log, geom="600x300+40+40")
        app.tk.update()
        assert str(app.tab_log) not in app.nb.tabs() and app.tab_log.winfo_ismapped()
        dock.show(app.tab_log)
        app.append_log("切り離した窓にも書ける")
        assert "切り離した窓" in app.log.get("1.0", "end")
        st = dock.state()
        assert st["detached_tabs"][0].startswith("tab.log|") and st["monitor_sash"] == 80
        dock.dock(app.tab_log)
        app.tk.update()
        assert list(app.nb.tabs()) == before
        # ダブルクリックで切り離し、オフにすると全部戻る
        dock._double(types.SimpleNamespace(x=-1, y=-1, x_root=0, y_root=0))     # 見出しの外は何もしない
        dock.detach(app.tab_images)
        app.detach_var.set(False)
        app._detach_toggled()
        assert not dock.out and not dock.can_detach
        # 閉じたときに残し、次に開いたときに戻す
        app.detach_var.set(True)
        app._detach_toggled()
        dock.detach(app.tab_codes, geom="700x320+60+60")
        app._save_layout()
        with open(repo / "config" / "gui.local.toml", "rb") as f:
            saved = tomllib.load(f)
        assert saved["monitor_sash"] == 80 and saved["detached_tabs"][0].startswith("tab.codes|")
        assert saved["window_geometry"]
        # エラーコードのタブ（ヘルプ → 終了コードの意味）
        app.show_exit_codes()
        assert len(app.codes_tv.get_children()) == 8                 # 終了コード 0〜7
        app.codes_q.set("E02")
        assert app.codes_tv.get_children() == ("入力の想定エラー|E02",)
        # 左下の受け口: 落としたファイルを data/raw に入れる（別スレッド）
        assert app.drop is not None
        src = tmp_path / "drop"
        src.mkdir()
        (src / "x.csv").write_text("a\n1\n", encoding="utf-8")
        app.drop.take([str(src / "x.csv")])
        for _ in range(200):
            app.tk.update()
            if not app.drop.busy:
                break
            __import__("time").sleep(0.02)
        assert (repo / "data" / "raw" / "2026-12-10" / "x.csv").exists()
        assert "1 本を入れた" in app.log.get("1.0", "end")
        app.drop_var.set(False)
        app._drop_toggled()
        assert not app.drop.frame.winfo_ismapped()
    finally:
        app.tk.destroy()
    app2 = App(repo, "2026-12-10")
    try:
        app2.tk.update()
        app2._restore_layout()
        app2.tk.update()
        assert "tab.codes" in app2.dock.out
        assert app2.drop is None                                   # 受け口を切ったまま
    finally:
        app2.tk.destroy()


@pytest.mark.skipif(not _can_open_window(), reason="tkinter か画面（DISPLAY）が無い")
def test_scrollbar_does_not_flip_forever():
    """スクロールバーを出すと収まり、隠すとはみ出す大きさでも、出し入れをくり返して固まらない（KI-65）。"""
    import tkinter
    from stoppred.gui.vscroll import VScroll
    tk, calls = tkinter.Tk(), []
    try:
        tk.geometry("600x400+0+0")
        sc = VScroll(tk)
        sc.outer.pack(fill="both", expand=True)

        def need():
            calls.append(1)
            assert len(calls) < 100, "計り直しが終わらない"
            h = sc.canvas.winfo_height()
            return h - 50 if sc.shown else h + 50

        sc.need = need
        tk.report_callback_exception = lambda _t, e, _tb: (setattr(sc, "need", lambda: 0), calls.append(e))
        sc.refresh()
        tk.update()
        assert len(calls) < 20 and sc.shown                     # 出したままで落ち着く（下まで見られる方を選ぶ）
        for _ in range(3):
            sc.refresh()
            tk.update()
        assert len(calls) < 30 and sc.shown
        sc.need = lambda: 10                                    # 中身が低くなれば、また隠れる
        sc.refresh()
        tk.update()
        assert not sc.shown
    finally:
        tk.destroy()


def test_main_window_vertical_scrollbar(repo):
    """窓が低い・倍率を上げたときだけ右に縦スクロールバーが出て、下（操作ボタン・下の欄）まで見られる。"""
    import tkinter
    import tomllib
    from stoppred.gui.app import App
    app = App(repo, "2026-12-10")
    sc = app.scroller
    try:
        def settle():
            for _ in range(3):
                app.tk.update()
                sc._fit()
            app.tk.update()

        # 大きな窓 → 収まるのでスクロールバーは出ない（中身は窓の高さに合わせて伸び縮みする）
        # （Windows の CI のように画面が低いと窓は 1400 まで伸びないので、そのときは要る高さを 0 にして確かめる）
        app.tk.geometry("1400x1400+0+0")
        settle()
        if sc.canvas.winfo_height() < app._need_height():
            real_need, sc.need = sc.need, (lambda: 0)
            settle()
            sc.need = real_need
        assert not sc.shown
        assert app.ui.winfo_height() == sc.canvas.winfo_height()
        # 低い窓 → 出る。中身は要る高さまで伸び、いちばん下までスクロールできる
        app.tk.minsize(200, 200)
        app.tk.geometry("1300x480+0+0")
        settle()
        assert sc.shown and app._need_height() > sc.canvas.winfo_height()
        assert app.ui.winfo_height() >= app._need_height() - 2
        sc._yview("moveto", "1.0")
        app.tk.update()
        assert sc.canvas.yview()[1] == pytest.approx(1.0)
        # ホイール: 表（Treeview）の上ではメイン画面を動かさない。ほかの場所の上では動かす
        sc._yview("moveto", "0")
        app.tk.update()
        ev = tkinter.Event()
        ev.num, ev.delta, ev.widget = 5, 0, app.tree
        sc._wheel(ev)
        assert sc.canvas.yview()[0] == 0
        ev.widget = app._top
        sc._wheel(ev)
        app.tk.update()
        assert sc.canvas.yview()[0] > 0
        # 倍率を上げる → 操作ボタンが仕切りの下に隠れない（仕切りを下げる）
        app.zoom.set(150, save=False)
        settle()
        app._fit_top()
        settle()
        assert app.vpane.sashpos(0) >= app._top.winfo_reqheight()
        # 実行中ログに切り替えると窓に合わせる（文字欄が自分でスクロールする）
        app.live.show(True)
        settle()
        assert not sc.shown
        app.live.show(False)
        settle()
        assert sc.shown
        # 設定で切ると出さない（gui.local.toml に残る）
        app.scroll_var.set(False)
        app._scrollbar_toggled()
        settle()
        assert not sc.shown
        cfg = tomllib.loads((repo / "config" / "gui.local.toml").read_text(encoding="utf-8"))
        assert cfg["scrollbar"] is False
    finally:
        app.tk.destroy()
