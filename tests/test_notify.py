"""予想が出たらすぐ配信（B、writers/notify.py）。手元に小さな HTTP サーバーを立てて受け取りを確かめる。"""
import json
import sys
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from conftest import ROOT
from stoppred import api
from stoppred.writers import load_outputs, write_all
from stoppred.writers import notify as wnotify

NOW = datetime(2026, 12, 7, 17, 10, tzinfo=timezone.utc)


@pytest.fixture
def server():
    got = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            n = int(self.headers.get("Content-Length", 0))
            got.append({"path": self.path, "body": json.loads(self.rfile.read(n).decode("utf-8"))})
            self.send_response(204)
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    yield f"http://127.0.0.1:{srv.server_port}", got
    srv.shutdown()


def ctx_for(synth_raw, tmp_path, notify):
    res = api.run_predict("2026-12-08", raw_dir=synth_raw, out_root=tmp_path / "out", now=NOW,
                          history_dir=tmp_path / "hist", write=False)
    ctx = res.context
    ctx.outputs = dict(ctx.outputs)
    ctx.outputs["notify"] = {"enabled": True, "kinds": ["predict"], "top": 3, "timeout_sec": 5, **notify}
    return ctx


def test_default_is_off():
    cfg = load_outputs(ROOT)
    assert cfg["notify"]["enabled"] is False
    assert "targets" not in cfg["notify"]                 # リポジトリに送り先（URL）は書かない


def test_sends_right_after_done(synth_raw, tmp_path, server, monkeypatch):
    url, got = server
    monkeypatch.setenv("TEST_DISCORD_URL", url + "/discord")
    ctx = ctx_for(synth_raw, tmp_path, {"targets": [
        {"name": "d", "type": "discord", "url_env": "TEST_DISCORD_URL"},
        {"name": "s", "type": "slack", "url": url + "/slack"},
        {"name": "w", "type": "webhook", "url": url + "/hook"},
    ]})
    write_all(ctx)
    d = ctx.out_dir
    assert (d / "_DONE").exists() and (d / "notify.json").exists()
    by = {g["path"]: g["body"] for g in got}
    text = by["/discord"]["content"]
    assert text.startswith("【仲良し君】2026-12-08 の予想")
    assert "■ S高 10銘柄" in text and "1. 7001" in text and "…ほか 7 銘柄" in text
    assert by["/slack"]["text"] == text
    assert by["/hook"]["payload"]["stop_high"][0]["code"] == "7001" and by["/hook"]["ok"] is True
    rec = json.loads((d / "notify.json").read_text(encoding="utf-8"))
    assert set(rec["sent"]) == {"predict:d", "predict:s", "predict:w"}
    assert "✓ 配信 d: HTTP 204" in (d / "run.log").read_text(encoding="utf-8")

    # 流し直しても二度は送らない（once）
    got.clear()
    ctx.written = []
    write_all(ctx)
    assert got == []


def test_failure_does_not_break_predict(synth_raw, tmp_path):
    ctx = ctx_for(synth_raw, tmp_path, {"targets": [
        {"name": "nourl", "type": "discord", "url_env": "NAKAYOSHI_TEST_UNSET"},
        {"name": "down", "type": "slack", "url": "http://127.0.0.1:9/x"},
    ]})
    write_all(ctx)
    d = ctx.out_dir
    assert (d / "_DONE").exists()
    rec = json.loads((d / "notify.json").read_text(encoding="utf-8"))
    assert rec["sent"] == {} and [h["ok"] for h in rec["history"]] == [False, False]
    assert "LookupError" in rec["history"][0]["detail"]


def test_filters_and_env_switch(synth_raw, tmp_path, server, monkeypatch):
    url, got = server
    tg = [{"name": "a", "type": "slack", "url": url, "strategies": ["long_term"]}]
    write_all(ctx_for(synth_raw, tmp_path, {"targets": tg}))
    assert got == []                                       # 送り先の strategies で外れた
    write_all(ctx_for(synth_raw, tmp_path / "k", {"kinds": ["judge"], "targets": [{"type": "slack", "url": url}]}))
    assert got == []                                       # kinds に predict が無い
    monkeypatch.setenv("NAKAYOSHI_NOTIFY", "0")
    write_all(ctx_for(synth_raw, tmp_path / "e", {"targets": [{"type": "slack", "url": url}]}))
    assert got == []


def test_failed_run_not_sent_unless_on_fail(synth_raw, tmp_path, server):
    url, got = server
    ctx = ctx_for(synth_raw, tmp_path, {"targets": [{"type": "slack", "url": url}]})
    ctx.error, ctx.exit_code = {"exit_code": 1, "message": "必須データが無い"}, 1
    write_all(ctx)
    assert got == []
    ctx.outputs["notify"]["on_fail"] = True
    write_all(ctx)
    assert len(got) == 1 and "止まりました（終了コード 1）必須データが無い" in got[0]["body"]["text"]


def test_command_target(synth_raw, tmp_path):
    out = tmp_path / "cmd_out.txt"
    script = tmp_path / "hook.py"
    script.write_text("import os,sys\nopen(sys.argv[1],'w',encoding='utf-8').write("
                      "sys.argv[2]+' '+os.environ['NAKAYOSHI_STRATEGY'])\n", encoding="utf-8")
    ctx = ctx_for(synth_raw, tmp_path, {"targets": [
        {"name": "cmd", "type": "command", "wait": True,
         "command": [sys.executable, str(script), str(out), "{erume_kind}:{date}"]}]})
    write_all(ctx)
    assert out.read_text(encoding="utf-8") == "morning:2026-12-08 stop_next_day"


def test_local_override(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "outputs.toml").write_text(
        (ROOT / "config" / "outputs.toml").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "config" / "outputs.local.toml").write_text(
        '[notify]\nenabled = true\n[[notify.targets]]\ntype = "discord"\nurl = "https://example.invalid/x"\n',
        encoding="utf-8")
    cfg = load_outputs(tmp_path)
    assert cfg["notify"]["enabled"] is True and cfg["notify"]["kinds"] == ["predict"]
    assert cfg["notify"]["targets"][0]["type"] == "discord"
    assert cfg["files"]["done"] == "_DONE"



def test_local_example_is_valid():
    import tomllib
    d = tomllib.loads((ROOT / "config" / "outputs.local.toml.example").read_text(encoding="utf-8"))
    types = [t["type"] for t in d["notify"]["targets"]]
    assert d["notify"]["enabled"] is True and types == ["command", "discord"]
    assert all("url" not in t for t in d["notify"]["targets"])   # URL は環境変数
