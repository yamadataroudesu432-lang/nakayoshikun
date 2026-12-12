"""運用チェック（python -m stoppred doctor）。

抽出ロイド君の取得記録・仲良し君の出力・daily.log を小さく作り、
「動いた／動いていない／間に合わなかった」がそれぞれ ✓ ✗ ⚠ になり、まとめに日付つきで出るかを見る。
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

import pytest

from conftest import ROOT
from stoppred.tools import doctor as dr


def _manifest(out: Path, mode: str, started: str, finished: str, files: list[tuple[str, str]],
              warnings: list[str] | None = None) -> None:
    d = out / "manifest"
    d.mkdir(parents=True, exist_ok=True)
    stamp = started.replace("-", "").replace(":", "").replace("T", "_")
    rec = {"schema": "extractor-manifest/1", "app": "extractor-droid-no1", "mode": mode, "label": mode,
           "job_id": "x", "state": "done", "note": "", "started_at": started, "finished_at": finished,
           "out_dir": str(out), "warnings": warnings or [],
           "files": [{"path": p, "kind": "raw", "saved_at": s, "mode": mode} for p, s in files]}
    (d / f"{stamp}_{mode}.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")


def _predict(root: Path, day: str, *, exit_code: int = 0, done: bool = True, judged: bool = False) -> Path:
    od = root / "out" / day / "stop_next_day"
    od.mkdir(parents=True, exist_ok=True)
    (od / "predict.json").write_text(json.dumps({"exit_code": exit_code, "generated_at": f"{day}T06:05:00+09:00",
                                                 "stop_high": [], "stop_low": []}), encoding="utf-8")
    if done:
        (od / "_DONE").write_text("", encoding="utf-8")
    if judged:
        (od / "judge.json").write_text(json.dumps({
            "exit_code": 0, "generated_at": f"{day}T19:40:00+09:00",
            "summary": {"stop_high": {"marks": {"◎": 1, "☆": 0, "〇": 6, "×": 3}},
                        "stop_low": {"marks": {"◎": 0, "☆": 1, "〇": 5, "×": 4}}}}), encoding="utf-8")
        (od / "_JUDGED").write_text("", encoding="utf-8")
        (od / "notify.json").write_text(json.dumps({"history": [
            {"at": f"{day}T06:05:01+09:00", "kind": "predict", "target": "erume", "ok": True, "detail": "終了コード 0"},
            {"at": f"{day}T19:40:01+09:00", "kind": "judge", "target": "erume", "ok": False, "detail": "終了コード 1"},
        ]}), encoding="utf-8")
    return od


@pytest.fixture
def world(tmp_path):
    """12/8（火）は全部そろって流れた日、12/9（水）は夜間PTSが遅れた日、12/10（木）は予想直前が動かず止まった日。"""
    root = tmp_path / "nakayoshikun"
    shutil.copytree(ROOT / "config", root / "config",
                    ignore=shutil.ignore_patterns("*.local.toml"))
    out = tmp_path / "extractor" / "output"
    (root / "config" / "collect.local.toml").write_text(f'extractor_out = "{out.as_posix()}"\n', encoding="utf-8")

    def close_run(day: str, last: str) -> None:
        _manifest(out, "batch_stop", f"{day}T17:30:00", f"{day}T{last}:00", [
            (f"raw/{day}/jax_JAX_全銘柄_ナイト.csv", f"{day}T18:00:00"),
            (f"raw/{day}/JPX株価_1301.json", f"{day}T18:30:00"),
            (f"raw/{day}/JPX株価_1301__190000_abcdef12.json", f"{day}T19:00:00"),     # 版違いは1本と数える
            (f"raw/{day}/JPX株価_7203.json", f"{day}T{last}:00"),
            (f"raw/{day}/JPX株価_該当なし_9999.json", f"{day}T{last}:00"),           # 4本値ではない
        ])

    def pre_run(day: str, prev: str, pts_at: str | None, warnings=None) -> None:
        files = [(f"raw/{day}/pts_Japannext_{prev}_FSA四本値_昼.csv", f"{day}T05:31:00")]
        if pts_at:
            files.append((f"raw/{day}/pts_Japannext_{prev}_FSA四本値_夜.csv", f"{day}T{pts_at}:00"))
        _manifest(out, "batch_stop_pre", f"{day}T05:30:00", f"{day}T06:{'50' if pts_at == '06:50' else '15'}:00",
                  files, warnings)

    close_run("2026-12-07", "19:40")
    pre_run("2026-12-08", "2026-12-07", "05:40")
    close_run("2026-12-08", "22:40")                  # 4本値が 22:20（答え合わせの待ちの終わり）より後まで入った
    pre_run("2026-12-09", "2026-12-08", "06:50", ["夜間PTS（2026-12-08）を 6:15 まで待った"])
    close_run("2026-12-09", "19:30")
    # 12/10 は予想直前が動いていない（夜間PTSも無い）
    _predict(root, "2026-12-08", judged=True)
    _predict(root, "2026-12-09", exit_code=4, judged=True)
    od = root / "out" / "2026-12-10" / "stop_next_day"
    od.mkdir(parents=True)
    (od / "status.json").write_text(json.dumps({"kind": "predict", "exit_code": 1,
                                                "generated_at": "2026-12-10T06:31:00+09:00",
                                                "error": {"message": "pts_night が無い"}}), encoding="utf-8")
    (root / "out" / "daily.log").write_text(
        "[2026-12-08 06:05:00] predict 2026-12-08 stop_next_day 終了コード 0\n"
        "[2026/12/08 19:40:00.12] judge 2026-12-08 stop_next_day 終了コード 0\n"     # Windows の %date% %time%
        "[2026-12-10 06:31:00] predict 2026-12-10 stop_next_day 終了コード 1\n", encoding="utf-8")
    return root


def _run(root: Path, **kw):
    kw.setdefault("now", datetime(2026, 12, 11, 5, 0))
    kw.setdefault("schedule_run", False)
    return dr.run_doctor(root, end="2026-12-10", days=3, **kw)


def test_days_are_marked(world):
    rep = _run(world)
    text = rep.text()
    assert rep.exit_code == 1
    day8 = text.split("■ 12/8（火）")[1].split("■ 12/9")[0]
    assert "✓ 抽出（予想用）: 大引け後 12/7 17:30〜19:40 ／ 予想直前 05:30〜06:15 ／ 夜間PTS（12/7 夜の分）05:40" in day8
    assert "⚠ 抽出（答え合わせ用）" in day8 and "当日の4本値 2 本・最後 22:40" in day8
    assert "✓ 予想: 06:05 終了コード 0（正常）・自動実行" in day8
    assert "✓ 答え合わせ: 19:40 終了コード 0（正常）・S高 ◎1〇6×3 S安 ☆1〇5×4・自動実行" in day8
    assert "✓ 知らせ erume（予想）" in day8 and "⚠ 知らせ erume（答え合わせ）" in day8
    day9 = text.split("■ 12/9（水）")[1].split("■ 12/10")[0]
    assert "⚠ 抽出（予想用）" in day9 and "夜間PTS（12/8 夜の分）06:50（予想は 06:30 まで待つ）" in day9
    assert "⚠ 抽出ロイド君: 夜間PTS（2026-12-08）を 6:15 まで待った" in day9
    assert "予想: 06:05 終了コード 4（候補不足（参考で補った））・手で流した（自動実行の記録なし）" in day9
    day10 = text.split("■ 12/10（木）")[1].split("■ erume")[0]
    assert "✗ 抽出（予想用）: 大引け後 12/9 17:30〜19:30 ／ 予想直前 なし" in day10
    assert "✗ 予想: 06:31 終了コード 1（必須ファイルなし）" in day10
    assert "・ 答え合わせ: まだ" not in day10 and "✗ 抽出（答え合わせ用）" in day10


def test_summary_groups_by_problem(world):
    text = _run(world).text()
    summary = text.split("■ まとめ")[1]
    assert "✗ 「ストップ予想 予想直前」（5:30）が動いていない日: 12/10（木）" in summary
    assert "✗ 予想に要る前営業日の夜間PTSが取れていない日: 12/10（木）" in summary
    assert "✗ 予想が止まった日: 12/10（木）（終了コード 1: pts_night が無い）" in summary
    assert "⚠ 夜間PTSが予想の待ち（06:30）より後に取れた日: 12/9（水） 06:50" in summary
    assert "⚠ 当日の4本値が答え合わせの待ち（22:20）より後まで入っていた日: 12/8（火） 22:40" in summary
    assert "⚠ 答え合わせの知らせ erume が送れなかった日" in summary
    assert summary.index("✗") < summary.index("⚠")          # 止まっているものが先
    assert "→ 抽出ロイド君の自動トリガー（trigger_plan）" in summary


def test_not_yet_due_is_not_an_error(world):
    (world / "out" / "2026-12-10" / "stop_next_day" / "status.json").unlink()
    rep = _run(world, now=datetime(2026, 12, 10, 6, 10))    # 12/10 の予想の待ちが終わる前
    day10 = rep.text().split("■ 12/10（木）")[1].split("■ erume")[0]
    assert "✗" not in day10 and "（予想の時刻 06:30 より前）" in day10 and "・ 答え合わせ: まだ" in day10


def test_pc_checks_and_schedule(world, monkeypatch):
    monkeypatch.setattr(dr, "_version", lambda m: "4.0.1" if m == "pandas" else "9.9")
    rep = _run(world, schedule_run=lambda cmd: (0, "# >>> nakayoshikun（python -m stoppred setup が書いた。消すときは setup --unschedule）>>>\n"
                                                     "0 6 * * 1-5 daily_predict\n# <<< nakayoshikun <<<\n"),
               system="Linux")
    text = rep.text()
    assert "✗ pandas 4.0.1 は .xls" in text
    assert "✓ 自動実行 0 6 * * 1-5 daily_predict" in text
    assert "✓ 休場日カレンダー 2026・2027 年あり" in text


def test_no_extractor(tmp_path):
    root = tmp_path / "r"
    shutil.copytree(ROOT / "config", root / "config", ignore=shutil.ignore_patterns("*.local.toml"))
    (root / "config" / "collect.local.toml").write_text(f'extractor_out = "{(tmp_path / "none").as_posix()}"\n',
                                                        encoding="utf-8")
    rep = _run(root)
    assert "✗ 抽出ロイド君の output フォルダが無い" in rep.text()
    assert "抽出（予想用）" not in rep.text()                    # 取得記録が無ければ日ごとの抽出の行は出さない


def test_handoff_targets(world):
    (world / "config" / "outputs.local.toml").write_text(
        '[notify]\nenabled = true\n\n[[notify.targets]]\nname = "erume"\ntype = "command"\n'
        'command = ["node", "scripts/deliver.mjs"]\ncwd = "C:/no/such/erume"\n\n'
        '[[notify.targets]]\nname = "discord"\ntype = "discord"\nurl_env = "NO_SUCH_ENV_FOR_TEST"\n', encoding="utf-8")
    text = _run(world).text()
    assert "✗ 知らせ erume（command）の cwd が無い: C:/no/such/erume" in text
    assert "✗ 知らせ discord（discord）: URL が無い（NO_SUCH_ENV_FOR_TEST）" in text


def test_cli_writes_log_and_json(world, capsys):
    from stoppred.__main__ import main
    code = main(["doctor", "--root", str(world), "--date", "2026-12-10", "--days", "2", "--no-schedule", "--json"])
    assert code == 1
    d = json.loads(capsys.readouterr().out)
    assert [x["date"] for x in d["days"]] == ["2026-12-09", "2026-12-10"]
    assert d["days"][0]["extractor"]["pts_night_first"] == "2026-12-09T06:50"
    assert any(i["text"].startswith("予想が止まった日") and i["day"] == "12/10（木）" for i in d["issues"])
    log = (world / "out" / "doctor.log").read_text(encoding="utf-8")
    assert log.startswith("仲良し君 運用チェック") and "■ まとめ" in log


def test_gui_button_runs_doctor():
    from datetime import date

    from stoppred.gui import state as S
    steps = S.build_job("doctor", date(2026, 12, 10), "stop_next_day", S.Options(), root=ROOT)
    assert [s.args for s in steps] == [("doctor", "--date", "2026-12-10")]
    assert "doctor" in S.JOB_TITLES and S.HELP["btn.doctor"]
