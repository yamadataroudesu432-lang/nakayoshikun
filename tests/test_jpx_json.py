"""JPX株価_<コード>.json（12/09 から raw に入る1銘柄1ファイル）を jpxquote の表にまとめる。"""
from pathlib import Path

import pandas as pd

from stoppred.loaders.jpx_json import frames_by_date, is_quote_json

FIX = Path(__file__).parent / "fixtures" / "jpx_json"


def test_is_quote_json():
    assert is_quote_json(Path("JPX株価_1301.json"))
    assert is_quote_json(Path("JPX株価_285A__211212_dc5f311e.json"))
    assert not is_quote_json(Path("JPX株価_該当なし_1909.json"))
    assert not is_quote_json(Path("jax_JAX_全銘柄_デイ.csv"))


def test_frames_by_date_real_files():
    out = frames_by_date(sorted(FIX.glob("*.json")))
    assert len(out) == 1
    name, raw = out[0]
    assert "2026/12/09" in name
    df = pd.DataFrame(raw.values[1:], columns=raw.values[0]).set_index("証券コード")
    r = df.loc["1301"]
    # 12/09 の極洋: 始値 4,540・高値 4,600・安値 4,530・終値 4,585・前日終値 4,535・前日比 +50
    assert (r["始値"], r["高値"], r["安値"], r["現在値"], r["前日終値"], r["前日比"]) == \
        ("4,540", "4,600", "4,530", "4,585", "4,535", "+50")
    assert r["市場区分"] == "プライム" and r["業種"] == "水産・農林業"
    assert df.index.is_unique          # 同じ銘柄の版は1つだけ（該当なしは読まない）


def test_judge_copy_is_read_with_its_own_date(tmp_path):
    """collect --for judge は同じ名前の JSON を「…__judge.json」で足す。答え側の日付として読めること。"""
    import json
    import os
    import shutil

    assert is_quote_json(Path("JPX株価_1301__judge.json"))
    assert is_quote_json(Path("JPX株価_1301__211212_dc5f311e__judge.json"))
    src = FIX / "JPX株価_1301.json"
    shutil.copy2(src, tmp_path / src.name)                      # 予想側（12/09）
    obj = json.loads(src.read_text(encoding="utf-8-sig"))
    rec = obj["section1"]["data"]["1301/T"]
    rec.update(ZXD="2026/12/10", PRP="4,585", DPP="4,600")      # 答え側（12/10）
    judge = tmp_path / "JPX株価_1301__judge.json"
    judge.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    st = (tmp_path / src.name).stat()
    os.utime(judge, (st.st_atime, st.st_mtime + 60))            # 後から足した方が新しい
    out = frames_by_date(sorted(tmp_path.glob("*.json")))
    assert [name.split("（")[1].split("・")[0] for name, _ in out] == ["2026/12/09", "2026/12/10"]
    df = pd.DataFrame(out[1][1].values[1:], columns=out[1][1].values[0]).set_index("証券コード")
    assert (df.loc["1301", "前日終値"], df.loc["1301", "現在値"]) == ("4,585", "4,600")


def test_json_is_preferred_over_partial_jpxquote_book(tmp_path):
    """12/10 の実例: jpxquote の残り190行の冊だけがあっても、全銘柄そろった JSON を使う。"""
    import shutil
    from stoppred.core.discover import discover
    for p in FIX.glob("JPX株価_[0-9]*.json"):
        shutil.copy(p, tmp_path / p.name)
    (tmp_path / "抽出roid君1号_jpxquote_20261210_184849.xlsx").write_bytes(b"dummy")
    inv = discover(tmp_path, require_ready=False)
    names = [f.name for f in inv.files["quote_today"]]
    assert names and all(n.startswith("JPX株価_") for n in names)
