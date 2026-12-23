"""「抽出ロイド君で抽出」: 集める日の決め方・結果の知らせ方・入力の検査の JPX株価 JSON（2026-12-22 の実行ログの形）。"""
from __future__ import annotations

import json
import shutil
from datetime import date, datetime
from pathlib import Path

import pytest

from conftest import ROOT
from stoppred import __main__ as M
from stoppred import extract_plan as P
from stoppred import extractor as X
from stoppred.collect import load_collect_config
from stoppred.core.calendar import Calendar
from stoppred.core.ready import ready_state

CAL = Calendar.load(ROOT / "config" / "holidays.csv")
CFG = load_collect_config(ROOT)
FIX = ROOT / "tests" / "fixtures"
D22, D23 = date(2026, 12, 22), date(2026, 12, 23)


# ---- 集める日 ---------------------------------------------------------------
@pytest.mark.parametrize("now, want", [
    (datetime(2026, 12, 22, 21, 4), D23),              # 大引け後 → 翌営業日
    (datetime(2026, 12, 23, 5, 30), D23),              # 翌朝 → その日
    (datetime(2026, 12, 23, 10, 0), None),             # 場中 → どの日にも使わない
    (datetime(2026, 12, 18, 21, 0), date(2026, 12, 21)),   # 金曜の夜 → 月曜
    (datetime(2026, 12, 19, 12, 0), date(2026, 12, 21)),   # 土曜の昼 → 月曜
])
def test_usable_day(now, want):
    assert P.usable_day(now, CAL, CFG) == want


def test_plan_same_day_is_unchanged():
    p = P.plan_days(D23, "batch_stop", datetime(2026, 12, 22, 20, 49), CAL, CFG)
    assert p.targets == [(D23, "predict")] and p.notes == []


def test_plan_today_in_the_evening_goes_to_judge_and_next_day():
    p = P.plan_days(D22, "batch_stop", datetime(2026, 12, 22, 21, 4), CAL, CFG)
    assert p.targets == [(D22, "judge"), (D23, "predict")]
    assert "2026-12-22" in p.notes[0] and "2026-12-23" in p.notes[0]
    # 答え合わせに要る一括でなければ、答え合わせには集めない
    p = P.plan_days(D22, "batch_stop_pre", datetime(2026, 12, 22, 21, 4), CAL, CFG)
    assert p.targets == [(D23, "predict")]


def test_plan_other_day_and_market_hours():
    p = P.plan_days(date(2026, 12, 18), "batch_stop", datetime(2026, 12, 22, 21, 4), CAL, CFG)
    assert p.targets == [(D23, "predict")] and p.notes
    p = P.plan_days(D22, "batch_stop_pre", datetime(2026, 12, 22, 11, 0), CAL, CFG)
    assert p.targets == [(D22, "predict")] and p.notes[0].startswith("⚠")


# ---- 通し: にせの抽出ロイド君（cli.py）を本当に起動して、集めるところまで -------------------------
FAKE = '''import json, pathlib, sys
here = pathlib.Path(__file__).parent
mode = sys.argv[sys.argv.index("--mode") + 1]
plan = json.loads((here / "plan.json").read_text(encoding="utf-8"))
out = here / "output"
files = []
for name in plan["files"]:
    p = out / "raw" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes((here / "src" / name).read_bytes())
    files.append({"path": "raw/" + name, "kind": "raw", "saved_at": plan["end"]})
(out / "manifest").mkdir(parents=True, exist_ok=True)
(out / "manifest" / (plan["start"].replace(":", "") + "_" + mode + ".json")).write_text(json.dumps(
    {"schema": "extractor-manifest/1", "mode": mode, "state": "done", "started_at": plan["start"],
     "finished_at": plan["end"], "warnings": [], "files": files}), encoding="utf-8")
sys.exit(plan.get("code", 0))
'''
JPX = ["jpx_日報_株式相場表.csv", "jpx_空売り規制_トリガー抵触.xls"]
JAX = ["jax_JAX_全銘柄_ナイト.csv", "jax_JAX_全銘柄_デイ.csv", "jax_JAX_空売り規制トリガー抵触_ナイト.csv"]


