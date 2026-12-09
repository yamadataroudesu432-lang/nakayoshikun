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
