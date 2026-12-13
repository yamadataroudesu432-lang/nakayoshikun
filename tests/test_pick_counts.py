"""予想する銘柄数（上昇・下落それぞれ 0〜10。config/control.toml の [count]、設定 → 銘柄数）。"""
from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

import pytest

from stoppred import control as C
from stoppred.core.datefmt import JST

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "root"
    for d in ("config", "strategies", "schemas", "plugins"):
        shutil.copytree(ROOT / d, root / d)
    for p in (root / "config").glob("*.local.toml"):
        p.unlink()
    return root


def _body(n_up=10, n_down=10, judged=False):
    def row(code, rank, d):
        r = {"code": code, "rank": rank, "name": f"銘柄{code}", "base": 1000 + rank, "prev_close": 1000 + rank,
             "stop": 1300, "conditions": "①", "confidence": "◎", "hit_rate": 0.5}
        if judged:
            r.update({"mark": "◎" if rank % 2 else "×", "return": 0.1 if d == "up" else -0.1, "remark": ""})
        return r
    return {"target_date": "2026-12-08",
            "stop_high": [row(str(1000 + i), i, "up") for i in range(1, n_up + 1)],
            "stop_low": [row(str(2000 + i), i, "down") for i in range(1, n_down + 1)]}


# ---------------------------------------------------------------- 設定
def test_counts_default_normalize_and_persist(world):
    assert C.pick_counts(C.load_control(world)) == {"up": 10, "down": 10}          # 既定は今までどおり
    assert C.pick_counts({"count": {"up": -1, "down": 99}}) == {"up": 0, "down": 10}
    assert C.pick_counts({"count": {"up": "３", "down": "abc"}}) == {"up": 3, "down": 10}
    assert C.pick_counts({"count": {"up": 7}}) == {"up": 7, "down": 10}
    C.save_control(world, {"count": {"up": 3, "down": 0}})
    assert "[count]" in (world / "config" / C.LOCAL).read_text(encoding="utf-8")
    assert C.pick_counts(root=world) == {"up": 3, "down": 0}                       # 次に読んでも同じ
    C.save_control(world, {"image": {"split": "separate"}})                         # ほかの節を保存しても残る
    assert C.pick_counts(root=world) == {"up": 3, "down": 0}


def test_strategy_n_for():
    from stoppred.strategies.base import StrategyConfig
    cfg = StrategyConfig(name="x", title="x", horizon_days=1, directions=["up", "down"], n=10)
    assert cfg.n_for("up") == 10                                                   # 設定が無ければ n
    cfg.n_by_dir = {"up": 3, "down": 0}
    assert cfg.n_for("up") == 3 and cfg.n_for("down") == 0
    cfg.n = 2                                                                      # --n は上限として効く
    assert cfg.n_for("up") == 2


# ---------------------------------------------------------------- 予想
def test_predict_follows_counts(world, synth_raw):
    from stoppred import api
    now = datetime(2026, 12, 8, 7, 0, tzinfo=JST)
    kw = dict(raw_dir=synth_raw, root=world, now=now, history_dir=world / "h", notify=False)
    api.run_predict("2026-12-08", **kw)
    d = world / "out" / "2026-12-08" / "stop_next_day"
    full = json.loads((d / "predict.json").read_text(encoding="utf-8"))
    assert full["image"]["counts"] == {"up": 10, "down": 10}
    up10 = [r["code"] for r in full["stop_high"]]
    down10 = [r["code"] for r in full["stop_low"]]
    assert len(up10) >= 3 and len(down10) >= 2, (len(up10), len(down10))

    C.save_control(world, {"count": {"up": 2, "down": 0}})
    api.run_predict("2026-12-08", **kw)
    p = json.loads((d / "predict.json").read_text(encoding="utf-8"))
    assert [r["code"] for r in p["stop_high"]] == up10[:2]                          # 上から2銘柄（並びは同じ）
    assert p["stop_low"] == []                                                     # 0 の側は出さない
    assert p["image"]["counts"] == {"up": 2, "down": 0}
    assert not any("S安" in w and "未満" in w for w in p.get("warnings", []))       # 0 にした側は「不足」と言わない

    C.save_control(world, {"count": {"up": 0, "down": 1}})
    api.run_predict("2026-12-08", **kw)
    p = json.loads((d / "predict.json").read_text(encoding="utf-8"))
    assert p["stop_high"] == [] and [r["code"] for r in p["stop_low"]] == down10[:1]


