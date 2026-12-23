"""新しい銘柄を探す（scout）とローカルAI（任意）。AI は偽のサーバーで確かめる（本物の AI は要らない）。"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pandas as pd
import pytest

from conftest import ROOT
from stoppred.ai import AIError, LocalAI, load_ai_config, save_ai_local
from stoppred.ai.client import parse_json
from stoppred.scout import predicted_codes, run_scout, screen


def _row(code, **kw):
    base = {"code": code, "name": f"銘柄{code}", "market": "グロース", "sector33": "情報・通信業",
            "in_universe": True, "halted": False, "tob": False, "today_base_px": 1000.0, "open": 1000.0,
            "high": 1000.0, "low": 1000.0, "close": 1000.0, "value": 1e9, "today_stop_high": 1150.0,
            "today_stop_low": 850.0, "closed_stop_high": False, "closed_stop_low": False,
            "touched_stop_high": False, "touched_stop_low": False, "r_up": 0.0, "r_down": 0.0,
            "material_good": False, "material_bad": False, "material_text": "", "short_long_ratio": None,
            "short_change": None, "sector_rank_up": 20.0, "sector_rank_down": 20.0}
    base.update(kw)
    return base


@pytest.fixture
def table():
    return pd.DataFrame([
        _row("1001", material_good=True, material_text="好材料: 上方修正", r_up=0.6, close=1100.0, high=1100.0, low=990.0),
        _row("1002", touched_stop_high=True, high=1150.0, close=1080.0, low=1000.0, sector_rank_up=1.0),
        _row("1003", material_bad=True, r_down=0.8, close=900.0, low=900.0, high=1000.0),
        _row("1004", material_good=True, r_up=0.9, in_universe=False),          # 対象外
        _row("1005", material_good=True, r_up=0.9, value=1e6),                  # 売買代金が少ない
        _row("1006", r_up=0.1),                                                 # 兆しが弱い
        _row("1007", material_good=True, r_up=0.9),                             # 今日の予想に入っている
    ])


def test_screen_is_deterministic_and_filters(table):
    cfg = load_ai_config(Path("/nonexistent"))["scout"]
    a = screen(table, cfg, exclude={"1007"})
    b = screen(table.sample(frac=1, random_state=1), cfg, exclude={"1007"})
    pd.testing.assert_frame_equal(a, b)
    up = a[a.direction == "上昇"]
    assert list(up.code) == ["1001", "1002"]
    assert list(a[a.direction == "下落"].code) == ["1003"]
    assert "好材料" in up.iloc[0].signals and "PTS" in up.iloc[0].signals
    assert not set(a.code) & {"1004", "1005", "1006", "1007"}


def test_predicted_codes_reads_every_strategy(tmp_path):
    for st, code in (("stop_next_day", "7001"), ("hold_1week", "7002")):
        p = tmp_path / st
        p.mkdir()
        (p / "predict.json").write_text(json.dumps({"stop_high": [{"code": code}], "stop_low": []}), encoding="utf-8")
    assert predicted_codes(tmp_path) == {"7001", "7002"}


def test_ai_is_off_by_default_and_settings_persist(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "ai.toml").write_bytes((Path(__file__).parents[1] / "config" / "ai.toml").read_bytes())
    assert load_ai_config(tmp_path)["ai"]["enabled"] is False
    save_ai_local(tmp_path, {"enabled": True, "provider": "openai", "model": 'a"b', "bogus": 1})
    a = load_ai_config(tmp_path)["ai"]
    assert a["enabled"] is True and a["provider"] == "openai" and a["model"] == 'a"b' and "bogus" not in a
    save_ai_local(tmp_path, {"enabled": False})
    a = load_ai_config(tmp_path)["ai"]
    assert a["enabled"] is False and a["provider"] == "openai"


class _Fake(BaseHTTPRequestHandler):
    calls: list = []
    reply: str = ""

    def log_message(self, *a):
        pass

    def _send(self, obj):
        b = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path == "/api/tags":
            self._send({"models": [{"name": "tiny:1b"}]})
        elif self.path == "/v1/models":
            self._send({"data": [{"id": "local-model"}]})
        else:
            self.send_error(404)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).calls.append((self.path, body))
        codes = [ln.split("コード ")[1].split("、")[0] for ln in body["messages"][1]["content"].splitlines()
                 if ln.startswith("- コード ")]
        content = "<think>考え中</think>```json\n" + json.dumps(
            {"items": [{"code": c, "comment": f"{c} は材料あり", "risk": "地合い次第"} for c in codes]},
            ensure_ascii=False) + "\n```"
        if self.path == "/api/chat":
            self._send({"message": {"content": content}})
        elif self.path == "/v1/chat/completions":
            self._send({"choices": [{"message": {"content": content}}]})
        else:
            self.send_error(404)


@pytest.fixture
def fake_server():
    _Fake.calls = []
    srv = HTTPServer(("127.0.0.1", 0), _Fake)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


@pytest.mark.parametrize("provider,path", [("ollama", ""), ("openai", "/v1")])
def test_scout_with_local_ai(tmp_path, table, fake_server, provider, path):
    (tmp_path / "config").mkdir()
    save_ai_local(tmp_path, {"enabled": True, "provider": provider, "endpoint": fake_server + path})
    res = run_scout("2026-12-08", root=tmp_path, table=table)
    assert res.ai_used and res.ai_model in ("tiny:1b", "local-model")
    assert (res.table.ai_comment != "").all() and res.table.iloc[0].ai_comment.endswith("は材料あり")
    assert len(_Fake.calls) == 2                                      # 方向ごとに1回だけ
    if provider == "ollama":
        body = _Fake.calls[0][1]
        assert body["keep_alive"] == 0 and body["stream"] is False and body["format"] == "json"
    out = tmp_path / "out" / "2026-12-08" / "scout"
    assert {p.name for p in res.written} == {"scout.json", "scout.csv", "scout.md"}
    assert json.loads((out / "scout.json").read_text(encoding="utf-8"))["ai_used"] is True
    assert (out / "scout.csv").read_text(encoding="utf-8-sig").startswith("順位,方向,コード")


def test_scout_without_server_still_writes(tmp_path, table):
    (tmp_path / "config").mkdir()
    save_ai_local(tmp_path, {"enabled": True, "endpoint": "http://127.0.0.1:9", "timeout_sec": 2})
    res = run_scout("2026-12-08", root=tmp_path, table=table)
    assert not res.ai_used and len(res.table) == 4          # 予想が無いので 1007 も入る
    assert any("つながらない" in n for n in res.notes)
    assert "付けられなかった" in res.lines()[0]


def test_scout_off_never_calls_ai(tmp_path, table, fake_server):
    (tmp_path / "config").mkdir()
    save_ai_local(tmp_path, {"enabled": False, "endpoint": fake_server})
    res = run_scout("2026-12-08", root=tmp_path, table=table, write=False)
    assert not res.ai_used and _Fake.calls == [] and not res.written
    assert "設定でオフ" in res.lines()[0]


def test_parse_json_variants():
    assert parse_json('{"items": []}') == {"items": []}
    assert parse_json('はい。\n```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json("<think>x</think>[1, 2]") == [1, 2]
    with pytest.raises(AIError):
        parse_json("ごめんなさい")


def test_ai_check_reports_models(fake_server):
    lines = LocalAI({"provider": "ollama", "endpoint": fake_server}).check()
    assert "tiny:1b" in lines[1]


def test_cli_scout_on_synth(synth_raw, tmp_path):
    import shutil

    from stoppred.__main__ import main
    # 入力レイアウトの記録（data/history/layouts.json）をこのリポジトリに書かないよう、設定の写しを --root にする（KI-23）
    for name in ("config", "strategies"):
        shutil.copytree(ROOT / name, tmp_path / "app" / name)
    assert main(["scout", "--date", "2026-12-08", "--raw", str(synth_raw), "--out", str(tmp_path / "o"),
                 "--no-ai", "--root", str(tmp_path / "app")]) == 0
    assert (tmp_path / "app" / "data" / "history" / "layouts.json").exists()
    assert (tmp_path / "o" / "2026-12-08" / "scout" / "scout.json").exists()
