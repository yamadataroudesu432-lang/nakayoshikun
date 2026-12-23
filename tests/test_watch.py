"""自動読み込み（python -m stoppred watch）: 書き終わったら分析→予想→erume。"""
import json
import os
import shutil
import time
from datetime import datetime

import pytest

from stoppred.core.datefmt import JST
from stoppred.core.discover import discover, ready_state
from stoppred.watch import Watcher, load_watch_config

from conftest import ROOT


def _age(raw, sec=600):
    t = time.time() - sec
    for p in raw.iterdir():
        os.utime(p, (t, t))


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "root"
    shutil.copytree(ROOT / "config", root / "config")
    shutil.copytree(ROOT / "strategies", root / "strategies")
    shutil.copytree(ROOT / "schemas", root / "schemas")
    shutil.copytree(ROOT / "plugins", root / "plugins")
    return root


def _watcher(root, level, at="2026-12-08T05:50:00", predict=None, **cfg):
    c = load_watch_config(root)
    c.update(level=level, strategies=["stop_next_day"], **cfg)
    logs = []
    calls = []

    def fake(d, strategy, raw, send):
        calls.append((d.isoformat(), strategy, raw.name, send))
        done = root / "out" / d.isoformat() / strategy
        done.mkdir(parents=True, exist_ok=True)
        (done / "_DONE").touch()
        return 0
    w = Watcher(root, cfg=c, now=lambda: datetime.fromisoformat(at).replace(tzinfo=JST),
                log=logs.append, predict=predict or fake,
                types=lambda d: calls.append((d.isoformat(), "types")) or 0)
    return w, logs, calls


def test_ready_without_marker_after_files_settle(tmp_path):
    from synth import make_raw
    raw = make_raw(tmp_path / "2026_12_08", ready=False)
    ok, why = ready_state(raw)
    assert not ok and "書き込み中" in why                 # 置いた直後は待つ
    _age(raw)
    assert ready_state(raw)[0]
    assert discover(raw).missing_required() == []
    (raw / "jpx_追加.csv.crdownload").write_bytes(b"x")   # ブラウザの保存途中
    _age(raw)
    ok, why = ready_state(raw)
    assert not ok and "crdownload" in why


def test_old_marker_and_setting_are_ignored(tmp_path, world):
    """前の版の _READY を置いてもすぐには読まない。古い設定 ready_mode = "marker" が残っていても、_READY を待たない。"""
    from synth import make_raw
    raw = make_raw(tmp_path / "r", ready=False)
    (raw / "_READY").touch()
    assert not ready_state(raw)[0]
    (raw / "_READY").unlink()
    _age(raw)
    src = world / "config" / "sources.toml"
    src.write_text(src.read_text(encoding="utf-8").replace(
        "settle_sec = 60", 'settle_sec = 60\nready_marker = "_READY"\nready_mode = "marker"'), encoding="utf-8")
    assert ready_state(raw, src)[0] and discover(raw, src).missing_required() == []


@pytest.mark.parametrize("level,send,predicted", [(1, False, False), (2, False, True), (3, True, True)])
def test_levels(world, level, send, predicted):
    from synth import make_raw
    raw = make_raw(world / "data" / "raw" / "２０２６年12月8日（火）", ready=False)
    w, logs, calls = _watcher(world, level)
    assert w.poll() == []                                  # 見つけた回は待つ
    _age(raw)
    w.poll()                                               # 時刻が変わった → もう1回待つ
    did = w.poll()
    assert "analyze 2026-12-08" in did
    assert any("ステップ1 分析" in x for x in logs)
    assert (world / "out" / "2026-12-08" / "watch.json").exists()
    # 予想のあとに予想タイプを全部流す（config/predict_types.toml [run] every_predict）
    assert calls == ([("2026-12-08", "stop_next_day", raw.name, send), ("2026-12-08", "types")] if predicted else [])
    assert w.poll() == []                                  # 同じファイルの組では二度やらない


def test_does_not_repredict_when_done_or_late(world):
    from synth import make_raw
    raw = make_raw(world / "data" / "raw" / "20261208", ready=False)
    _age(raw)
    w, logs, calls = _watcher(world, 2, at="2026-12-08T09:00:00")
    w.poll(once=True)
    assert calls == [] and any("過ぎた" in x for x in logs)
    w, logs, calls = _watcher(world, 2)
    w.poll(once=True)
    assert len(calls) == 2                                 # 予想と、そのあとの予想タイプ
    (raw / "jpx_日報_株式相場表_追加.csv").write_bytes(b"x")   # 答え合わせ用が後から入っても
    _age(raw)
    w.poll(once=True)
    assert len(calls) == 2                                 # _DONE があるので予想し直さない（タイプも流さない）


