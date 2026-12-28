"""朝の一括で取った 相場情報_夜（取った時刻までの夜間取引）を collect が集め、FSA四本値_夜 が無い朝の代わりに使う（KI-64）。"""
from datetime import date

import pandas as pd
import pytest

from test_collect import D, T, _collect, _manifest, world  # noqa: F401
from synth import settle
from test_day_ref import _board
from stoppred.api import run_predict
from stoppred.loaders.day_ref import find_board

BOARD = f"pts_Japannext_{T}_相場情報_夜.csv"


def _add_board(world, *, ratio=1.004, name=BOARD, fsa: bool = False):  # noqa: F811
    """朝の一括に 相場情報_夜 を足す。fsa=False なら、朝の FSA四本値_夜 はまだ前の日の分しか無い。"""
    import json
    out = world["out"]
    q = pd.concat([pd.read_excel(p, dtype={"コード": str}) for p in sorted(out.glob("抽出roid君1号_jpxquote_20261207*.xlsx"))],
                  ignore_index=True)
    folder = out / "raw" / T
    _board(folder, name, q, (q["現在値"].astype(float) * ratio).round(1))
    rec = next((out / "manifest").glob("*_batch_stop_pre.json"))
    body = json.loads(rec.read_text(encoding="utf-8"))
    if not fsa:
        old = "pts_Japannext_2026-12-04_FSA四本値_夜.csv"
        for f in body["files"]:
            if "FSA四本値_夜" in f["path"]:
                (out / f["path"]).rename(folder / old)
                f["path"] = f"raw/{T}/{old}"
    body["files"].append({**body["files"][0], "path": f"raw/{T}/{name}", "saved_at": f"{T}T05:35:00"})
    rec.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")


def _predict(world, tmp_path):  # noqa: F811
    res = run_predict(T, root=world["root"], out_root=tmp_path / "o", write=False, history_dir=tmp_path / "h")
    return res, {i["logical"]: i for i in (res.payload or {}).get("data_quality", {}).get("items", [])}


def _stops(world, tmp_path) -> bool:  # noqa: F811
    """別の日の夜間PTSしか無いとき、今までどおり予想を出さずに止まるか。"""
    out, _ = _predict(world, tmp_path)
    return out.exit_code == 2 and "2026-12-04" in str(out.context.error)


@pytest.mark.parametrize("name", [BOARD, f"pts_Japannext_{T}_相場情報_夜__053512_abcdef12.csv"])
def test_board_is_collected_and_used(world, tmp_path, name):  # noqa: F811
    _add_board(world, name=name)
    res = _collect(world)
    assert res.exit_code == 0 and (res.raw_dir / name).exists()
    out, items = _predict(world, tmp_path)
    assert out.context.error is None and items["pts_night"]["source_file"] == name


def test_board_is_not_used_when_the_fsa_is_out(world, tmp_path):  # noqa: F811
    _add_board(world, fsa=True)
    _collect(world)
    assert "pts_night" not in _predict(world, tmp_path)[1]


def test_board_of_another_day_is_not_used(world, tmp_path):  # noqa: F811
    _add_board(world, ratio=1.05)
    _collect(world)
    assert _stops(world, tmp_path)


def test_board_of_the_target_day_is_not_used_outside_collect(world, tmp_path):  # noqa: F811
    """予想日の日付のものは予想日の夜かもしれない。collect が締め切りまでに集めたと分かるときだけ使う。"""
    _add_board(world)
    res = _collect(world)
    (res.raw_dir / "collect.json").unlink()
    settle(res.raw_dir)
    assert _stops(world, tmp_path)


def test_board_after_the_deadline_or_for_judging_is_left_out(world):  # noqa: F811
    _add_board(world)
    late = f"raw/{T}/pts_Japannext_{T}_相場情報_夜__181500_abcdef12.csv"
    (world["out"] / late).write_text("x", encoding="utf-8")
    _manifest(world["out"], "jpts", f"{T}T18:00:00", f"{T}T18:20:00", [(late, "raw", f"{T}T18:15:00")])
    names = {c["name"] for c in _collect(world).copied}
    assert BOARD in names and late.rsplit("/", 1)[1] not in names
    judged = _collect(world, purpose="judge")
    assert not any("相場情報" in c["name"] for c in judged.copied)


def test_find_board_takes_the_retaken_one():
    a, b = BOARD, BOARD.replace(".csv", "__061000_abcdef12.csv")
    assert find_board([b, a], date.fromisoformat(D), date.fromisoformat(T)) == b
