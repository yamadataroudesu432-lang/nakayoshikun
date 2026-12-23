"""collect（抽出ロイド君の取得記録 → data/raw/<予想日>/）。

合成データ（tests/synth.py）を抽出ロイド君の output に置いたことにして、取得記録（manifest）を作り、
collect → predict → collect --for judge → judge が通るか、手で置いたフォルダと同じ予想になるかを見る。
"""
from __future__ import annotations

import json
import shutil
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

from conftest import ROOT
from stoppred.collect import base_name, latest_files, read_manifests, run_collect
from stoppred.contracts import HolidayError
from stoppred.core.discover import discover
from stoppred.core.ready import DONE, WAITING, collect_state, ready_state

T = "2026-12-08"           # 予想日（火）
D = "2026-12-07"           # 前営業日（月）


def _manifest(out: Path, mode: str, started: str, finished: str, files: list[tuple[str, str, str]],
              state: str = "done", warnings: list[str] | None = None) -> None:
    """files = [(output/ からの相対パス, kind, saved_at)]"""
    d = out / "manifest"
    d.mkdir(parents=True, exist_ok=True)
    stamp = started.replace("-", "").replace(":", "").replace("T", "_")
    rec = {"schema": "extractor-manifest/1", "app": "extractor-droid-no1", "mode": mode, "label": mode,
           "job_id": "x", "state": state, "note": "", "started_at": started, "finished_at": finished,
           "out_dir": str(out), "warnings": warnings or [],
           "files": [{"path": p, "kind": k, "source": "", "sheet": "", "rows": None, "saved_at": s,
                      "size": (out / p).stat().st_size, "sha256": "", "url": "", "reused": False,
                      "mode": mode} for p, k, s in files]}
    (d / f"{stamp}_{mode}.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")


def _place(src: Path, out: Path, rel: str) -> str:
    dst = out / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return rel


@pytest.fixture
def world(tmp_path):
    """合成データを抽出ロイド君の output に置き直し、3回分の取得記録を作る。

      D 17:30 大引け後 … jpxquote（D の相場）・JPX・JAX デイ／ナイト・jpxdetail など（raw/D/）
      T 05:30 予想直前 … PTS 夜・昼、JAX 夜間の空売り規制、JPX 制限値幅の取り直し（raw/T/、版の印つき）
      T 17:30 大引け後 … T の jpxquote（答え）。予想の範囲（T 08:30 まで）の外
    """
    from synth import make_raw
    hand = make_raw(tmp_path / "hand" / T, with_result_quote=False)          # 手で置いた場合のフォルダ
    full = make_raw(tmp_path / "full" / T, with_result_quote=True)
    out = tmp_path / "extractor" / "output"
    evening, morning, after = [], [], []
    for f in sorted(hand.iterdir()):
        n = f.name
        if n == "_READY" or n.endswith(" (1).csv") or n.startswith("jpx_売買代金"):
            continue
        if n.startswith("抽出roid君1号_"):
            evening.append((_place(f, out, n), "export", f"{D}T19:10:00"))
        elif n.startswith("pts_") or "ナイト" in n:
            morning.append((_place(f, out, f"raw/{T}/{n}"), "raw", f"{T}T05:40:00"))
        elif n == "jpx_制限値幅_該当銘柄.csv":
            evening.append((_place(f, out, f"raw/{D}/{n}"), "raw", f"{D}T17:35:00"))
            v = "jpx_制限値幅_該当銘柄__053512_abcdef12.csv"
            morning.append((_place(f, out, f"raw/{T}/{v}"), "raw", f"{T}T05:35:12"))
        else:
            evening.append((_place(f, out, f"raw/{D}/{n}"), "raw", f"{D}T17:36:00"))
    # 夜間の取引が始まった後の JAX 全銘柄_ナイト（基準値段＝D の終値。合成データではデイと同じ中身）
    evening.append((_place(hand / "jax_全銘柄_デイ.csv", out, f"raw/{D}/jax_JAX_全銘柄_ナイト.csv"),
                    "raw", f"{D}T17:40:00"))
    for f in sorted(full.glob("抽出roid君1号_jpxquote_20261208_*.xlsx")):
        after.append((_place(f, out, f.name.replace("20261208", "20261208_191500")), "export",
                      f"{T}T19:15:00"))
    _manifest(out, "batch_stop", f"{D}T17:30:00", f"{D}T19:40:00", evening)
    _manifest(out, "batch_stop_pre", f"{T}T05:30:00", f"{T}T05:45:00", morning,
              warnings=["Japannext FSA四本値_夜: 前営業日の分が出るまで2回待った"])
    _manifest(out, "batch_stop", f"{T}T17:30:00", f"{T}T19:40:00", after)
    root = tmp_path / "repo"
    shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns(".git", "out", "data", "fixtures",
                                                              "__pycache__", "*.egg-info"))
    return {"root": root, "out": out, "hand": hand}


