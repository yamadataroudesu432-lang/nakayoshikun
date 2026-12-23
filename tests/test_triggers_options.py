"""予想のトリガーとオプション機能（docs/トリガーとオプション機能.md）。

config/control.toml・時刻トリガー・ファイルのトリガーの入切・分析の中断・状況モニター・強制予想・
いらないデータの削除・取得できなかった URL・抽出ボタン・画像の列・結果配信のファクトチェック。
"""
import json
import os
import shutil
import sys
import time
import urllib.error
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from conftest import ROOT
from stoppred import control as C
from stoppred.core.datefmt import JST
from stoppred.monitor import Monitor, read_all
from stoppred.watch import Watcher, load_watch_config


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "root"
    for d in ("config", "strategies", "schemas", "plugins"):
        shutil.copytree(ROOT / d, root / d)
    for p in (root / "config").glob("*.local.toml"):
        p.unlink()
    return root


# ---------------------------------------------------------------- 設定
def test_control_defaults_save_and_normalize(world):
    c = C.load_control(world)
    assert c["trigger"]["on_file"] and c["trigger"]["on_button"] and not c["trigger"]["on_time"]
    assert all(c["options"].values())
    p = C.save_control(world, {"trigger": {"on_time": True, "times": ["8:05", "07：30", "25:00", "07:30"]},
                               "image": {"predict_columns": ["name", "mark", "nope", "code", "name"]}})
    assert p.name == "control.local.toml"
    c = C.load_control(world)
    assert c["trigger"]["on_time"] and c["trigger"]["times"] == ["07:30", "08:05"]
    assert c["trigger"]["on_file"]                                      # 渡していない項目は control.toml のまま
    assert c["image"]["predict_columns"] == ["name", "code"]            # 一覧に無い・答え合わせだけの列は捨てる
    C.save_control(world, {"options": {"cleanup": False}})              # 2回目の保存で前の節が消えない
    c = C.load_control(world)
    assert c["trigger"]["on_time"] and not c["options"]["cleanup"]
    spec = C.image_spec(c, judged=False)
    assert [k for k, *_ in spec] == ["date", "direction", "name", "code"]
    assert C.normalize_columns([], judge=True) == C.DEFAULTS["image"]["judge_columns"]


def test_due_and_next_times():
    now = datetime(2026, 12, 8, 8, 10, tzinfo=JST)
    assert C.due_times(["08:00", "08:30"], now, set()) == ["08:00"]
    assert C.due_times(["08:00"], now, {"08:00"}) == []
    assert C.due_times(["07:00"], now, set()) == []                     # 30 分より前に過ぎたものは飛ばす
    assert C.next_time(["08:00", "08:30"], now) == now.replace(minute=30)
    assert C.next_time(["08:00"], now) == datetime(2026, 12, 9, 8, 0, tzinfo=JST)


def test_stop_request_expires(world):
    assert not C.stop_requested(world)
    p = C.request_stop(world)
    assert C.stop_requested(world)
    old = time.time() - C.STOP_MAX_AGE_SEC - 5
    os.utime(p, (old, old))
    assert not C.stop_requested(world) and not p.exists()


# ---------------------------------------------------------------- トリガー
def _watcher(root, at, control=None, **cfg):
    c = load_watch_config(root)
    c.update(level=2, strategies=["stop_next_day"], **cfg)
    logs, calls = [], []

    def predict(d, strategy, raw, send):
        calls.append(("predict", d.isoformat(), strategy, send))
        return 0

    def collect(d):
        calls.append(("collect", d.isoformat()))
        return 0

    now = {"t": datetime.fromisoformat(at).replace(tzinfo=JST)}
    w = Watcher(root, cfg=c, now=lambda: now["t"], log=logs.append, predict=predict, collect=collect,
                types=lambda d: calls.append(("types", d.isoformat())) or 0,
                analyze=lambda d, raw: {"inputs": [], "can_predict": True, "level_text": "x", "confidence": 1},
                control=control or C.load_control(root))
    return w, logs, calls, now


