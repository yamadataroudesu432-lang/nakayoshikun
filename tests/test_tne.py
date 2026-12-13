"""T_N_E（3つのツールの受け渡しフォルダ。stoppred/tne.py）。"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from stoppred import tne as T

ROOT = Path(__file__).resolve().parents[1]
FIX = Path(__file__).parent / "fixtures"


@pytest.fixture
def troot(tmp_path, monkeypatch):
    r = tmp_path / "app"
    r.mkdir()
    for d in ("config", "strategies", "schemas", "plugins"):
        shutil.copytree(ROOT / d, r / d)
    for p in (r / "config").glob("*.local.toml"):
        p.unlink()
    monkeypatch.setenv("NAKAYOSHI_TNE", "1")
    monkeypatch.setattr(T, "_DESKTOPS", (str(tmp_path / "desktop"),))
    return r


def _set_root(troot, path):
    from stoppred.control import save_control
    save_control(troot, {"tne": {"enabled": True, "root": str(path)}})


def test_nothing_happens_without_tne_folder(troot, tmp_path):
    assert T.active(troot) is None
    assert T.extractor_out(troot) is None
    assert T.save_images(troot, [tmp_path / "x.png"], kind="predict", target_date="2026-12-14",
                         strategy="stop_next_day") == []


def test_setup_makes_tool_folders_and_type_folders(troot, tmp_path):
    res = T.setup(troot)
    r = tmp_path / "desktop" / "T_N_E"
    assert res["root"] == str(r) and not res["root_existed"]
    out = r / "仲良し君out"
    assert (r / "仲良し君in").is_dir()
    assert (out / "提供画像" / "予想画像").is_dir() and (out / "提供画像" / "結果画像").is_dir()
    assert (out / "予想銘柄タイプ1_翌日ストップ高・安（現行 v4）").is_dir()
    assert (out / "予想銘柄タイプL11_季節性").is_dir()
    types = [p.name for p in out.iterdir() if p.name.startswith("予想銘柄タイプ")]
    assert len(types) == 27                                    # 短期16・長期11（データが増えれば…の G は作らない）
    again = T.setup(troot)
    assert again["root_existed"] and again["made"] == []


def test_root_can_be_changed_in_settings(troot, tmp_path):
    _set_root(troot, tmp_path / "elsewhere" / "T_N_E")
    res = T.setup(troot)
    assert res["root"] == str((tmp_path / "elsewhere" / "T_N_E").resolve())
    assert T.active(troot) == (tmp_path / "elsewhere" / "T_N_E").resolve()


def test_collect_reads_extractor_out_in_tne(troot, tmp_path):
    from stoppred.collect import extractor_out_dir, load_collect_config
    T.setup(troot)
    cfg = load_collect_config(troot)
    before = extractor_out_dir(cfg, troot)
    assert "T_N_E" not in str(before)                            # 抽出ロイド君の取得記録がまだ無い
    ex = tmp_path / "desktop" / "T_N_E" / "抽出ロイド君out" / "manifest"
    ex.mkdir(parents=True)
    assert extractor_out_dir(cfg, troot) == ex.parent
    assert extractor_out_dir(cfg, troot, given=tmp_path / "x") == tmp_path / "x"   # 指定があればそちら


def test_images_go_to_predict_and_result_folders(troot, tmp_path):
    from stoppred import imaging as I
    pytest.importorskip("PIL")
    T.setup(troot)
    rows = [{"rank": 1, "code": "7000", "name": "銘柄", "base": 1000, "prev_close": 1000, "mark": "◎", "return": 0.1}]
    body = {"target_date": "2026-12-14", "stop_high": rows, "stop_low": rows}
    out = troot / "out" / "2026-12-14" / "stop_next_day"
    paths, why = I.write_images(troot, out, kind="predict", body=body)
    assert paths and not why
    imgs = tmp_path / "desktop" / "T_N_E" / "仲良し君out" / "提供画像"
    assert (imgs / "予想画像" / "2026-12-14.png").read_bytes() == paths[0].read_bytes()
    paths, _ = I.write_images(troot, out, kind="judge", body=body, split="separate")
    assert sorted(p.name for p in (imgs / "結果画像").iterdir()) == ["2026-12-14_上昇.png", "2026-12-14_下落.png"]


def test_image_name():
    assert T.image_name("2026-12-14", "stop_next_day", "image_predict.png") == "2026-12-14.png"
    assert T.image_name("2026-12-14", "hold_1week", "image_judge_up.png") == "2026-12-14_hold_1week_上昇.png"


def test_types_save_picks_and_used_data(troot, tmp_path):
    from synth import make_raw
    from stoppred.ptypes.runner import run_types
    raw = make_raw(troot / "data" / "raw" / "2026-12-08", with_result_quote=True)
    for f in (FIX / "jpx_json").glob("*.json"):
        shutil.copy(f, raw)
    T.setup(troot)
    res = run_types("2026-12-08", root=troot)
    out = tmp_path / "desktop" / "T_N_E" / "仲良し君out"
    d5 = out / "予想銘柄タイプ5_決算・業績修正の初動" / "2026-12-08"
    assert "285A" in (d5 / "予想.csv").read_text(encoding="utf-8-sig")
    used = json.loads((d5 / "使用データ.json").read_text(encoding="utf-8"))
    assert used["files"] and all(Path(u["置いた場所"]).is_file() for u in used["files"] if u["置いた場所"])
    assert (d5 / "使用データ").is_dir()
    # データ不足で流れなかったタイプは日付のフォルダを作らない
    st = {r["id"]: r for r in res.rows}
    assert st["L4"]["status"] == "no_data"
    assert not (out / "予想銘柄タイプL4_指数への組み入れ・除外" / "2026-12-08").exists()
