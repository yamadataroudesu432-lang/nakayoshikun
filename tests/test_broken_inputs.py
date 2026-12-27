"""異常系（2026-12-23 の総合テストで見つけた不具合の再発防止）。

壊れたファイル・まちがった引数・書きまちがえた設定で、
  - 推奨データ1本が壊れても予想は続く / 必須が壊れたら原因のファイル名と対処を出して止まる
  - 0銘柄の予想に _DONE が付かない
  - 設定・データベース・配信の失敗が予想を止めない。鍵（Webhook の URL）を記録に残さない
"""
from __future__ import annotations

import json
import os
import shutil
import time
import zipfile

import pandas as pd
import pytest
from conftest import ROOT

from stoppred.__main__ import main
from stoppred.api import run_predict
from stoppred.contracts import StopPredError, UnreadableFileError

DAY = "2026-12-08"


def _break(raw, part, data=b"\x81\xff\x00\xfe" * 500):
    """名前に part を含むファイルを、書き終わってから時間がたった「壊れたファイル」にする。"""
    hit = [p for p in raw.iterdir() if part in p.name]
    assert hit, part
    old = time.time() - 600
    for p in hit:
        p.write_bytes(data)
        os.utime(p, (old, old))
    return hit


def _app(tmp_path):
    """設定だけの写し（--root に渡す。リポジトリの config/ に *.local.toml を置かないため）。"""
    app = tmp_path / "app"
    for name in ("config", "strategies", "schemas"):
        shutil.copytree(ROOT / name, app / name, ignore=shutil.ignore_patterns("*.local.toml"))
    return app


def _run(raw, tmp_path, **kw):
    kw.setdefault("root", ROOT)
    return run_predict(DAY, raw_dir=raw, out_root=tmp_path / "o", history_dir=tmp_path / "h", **kw)


def _done(tmp_path):
    return (tmp_path / "o" / DAY / "stop_next_day" / "_DONE").exists()


# ---- 壊れた入力ファイル -------------------------------------------------------
@pytest.mark.parametrize("part", ["jindex_", "jpx_制限値幅", "jpx_新規上場", "jpxdetail"])
def test_broken_recommended_file_does_not_stop(synth_raw, tmp_path, part):
    _break(synth_raw, part)
    res = _run(synth_raw, tmp_path)
    assert res.exit_code in (0, 4) and res.payload["stop_high"] and _done(tmp_path)
    assert any("取り直す" in w for w in res.context.warnings)
    assert list((tmp_path / "o" / "errors" / DAY).glob("修復プロンプト_*"))


@pytest.mark.parametrize("part", ["jpx_空売り規制", "四本値_夜"])
def test_broken_required_file_stops_with_its_name(synth_raw, tmp_path, part):
    bad = _break(synth_raw, part)[0]
    res = _run(synth_raw, tmp_path)
    assert res.exit_code == 1 and not _done(tmp_path)
    assert bad.name in res.context.error["message"] and "取り直す" in res.context.error["message"]
    assert _run(synth_raw, tmp_path, allow_missing=True).exit_code in (0, 4) and _done(tmp_path)


def test_broken_jax_short_sale_continues_only_with_jpx(synth_raw, tmp_path):
    """JAX の空売り規制が壊れていても、東証の分が読めれば続ける。両方壊れていれば止める（PR #97 の決まり）。"""
    bad = _break(synth_raw, "jax_空売り規制トリガー抵触_ナイト")[0]
    res = _run(synth_raw, tmp_path / "a")
    assert res.exit_code in (0, 4) and _done(tmp_path / "a")
    assert any(bad.name in w and "取り直す" in w for w in res.context.warnings)
    _break(synth_raw, "jpx_空売り規制")
    assert _run(synth_raw, tmp_path / "b").exit_code == 1 and not _done(tmp_path / "b")


def test_all_quotes_truncated_is_not_reported_as_wrong_day(synth_raw, tmp_path):
    _break(synth_raw, "jpxquote", b"PK\x03\x04" + b"0" * 2000)
    res = _run(synth_raw, tmp_path)
    assert res.exit_code == 1 and "jpxquote" in res.context.error["message"]
    assert "別営業日" not in res.context.error["message"]