def test_time_trigger_fires_once_and_survives_restart(world):
    ctl = C.load_control(world)
    ctl["trigger"].update(on_time=True, times=["08:00"], on_file=False, time_notify=True)
    w, logs, calls, now = _watcher(world, "2026-12-08T07:59:00", ctl)
    assert w.poll() == [] and calls == []
    now["t"] = now["t"].replace(minute=0, hour=8)
    did = w.poll()
    assert calls == [("collect", "2026-12-08"), ("predict", "2026-12-08", "stop_next_day", True),
                     ("types", "2026-12-08")]                           # 予想のあとに予想タイプを全部
    assert did == ["collect 2026-12-08 0", "timed 2026-12-08 stop_next_day 0", "types 2026-12-08 0"]
    assert w.poll() == []                                               # 同じ時刻では二度動かない
    fired = json.loads((world / "out" / "2026-12-08" / "trigger.json").read_text(encoding="utf-8"))
    assert fired["time_fired"] == ["08:00"]
    # 見張り役を起動し直しても、もう動いた時刻では動かない
    w2, _, calls2, _ = _watcher(world, "2026-12-08T08:05:00", ctl)
    assert w2.poll() == [] and calls2 == []
    # 状況モニター
    mon = read_all(world)["watch"]
    assert mon["running"] is None and mon["last"]["trigger"] == "time" and mon["last"]["result"] == "ok"
    ev = [json.loads(x) for x in (world / "out" / "monitor" / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [e["event"] for e in ev][:2] == ["job_start", "step"] and ev[0]["trigger"] == "time"


def test_time_trigger_skips_holiday_and_collect_off(world):
    ctl = C.load_control(world)
    ctl["trigger"].update(on_time=True, times=["08:00"], on_file=False, time_collect=False)
    w, logs, calls, now = _watcher(world, "2026-12-12T08:00:00", ctl)     # 土曜
    assert w.poll() == [] and calls == [] and any("休場日" in x for x in logs)
    w, logs, calls, now = _watcher(world, "2026-12-08T08:01:00", ctl)
    w.poll()
    assert calls == [("predict", "2026-12-08", "stop_next_day", False), ("types", "2026-12-08")]


def test_file_trigger_off_does_not_look(world):
    from synth import make_raw
    make_raw(world / "data" / "raw" / "2026-12-08", ready=True)
    ctl = C.load_control(world)
    ctl["trigger"]["on_file"] = False
    w, logs, calls, _ = _watcher(world, "2026-12-08T05:50:00", ctl)
    for _ in range(3):
        assert w.poll(once=True) == []
    assert calls == [] and not w.days


def test_watch_reloads_saved_settings(world):
    w, logs, calls, now = _watcher(world, "2026-12-08T07:00:00")
    w._fixed_control = False
    assert not w.control["trigger"]["on_time"]
    C.save_control(world, {"trigger": {"on_time": True, "times": ["07:00"]}})
    w.poll()
    assert w.control["trigger"]["on_time"] and any("トリガーの設定が変わった" in x for x in logs)
    assert ("predict", "2026-12-08", "stop_next_day", False) in calls


def test_stop_request_kills_child(world, monkeypatch):
    import subprocess
    real = subprocess.Popen

    def slow(cmd, **kw):                                               # 何の子でも 30 秒寝るものに差し替える
        return real([sys.executable, "-c", "import time; time.sleep(30)"], **kw)
    monkeypatch.setattr(subprocess, "Popen", slow)
    w = Watcher(world, cfg=load_watch_config(world), log=lambda s: None, control=C.load_control(world))
    C.request_stop(world)
    t0 = time.monotonic()
    code, out = w._child(["predict"], 60)
    assert code == -1 and w.stopped and time.monotonic() - t0 < 10
    assert not C.stop_path(world).exists()                             # 受けたら消す


def test_monitor_job_lifecycle_and_disabled(tmp_path):
    m = Monitor(tmp_path, "gui", enabled=True, events_max_kb=16)
    m.job_start("予想する（2026-12-08）", trigger="button", kind="predict", date="2026-12-08", steps=["予想"])
    st = json.loads((tmp_path / "out" / "monitor" / "gui.json").read_text(encoding="utf-8"))
    assert st["schema"] == "nakayoshi-monitor/1" and st["running"]["trigger"] == "button"
    m.step(0, "予想")
    m.step_done("予想", 1)
    m.job_done("予想する（2026-12-08）", [("予想", 1)])
    st = read_all(tmp_path)["gui"]
    assert st["running"] is None and st["last"]["result"] == "error" and st["last_error"]["exit_code"] == 1
    for _ in range(400):                                               # 大きくなったら回す
        m.event("x", pad="y" * 60)
    assert (tmp_path / "out" / "monitor" / "events.1.jsonl").exists()
    off = Monitor(tmp_path / "off", "gui", enabled=False, events_max_kb=16)
    off.job_start("t", trigger="button")
    assert not (tmp_path / "off" / "out").exists()


# ---------------------------------------------------------------- 強制予想・画像の列
def test_force_predict_ignores_min_confidence(synth_raw, tmp_path):
    from stoppred import api
    from stoppred.writers.status import held_by_confidence
    root = tmp_path / "root"
    for d in ("config", "strategies", "schemas", "plugins"):
        shutil.copytree(ROOT / d, root / d)
    (root / "config" / "outputs.local.toml").write_text("[predict]\nmin_confidence = 100\n", encoding="utf-8")
    os.utime(next(synth_raw.glob("*.csv")))                  # 書いたばかり（ふつうの予想なら待つ）でも出す
    now = datetime(2026, 12, 8, 7, 0, tzinfo=JST)
    res = api.run_predict("2026-12-08", raw_dir=synth_raw, root=root, out_root=tmp_path / "o1", now=now,
                          history_dir=tmp_path / "h", force=True, notify=False)
    d = tmp_path / "o1" / "2026-12-08" / "stop_next_day"
    st = json.loads((d / "status.json").read_text(encoding="utf-8"))
    assert res.exit_code in (0, 4) and st.get("forced") is True and "held" not in st and (d / "_DONE").exists()
    assert held_by_confidence(res.context) == ""
    body = json.loads((d / "predict.json").read_text(encoding="utf-8"))
    assert [c["key"] for c in body["image"]["columns"]][:2] == ["date", "direction"]


# ---------------------------------------------------------------- ファクトチェック
def _judge_body():
    def row(code, d, stop, prev, high, low, close, mark):
        ret = close / prev - 1
        return {"code": code, "rank": 1, "stop": stop, "prev_close": prev, "high": high, "low": low, "close": close,
                "mark": mark, "return": ret, "pnl_100": (close - prev) * 100 * (1 if d == "up" else -1)}
    up = [row("1001", "up", 600, 500, 600, 500, 600, "◎"), row("1002", "up", 600, 500, 600, 500, 550, "☆"),
          row("1003", "up", 600, 500, 560, 500, 520, "〇")]
    down = [row("2001", "down", 400, 500, 500, 450, 520, "×")]
    summ = {"stop_high": {"n": 3, "marks": {"◎": 1, "☆": 1, "〇": 1, "×": 0}, "reach_rate": 2 / 3, "direction_rate": 1.0},
            "stop_low": {"n": 1, "marks": {"◎": 0, "☆": 0, "〇": 0, "×": 1}, "reach_rate": 0.0, "direction_rate": 0.0}}
    j = {"target_date": "2026-12-08", "stop_high": up, "stop_low": down, "summary": summ}
    p = {"target_date": "2026-12-08", "stop_high": [{"code": r["code"], "stop": r["stop"]} for r in up],
         "stop_low": [{"code": r["code"], "stop": r["stop"]} for r in down]}
    return j, p


def test_factcheck_detects_mismatches():
    from stoppred.factcheck import check
    params = {"stop_tolerance": 0.001, "lot": 100}
    j, p = _judge_body()
    assert check(j, p, params)["ok"]
    j["stop_high"][2]["mark"] = "◎"                                    # 記号の書き間違い
    j["stop_low"][0]["return"] = 0.5                                   # 騰落率の書き間違い
    p["stop_high"].append({"code": "1009", "stop": 700})               # 予想にある銘柄が答え合わせに無い
    prices = {"1001": {"prev_close": 500, "high": 600, "low": 500, "close": 600},
              "1002": {"prev_close": 500, "high": 600, "low": 500, "close": 551}}
    res = check(j, p, params, prices)
    fields = {(x["code"], x["field"]) for x in res["problems"]}
    assert not res["ok"]
    assert {("1003", "mark"), ("2001", "return"), ("1009", "row"), ("1002", "close"), ("1003", "prices"),
            ("", "summary.◎")} <= fields


def test_factcheck_runs_after_judge_and_gate(synth_raw, tmp_path):
    from stoppred import api
    from stoppred.evaluate.judge import run_judge
    from stoppred.factcheck import run_factcheck
    root = tmp_path / "root"
    for d in ("config", "strategies", "schemas", "plugins"):
        shutil.copytree(ROOT / d, root / d)
    now = datetime(2026, 12, 8, 7, 0, tzinfo=JST)
    out, hist = root / "out", tmp_path / "h"
    api.run_predict("2026-12-08", raw_dir=synth_raw, root=root, now=now, history_dir=hist, notify=False)
    run_judge("2026-12-08", raw_dir=synth_raw, root=root, now=now, history_dir=hist)
    d = out / "2026-12-08" / "stop_next_day"
    fc = json.loads((d / "factcheck.json").read_text(encoding="utf-8"))
    assert fc["ok"] and fc["checked"] == 20 and fc["auto"]
    assert json.loads((d / "status.json").read_text(encoding="utf-8"))["factcheck"] == {"ok": True, "problems": 0}
    code, res, lines = run_factcheck(root, "2026-12-08", cross=True, raw=synth_raw)   # 4本値とも照らす
    assert code == 0 and res["cross_checked"], lines
    # 食い違いがあり gate = true なら _JUDGED を置かない
    from stoppred.writers import status as ST
    from stoppred.writers import WriteContext
    ctx = WriteContext(kind="judge", strategy=None, target_date="2026-12-08", out_dir=d, outputs={}, generated_at="")
    ctx.factcheck = {"ok": False, "gate": True, "problems": [{}]}
    assert ST.held_by_factcheck(ctx) and not ST.should_mark(ctx)
    ctx.factcheck["gate"] = False
    assert not ST.held_by_factcheck(ctx)


# ---------------------------------------------------------------- いらないデータの削除
def test_cleanup_plan_and_run(world):
    from stoppred.cleanup import plan_cleanup, run_cleanup
    today = date(2026, 12, 12)
    raw = world / "data" / "raw"
    (raw / "2026-09-01").mkdir(parents=True)
    (raw / "2026-09-01" / "a.csv").write_text("x" * 100, encoding="utf-8")
    (raw / "2026-12-10").mkdir(parents=True)
    (raw / "2026-12-10" / "a.csv.crdownload").write_text("x", encoding="utf-8")
    young = raw / "2026-12-10" / "b.tmp"
    young.write_text("x", encoding="utf-8")
    old = time.time() - 3600
    os.utime(raw / "2026-12-10" / "a.csv.crdownload", (old, old))
    (world / "out" / "errors" / "2026-10-01").mkdir(parents=True)
    (world / "out" / "2026-09-01" / "stop_next_day").mkdir(parents=True)
    log = world / "out" / "watch.log"
    log.write_text("line\n" * 300_000, encoding="utf-8")
    cfg = dict(C.load_control(world)["cleanup"], log_max_mb=1)
    plan = plan_cleanup(world, cfg, today=today)
    kinds = {(i.kind, i.path.name) for i in plan.items}
    assert ("raw", "2026-09-01") in kinds and ("errors", "2026-10-01") in kinds
    assert ("temp", "a.csv.crdownload") in kinds and ("temp", "b.tmp") not in kinds    # 書いている最中かもしれない
    assert ("log", "watch.log") in kinds and not any(k == "out" for k, _ in kinds)      # out は既定で消さない
    failed, lines = run_cleanup(world, plan)
    assert failed == 0
    assert not (raw / "2026-09-01").exists() and (raw / "2026-12-10").exists() and young.exists()
    assert (world / "out" / "2026-09-01").exists() and log.stat().st_size < 1_000_000


# ---------------------------------------------------------------- 取得できなかった URL
class _Row:
    def __init__(self, logical, status, url=""):
        self.logical, self.label, self.status, self.note = logical, logical, status, ""
        self.info = {"url": url, "site": "s", "when": "w", "extractor": "e"}


class _R:
    trade_date = date(2026, 12, 7)
    rows = [_Row("quote_today", "ok"), _Row("pts_night", "missing", "https://x.example/NGHT_<相場日>.csv"),
            _Row("margin_balance", "wrongday", "https://y.example/m.csv")]


def test_urls_list_probe_and_report(world):
    from stoppred import urls as U
    mani = [{"mode": "batch_stop", "label": "大引け後", "state": "failed", "_file": "m.json",
             "warnings": ["取得失敗 https://z.example/a.json (HTTP 503)"]}]
    items = U.list_failed(world, date(2026, 12, 8), assess=lambda t: _R(), manifests=mani)
    assert [(f.logical, f.url) for f in items] == [
        ("pts_night", "https://x.example/NGHT_2026-12-07.csv"), ("margin_balance", "https://y.example/m.csv"),
        ("mode:batch_stop", "https://z.example/a.json")]

    def opener(req, timeout):
        if "x.example" in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 404, "nf", {}, None)
        if "z.example" in req.full_url:
            raise urllib.error.URLError("timed out")

        class Resp:
            status = 206
            headers = {"Content-Type": "text/csv"}

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        assert req.headers.get("Range") == "bytes=0-0"                 # 中身は落とさない
        return Resp()
    U.analyze(items, opener=opener)
    v = [f.result["verdict"] for f in items]
    assert "404" in v[0] and "つながる" in v[1] and "時間切れ" in v[2]
    paths = U.write_report(world, date(2026, 12, 8), items, "predict")
    assert json.loads(paths[0].read_text(encoding="utf-8"))["items"][0]["logical"] == "pts_night"
    assert "取得できなかった URL" in paths[1].read_text(encoding="utf-8-sig")


def test_urls_extract_respects_time_window(world):
    from stoppred import urls as U
    items = [U.Failed("pts_night", "夜間PTS", "missing", "https://x")]
    code, lines = U.extract(world, date(2026, 12, 8), items, now=datetime(2026, 12, 8, 9, 0))
    assert code == 1 and "8:30" in lines[0].replace("08:30", "8:30")
    ran = []

    class CP:
        returncode = 0

    def runner(cmd, cwd, timeout):
        ran.append(cmd)
        return CP()
    app = world.parent / "extractor-droid-no1"
    (app / "output").mkdir(parents=True)
    (world / "config" / "collect.local.toml").write_text(f'extractor_out = "{(app / "output").as_posix()}"\n',
                                                          encoding="utf-8")
    code, lines = U.extract(world, date(2026, 12, 8), items, now=datetime(2026, 12, 8, 6, 0), runner=runner,
                            collect=False)
    assert code == 0 and ran and ran[0][-1] == "batch_stop_pre", lines


# ---------------------------------------------------------------- メイン画面の操作の並び
def test_build_job_new_kinds(world):
    from stoppred.gui import state as S
    d = date(2026, 12, 8)
    o = S.Options()
    f = S.build_job("force_predict", d, "stop_next_day", o, root=world)[0]
    assert f.args[:2] == ("predict", "--date") and "--force" in f.args and f.args[-1] == "off"
    assert S.build_job("factcheck", d, "hold_1week", o, root=world)[0].args == (
        "factcheck", "--date", "2026-12-08", "--strategy", "hold_1week")
    assert S.build_job("extract", d, "stop_next_day", o, root=world)[0].args[:2] == ("extractor", "run")
    assert S.build_job("cleanup", d, "stop_next_day", o, root=world)[0].args == ("cleanup", "--yes")
    u = S.build_job("url_analyze", d, "stop_next_day", o, root=world)[0].args
    assert u[:2] == ("urls", "analyze") and u[-1] in ("predict", "judge")
    assert S.url_purpose(d, datetime(2026, 12, 8, 9, 0)) == "predict"
    assert S.url_purpose(d, datetime(2026, 12, 8, 16, 0)) == "judge"
    for k in ("force_predict", "factcheck", "url_analyze", "url_extract", "extract", "cleanup"):
        assert k in S.JOB_TITLES
    for k in C.OPTION_LABELS:
        key = "btn.extract" if k == "extract_button" else f"btn.{k}"
        assert S.HELP.get(key), key


def test_cli_parses_new_commands():
    from stoppred.__main__ import COMMANDS, parser
    for argv in (["stop"], ["cleanup", "--yes"], ["urls", "analyze", "--date", "2026-12-08", "--for", "judge"],
                 ["factcheck", "--date", "2026-12-08", "--no-cross"], ["extractor", "run", "--mode", "batch_stop"],
                 ["predict", "--date", "2026-12-08", "--force"]):
        a = parser().parse_args(argv)
        assert a.cmd in COMMANDS


# ---------------------------------------------------------------- 画面（tkinter と DISPLAY があるときだけ）
def _tk_ok() -> bool:
    try:
        import tkinter as tk
        r = tk.Tk()
        r.destroy()
        return True
    except Exception:  # noqa: BLE001
        return False


@pytest.mark.skipif(not _tk_ok(), reason="tkinter か画面が無い")
def test_settings_tabs_save_and_option_buttons(world, synth_raw):
    from stoppred.gui.app import App
    a = App(world, "2026-12-08")
    try:
        texts = a.opt_menu_labels                                      # オプション機能はメニュー「ツール」に移した
        assert "強制的に予想を出す" in texts and "結果配信のファクトチェック" in texts
        assert [b.cget("text") for b in a.opt_buttons] == ["抽出ロイド君で抽出"]   # 画面に残すのはこれだけ
        a.open_settings("トリガー")
        w = a.settings_win
        assert w.nb.tab(w.nb.select(), "text") == "トリガー"
        w.use_var.set(False)                                           # 抽出ロイド君のフォルダ確認の窓を出さない
        w.tr_time.set(True)
        w.tr_times.set("7:45, 08:10")
        w.tr_button.set(False)
        w.opt_vars["cleanup"].set(False)
        w._img_fill("predict_columns", ["name", "stop", "r"])
        assert w.save()
        c = C.load_control(world)
        assert c["trigger"]["times"] == ["07:45", "08:10"] and not c["trigger"]["on_button"]
        assert c["image"]["predict_columns"] == ["name", "stop", "r"] and not c["options"]["cleanup"]
        assert not any(t.startswith("いらないデータの削除") for t in a.opt_menu_labels)
        assert a._preview_values({"code": "1", "name": "A", "stop": 600, "r": 0.95}, False)[2:] == \
            [("A", "black"), ("600", "black"), ("0.950", "black")]
        a.stop_analysis()
        assert C.stop_path(world).exists()
        assert json.loads((world / "out" / "monitor" / "events.jsonl").read_text(encoding="utf-8")
                          .splitlines()[-1])["event"] == "stop_request"
    finally:
        a.tk.destroy()


# ---------------------------------------------------------------- 画像の書き出し（上昇・下落を分ける）
def test_image_export_split(tmp_path):
    pytest.importorskip("PIL")
    from PIL import Image
    from stoppred.imaging import blocks, file_name, write_images
    from stoppred.gui import state as S
    j, _p = _judge_body()
    out = tmp_path / "out"
    cfg = C.load_control(tmp_path)
    paths, why = write_images(tmp_path, out, kind="judge", body=j, split="separate", cfg=cfg)
    assert not why and [p.name for p in paths] == ["image_judge_up.png", "image_judge_down.png"]
    up, down = (Image.open(p) for p in paths)
    assert up.width == 3354 and up.height > down.height                 # 8列の幅。上昇は3行・下落は1行
    paths, _ = write_images(tmp_path, out, kind="predict", body=j, split="down", cfg=cfg)
    assert [p.name for p in paths] == ["image_predict_down.png"]
    paths, _ = write_images(tmp_path, out, kind="predict", body=j, cfg=cfg)
    assert [p.name for p in paths] == ["image_predict.png"]               # 既定は1枚
    assert blocks("nope") == [["up", "down"]] and file_name("judge", ["up"]) == "image_judge_up.png"
    st = S.build_job("image_separate", date(2026, 12, 8), "stop_next_day", S.Options(), root=tmp_path)[0]
    assert st.args[-2:] == ("--split", "separate") and "別々" in st.label
    assert S.build_job("image", date(2026, 12, 8), "stop_next_day", S.Options(), root=tmp_path)[0].args[0] == "image"


def test_image_cli_and_payload_split(world, synth_raw):
    pytest.importorskip("PIL")
    from stoppred import api
    from stoppred.__main__ import main
    C.save_control(world, {"image": {"split": "separate"}})
    now = datetime(2026, 12, 8, 7, 0, tzinfo=JST)
    api.run_predict("2026-12-08", raw_dir=synth_raw, root=world, now=now, history_dir=world / "h", notify=False)
    d = world / "out" / "2026-12-08" / "stop_next_day"
    assert json.loads((d / "predict.json").read_text(encoding="utf-8"))["image"]["split"] == "separate"
    assert not (d / "image_predict_up.png").exists()                     # auto は既定で切（軽い）
    assert main(["image", "--date", "2026-12-08", "--root", str(world)]) == 0
    assert (d / "image_predict_up.png").exists() and (d / "image_predict_down.png").exists()


def test_sheet_edits_rows_and_cells(tmp_path):
    from stoppred import sheet as SH
    j, _p = _judge_body()
    keys = ["code", "name", "mark", "remark"]
    groups = SH.build(j, judged=True, keys=keys)
    assert [r.rid for r in groups[0].rows] == ["1001", "1002", "1003"]
    e = SH.empty()
    SH.set_cell(e, "up", "1002", "remark", "寄りで届いた")
    SH.move_row(e, groups, "up", "1003", -2)
    new = SH.add_row(e, groups, "up", after="1001")
    SH.set_cell(e, "up", new, "name", "メモ行")
    SH.remove_row(e, "down", "2001")                                    # 元の行は隠す
    SH.save_edits(tmp_path, "judge", e)
    e2 = SH.load_edits(tmp_path, "judge")
    g = SH.build(j, judged=True, keys=keys, edits=e2)
    assert [r.rid for r in g[0].rows] == ["1003", "1001", new, "1002"]
    assert len(g) == 1                                                  # 下落は全部隠れた
    r1002 = g[0].rows[-1]
    assert r1002.values[3][0] == "寄りで届いた" and "remark" in r1002.edited
    assert g[0].rows[2].added and g[0].rows[2].values[1][0] == "メモ行"
    assert len(SH.build(j, judged=True, keys=keys, edits=e2, show_hidden=True)) == 2
    SH.remove_row(e2, "up", new)                                        # 足した行は消える
    assert new not in e2["added"]["up"] and not any(k.startswith(f"up:{new}:") for k in e2["cells"])
    SH.reset_row(e2, "up", "1002")
    SH.unhide_all(e2)
    e2["order"] = {}
    assert SH.is_empty(e2)
    SH.save_edits(tmp_path, "judge", e2)
    assert not (tmp_path / SH.EDITS).exists()                           # 手直しが無ければファイルも無い
    assert J_bodies_untouched(j)


def J_bodies_untouched(j):
    return [r["code"] for r in j["stop_high"]] == ["1001", "1002", "1003"]


def test_sheet_columns_and_selection_image(tmp_path):
    pytest.importorskip("PIL")
    from PIL import Image
    from stoppred import sheet as SH
    from stoppred.imaging import write_selection
    cols = C.load_control(tmp_path)["image"]["judge_columns"]
    k = cols[1]
    moved = C.edit_columns(tmp_path, True, "left", k)
    assert moved.index(k) == 0
    added = C.edit_columns(tmp_path, True, "add", k, "free1")
    assert added[added.index(k) + 1] == "free1"
    rep = C.edit_columns(tmp_path, True, "replace", "free1", "free2")
    assert "free2" in rep and "free1" not in rep
    assert "free2" not in C.edit_columns(tmp_path, True, "remove", "free2")
    C.rename_column(tmp_path, "code", "銘柄番号")
    cfg = C.load_control(tmp_path)
    assert dict((c[0], c[1]) for c in C.image_spec(cfg, True))["code"] == "銘柄番号"
    C.rename_column(tmp_path, "code", "")
    assert "code" not in (C.load_control(tmp_path)["image"].get("labels") or {})

    j, _p = _judge_body()
    out = tmp_path / "out"
    e = SH.empty()
    SH.set_cell(e, "up", "1001", "code", "手直し")
    SH.save_edits(out, "judge", e)
    p, why = write_selection(tmp_path, out, kind="judge", cols=["code", "mark"],
                             rows={"up": ["1001", "1002"]}, body=j)
    assert not why and p.name.startswith("image_judge_select_") and p.exists()
    full = C.load_control(tmp_path)["image"]["width"]
    assert Image.open(p).width < full                                   # 選んだ列だけの幅
    assert write_selection(tmp_path, out, kind="judge", cols=[], rows={}, body=j)[0] is None


def _ten(j):
    """各ブロックをちょうど10銘柄にした答え合わせ（仕様の大きさを確かめる用）。"""
    import copy
    j = copy.deepcopy(j)
    for key in ("stop_high", "stop_low"):
        rows = j[key]
        while len(rows) < 10:
            r = dict(rows[-1])
            r["code"] = str(int(r["code"]) + 10 + len(rows))
            r["reference"] = True
            r["name"] = "ＥＲＴＨ（参考）"
            rows.append(r)
    return j


def test_image_follows_spec_sizes_and_notation(tmp_path):
    pytest.importorskip("PIL")
    from PIL import Image
    from stoppred import imaging as I
    j = _ten(_judge_body()[0])
    out = tmp_path / "out"
    cfg = C.load_control(tmp_path)
    want = {("predict", 5): (1934, 1482), ("judge", 7): (2414, 1482), ("judge", 8): (3354, 1638)}
    for (kind, n), size in want.items():
        if n == 7:
            cfg["image"]["judge_columns"] = ["code", "name", "base", "mark", "return"]
        else:
            cfg["image"]["judge_columns"] = ["code", "name", "base", "mark", "return", "remark"]
        paths, why = I.write_images(tmp_path, out, kind=kind, body=j, cfg=cfg)
        img = Image.open(paths[0])
        assert not why and img.size == size, (kind, n, img.size)
        assert I.check_image(img, ncols=n, rows_per_block=[10, 10]) == []
        px = img.convert("RGB")
        assert px.getpixel((400, 300)) == (0xFF, 0, 0)                      # 上昇のセルは赤
        assert px.getpixel((400, 1000)) == (0, 0, 0xFF)                     # 下落のセルは青
        assert px.getpixel((100, 60))[:3] == (0x1F, 0x38, 0x64) or px.getpixel((60, 100)) == (0x1F, 0x38, 0x64)
        assert px.getpixel((1, 700)) == (0x40, 0x40, 0x40)                   # 外枠
    # 表記のルール
    assert I.spec_name({"name": "ＥＲＴＨ（参考）", "reference": True}) == "ERTH(参考)"
    assert I.spec_name({"name": "カナモト", "reference": True}) == "カナモト(参考)"
    assert I.spec_price(6920.0) == "6,920" and I.spec_price(1234.5) == "1,234.5" and I.spec_price(1234.56) == "1,234.6"
    assert I.spec_return(0.1616) == ("+16.16%", "#C00000")
    assert I.spec_return(-0.0313) == ("-3.13%", "#0070C0")
    assert I.spec_return(0.00001) == ("0.00%", "black")
    assert I.spec_remark({"mark": "☆"}) == "解除の時刻は未確認"
    assert I.spec_remark({"mark": "◎", "remark": "9:22にS高解除(引けはS高)"}) == "9:22にS高解除(引けはS高)"
    assert I.spec_remark({"mark": "〇"}) == ""
    assert I.MARK_COLOR == {"◎": "#C00000", "〇": "#006100", "☆": "#7030A0", "×": "#A6A6A6", "－": "#A6A6A6"}
    assert I.check_image(img, ncols=8, rows_per_block=[9, 10])                 # 10銘柄でなければ知らせる


def test_fonts_find_and_download(tmp_path):
    from stoppred import fonts
    calls = []

    def fake(url, timeout):
        calls.append(url)
        return b"\x00\x01\x00\x00" + b"x" * 20000
    res = fonts.download(tmp_path, fetch=fake)
    assert set(res.values()) == {"ok"} and len(calls) == 3
    assert fonts.find(tmp_path, "latin") == (str(tmp_path / fonts.FONT_DIR / fonts.FILES["latin"]), True)
    assert set(fonts.download(tmp_path, fetch=fake).values()) == {"あり"} and len(calls) == 3   # 2回目は取らない

    def css(url, timeout):                         # 配布の URL が変わったときは CSS から探す
        if "googleapis" in url:
            return b"src: url(https://fonts.gstatic.com/s/x/v1/new.ttf) format('truetype');"
        if url.endswith("new.ttf"):
            return b"\x00\x01\x00\x00" + b"y" * 20000
        raise OSError("404")
    t2 = tmp_path / "b"
    assert set(fonts.download(t2, fetch=css).values()) == {"ok"}
    own = tmp_path / "my.ttf"
    own.write_bytes(b"x")
    assert fonts.find(t2, "jp", {"font_jp": str(own)}) == (str(own), True)


# ---------------------------------------------------------------------------
# 予想する日（[target]）
# ---------------------------------------------------------------------------
def test_predict_target_rules():
    from datetime import date, datetime

    from stoppred import control as C
    bday = lambda d: d.weekday() < 5 and d not in {date(2026, 12, 31), date(2027, 1, 1)}  # noqa: E731
    at = lambda *a: datetime(*a, tzinfo=C.JST)  # noqa: E731
    assert C.predict_target(at(2026, 12, 14, 8, 0), bday) == date(2026, 12, 14)
    assert C.predict_target(at(2026, 12, 14, 19, 0), bday) == date(2026, 12, 15)
    assert C.predict_target(at(2026, 12, 18, 16, 0), bday) == date(2026, 12, 21)   # 金の夜→月
    assert C.predict_target(at(2026, 12, 19, 10, 0), bday) == date(2026, 12, 21)   # 土→月
    assert C.predict_target(at(2026, 12, 30, 15, 45), bday) == date(2027, 1, 4)    # 年末年始を飛ばす
    cfg = {"target": {"mode": "today"}}
    assert C.predict_target(at(2026, 12, 14, 19, 0), bday, cfg) == date(2026, 12, 14)
    assert C.predict_target(at(2026, 12, 14, 6, 0), bday, {"target": {"mode": "next"}}) == date(2026, 12, 15)
    assert C.predict_target(at(2026, 12, 14, 9, 0), bday, {"target": {"switch_at": "8:45"}}) == date(2026, 12, 15)
    # 読めない値は既定に戻す
    assert C.normalize_target({"mode": "xx", "switch_at": "99:99"}) == {"mode": "auto", "switch_at": "15:30"}
    assert C.judge_day(date(2026, 12, 15), date(2026, 12, 14), bday) == date(2026, 12, 14)
    assert C.judge_day(date(2026, 12, 21), date(2026, 12, 20), bday) == date(2026, 12, 18)


def test_target_saved_and_loaded(tmp_path):
    from stoppred import control as C
    assert C.load_control(tmp_path)["target"] == {"mode": "auto", "switch_at": "15:30"}
    C.save_control(tmp_path, {"target": {"mode": "today", "switch_at": "16:00"}})
    assert C.load_control(tmp_path)["target"] == {"mode": "today", "switch_at": "16:00"}


def test_time_trigger_after_close_predicts_next_business_day(world):
    """時刻トリガーを大引け後（19:00）にしたら、翌営業日の予想を出す（12/14 月 19:00 → 12/15 火）。"""
    ctl = C.load_control(world)
    ctl["trigger"].update(on_time=True, times=["19:00"], on_file=False, time_collect=True)
    w, logs, calls, now = _watcher(world, "2026-12-14T19:00:30", ctl)
    w.poll()
    assert calls == [("collect", "2026-12-15"), ("predict", "2026-12-15", "stop_next_day", False),
                     ("types", "2026-12-15")]
    assert any("予想する日 2026-12-15" in x for x in logs)
    # いつも今日（前の決め方）にすれば 12/14
    ctl["trigger"]["times"] = ["19:10"]
    ctl["target"] = {"mode": "today", "switch_at": "15:30"}
    w, logs, calls, now = _watcher(world, "2026-12-14T19:10:00", ctl)
    w.poll()
    assert calls[0] == ("collect", "2026-12-14")