def _collect(world, **kw):
    kw.setdefault("now", datetime(2026, 12, 8, 6, 0))
    return run_collect(T, root=world["root"], extractor_out=world["out"], **kw)


def test_window_and_latest_version(world):
    recs = read_manifests(world["out"])
    assert [r["mode"] for r in recs] == ["batch_stop", "batch_stop_pre", "batch_stop"]
    picked = latest_files(recs[:2])
    names = [Path(e["path"]).name for e in picked]
    # 同じファイルの版違いは新しい方だけ（版の印 __HHMMSS_xxxxxxxx を除いた名前で比べる）
    assert "jpx_制限値幅_該当銘柄__053512_abcdef12.csv" in names
    assert "jpx_制限値幅_該当銘柄.csv" not in names
    assert base_name("jpx_制限値幅_該当銘柄__053512_abcdef12.csv") == "jpx_制限値幅_該当銘柄.csv"


def test_collect_builds_the_folder_and_ready(world):
    res = _collect(world)
    raw = world["root"] / "data" / "raw" / T
    assert res.exit_code == 0 and res.ready and ready_state(raw)[0] and collect_state(raw) == DONE
    assert not (raw / "_READY").exists()                   # 合図のファイルは作らない
    names = {p.name for p in raw.iterdir()}
    assert "pts_Japannext_20261207_FSA四本値_昼.csv" in names
    assert "jax_JAX_全銘柄_ナイト.csv" in names
    assert not any("191500" in n for n in names)            # T の大引け後の取得は予想に使わない
    assert res.pins == {"limit_master": "jax_JAX_全銘柄_ナイト.csv"}
    rec = json.loads((raw / "collect.json").read_text(encoding="utf-8"))
    assert rec["target_date"] == T and rec["trade_date"] == D
    assert rec["pins"] == res.pins
    assert any("2回待った" in w for m in rec["manifests"] for w in m["warnings"])
    # 取得記録の外のファイル（売買代金ランキングなど読まないもの）は持ち込まない
    assert not any(n.startswith("jpx_売買代金") for n in names)


def test_discover_uses_pinned_night_master(world):
    _collect(world)
    raw = world["root"] / "data" / "raw" / T
    inv = discover(raw, world["root"] / "config" / "sources.toml")
    assert [f.name for f in inv.get("limit_master")] == ["jax_JAX_全銘柄_ナイト.csv"]
    assert any("collect.json の指定" in w for w in inv.warnings)


def test_same_prediction_as_the_hand_made_folder(world, tmp_path):
    from stoppred.api import run_predict
    _collect(world)
    root = world["root"]
    a = run_predict(T, raw_dir=world["hand"], root=root, out_root=tmp_path / "a", write=False,
                    history_dir=tmp_path / "ha")
    b = run_predict(T, root=root, out_root=tmp_path / "b", write=False, history_dir=tmp_path / "hb")
    assert a.exit_code == b.exit_code == 4                    # 合成データは条件該当が10未満
    codes = lambda r: [(p["code"], p["rank"]) for p in r.payload["stop_high"] + r.payload["stop_low"]]  # noqa: E731
    assert codes(a) == codes(b)