def test_up_only_patterns_use_up_count():
    import pandas as pd
    from stoppred.strategies.registry import load_strategy
    st = load_strategy("hold_1week", ROOT)
    st.cfg.n_by_dir = {"up": 0, "down": 10}
    out = st.score(pd.DataFrame({"code": ["1"]}), st.cfg)
    assert out.empty and not st.warnings                                           # 0 なら何も出さず警告もしない


# ---------------------------------------------------------------- 画像・見本
def test_sheet_build_cuts_rows(tmp_path):
    from stoppred import sheet as SH
    body = _body()
    keys = ["date", "direction", "code", "name", "base"]
    g = SH.build(body, judged=False, keys=keys, counts={"up": 3, "down": 5})
    assert [len(x.rows) for x in g] == [3, 5]
    assert [r.rid for r in g[0].rows] == ["1001", "1002", "1003"]                  # 予想の上から
    g = SH.build(body, judged=False, keys=keys, counts={"up": 0, "down": 5})
    assert [x.direction for x in g] == ["down"]
    assert [len(x.rows) for x in SH.build(body, judged=False, keys=keys)] == [10, 10]   # counts 無しは全部


def test_image_height_follows_counts_and_default_unchanged(tmp_path):
    pytest.importorskip("PIL")
    from PIL import Image, ImageChops
    from stoppred import imaging as I
    out = tmp_path / "out"
    cfg = C.load_control(tmp_path)
    body = _body(judged=True)
    # 既定（10・10）は今までと同じ絵（counts を渡さない描き方と画素まで同じ・仕様の大きさ）
    paths, why = I.write_images(tmp_path, out, kind="judge", body=body, cfg=cfg)
    a = Image.open(paths[0]).convert("RGB")
    assert not why and a.size == (3354, 1638)
    b = I.render(body, judged=True, spec=C.image_spec(cfg, True), dirs=["up", "down"], day_text="2026/12/08",
                 root=tmp_path, cfg_image=cfg["image"]).convert("RGB")
    assert ImageChops.difference(a, b).getbbox() is None
    assert I.check_image(a, ncols=8, rows_per_block=[10, 10]) == []

    # 上昇3・下落5: 幅は同じ、高さは行の数だけ（1行 62px）
    cfg["count"] = {"up": 3, "down": 5}
    paths, why = I.write_images(tmp_path, out, kind="judge", body=body, cfg=cfg)
    c = Image.open(paths[0])
    assert c.size == (3354, 1638 - I.ROW_H * (20 - 8))
    assert I.check_image(c, ncols=8, rows_per_block=[3, 5], counts=[3, 5]) == []
    assert I.check_image(c, ncols=8, rows_per_block=[3, 5])                        # 10 を期待すると知らせる
    px = c.convert("RGB")
    head, row = I.HEAD_H, I.ROW_H
    y_up = I.OUTER_W // 2 + head + row                                             # 上昇ブロックの中
    y_down = I.OUTER_W // 2 + head + 3 * row + head + 2 * row                      # 下落ブロックの中
    assert px.getpixel((400, y_up)) == (0xFF, 0, 0) and px.getpixel((400, y_down)) == (0, 0, 0xFF)

    # 別々の2枚・下落 0: 上昇だけ書き、前に書いた下落の絵は消す
    cfg["image"]["split"] = "separate"
    cfg["count"] = {"up": 10, "down": 10}
    paths, _ = I.write_images(tmp_path, out, kind="predict", body=body, cfg=cfg)
    assert {p.name for p in paths} == {"image_predict_up.png", "image_predict_down.png"}
    cfg["count"] = {"up": 4, "down": 0}
    paths, why = I.write_images(tmp_path, out, kind="predict", body=body, cfg=cfg)
    assert [p.name for p in paths] == ["image_predict_up.png"] and not why
    assert not (out / "image_predict_down.png").exists()
    assert Image.open(paths[0]).height == I.OUTER_W // 2 * 0 + I.image_size(0, [4], False)[1]

    # どちらも 0: 書かずに理由を返す
    cfg["count"] = {"up": 0, "down": 0}
    paths, why = I.write_images(tmp_path, out, kind="predict", body=body, cfg=cfg)
    assert paths == [] and "0" in why
