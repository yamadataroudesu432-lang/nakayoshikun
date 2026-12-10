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
    for name in ("holidays.csv", "setup.toml"):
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
    _w(raw / "2026-12-10" / "_READY")
    _w(raw / "2026-12-10" / "jax_JAX_全銘柄_ナイト.csv", "x")
    _w(raw / "2026-12-10" / "collect.json", json.dumps({"collected_at": "2026-12-10T06:00:40", "manifests": [{}],
                                                        "missing_required": ["pts_night"]}))
    _w(raw / "2026-12-09" / "a.csv", "x")                                    # _READY なし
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
    ]
    e = S.build_job("evening", d, "stop_next_day", o, root=repo, cal=cal)
    assert e[0].args == ("collect", "--date", "2026-12-08", "--for", "judge")
    assert e[1].args == ("judge", "--date", "2026-12-08", "--strategy", "stop_next_day", "--skip-missing")
    assert len(e) == 3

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
        app.move(1)
        assert app.day == date(2026, 12, 11)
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