def test_locked_file_says_close_excel(synth_raw, tmp_path, monkeypatch):
    import stoppred.loaders as L
    real = L.read_csv_raw

    def locked(path, *a, **k):
        if "四本値_夜" in str(path):
            raise PermissionError(13, "Permission denied", str(path))
        return real(path, *a, **k)
    monkeypatch.setattr(L, "read_csv_raw", locked)
    res = _run(synth_raw, tmp_path)
    assert res.exit_code == 1 and "Excel などで開いたまま" in res.context.error["message"]


def test_unreadable_is_a_layout_error_with_exit_1():
    from stoppred.contracts import LayoutError
    e = UnreadableFileError("x", logical="halt", file="a.csv")
    assert isinstance(e, LayoutError) and e.to_status()["exit_code"] == 1


def test_zip_entry_named_dot_is_skipped(tmp_path):
    from stoppred.core.unzip import unpack_dir
    z = tmp_path / "a.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr(zipfile.ZipInfo("."), b"x")
        f.writestr("ok.csv", b"a,b\n")
    old = time.time() - 3600
    os.utime(z, (old, old))
    unpack_dir(tmp_path)
    assert (tmp_path / "ok.csv").exists()


# ---- まちがった引数 -----------------------------------------------------------
@pytest.mark.parametrize("n", [-5, 0])
def test_n_below_one_writes_nothing(synth_raw, tmp_path, n):
    with pytest.raises(StopPredError, match="1 以上"):
        _run(synth_raw, tmp_path, n=n)
    assert not _done(tmp_path)


@pytest.mark.parametrize("argv", [["predict", "--date", "abc"], ["image", "--date", "../../etc"],
                                  ["judge", "--date", "2026-13-45"], ["backtest", "--from", "x", "--to", DAY]])
def test_bad_date_says_how_to_write_it(argv, capsys):
    assert main(argv) == 1
    err = capsys.readouterr().err
    assert "日付（" in err and "2026-12-08 の形" in err and "想定外" not in err


def test_reversed_backtest_and_unknown_type(tmp_path, capsys):
    root = str(_app(tmp_path))
    assert main(["backtest", "--from", "2026-12-10", "--to", "2026-12-01", "--root", root]) == 1
    assert "より後" in capsys.readouterr().err
    assert main(["types", "run", "--date", DAY, "--only", "999", "--root", root]) == 1
    assert "知らない予想タイプ: 999" in capsys.readouterr().err


def test_extractor_run_without_app_says_why(tmp_path, capsys):
    app = _app(tmp_path)
    (app / "config" / "collect.local.toml").write_text(
        f"extractor_out = {json.dumps(str(tmp_path / 'none' / 'output'))}\n", encoding="utf-8")
    assert main(["extractor", "run", "--no-collect", "--root", str(app)]) == 1
    assert "フォルダが無い" in capsys.readouterr().err


# ---- 設定・データベース・配信 --------------------------------------------------
def test_broken_store_toml_does_not_stop(synth_raw, tmp_path, monkeypatch):
    monkeypatch.setenv("NAKAYOSHI_STORE", "1")
    app = _app(tmp_path)
    (app / "config" / "store.local.toml").write_text("[[[broken", encoding="utf-8")
    # いつもの out/ に書く予想だけがデータベースにしまう（出力先を変えた試しの予想はしまわない。KI-37）
    res = run_predict(DAY, raw_dir=synth_raw, root=app, history_dir=tmp_path / "h")
    assert (app / "out" / DAY / "stop_next_day" / "_DONE").exists()
    assert any("store.local.toml" in w for w in res.context.warnings)


def test_broken_outputs_toml_names_the_file(synth_raw, tmp_path, capsys):
    app = _app(tmp_path)
    (app / "config" / "outputs.local.toml").write_text("[[[broken", encoding="utf-8")
    assert main(["predict", "--date", DAY, "--raw", str(synth_raw), "--root", str(app)]) == 1
    assert "対処: 設定ファイルの書き方" in (err := capsys.readouterr().err) and "outputs.local.toml" in err