def test_starts_when_collect_finishes(world):
    """collect が集めている間・取得を待っている間は動かず、集め終わったら同じファイルのままでも動く。"""
    from synth import make_raw
    raw = make_raw(world / "data" / "raw" / "2026-12-08")
    rec = raw / "collect.json"
    w, logs, calls = _watcher(world, 2)
    for state in ("collecting", "waiting"):
        rec.write_text(f'{{"state": "{state}", "seen": {json.dumps([p.name for p in raw.iterdir()])}}}', encoding="utf-8")
        assert [w.poll() for _ in range(3)] == [[], [], []] and calls == []
    rec.write_text('{"state": "done"}', encoding="utf-8")
    assert w.poll() == [] and "analyze 2026-12-08" in w.poll()
    assert calls


def test_old_folders_are_ignored(world):
    from synth import make_raw
    raw = make_raw(world / "data" / "raw" / "2026-12-08", ready=False)
    _age(raw)
    w, logs, calls = _watcher(world, 2, at="2026-12-09T05:50:00")
    assert w.poll(once=True) == []


def test_real_predict_from_japanese_folder(world):
    """本物の predict まで: 「2026年12月8日」フォルダ → out/2026-12-08/stop_next_day/_DONE。"""
    from synth import make_raw
    from stoppred.watch import Watcher
    raw = make_raw(world / "data" / "raw" / "2026" / "12月" / "8日", ready=False, with_result_quote=True)
    _age(raw)
    c = load_watch_config(world)
    c.update(level=2, strategies=["stop_next_day"])
    logs = []
    w = Watcher(world, cfg=c, now=lambda: datetime(2026, 12, 8, 5, 50, tzinfo=JST), log=logs.append)
    did = w.poll(once=True)
    assert any(x.startswith("predict 2026-12-08 stop_next_day") for x in did), logs
    assert (world / "out" / "2026-12-08" / "stop_next_day" / "_DONE").exists(), logs
    # 予想のあとに、別のプロセスで予想タイプを全部流した
    assert any(x.startswith("types 2026-12-08 0") for x in did), logs
    tj = world / "out" / "2026-12-08" / "types" / "types.json"
    assert tj.exists(), logs
    import json
    rows = {r["id"]: r for r in json.loads(tj.read_text(encoding="utf-8"))["types"]}
    assert rows["1"]["status"] == "ok" and rows["1"]["n"] > 0


@pytest.mark.parametrize("th,provided", [(0, True), (1, True), (100, False)])
def test_min_confidence_gate(world, tmp_path, th, provided):
    """予想提供の許可: 予想信頼度が min_confidence（%）に届かなければ _DONE を置かない（erume に渡らない）。"""
    import json

    from synth import make_raw
    from stoppred import api
    raw = make_raw(tmp_path / "2026-12-08", ready=True, with_result_quote=True)
    # 代用（allow_missing）で信頼度を 100% 未満にする
    for p in raw.glob("*FSA四本値_夜.csv"):
        p.unlink()
    (world / "config" / "outputs.local.toml").write_text(f"[predict]\nmin_confidence = {th}\n", encoding="utf-8")
    res = api.run_predict("2026-12-08", raw_dir=raw, root=world, history_dir=tmp_path / "h", allow_missing=True)
    out = world / "out" / "2026-12-08" / "stop_next_day"
    assert res.payload["data_quality"]["confidence"] < 1.0
    assert (out / "predict.json").exists()                  # 予想そのものは書く
    assert (out / "_DONE").exists() is provided
    st = json.loads((out / "status.json").read_text(encoding="utf-8"))
    assert ("held" in st) is (not provided)
    if not provided:
        assert "100%" in st["held"] and any("提供しない" in w for w in res.context.warnings)


def test_watch_unzips_a_zip_dropped_in_raw(world, tmp_path):
    """data/raw に「2026年12月8日.zip」を置くだけで、展開して分析・予想まで進む。"""
    import zipfile

    from synth import make_raw
    src = make_raw(tmp_path / "src", ready=False, with_result_quote=True)
    z = world / "data" / "raw" / "2026年12月8日.zip"
    z.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(z, "w") as zf:
        for p in src.iterdir():
            zf.write(p, p.name)
    t = time.time() - 600
    os.utime(z, (t, t))
    w, logs, calls = _watcher(world, 2)
    did = w.poll(once=True)
    assert (world / "data" / "raw" / "2026年12月8日" / "jax_全銘柄_デイ.csv").exists(), logs
    assert "analyze 2026-12-08" in did, logs
    assert calls and calls[0][2] == "2026年12月8日"
