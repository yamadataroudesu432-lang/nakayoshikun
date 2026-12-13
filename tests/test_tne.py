"""T_N_E（3つのツールの受け渡しフォルダ。stoppred/tne.py）。

- セット: T_N_E が無ければ作る。あれば足りないフォルダだけ作る。既存のファイルは消さない・上書きしない。
- 取りに行く: 抽出ロイド君out/manifest（取得記録）・抽出ロイド君out/Raw/<日付>原本・<日付>加工・仲良し君in
- 置く: 仲良し君out/予想銘柄タイプ<番号>_<名前>/<予想日>/・仲良し君out/提供画像/予想画像・結果画像/<予想日>.png
- T_N_E が無いときは何も作らない（勝手にデスクトップに作らない）
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from conftest import ROOT
from stoppred import tne as T
from test_ptypes import traw, troot  # noqa: F401  （予想タイプを流すテストの作業フォルダ）

FIX = Path(__file__).parent / "fixtures"
TD = "2026-12-08"
D = "2026-12-07"


@pytest.fixture(autouse=True)
def _tne_on(monkeypatch, _no_store_in_repo, _no_real_tne):
    """conftest は T_N_E を使わないようにしているので、このファイルだけ使う（場所は各テストで決める）。"""
    monkeypatch.setenv("NAKAYOSHI_TNE", "1")


@pytest.fixture
def app(tmp_path, monkeypatch):
    """config などを写した作業フォルダ。デスクトップは tmp_path/desktop。"""
    r = tmp_path / "app"
    r.mkdir()
    for d in ("config", "strategies", "schemas", "plugins"):
        shutil.copytree(ROOT / d, r / d)
    for p in (r / "config").glob("*.local.toml"):
        p.unlink()
    monkeypatch.delenv("STOPPRED_TNE_ROOT", raising=False)
    monkeypatch.setattr(T, "_DESKTOPS", (str(tmp_path / "desktop"),))
    monkeypatch.setattr(T, "_windows_desktop", lambda: None)
    return r


@pytest.fixture
def base(tmp_path, monkeypatch):
    b = tmp_path / "Desktop" / "T_N_E"
    monkeypatch.setenv("STOPPRED_TNE_ROOT", str(b))
    return b


def _set_root(root, path):
    from stoppred.control import save_control
    save_control(root, {"tne": {"enabled": True, "root": str(path)}})


# ---------------------------------------------------------------------------
# セット・場所
# ---------------------------------------------------------------------------
def test_nothing_happens_without_tne_folder(app, tmp_path):
    img = tmp_path / "image_predict.png"
    img.write_bytes(b"png")
    assert T.active(app) is None
    assert T.extractor_out(app) is None
    assert T.read_dirs(app) == []
    assert T.save_images(app, [img], kind="predict", target_date="2026-12-14", strategy="stop_next_day",
                         generated_at="2026-12-14T06:05:00") == []
    assert not (tmp_path / "desktop" / "T_N_E").exists()


def test_setup_makes_tool_folders_and_type_folders(app, tmp_path):
    res = T.setup(app)
    r = tmp_path / "desktop" / "T_N_E"
    assert res["root"] == str(r) and not res["root_existed"] and not res["errors"]
    for rel in ("抽出ロイド君in", "抽出ロイド君out/Raw", "仲良し君in", "仲良し君out/提供画像/予想画像",
                "仲良し君out/提供画像/結果画像", "erumein", "erumeout",
                "仲良し君out/予想銘柄タイプ1_翌日ストップ高・安（現行 v4）", "仲良し君out/予想銘柄タイプL11_季節性"):
        assert (r / rel).is_dir(), rel
    types = [p.name for p in (r / "仲良し君out").iterdir() if p.name.startswith("予想銘柄タイプ")]
    assert len(types) == 27                                    # 短期16・長期11（データが増えれば…の G は作らない）
    # 既存のファイルはそのまま・2回目は何も作らない
    keep = r / "仲良し君out" / "提供画像" / "予想画像" / "前からある.png"
    keep.write_bytes(b"old")
    again = T.setup(app)
    assert again["root_existed"] and again["made"] == [] and keep.read_bytes() == b"old"
    assert "全部そろっている" in "\n".join(T.setup_lines(again))
    # 足りないフォルダだけ足す
    shutil.rmtree(r / "erumeout")
    res3 = T.setup(app)
    assert res3["made"] == [str(r / "erumeout")] and keep.exists()


def test_setup_reports_file_in_the_way(app, tmp_path):
    r = tmp_path / "desktop" / "T_N_E"
    r.mkdir(parents=True)
    (r / "erumein").write_text("ファイル", encoding="utf-8")
    res = T.setup(app)
    assert res["errors"] and any("erumein" in e for e in res["errors"])
    assert (r / "erumein").read_text(encoding="utf-8") == "ファイル"      # 消さない
    assert (r / "erumeout").is_dir()                                     # ほかは作る


def test_root_can_be_changed_in_settings(app, tmp_path):
    assert T.tne_root(T.config(ctl={})) == tmp_path / "desktop" / "T_N_E"
    _set_root(app, tmp_path / "elsewhere" / "T_N_E")
    res = T.setup(app)
    assert res["root"] == str((tmp_path / "elsewhere" / "T_N_E").resolve())
    assert T.active(app) == (tmp_path / "elsewhere" / "T_N_E").resolve()
    from stoppred.control import save_control
    save_control(app, {"tne": {"enabled": False}})
    assert T.active(app) is None                                         # オフなら読みも書きもしない


def test_config_defaults_and_flags():
    tc = T.config(ctl={"tne": {"read_raw": "false", "save_images": 0}})
    assert tc["enabled"] and tc["read_in"] and tc["save_types"]
    assert not tc["read_raw"] and not tc["save_images"] and tc["root"] == ""


# ---------------------------------------------------------------------------
# 取りに行く
# ---------------------------------------------------------------------------
def test_collect_reads_extractor_out_in_tne(app, tmp_path):
    from stoppred.collect import extractor_out_dir, load_collect_config
    from stoppred.extractor import extractor_app_dir, save_settings
    real = tmp_path / "抽出ロイド君" / "output"
    (real / "manifest").mkdir(parents=True)
    save_settings(app, extractor_out=real)
    T.setup(app)
    cfg = load_collect_config(app)
    assert extractor_out_dir(cfg, app) == real                          # 抽出ロイド君の取得記録がまだ無い
    ex = tmp_path / "desktop" / "T_N_E" / "抽出ロイド君out" / "manifest"
    ex.mkdir(parents=True)
    assert extractor_out_dir(cfg, app) == ex.parent
    assert extractor_out_dir(cfg, app, given=tmp_path / "x") == tmp_path / "x"   # 指定があればそちら
    assert extractor_out_dir(cfg, app, tne=False) == real               # 設定画面・セットアップは設定の場所
    # 抽出ロイド君の本体（自動で取らせるとき・日付フォルダを探すとき）は T_N_E の1つ上ではなく設定の場所
    assert extractor_app_dir(ex.parent, cfg, app) == real.parent


def test_collect_reads_raw_original_and_processed(tmp_path, monkeypatch):
    """抽出ロイド君の本体が無くても、T_N_E/抽出ロイド君out/Raw/<D>原本・<T>加工 から data/raw/<T>/ を作る。"""
    from stoppred.collect import run_collect
    from synth import make_raw
    hand = make_raw(tmp_path / "hand" / TD, with_result_quote=False)
    b = tmp_path / "Desktop" / "T_N_E"
    monkeypatch.setenv("STOPPRED_TNE_ROOT", str(b))
    rawbase = b / "抽出ロイド君out" / "Raw"

    def put(src, dst, saved):
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        ts = datetime.fromisoformat(saved).timestamp()
        os.utime(dst, (ts, ts))
    for f in sorted(hand.iterdir()):
        if f.name == "_READY":
            continue
        if f.name.startswith("pts_") or "ナイト" in f.name:
            put(f, rawbase / f"{TD}加工" / f.name, f"{TD}T05:40:00")
        else:
            put(f, rawbase / f"{D}原本" / f.name, f"{D}T17:36:00")
    put(hand / "jpx_制限値幅_該当銘柄.csv", rawbase / f"{TD}原本" / "jpx_制限値幅_該当銘柄__191500_abcdef12.csv",
        f"{TD}T19:15:00")                                      # 当日の大引け後（答え）は使わない
    root = tmp_path / "repo"
    shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns(".git", "out", "data", "fixtures", "logs",
                                                              "__pycache__", "*.egg-info"))
    for p in (root / "config").glob("*.local.toml"):
        p.unlink()
    res = run_collect(TD, root=root, extractor_out=tmp_path / "無い抽出ロイド君" / "output",
                      now=datetime(2026, 12, 8, 6, 0))
    raw = root / "data" / "raw" / TD
    names = {p.name for p in raw.iterdir()}
    want = {p.name for p in hand.iterdir() if p.name != "_READY" and not p.name.startswith("jpx_売買代金")}
    assert want <= names, want - names
    assert not any("191500" in n for n in names)
    assert res.exit_code == 0 and res.ready, res.lines()
    text = "\n".join(res.lines())
    assert "T_N_E の日付フォルダ" in text and "T_N_E:抽出ロイド君out/Raw" in text
    # 設定で切ると読まない
    from stoppred.control import save_control
    save_control(root, {"tne": {"read_raw": False}})
    shutil.rmtree(raw)
    res2 = run_collect(TD, root=root, extractor_out=tmp_path / "無い抽出ロイド君" / "output",
                       now=datetime(2026, 12, 8, 6, 0))
    assert res2.exit_code != 0


# ---------------------------------------------------------------------------
# 画像
# ---------------------------------------------------------------------------
def test_image_name_and_stamp():
    assert T.image_name("2026-12-14", "stop_next_day", "image_predict.png") == "2026-12-14.png"
    assert T.image_name("2026-12-14", "hold_1week", "image_judge_up.png") == "2026-12-14_hold_1week_上昇.png"
    assert T.stamp_of("2026-12-07T22:05:31", "2026-12-08") == "2026-12-08_2205"
    assert T.image_name("2026-12-08", "stop_next_day", "image_predict_down.png",
                        stamp="2026-12-08_2205") == "2026-12-08_2205_下落.png"


def test_images_go_to_predict_and_result_folders(app, tmp_path):
    from stoppred import imaging as I
    pytest.importorskip("PIL")
    T.setup(app)
    rows = [{"rank": 1, "code": "7000", "name": "銘柄", "base": 1000, "prev_close": 1000, "mark": "◎", "return": 0.1}]
    body = {"target_date": "2026-12-14", "stop_high": rows, "stop_low": rows}
    out = app / "out" / "2026-12-14" / "stop_next_day"
    paths, why = I.write_images(app, out, kind="predict", body=body)
    assert paths and not why
    imgs = tmp_path / "desktop" / "T_N_E" / "仲良し君out" / "提供画像"
    assert (imgs / "予想画像" / "2026-12-14.png").read_bytes() == paths[0].read_bytes()
    paths, _ = I.write_images(app, out, kind="judge", body=body, split="separate")
    # <予想日>.png は erume の9列（上昇と下落を1枚に）。分けた画像は今までどおり _上昇・_下落
    assert sorted(p.name for p in (imgs / "結果画像").iterdir()) == ["2026-12-14.png", "2026-12-14_上昇.png",
                                                                  "2026-12-14_下落.png"]


def _judge_rows(n=10):
    return [{"rank": i + 1, "code": str(7000 + i), "name": f"銘柄{i}", "base": 1000 + i, "prev_close": 1000 + i,
             "close": 1100 + i, "mark": "◎", "return": 0.1} for i in range(n)]


def test_result_image_for_erume_is_nine_columns(app, tmp_path):
    """erume（scripts/import_images.py）は結果画像を9列 約3,756×1,700（±6%）だけ受け付ける。
    T_N_E の結果画像 <予想日>.png はいつもその大きさにし、out/ の画像は設定どおり（8列）のまま。"""
    PIL = pytest.importorskip("PIL.Image")
    from stoppred import imaging as I
    T.setup(app)
    body = {"target_date": "2026-12-14", "stop_high": _judge_rows(), "stop_low": _judge_rows()}
    out = app / "out" / "2026-12-14" / "stop_next_day"
    paths, why = I.write_images(app, out, kind="judge", body=body)
    assert not why and [p.name for p in paths] == ["image_judge.png"]
    with PIL.open(paths[0]) as im:
        assert im.size == (3354, 1638)                                    # 設定どおりの8列
    res = tmp_path / "desktop" / "T_N_E" / "仲良し君out" / "提供画像" / "結果画像" / "2026-12-14.png"
    with PIL.open(res) as im:
        w, h = im.size
    assert (w, h) == (3756, 1638)
    assert abs(w - 3756) <= 3756 * 0.06 and abs(h - 1700) <= 1700 * 0.06   # erume の expectSize
    assert res.read_bytes() == (out / I.ERUME_JUDGE_FILE).read_bytes()


def test_result_image_for_erume_keeps_size_with_fewer_picks(app, tmp_path):
    """銘柄数を減らしても（上昇3・下落0）、T_N_E の結果画像は空の行で10行に埋めて同じ大きさ。"""
    PIL = pytest.importorskip("PIL.Image")
    from stoppred import imaging as I
    from stoppred.control import save_control
    T.setup(app)
    save_control(app, {"count": {"up": 3, "down": 0}})
    body = {"target_date": "2026-12-14", "stop_high": _judge_rows(), "stop_low": _judge_rows()}
    out = app / "out" / "2026-12-14" / "stop_next_day"
    paths, why = I.write_images(app, out, kind="judge", body=body)
    assert not why and paths
    with PIL.open(paths[0]) as im:
        assert im.size[1] < 1638                                          # out の画像は銘柄数どおり低い
    res = tmp_path / "desktop" / "T_N_E" / "仲良し君out" / "提供画像" / "結果画像" / "2026-12-14.png"
    with PIL.open(res) as im:
        assert im.size == (3756, 1638)


def test_result_image_not_redrawn_when_already_nine_columns(app, tmp_path):
    pytest.importorskip("PIL")
    from stoppred import imaging as I
    from stoppred.control import save_control
    T.setup(app)
    save_control(app, {"image": {"judge_columns": list(I.ERUME_JUDGE_COLUMNS)}})
    body = {"target_date": "2026-12-14", "stop_high": _judge_rows(), "stop_low": _judge_rows()}
    out = app / "out" / "2026-12-14" / "stop_next_day"
    paths, _ = I.write_images(app, out, kind="judge", body=body)
    assert not (out / I.ERUME_JUDGE_FILE).exists()
    res = tmp_path / "desktop" / "T_N_E" / "仲良し君out" / "提供画像" / "結果画像" / "2026-12-14.png"
    assert res.read_bytes() == paths[0].read_bytes()


def test_no_erume_image_without_tne(app):
    pytest.importorskip("PIL")
    from stoppred import imaging as I
    body = {"target_date": "2026-12-14", "stop_high": _judge_rows(), "stop_low": _judge_rows()}
    out = app / "out" / "2026-12-14" / "stop_next_day"
    I.write_images(app, out, kind="judge", body=body)
    assert not (out / I.ERUME_JUDGE_FILE).exists()                       # T_N_E が無い PC では描かない（軽い）


def test_images_are_named_by_prediction_time(base):
    base.mkdir(parents=True)                                   # T_N_E だけある → 中のフォルダは自動で作る
    src = base.parent / "out"
    src.mkdir()
    ps = []
    for n in ("image_predict.png", "image_predict_up.png", "image_predict_down.png"):
        (src / n).write_bytes(n.encode())
        ps.append(src / n)
    out = T.save_images(ROOT, ps, kind="predict", target_date=TD, strategy="stop_next_day",
                        generated_at="2026-12-07T22:05:31")
    d = base / "仲良し君out" / "提供画像" / "予想画像"
    assert {p.name for p in out} == {"2026-12-08.png", "2026-12-08_2205.png", "2026-12-08_上昇.png",
                                     "2026-12-08_2205_上昇.png", "2026-12-08_下落.png", "2026-12-08_2205_下落.png"}
    assert (d / "2026-12-08_2205_上昇.png").read_bytes() == b"image_predict_up.png"
    assert (d / "2026-12-08.png").read_bytes() == b"image_predict.png"       # erume が読む名前
    from stoppred.control import save_control
    app2 = base.parent / "app2"
    shutil.copytree(ROOT / "config", app2 / "config", ignore=shutil.ignore_patterns("*.local.toml"))
    save_control(app2, {"tne": {"save_images": False}})
    assert T.save_images(app2, ps, kind="judge", target_date=TD, strategy="stop_next_day") == []


def test_write_images_copies_to_tne_with_prediction_time(base, tmp_path):
    pytest.importorskip("PIL")
    from stoppred import imaging as I
    root = tmp_path / "app"
    for d in ("config", "strategies", "schemas", "plugins"):
        shutil.copytree(ROOT / d, root / d)
    for p in (root / "config").glob("*.local.toml"):
        p.unlink()
    base.mkdir(parents=True)
    rows = [{"rank": i + 1, "code": str(7000 + i), "name": f"銘柄{i}", "base": 1000 + i, "prev_close": 1000 + i,
             "mark": "◎", "return": 0.01} for i in range(3)]
    out = root / "out" / TD / "stop_next_day"
    out.mkdir(parents=True)
    pbody = {"target_date": TD, "generated_at": "2026-12-08T06:12:00", "stop_high": rows, "stop_low": rows}
    (out / "predict.json").write_text(json.dumps(pbody, ensure_ascii=False), encoding="utf-8")
    I.write_images(root, out, kind="predict", body=pbody)
    jbody = {**pbody, "generated_at": "2026-12-08T19:40:00"}
    I.write_images(root, out, kind="judge", body=jbody)
    img = base / "仲良し君out" / "提供画像"
    assert (img / "予想画像" / "2026-12-08_0612.png").is_file()
    assert (img / "結果画像" / "2026-12-08_0612.png").is_file()        # 結果も予想の日時の名前
    assert (img / "予想画像" / "2026-12-08.png").is_file() and (img / "結果画像" / "2026-12-08.png").is_file()


# ---------------------------------------------------------------------------
# 予想タイプ別
# ---------------------------------------------------------------------------
def test_types_save_picks_used_values_and_data(troot, traw, tmp_path, monkeypatch):  # noqa: F811
    from stoppred.ptypes.runner import run_types
    b = tmp_path / "Desktop" / "T_N_E"
    monkeypatch.setenv("STOPPRED_TNE_ROOT", str(b))
    run_types(TD, root=troot, only=["1", "5", "14"])          # T_N_E が無いうちは書かない
    assert not b.exists()
    T.setup(troot)
    res = run_types(TD, root=troot, only=["1", "5", "14"])
    out = b / "仲良し君out"
    d5 = out / "予想銘柄タイプ5_決算・業績修正の初動" / TD
    import pandas as pd
    p = pd.read_csv(d5 / "予想.csv", encoding="utf-8-sig", dtype=str)
    assert list(p["コード"]) == ["285A"] and list(p["方向"]) == ["上昇"]
    u = pd.read_csv(d5 / "使った値.csv", encoding="utf-8-sig", dtype=str)
    assert list(u["code"]) == ["285A"]
    assert json.loads((d5 / "予想.json").read_text(encoding="utf-8"))["type"]["id"] == "5"
    used = json.loads((d5 / "使用データ.json").read_text(encoding="utf-8"))
    assert used["files"] and all(Path(x["置いた場所"]).is_file() for x in used["files"] if x["置いた場所"])
    assert str(traw) == used["input_dir"] and (d5 / "使用データ").is_dir()
    assert "予想した" in (d5 / "メモ.txt").read_text(encoding="utf-8-sig")
    # データ不足のタイプはメモだけ（なぜ予想が無いか）
    d14 = out / "予想銘柄タイプ14_出来高急増・流動性ショック" / TD
    assert "データ不足" in (d14 / "メモ.txt").read_text(encoding="utf-8-sig")
    assert not (d14 / "予想.csv").exists()
    assert not (out / "予想銘柄タイプ4_寄付きのギャップ（窓開け）" / TD).exists()     # 流していないタイプは書かない
    assert any("T_N_E" in n for n in res.notes)
    # 設定で切ると書かない
    from stoppred.control import save_control
    save_control(troot, {"tne": {"save_types": False}})
    shutil.rmtree(d5)
    run_types(TD, root=troot, only=["5"])
    assert not d5.exists()


# ---------------------------------------------------------------------------
# コマンド・名前
# ---------------------------------------------------------------------------
def test_cli_status_and_setup(tmp_path):
    b = tmp_path / "T_N_E"
    env = {**os.environ, "PYTHONUTF8": "1", "STOPPRED_TNE_ROOT": str(b), "NAKAYOSHI_TNE": "1"}
    p = subprocess.run([sys.executable, "-m", "stoppred", "tne", "setup"], cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", env=env)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "作った" in p.stdout and (b / "抽出ロイド君out" / "Raw").is_dir()
    p = subprocess.run([sys.executable, "-m", "stoppred", "tne"], cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", env=env)
    assert "✓ ある" in p.stdout and "予想画像" in p.stdout
    p = subprocess.run([sys.executable, "-m", "stoppred", "tne", "set"], cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", env=env)
    assert p.returncode == 0 and "全部そろっている" in p.stdout


def test_folder_names_are_safe():
    assert T.safe_name('a/b:c*?"<>|') == "a_b_c______"
    assert T.type_dir_name("L11", "季節性") == "予想銘柄タイプL11_季節性"
    assert T.type_dir_name("3", "x") == "予想銘柄タイプ3_x"


def test_auto_images_for_tne_only_main_strategy(app, tmp_path):
    """[image] auto が切でも、T_N_E があれば翌日ストップの画像だけは予想のたびに書く（erume が朝に読む）。"""
    from types import SimpleNamespace
    from stoppred.control import load_control, save_control
    from stoppred.writers import image as W

    def ctx(name):
        return SimpleNamespace(root=app, strategy=SimpleNamespace(name=name))

    assert load_control(app)["image"]["auto"] is False
    assert not W._for_tne(ctx("stop_next_day"), load_control(app))          # T_N_E が無い PC: 今までどおり書かない
    T.setup(app)
    assert W._for_tne(ctx("stop_next_day"), load_control(app))
    assert not W._for_tne(ctx("hold_1week"), load_control(app))             # ほかのパターンは書かない（軽い）
    save_control(app, {"tne": {"auto_images": False}})
    assert not W._for_tne(ctx("stop_next_day"), load_control(app))          # 設定で切れる
    save_control(app, {"tne": {"auto_images": True, "save_images": False}})
    assert not W._for_tne(ctx("stop_next_day"), load_control(app))          # T_N_E に置かないなら書かない
    assert any("自動で書く" in s for s in T.describe(app))