@pytest.fixture
def world(tmp_path, monkeypatch):
    root = tmp_path / "nakayoshikun"
    shutil.copytree(ROOT / "config", root / "config", ignore=shutil.ignore_patterns("*.local.toml"))
    app = tmp_path / "droid"
    (app / "src").mkdir(parents=True)
    (app / "cli.py").write_text(FAKE, encoding="utf-8")
    for n in JPX + JAX:
        (app / "src" / n).write_text(n, encoding="utf-8")
    quote = (FIX / "jpx_json" / "JPX株価_1301.json").read_bytes()
    for c in ("2593", "9201"):
        (app / "src" / f"JPX株価_{c}.json").write_bytes(quote)
    monkeypatch.delenv("STOPPRED_EXTRACTOR_OUT", raising=False)
    X.save_settings(root, extractor_out=app / "output")
    monkeypatch.setattr("stoppred.tne.extractor_out", lambda *_a, **_k: None)   # 本物のデスクトップは見ない

    def run(day: str, now: datetime, files: list[str], *, code: int = 0, start="2026-12-22T20:49:15",
            end="2026-12-22T20:59:45", extra=()) -> int:
        (app / "plan.json").write_text(json.dumps({"files": files, "start": start, "end": end, "code": code}),
                                       encoding="utf-8")
        monkeypatch.setattr(M, "_now", lambda: now)
        return M.main(["extractor", "run", "--date", day, "--root", str(root), *extra])
    run.root = root
    return run


EVENING = datetime(2026, 12, 22, 21, 0)


def test_evening_waits_for_morning_is_not_a_failure(world, capsys):
    assert world("2026-12-23", EVENING, JPX + JAX) == 0
    out = capsys.readouterr().out
    assert "いま無くて正常" in out and "pts_night" in out
    assert "⚠" not in out
    raw = world.root / "data" / "raw" / "2026-12-23"
    assert (raw / JPX[0]).exists() and not ready_state(raw)[0]     # 朝の分がそろうまで予想には読ませない


def test_jax_403_and_few_quotes_are_warned(world, capsys):
    """ログの形: JAX が1本も無い・JPX株価が数銘柄だけ。"""
    assert world("2026-12-23", EVENING, JPX + ["JPX株価_2593.json", "JPX株価_9201.json"]) == P.EXIT_PARTIAL
    out = capsys.readouterr().out
    tried = next(line for line in out.splitlines() if "取りにいったのに" in line)
    assert "limit_master" in tried and "short_sale_jax_night" in tried and "pts_night" not in tried
    assert "JPX株価は 2 銘柄しか無い" in out


def test_wrong_day_still_uses_the_fetched_data(world, capsys):
    assert world("2026-12-22", EVENING, JPX + JAX) == 0
    out = capsys.readouterr().out
    assert out.index("いま取るデータは") < out.index("を取らせます")      # 抽出の前に知らせる
    assert (world.root / "data" / "raw" / "2026-12-23" / JPX[0]).exists()
    assert (world.root / "data" / "raw" / "2026-12-22" / JPX[0]).exists()


def test_still_missing_in_the_morning_is_a_failure(world, capsys):
    now = datetime(2026, 12, 23, 6, 0)
    assert world("2026-12-23", now, JPX, start="2026-12-23T05:30:00", end="2026-12-23T05:40:00") == 1
    assert "いま無くて正常" not in capsys.readouterr().out


def test_failed_extraction_and_no_collect(world):
    assert world("2026-12-23", EVENING, JPX, code=1) == 1
    assert world("2026-12-22", EVENING, JPX, extra=("--no-collect",)) == 0
    assert not (world.root / "data" / "raw").exists()


# ---- 入力の検査 ---------------------------------------------------------------
def test_check_layout_reads_quote_json_as_one_table(tmp_path):
    from stoppred.core.check_layout import check_layout
    for p in (FIX / "jpx_json").glob("JPX株価_[0-9]*.json"):
        shutil.copy(p, tmp_path / p.name)
    (tmp_path / "抽出roid君1号_jpxquote_20261222_205943.xlsx").write_bytes(b"dummy")
    _ok, lines = check_layout(tmp_path, "2026-12-10")
    q = [line for line in lines if "quote_today" in line]
    assert any(line.startswith("✓ quote_today") and "2行" in line for line in q)
    assert not any(line.startswith("✗") for line in q)
    assert any("銘柄が少ない" in line for line in lines)
    assert any("jpxquote_20261222" in line and "使わない" in line for line in q)
    assert not any("どの論理名にも当たらない" in line for line in lines)


def test_check_layout_empty_quote_json_is_bad(tmp_path):
    from stoppred.core.check_layout import check_layout
    (tmp_path / "JPX株価_1301.json").write_text('{"section1": {"data": null}}', encoding="utf-8")
    ok, lines = check_layout(tmp_path, "2026-12-10")
    assert not ok and any(line.startswith("✗ quote_today") for line in lines)


def test_timeout_is_longer_than_full_batch(tmp_path):
    """大引け後の一括は全銘柄で約130分。前の90分では途中で打ち切られ、取得記録が残らない。"""
    seen = {}

    def runner(_cmd, cwd, timeout):
        seen["min"] = timeout / 60
    X.run_extraction(tmp_path / "output", ["batch_stop"], cfg=CFG, runner=runner)
    assert seen["min"] >= 180
