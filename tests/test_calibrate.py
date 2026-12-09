"""較正（B）。履歴から到達率表の更新案を作り、設定ファイルは書き換えないこと。"""
import tomllib

import pandas as pd

from conftest import ROOT
from stoppred.evaluate.calibrate import run_calibrate


def _hist(tmp_path, n=30):
    d = tmp_path / "hist" / "stop_next_day"
    d.mkdir(parents=True)
    rows = []
    for i in range(n):
        rows.append({"date": f"2026-12-{i % 5 + 1:02d}", "trade_date": "", "direction": "up",
                     "rank": i % 10 + 1, "code": f"{1300 + i}", "name": "x",
                     "conditions": "③" if i % 2 else "①③・配分", "confidence": "△",
                     "r": 0.3 if i % 2 else 0.95, "hit_rate": 0.2, "pts_session": "night",
                     "reference": False, "mark": "◎" if i % 3 == 0 else "×", "return": 0.01,
                     "pnl_100": 1, "reached": i % 3 == 0})
    rows.append({**rows[0], "code": "9999", "reference": True, "conditions": "", "mark": "☆"})
    rows.append({**rows[0], "code": "9998", "mark": "－"})          # 結果なしは数えない
    pd.DataFrame(rows).to_csv(d / "records.csv", index=False, encoding="utf-8-sig")
    return tmp_path / "hist"


def test_calibrate_proposal(tmp_path):
    before = (ROOT / "strategies" / "stop_next_day.toml").read_bytes()
    res = run_calibrate(history_dir=_hist(tmp_path), out_root=tmp_path / "out")
    assert (ROOT / "strategies" / "stop_next_day.toml").read_bytes() == before   # 自動で書き換えない
    c = res.combo.set_index("key")
    assert c.loc["①③", "n"] == 15 and c.loc["①③", "status"] == "更新案"        # 配分は外して数える
    assert c.loc["①②③", "status"].startswith("据え置き")
    toml_path, csv_path = res.written
    prop = tomllib.loads(toml_path.read_text(encoding="utf-8"))
    assert prop["hit_rate"]["combo"]["③"]["rate"] == round(5 / 15, 3)
    assert prop["hit_rate"]["combo"]["①②③"] == {"rate": 0.864, "n": 22}         # 据え置きは今の値
    assert len(prop["hit_rate"]["r_bands"]) == 5
    assert csv_path.exists()
    assert res.extra.set_index("key").loc["reference_rate", "n"] == 1


def test_calibrate_empty(tmp_path):
    res = run_calibrate(history_dir=tmp_path / "none", out_root=tmp_path / "out")
    assert (res.combo["n"] == 0).all() and "履歴なし" in res.lines[0]


def test_calibrate_from_records(tmp_path):
    """過去の予想記録から数え直すと、組み合わせ別・参考の到達率が toml（設計書 3.3・3.5）と一致する。"""
    rec = ROOT / "tests" / "fixtures" / "records" / "予想記録.csv"
    res = run_calibrate(records=rec, start="2026-10-09", out_root=tmp_path, write=False)
    c = res.combo.set_index("key")
    for key in ("①②③", "①③", "②③", "②", "③", "④"):
        assert round(float(c.loc[key, "rate_new"]), 3) == c.loc[key, "rate_old"], key
    ex = res.extra.set_index("key")
    assert ex.loc["reference_rate", "n"] == 83
    assert round(float(ex.loc["reference_rate", "rate_new"]), 3) == 0.024


def test_calibrate_from_backtest_rows(tmp_path):
    """backtest の rows.csv から較正できる。値幅表代用の行と結果なし（－）は数えない。"""
    import pandas as pd
    from stoppred.evaluate.calibrate import history_from_backtest, run_calibrate
    rows = pd.DataFrame({
        "date": ["2026-11-04"] * 4, "direction": ["up", "up", "down", "up"],
        "code": ["1001", "1002", "1003", "1004"], "conditions": ["①③", "③", "④", "③"],
        "r": [1.0, 0.3, 0.1, 0.3], "mark": ["◎", "×", "－", "☆"],
        "reference": [False] * 4, "pts_session": ["night"] * 4,
        "price_table_substitute": [False, False, False, True],
    })
    p = tmp_path / "rows.csv"
    rows.to_csv(p, index=False, encoding="utf-8-sig")
    h = history_from_backtest(p)
    assert list(h["code"]) == ["1001", "1002"] and list(h["reached"]) == [True, False]
    res = run_calibrate(backtest_rows=p, write=False)
    assert "2 件" in res.lines[0] or "条件該当 2 件" in res.lines[0]


def test_records_csv_concatenated(tmp_path):
    """2本の CSV が改行なし・BOM 付きでつながったファイル（2026-12-08 の添付の実例）も読める。"""
    from stoppred.evaluate.calibrate import history_from_records, read_records_csv
    rec = ROOT / "tests" / "fixtures" / "records" / "予想記録.csv"
    space = ROOT / "tests" / "fixtures" / "records" / "提供スペース_20261207.csv"
    a = rec.read_bytes().rstrip(b"\r\n")                 # 最終行の改行なし
    joined = tmp_path / "joined.csv"
    joined.write_bytes(a + space.read_bytes())           # 2本目は BOM から始まる
    base = read_records_csv(rec)
    got = read_records_csv(joined)
    assert got.shape == base.shape == (680, 18)
    assert got.fillna("").astype(str).equals(base.fillna("").astype(str))
    assert history_from_records(joined).equals(history_from_records(rec))
    # 同じ見出しが途中にもう一度ある（BOM なしで2本を足した）ときも見出し行は読まない
    twice = tmp_path / "twice.csv"
    lines = rec.read_text(encoding="utf-8-sig").splitlines()
    twice.write_text("\n".join(lines + lines[:1] + lines[1:3]) + "\n", encoding="utf-8")
    assert len(read_records_csv(twice)) == 682