def test_broken_database_says_how_to_fix(tmp_path, capsys):
    app = _app(tmp_path)
    (app / "data" / "store").mkdir(parents=True)
    (app / "data" / "store" / "nakayoshi.sqlite").write_bytes(b"not a database" * 200)
    assert main(["store", "stats", "--root", str(app)]) == 1
    assert "壊れている" in capsys.readouterr().err


def test_notify_mistake_keeps_prediction_and_hides_url(synth_raw, tmp_path):
    app = _app(tmp_path)
    local = app / "config" / "outputs.local.toml"
    local.write_text('[notify]\nenabled = true\ntargets = 5\n', encoding="utf-8")
    res = _run(synth_raw, tmp_path, root=app)
    assert res.exit_code in (0, 4) and _done(tmp_path) and any("[notify]" in w for w in res.context.warnings)
    # https:// を書き忘れた URL（例外の文に URL がそのまま入る）
    local.write_text('[notify]\nenabled = true\n[[notify.targets]]\ntype = "discord"\n'
                     'url = "discord.com/api/webhooks/1/SECRETKEY"\n', encoding="utf-8")
    _run(synth_raw, tmp_path, root=app)
    out = tmp_path / "o" / DAY / "stop_next_day"
    assert json.loads((out / "notify.json").read_text(encoding="utf-8"))["history"][-1]["ok"] is False
    assert not [p.name for p in out.rglob("*") if p.is_file() and b"SECRETKEY" in p.read_bytes()]


# ---- 安全 --------------------------------------------------------------------
@pytest.mark.parametrize("formula", ["9**9**9**9", "2**100", '"a"*10000000000', "(9**9)**9 > 1"])
def test_mark_formula_that_would_freeze_is_refused(formula):
    from stoppred.core.marks import MarkFormulaError, compile_formula
    with pytest.raises(MarkFormulaError):
        compile_formula(formula)


def test_livelog_masks_webhook_and_bearer():
    pytest.importorskip("tkinter")
    from stoppred.gui.livelog import mask_secrets
    for s in ("https://discord.com/api/webhooks/1/KEY9", "https://hooks.slack.com/services/T/B/KEY9",
              "Authorization: Bearer KEY9", "token=KEY9", "password：KEY9"):
        assert "KEY9" not in mask_secrets(s), s


def test_text_starting_with_equal_is_not_a_formula(tmp_path):
    from openpyxl import Workbook, load_workbook

    from stoppred.export import _xlsx_sheets
    from stoppred.writers.xlsx import _no_formula
    wb = Workbook(write_only=True)
    _xlsx_sheets(wb, "a", ["c"], [["=1+1"], [3]], set())
    wb.save(tmp_path / "a.xlsx")
    with pd.ExcelWriter(tmp_path / "b.xlsx", engine="openpyxl") as xw:
        pd.DataFrame({"c": ["=1+1", 3]}).to_excel(xw, sheet_name="a", index=False)
        _no_formula(xw.sheets["a"])
    for name in ("a.xlsx", "b.xlsx"):
        ws = load_workbook(tmp_path / name)["a"]
        assert (ws["A2"].value, ws["A2"].data_type) == ("=1+1", "s") and ws["A3"].value == 3


def test_diagnose_long_csv_is_not_quadratic(tmp_path):
    """行数の多い CSV の検査が行数の2乗の時間にならない（以前は 32万行で 8分たっても終わらなかった）。"""
    import time

    from stoppred.core.diagnose import diagnose_file
    p = tmp_path / "pts_Japannext_20261208_FSA四本値_夜.csv"
    p.write_text("code,a,b\n" + "7001,1,2\n" * 60_000, encoding="utf-8")
    t = time.perf_counter()
    diagnose_file(p, root=ROOT, target_date="2026-12-08")
    assert time.perf_counter() - t < 20                   # 直す前は約 60 秒以上、いまは 2 秒ほど