def test_judge_adds_the_answer_quote(world, tmp_path):
    from stoppred.api import run_predict
    from stoppred.evaluate.judge import run_judge
    root = world["root"]
    _collect(world)
    p = run_predict(T, root=root, out_root=tmp_path / "out", history_dir=tmp_path / "h")
    assert p.exit_code == 4
    res = run_collect(T, purpose="judge", root=root, extractor_out=world["out"],
                      now=datetime(2026, 12, 8, 19, 45))
    assert res.exit_code == 0
    assert {c["name"] for c in res.copied} == {
        "抽出roid君1号_jpxquote_20261208_191500_0.xlsx", "抽出roid君1号_jpxquote_20261208_191500_1.xlsx"}
    j = run_judge(T, root=root, out_root=tmp_path / "out", history_dir=tmp_path / "h")
    assert j.exit_code == 0
    assert j.payload["summary"]["stop_high"]["n"] > 0


def test_judge_does_not_overwrite_files_used_for_the_prediction(world):
    _collect(world)
    out = world["out"]
    rel = _place(world["hand"] / "jpx_新規上場銘柄一覧.csv", out, f"raw/{T}/jpx_日報_株式相場表.csv")
    raw = world["root"] / "data" / "raw" / T
    (raw / "jpx_日報_株式相場表.csv").write_text("予想に使った日報", encoding="utf-8")
    rec = json.loads((raw / "collect.json").read_text(encoding="utf-8"))
    rec["names"].append("jpx_日報_株式相場表.csv")
    (raw / "collect.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    _manifest(out, "batch_stop", f"{T}T20:00:00", f"{T}T20:05:00", [(rel, "raw", f"{T}T20:01:00")])
    res = run_collect(T, purpose="judge", root=world["root"], extractor_out=out,
                      now=datetime(2026, 12, 8, 20, 10))
    assert "jpx_日報_株式相場表__judge.csv" in {c["name"] for c in res.copied}
    assert (raw / "jpx_日報_株式相場表.csv").read_text(encoding="utf-8") == "予想に使った日報"


def test_missing_pre_batch_is_not_read_yet(world):
    for p in (world["out"] / "manifest").glob("*batch_stop_pre.json"):
        p.unlink()
    res = _collect(world)
    assert res.exit_code == 1 and not res.ready
    raw = world["root"] / "data" / "raw" / T
    assert collect_state(raw) == WAITING and not ready_state(raw)[0]
    # このあと人がファイルを足したら、書き終わりを確かめて読む
    (raw / "pts_Japannext_20261207_FSA四本値_夜.csv").write_bytes(
        next(world["hand"].glob("*FSA四本値_夜.csv")).read_bytes())
    ok, why = ready_state(raw)
    assert not ok and "書き込み中" in why
    assert ready_state(raw, now=time.time() + 61)[0]
    assert any("batch_stop_pre の取得記録が無い" in w for w in res.warnings)


def test_waits_for_the_pre_batch(world):
    pre = next((world["out"] / "manifest").glob("*batch_stop_pre.json"))
    body = pre.read_text(encoding="utf-8")
    pre.unlink()
    calls = []

    def sleep(sec):
        calls.append(sec)
        pre.write_text(body, encoding="utf-8")               # 待っている間に予想直前が終わる

    res = _collect(world, wait_min=30, sleep=sleep, poll_sec=60)
    assert calls == [60] and res.ready


def test_hand_made_folder_is_left_alone(world):
    raw = world["root"] / "data" / "raw" / T
    shutil.copytree(world["hand"], raw)
    before = sorted(p.name for p in raw.iterdir())
    res = _collect(world)
    assert res.ready and any("手で置いたフォルダ" in w for w in res.warnings)
    assert sorted(p.name for p in raw.iterdir()) == before
    res = _collect(world, force=True)
    assert (raw / "collect.json").exists()


def test_incomplete_hand_folder_is_filled(world):
    raw = world["root"] / "data" / "raw" / T
    shutil.copytree(world["hand"], raw)
    for p in raw.glob("*FSA四本値_*.csv"):
        p.unlink()
    res = _collect(world)
    assert res.ready and not res.missing and (raw / "collect.json").exists()


def test_not_read_while_collecting_or_after_a_crash(world, monkeypatch):
    """コピーの途中は読ませない。途中で止まってもそのままで、もう一度集めれば読める。"""
    from stoppred import collect as M
    raw = world["root"] / "data" / "raw" / T
    real, seen = M._copy, []

    def copy(src, dst):
        seen.append(ready_state(raw, now=time.time() + 3600))
        if len(seen) == 3:
            raise OSError("途中で止まった")
        return real(src, dst)
    for first in (True, False):                              # 初めて集めるときも、集め直すときも
        seen.clear()
        monkeypatch.setattr(M, "_copy", copy)
        with pytest.raises(OSError):
            _collect(world)
        assert [ok for ok, _ in seen] == [False] * 3 and "集めている途中" in seen[0][1]
        assert not ready_state(raw, now=time.time() + 3600)[0]
        monkeypatch.setattr(M, "_copy", real)
        assert _collect(world).ready and ready_state(raw)[0]


def test_folder_made_by_the_previous_version(world):
    """前の版が集めたフォルダ（collect.json に state が無く _READY がある）も、_READY を消しても読める。"""
    _collect(world)
    raw = world["root"] / "data" / "raw" / T
    rec = json.loads((raw / "collect.json").read_text(encoding="utf-8"))
    del rec["state"]
    (raw / "collect.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    (raw / "_READY").touch()
    assert ready_state(raw)[0] and discover(raw).missing_required() == []
    (raw / "_READY").unlink()
    assert ready_state(raw)[0]
    (raw / "_READY").touch()
    _collect(world)                                          # 集め直すと、残っていた _READY は片付く
    assert ready_state(raw)[0] and not (raw / "_READY").exists()


def test_no_manifest_folder_does_nothing(world, tmp_path):
    res = run_collect(T, root=world["root"], extractor_out=tmp_path / "nowhere", wait_min=30,
                      now=datetime(2026, 12, 8, 6, 0), sleep=lambda s: pytest.fail("待った"))
    assert res.exit_code == 1 and not res.ready
    assert not (world["root"] / "data" / "raw" / T).exists()


def test_rerun_removes_files_it_placed_before(world):
    _collect(world)
    raw = world["root"] / "data" / "raw" / T
    for p in (world["out"] / "manifest").glob("*batch_stop_pre.json"):
        rec = json.loads(p.read_text(encoding="utf-8"))
        rec["files"] = [f for f in rec["files"] if "FSA四本値_昼" not in f["path"]]
        p.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    _collect(world)
    assert not (raw / "pts_Japannext_20261207_FSA四本値_昼.csv").exists()


def test_holiday(world):
    with pytest.raises(HolidayError):
        run_collect("2026-12-06", root=world["root"], extractor_out=world["out"])


def test_cli(world, capsys):
    from stoppred.__main__ import main
    code = main(["collect", "--date", T, "--extractor-out", str(world["out"]), "--root", str(world["root"]),
                 "--dry-run"])
    out = capsys.readouterr().out
    assert code == 0
    assert "📌 limit_master は jax_JAX_全銘柄_ナイト.csv を使う" in out


def test_tdnet_disclosure_is_read(tmp_path):
    """抽出ロイド君の TDnet 原本（tdnet_YYYYMMDD.csv）を適時開示として読む。開示日時＝公開日＋時刻。"""
    from synth import make_raw, settle
    from stoppred.features import build
    raw = make_raw(tmp_path / "raw" / T, with_result_quote=False)
    for p in raw.glob("抽出roid君1号_jpxdetail_*.xlsx"):
        p.unlink()
    q = pd.read_excel(next(raw.glob("抽出roid君1号_jpxquote_*_0.xlsx")), dtype=str)
    code = q.iloc[0]["コード"]
    pd.DataFrame({
        "時刻": ["15:30", "16:00"], "証券コード": [code, "9999"], "コード": [code + "0", "99990"],
        "会社名": ["A社", "B社"], "表題": ["業績予想の上方修正に関するお知らせ", "役員人事"],
        "XBRL": ["", ""], "取引所": ["東", "東"], "更新履歴": ["", ""],
    }).to_csv(raw / "tdnet_20261207.csv", index=False, encoding="utf-8")
    settle(raw)
    fs = build(T, raw, root=ROOT, history_dir=tmp_path / "h")
    row = fs.table.loc[fs.table["code"] == code].iloc[0]
    assert row["material_good"]
    assert not fs.meta["material_incomplete"]
    assert fs.meta.get("material_full_list") == "tdnet"
    assert any(g["name"] == "disclosure_tdnet" for g in fs.meta["gates"])
