"""抽出ロイド君の「分割保存」で届く jpxquote（抽出roid君1号_jpxquote_分割01_<日時>.xlsx …＋最後の残り）。

抽出ロイド君 core/chunk.py は行数が上限に達するたびに jpxquote_分割NN として書き出し、残りを
抽出roid君1号_jpxquote_<日時>.xlsx に書く。1冊のシートは JPX株価_現在値・JPX株価_日足（10万行を超えると
2025年・2026年…の年ごとのシート）・JPX株価_投資指標。仲良し君は［JPX株価_現在値］だけを全冊から読んで縦に結合する。
"""
import pandas as pd

from test_quote_substitute import QUOTE, _drop, _predict, _quote
from synth import settle


def _daily(codes) -> pd.DataFrame:
    rows = [{"証券コード": c, "日付": d, "始値": 100, "高値": 110, "安値": 90, "終値": 105, "売買高": 1000,
             "備考コード": "", "信用売残": 0, "信用買残": 0, "信用売残金額": 0, "信用買残金額": 0}
            for c in codes for d in ("2025/12/26", "2026/12/04", "2026/12/07")]
    return pd.DataFrame(rows)


def _index(codes) -> pd.DataFrame:
    return pd.DataFrame([{"証券コード": c, "決算期": "2026/03", "連単種別": "連結", "EPS": 10,
                          "1株当たり純資産": 100, "ROE": 5, "PER": 10, "PBR": 1, "年間配当金": 20,
                          "発行済株式数_千株": 1000} for c in codes])


def write_split(raw, q: pd.DataFrame, n_parts: int = 3) -> list[str]:
    """抽出ロイド君の実出力に合わせた形（見出しは core/jpxquote.py _QUOTE_FIELDS の名前）。"""
    cur = pd.DataFrame({"証券コード": q["コード"], "銘柄名": q["銘柄名"], "市場区分": q["市場区分"],
                        "業種": q["業種"], "日付": "2026/12/07", "現在値": q["現在値"], "始値": q["始値"],
                        "高値": q["高値"], "安値": q["安値"], "前日終値": q["前日終値"], "前日比": q["前日比"],
                        "売買高": q["売買高"], "売買代金": q["売買代金"]})
    step = -(-len(cur) // n_parts)
    names = []
    for i in range(n_parts):
        part = cur.iloc[i * step:(i + 1) * step]
        last = i == n_parts - 1
        name = (f"抽出roid君1号_jpxquote_20261207_18{i:02d}00.xlsx" if last
                else f"抽出roid君1号_jpxquote_分割{i + 1:02d}_20261207_18{i:02d}00.xlsx")
        with pd.ExcelWriter(raw / name) as w:
            part.to_excel(w, sheet_name="JPX株価_現在値", index=False)
            d = _daily(part["証券コード"])
            for y in ("2025", "2026"):
                d[d["日付"].str.startswith(y)].to_excel(w, sheet_name=f"{y}年", index=False)
            _index(part["証券コード"]).to_excel(w, sheet_name="JPX株価_投資指標", index=False)
        names.append(name)
    settle(raw)
    return names


def test_split_books_are_found_and_joined(synth_raw, tmp_path):
    from stoppred.core.discover import discover
    q = _quote(synth_raw)
    _drop(synth_raw, QUOTE)
    names = write_split(synth_raw, q)
    inv = discover(synth_raw, require_ready=False)
    found = {f.name for f in inv.files["quote_today"]}
    assert set(names) <= found                       # 分割01・02と残りの3冊とも拾う
    res = _predict(synth_raw, tmp_path)
    assert res.context.error is None
    assert not any("jpxquote" in w and "使わない" in w for w in res.payload["warnings"])


def test_split_gives_same_prediction_as_two_books(synth_raw, tmp_path):
    base = _predict(synth_raw, tmp_path / "a")
    q = _quote(synth_raw)
    _drop(synth_raw, QUOTE)
    write_split(synth_raw, q)
    res = _predict(synth_raw, tmp_path / "b")
    assert res.exit_code == base.exit_code
    assert res.context.error is None
    for k in ("stop_high", "stop_low"):
        assert res.payload[k] == base.payload[k]


def test_summary_only_book_is_skipped(synth_raw, tmp_path):
    """行数がちょうど割り切れると、最後の冊は「N本に分割して保存」の1シート（JPX株価情報）だけになる。"""
    base = _predict(synth_raw, tmp_path / "a")
    q = _quote(synth_raw)
    _drop(synth_raw, QUOTE)
    names = write_split(synth_raw, q)
    last = synth_raw / names[-1]
    last.rename(synth_raw / names[-1].replace("jpxquote_", "jpxquote_分割03_"))
    with pd.ExcelWriter(last) as w:
        pd.DataFrame([{"結果": "3本に分割して保存", "合計行数": 1}]).to_excel(w, sheet_name="JPX株価情報", index=False)
    settle(synth_raw)
    res = _predict(synth_raw, tmp_path / "b")
    assert res.context.error is None
    for k in ("stop_high", "stop_low"):
        assert res.payload[k] == base.payload[k]
    assert not any("jpxquote" in w for w in res.payload["warnings"])     # まとめの冊は警告にしない
    from stoppred.core.diagnose import diagnose_file
    d = diagnose_file(last, target_date="2026-12-08")
    assert d.ok and not d.problems and "中身の無い冊" in d.verdict      # 修復プロンプトの対象にしない


def test_sheet_name_without_underscore():
    """「JPX株価現在値」（_ なし）や全角の違いでも同じシートとして読む。違うシートは当てない。"""
    from stoppred.core.discover import find_sheet, is_summary_book
    assert find_sheet(["JPX株価現在値", "2026年"], "JPX株価_現在値") == "JPX株価現在値"
    assert find_sheet(["ＪＰＸ株価＿現在値"], "JPX株価_現在値") == "ＪＰＸ株価＿現在値"
    assert find_sheet(["JPX株価_日足", "2026年"], "JPX株価_現在値") is None
    assert is_summary_book(["JPX株価情報"], ["JPX株価情報"])
    assert not is_summary_book(["JPX株価情報", "JPX株価_現在値"], ["JPX株価情報"])
    assert not is_summary_book(["JPX株価情報"], [])


def test_empty_jpxdetail_books_are_skipped_quietly():
    """12/07 の実物: jpxdetail の3冊はシート「JPX詳細」（取得なし・分割保存のまとめ）だけ。修復の対象にしない。"""
    from conftest import ROOT
    from stoppred.core.diagnose import diagnose_file
    fix = ROOT / "tests" / "fixtures" / "2026-12-07"
    for name in ("抽出roid君1号_jpxdetail_20261207_124518.xlsx", "抽出roid君1号_jpxdetail_20261207_125308.xlsx"):
        d = diagnose_file(fix / name, target_date="2026-12-07")
        assert d.ok and not d.problems and "中身の無い冊" in d.verdict


def test_disclosure_load_has_no_warning_for_empty_books(tmp_path):
    import shutil
    from conftest import ROOT
    from stoppred.core.discover import discover
    from stoppred.loaders import load_all
    fix = ROOT / "tests" / "fixtures" / "2026-12-07"
    for p in fix.glob("抽出roid君1号_jpxdetail_*.xlsx"):
        shutil.copy(p, tmp_path / p.name)
    inv = discover(tmp_path, ROOT / "config" / "sources.toml", require_ready=False)
    t, ctx = load_all(inv, "2026-12-07", only=["disclosure"], allow_missing=True)
    assert len(t["disclosure"]) > 0
    assert not any("jpxdetail" in w and "使わない" in w for w in ctx.warnings)
